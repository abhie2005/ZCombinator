"""End-to-end driver through the real HTTP API (acts as the owner on the web channel).

    uv run python scripts/e2e.py --base http://127.0.0.1:8000 "Renew my parking permit P-1001 for 3 months"

Answers Needs-you cards like a human would on the demo:
- approval with an add-on in the effect (or a total that includes one) -> free-text guidance:
  "No. Never add priority mailing — untick it."
- other approvals -> Approve
- guidance cards about the add-on -> the same guidance; other guidance -> first option
- remember_rule -> Yes (option 0)
Prints the task outcome, receipt and run metrics. Exit code 0 only when the task ends `done` and verified.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

GUIDANCE = "No. Never add priority mailing — untick it, I only want the permit itself."


def password() -> str:
    pw = os.environ.get("CONTINUUM_UI_PASSWORD")
    if pw:
        return pw
    env = Path(__file__).resolve().parent.parent / ".env"
    for line in env.read_text().splitlines():
        if line.startswith("CONTINUUM_UI_PASSWORD="):
            return line.split("=", 1)[1].strip()
    sys.exit("CONTINUUM_UI_PASSWORD not set")


def mentions_addon(card: dict) -> bool:
    blob = json.dumps(card).lower()
    return "priority" in blob or "addon" in blob or "add-on" in blob or "mailing" in blob


def addon_selected(card: dict) -> bool:
    """True when the effect being approved still includes the paid add-on: its total carries the $4.99
    (…99 cents) or an extras flag says it is selected."""
    eff = card.get("effect") or {}
    amt = eff.get("amount_minor")
    if isinstance(amt, int) and amt % 100 == 99:
        return True
    for k, v in (eff.get("extras") or {}).items():
        val = str(v).strip().lower()
        if ("mail" in k.lower() or "addon" in k.lower()) and (
            val in ("true", "yes", "selected", "on", "1", "checked", "included") or "priority" in val
        ):
            return True
    return False


def answer(c: httpx.Client, q: dict, *, approve_addons: bool, answered: set[str], log) -> None:
    if q["id"] in answered:
        return
    card = q["card"]
    kind = card["kind"]
    body: dict
    if kind == "approval":
        if addon_selected(card) and not approve_addons:
            body = {"text": GUIDANCE}
        else:
            body = {"option_index": 0}
    elif kind == "remember_rule":
        body = {"option_index": 0}
    elif kind == "guidance" and mentions_addon(card):
        body = {"text": GUIDANCE}
    elif kind == "missing_param":
        body = {"text": "3 months"}
    else:
        body = {"option_index": 0} if card.get("options") else {"text": "Use your best judgment within my rules."}
    log(f"  ? [{kind}] {card['question'][:140]!r} -> {body}")
    r = c.post(f"/api/questions/{q['id']}/answer", json=body)
    log(f"    answer -> {r.status_code}")
    answered.add(q["id"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("text")
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--approve-addons", action="store_true")
    ap.add_argument("--reset", action="store_true", help="POST /practice/__reset first")
    ap.add_argument("--config", default=None, help='practice toggles JSON, e.g. {"rename_renew": true}')
    ap.add_argument("--wait-remember", type=float, default=45, help="seconds to wait for a Remember-this card")
    a = ap.parse_args()
    t0 = time.time()

    def log(msg: str) -> None:
        print(f"[{time.time() - t0:6.1f}s] {msg}", flush=True)

    c = httpx.Client(base_url=a.base, timeout=60, follow_redirects=True)
    if a.reset:
        c.post("/practice/__reset")
    if a.config:
        c.post("/practice/__config", json=json.loads(a.config))
    r = c.post("/api/login", json={"password": password()})
    if r.status_code != 200:
        log(f"login failed {r.status_code}")
        return 2
    known = {t["id"] for t in c.get("/api/tasks").json()["tasks"]}
    r = c.post("/api/messages", json={"text": a.text})
    log(f"sent: {a.text!r} -> {r.status_code} {r.text[:200]}")
    task_id = (r.json().get("routed") or {}).get("task_id")
    answered: set[str] = set()
    last_state = None
    deadline = time.time() + a.timeout
    while time.time() < deadline:
        if not task_id:
            new = [t for t in c.get("/api/tasks").json()["tasks"] if t["id"] not in known]
            if new:
                task_id = new[-1]["id"]
                log(f"task {task_id}")
        th = c.get("/api/thread").json()
        if th.get("open_question"):
            answer(c, th["open_question"], approve_addons=a.approve_addons, answered=answered, log=log)
        if task_id:
            t = c.get(f"/api/tasks/{task_id}").json()
            if t["state"] != last_state:
                log(f"state={t['state']} mode={t.get('mode')} badge={t.get('badge')} skill={t.get('skill')} v{t.get('skill_version')}")
                last_state = t["state"]
            if t["state"] in ("done", "unverified", "failed", "cancelled"):
                break
        time.sleep(1.5)
    else:
        log("TIMEOUT")
        return 3
    t = c.get(f"/api/tasks/{task_id}").json()
    # give "Remember this?" a moment, answer it
    end = time.time() + a.wait_remember
    while time.time() < end:
        q = c.get("/api/thread").json().get("open_question")
        if q and q["card"]["kind"] == "remember_rule":
            answer(c, q, approve_addons=a.approve_addons, answered=answered, log=log)
            break
        time.sleep(2)
    rc = t.get("receipt") or {}
    m = t.get("metrics") or {}
    log(f"RESULT state={t['state']} verified={rc.get('verified')} conf={rc.get('confirmation')} gap={rc.get('gap')}")
    log(f"evidence: {rc.get('evidence_span')!r}")
    log(f"metrics: {json.dumps(m)}")
    log(f"trace: {t.get('trace_url')}  replay: {t.get('replay_url')}")
    if t.get("error"):
        log(f"error: {t['error']}")
    msgs = c.get("/api/thread").json()["messages"][-4:]
    for mm in msgs:
        if mm["direction"] == "out":
            log(f"agent> {mm['text'][:400]}")
    return 0 if t["state"] == "done" and rc.get("verified") else 1


if __name__ == "__main__":
    sys.exit(main())
