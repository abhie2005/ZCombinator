"""TraceRoot telemetry (SPEC §17). INTERFACE STUB — owned by the brain agent, who replaces the bodies
with the real TraceRoot implementation WITHOUT changing these signatures (other modules import them).

Everything here MUST be a safe no-op when TRACEROOT_API_KEY is unset or TraceRoot errors.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator


class SpanHandle:
    """Returned by span()/task_span(). `.set(**meta)` attaches metadata; `.trace_id` may be None."""

    def __init__(self, name: str, trace_id: str | None = None):
        self.name = name
        self.trace_id = trace_id

    def set(self, **meta: Any) -> None:
        pass

    def set_output(self, output: Any) -> None:
        pass


def init() -> bool:
    """Initialize TraceRoot once (Integration.OPENAI + redaction). Returns True if tracing is on."""
    return False


def enabled() -> bool:
    return False


@contextmanager
def task_span(task: Any, *, mode: str | None = None, level: str | None = None, site: str | None = None) -> Iterator[SpanHandle]:
    """Root span (type agent) for one task attempt, wrapped in using_attributes(session_id=thread_id,...).
    The implementation stores get_current_trace_id() on handle.trace_id."""
    yield SpanHandle("task")


@contextmanager
def span(name: str, *, type: str = "span", **meta: Any) -> Iterator[SpanHandle]:
    """Child span. type in {'span','tool','llm','agent'}."""
    yield SpanHandle(name)


def current_trace_id() -> str | None:
    return None


def flush() -> None:
    pass


def shutdown() -> None:
    pass


def trace_url(trace_id: str | None) -> str | None:
    """Deep link to the trace in the TraceRoot UI (or None)."""
    return None


async def fetch_trace(trace_id: str, *, retries: int = 5, delay_s: float = 3.0) -> dict[str, Any] | None:
    """GET /api/v1/public/traces/{id}?fields=full with retries (ingest is async). None if unavailable."""
    return None
