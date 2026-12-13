"""Exceptions shared across modules. Keep this file dependency-free."""
from __future__ import annotations


class ContinuumError(Exception):
    pass


class IllegalTransition(ContinuumError):
    """ledger.transition() called with an edge not in the table, or current state != frm."""


class NeedsYou(ContinuumError):
    """Raised by ctx.ask(): the task is parked on an open question."""

    def __init__(self, question_id: str, message: str = "parked on question"):
        super().__init__(message)
        self.question_id = question_id


class GateBlocked(ContinuumError):
    """click/fill/choose/check targeted a write-lexicon element. Use ctx.commit()."""


class EffectDenied(ContinuumError):
    """policy.authorize(effect) == deny, or the owner rejected the approval."""


class EffectChanged(ContinuumError):
    """Pre-commit re-read found a different amount than the effect/approval."""

    def __init__(self, message: str, observed_amount_minor: int | None = None):
        super().__init__(message)
        self.observed_amount_minor = observed_amount_minor


class BudgetExceeded(ContinuumError):
    """Navigator step budget or attempt wall-clock budget exhausted."""


class Unrecoverable(ContinuumError):
    """Repair failed, uncertain prior write, or anything else the runner must fail on."""


class Drift(ContinuumError):
    """Replay-mode only: a locator/expect did not match. ctx catches it and repairs."""

    def __init__(self, message: str, intent: str | None = None):
        super().__init__(message)
        self.intent = intent


class ExecError(ContinuumError):
    """A browser op failed (no element, timeout...). Fed back to the navigator as feedback."""


class LintError(ContinuumError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


class Cancelled(ContinuumError):
    """The owner cancelled the task while it was running."""


class OwnerRejected(EffectDenied):
    """The owner rejected an approval card. `.guidance` carries their free-text instruction (may be None)."""

    def __init__(self, message: str, guidance: str | None = None):
        super().__init__(message)
        self.guidance = guidance
