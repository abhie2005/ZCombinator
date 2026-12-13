"""Claim queued tasks and own each attempt's browser session and state transitions."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import TYPE_CHECKING, Literal

from . import navigator, telemetry, vertical
from .browser import base as browser_base
from .config import get_settings
from .errors import (
    BudgetExceeded,
    Cancelled,
    EffectDenied,
    ExecError,
    IllegalTransition,
    NeedsYou,
    Unrecoverable,
)
from .ledger import get_ledger
from .models import Question, Receipt, RunMetrics, Task

if TYPE_CHECKING:
    from .ctx import Ctx

log = logging.getLogger(__name__)
ATTEMPT_SECONDS = 600
IDLE_POLL_SECONDS = 0.15
BROWSER_CLEANUP_SECONDS = 20


async def _send_question(question: Question) -> None:
    try:
        from .front import send_question
    except ImportError:
        return
    await send_question(question)


@asynccontextmanager
async def _session_ctx(
    *,
    task: Task,
    site: vertical.SiteConfig,
    mode: Literal["explore", "replay", "dry_run"],
    dry_run: bool,
    stage_allow: list[str] | None,
    metrics: RunMetrics | None = None,
) -> AsyncIterator[Ctx]:
    from .ctx import Ctx

    browser = browser_base.get_browser()
    secrets = vertical.secrets_for_site(site.key)
    session = await browser.start(task.id, site.resolved_base_url())
    try:
        session.secrets = secrets
        yield Ctx(
            task=task,
            session=session,
            browser=browser,
            site=site,
            mode=mode,
            dry_run=dry_run,
            metrics=metrics,
            stage_allow=stage_allow,
            repairer=navigator.repair,
            on_question=None if dry_run else _send_question,
        )
    finally:
        try:
            async with asyncio.timeout(BROWSER_CLEANUP_SECONDS):
                await browser.stop(session)
        except Exception as error:  # noqa: BLE001
            log.warning("Browser stop failed for %s (%s)", task.id, type(error).__name__)
        if not dry_run and session.backend == "notte":
            job = asyncio.create_task(_attach_replay(browser, session, task.id))
            _REPLAY_JOBS.add(job)
            job.add_done_callback(_REPLAY_JOBS.discard)


_REPLAY_JOBS: set[asyncio.Task] = set()


async def _attach_replay(browser, session, task_id: str, *, attempts: int = 15, delay_s: float = 8.0) -> None:
    """SPEC §12.6: the Notte recording becomes available only after the session stops; attach it when ready."""
    ledger = get_ledger()
    for _ in range(attempts):
        await asyncio.sleep(delay_s)
        try:
            url = await browser.replay_url(session)
        except Exception:  # noqa: BLE001
            url = None
        if url:
            task = ledger.get_task(task_id)
            if task is None:
                return
            receipt = ledger.get_receipt(task_id)
            fields: dict = {"replay_url": url}
            if receipt is not None:
                fields["receipt"] = receipt.model_copy(update={"replay_url": url})
            ledger.update_task(task_id, **fields)
            return


@asynccontextmanager
async def open_ctx(
    *,
    task: Task,
    mode: str,
    dry_run: bool = False,
    site_key: str | None = None,
    stage_allow: list[str] | None = None,
) -> AsyncIterator[Ctx]:
    """Start and stop a browser session without requiring a persisted task."""
    if mode not in {"explore", "replay", "dry_run"}:
        raise ValueError(f"Unsupported context mode {mode!r}")
    dry_run = dry_run or mode == "dry_run"
    site = vertical.load_vertical().site(site_key or (task.effect.site if task.effect else None))
    async with _session_ctx(
        task=task,
        site=site,
        mode="dry_run" if dry_run else mode,
        dry_run=dry_run,
        stage_allow=stage_allow,
    ) as ctx:
        yield ctx


async def _replay_url(ctx: Ctx) -> str | None:
    try:
        async with asyncio.timeout(5):
            return await ctx.browser.replay_url(ctx.session)
    except Exception as error:  # noqa: BLE001
        log.debug("Replay lookup failed for %s (%s)", ctx.task.id, type(error).__name__)
        return None


def _cancel_task(task: Task) -> None:
    ledger = get_ledger()
    with ledger.tx():
        ledger.transition(task.id, task.state, "cancelled")
        for question in ledger.questions_for_task(task.id):
            if question.status == "open":
                ledger.close_question(question.id, "cancelled")
        ledger.kv_del(f"pending_card:{task.id}")


def _safe_failure(error: Exception, ctx: Ctx | None) -> str:
    if not isinstance(error, (BudgetExceeded, EffectDenied, ExecError, Unrecoverable)):
        return f"Attempt failed ({type(error).__name__})"
    values = set(get_settings().secret_strings())
    if ctx is not None:
        values.update(ctx.session.secrets.values())
    message = f"{type(error).__name__}: {error}"
    for value in sorted(values - {""}, key=len, reverse=True):
        message = message.replace(value, "[REDACTED]")
    return message


def _fail_attempt(task: Task, error: Exception, ctx: Ctx | None, metrics: RunMetrics) -> None:
    ledger = get_ledger()
    latest = ledger.get_task(task.id)
    if latest and latest.attempt == task.attempt and latest.state in {"running", "verifying"}:
        ledger.fail(task.id, _safe_failure(error, ctx))
        metrics.verified = False


async def _after_attempt(task: Task, metrics: RunMetrics) -> None:
    ledger = get_ledger()
    latest = ledger.get_task(task.id)
    try:
        from .learn import check_l3, get_learner

        if metrics.mode == "replay" and task.skill:
            check_l3(task.skill)
        if latest and latest.attempt == task.attempt and latest.state == "done":
            get_learner().enqueue(task.id)
    except ImportError:
        pass
    except Exception as error:  # noqa: BLE001
        log.warning("Learner handoff failed for %s (%s)", task.id, type(error).__name__)

    try:
        from .front import report
    except ImportError:
        return
    try:
        await report(task.id)
    except Exception as error:  # noqa: BLE001
        log.warning("Attempt report failed for %s (%s)", task.id, type(error).__name__)


class Runner:
    def __init__(self) -> None:
        self._dispatcher: asyncio.Task | None = None
        self._attempts: dict[str, asyncio.Task] = {}
        self._interruptible: set[str] = set()
        self._stopping = False

    async def start(self) -> None:
        if self._dispatcher is not None:
            return
        ledger = get_ledger()
        for task in ledger.list_tasks(states=("running", "verifying"), limit=-1):
            ledger.fail(task.id, "interrupted by restart")
        self._stopping = False
        self._dispatcher = asyncio.create_task(self._loop(), name="continuum-runner")

    async def stop(self) -> None:
        if self._dispatcher is None:
            return
        self._stopping = True
        self._dispatcher.cancel()
        await asyncio.gather(self._dispatcher, return_exceptions=True)
        attempts = list(self._attempts.items())
        for task_id, attempt in attempts:
            if task_id in self._interruptible and not attempt.cancelling():
                attempt.cancel()
        await asyncio.gather(*(attempt for _, attempt in attempts), return_exceptions=True)
        self._dispatcher = None

    def cancel(self, task_id: str) -> bool:
        task = get_ledger().get_task(task_id)
        if task is None or task.state not in {"queued", "running", "needs_you"}:
            return False
        try:
            _cancel_task(task)
        except IllegalTransition:
            return False
        attempt = self._attempts.get(task_id)
        if attempt and task_id in self._interruptible and not attempt.cancelling():
            attempt.cancel()
        return True

    async def _loop(self) -> None:
        slots = asyncio.Semaphore(max(1, get_settings().notte_max_concurrent_sessions))
        ledger = get_ledger()
        while True:
            await slots.acquire()
            # An answer can requeue a parked task before the prior session has finished stopping.
            finishing = any(
                (current := ledger.get_task(task_id)) and current.state == "queued"
                for task_id in self._attempts
            )
            task = None if finishing else ledger.claim_next_queued()
            if task is not None:
                self._attempts[task.id] = asyncio.create_task(self._run_claimed(task, slots), name=task.id)
            else:
                slots.release()
                await asyncio.sleep(IDLE_POLL_SECONDS)

    async def _run_claimed(self, task: Task, slots: asyncio.Semaphore) -> None:
        try:
            await self.run_attempt(task)
        except Exception as error:  # noqa: BLE001
            log.error("Runner could not finalize %s (%s)", task.id, type(error).__name__)
        finally:
            self._attempts.pop(task.id, None)
            slots.release()

    async def run_attempt(self, task: Task) -> None:
        ledger = get_ledger()
        mode = task.mode or "explore"
        metrics = RunMetrics(mode=mode)
        trace_id = None
        ctx: Ctx | None = None

        try:
            current = ledger.get_task(task.id)
            if (
                self._stopping
                or current is None
                or current.state != "running"
                or current.attempt != task.attempt
            ):
                return
            site_key = task.effect.site if task.effect else None
            level = "L1" if ledger.events_for_task(task.id, ("guidance",)) else "L0"
            if mode == "replay" and task.skill and task.skill_version is not None:
                row = ledger.get_skill(task.skill, task.skill_version)
                level = row.level if row else "L2"
                if row:
                    site_key = row.site

            site = vertical.load_vertical().site(site_key)
            with telemetry.task_span(task, mode=mode, level=level, site=site.key) as root:
                trace_id = root.trace_id
                try:
                    stage_allow = None
                    if mode == "replay":
                        from .skills import load_spec

                        if not task.skill or task.skill_version is None:
                            raise Unrecoverable("Replay requires a skill and version")
                        spec = load_spec(task.skill, task.skill_version)
                        site = vertical.load_vertical().site(spec.site)
                        stage_allow = spec.stage_allow
                        root.set(site=site.key)
                    async with AsyncExitStack() as resources:
                        timeout = asyncio.timeout(ATTEMPT_SECONDS)
                        self._interruptible.add(task.id)
                        try:
                            async with timeout:
                                task = ledger.update_task(
                                    task.id,
                                    mode=mode,
                                    trace_id=trace_id,
                                    viewer_url=None,
                                    notte_session_id=None,
                                    replay_url=None,
                                )
                                ctx = await resources.enter_async_context(
                                    _session_ctx(
                                        task=task,
                                        site=site,
                                        mode=mode,
                                        dry_run=False,
                                        stage_allow=stage_allow,
                                        metrics=metrics,
                                    )
                                )
                                receipt = await _execute_and_verify(ctx, task, mode)
                        except TimeoutError:
                            if timeout.expired():
                                raise BudgetExceeded(f"Attempt exceeded {ATTEMPT_SECONDS} seconds") from None
                            raise
                        finally:
                            self._interruptible.discard(task.id)
                    receipt.replay_url = receipt.replay_url or await _replay_url(ctx)
                    _finish(task, receipt)
                    metrics.verified = receipt.verified
                except NeedsYou:
                    # ctx.ask already parked the task and left the question durably open.
                    pass
                except Cancelled:
                    latest = ledger.get_task(task.id)
                    if latest and latest.attempt == task.attempt and latest.state in {"running", "needs_you"}:
                        _cancel_task(latest)
                except Exception as error:  # noqa: BLE001
                    _fail_attempt(task, error, ctx, metrics)
                finally:
                    root.set(
                        state=getattr(ledger.get_task(task.id), "state", None),
                        verified=metrics.verified,
                        interventions=metrics.interventions,
                        nav_steps=metrics.nav_steps,
                    )
        except Exception as error:  # noqa: BLE001
            _fail_attempt(task, error, ctx, metrics)
        finally:
            metrics.stop_clock()
            ledger.record_run(
                task_id=task.id,
                metrics=metrics,
                skill=task.skill,
                skill_version=task.skill_version,
                trace_id=trace_id,
            )
            await _after_attempt(task, metrics)
            if trace_id:
                await asyncio.to_thread(telemetry.flush)


async def _execute_and_verify(ctx: Ctx, task: Task, mode: Literal["explore", "replay"]) -> Receipt:
    ledger = get_ledger()
    ledger.update_task(
        task.id,
        viewer_url=ctx.session.viewer_url,
        notte_session_id=ctx.session.id if ctx.session.backend == "notte" else None,
    )
    if mode == "replay":
        from .skills import execute

        if not task.skill or task.skill_version is None:
            raise Unrecoverable("Replay requires a skill and version")
        result = await execute(task.skill, task.skill_version, ctx, task.params)
    else:
        result = await navigator.explore(ctx, task.text, task.params)
    if result.verify_spec is None:
        raise Unrecoverable("No independent verification target")
    ledger.transition(task.id, "running", "verifying", effect=result.effect)
    from .verify import run as verify

    return await verify(ctx, result.effect, result.verify_spec, quote=result.quote, answer=result.answer)


def _finish(task: Task, receipt: Receipt) -> None:
    ledger = get_ledger()
    with ledger.tx():
        ledger.finish(task.id, "done" if receipt.verified else "unverified", receipt)
        ledger.append_event(
            kind="receipt",
            author="continuum",
            channel="system",
            trust="trusted" if receipt.verified else "provisional",
            task_id=task.id,
            text=receipt.evidence_span or receipt.gap or "",
            meta={"receipt": receipt.model_dump(mode="json")},
        )


_runner: Runner | None = None


def get_runner() -> Runner:
    global _runner
    if _runner is None:
        _runner = Runner()
    return _runner
