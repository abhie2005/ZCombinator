"""Development browser with the same observation language as Notte."""

from __future__ import annotations

import asyncio
import atexit
import json
import os
import threading
from collections.abc import Coroutine
from typing import Any
from uuid import uuid4

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator as PlaywrightLocator
from playwright.async_api import Page, async_playwright

from ..models import Locator
from .base import (
    ExecResult,
    Obs,
    Op,
    Session,
    fingerprint,
    locator_selectors,
    parse_observe_lines,
    resolve_secrets,
)

SELECTOR_TIMEOUT_MS = 3000

# Shared with Notte's DOM inspection. Control names do not read field values.
_CONTROL_DETAILS = r"""el => {
    const clean = s => (s || "").replace(/\s+/g, " ").trim();
    const attr = key => el.getAttribute(key);
    const tag = el.localName;
    const type = attr("type");
    const role = attr("role") || ({
        a: "link",
        button: "button",
        textarea: "textbox",
        select: "combobox"
    })[tag] || (tag === "input" ? ({
        checkbox: "checkbox", radio: "radio", button: "button", submit: "button", reset: "button"
    })[type] || "textbox" : null);
    const labelledBy = (attr("aria-labelledby") || "").split(/\s+/)
        .map(id => el.ownerDocument.getElementById(id)?.textContent).filter(Boolean).join(" ");
    const labels = Array.from(el.labels || [], n => n.textContent).join(" ");
    const text = clean(el.innerText);
    const label = clean(labelledBy || attr("aria-label") || labels ||
        (role === "button" && tag === "input" ? attr("value") : text) ||
        attr("alt") || attr("title") || attr("placeholder") || attr("name"));
    const href = tag === "a" && attr("href") ? el.href : null;
    return {tag, role, label, text, href, plain_link: !!href && !el.onclick};
}"""

_OBSERVE = r"""() => {
    const details = __CONTROL_DETAILS__;
    const counts = {L: 0, B: 0, I: 0};
    const visible = el => {
        const style = getComputedStyle(el);
        return !!el.getClientRects().length && style.visibility === "visible" &&
            !el.closest('[hidden], [aria-hidden="true"]');
    };
    const escape = s => String(s).replace(/[&<>"\r\n]/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "\r": " ", "\n": " "
    })[c]);
    const controls = 'a, button, input, select, textarea, [role="button"], [role="link"], [role="checkbox"]';
    for (const el of document.querySelectorAll("[data-cid]")) el.removeAttribute("data-cid");
    const lines = [];
    for (const el of document.querySelectorAll(controls + ", h1, h2, h3, h4, h5, h6")) {
        if (!visible(el)) continue;
        if (!el.matches(controls)) continue;
        const {tag, role, label, text} = details(el);
        const prefix = role === "link" ? "L" : role === "button" ? "B" : "I";
        const id = prefix + (++counts[prefix]);
        el.setAttribute("data-cid", id);
        const attrs = {};
        for (const key of ["id", "type", "name", "href", "placeholder", "role"]) {
            if (el.hasAttribute(key)) attrs[key] = el.getAttribute(key);
        }
        if (label) attrs.aria_label = label;
        if (tag === "input" && /^(checkbox|radio)$/.test(el.type)) attrs.checked = el.checked;
        if (el.matches(':disabled,[aria-disabled="true"]')) attrs.disabled = true;
        const htmlAttrs = Object.entries(attrs).map(([key, value]) => ' ' + key + '="' + escape(value) + '"').join('');
        const content = tag === "select" ? Array.from(el.options, option => option.label).join(" | ") : text;
        lines.push(id + "[:]<" + tag + htmlAttrs + ">" + escape(content) + "</" + tag + ">");
    }
    const pageText = document.body?.innerText || "";
    for (const text of pageText.split(/\r?\n/).map(s => s.trim()).filter(Boolean)) {
        lines.push("_[:]" + text);
    }
    return {title: document.title, url: location.href, lines: lines.join("\n"), text: pageText.slice(0, 4000)};
}""".replace("__CONTROL_DETAILS__", _CONTROL_DETAILS)


class _Chromium:
    """Own Chromium on one event loop so independent callers can share the process."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.worker = threading.Thread(target=self.loop.run_forever, name="continuum-chromium", daemon=True)
        self.worker.start()
        self.lock = asyncio.Lock()
        self.driver = None
        self.browser = None

    async def run(self, job: Coroutine) -> Any:
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(job, self.loop))

    async def new_page(self) -> Page:
        async with self.lock:
            if self.browser is None or not self.browser.is_connected():
                if self.driver is None:
                    self.driver = await async_playwright().start()
                self.browser = await self.driver.chromium.launch(
                    headless=os.getenv("CONTINUUM_HEADFUL") != "1"
                )
        context = await self.browser.new_context()
        try:
            return await context.new_page()
        except BaseException:
            await context.close()
            raise

    async def shutdown(self) -> None:
        if self.browser is not None:
            await self.browser.close()
        if self.driver is not None:
            await self.driver.stop()


_chromium: _Chromium | None = None
_chromium_lock = threading.Lock()


def _runtime() -> _Chromium:
    global _chromium
    with _chromium_lock:
        if _chromium is None:
            _chromium = _Chromium()
        return _chromium


@atexit.register
def _shutdown_chromium() -> None:
    if _chromium is not None:
        future = asyncio.run_coroutine_threadsafe(_chromium.shutdown(), _chromium.loop)
        try:
            future.result(timeout=5)
        finally:
            _chromium.loop.call_soon_threadsafe(_chromium.loop.stop)
            _chromium.worker.join(timeout=1)
            if not _chromium.worker.is_alive():
                _chromium.loop.close()


async def resolve_element(
    page: Page,
    loc: Locator,
    *,
    obs_selector: str | None = None,
) -> tuple[PlaywrightLocator | None, str | None]:
    """Resolve fallbacks before dispatching an action that may change the page."""
    selectors = locator_selectors(loc)
    if obs_selector:
        selectors.append(obs_selector)
    for selector in dict.fromkeys(selectors):
        try:
            target = page.locator(selector)
            await target.wait_for(state="visible", timeout=SELECTOR_TIMEOUT_MS)
            return target, selector
        except PlaywrightError:
            continue
    return None, None


async def inspect_element(page: Page, loc: Locator, *, obs_selector: str | None = None) -> dict[str, Any]:
    target, selector = await resolve_element(page, loc, obs_selector=obs_selector)
    if target is None:
        return {"exists": False, "enabled": False, "selector_used": None}
    details = await target.evaluate(_CONTROL_DETAILS, timeout=SELECTOR_TIMEOUT_MS)
    return {
        "exists": True,
        "enabled": await target.is_enabled(timeout=SELECTOR_TIMEOUT_MS),
        "selector_used": selector,
        **details,
    }


def _cid(loc: Locator) -> str | None:
    return f"[data-cid={json.dumps(loc.obs_id)}]" if loc.obs_id else None


class LocalPlaywrightBrowser:
    async def start(self, task_id: str | None, base_url: str) -> Session:
        runtime = _runtime()
        page = await runtime.run(runtime.new_page())
        return Session(str(uuid4()), task_id, "local", base_url, raw=page)

    async def stop(self, s: Session) -> None:
        if not s.closed:
            await _runtime().run(s.raw.context.close())
            s.closed = True

    async def observe(self, s: Session) -> Obs:
        data = await _runtime().run(s.raw.evaluate(_OBSERVE))
        elements = parse_observe_lines(data["lines"])
        return Obs(
            data["url"],
            data["title"],
            data["lines"],
            elements,
            fingerprint(data["url"], elements),
            data["text"],
        )

    async def execute(
        self,
        s: Session,
        op: Op,
        locator: Locator | None = None,
        value: Any = None,
        url: str | None = None,
    ) -> ExecResult:
        return await _runtime().run(self._execute(s, op, locator, value, url))

    async def _execute(
        self,
        s: Session,
        op: Op,
        locator: Locator | None,
        value: Any,
        url: str | None,
    ) -> ExecResult:
        page: Page = s.raw
        selector = None
        try:
            if op == "goto" and url is not None:
                response = await page.goto(url, wait_until="domcontentloaded")
                if response is not None and response.status >= 400:
                    return ExecResult(
                        False, error=f"Navigation returned HTTP {response.status}", url_after=page.url
                    )
            elif op == "press" and locator is None:
                await page.keyboard.press(resolve_secrets(value, s.secrets))
            elif locator is not None:
                target, selector = await resolve_element(page, locator, obs_selector=_cid(locator))
                if target is None:
                    return ExecResult(False, error="No matching visible element", url_after=page.url)
                resolved = resolve_secrets(value, s.secrets)
                match op:
                    case "click":
                        await target.click()
                    case "fill":
                        await target.fill(resolved, timeout=SELECTOR_TIMEOUT_MS)
                    case "choose":
                        has_label = await target.evaluate(
                            "(el, label) => Array.from(el.options).some(o => o.label === label)", resolved
                        )
                        await target.select_option(
                            **{"label" if has_label else "value": resolved}, timeout=SELECTOR_TIMEOUT_MS
                        )
                    case "check":
                        await target.set_checked(resolved, timeout=SELECTOR_TIMEOUT_MS)
                    case "press":
                        await target.press(resolved, timeout=SELECTOR_TIMEOUT_MS)
                    case _:
                        return ExecResult(False, error="Unsupported browser operation", url_after=page.url)
            else:
                return ExecResult(False, error="Browser operation requires a target", url_after=page.url)
            return ExecResult(True, selector_used=selector, url_after=page.url)
        except (PlaywrightError, KeyError) as exc:
            return ExecResult(False, selector, f"Browser {op} failed ({type(exc).__name__})", page.url)

    async def scrape_text(self, s: Session) -> str:
        return await _runtime().run(s.raw.evaluate('document.body?.innerText || ""'))

    async def current_url(self, s: Session) -> str:
        return s.raw.url

    async def replay_url(self, s: Session) -> str | None:
        return None

    async def element_state(self, s: Session, locator: Locator) -> dict[str, Any]:
        return await _runtime().run(inspect_element(s.raw, locator, obs_selector=_cid(locator)))
