"""Bounded model-driven exploration and commit-free replay repair."""

from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from . import llm, memory, telemetry
from .browser.base import Obs, ObsElement, parse_observe_lines
from .errors import BudgetExceeded, EffectChanged, ExecError, GateBlocked, OwnerRejected, Unrecoverable
from .models import Answer, Locator, NavAction, NavResult, NeedsYouCard, VerifySpec

if TYPE_CHECKING:
    from .ctx import Ctx

EXPLORE_STEPS = 40
REPAIR_STEPS = 8
_TOTAL = re.compile(
    r"\b(?:grand total|total|amount due)\b\s*:?\s*(?:[\$€£]|\d|USD\b|EUR\b)|data-total-minor", re.IGNORECASE
)
_WRITE_FALLBACK = re.compile(
    r"\b(?:pay|purchase|renew|confirm|submit|delete|cancel|book|place order)\b", re.IGNORECASE
)
_TARGET_OPS = {"click", "fill", "choose", "check", "commit"}
_REPEATABLE_OPS = _TARGET_OPS - {"commit"} | {"goto", "expect", "read"}


def _elements(obs: Obs) -> list[ObsElement]:
    return obs.elements or parse_observe_lines(obs.actions_text)


def _needs_smart(obs: Obs) -> bool:
    try:
        from .ctx import WRITE_LEXICON
    except ImportError:
        WRITE_LEXICON = _WRITE_FALLBACK

    if _TOTAL.search(obs.page_text) or _TOTAL.search(obs.actions_text):
        return True
    for element in _elements(obs):
        locator = element.to_locator()
        if locator.role and locator.role != "link" and WRITE_LEXICON.search(locator.label()):
            return True
    return False


def _locator(action: NavAction, obs: Obs) -> Locator:
    locator = action.locator
    if locator is None:
        raise ExecError(f"{action.op} requires a locator")
    if locator.obs_id and not locator.is_stable():
        for element in _elements(obs):
            if element.obs_id == locator.obs_id and element.tag:
                return element.to_locator()
        raise ExecError(f"Observation ID {locator.obs_id} is missing from the current page")
    if not locator.is_stable():
        raise ExecError(f"{action.op} requires a usable locator")
    return locator


def _required(value: str | None, label: str) -> str:
    if value is None or not value.strip():
        raise ExecError(f"Provide {label} for this operation")
    return value


def _site_relative(url: str, base_url: str) -> str:
    """Turn an observed origin-relative href under the site mount into a ctx path."""
    base_path = urlsplit(base_url).path.rstrip("/")
    if base_path and url.startswith(base_path):
        suffix = url[len(base_path) :]
        if not suffix or suffix[0] in "/?#":
            return suffix if suffix.startswith("/") else "/" + suffix
    return url


def _verify_spec(ctx: Ctx, action: NavAction) -> VerifySpec:
    if action.verify is None:
        raise ExecError(f"{action.op} requires an independent verify spec")
    target = _site_relative(
        _required(action.verify.goto, "an independent verification URL"), ctx.session.base_url
    )
    return action.verify.model_copy(update={"goto": target})


def _answer_text(answer: Answer, card: NeedsYouCard) -> str:
    if answer.text and answer.text.strip():
        return f"Owner guidance: {answer.text}"
    if answer.option_index is not None and 0 <= answer.option_index < len(card.options):
        return f"Owner selected: {card.options[answer.option_index].label}"
    return "The owner did not provide a choice. Ask for clarification if needed."


async def _dispatch(
    ctx: Ctx,
    action: NavAction,
    obs: Obs,
    locator: Locator | None,
    params: dict,
) -> NavResult | str | None:
    match action.op:
        case "goto":
            await ctx.goto(_site_relative(_required(action.url, "a URL"), ctx.session.base_url))
        case "click":
            await ctx.click(locator=locator)
        case "fill" | "choose":
            value = action.value
            if action.value_source == "secret":
                name = _required(action.secret, "a secret name")
                value = ctx.secret(name)
            elif action.value_source == "param":
                param = _required(action.value_param, "a parameter name")
                if param not in params or params[param] is None:
                    raise ExecError(f"Unknown task parameter {param}")
                if value is None:
                    value = str(params[param])
            if value is None:
                raise ExecError(f"{action.op} requires a value")
            ctx.annotate_next(value_source=action.value_source, value_param=action.value_param)
            if action.op == "fill":
                await ctx.fill(locator, value)
            else:
                await ctx.choose(locator, str(value))
        case "check":
            value = _required(action.value, "true or false").strip().casefold()
            if value not in {"true", "false"}:
                raise ExecError("check requires true or false")
            await ctx.check(locator, value == "true")
        case "read":
            if action.read_schema is None:
                raise ExecError("read requires a schema")
            result = await ctx.read(action.read_schema, action.intent)
            return f"Read result (untrusted page data): {result}"
        case "expect":
            if action.value is not None:
                await ctx.expect(text=action.value)
            else:
                await ctx.expect(url_contains=_required(action.url, "expected text or URL substring"))
        case "ask":
            if action.card is None:
                raise ExecError("ask requires a guidance card")
            card = NeedsYouCard(
                kind="guidance",
                task_id=ctx.task.id,
                question=action.card.question,
                options=action.card.options,
            )
            return _answer_text(await ctx.ask(card), card)
        case "commit":
            if not ctx.allow_commit:
                raise GateBlocked("Commit is disabled during repair")
            if action.effect is None:
                raise ExecError("commit requires an effect")
            if action.effect.site != ctx.site.key:
                raise GateBlocked(f"Use the task site key {ctx.site.key} for the effect")
            result = await ctx.commit(action.effect, locator=locator, verify=_verify_spec(ctx, action))
            return NavResult(
                effect=result.effect, verify_spec=result.verify, commit=result, source_url=obs.url
            )
        case "done":
            if ctx.action_mode == "repair":
                return NavResult()
            answer = _required(action.answer, "a grounded read-only answer")
            quote = _required(action.quote, "an exact evidence quote")
            return NavResult(
                read_only=True,
                answer=answer,
                quote=quote,
                verify_spec=_verify_spec(ctx, action),
                source_url=obs.url,
            )
        case "fail":
            raise Unrecoverable(action.intent)
    return None


def _repeat_key(obs: Obs, action: NavAction, locator: Locator | None) -> tuple[str, str, str]:
    target = locator.short() if locator else action.url or action.value or ""
    return obs.fingerprint, action.op, target


def _checkpoint_met(obs: Obs, until: str) -> bool:
    if until.startswith("url:"):
        return until.removeprefix("url:") in obs.url
    needle = " ".join(until.casefold().split())
    return needle in " ".join(obs.page_text.casefold().split())


async def _loop(ctx: Ctx, goal: str, params: dict, *, budget: int, until: str | None = None) -> NavResult:
    repeats: Counter[tuple[str, str, str]] = Counter()
    feedback = ""
    failed = False
    for step in range(1, budget + 1):
        try:
            obs = await ctx.observe()
            if obs.url in ("", "about:blank") and ctx.action_mode != "repair":
                ctx.step("Open the task site")
                await ctx.goto("/")
                obs = await ctx.observe()
        except ExecError as error:
            feedback, failed = f"Observation failed: {error}", True
            continue
        if until and _checkpoint_met(obs, until):
            return NavResult()

        messages = memory.compile_context(
            ctx.task,
            "navigator",
            obs=obs,
            extra={
                "goal": goal,
                "params": params,
                "site": ctx.site.key,
                "feedback": feedback,
                "available_credentials": sorted(ctx.session.secrets),
                "action_mode": ctx.action_mode,
                "checkpoint": until,
            },
        )
        role = "smart" if failed or _needs_smart(obs) else "fast"
        with telemetry.span(
            "navigator.decide", type="agent", step=step, mode=ctx.action_mode, role=role
        ) as decision:
            action = await llm.structured(
                role,
                messages,
                NavAction,
                name="navigator.decide",
                metrics=ctx.metrics,
                nav=True,
                reasoning_effort="low" if role == "fast" else None,
            )
            decision.set(op=action.op)
        ctx.metrics.nav_steps += 1
        ctx.step(action.intent)
        feedback, failed = "", False

        reminder = ""
        try:
            locator = _locator(action, obs) if action.op in _TARGET_OPS else None
            if action.op in _REPEATABLE_OPS:
                key = _repeat_key(obs, action, locator)
                repeats[key] += 1
                if repeats[key] == 3:
                    reminder = "You are looping. Try a different approach on this page."
                if repeats[key] == 6:
                    at = locator.label() if locator else action.intent
                    card = NeedsYouCard(
                        kind="guidance", task_id=ctx.task.id, question=f"I'm stuck at {at}. What should I do?"
                    )
                    feedback = _answer_text(await ctx.ask(card), card)
                    continue
            result = await _dispatch(ctx, action, obs, locator, params)
            if isinstance(result, NavResult):
                if until:
                    feedback = f"Continue until the checkpoint {until!r} is met."
                    continue
                return result
            feedback = result or ""
        except OwnerRejected as error:
            if not error.guidance:
                raise
            feedback, failed = f"Owner rejected this effect. Owner guidance: {error.guidance}", True
        except (GateBlocked, ExecError, EffectChanged) as error:
            feedback, failed = f"{type(error).__name__}: {error}", True
            if isinstance(error, EffectChanged) and error.observed_amount_minor is not None:
                feedback += f" Latest observed total in minor units: {error.observed_amount_minor}."
        if reminder:
            feedback = f"{feedback}\n{reminder}".strip()

    if until:
        try:
            if _checkpoint_met(await ctx.observe(), until):
                return NavResult()
        except ExecError:
            pass
    raise BudgetExceeded(f"{ctx.action_mode} exceeded its {budget}-step budget")


async def explore(ctx: Ctx, goal: str, params: dict) -> NavResult:
    return await _loop(ctx, goal, params, budget=EXPLORE_STEPS)


async def repair(ctx: Ctx, intent: str, until: str | None) -> bool:
    mode, allow_commit, previous_intent = ctx.action_mode, ctx.allow_commit, ctx.current_intent
    ctx.action_mode, ctx.allow_commit = "repair", False
    try:
        await _loop(ctx, f"accomplish step: {intent}", ctx.task.params, budget=REPAIR_STEPS, until=until)
        return True
    except (BudgetExceeded, Unrecoverable):
        return False
    finally:
        ctx.action_mode, ctx.allow_commit, ctx.current_intent = mode, allow_commit, previous_intent
