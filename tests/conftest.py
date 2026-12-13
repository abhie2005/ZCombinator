"""Shared isolated settings, ledger, and practice server fixtures."""

import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI

from continuum.config import get_settings
from continuum.ledger import Ledger, set_ledger
from continuum.vertical import load_vertical


@pytest.fixture
def local_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTINUUM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CONTINUUM_BROWSER", "local")
    monkeypatch.setenv("CONTINUUM_VERTICAL", "practice")
    monkeypatch.setenv("CONTINUUM_SITE_VAULT_PATH", str(tmp_path / "site_vault.json"))
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("TRACEROOT_API_KEY", "")
    get_settings.cache_clear()
    load_vertical.cache_clear()
    yield get_settings()
    load_vertical.cache_clear()
    get_settings.cache_clear()


@pytest.fixture
def ledger(local_settings):
    db = Ledger(local_settings.db_path)
    set_ledger(db)
    try:
        yield db
    finally:
        set_ledger(None)
        db.close()


@pytest.fixture
def live_server():
    from continuum.practice.app import practice_app

    app = FastAPI()
    app.mount("/practice", practice_app)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    pytest.fail("Practice server failed to start")
                time.sleep(0.01)
            yield f"http://127.0.0.1:{port}/practice"
        finally:
            server.should_exit = True
            thread.join(5)
