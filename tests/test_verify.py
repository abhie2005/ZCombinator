from types import SimpleNamespace

import pytest

from continuum import verify
from continuum.browser.base import Session
from continuum.models import Effect, RunMetrics, VerifySpec

EFFECT = Effect(site="demo-city-permits", object="permit", object_id="P-1001", action="renew")
PAGE = "Permit P-1001\nStatus: Renewed\nLast confirmation: CONF-A1B2C3"


class Page:
    def __init__(self, text=PAGE):
        self.text = text
        self.calls = []
        self.session = Session("test", None, "local", "http://localhost/practice")
        self.browser = self
        self.metrics = RunMetrics()

    async def goto(self, path):
        self.calls.append(("navigate", path))

    async def scrape_text(self, session):
        self.calls.append(("scrape",))
        return self.text

    async def current_url(self, session):
        return "http://localhost/practice/permits/P-1001"

    async def replay_url(self, session):
        return None


async def test_regex_verifies_fresh_page_and_updates_commit(ledger):
    page = Page()
    key = EFFECT.business_key()
    task = ledger.create_task(thread_id="t", channel="web", text="Renew")
    ledger.reserve_commit(business_key=key, task_id=task.id, effect=EFFECT)
    ledger.update_commit(key, "unknown")
    spec = VerifySpec(
        goto="/permits/P-1001", expect_text=["p-1001", "renewed"], confirmation_regex=r"(CONF-[A-Z0-9]{6})"
    )
    receipt = await verify.run(page, EFFECT, spec)
    assert receipt.verified and receipt.confirmation == "CONF-A1B2C3"
    assert receipt.evidence_span in PAGE
    assert ledger.get_commit(key)["state"] == "verified"
    assert page.calls == [("navigate", spec.goto), ("scrape",)]
    receipt = await verify.run(page, EFFECT, spec)
    assert receipt.verified
    assert page.calls == [("navigate", spec.goto), ("scrape",)] * 2


@pytest.mark.parametrize(
    ("quote", "confirmation", "expected"),
    [
        ("Last confirmation: CONF-A1B2C3", "CONF-A1B2C3", True),
        ("Last confirmation: CONF-FAKE00", "CONF-FAKE00", False),
        ("Last confirmation: CONF-A1B2C3", "CONF-FAKE00", False),
        ("Last confirmation: CONF-A1B2C3", "", False),
    ],
)
async def test_model_confirmation_grounding(ledger, monkeypatch, quote, confirmation, expected):
    async def extraction(*args, **kwargs):
        assert args[0] == "fast"
        return SimpleNamespace(confirmation=confirmation, quote=quote)

    monkeypatch.setattr(verify.llm, "structured", extraction)
    receipt = await verify.run(Page(), EFFECT, VerifySpec(goto="/permits/P-1001", expect_text=["Renewed"]))
    assert receipt.verified is expected


async def test_negative_and_read_only_grounding(ledger):
    spec = VerifySpec(goto="/permits/P-1001", expect_text=["Renewed"], absent_text=["Priority mailing"])
    page = Page(PAGE + "\nPriority Mailing")
    assert not (await verify.run(page, None, spec, quote="Status: Renewed", answer="Renewed")).verified
    page.text = PAGE
    assert not (await verify.run(page, None, spec, quote="Status: Active", answer="Active")).verified
    assert not (await verify.run(page, None, spec, quote="Status: Renewed", answer="Cancelled")).verified
    receipt = await verify.run(page, None, spec, quote="Status: Renewed", answer="Renewed")
    assert receipt.verified and receipt.answer == "Renewed"
