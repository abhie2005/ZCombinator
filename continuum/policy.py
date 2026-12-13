"""Load vertical and owner-confirmed rules; evaluate effects deterministically."""

from __future__ import annotations

import operator
from typing import Any, Literal

import yaml

from .ledger import get_ledger
from .models import Effect, PolicyDoc, Rule
from .vertical import load_vertical

_COMPARISONS = {"lte": operator.le, "gte": operator.ge, "lt": operator.lt, "gt": operator.gt}


def load_policy() -> PolicyDoc:
    path = load_vertical().policy_path()
    doc = PolicyDoc.model_validate(yaml.safe_load(path.read_text()) or {}) if path.exists() else PolicyDoc()
    doc.rules.extend(Rule.model_validate(item.body) for item in get_ledger().active_items("rule"))
    return doc


def _matches_condition(actual: Any, condition: Any) -> bool:
    if condition == "present":
        return actual is not None
    if not isinstance(condition, dict):
        return actual == condition
    if not condition or actual is None:
        return False
    for op, operand in condition.items():
        if op == "in":
            if not isinstance(operand, list) or actual not in operand:
                return False
        elif op in _COMPARISONS:
            if type(actual) not in (int, float) or type(operand) not in (int, float):
                return False
            if not _COMPARISONS[op](actual, operand):
                return False
        else:
            return False
    return True


def matches(rule: Rule, effect: Effect) -> bool:
    fields = effect.model_dump()
    for name, condition in rule.when.items():
        if name.startswith("extras."):
            key = name.removeprefix("extras.")
            if key not in effect.extras:
                return False
            value = effect.extras[key]
        elif name in fields:
            value = fields[name]
        else:
            return False
        if not _matches_condition(value, condition):
            return False
    return True


def authorize(effect: Effect) -> tuple[Literal["allow", "deny", "ask"], str | None]:
    doc = load_policy()
    matching = [rule for rule in doc.rules if matches(rule, effect)]
    for decision in ("deny", "allow", "ask"):
        rule = next((rule for rule in matching if rule.decision == decision), None)
        if rule is not None:
            return rule.decision, rule.id
    return doc.default, None


def summary() -> str:
    doc = load_policy()
    return "\n".join(
        [
            f"Default: {doc.default}",
            *(f"{rule.id}: {rule.decision} when {rule.when} ({rule.source})" for rule in doc.rules),
        ]
    )
