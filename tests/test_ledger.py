"""AC1: ledger transitions + one open question per thread (no network)."""
import sqlite3

import pytest

from continuum.errors import IllegalTransition
from continuum.ledger import Ledger
from continuum.models import Answer, Effect, NeedsYouCard, NeedsYouOption, RunMetrics


@pytest.fixture
def L(tmp_path):
    return Ledger(tmp_path / "t.db")


def _task(L, thread="web:owner"):
    return L.create_task(thread_id=thread, channel="web", text="renew P-1001", params={"permit_id": "P-1001"})


def test_happy_path_transitions(L):
    t = _task(L)
    assert t.state == "queued" and t.id.startswith("t_")
    t = L.claim_next_queued()
    assert t.state == "running" and t.attempt == 1
    L.transition(t.id, "running", "needs_you")
    L.transition(t.id, "needs_you", "running")
    L.transition(t.id, "running", "verifying")
    from continuum.models import Receipt

    t = L.finish(t.id, "done", Receipt(verified=True, confirmation="CONF-ABC123", evidence_span="CONF-ABC123"))
    assert t.state == "done"
    assert L.get_receipt(t.id).confirmation == "CONF-ABC123"


@pytest.mark.parametrize("frm,to", [("queued", "done"), ("done", "running"), ("queued", "verifying"), ("needs_you", "done")])
def test_illegal_edges_raise(L, frm, to):
    t = _task(L)
    with pytest.raises(IllegalTransition):
        L.transition(t.id, frm, to)


def test_compare_and_set(L):
    t = _task(L)
    with pytest.raises(IllegalTransition):
        L.transition(t.id, "running", "verifying")  # task is queued, not running


def test_one_open_question_per_thread(L):
    t1, t2 = _task(L), _task(L)
    card = NeedsYouCard(task_id=t1.id, question="Which duration?", kind="guidance",
                        options=[NeedsYouOption(label="3 months")])
    q = L.open_question(task_id=t1.id, thread_id="web:owner", card=card)
    with pytest.raises(sqlite3.IntegrityError):
        L.open_question(task_id=t2.id, thread_id="web:owner", card=card.model_copy(update={"task_id": t2.id}))
    # other threads are independent
    L.open_question(task_id=t2.id, thread_id="photon:space1", card=card.model_copy(update={"task_id": t2.id}))
    L.answer_question(q.id, Answer(question_id=q.id, option_index=0))
    L.open_question(task_id=t2.id, thread_id="web:owner", card=card.model_copy(update={"task_id": t2.id}))


def test_approval_binding(L):
    t = _task(L)
    eff = Effect(site="demo-city-permits", object="permit", object_id="P-1001", action="renew", amount_minor=7500, currency="USD")
    card = NeedsYouCard(task_id=t.id, question="Approve?", kind="approval", effect_hash=eff.effect_hash(), effect=eff)
    q = L.open_question(task_id=t.id, thread_id="web:owner", card=card)
    L.answer_question(q.id, Answer(question_id=q.id, option_index=0, approved=True, effect_hash=eff.effect_hash()))
    assert L.approval_for(t.id, eff.effect_hash()) is not None
    bumped = eff.model_copy(update={"amount_minor": 8000})
    assert L.approval_for(t.id, bumped.effect_hash()) is None
    assert bumped.business_key() == eff.business_key()


def test_events_dedupe_and_fts(L):
    e1, c1 = L.append_event(kind="msg_in", author="owner", channel="web", trust="trusted", text="my plate is 7ABC123",
                            external_ref="m1", meta={"thread_id": "web:owner"})
    e2, c2 = L.append_event(kind="msg_in", author="owner", channel="web", trust="trusted", text="dup", external_ref="m1")
    assert c1 and not c2 and e1.id == e2.id
    hits = L.search_events(["7ABC123"])
    assert hits and hits[0][0].id == e1.id
    assert [m.id for m in L.thread_messages("web:owner")] == [e1.id]


def test_items_versioning(L):
    a = L.put_item(kind="rule", key="rule:x", body={"id": "x"}, source_event_ids=["e_1"], status="active")
    b = L.put_item(kind="rule", key="rule:x", body={"id": "x", "v": 2}, source_event_ids=["e_2"], status="active")
    assert b.version == 2 and b.supersedes == a.id
    assert [i.id for i in L.active_items("rule")] == [b.id]
    with pytest.raises(ValueError):
        L.put_item(kind="fact", key="f", body={}, source_event_ids=[])


def test_commit_reservation_idempotent(L):
    t = _task(L)
    eff = Effect(site="s", object="permit", object_id="P-1", action="renew")
    created, row = L.reserve_commit(business_key=eff.business_key(), task_id=t.id, effect=eff)
    assert created and row["state"] == "reserved"
    created2, row2 = L.reserve_commit(business_key=eff.business_key(), task_id=t.id, effect=eff)
    assert not created2
    L.update_commit(eff.business_key(), "sent")
    assert L.get_commit(eff.business_key())["state"] == "sent"


def test_skills_single_active(L):
    for v in (1, 2):
        L.insert_skill(name="renew", version=v, site="s", trigger="renew", params_schema={}, effect_template={},
                       verify={"goto": "/"}, code_path="x", code_sha="y", learned_from={})
    L.promote_skill("renew", 1)
    L.promote_skill("renew", 2)
    assert L.active_skill("renew").version == 2
    assert L.get_skill("renew", 1).status == "retired"


def test_runs_and_change_events(L):
    seen = []
    L.on_change(lambda k, i: seen.append(k))
    t = _task(L)
    L.record_run(task_id=t.id, metrics=RunMetrics(mode="explore", llm_calls=3, seconds=12.5))
    assert L.runs_for_task(t.id)[0].llm_calls == 3
    assert "task" in seen and "run" in seen
