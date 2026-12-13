import asyncio
import json
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from continuum import llm, main
from continuum.config import Settings
from continuum.ledger import Ledger, set_ledger
from continuum.models import Receipt, RouterOutput


@pytest.fixture
def app_data(tmp_path, monkeypatch):
    settings = Settings(
        _env_file=None,
        continuum_data_dir=tmp_path,
        continuum_ui_password="owner-pass",
        continuum_session_secret="a-testing-secret",
    )
    ledger = Ledger(settings.db_path)
    set_ledger(ledger)
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main.vertical, "load_site_vault", dict)
    monkeypatch.setitem(sys.modules, "continuum.memory", None)

    async def noop():
        pass

    runner = SimpleNamespace(start=noop, stop=noop)
    monkeypatch.setitem(sys.modules, "continuum.runner", SimpleNamespace(get_runner=lambda: runner))
    yield main.create_app(), ledger
    set_ledger(None)
    ledger.close()


def login(client):
    return client.post("/api/login", json={"password": "owner-pass"})


def test_login_cookie_and_owner_only_routes(app_data):
    app, _ = app_data
    with TestClient(app, base_url="https://continuum.example") as client:
        me = client.get("/api/me").json()
        assert me["authed"] is False
        assert set(me) == {"authed", "warnings", "vertical", "browser", "tracing"}
        for url in ("/api/thread", "/api/tasks", "/api/tasks/x/viewer", "/api/stream", "/t/x"):
            response = client.get(url)
            assert response.status_code == 401
            assert "detail" in response.json()
        assert client.post("/api/login", json={"password": "invalid"}).status_code == 401
        response = login(client)
        assert response.status_code == 200
        cookie = response.headers["Set-Cookie"].lower()
        assert "continuum_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
        assert client.get("/api/me").json()["authed"] is True
        assert client.post("/api/logout").status_code == 200
        assert client.get("/api/thread").status_code == 401


def test_message_creates_task_and_returns_routing_metadata(app_data, monkeypatch):
    app, ledger = app_data

    async def route(*_, **__):
        return RouterOutput(intent="new_task")

    monkeypatch.setattr(llm, "structured", route)
    with TestClient(app) as client:
        assert login(client).status_code == 200
        response = client.post("/api/messages", json={"text": "Check my permits"})
        assert response.status_code == 200
        data = response.json()
        assert set(data) == {"ok", "event_id", "routed"}
        assert data["routed"]["intent"] == "new_task"
        task_id = data["routed"]["task_id"]
        assert ledger.get_event(data["event_id"]).trust == "trusted"
        tasks = client.get("/api/tasks").json()["tasks"]
        assert tasks[0]["id"] == task_id
        assert tasks[0]["badge"] == "Explore"
        assert tasks[0]["level"] == "L0"
        assert client.get("/api/thread").json()["thread_id"] == "web:owner"


def test_receipt_auth_and_viewer_embed(app_data):
    app, ledger = app_data
    task = ledger.create_task(thread_id="web:owner", channel="web", text="Check permits")
    ledger.claim_next_queued()
    ledger.update_task(task.id, viewer_url="https://example.test/view?token=x")
    ledger.transition(task.id, "running", "verifying")
    ledger.finish(
        task.id, "done", Receipt(verified=True, confirmation="CONF-ABC123", evidence_span="<b>paid</b>")
    )
    with TestClient(app) as client:
        assert client.get(f"/t/{task.id}").status_code == 401
        assert login(client).status_code == 200
        receipt = client.get(f"/t/{task.id}")
        assert receipt.status_code == 200
        assert "CONF-ABC123" in receipt.text and "&lt;b&gt;paid&lt;/b&gt;" in receipt.text
        assert client.get(f"/api/tasks/{task.id}/viewer").json() == {
            "viewer_url": "https://example.test/view?token=x&interactive=0&mode=embed-minimal"
        }


async def test_sse_maps_message_changes_from_a_ledger_writer_thread(app_data):
    app, ledger = app_data
    messages = asyncio.Queue()
    disconnect = asyncio.Event()

    with TestClient(app) as client:
        auth = login(client).cookies["continuum_session"]
        client_loop = asyncio.get_running_loop()

        async def send(message):
            if message.get("body"):
                await messages.put(message["body"].decode())

        async def receive():
            await disconnect.wait()
            return {"type": "http.disconnect"}

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.0"},
            "method": "GET",
            "scheme": "http",
            "path": "/api/stream",
            "raw_path": b"/api/stream",
            "query_string": b"",
            "headers": [(b"cookie", f"continuum_session={auth}".encode())],
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", 8000),
            "root_path": "",
        }

        async def app_on_lifespan_loop():
            async def send_to_test_loop(message):
                await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(send(message), client_loop))

            async def receive_from_test_loop():
                return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(receive(), client_loop))

            await app(scope, receive_from_test_loop, send_to_test_loop)

        future = client.portal.start_task_soon(app_on_lifespan_loop)
        try:
            assert (await asyncio.wait_for(messages.get(), 2)).startswith(":")
            ledger.append_event(
                kind="action", channel="browser", author="agent", trust="trusted", text="click"
            )
            event, _ = ledger.append_event(
                kind="msg_out",
                channel="web",
                author="agent",
                trust="trusted",
                text="hello",
                meta={"thread_id": "web:owner"},
            )
            payload = await asyncio.wait_for(messages.get(), 2)
            assert payload.startswith("event: change\n")
            assert json.loads(payload.split("data: ", 1)[1]) == {"kind": "message", "id": event.id}
        finally:
            disconnect.set()
            await asyncio.wait_for(asyncio.wrap_future(future), 2)


def test_only_an_authenticated_request_records_forwarded_public_base(app_data):
    app, ledger = app_data
    proxy_headers = {"X-Forwarded-Host": "demo.continuum.example", "X-Forwarded-Proto": "https"}
    with TestClient(app, base_url="https://continuum.example") as client:
        client.get("/api/me", headers=proxy_headers)
        assert ledger.kv_get("public_base_url") is None
        assert (
            client.post("/api/login", headers=proxy_headers, json={"password": "owner-pass"}).status_code
            == 200
        )
        assert ledger.kv_get("public_base_url") == "https://demo.continuum.example"
        assert client.get("/api/thread", headers={"X-Forwarded-Host": "127.0.0.1:8000"}).status_code == 200
        assert ledger.kv_get("public_base_url") == "https://demo.continuum.example"


def test_skill_provenance_supplies_the_exploration_baseline_and_guidance(app_data, monkeypatch):
    from continuum.models import RunMetrics

    app, ledger = app_data
    explore = ledger.create_task(thread_id="web:owner", channel="web", text="Renew", mode="explore")
    replay = ledger.create_task(
        thread_id="web:owner",
        channel="web",
        text="Renew again",
        mode="replay",
        skill="renew_permit",
        skill_version=1,
    )
    hint, _ = ledger.append_event(
        kind="guidance",
        channel="web",
        author="owner",
        trust="trusted",
        text="Remove the add-on",
        task_id=explore.id,
    )
    first = ledger.record_run(
        task_id=explore.id, metrics=RunMetrics(mode="explore", seconds=90, verified=True)
    )
    latest = ledger.record_run(
        task_id=replay.id,
        skill="renew_permit",
        skill_version=1,
        metrics=RunMetrics(mode="replay", seconds=12, verified=True),
    )
    ledger.insert_skill(
        name="renew_permit",
        version=1,
        site="demo-city-permits",
        trigger="renew permit",
        params_schema={},
        verify={},
        effect_template=None,
        code_path="",
        code_sha="",
        learned_from={"tasks": [explore.id]},
        status="active",
    )

    async def evaluate(name, version):
        assert (name, version) == ("renew_permit", 1)
        return {
            "cases_total": 1,
            "baseline": [{"passed": True}],
            "candidate": [{"passed": True}],
            "url": "https://trace.example/eval",
        }

    monkeypatch.setitem(sys.modules, "continuum.learn", SimpleNamespace(evaluate=evaluate))
    with TestClient(app) as client:
        login(client)
        run_data = client.get("/api/runs?skill=renew_permit").json()
        assert run_data["first"]["id"] == first.id
        assert run_data["latest"]["id"] == latest.id
        assert client.get("/api/skills").json()["skills"][0]["stats"]["first_seconds"] == 90
        response = client.post("/api/skills/renew_permit/eval").json()
        assert response["ok"] is True and response["url"] == "https://trace.example/eval"
        assert "1/1" in response["summary"]
        skill = client.get("/api/skills/renew_permit").json()
        assert skill["guidance"] == [{"id": hint.id, "text": "Remove the add-on"}]
        assert skill["eval"]["url"] == "https://trace.example/eval"


def test_web_answer_after_restart_requeues_parked_task(app_data):
    from continuum.models import Effect, NeedsYouCard, NeedsYouOption

    app, ledger = app_data
    with TestClient(app) as client:
        login(client)
        task = ledger.create_task(thread_id="web:owner", channel="web", text="Renew", state="needs_you")
        effect = Effect(site="demo-city-permits", object="permit", object_id="P-1001", action="renew")
        question = ledger.open_question(
            task_id=task.id,
            thread_id=task.thread_id,
            card=NeedsYouCard(
                task_id=task.id,
                kind="approval",
                question="Approve?",
                effect_hash=effect.effect_hash(),
                options=[NeedsYouOption(label="Approve"), NeedsYouOption(label="Reject")],
            ),
        )
    reopened = Ledger(ledger.path)
    set_ledger(reopened)
    try:
        with TestClient(app) as client:
            login(client)
            response = client.post(f"/api/questions/{question.id}/answer", json={"option_index": 0})
            assert response.status_code == 200
            assert response.json()["question"]["answer"]["effect_hash"] == effect.effect_hash()
            assert reopened.claim_next_queued().id == task.id
    finally:
        set_ledger(ledger)
        reopened.close()


def test_running_task_keeps_its_attempt_start_and_hides_finished_viewer(app_data, monkeypatch):
    from continuum import ledger as ledger_module

    app, ledger = app_data
    with TestClient(app) as client:
        login(client)
        monkeypatch.setattr(ledger_module, "now_ms", lambda: 5_000)
        task = ledger.create_task(thread_id="web:owner", channel="web", text="Check permits")
        ledger.claim_next_queued()
        monkeypatch.setattr(ledger_module, "now_ms", lambda: 10_000)
        ledger.update_task(task.id, viewer_url="https://example.test/watch")
        monkeypatch.setattr(main, "now_ms", lambda: 11_500)
        running = client.get("/api/tasks").json()["tasks"][0]
        assert running["started_at"] == 5_000
        assert running["metrics"]["seconds"] == 6.5
        assert running["has_viewer"] is True

        ledger.transition(task.id, "running", "verifying")
        ledger.finish(task.id, "done", Receipt(verified=True))
        finished = client.get("/api/tasks").json()["tasks"][0]
        assert finished["has_viewer"] is False


def test_default_app_starts_with_real_local_services_and_public_practice(tmp_path, monkeypatch):
    from continuum import runner, telemetry

    settings = Settings(_env_file=None, continuum_data_dir=tmp_path)
    store = Ledger(settings.db_path)
    set_ledger(store)
    for module in (main, main.vertical, runner, telemetry):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    main.vertical.load_vertical.cache_clear()
    try:
        with TestClient(main.create_app()) as client:
            me = client.get("/api/me").json()
            assert me["browser"] == "local" and me["tracing"] is False
            assert any("TraceRoot disabled" in warning for warning in me["warnings"])
            assert any("web channel only" in warning for warning in me["warnings"])
            assert "Task runner is unavailable." not in me["warnings"]
            assert client.get("/practice/login").status_code == 200
            assert client.get("/").status_code == 200
    finally:
        main.vertical.load_vertical.cache_clear()
        set_ledger(None)
        store.close()
