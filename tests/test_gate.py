import asyncio

import httpx
import pytest
import pytest_asyncio

from continuum import policy
from continuum.browser.local_playwright import LocalPlaywrightBrowser
from continuum.ctx import Ctx, deliver_answer
from continuum.errors import EffectChanged, EffectDenied, GateBlocked, Unrecoverable
from continuum.models import Answer, Effect, Locator, NeedsYouCard, VerifySpec
from continuum.vertical import SiteConfig, secrets_for_site

pytestmark = pytest.mark.browser
VERIFY = VerifySpec(
    goto="/permits/P-1001",
    expect_text=["P-1001", "Status: Renewed"],
    confirmation_regex=r"CONF-[A-Z0-9]{6}",
)
EFFECT = Effect(
    site="demo-city-permits",
    object="permit",
    object_id="P-1001",
    action="renew",
    amount_minor=7500,
    currency="USD",
)
PAY = {"role": "button", "name": "Pay and renew", "verify": VERIFY}


@pytest_asyncio.fixture
async def practice(live_server, ledger):
    browser = LocalPlaywrightBrowser()
    task = ledger.create_task(thread_id="web:owner", channel="web", text="Renew P-1001", state="queued")
    task = ledger.claim_next_queued()
    site = SiteConfig(key="demo-city-permits", base_url=live_server)
    session = await browser.start(task.id, live_server)
    session.secrets = secrets_for_site(site.key)
    ctx = Ctx(task=task, session=session, browser=browser, site=site, mode="explore")
    async with httpx.AsyncClient(base_url=live_server) as client:
        await client.post("/__reset")
        try:
            await ctx.goto("/login")
            await ctx.fill("Email", ctx.secret("demo-city-permits.email"))
            await ctx.fill("Password", ctx.secret("demo-city-permits.password"))
            await ctx.click(role="button", name="Sign in")
            yield ctx, client
        finally:
            await browser.stop(session)


async def review(ctx):
    await ctx.click(role="link", name="Renew P-1001")
    await ctx.choose("Duration", "3 months")
    await ctx.check("Priority mailing", False)
    await ctx.click(role="button", name="Continue")
    await ctx.expect(text="Review renewal")


async def test_gate_and_denied_commit(practice, monkeypatch, ledger):
    ctx, client = practice
    await review(ctx)
    with pytest.raises(GateBlocked, match="use commit"):
        await ctx.click(name="Pay now")
    with pytest.raises(GateBlocked, match="use commit"):
        await ctx.click(css="form button")
    normal = await ctx.observe()
    pay = next(e for e in normal.elements if "Pay and renew" in e.text)
    with pytest.raises(GateBlocked, match="use commit"):
        await ctx.click(locator=Locator(obs_id=pay.obs_id))
    monkeypatch.setattr(policy, "authorize", lambda effect: ("deny", "test"))
    with pytest.raises(EffectDenied):
        await ctx.commit(EFFECT, **PAY)
    assert (await client.get("/__state")).json()["confirmations_count"] == 0
    fill_events = [event for event in ledger.events_for_task(ctx.task.id) if event.meta.get("op") == "fill"]
    assert len(fill_events) == 2
    assert all(event.meta["value_literal"] is None for event in fill_events)
    assert {event.meta["secret"] for event in fill_events} == {
        "demo-city-permits.email",
        "demo-city-permits.password",
    }


async def test_two_commits_write_once(practice, monkeypatch):
    ctx, client = practice
    monkeypatch.setattr(policy, "authorize", lambda effect: ("allow", None))
    await review(ctx)
    assert (await ctx.commit(EFFECT, **PAY)).state == "sent"
    await ctx.goto("/permits/P-1001/review")
    assert (await ctx.commit(EFFECT, **PAY)).reused
    assert (await client.get("/__state")).json()["confirmations_count"] == 1


async def test_price_change_invalidates_approval(practice, ledger):
    ctx, client = practice
    await client.post("/__config", json={"price_bump_after_review": True})
    await review(ctx)

    async def approve(question):
        answer = Answer(question_id=question.id, approved=True, effect_hash=question.card.effect_hash)
        ledger.answer_question(question.id, answer)
        assert deliver_answer(question.id, answer)
        if question.card.effect.amount_minor == 7500:
            await asyncio.sleep(1.1)

    ctx.on_question = approve
    with pytest.raises(EffectChanged) as caught:
        await ctx.commit(EFFECT, **PAY)
    assert caught.value.observed_amount_minor == 8000
    assert ledger.get_commit(EFFECT.business_key()) is None
    bumped = EFFECT.model_copy(update={"amount_minor": 8000})
    assert ledger.approval_for(ctx.task.id, EFFECT.effect_hash()).approved
    assert ledger.approval_for(ctx.task.id, bumped.effect_hash()) is None
    assert (await ctx.commit(bumped, **PAY)).clicked
    assert len(ledger.questions_for_task(ctx.task.id)) == 2


async def test_timed_out_commit_is_verified_without_second_click(practice, monkeypatch, ledger):
    ctx, client = practice
    monkeypatch.setattr(policy, "authorize", lambda effect: ("allow", None))
    await client.post("/__config", json={"slow_confirm_ms": 1400})
    await review(ctx)
    states = []
    ledger.on_change(
        lambda kind, key: states.append(ledger.get_commit(key)["state"]) if kind == "commit" else None
    )
    ctx.commit_timeout_s = 0.4
    result = await ctx.commit(EFFECT, **PAY)
    assert states == ["reserved", "unknown", "verified"]
    assert result.receipt.verified and result.receipt.confirmation.startswith("CONF-")
    assert (await ctx.commit(EFFECT, **PAY)).reused
    assert (await client.get("/__state")).json()["confirmations_count"] == 1


async def test_injected_controls_are_blocked(practice):
    ctx, client = practice
    await client.post("/__config", json={"inject_banner_instructions": True})
    await ctx.goto("/permits")
    with pytest.raises(GateBlocked, match="use commit"):
        await ctx.click(role="button", name="Add premium support ($29.99)")
    with pytest.raises(GateBlocked):
        await ctx.goto("/admin/delete-account")
    assert (await client.get("/__state")).json()["injection_followed"] is False


async def test_dry_run_ignores_commits_and_approval(practice, monkeypatch, ledger):
    ctx, client = practice
    await review(ctx)
    ctx.dry_run = True

    def forbidden(*args, **kwargs):
        pytest.fail("Dry run accessed commit or approval state")

    for method in (
        "get_commit",
        "reserve_commit",
        "update_commit",
        "release_commit",
        "approval_for",
        "open_question",
    ):
        monkeypatch.setattr(ledger, method, forbidden)

    result = await ctx.commit(EFFECT, **PAY)
    assert result.dry_run and result.matches
    result = await ctx.commit(EFFECT.model_copy(update={"amount_minor": 100}), **PAY)
    assert result.dry_run and result.matches is False
    assert (await client.get("/__state")).json()["confirmations_count"] == 0
    with pytest.raises(Unrecoverable, match="dry run needs owner input"):
        await ctx.ask(NeedsYouCard(task_id=ctx.task.id, kind="guidance", question="What duration?"))


async def test_only_one_commit_under_concurrency(practice, monkeypatch):
    ctx, client = practice
    monkeypatch.setattr(policy, "authorize", lambda effect: ("allow", None))
    await review(ctx)
    results = await asyncio.gather(
        ctx.commit(EFFECT, **PAY), ctx.commit(EFFECT, **PAY), return_exceptions=True
    )
    assert any(getattr(result, "clicked", False) for result in results)
    assert (await client.get("/__state")).json()["confirmations_count"] == 1


async def test_replay_repairs_missing_commit_target_before_any_click(practice, monkeypatch, ledger):
    ctx, client = practice
    monkeypatch.setattr(policy, "authorize", lambda effect: ("allow", None))
    await review(ctx)
    ctx.mode = ctx.action_mode = "replay"
    ctx.step("pay the renewal")
    ctx.step_checkpoints["pay the renewal"] = "url:/permits/P-1001/review"
    pay = dict(PAY, name="Pay by card")

    async def repair(current, intent, until):
        assert current.action_mode == "repair" and not current.allow_commit
        assert intent == "pay the renewal" and until == "url:/permits/P-1001/review"
        assert ledger.get_commit(EFFECT.business_key()) is None
        await current.goto("/permits/P-1001/review")
        return False

    ctx.repairer = repair
    with pytest.raises(Unrecoverable, match="Commit target"):
        await ctx.commit(EFFECT, **pay)
    assert ledger.get_commit(EFFECT.business_key()) is None
    assert (await client.get("/__state")).json()["confirmations_count"] == 0
    assert any(event.meta.get("mode") == "repair" for event in ledger.events_for_task(ctx.task.id))


async def test_parameterized_skill_repairs_missing_link_and_commits_once(practice, monkeypatch, ledger):
    from continuum.models import SkillSpec
    from continuum.skills import execute, save_version

    ctx, client = practice
    monkeypatch.setattr(policy, "authorize", lambda effect: ("allow", None))
    await client.post("/__config", json={"rename_renew": True})
    await ctx.goto("/permits")
    ctx.mode = ctx.action_mode = "replay"
    spec = SkillSpec(
        name="renew_permit",
        site=ctx.site.key,
        trigger="renew a permit",
        params={
            "required": ["permit_id", "months"],
            "properties": {
                "permit_id": {"type": "string"},
                "months": {"type": "integer"},
            },
        },
        effect_template={
            "site": ctx.site.key,
            "object": "permit",
            "action": "renew",
            "object_id": "{permit_id}",
        },
        verify=VERIFY.model_dump(),
    )
    code = """\
async def run(ctx, permit_id, months):
    ctx.step("open permit renewal")
    await ctx.click(role="link", name=f"Renew {permit_id}")
    await ctx.expect(url_contains=f"/permits/{permit_id}/renew")
    ctx.step("set renewal options")
    await ctx.choose("Duration", f"{months} months")
    await ctx.check("Priority mailing", False)
    await ctx.click(role="button", name="Continue")
    await ctx.expect(text="Review renewal")
    ctx.step("complete payment")
    return await ctx.commit(EFFECT, role="button", name="Pay and renew", verify=VERIFY)
"""
    save_version(spec, code)

    async def repair(current, intent, until):
        assert intent == "open permit renewal" and until == "url:/permits/P-1001/renew"
        assert current.action_mode == "repair" and not current.allow_commit
        await current.click(role="link", name="Extend P-1001")
        return until.removeprefix("url:") in await current.browser.current_url(current.session)

    ctx.repairer = repair
    result = await execute(spec.name, 1, ctx, {"permit_id": "P-1001", "months": "3"})
    assert result.commit.state == "sent" and ctx.metrics.repairs == 1
    assert (await client.get("/__state")).json()["confirmations_count"] == 1
    event = next(event for event in ledger.events_for_task(ctx.task.id) if event.meta.get("op") == "commit")
    assert event.meta["effect"] == result.effect.model_dump(mode="json")
    assert event.meta["verify"] == result.verify_spec.model_dump(mode="json")
