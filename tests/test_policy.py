import pytest

from continuum.models import Effect, PolicyDoc, Rule
from continuum.policy import authorize, load_policy, matches, summary


def effect(**kwargs):
    return Effect(site="demo-city-permits", object="permit", object_id="P-1001", action="renew", **kwargs)


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        ({"site": "demo-city-permits", "action": {"in": ["renew", "pay"]}}, True),
        ({"amount_minor": {"lte": 7500, "gt": 0}}, True),
        ({"amount_minor": {"gt": 7500}}, False),
        ({"amount_minor": {"lt": 7500}}, False),
        ({"amount_minor": {"gte": 7500}}, True),
        ({"extras.addon": "present"}, True),
        ({"extras.missing": "present"}, False),
        ({"counterparty": "present"}, False),
        ({"action": {"unknown": "renew"}}, False),
    ],
)
def test_conditions(when, expected):
    rule = Rule(id="test", when=when, decision="allow")
    assert matches(rule, effect(amount_minor=7500, extras={"addon": "mailing"})) is expected


def test_authorization_precedence_and_active_rule(ledger):
    event, _ = ledger.append_event(
        kind="guidance", author="owner", channel="web", trust="trusted", text="Approve."
    )
    for label, status in [("active_rule", "active"), ("candidate_rule", "candidate")]:
        rule = Rule(
            id=label, when={"action": "renew"}, decision="allow", source=f"owner confirmed {event.id}"
        )
        ledger.put_item(
            kind="rule", key=label, body=rule.model_dump(), source_event_ids=[event.id], status=status
        )
    assert isinstance(load_policy(), PolicyDoc)
    assert authorize(effect(amount_minor=100)) == ("allow", "active_rule")
    assert authorize(effect(amount_minor=60000)) == ("deny", "hard_cap_500")
    assert authorize(effect().model_copy(update={"action": "other"})) == ("ask", None)
    assert "active_rule" in summary()
    assert "candidate_rule" not in summary()


def test_explicit_ask_overrides_default_allow(monkeypatch):
    from continuum import policy

    document = PolicyDoc(
        default="allow", rules=[Rule(id="ask_permit", when={"object": "permit"}, decision="ask")]
    )
    monkeypatch.setattr(policy, "load_policy", lambda: document)
    assert authorize(effect()) == ("ask", "ask_permit")
