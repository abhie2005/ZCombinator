import asyncio
import sys
from types import SimpleNamespace

import pytest

from continuum.browser.base import Session
from continuum.errors import NeedsYou
from continuum.ledger import Ledger
from continuum.models import NavResult, Receipt, VerifySpec


class FakeBrowser:
    def __init__(self):
        self.started = []
        self.stopped = []

    async def start(self, task_id, base_url):
        session = Session("browser-id", task_id, "notte", base_url, viewer_url="https://viewer.invalid")
        self.started.append(session)
        return session

    async def stop(self, session):
        session.closed = True
        self.stopped.append(session)

    async def replay_url(self, session):
        assert session.closed
        return "https://replay.invalid/"


@pytest.fixture
def runner_env(monkeypatch, tmp_path):
    from continuum import runner

    ledger = Ledger(tmp_path / "runner.db")
    browser = FakeBrowser()
    side_effects = []
    monkeypatch.setattr(runner, "get_ledger", lambda: ledger)
    monkeypatch.setattr(runner.browser_base, "get_browser", lambda: browser)
    monkeypatch.setattr(runner.vertical, "secrets_for_site", lambda key: {f"{key}.test": "test-value"})
    monkeypatch.setattr(runner.telemetry, "init", lambda: False)

    class FakeCtx(SimpleNamespace):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            if self.metrics is None:
                from continuum.models import RunMetrics

                self.metrics = RunMetrics(mode=self.mode)

    async def report(task_id):
        assert ledger.runs_for_task(task_id)
        side_effects.append(("report", task_id))

    def check_l3(skill):
        assert ledger.list_runs(skill=skill)
        side_effects.append(("check_l3", skill))

    def enqueue(task_id):
        assert ledger.runs_for_task(task_id)
        side_effects.append(("enqueue", task_id))

    monkeypatch.setitem(sys.modules, "continuum.ctx", SimpleNamespace(Ctx=FakeCtx))
    monkeypatch.setitem(sys.modules, "continuum.front", SimpleNamespace(report=report))
    monkeypatch.setitem(
        sys.modules,
        "continuum.learn",
        SimpleNamespace(check_l3=check_l3, get_learner=lambda: SimpleNamespace(enqueue=enqueue)),
    )
    yield runner, ledger, browser, side_effects
    ledger.close()


def create(ledger, state="queued", **kwargs):
    return ledger.create_task(
        thread_id="web:owner", channel="web", text="Check permit", state=state, **kwargs
    )


async def test_replay_records_run_before_checking_level_and_enqueuing(runner_env, monkeypatch):
    runner, ledger, browser, side_effects = runner_env
    create(ledger, mode="replay", skill="check-permit", skill_version=2)
    task = ledger.claim_next_queued()

    async def execute(name, version, ctx, params):
        assert (name, version, params) == ("check-permit", 2, {})
        assert len(ctx.session.secrets) == 1
        return NavResult(
            read_only=True, verify_spec=VerifySpec(goto="/"), answer="Active", quote="Status: Active"
        )

    async def verify(ctx, effect, spec, *, quote, answer):
        assert ledger.get_task(task.id).state == "verifying"
        assert quote == "Status: Active"
        return Receipt(verified=True, answer=answer)

    monkeypatch.setitem(
        sys.modules,
        "continuum.skills",
        SimpleNamespace(
            execute=execute,
            load_spec=lambda *args: SimpleNamespace(site="demo-city-permits", stage_allow=[]),
        ),
    )
    monkeypatch.setitem(sys.modules, "continuum.verify", SimpleNamespace(run=verify))
    await runner.Runner().run_attempt(task)
    saved = ledger.get_task(task.id)
    assert saved.state == "done" and saved.viewer_url == "https://viewer.invalid"
    assert saved.notte_session_id == "browser-id"
    assert ledger.get_receipt(task.id).replay_url == "https://replay.invalid/"
    assert len(browser.stopped) == 1
    assert side_effects.index(("check_l3", "check-permit")) < side_effects.index(("enqueue", task.id))
    assert ("report", task.id) in side_effects


async def test_needs_you_parks_attempt_and_closes_session(runner_env, monkeypatch):
    from continuum import navigator

    runner, ledger, browser, side_effects = runner_env
    create(ledger)
    task = ledger.claim_next_queued()

    async def explore(ctx, goal, params):
        ledger.transition(task.id, "running", "needs_you")
        raise NeedsYou("q1")

    monkeypatch.setattr(navigator, "explore", explore)
    await runner.Runner().run_attempt(task)
    assert ledger.get_task(task.id).state == "needs_you"
    assert len(browser.stopped) == 1
    assert ledger.runs_for_task(task.id)[0].verified is None
    assert side_effects == [("report", task.id)]


async def test_startup_recovers_interrupted_work_and_preserves_parked_tasks(runner_env):
    runner, ledger, _, _ = runner_env
    create(ledger)
    interrupted = ledger.claim_next_queued()
    create(ledger)
    verifying = ledger.claim_next_queued()
    ledger.transition(verifying.id, "running", "verifying")
    parked = create(ledger, "needs_you")
    worker = runner.Runner()
    await worker.start()
    await worker.stop()
    assert ledger.get_task(parked.id).state == "needs_you"
    for task in (interrupted, verifying):
        saved = ledger.get_task(task.id)
        assert saved.state == "failed"
        assert saved.error == "interrupted by restart"


async def test_dry_run_accepts_unsaved_task(runner_env):
    runner, ledger, browser, _ = runner_env
    unsaved = create(ledger).model_copy(update={"id": "dry-test"})
    async with runner.open_ctx(task=unsaved, mode="dry_run", dry_run=True) as ctx:
        assert ctx.dry_run and ctx.task.id == "dry-test"
        assert len(ctx.session.secrets) == 1
    assert ledger.get_task("dry-test") is None
    assert browser.started == browser.stopped


async def test_running_cancellation_stops_browser_and_records_attempt(runner_env, monkeypatch):
    from continuum import navigator

    runner, ledger, browser, _ = runner_env
    started = asyncio.Event()

    async def run_until_cancelled(ctx, goal, params):
        started.set()
        await asyncio.Future()

    monkeypatch.setattr(navigator, "explore", run_until_cancelled)
    task = create(ledger)
    worker = runner.Runner()
    await worker.start()
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        assert worker.cancel(task.id)
    finally:
        await worker.stop()
    assert ledger.get_task(task.id).state == "cancelled"
    assert browser.started == browser.stopped
    assert len(ledger.runs_for_task(task.id)) == 1
