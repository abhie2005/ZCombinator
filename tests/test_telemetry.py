from types import SimpleNamespace

import pytest

from continuum import telemetry
from continuum.config import Settings


async def test_tracing_is_noop_without_key(monkeypatch):
    monkeypatch.setattr(telemetry, "get_settings", lambda: Settings(_env_file=None, traceroot_api_key=""))
    assert not telemetry.init()
    assert not telemetry.enabled()
    with telemetry.task_span(SimpleNamespace(id="task")) as root, telemetry.span("child") as child:
        root.set(answer=42)
        child.set_output("ok")
        assert root.trace_id is None
        assert child.trace_id is None
        assert telemetry.current_trace_id() is None
    assert telemetry.trace_url("trace") is None
    assert await telemetry.fetch_trace("trace") is None
    telemetry.flush()
    telemetry.shutdown()


async def test_fetch_trace_retries_ingest_delay(monkeypatch):
    import httpx

    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(404)
        return httpx.Response(200, json={"id": "trace"})

    monkeypatch.setattr(
        telemetry,
        "get_settings",
        lambda: Settings(
            _env_file=None, traceroot_api_key="test-key", traceroot_host_url="https://test.invalid"
        ),
    )
    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs)
    )
    assert await telemetry.fetch_trace("trace", retries=2, delay_s=0) == {"id": "trace"}
    assert [str(request.url) for request in requests] == [
        "https://test.invalid/api/v1/public/traces/trace?fields=full",
        "https://test.invalid/api/v1/public/traces/trace?fields=full",
    ]
    assert all(request.headers["Authorization"] == "Bearer test-key" for request in requests)


@pytest.mark.parametrize("case", ["body", "enter", "exit"])
def test_span_never_suppresses_work_exception(monkeypatch, case):
    from contextlib import contextmanager

    import traceroot
    from opentelemetry import trace

    @contextmanager
    def broken_context(*args, **kwargs):
        if case == "enter":
            raise RuntimeError("telemetry enter")
        yield trace.INVALID_SPAN
        if case == "exit":
            raise RuntimeError("telemetry exit")

    monkeypatch.setattr(telemetry, "init", lambda: True)
    monkeypatch.setattr(
        trace, "get_tracer", lambda *args: SimpleNamespace(start_as_current_span=broken_context)
    )
    monkeypatch.setattr(traceroot, "get_current_trace_id", lambda: None)
    with pytest.raises(ValueError, match="work failed"), telemetry.span("test"):
        raise ValueError("work failed")


def test_trace_url_uses_project_and_trace_query(monkeypatch):
    monkeypatch.setattr(
        telemetry,
        "get_settings",
        lambda: Settings(
            _env_file=None,
            traceroot_api_key="test-key",
            traceroot_host_url="https://test.invalid/",
            traceroot_project_id="project-1",
        ),
    )
    assert telemetry.trace_url("trace-2") == "https://test.invalid/projects/project-1/traces?traceId=trace-2"
