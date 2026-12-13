import re
import sys
from types import SimpleNamespace

import pytest

from continuum import front, llm
from continuum.ledger import Ledger, set_ledger
from continuum.models import Effect, NeedsYouCard, NeedsYouOption, Receipt, RouterOutput


@pytest.fixture
def front_ledger(local_settings, monkeypatch):
    ledger = Ledger(local_settings.db_path)
    set_ledger(ledger)
    monkeypatch.setattr(front, "get_settings", lambda: local_settings)
    monkeypatch.setitem(sys.modules, "continuum.ctx", SimpleNamespace(deliver_answer=lambda *_: False))
    yield ledger
    set_ledger(None)
    ledger.close()


def approval(ledger, *, state="needs_you"):
    task = ledger.create_task(thread_id="web:owner", channel="web", text="Renew", state=state)
    effect = Effect(
        site="demo-city-permits",
        object="permit",
        object_id="P-1001",
        action="renew",
        amount_minor=7500,
        currency="USD",
    )
    ledger.update_task(task.id, effect=effect)
    card = NeedsYouCard(
        task_id=task.id,
        question="Pay $75?",
        kind="approval",
        effect_hash=effect.effect_hash(),
        effect=effect,
        options=[NeedsYouOption(label=label) for label in ("Approve", "Reject")],
    )
    return task, ledger.open_question(task_id=task.id, thread_id=task.thread_id, card=card)


async def test_approval_bound_to_hash_and_parked_task_requeued(front_ledger):
    task, question = approval(front_ledger)
    answered = await front.answer_question(question.id, option_index=0)
    assert answered.answer.approved is True
    assert answered.answer.effect_hash == question.card.effect_hash
    assert front_ledger.approval_for(task.id, "different hash") is None
    assert front_ledger.get_task(task.id).state == "queued"
    assert front_ledger.get_event(answered.answer_event_id).trust == "trusted"


async def test_approval_free_text_rejects_and_records_guidance_before_delivery(front_ledger, monkeypatch):
    task, question = approval(front_ledger)

    def deliver(question_id, answer):
        assert question_id == question.id
        assert front_ledger.events_for_task(task.id, ["guidance"])[0].text == "Remove the add-on"
        assert answer.approved is False
        return True

    monkeypatch.setitem(sys.modules, "continuum.ctx", SimpleNamespace(deliver_answer=deliver))
    answered = await front.answer_question(question.id, text="Remove the add-on")
    assert answered.answer.text == "Remove the add-on"
    assert front_ledger.get_task(task.id).state == "needs_you"


async def test_answer_opens_next_pending_card(front_ledger):
    task, question = approval(front_ledger)
    other = front_ledger.create_task(thread_id=task.thread_id, channel="web", text="Read", state="needs_you")
    card = NeedsYouCard(task_id=other.id, question="Which permit?", kind="guidance")
    front_ledger.kv_set(f"pending_card:{other.id}", card.model_dump_json())

    await front.answer_question(question.id, option_index=1)

    assert front_ledger.open_question_for_thread(task.thread_id).card == card
    assert front_ledger.kv_get(f"pending_card:{other.id}") is None


async def test_router_status_uses_ledger_and_checks_open_question_first(front_ledger, monkeypatch):
    task, question = approval(front_ledger)

    async def structured(role, messages, schema, **_):
        assert role == "smart"
        assert schema is RouterOutput
        assert question.id in messages[-1]["content"]
        assert task.id in messages[-1]["content"]
        return RouterOutput(intent="status", reply="invented status")

    monkeypatch.setattr(llm, "structured", structured)
    routed = await front.handle_inbound(
        channel="web", thread_id=task.thread_id, author="owner", text="How are my tasks going?", is_owner=True
    )
    assert routed["routed"] == {"intent": "status", "task_id": None}
    reply = front_ledger.thread_messages(task.thread_id)[-1].text
    assert "needs you" in reply.lower()
    assert "invented status" not in reply
    assert front_ledger.get_question(question.id).status == "open"


async def test_owner_can_supply_several_missing_parameters_without_early_queue(front_ledger, monkeypatch):
    async def structured(*_, **__):
        return RouterOutput(intent="new_task", missing=["permit_id", "months"])

    monkeypatch.setattr(llm, "structured", structured)
    result = await front.handle_inbound(
        channel="web", thread_id="web:owner", author="owner", text="Renew my permit", is_owner=True
    )
    task_id = result["routed"]["task_id"]
    first = front_ledger.open_question_for_thread("web:owner")
    await front.answer_question(first.id, text="P-1001")
    assert front_ledger.get_task(task_id).state == "needs_you"
    second = front_ledger.open_question_for_thread("web:owner")
    await front.answer_question(second.id, text="3")
    task = front_ledger.get_task(task_id)
    assert task.state == "queued"
    assert task.params == {"permit_id": "P-1001", "months": "3"}


async def test_report_lists_each_receipt_confirmation_and_strips_unbacked_tokens(front_ledger):
    task, _ = approval(front_ledger)
    front_ledger.transition(task.id, "needs_you", "running")
    front_ledger.transition(task.id, "running", "verifying")
    receipt = Receipt(
        verified=True, confirmation="CONF-ABC123", evidence_span="Paid", source_url="https://example.test"
    )
    earlier = Receipt(verified=True, confirmation="CONF-DEF456")
    front_ledger.append_event(
        kind="receipt",
        channel="system",
        author="agent",
        trust="trusted",
        text="",
        task_id=task.id,
        meta=earlier.model_dump(mode="json"),
    )
    front_ledger.update_task(
        task.id,
        effect=Effect(site="demo-city-permits", object="permit", object_id="CONF-FAKE00", action="renew"),
    )
    front_ledger.finish(task.id, "done", receipt)

    await front.report(task.id)

    message = front_ledger.thread_messages(task.thread_id)[-1].text
    assert set(re.findall(r"CONF-[A-Z0-9]+", message)) == {"CONF-ABC123", "CONF-DEF456"}
    assert f"/t/{task.id}" in message


@pytest.mark.parametrize("option_index, expected_items", [(0, 1), (1, 0)])
async def test_remember_only_yes_activates_a_rule_with_owner_provenance(
    front_ledger,
    monkeypatch,
    option_index,
    expected_items,
):
    task, question = approval(front_ledger)
    await front.answer_question(question.id, option_index=0)
    front_ledger.claim_next_queued()
    front_ledger.transition(task.id, "running", "verifying")
    front_ledger.finish(task.id, "done", Receipt(verified=True, confirmation="CONF-ABC123"))

    async def structured(_role, _messages, schema, **_):
        return schema.model_validate(
            {
                "rule": {
                    "id": "small_renewals",
                    "decision": "allow",
                    "when": {"object": "permit", "action": "renew", "amount_minor": {"lte": 10000}},
                }
            }
        )

    monkeypatch.setattr(llm, "structured", structured)
    await front.propose_remember(task.id)
    remember = front_ledger.open_question_for_thread(task.thread_id)
    assert remember.card.kind == "remember_rule"
    assert front_ledger.active_items("rule") == []
    answer = await front.answer_question(remember.id, option_index=option_index)

    items = front_ledger.active_items("rule")
    assert len(items) == expected_items
    if items:
        assert answer.answer_event_id in items[0].source_event_ids
        assert answer.answer_event_id in items[0].body["source"]
        assert int(front_ledger.kv_get("l0_epoch")) > 0
    else:
        assert front_ledger.kv_get("l0_epoch") is None


async def test_a_completion_report_proposes_remembering_a_confirmed_effect(front_ledger, monkeypatch):
    task, question = approval(front_ledger)
    await front.answer_question(question.id, option_index=0)
    front_ledger.claim_next_queued()
    front_ledger.transition(task.id, "running", "verifying")
    front_ledger.finish(task.id, "done", Receipt(verified=True, confirmation="CONF-ABC123"))

    async def structured(_role, _messages, schema, **_):
        return schema.model_validate(
            {
                "rule": {
                    "id": "small_renewals",
                    "decision": "allow",
                    "when": {"object": "permit", "action": "renew", "amount_minor": {"lte": 10000}},
                }
            }
        )

    monkeypatch.setattr(llm, "structured", structured)
    await front.report(task.id)
    assert front_ledger.open_question_for_thread(task.thread_id).card.kind == "remember_rule"


async def test_router_cannot_convert_approval_free_text_to_approve(front_ledger, monkeypatch):
    task, question = approval(front_ledger)

    async def structured(*_, **__):
        return RouterOutput(intent="answer", answer_option_index=0)

    monkeypatch.setattr(llm, "structured", structured)
    await front.handle_inbound(
        channel="web", thread_id=task.thread_id, author="owner", text="Remove the add-on", is_owner=True
    )
    answer = front_ledger.get_question(question.id).answer
    assert answer.approved is False
    assert answer.text == "Remove the add-on"


async def test_replay_parameter_is_coerced_and_recalled_before_asking(front_ledger, monkeypatch):
    from continuum.models import RouterParam

    skill = front_ledger.insert_skill(
        name="renew_permit",
        version=2,
        site="demo-city-permits",
        trigger="renew",
        params_schema={
            "type": "object",
            "required": ["permit_id", "months"],
            "properties": {"permit_id": {"type": "string"}, "months": {"type": "integer"}},
        },
        verify={},
        effect_template=None,
        code_path="",
        code_sha="",
        learned_from={},
        status="active",
    )
    known, _ = front_ledger.append_event(
        kind="msg_in",
        author="owner",
        channel="web",
        trust="trusted",
        text="My permit id is P-1001",
        meta={"thread_id": "web:owner"},
    )
    front_ledger.put_item(
        kind="preference",
        key="param.permit_id",
        body={"value": "P-1001"},
        status="active",
        source_event_ids=[known.id],
    )

    async def structured(*_, **__):
        return RouterOutput(
            intent="new_task",
            skill=skill.name,
            params=[
                RouterParam(name="months", value="3"),
            ],
        )

    monkeypatch.setattr(llm, "structured", structured)
    result = await front.handle_inbound(
        channel="web", thread_id="web:owner", author="owner", text="Renew my permit", is_owner=True
    )
    task = front_ledger.get_task(result["routed"]["task_id"])
    assert task.params == {"permit_id": "P-1001", "months": 3}
    assert (task.mode, task.skill_version, task.state) == ("replay", 2, "queued")


async def test_unverified_report_states_the_gap(front_ledger):
    task = front_ledger.create_task(thread_id="web:owner", channel="web", text="Renew")
    front_ledger.claim_next_queued()
    front_ledger.transition(task.id, "running", "verifying")
    front_ledger.finish(task.id, "unverified", Receipt(verified=False, gap="Fresh page had no receipt."))

    await front.report(task.id)

    message = front_ledger.thread_messages(task.thread_id)[-1].text
    assert message.startswith("⚠️")
    assert "Fresh page had no receipt." in message
