"""Notte browser adapter. SDK calls run off the asyncio event loop."""

from __future__ import annotations

# SDK and Playwright errors can contain credentials or signed URLs. Keep details inside this adapter.
# ruff: noqa: BLE001
import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from notte_sdk import NotteClient
from playwright.async_api import Page, async_playwright

from ..config import get_settings
from ..errors import ExecError
from ..models import Locator
from .base import ExecResult, Obs, Op, Session, fingerprint, parse_observe_lines, resolve_secrets
from .local_playwright import inspect_element, resolve_element

log = logging.getLogger(__name__)

_ACTION_TYPE = {"choose": "select_dropdown_option", "press": "press_key"}


@dataclass(repr=False)
class _Remote:
    session: Any
    driver: Any = None
    browser: Any = None
    observed: dict[str, Locator] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def page(self) -> Page:
        async with self.lock:
            if self.browser is None or not self.browser.is_connected():
                if self.driver is None:
                    self.driver = await async_playwright().start()
                endpoint = await asyncio.to_thread(self.session.cdp_url)
                self.browser = await self.driver.chromium.connect_over_cdp(endpoint, timeout=10000)
            for context in self.browser.contexts:
                for page in context.pages:
                    if not page.is_closed():
                        return page
        raise ExecError("Notte session has no browser page")

    async def disconnect(self) -> None:
        if self.driver is not None:
            await self.driver.stop()


def _https_url(value: str | None) -> str | None:
    return value if value and urlsplit(value).scheme == "https" and urlsplit(value).hostname else None


class NotteBrowser:
    def __init__(self) -> None:
        settings = get_settings()
        if not settings.notte_api_key:
            raise ExecError("Notte API key is missing")
        # A timed-out write must never be sent again by the HTTP client's retry layer.
        self._client = NotteClient(api_key=settings.notte_api_key, max_retries=0)
        self._vault_id = settings.notte_vault_id or None

    async def start(self, task_id: str | None, base_url: str) -> Session:
        remote = self._client.Session(
            idle_timeout_minutes=15,
            max_duration_minutes=30,
            record_session=True,
            vault_id=self._vault_id,
        )

        def start() -> tuple[str, str | None]:
            try:
                remote.start(tries=1)
                status = remote.status()
                return remote.session_id, _https_url(status.viewer_url)
            except Exception as exc:
                if remote.response is not None:
                    try:
                        remote.stop(close_reason="error")
                    except Exception as cleanup_error:
                        log.warning("Notte cleanup failed (%s)", type(cleanup_error).__name__)
                raise ExecError(f"Notte session start failed ({type(exc).__name__})") from None

        startup = asyncio.create_task(asyncio.to_thread(start))
        try:
            session_id, viewer = await asyncio.shield(startup)
        except asyncio.CancelledError:
            # Starting is a sync HTTP operation. Shield it so we can still stop an acquired session.
            try:
                await startup
                await asyncio.to_thread(remote.stop)
            except Exception as exc:
                log.warning("Notte startup cleanup failed (%s)", type(exc).__name__)
            raise
        return Session(session_id, task_id, "notte", base_url, viewer_url=viewer, raw=_Remote(remote))

    async def stop(self, s: Session) -> None:
        if s.closed:
            return
        remote: _Remote = s.raw
        try:
            await asyncio.to_thread(remote.session.stop)
            s.closed = True
        except Exception as exc:
            raise ExecError(f"Notte session stop failed ({type(exc).__name__})") from None
        finally:
            await remote.disconnect()

    async def observe(self, s: Session) -> Obs:
        remote: _Remote = s.raw
        try:
            observation = await asyncio.to_thread(remote.session.observe, perception_type="fast")
            lines = observation.space.description or ""
            url = observation.metadata.url
            elements = parse_observe_lines(lines)
            remote.observed = {e.obs_id: e.to_locator() for e in elements if e.tag and e.obs_id != "_"}
            for action in observation.space.interaction_actions:
                loc = remote.observed.get(action.id)
                if loc is not None and not loc.css and action.selector is not None:
                    remote.observed[action.id] = loc.model_copy(
                        update={"css": action.selector.playwright_selector}
                    )
            page_text = "\n".join(element.text for element in elements if element.text)
            return Obs(
                url,
                observation.metadata.title or "",
                lines,
                elements,
                observation.fingerprint or fingerprint(url, elements),
                page_text[:4000],
            )
        except Exception as exc:
            raise ExecError(f"Notte observation failed ({type(exc).__name__})") from None

    async def execute(
        self,
        s: Session,
        op: Op,
        locator: Locator | None = None,
        value: Any = None,
        url: str | None = None,
    ) -> ExecResult:
        remote: _Remote = s.raw
        target = None
        selected = None
        args: dict[str, Any] = {"type": _ACTION_TYPE.get(op, op)}
        try:
            if op == "goto" and url is not None:
                args["url"] = url
            elif locator is not None:
                page = await remote.page()
                target, selected = await resolve_element(page, locator)
                if target is not None:
                    args["selector"] = selected
                elif locator.obs_id and locator.obs_id in remote.observed:
                    observed = remote.observed[locator.obs_id]
                    if observed.is_stable():
                        target, _ = await resolve_element(page, observed)
                    args["id"] = selected = locator.obs_id
                else:
                    return ExecResult(False, error="No matching visible element")
            elif op != "press":
                return ExecResult(False, error="Browser operation requires a target")
            if op in ("fill", "check", "choose", "press"):
                resolved = resolve_secrets(value, s.secrets)
                if op == "choose" and target is not None:
                    # Notte's dropdown action accepts the visible option text.
                    resolved = await target.evaluate(
                        """(el, value) => [...el.options].find(o => o.label === value)?.label ??
                                          [...el.options].find(o => o.value === value)?.label ?? value""",
                        resolved,
                    )
                args["key" if op == "press" else "value"] = resolved
            result = await asyncio.to_thread(remote.session.execute, raise_on_failure=False, **args)
            if not result.success:
                return ExecResult(False, selected, f"Notte {op} failed ({type(result.exception).__name__})")
            return ExecResult(True, selected)
        except Exception as exc:
            return ExecResult(False, selected, f"Notte {op} failed ({type(exc).__name__})")

    async def scrape_text(self, s: Session) -> str:
        try:
            return await asyncio.to_thread(s.raw.session.scrape)
        except Exception as exc:
            raise ExecError(f"Notte scrape failed ({type(exc).__name__})") from None

    async def current_url(self, s: Session) -> str:
        try:
            return await asyncio.to_thread(s.raw.session.evaluate_js, "location.href")
        except Exception as exc:
            raise ExecError(f"Notte URL lookup failed ({type(exc).__name__})") from None

    async def replay_url(self, s: Session) -> str | None:
        if not s.closed:
            return None
        try:
            replay = await asyncio.to_thread(self._client.sessions.replay, s.id, timeout=20, poll_interval=2)
            return _https_url(replay.mp4_url)
        except Exception:
            return None

    async def element_state(self, s: Session, locator: Locator) -> dict[str, Any]:
        try:
            remote: _Remote = s.raw
            page = await remote.page()
            state = await inspect_element(page, locator)
            if not state["exists"] and (observed := remote.observed.get(locator.obs_id or "")):
                state = await inspect_element(page, observed)
            return state
        except Exception as exc:
            raise ExecError(f"Notte element inspection failed ({type(exc).__name__})") from None
