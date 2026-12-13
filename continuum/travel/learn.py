"""Self-improvement: after every plan, read the run's own trace and rewrite the playbook for that request type.

1. Collect the trace: TraceRoot (fetch_trace) when available, plus the local board log (every agent step,
   tool result, question, memory hit, agent-to-agent message and contact message).
2. Waste report (code, no model): questions the owner had to answer, approvals asked, failed tool calls,
   repeated identical tool calls, agent-to-agent round trips, idle waits, steps and seconds per agent.
3. Lesson (smart model): given the waste report, the step log and the current playbook, write the next
   playbook: short "how to do this request type" lines. Also learns site routes for the browser.
4. Guard: playbooks change HOW work is done, never WHAT is allowed. Lines that grant permissions are dropped.
5. Version it (t_playbooks v1 → v2 …) with provenance (plan id, trace id), and tell the owner what changed.
"""

from __future__ import annotations

import json
import re
from collections import Counter

from .. import llm, telemetry
from ..models import now_ms
from .models import Lesson

_PERMISSION = re.compile(r"without (asking|approval|confirm)|auto-?approv|go ahead and (book|pay)|"
                         r"(book|pay|reserve) (it )?(automatically|directly)", re.IGNORECASE)


def waste_report(brain, plan) -> dict:
    log = brain.board_log(plan.id)
    steps = [e for e in log if e["kind"] == "step"]
    calls = Counter(
        (e["author"], e["body"].get("tool"), json.dumps(e["body"].get("args"), sort_keys=True, default=str))
        for e in steps if e["body"].get("tool") not in ("finish", "post")
    )
    per_agent = Counter(e["author"] for e in steps)
    failed = [
        {"agent": e["author"], "tool": e["body"].get("tool"), "error": str(e["body"].get("result"))[:160]}
        for e in steps if str(e["body"].get("result", "")).startswith("ERROR")
    ]
    asked = [{"key": e["key"], "answer": e["body"]} for e in log if e["kind"] == "answer"]
    browse = [e["body"] for e in log if e["kind"] == "browse"]
    m = brain.metrics(plan)
    return {
        "seconds": m["seconds"], "model_calls": m["llm_calls"], "steps": m["steps"],
        "steps_per_agent": dict(per_agent),
        "owner_questions": asked, "approvals_asked": m["approvals_asked"], "memory_hits": m["memory_hits"],
        "failed_tool_calls": failed[:10],
        "repeated_tool_calls": [{"agent": a, "tool": t, "args": args[:120], "times": n}
                                for (a, t, args), n in calls.items() if n > 1][:10],
        "agent_to_agent": m["agent_msgs"], "contact_msgs": m["contact_msgs"],
        "browser_routes": [{"host": b.get("host"), "steps": b.get("steps", [])[:14]} for b in browse],
        "agents": {j.spec.id: {"role": j.spec.role, "state": j.state, "summary": j.summary}
                   for j in plan.jobs.values()},
    }


def _trace_summary(trace: dict | None) -> dict | None:
    if not trace:
        return None
    spans = trace.get("spans") or trace.get("data", {}).get("spans") or []
    out = []
    for s in spans[:200]:
        name = s.get("name") or s.get("span_name")
        dur = s.get("duration_ms") or s.get("latency_ms") or s.get("duration")
        if name:
            out.append({"span": name, "ms": dur})
    return {"span_count": len(spans), "spans": out[:80]}


async def reflect(brain, plan) -> dict | None:
    report = waste_report(brain, plan)
    trace = None
    if plan.trace_id and telemetry.enabled():
        try:
            trace = await telemetry.fetch_trace(plan.trace_id, retries=2, delay_s=2.0)
        except Exception:  # noqa: BLE001
            trace = None
    trace_view = _trace_summary(trace)
    steps = [
        {"agent": e["author"], "tool": e["body"].get("tool"), "args": e["body"].get("args"),
         "result": str(e["body"].get("result", ""))[:300]}
        for e in brain.board_log(plan.id) if e["kind"] == "step"
    ][-40:]
    messages = [
        {"role": "system", "content": (
            "You improve a personal travel agent from its own run traces. Write the next PLAYBOOK for this "
            "request type: <= 8 short imperative lines another run of the same team will follow. Aim at the "
            "waste you see: questions the owner had to answer (note the answer is now remembered; say which "
            "agent should rely on memory), approvals, failed or repeated tool calls, extra agent round trips, "
            "sequential work that could run in parallel, slow tools. For a browser route that worked, add a "
            "line exactly like 'site <host>: <step>; <step>; …' with the steps that worked. Keep lines that "
            "still apply, drop ones the trace shows were useless. NEVER add a line that grants permission to "
            "book, pay, reserve or skip approval; learning changes how, never what is allowed. In `changes` "
            "cite the trace evidence for each change.")},
        {"role": "user", "content": json.dumps({
            "request_type": plan.out.request_type, "request": plan.text,
            "current_playbook": plan.playbook, "waste_report": report, "step_log": steps,
            "traceroot_trace": trace_view,
        }, default=str)},
    ]
    with telemetry.span("learn.reflect", type="agent", request_type=plan.out.request_type):
        lesson = await llm.structured("smart", messages, Lesson, name="travel.reflect")
    lines = [ln.strip()[:240] for ln in lesson.playbook if ln.strip() and not _PERMISSION.search(ln)][:8]
    if lines == plan.playbook:
        return None
    _, current = brain.playbook(plan.out.request_type)
    version = current + 1
    source = {"plan_id": plan.id, "trace_id": plan.trace_id, "trace_source": "traceroot" if trace else "local",
              "waste": {k: report[k] for k in ("seconds", "model_calls", "steps", "approvals_asked",
                                                "memory_hits", "agent_to_agent")},
              "owner_questions": len(report["owner_questions"]), "changes": lesson.changes[:8]}
    with brain.ledger.tx() as c:
        c.execute(
            "INSERT INTO t_playbooks(request_type,version,lines_json,source_json,created_at) VALUES(?,?,?,?,?)",
            (plan.out.request_type, version, json.dumps(lines), json.dumps(source, default=str), now_ms()),
        )
    telemetry.flush()
    if brain.verbose:
        changes = "\n".join(f"• {c[:200]}" for c in lesson.changes[:4])
        await brain.say(plan.thread_id,
                        f"🧠 Learned from this run's trace ({source['trace_source']}): playbook "
                        f"“{plan.out.request_type}” v{current} → v{version}\n{changes}")
    return {"version": version, "lines": lines, "source": source}
