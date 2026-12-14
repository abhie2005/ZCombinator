"""Continuum's single-owner web application and live ledger stream."""

from __future__ import annotations

import asyncio
import difflib
import hmac
import ipaddress
import json
import logging
import re
import weakref
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from html import escape
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import BaseModel, Field, StrictInt, field_validator

from . import front, vertical
from .channels import web
from .config import Settings, get_settings
from .errors import IllegalTransition
from .ledger import Ledger, get_ledger
from .models import Run, SkillRow, Task, now_ms

log = logging.getLogger(__name__)
UI_DIR = Path(__file__).resolve().parent / "ui"
SITE_DIR = UI_DIR.with_name("site")
CHANNEL_PREFILL = quote(
    "See when I'm free next week for a hike in Yosemite, text Abhi to find when he's free, "
    "and check if a Hertz car is available on a day we're both free"
)
COOKIE_NAME = "continuum_session"
SESSION_SECONDS = 24 * 60 * 60
SSE_KINDS = {"task", "question", "skill", "run", "message", "item"}
LIVE_TASK_STATES = {"running", "needs_you", "verifying"}
RUN_SUMMARY_KEYS = {"seconds", "llm_calls", "nav_steps", "interventions", "repairs", "cost_usd", "verified"}


class PasswordBody(BaseModel):
    password: str


class MessageBody(BaseModel):
    text: str = Field(min_length=1)

    @field_validator("text", mode="before")
    @classmethod
    def strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class AnswerBody(BaseModel):
    option_index: StrictInt | None = None
    text: str | None = None


class ChangeStream:
    def __init__(self, ledger: Ledger) -> None:
        self.loop = asyncio.get_running_loop()
        self.queues: set[asyncio.Queue] = set()
        self.attempt_starts: dict[str, tuple[int, int]] = {}
        self.closed = False
        bridge_ref = weakref.ref(self)

        def on_change(kind: str, record_id: str) -> None:
            bridge = bridge_ref()
            if bridge is not None and not bridge.closed and (kind == "event" or kind in SSE_KINDS):
                # Read the just-committed task before later writes change its timestamp.
                task = ledger.get_task(record_id) if kind == "task" else None
                with suppress(RuntimeError):
                    bridge.loop.call_soon_threadsafe(bridge.publish, ledger, kind, record_id, task)

        ledger.on_change(on_change)

    def publish(self, ledger: Ledger, kind: str, record_id: str, task: Task | None) -> None:
        if self.closed:
            return
        if task is not None:
            previous = self.attempt_starts.get(task.id)
            if (
                task.state == "running"
                and task.attempt > 0
                and (previous is None or previous[0] != task.attempt)
            ):
                self.attempt_starts[task.id] = (task.attempt, task.updated_at)
            elif task.state not in LIVE_TASK_STATES:
                self.attempt_starts.pop(task.id, None)
        if not self.queues:
            return
        if kind == "event":
            event = ledger.get_event(record_id)
            if event is None or event.kind not in ("msg_in", "msg_out"):
                return
            kind = "message"
        for queue in self.queues:
            if queue.full():
                # A disconnected or blocked client reconnects and refreshes its state.
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait({"kind": kind, "id": record_id})

    def started_at(self, task: Task) -> int | None:
        if task.state not in LIVE_TASK_STATES or task.attempt == 0:
            return None
        started = self.attempt_starts.get(task.id)
        return started[1] if started and started[0] == task.attempt else task.updated_at

    async def events(self) -> AsyncIterator[str]:
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self.queues.add(queue)
        try:
            yield ": connected\n\n"
            while not self.closed:
                try:
                    change = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield "event: ping\ndata: {}\n\n"
                    continue
                if change is None:
                    return
                yield f"event: change\ndata: {json.dumps(change, separators=(',', ':'))}\n\n"
        finally:
            self.queues.discard(queue)


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.continuum_session_secret, salt="continuum-owner-session")


def _is_owner(request: Request, settings: Settings) -> bool:
    cookie = request.cookies.get(COOKIE_NAME)
    if not cookie or not settings.continuum_session_secret:
        return False
    try:
        return _serializer(settings).loads(cookie, max_age=SESSION_SECONDS) == "owner"
    except BadData:
        return False


def _scheme(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
    return forwarded if forwarded in ("http", "https") else request.url.scheme


def _public_url(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-host", "").split(",", 1)[0].strip()
    host = forwarded or request.headers.get("host", "")
    if not re.fullmatch(r"[a-zA-Z0-9.:[\]-]+", host):
        return None
    try:
        authority = urlsplit(f"//{host}")
        hostname = authority.hostname
        port = authority.port
    except ValueError:
        return None
    if not hostname or hostname.rstrip(".").lower() == "localhost":
        return None
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        if "." not in hostname or hostname.endswith(".localhost"):
            return None
    else:
        if address.is_loopback or address.is_unspecified:
            return None
    if port == 0:
        return None
    return f"{_scheme(request)}://{authority.netloc}"


def _record_public_url(request: Request) -> None:
    if url := _public_url(request):
        ledger = get_ledger()
        if ledger.kv_get("public_base_url") != url:
            ledger.kv_set("public_base_url", url)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    settings = get_settings()
    ledger = get_ledger()
    app.state.change_stream = ChangeStream(ledger)
    warnings = settings.warnings()
    app.state.warnings = warnings
    app.state.tracing = False
    if not settings.continuum_session_secret:
        warnings.append("CONTINUUM_SESSION_SECRET missing: web login impossible.")
    trace = front.optional_module("telemetry")
    if trace is not None:
        try:
            app.state.tracing = bool(trace.init()) and settings.tracing_enabled
        except Exception as exc:  # noqa: BLE001
            front.warn_unavailable("TraceRoot", type(exc).__name__)
    if settings.tracing_enabled and not app.state.tracing:
        warnings.append("TraceRoot could not start. Runs are not traced.")
    try:
        vertical.load_site_vault()
    except Exception as exc:  # noqa: BLE001
        front.warn_unavailable("site vault seed", type(exc).__name__)
        warnings.append("Site vault could not start.")

    runner = None
    runner_module = front.optional_module("runner")
    if runner_module is not None:
        try:
            runner = runner_module.get_runner()
            await runner.start()
        except Exception as exc:  # noqa: BLE001
            front.warn_unavailable("runner startup", type(exc).__name__)
            warnings.append("Task runner is unavailable.")
    else:
        warnings.append("Task runner is unavailable.")

    learner_task = None
    learn = front.optional_module("learn")
    if learn is not None:
        try:
            learner = learn.get_learner()

            async def learner_loop():
                try:
                    await learner.loop()
                except Exception as exc:  # noqa: BLE001
                    front.warn_unavailable("learner loop", type(exc).__name__)
                    warnings.append("Skill learner stopped.")

            learner_task = asyncio.create_task(learner_loop(), name="continuum-learner")
        except Exception as exc:  # noqa: BLE001
            front.warn_unavailable("learner startup", type(exc).__name__)
            warnings.append("Skill learner is unavailable.")
    else:
        warnings.append("Skill learner is unavailable.")

    photon = None
    if settings.photon_enabled:
        photon_module = front.optional_module("channels.photon")
        if photon_module is not None:
            try:
                photon = photon_module.get_photon_channel()
                await photon.start()
            except Exception as exc:  # noqa: BLE001
                front.warn_unavailable("Photon startup", type(exc).__name__)
                warnings.append("Photon could not start. The web channel is available.")
    for warning in warnings:
        log.warning("%s", warning)
    try:
        yield
    finally:
        app.state.change_stream.closed = True
        if photon is not None:
            try:
                await photon.stop()
            except Exception as exc:  # noqa: BLE001
                front.warn_unavailable("Photon shutdown", type(exc).__name__)
        if runner is not None:
            try:
                await runner.stop()
            except Exception as exc:  # noqa: BLE001
                front.warn_unavailable("runner shutdown", type(exc).__name__)
        if learner_task is not None:
            learner_task.cancel()
            with suppress(asyncio.CancelledError):
                await learner_task
        if trace is not None:
            try:
                trace.shutdown()
            except Exception as exc:  # noqa: BLE001
                front.warn_unavailable("TraceRoot shutdown", type(exc).__name__)


def _trace_url(trace_id: str | None) -> str | None:
    if not trace_id:
        return None
    trace = front.optional_module("telemetry")
    if trace is not None:
        try:
            return trace.trace_url(trace_id)
        except Exception as exc:  # noqa: BLE001
            front.warn_unavailable("TraceRoot link", type(exc).__name__)
    return None


def _task_or_404(task_id: str) -> Task:
    task = get_ledger().get_task(task_id)
    if task is None:
        raise HTTPException(404, "Task not found.")
    return task


def _task_details(task: Task, stream: ChangeStream) -> tuple[dict, list[Run], list[dict]]:
    ledger = get_ledger()
    runs = ledger.runs_for_task(task.id)
    latest = runs[-1] if runs else None
    guidance = [
        {"id": event.id, "ts": event.ts, "text": event.text}
        for event in ledger.events_for_task(task.id, ["guidance"])
    ]
    if task.mode == "replay":
        badge = "Repair" if latest and latest.repairs > 0 else "Replay"
        skill = (
            ledger.get_skill(task.skill, task.skill_version) if task.skill and task.skill_version else None
        )
        level = skill.level if skill else "L2"
    else:
        badge, level = ("Guided", "L1") if guidance else ("Explore", "L0")
    receipt = ledger.get_receipt(task.id)
    started_at = stream.started_at(task)
    metrics = latest.model_dump(include=RUN_SUMMARY_KEYS) if latest else None
    if started_at is not None and sum(run.mode != "dry_run" for run in runs) < task.attempt:
        metrics = dict.fromkeys(RUN_SUMMARY_KEYS)
        metrics["seconds"] = max(0, now_ms() - started_at) / 1000
    summary = {
        **task.model_dump(
            mode="json",
            include={
                "id",
                "text",
                "state",
                "mode",
                "skill",
                "skill_version",
                "attempt",
                "created_at",
                "updated_at",
                "error",
                "replay_url",
            },
        ),
        "badge": badge,
        "level": level,
        "has_viewer": bool(task.viewer_url) and task.state in LIVE_TASK_STATES,
        "receipt": receipt,
        "started_at": started_at,
        "metrics": metrics,
        "trace_url": _trace_url(task.trace_id or (latest.trace_id if latest else None)),
    }
    return summary, runs, guidance


def _learning_function(name: str):
    learn = front.optional_module("learn")
    return getattr(learn, name, None) if learn is not None else None


def _waste(task_id: str):
    if waste_report := _learning_function("waste_report"):
        try:
            return waste_report(task_id)
        except Exception as exc:  # noqa: BLE001
            front.warn_unavailable("learner waste report", type(exc).__name__)
    return None


def _read_skill_file(path: Path, root: Path) -> str:
    try:
        resolved = path.resolve()
        if resolved.is_relative_to(root.resolve()):
            return resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        pass
    return ""


def _version_details(row: SkillRow) -> dict:
    root = get_settings().skills_dir
    code_path = Path(row.code_path) if row.code_path else root / row.name / f"v{row.version}.py"
    if not code_path.is_absolute():
        relative = root / code_path
        code_path = relative if relative.exists() else code_path
    skill_yaml = _read_skill_file(code_path.with_suffix(".yaml"), root)
    if not skill_yaml and row.status == "active":
        skill_yaml = _read_skill_file(code_path.with_name("skill.yaml"), root)
    return {
        **row.model_dump(include={"version", "status", "level", "validation", "learned_from", "created_at"}),
        "code": _read_skill_file(code_path, root),
        "skill_yaml": skill_yaml,
    }


def _skill_runs(skill: str) -> tuple[list[Run], Run | None, Run | None]:
    ledger = get_ledger()
    named = ledger.list_runs(skill=skill)
    source_ids = dict.fromkeys(
        task_id for row in ledger.skill_versions(skill) for task_id in front.skill_source_task_ids(row)
    )
    taught = [run for task_id in source_ids for run in ledger.runs_for_task(task_id) if run.mode == "explore"]
    runs = sorted(
        {run.id: run for run in [*taught, *named]}.values(),
        key=lambda run: (run.created_at, run.mode != "explore"),
    )
    first = (
        min(taught, key=lambda run: run.created_at)
        if taught
        else next(
            (run for run in runs if run.mode != "dry_run"),
            None,
        )
    )
    latest = next((run for run in reversed(runs) if run.mode == "replay"), None)
    return runs, first, latest


def _run_data(run: Run | None) -> dict | None:
    return {**run.model_dump(), "trace_url": _trace_url(run.trace_id)} if run else None


def _eval_response(result: dict) -> dict:
    summary = result.get("summary") or result.get("error")
    if not isinstance(summary, str):
        cases = result.get("cases_total", 0)
        if cases:
            baseline = sum(row.get("passed") is True for row in result.get("baseline", []))
            candidate = sum(row.get("passed") is True for row in result.get("candidate", []))
            summary = f"Explore passed {baseline}/{cases} cases. Replay passed {candidate}/{cases}."
        else:
            summary = "Skill evaluation completed."
    return {
        "ok": result.get("ok", not result.get("error")),
        "summary": summary,
        "url": result.get("url") or result.get("eval_url"),
    }


def _link(value: str) -> str | None:
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    return value if url.scheme in ("http", "https") and url.netloc else None


def _receipt_page(task: Task) -> HTMLResponse:
    receipt = get_ledger().get_receipt(task.id)
    heading = "Verified receipt" if receipt and receipt.verified else "Task receipt"
    fields = [f"<p>{escape(task.text)}</p>", f"<p>Status: {escape(task.state.replace('_', ' '))}</p>"]
    if receipt:
        if receipt.confirmation:
            fields.append(f"<p>Confirmation: <strong>{escape(receipt.confirmation)}</strong></p>")
        if receipt.answer is not None:
            answer = (
                receipt.answer
                if isinstance(receipt.answer, str)
                else json.dumps(receipt.answer, ensure_ascii=False)
            )
            fields.append(f"<p>{escape(answer)}</p>")
        if receipt.evidence_span:
            fields.append(f"<blockquote>{escape(receipt.evidence_span)}</blockquote>")
        if receipt.gap:
            fields.append(f"<p>Verification gap: {escape(receipt.gap)}</p>")
        if source := _link(receipt.source_url):
            fields.append(f'<a href="{escape(source)}">Verification source</a>')
        if replay := _link(receipt.replay_url or task.replay_url or ""):
            fields.append(f'<a href="{escape(replay)}">Replay</a>')
    if task.error and (receipt is None or task.error != receipt.gap):
        fields.append(f"<p>{escape(task.error)}</p>")
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{heading} · Continuum</title><style>"
        "body{font:16px/1.55 system-ui;margin:8vh auto;padding:0 1rem;max-width:40rem;color:#17231e}"
        "blockquote{margin:1rem 0;padding:0 1rem;border-left:3px solid #4c7b5d;white-space:pre-wrap}"
        "a{display:inline-block;margin-right:1rem;color:#25573b}</style></head>"
        f"<body><main><h1>{heading}</h1>{''.join(fields)}</main></body></html>"
    )


async def _practice(scope, receive, send) -> None:
    module = front.optional_module("practice.app")
    practice = getattr(module, "practice_app", None)
    if practice is None:
        response = JSONResponse({"detail": "Practice site is unavailable."}, status_code=503)
        await response(scope, receive, send)
    else:
        await practice(scope, receive, send)


def create_app() -> FastAPI:
    application = FastAPI(lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @application.middleware("http")
    async def authenticate(request: Request, call_next):
        settings = get_settings()
        path = request.scope.get("path", request.url.path)
        request.state.authed = _is_owner(request, settings)
        protected = path.startswith(("/api/", "/t/"))
        public_api = (request.method, path) in {
            ("POST", "/api/login"),
            ("GET", "/api/me"),
            ("GET", "/api/public/channels"),
            ("POST", "/api/public/join"),
        }
        if protected and not public_api and not request.state.authed:
            return JSONResponse({"detail": "Authentication required."}, status_code=401)
        if request.state.authed and not path.startswith("/practice"):
            _record_public_url(request)
        response = await call_next(request)
        if protected:
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @application.post("/api/login")
    async def login(body: PasswordBody, request: Request):
        settings = get_settings()
        matches = hmac.compare_digest(body.password.encode(), settings.continuum_ui_password.encode())
        if not matches or not settings.continuum_ui_password or not settings.continuum_session_secret:
            raise HTTPException(401, "Invalid password.")
        response = JSONResponse({"ok": True})
        response.set_cookie(
            COOKIE_NAME,
            _serializer(settings).dumps("owner"),
            httponly=True,
            samesite="lax",
            secure=_scheme(request) == "https",
            max_age=SESSION_SECONDS,
        )
        _record_public_url(request)
        return response

    @application.post("/api/logout")
    async def logout():
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE_NAME, httponly=True, samesite="lax")
        return response

    @application.get("/api/me")
    async def me(request: Request):
        try:
            pack = vertical.load_vertical()
            summary = {"name": pack.name, "pitch": pack.pitch}
        except Exception as exc:  # noqa: BLE001
            front.warn_unavailable("vertical metadata", type(exc).__name__)
            summary = {"name": get_settings().continuum_vertical, "pitch": ""}
        return {
            "authed": request.state.authed,
            "warnings": application.state.warnings,
            "vertical": summary,
            "browser": get_settings().continuum_browser,
            "tracing": application.state.tracing,
        }

    @application.post("/api/public/join")
    async def public_join(request: Request):
        from .travel.join import join

        try:
            body = await request.json()
            return await join(str((body or {}).get("phone", "")), request.client.host if request.client else "?")
        except ValueError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        except PermissionError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=429)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"detail": f"Couldn't set you up right now ({type(exc).__name__})."}, status_code=502)

    @application.get("/api/public/channels")
    async def public_channels() -> list[dict[str, str]]:
        settings = get_settings()
        imessage = settings.continuum_imessage_handle.strip()
        sms = settings.continuum_sms_handle.strip()
        whatsapp = settings.continuum_whatsapp_handle.strip()
        telegram = settings.continuum_telegram_handle.strip()
        email = settings.continuum_email_address.strip()

        imessage_recipient = quote(imessage, safe="@+") if "@" in imessage else re.sub(r"[^0-9]", "", imessage)
        sms_recipient = re.sub(r"[^0-9]", "", sms)
        whatsapp_recipient = re.sub(r"[^0-9]", "", whatsapp)
        telegram_recipient = quote(telegram.lstrip("@"), safe="")
        email_recipient = quote(email, safe="@+")
        channels = (
            ("imessage", imessage, f"sms:{imessage_recipient}&body={CHANNEL_PREFILL}"),
            ("sms", sms, f"sms:{sms_recipient}?body={CHANNEL_PREFILL}"),
            ("whatsapp", whatsapp, f"https://wa.me/{whatsapp_recipient}?text={CHANNEL_PREFILL}"),
            ("telegram", telegram, f"https://t.me/{telegram_recipient}?start=hello"),
            ("email", email, f"mailto:{email_recipient}?subject={CHANNEL_PREFILL}"),
        )
        return [{"id": id_, "handle": handle, "href": href} for id_, handle, href in channels if handle]

    @application.post("/api/messages")
    async def message(body: MessageBody):
        return await web.receive(body.text)

    @application.get("/api/thread")
    async def thread():
        return web.thread()

    @application.get("/api/tasks")
    async def tasks():
        return {
            "tasks": [
                _task_details(task, application.state.change_stream)[0] for task in get_ledger().list_tasks()
            ]
        }

    @application.get("/api/tasks/{task_id}")
    async def task_detail(task_id: str):
        task = _task_or_404(task_id)
        summary, runs, guidance = _task_details(task, application.state.change_stream)
        ledger = get_ledger()
        steps = [
            {
                "id": event.id,
                "ts": event.ts,
                **{
                    key: event.meta.get(key)
                    for key in (
                        "op",
                        "intent",
                        "ok",
                        "selector_used",
                        "error",
                        "mode",
                        "url_after",
                        "ms",
                    )
                },
            }
            for event in ledger.events_for_task(task_id, ["action"])
        ]
        return {
            **summary,
            "params": task.params,
            "effect": task.effect,
            "steps": steps,
            "questions": ledger.questions_for_task(task_id),
            "runs": runs,
            "guidance": guidance,
            "waste": _waste(task_id),
        }

    @application.get("/api/tasks/{task_id}/viewer")
    async def viewer(task_id: str):
        url = _task_or_404(task_id).viewer_url
        if not url or not _link(url):
            raise HTTPException(404, "Viewer not available.")
        parts = urlsplit(url)
        view_keys = {"interactive", "mode"}
        if view_keys.intersection(dict(parse_qsl(parts.query, keep_blank_values=True))):
            query = urlencode(
                [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in view_keys]
            )
        else:
            query = parts.query
        query = f"{query}&" if query else ""
        return {"viewer_url": urlunsplit(parts._replace(query=f"{query}interactive=0&mode=embed-minimal"))}

    @application.post("/api/tasks/{task_id}/cancel")
    async def cancel(task_id: str):
        task = _task_or_404(task_id)
        cancelled = front.cancel_task(task_id)
        if cancelled:
            await front.flush_pending(task.thread_id)
        return {"ok": cancelled}

    @application.post("/api/questions/{question_id}/answer")
    async def answer(question_id: str, body: AnswerBody):
        try:
            question = await front.answer_question(
                question_id, option_index=body.option_index, text=body.text
            )
        except KeyError as exc:
            raise HTTPException(404, "Question not found.") from exc
        except IllegalTransition as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"ok": True, "question": question}

    @application.get("/api/skills")
    async def skills():
        ledger = get_ledger()
        cards = []
        for name in ledger.list_skill_names():
            rows = ledger.skill_versions(name)
            active = ledger.active_skill(name)
            representative = active or rows[-1]
            history, first, latest = _skill_runs(name)
            runs = [run for run in history if run.mode != "dry_run"]
            latest = latest or (runs[-1] if runs else None)
            cards.append(
                {
                    "name": name,
                    "site": representative.site,
                    "trigger": representative.trigger,
                    "active_version": active.version if active else None,
                    "level": representative.level,
                    "versions": [
                        row.model_dump(include={"version", "status", "level", "created_at"}) for row in rows
                    ],
                    "stats": {
                        "runs": len(runs),
                        "verified": sum(run.verified is True for run in runs),
                        "last_seconds": latest.seconds if latest else None,
                        "first_seconds": first.seconds if first else None,
                    },
                    "params": representative.params_schema,
                }
            )
        return {"skills": cards}

    @application.get("/api/skills/{name}")
    async def skill_detail(name: str):
        ledger = get_ledger()
        rows = ledger.skill_versions(name)
        if not rows:
            raise HTTPException(404, "Skill not found.")
        versions = [_version_details(row) for row in rows]
        diff = None
        if len(versions) >= 2:
            previous, current = versions[-2:]
            diff = {
                "from": previous["version"],
                "to": current["version"],
                "unified": "".join(
                    difflib.unified_diff(
                        previous["code"].splitlines(keepends=True),
                        current["code"].splitlines(keepends=True),
                        fromfile=f"v{previous['version']}.py",
                        tofile=f"v{current['version']}.py",
                    )
                ),
            }
        source = dict.fromkeys(task_id for row in rows for task_id in front.skill_source_task_ids(row))
        latest_source = front.skill_source_task_ids(rows[-1])
        guidance = {
            event.id: {"id": event.id, "text": event.text}
            for task_id in source
            for event in ledger.events_for_task(task_id, ["guidance"])
        }
        for row in rows:
            for event_id in row.learned_from.get("guidance_event_ids") or []:
                event = ledger.get_event(event_id)
                if event and event.kind == "guidance":
                    guidance[event.id] = {"id": event.id, "text": event.text}
        raw_eval = ledger.kv_get(f"eval:{name}")
        return {
            "name": name,
            "versions": versions,
            "diff": diff,
            "guidance": list(guidance.values()),
            "waste_report": _waste(latest_source[-1]) if latest_source else None,
            "eval": json.loads(raw_eval) if raw_eval else None,
        }

    @application.post("/api/skills/{name}/eval")
    async def evaluate(name: str):
        ledger = get_ledger()
        skill = ledger.active_skill(name)
        if skill is None:
            raise HTTPException(404, "Active skill not found.")
        evaluate_skill = _learning_function("evaluate")
        if evaluate_skill is None:
            response = {"ok": False, "summary": "Skill evaluation is unavailable.", "url": None}
        else:
            try:
                response = _eval_response(await evaluate_skill(name, skill.version))
            except Exception as exc:  # noqa: BLE001
                front.warn_unavailable("skill evaluation", type(exc).__name__)
                response = {"ok": False, "summary": "Skill evaluation failed.", "url": None}
        ledger.kv_set(f"eval:{name}", json.dumps(response))
        return response

    @application.get("/api/runs")
    async def runs(skill: str | None = None):
        if skill:
            data, first, latest = _skill_runs(skill)
        else:
            data = get_ledger().list_runs()
            comparable = [run for run in data if run.mode != "dry_run"]
            first, latest = (comparable[0], comparable[-1]) if comparable else (None, None)
        return {
            "runs": [_run_data(run) for run in data],
            "first": _run_data(first),
            "latest": _run_data(latest),
        }

    @application.get("/api/stream")
    async def stream():
        return StreamingResponse(
            application.state.change_stream.events(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @application.get("/t/{task_id}", response_class=HTMLResponse)
    async def receipt(task_id: str):
        return _receipt_page(_task_or_404(task_id))

    @application.post("/hooks/primitive")
    async def primitive_hook(request: Request):
        primitive = front.optional_module("channels.primitive")
        if primitive is None:
            raise HTTPException(404, "Primitive is disabled.")
        try:
            return primitive.ingest_webhook(await request.body(), request.headers.get("Primitive-Signature"))
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(401, str(exc)) from exc
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, "Invalid Primitive payload.") from exc

    @application.get("/")
    async def landing():
        page = SITE_DIR / "index.html"
        if not page.is_file():
            raise HTTPException(503, "The landing page is unavailable.")
        return FileResponse(page)

    @application.get("/app")
    async def index():
        page = UI_DIR / "index.html"
        if not page.is_file():
            raise HTTPException(503, "The web UI is unavailable.")
        return FileResponse(page)

    assets = SITE_DIR / "assets"
    if assets.is_dir():
        application.mount("/assets", StaticFiles(directory=assets), name="assets")
    if UI_DIR.is_dir():
        application.mount("/ui", StaticFiles(directory=UI_DIR), name="ui")
    application.mount("/practice", _practice, name="practice")
    return application


app = create_app()
