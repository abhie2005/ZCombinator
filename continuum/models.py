"""Core pydantic models shared by every module (SPEC §5, §6).

Rules:
- Models own *shape*; code owns *state*. Only `ledger.py` writes these to SQLite.
- Anything a model (LLM) returns is a *proposal* validated against these types.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator
from ulid import ULID

# ---------------------------------------------------------------- ids / time

TaskState = Literal["queued", "running", "needs_you", "verifying", "done", "unverified", "failed", "cancelled"]
Channel = Literal["photon", "web"]
EventKind = Literal["msg_in", "msg_out", "obs", "action", "guidance", "receipt", "note"]
Trust = Literal["trusted", "provisional", "tainted"]
ItemKind = Literal["fact", "preference", "rule", "site_note"]
ItemStatus = Literal["candidate", "active", "retired"]
SkillLevel = Literal["L2", "L3"]
SkillStatus = Literal["candidate", "active", "retired", "rejected"]
QuestionStatus = Literal["open", "answered", "expired", "cancelled"]
CommitState = Literal["reserved", "sent", "unknown", "verified", "failed"]
RunMode = Literal["explore", "replay", "dry_run"]
TaskMode = Literal["explore", "replay"]


def new_id(prefix: str) -> str:
    """Prefix + ULID, e.g. t_01J... (prefixes: t_ e_ i_ q_ r_)."""
    return f"{prefix}_{ULID()}"


def now_ms() -> int:
    return int(time.time() * 1000)


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


# ---------------------------------------------------------------- browser-facing

class Locator(BaseModel):
    """At least one of (role+name) | text | css MUST be set (obs_id alone is explore-only)."""
    role: str | None = None
    name: str | None = None
    text: str | None = None
    css: str | None = None
    obs_id: str | None = None  # Notte observe id; explore mode only, never compiled

    def is_stable(self) -> bool:
        return bool((self.role and self.name) or self.text or self.css)

    def label(self) -> str:
        """Best human-readable accessible name; used by the gate's WRITE_LEXICON check."""
        return (self.name or self.text or self.css or self.obs_id or "").strip()

    def short(self) -> str:
        if self.role and self.name:
            return f'{self.role}"{self.name}"'
        if self.text:
            return f'text"{self.text}"'
        if self.css:
            return f"css:{self.css}"
        return f"obs:{self.obs_id}"


class Secret(BaseModel):
    """Opaque handle to a site-vault value. Only BrowserPort.execute resolves it."""
    name: str  # e.g. "practice.password"

    @property
    def placeholder(self) -> str:
        return f"[[secret:{self.name}]]"

    def __str__(self) -> str:  # never leaks the value: there is no value here
        return self.placeholder


# ---------------------------------------------------------------- effects / verification

class Effect(BaseModel):
    site: str  # logical site key from vertical.yaml (e.g. "demo-city-permits")
    object: str  # 'permit' | 'subscription' | 'booking' | ...
    object_id: str  # stable id on the target
    action: str  # 'renew' | 'cancel' | 'pay' | 'submit' | ...
    to: str | None = None  # expected end state, e.g. 'renewed'
    amount_minor: int | None = None
    currency: str | None = None
    counterparty: str | None = None
    period: str | None = None  # allows a legitimate repeat, e.g. '2026-12'
    extras: dict[str, str] = Field(default_factory=dict)  # vertical-specific, part of the hash

    def business_key(self) -> str:
        parts = [self.site, self.object, self.object_id, self.action, self.period or ""]
        return _sha256("|".join(p.strip().lower() for p in parts))

    def effect_hash(self) -> str:
        return _sha256(canonical_json(self.model_dump(mode="json")))

    def summary(self) -> str:
        amt = ""
        if self.amount_minor is not None:
            amt = f" for {self.amount_minor / 100:.2f} {self.currency or ''}".rstrip()
        extra = f" (+{', '.join(f'{k}={v}' for k, v in sorted(self.extras.items()))})" if self.extras else ""
        return f"{self.action} {self.object} {self.object_id} on {self.site}{amt}{extra}"


class VerifySpec(BaseModel):
    goto: str  # page to re-read (absolute or site-relative)
    expect_text: list[str] = Field(default_factory=list)  # ALL must be present (case-insensitive)
    confirmation_regex: str | None = None
    absent_text: list[str] = Field(default_factory=list)  # e.g. the add-on name must NOT appear


class Receipt(BaseModel):
    verified: bool
    confirmation: str | None = None
    evidence_span: str = ""
    source_url: str = ""
    observed_at: int = Field(default_factory=now_ms)
    replay_url: str | None = None
    gap: str | None = None  # why it is unverified
    answer: Any | None = None  # read-only tasks: the grounded answer payload


class CommitResult(BaseModel):
    effect: Effect
    verify: VerifySpec
    business_key: str
    dry_run: bool = False
    matches: bool | None = None  # dry run: locator present+enabled and amount matches
    clicked: bool = False
    state: CommitState | None = None
    reused: bool = False  # returned an existing commit row without clicking
    receipt: Receipt | None = None  # set when a prior/uncertain commit was verified inside commit()
    detail: str | None = None


# ---------------------------------------------------------------- Needs-you

class NeedsYouOption(BaseModel):
    label: str
    effect_summary: str = ""
    risk: Literal["low", "med", "high"] = "low"
    undo: Literal["easy", "hard", "none"] = "easy"


class NeedsYouCard(BaseModel):
    task_id: str
    question: str
    options: list[NeedsYouOption] = Field(default_factory=list)
    kind: Literal["approval", "guidance", "missing_param", "remember_rule"]
    effect_hash: str | None = None  # required when kind == 'approval'
    effect: Effect | None = None  # the effect being approved (display + re-check)
    allow_free_text: bool = True
    ask_later: bool = True
    param_name: str | None = None  # kind == 'missing_param'
    rule_candidate: dict[str, Any] | None = None  # kind == 'remember_rule': Rule or site_note body

    @model_validator(mode="after")
    def _approval_needs_hash(self) -> "NeedsYouCard":
        if self.kind == "approval" and not self.effect_hash:
            raise ValueError("approval card requires effect_hash")
        return self


class Answer(BaseModel):
    """Owner's answer to a question. For approvals: approved + effect_hash bind the decision."""
    question_id: str
    option_index: int | None = None
    text: str | None = None
    approved: bool | None = None
    effect_hash: str | None = None
    event_id: str | None = None  # the L2 msg_in/guidance event that carried it
    answered_at: int = Field(default_factory=now_ms)


class Question(BaseModel):
    id: str
    task_id: str
    thread_id: str
    card: NeedsYouCard
    status: QuestionStatus
    answer: Answer | None = None
    answer_event_id: str | None = None
    opened_at: int
    answered_at: int | None = None


# ---------------------------------------------------------------- navigator

NavOp = Literal["goto", "click", "fill", "choose", "check", "read", "expect", "commit", "ask", "done", "fail"]


class NavAction(BaseModel):
    thought: str = ""  # <= 2 sentences
    intent: str  # human-readable step intent, becomes ctx.step()
    op: NavOp
    locator: Locator | None = None
    url: str | None = None
    value: str | None = None  # fill/choose value; check: "true"/"false"; expect: text
    value_source: Literal["param", "literal", "secret", "none"] = "none"
    value_param: str | None = None
    secret: str | None = None  # secret name when value_source == 'secret'
    effect: Effect | None = None  # required for op == 'commit'
    verify: VerifySpec | None = None  # required for op == 'commit' and read-only 'done'
    card: NeedsYouCard | None = None  # required for op == 'ask'
    read_schema: dict[str, Any] | None = None
    answer: str | None = None  # op == 'done' on read-only tasks: the answer
    quote: str | None = None  # op == 'done' on read-only tasks: exact page span grounding the answer


class NavResult(BaseModel):
    """What explore()/skills.execute() hand back to the runner. NOT proof of anything (I6)."""
    effect: Effect | None = None
    verify_spec: VerifySpec | None = None
    commit: CommitResult | None = None
    read_only: bool = False
    answer: str | None = None
    quote: str | None = None
    source_url: str | None = None


# ---------------------------------------------------------------- tasks / events / items

class Task(BaseModel):
    id: str
    thread_id: str
    channel: Channel
    text: str
    state: TaskState
    mode: TaskMode | None = None
    skill: str | None = None
    skill_version: int | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    effect: Effect | None = None
    trace_id: str | None = None
    notte_session_id: str | None = None
    viewer_url: str | None = None
    replay_url: str | None = None
    attempt: int = 0
    error: str | None = None
    created_at: int
    updated_at: int


class Event(BaseModel):
    id: str
    ts: int
    task_id: str | None = None
    kind: EventKind
    author: str
    channel: str  # 'photon' | 'web' | 'browser' | 'email' | 'system'
    trust: Trust
    external_ref: str | None = None
    text: str
    meta: dict[str, Any] = Field(default_factory=dict)


class Item(BaseModel):
    id: str
    kind: ItemKind
    key: str
    body: dict[str, Any]
    source_event_ids: list[str]
    version: int
    supersedes: str | None = None
    status: ItemStatus
    scope: str = "global"
    created_at: int


class RuleWhen(BaseModel):
    """Conditions on Effect fields. Keys are Effect field names or 'extras.<k>'.
    Values: a scalar (eq), {'in': [...]}, {'lte': n}, {'gte': n}, or 'present'."""
    model_config = {"extra": "allow"}


class Rule(BaseModel):
    id: str
    when: dict[str, Any] = Field(default_factory=dict)
    decision: Literal["allow", "deny", "ask"]
    source: str = "vertical"  # learned rules MUST carry the confirming event id
    description: str | None = None


class PolicyDoc(BaseModel):
    default: Literal["allow", "deny", "ask"] = "ask"
    rules: list[Rule] = Field(default_factory=list)


# ---------------------------------------------------------------- skills

class SkillSpec(BaseModel):
    name: str
    version: int = 1
    site: str
    trigger: str
    params: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}, "required": []})
    effect_template: dict[str, Any] | None = None  # None => read-only skill
    verify: dict[str, Any]
    stage_allow: list[str] = Field(default_factory=list)
    learned_from: dict[str, Any] = Field(default_factory=dict)
    read_only: bool = False

    def param_names(self) -> list[str]:
        return list((self.params or {}).get("properties", {}).keys())


class SkillRow(BaseModel):
    name: str
    version: int
    level: SkillLevel
    status: SkillStatus
    site: str
    trigger: str
    params_schema: dict[str, Any]
    effect_template: dict[str, Any] | None
    verify: dict[str, Any]
    code_path: str
    code_sha: str
    learned_from: dict[str, Any]
    validation: dict[str, Any] | None = None
    stats: dict[str, Any] = Field(default_factory=dict)
    created_at: int


# ---------------------------------------------------------------- runs / metrics

class RunMetrics(BaseModel):
    """Mutable per-attempt counters. ctx owns one; llm.py and navigator increment it."""
    mode: RunMode = "explore"
    verified: bool | None = None
    reached_commit: bool = False
    interventions: int = 0  # questions asked to the owner during this attempt
    llm_calls: int = 0  # ALL model calls in the attempt
    nav_llm_calls: int = 0  # navigator decide calls only (0 for a clean replay)
    nav_steps: int = 0
    repairs: int = 0
    seconds: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0
    started_at: float = Field(default_factory=time.time)

    def stop_clock(self) -> None:
        self.seconds = round(time.time() - self.started_at, 2)


class Run(BaseModel):
    id: str
    task_id: str | None = None
    skill: str | None = None
    skill_version: int | None = None
    mode: RunMode
    verified: bool | None = None
    reached_commit: bool | None = None
    interventions: int = 0
    llm_calls: int = 0
    nav_steps: int = 0
    repairs: int = 0
    seconds: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cached_tokens: int | None = None
    cost_usd: float | None = None
    trace_id: str | None = None
    created_at: int


# ---------------------------------------------------------------- front brain

class RouterParam(BaseModel):
    name: str
    value: str


class RouterOutput(BaseModel):
    intent: Literal["answer", "new_task", "guidance", "status", "cancel", "chitchat"]
    target_task_id: str | None = None
    skill: str | None = None
    params: list[RouterParam] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    answer_option_index: int | None = None
    answer_text: str | None = None
    reply: str | None = None  # chitchat only; never used for status or reports

    def params_dict(self) -> dict[str, str]:
        return {p.name: p.value for p in self.params}
