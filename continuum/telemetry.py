"""Best-effort TraceRoot instrumentation for task attempts, tools, and model calls."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from threading import Lock
from typing import Any
from urllib.parse import quote

import httpx

from .config import get_settings

log = logging.getLogger(__name__)
_init_lock = Lock()
_initialized = False
_enabled = False


def _redact(attributes: dict[str, Any]) -> dict[str, Any]:
    from .vertical import load_site_vault

    secrets = set(get_settings().secret_strings())
    secrets.update(value for fields in load_site_vault().values() for value in fields.values() if value)
    variants = {
        variant
        for secret in secrets
        for variant in (
            secret,
            quote(secret, safe=""),
            json.dumps(secret)[1:-1],
            json.dumps(secret, ensure_ascii=False)[1:-1],
        )
    }
    if not variants:
        return attributes
    pattern = re.compile("|".join(re.escape(value) for value in sorted(variants, key=len, reverse=True)))

    def scrub(value: Any) -> Any:
        if isinstance(value, str):
            return pattern.sub("[REDACTED]", value)
        if isinstance(value, dict):
            return {scrub(key): scrub(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return type(value)(scrub(item) for item in value)
        return value

    return {key: scrub(value) for key, value in attributes.items()}


class SpanHandle:
    """Returned by span()/task_span(). Metadata updates accumulate on the enclosing span."""

    def __init__(self, name: str, trace_id: str | None = None):
        self.name = name
        self.trace_id = trace_id
        self._span: Any = None
        self._meta: dict[str, Any] = {}

    def set(self, **meta: Any) -> None:
        if self._span is not None:
            self._meta.update(meta)
            self._update(metadata=self._meta)

    def set_output(self, output: Any) -> None:
        self._update(output=output)

    def _update(self, **attributes: Any) -> None:
        if self._span is None:
            return
        try:
            from opentelemetry import trace
            from traceroot import update_current_span

            with trace.use_span(self._span, record_exception=False, set_status_on_exception=False):
                update_current_span(**attributes)
        except Exception as error:  # noqa: BLE001
            log.debug("TraceRoot span update failed (%s)", type(error).__name__)


def init() -> bool:
    """Initialize TraceRoot once (Integration.OPENAI + redaction). Returns True if tracing is on."""
    global _initialized, _enabled
    settings = get_settings()
    if not settings.traceroot_api_key:
        return False
    with _init_lock:
        if not _initialized:
            _initialized = True
            try:
                import traceroot

                client = traceroot.initialize(
                    api_key=settings.traceroot_api_key,
                    host_url=settings.traceroot_host_url,
                    integrations=[traceroot.Integration.OPENAI],
                    redact=_redact,
                )
                _enabled = client.enabled
            except Exception as error:  # noqa: BLE001
                log.warning("TraceRoot initialization failed (%s)", type(error).__name__)
    return _enabled


def enabled() -> bool:
    return _enabled and bool(get_settings().traceroot_api_key)


@contextmanager
def task_span(
    task: Any, *, mode: str | None = None, level: str | None = None, site: str | None = None
) -> Iterator[SpanHandle]:
    """Root span (type agent) for one task attempt, grouped by its owner thread."""
    meta = {
        "task_id": getattr(task, "id", None),
        "skill": getattr(task, "skill", None),
        "version": getattr(task, "skill_version", None),
        "mode": mode or getattr(task, "mode", None),
        "level": level,
        "site": site,
        "attempt": getattr(task, "attempt", None),
    }
    tags = ["continuum", *(f"{key}:{meta[key]}" for key in ("mode", "level", "site") if meta[key])]
    with _open_span(
        "task", "agent", meta, root=True, session_id=getattr(task, "thread_id", None), tags=tags
    ) as handle:
        yield handle


@contextmanager
def span(name: str, *, type: str = "span", **meta: Any) -> Iterator[SpanHandle]:
    """Child span. type in {'span','tool','llm','agent'}."""
    with _open_span(name, type, meta) as handle:
        yield handle


@contextmanager
def _open_span(
    name: str,
    kind: str,
    meta: dict[str, Any],
    *,
    root: bool = False,
    session_id: str | None = None,
    tags: list[str] | None = None,
) -> Iterator[SpanHandle]:
    handle = SpanHandle(name)
    stack = ExitStack()
    try:
        if init():
            import traceroot
            from opentelemetry import trace
            from traceroot.span_attributes import SpanAttributes

            if root:
                stack.enter_context(
                    traceroot.using_attributes(session_id=session_id, user_id="owner", tags=tags)
                )
            context = trace.set_span_in_context(trace.INVALID_SPAN) if root else None
            tracer = trace.get_tracer("traceroot", traceroot.__version__)
            handle._span = stack.enter_context(
                tracer.start_as_current_span(
                    name,
                    context=context,
                    record_exception=False,
                    set_status_on_exception=False,
                )
            )
            handle._span.set_attribute(SpanAttributes.SPAN_TYPE, kind)
            handle.trace_id = traceroot.get_current_trace_id()
            handle.set(**meta)
            if root:
                traceroot.update_current_trace(
                    session_id=session_id, user_id="owner", tags=tags, metadata=meta
                )
    except Exception as error:  # noqa: BLE001
        log.debug("TraceRoot span setup failed (%s)", type(error).__name__)
    try:
        yield handle
    except BaseException as error:
        if handle._span is not None:
            try:
                from opentelemetry.trace import Status, StatusCode

                handle._span.set_status(Status(StatusCode.ERROR, type(error).__name__))
            except Exception as status_error:  # noqa: BLE001
                log.debug("TraceRoot status update failed (%s)", type(status_error).__name__)
        raise
    finally:
        try:
            stack.close()
        except Exception as error:  # noqa: BLE001
            log.debug("TraceRoot span cleanup failed (%s)", type(error).__name__)


def current_trace_id() -> str | None:
    if enabled():
        try:
            from traceroot import get_current_trace_id

            return get_current_trace_id()
        except Exception as error:  # noqa: BLE001
            log.debug("TraceRoot trace id lookup failed (%s)", type(error).__name__)
    return None


def flush() -> None:
    if enabled():
        try:
            from traceroot import flush as flush_sdk

            flush_sdk()
        except Exception as error:  # noqa: BLE001
            log.debug("TraceRoot flush failed (%s)", type(error).__name__)


def shutdown() -> None:
    global _enabled
    with _init_lock:
        if enabled():
            try:
                from traceroot import shutdown as shutdown_sdk

                shutdown_sdk()
            except Exception as error:  # noqa: BLE001
                log.debug("TraceRoot shutdown failed (%s)", type(error).__name__)
            finally:
                _enabled = False


def trace_url(trace_id: str | None) -> str | None:
    """Deep link to a trace in the configured TraceRoot project."""
    settings = get_settings()
    if not (trace_id and settings.traceroot_api_key and settings.traceroot_project_id):
        return None
    host = settings.traceroot_host_url.rstrip("/")
    project = quote(settings.traceroot_project_id, safe="")
    return f"{host}/projects/{project}/traces?traceId={quote(trace_id, safe='')}"


async def fetch_trace(trace_id: str, *, retries: int = 5, delay_s: float = 3.0) -> dict[str, Any] | None:
    """GET /api/v1/public/traces/{id}?fields=full with retries (ingest is async)."""
    settings = get_settings()
    if not settings.traceroot_api_key or not trace_id:
        return None
    host = settings.traceroot_host_url.rstrip("/")
    endpoint = f"{host}/api/v1/public/traces/{quote(trace_id, safe='')}"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            for index in range(retries):
                try:
                    response = await client.get(
                        endpoint,
                        params={"fields": "full"},
                        headers={"Authorization": f"Bearer {settings.traceroot_api_key}"},
                    )
                    if response.is_success:
                        payload = response.json()
                        return payload if isinstance(payload, dict) else None
                    if response.status_code < 500 and response.status_code not in (404, 408, 429):
                        return None
                except (httpx.HTTPError, ValueError):
                    pass
                if index + 1 < retries:
                    await asyncio.sleep(delay_s)
    except (httpx.HTTPError, ValueError):
        pass
    return None
