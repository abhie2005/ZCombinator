"""Learner tests with a real ledger and deterministic model/browser boundaries."""
from __future__ import annotations

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from continuum import learn, llm, telemetry
from continuum.ledger import Ledger, set_ledger
from continuum.models import CommitResult, Effect, NavResult, RunMetrics, SkillSpec, VerifySpec

EFFECT = Effect(
    site="demo-city-permits", object="permit", object_id="P-1001", action="renew",
    to="renewed", amount_minor=7500, currency="USD", extras={"months": "3"},
)
VERIFY = VerifySpec(
    goto="/permits/P-1001", expect_text=["Permit P-1001", "Renewed"],
    confirmation_regex="CONF-[A-Z0-9]{6}",
)
PARAM_SCHEMA = {
    "type": "object",
    "properties": {"permit_id": {"type": "string"}, "months": {"type": "integer"}},
    "required": ["permit_id", "months"],
}
CODE = """async def run(ctx, permit_id, months):
    ctx.step("open permits")
    await ctx.goto("/permits")
    await ctx.expect(text=permit_id)

    ctx.step("open renewal")
    await ctx.click(role="link", name=f"Renew {permit_id}")
    await ctx.expect(text=permit_id)

    ctx.step("set duration")
    # guidance {guidance_id}
    await ctx.choose("Duration", str(months))
    await ctx.check("Priority mailing", False)

    ctx.step("submit renewal")
    return await ctx.commit(EFFECT, role="button", name="Pay and renew", verify=VERIFY)
"""


@pytest.fixture
def ledger(local_settings):
    obj = Ledger(":memory:")
    set_ledger(obj)
    yield obj
    set_ledger(None)
    obj.close()


def action(ledger, task, op, intent, **meta):
    return ledger.append_event(
        kind="action", author="browser", channel="browser", trust="tainted",
        task_id=task.id, text=op,
        meta={"op": op, "intent": intent, "ok": True, "mode": "explore", **meta},
    )[0]


def done_task(ledger, *, replay=False, repairs=0):
    task = ledger.create_task(
        thread_id="web:owner", channel="web", text="Renew parking permit P-1001 for 3 months",
        params={"permit_id": "P-1001", "months": 3}, mode="replay" if replay else "explore",
        skill="renew_parking_permit" if replay else None, skill_version=1 if replay else None,
    )
    ledger.transition(task.id, "queued", "running")
    ledger.transition(task.id, "running", "verifying", effect=EFFECT)
    ledger.transition(task.id, "verifying", "done")
    ledger.record_run(
        task_id=task.id, skill=task.skill, skill_version=task.skill_version,
        metrics=RunMetrics(mode=task.mode, verified=True, repairs=repairs),
    )
    return task


def source_events(ledger, task):
    action(ledger, task, "goto", "open permits", fp_before="login", fp_after="list")
    action(ledger, task, "choose", "set duration", value_source="param", value_param="months")
    guidance, _ = ledger.append_event(
        kind="guidance", author="owner", channel="web", trust="trusted",
        task_id=task.id, text="Always untick priority mailing.",
    )
    action(ledger, task, "commit", "submit renewal", effect=EFFECT.model_dump(), verify=VERIFY.model_dump())
    return CODE.replace("{guidance_id}", guidance.id), guidance.id


@pytest.fixture
def runtime(monkeypatch, tmp_path):
    from continuum import memory, runner, skills

    fake = SimpleNamespace(code={}, spec={}, executed=[], bump_count=0, scenario=None)

    def save_version(spec, code):
        key = (spec.name, spec.version)
        fake.code[key] = code
        fake.spec[key] = spec
        path = tmp_path / f"{spec.name}-{spec.version}.py"
        path.write_text(code)
        return str(path), hashlib.sha256(code.encode()).hexdigest()

    @asynccontextmanager
    async def open_ctx(*, task, mode, dry_run, site_key=None, stage_allow=None):
        assert mode == "dry_run"
        assert dry_run
        assert site_key == EFFECT.site
        yield SimpleNamespace(metrics=RunMetrics(mode="dry_run"), task=task, last_commit=None)

    async def execute(name, version, ctx, params):
        fake.executed.append(params)
        match fake.scenario:
            case "error" if params["months"] == 6:
                raise RuntimeError("step failed")
            case "nav" if params["months"] == 6:
                ctx.metrics.nav_llm_calls += 1
            case "repair" if params["months"] == 6:
                ctx.metrics.repairs += 1
        case_effect = EFFECT.model_copy(update={"object_id": params["permit_id"]})
        if fake.scenario == "wrong_effect" and params["months"] == 6:
            case_effect = EFFECT
        ctx.metrics.reached_commit = True
        ctx.last_commit = CommitResult(
            effect=case_effect, verify=VERIFY, business_key=case_effect.business_key(),
            dry_run=True, matches=not (fake.scenario == "unmatched" and params["months"] == 6),
        )
        return NavResult(commit=ctx.last_commit)

    def bump_epoch():
        fake.bump_count += 1

    monkeypatch.setattr(skills, "save_version", save_version)
    monkeypatch.setattr(skills, "load_spec", lambda name, version: fake.spec[name, version])
    monkeypatch.setattr(skills, "execute", execute)
    monkeypatch.setattr(runner, "open_ctx", open_ctx)
    monkeypatch.setattr(memory, "bump_epoch", bump_epoch)
    monkeypatch.setattr(memory, "zone1", lambda view: "")
    return fake


def fake_compile(monkeypatch, *codes):
    proposals = iter(codes)
    calls = []

    async def structured(role, messages, schema, *, name, **kwargs):
        calls.append((role, messages, name))
        return schema(
            code=next(proposals), notes="Compiled from actions",
            skill=SkillSpec(
                name="renew_parking_permit", site=EFFECT.site, trigger="renew a parking permit",
                params=PARAM_SCHEMA, verify={}, effect_template={}, stage_allow=["Pay and renew"],
            ),
        )

    monkeypatch.setattr(llm, "structured", structured)
    return calls


def test_waste_report_counts_repeated_visits_and_failed_actions(ledger):
    task = done_task(ledger)
    action(ledger, task, "goto", "find permit", fp_before="first", fp_after="second", ms=120)
    action(ledger, task, "click", "find permit", fp_before="second", fp_after="second", ms=130, ok=False)
    action(ledger, task, "click", "go back", fp_before="second", fp_after="first", ms=750)
    action(ledger, task, "goto", "find permit", fp_before="first", fp_after="second", ms=200)

    result = learn.waste_report(task.id)

    assert result["repeated_fingerprints"] == 2
    assert result["failed_executes"] == 1
    assert result["backtracks"] == 2
    assert result["steps_per_intent"] == {"find permit": 3, "go back": 1}
    assert result["seconds_per_step"] == [0.12, 0.13, 0.75, 0.2]


async def test_compile_retries_lint_then_promotes_validated_skill(ledger, runtime, monkeypatch):
    task = done_task(ledger)
    code, guidance_id = source_events(ledger, task)
    calls = fake_compile(monkeypatch, 'import os\n' + code, code)

    result = await learn.learn_from_task(task.id)

    row = ledger.active_skill("renew_parking_permit")
    assert result["status"] == "active"
    assert row is not None and row.version == 1 and row.level == "L2"
    assert row.learned_from["source"] == "local"
    assert row.learned_from["guidance_event_ids"] == [guidance_id]
    assert row.effect_template == {
        "site": EFFECT.site, "object": "permit", "object_id": "{permit_id}",
        "action": "renew", "to": "renewed", "currency": "USD", "extras": {"months": "{months}"},
    }
    assert row.verify["goto"] == "/permits/{permit_id}"
    assert row.verify["expect_text"] == ["Permit {permit_id}", "Renewed"]
    assert row.verify["confirmation_regex"] == VERIFY.confirmation_regex
    assert runtime.spec[row.name, row.version].stage_allow == []
    assert row.validation["passed"]
    assert len(ledger.list_runs(skill=row.name, modes=["dry_run"])) == 3
    assert runtime.bump_count == 1
    assert len(calls) == 2
    assert all(role == "smart" for role, _, _ in calls)
    assert "lint" in calls[-1][1][-1]["content"].lower()


@pytest.mark.parametrize("failure", ["unmatched", "nav", "repair", "error", "wrong_effect"])
async def test_validation_rejects_if_any_case_is_not_a_clean_match(ledger, runtime, monkeypatch, failure):
    task = done_task(ledger)
    code, _ = source_events(ledger, task)
    fake_compile(monkeypatch, code)
    runtime.scenario = failure

    result = await learn.learn_from_task(task.id)

    row = ledger.get_skill("renew_parking_permit", 1)
    assert result["status"] == "rejected"
    assert row is not None and row.status == "rejected" and row.validation["passed"] is False
    assert len(row.validation["cases"]) == 3
    assert ledger.active_skill(row.name) is None
    assert len(ledger.list_runs(skill=row.name, modes=["dry_run"])) == 3
    assert runtime.bump_count == 0


async def test_rejects_twice_invalid_code_without_executing(ledger, runtime, monkeypatch):
    task = done_task(ledger)
    code, _ = source_events(ledger, task)
    bad = 'import os\n' + code
    fake_compile(monkeypatch, bad, bad)

    result = await learn.learn_from_task(task.id)

    row = ledger.get_skill("renew_parking_permit", 1)
    assert result["status"] == "rejected"
    assert row is not None and not row.validation["passed"]
    assert runtime.executed == []


async def test_l3_requires_two_consecutive_clean_real_replays(ledger, runtime, monkeypatch):
    task = done_task(ledger)
    code, _ = source_events(ledger, task)
    fake_compile(monkeypatch, code)
    await learn.learn_from_task(task.id)
    name = "renew_parking_permit"

    def record(mode="replay", **kwargs):
        ledger.record_run(task_id=None, skill=name, skill_version=1,
                          metrics=RunMetrics(mode=mode, verified=True, **kwargs))
        learn.check_l3(name)
        return ledger.active_skill(name).level

    assert record() == "L2"
    assert record(interventions=1) == "L2"
    assert record() == "L2"
    assert record("dry_run") == "L2"
    assert record() == "L3"
    assert runtime.bump_count == 2


async def test_patch_replaces_only_repaired_step(ledger, runtime, monkeypatch):
    original = done_task(ledger)
    code, _ = source_events(ledger, original)
    fake_compile(monkeypatch, code)
    await learn.learn_from_task(original.id)
    repaired = done_task(ledger, replay=True, repairs=1)
    action(ledger, repaired, "click", "open renewal", mode="replay", ok=False)
    action(ledger, repaired, "click", "open renewal", mode="repair",
           selector_used={"role": "link", "name": "Extend P-1001"})

    async def patch(role, messages, schema, *, name, **kwargs):
        request = json.loads(messages[-1]["content"])
        assert request["previous_code"] == code
        assert request["failed_intent"] == "open renewal"
        assert request["repair_actions"][0]["selector_used"]["name"] == "Extend P-1001"
        return schema(
            replacement='ctx.step("open renewal")\n'
                        'await ctx.click(role="link", name=f"Extend {permit_id}")\n'
                        'await ctx.expect(text=permit_id)',
            notes="Renamed link",
        )

    monkeypatch.setattr(llm, "structured", patch)
    result = await learn.learn_from_task(repaired.id)

    name = "renew_parking_permit"
    assert result["status"] == "active"
    assert runtime.code[name, 2] == code.replace("Renew {permit_id}", "Extend {permit_id}")
    assert ledger.get_skill(name, 1).status == "retired"
    assert ledger.active_skill(name).learned_from["parent_version"] == 1


async def test_trace_fetch_uses_telemetry_retry_and_records_provenance(ledger, runtime, monkeypatch):
    task = done_task(ledger)
    code, _ = source_events(ledger, task)
    ledger.update_task(task.id, trace_id="trace_test")
    calls = fake_compile(monkeypatch, code)

    async def fetch_trace(trace_id, *, retries, delay_s):
        assert (trace_id, retries, delay_s) == ("trace_test", 5, 3.0)
        return {"spans": [{"name": "ctx.choose", "duration": 0.12}]}

    monkeypatch.setattr(telemetry, "fetch_trace", fetch_trace)
    await learn.learn_from_task(task.id)

    assert "ctx.choose" in calls[0][1][-1]["content"]
    row = ledger.active_skill("renew_parking_permit")
    assert row.learned_from["source"] == "traceroot"
    assert row.learned_from["trace_ids"] == ["trace_test"]


async def test_learner_queue_keeps_running_after_error(ledger, monkeypatch):
    first, second = done_task(ledger), done_task(ledger)
    reached_second = asyncio.Event()

    async def learn_task(task_id):
        if task_id == first.id:
            raise RuntimeError("upstream unavailable")
        assert task_id == second.id
        reached_second.set()

    monkeypatch.setattr(learn, "learn_from_task", learn_task)
    learner = learn.Learner()
    learner.enqueue(first.id)
    learner.enqueue(second.id)
    worker = asyncio.create_task(learner.loop())
    try:
        await asyncio.wait_for(reached_second.wait(), timeout=2)
    finally:
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker

    notes = ledger.events_for_task(first.id, ["note"])
    assert len(notes) == 1
    assert notes[0].meta["status"] == "error"


async def test_compile_skips_undone_paths_and_redacts_export(ledger, runtime, monkeypatch):
    task = done_task(ledger)
    ledger.update_task(task.id, notte_session_id="synthetic-session")
    action(ledger, task, "click", "Open wrong page", fp_before="login", fp_after="wrong")
    action(ledger, task, "goto", "Back to sign-in", fp_before="wrong", fp_after="login")
    action(ledger, task, "click", "Fail to open permit", ok=False)
    action(ledger, task, "check", "Undone repair", mode="repair", undone=True)
    code, _ = source_events(ledger, task)
    calls = fake_compile(monkeypatch, code)
    monkeypatch.setattr(learn, "secrets_for_site", lambda site: {"site.password": "fixture-value-only"})

    async def notte_reference(session_id):
        assert session_id == "synthetic-session"
        return 'fill("Password", "fixture-value-only")'

    monkeypatch.setattr(learn, "_notte_reference", notte_reference)

    await learn.learn_from_task(task.id)

    evidence = json.loads(calls[0][1][-1]["content"])
    intents = [item["intent"] for item in evidence["successful_actions"]]
    assert intents == ["open permits", "set duration", "submit renewal"]
    assert evidence["notte_reference"] == 'fill("Password", "[redacted]")'


@pytest.mark.parametrize("grounded", [True, False])
async def test_read_only_validation_requires_an_independently_grounded_read(
    ledger, runtime, monkeypatch, grounded,
):
    from continuum import skills, verify
    from continuum.models import Receipt

    task = ledger.create_task(
        thread_id="web:owner", channel="web", mode="explore", text="Check permit P-1001",
        params={"permit_id": "P-1001"},
    )
    ledger.transition(task.id, "queued", "running")
    ledger.transition(task.id, "running", "verifying")
    ledger.finish(task.id, "done", Receipt(verified=True, source_url="/permits/P-1001", answer="Active"))
    action(ledger, task, "read", "read permit", url_after="/permits/P-1001")

    async def compile_read(role, messages, schema, *, name, **kwargs):
        return schema(
            code='async def run(ctx, permit_id):\n'
                 '    ctx.step("Read permit status")\n'
                 '    await ctx.goto(f"/permits/{permit_id}")\n'
                 '    await ctx.expect(text=permit_id)\n'
                 '    return await ctx.read({"answer": "str", "quote": "str"}, "Read the status")\n',
            skill=SkillSpec(name="read_permit", site=EFFECT.site, trigger="check permit status", verify={}),
            notes="Read current permit status",
        )

    async def execute(name, version, ctx, params):
        return NavResult(read_only=True, answer="Active", quote="Status: Active", verify_spec=VERIFY)

    async def verify_read(ctx, effect, spec, *, quote, answer):
        assert effect is None and quote == "Status: Active" and answer == "Active"
        return Receipt(verified=grounded)

    monkeypatch.setattr(llm, "structured", compile_read)
    monkeypatch.setattr(skills, "execute", execute)
    monkeypatch.setattr(verify, "run", verify_read)

    result = await learn.learn_from_task(task.id)

    assert result["status"] == ("active" if grounded else "rejected")
    assert result["validation"]["cases_total"] == 1
    assert result["validation"]["cases"][0]["read_grounded"] is grounded
    assert result["validation"]["commit_matches"] is False


async def test_evaluate_compares_same_cases_locally(ledger, runtime, monkeypatch):
    from continuum import navigator, skills

    task = done_task(ledger)
    code, _ = source_events(ledger, task)
    fake_compile(monkeypatch, code)
    await learn.learn_from_task(task.id)
    runtime.executed.clear()
    explored = []

    async def explore(ctx, goal, params):
        explored.append(params)
        ctx.metrics.nav_llm_calls += 9
        return await skills.execute("renew_parking_permit", 1, ctx, params)

    monkeypatch.setattr(navigator, "explore", explore)

    result = await learn.evaluate("renew_parking_permit", 1)

    assert result["ok"] and result["source"] == "local" and result["url"] is None
    assert explored == runtime.executed[3:]
    assert [case["case"] for case in result["baseline"]] == [case["case"] for case in result["candidate"]]
    assert all(case["nav_llm_calls"] == 9 and case["effect_matches"] for case in result["baseline"])
    assert all(case["nav_llm_calls"] == 0 and case["effect_matches"] for case in result["candidate"])


async def test_traceroot_reports_two_arms_with_code_scores(monkeypatch, local_settings):
    import traceroot.eval as eval_sdk

    published = {}
    dataset_sync = eval_sdk.FakeDatasetSync()

    class Transport(eval_sdk.FakeTransport):
        def __init__(self, dataset_id, *, candidate_version, dataset_version_id, **kwargs):
            super().__init__()
            self.run_id = f"run_{candidate_version}"
            self.items = []
            assert dataset_id and dataset_version_id
            published[candidate_version] = self

        def record_item_result(self, run, item_result):
            self.items.append(item_result)

        def finish_run(self, run, status=None, emitted_metrics=None):
            return eval_sdk.UploadState(dashboard_url=f"https://traceroot.example/{self.run_id}")

    monkeypatch.setattr(eval_sdk, "PlatformDatasetSync", lambda **kwargs: dataset_sync)
    monkeypatch.setattr(eval_sdk, "PlatformTransport", Transport)
    common = {
        "reached_commit": True, "effect_matches": True, "trace_id": None,
        "case": "source", "params": {"permit_id": "P-1001"},
    }
    baseline = [{**common, "nav_llm_calls": 8, "seconds": 2.4}]
    candidate = [{**common, "nav_llm_calls": 0, "seconds": 0.3}]

    result = await learn._publish_evaluation("renew_parking_permit", 1, baseline, candidate)

    assert result == {
        "source": "traceroot", "baseline_url": "https://traceroot.example/run_explore",
        "url": "https://traceroot.example/run_v1",
    }
    scores = {
        name: {score.name: score.value for score in transport.items[0].scores}
        for name, transport in published.items()
    }
    assert scores == {
        "explore": {"reached_commit": True, "effect_matches": True, "nav_llm_calls": 8, "seconds": 2.4},
        "v1": {"reached_commit": True, "effect_matches": True, "nav_llm_calls": 0, "seconds": 0.3},
    }
    assert all(item.input == {"index": 0} for transport in published.values() for item in transport.items)
