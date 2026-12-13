"""The ledger: SQLite (WAL + FTS5). The SOLE writer of durable state (invariant I1).

API is synchronous: every call is a short local SQLite transaction guarded by one RLock,
so it is safe from the asyncio loop and from worker threads alike. Nothing else in the
codebase may execute INSERT/UPDATE/DELETE against the database.

Change notifications: `ledger.on_change(fn)` registers `fn(kind, id)` which is called after
every committed write (kind in task|event|question|skill|run|item|commit|kv). Callbacks must
be cheap and must not raise (exceptions are swallowed). main.py bridges them to SSE.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .errors import IllegalTransition
from .models import (
    Answer,
    Effect,
    Event,
    Item,
    NeedsYouCard,
    Question,
    Receipt,
    Run,
    RunMetrics,
    SkillRow,
    Task,
    new_id,
    now_ms,
)

SCHEMA_VERSION = 1

DDL = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS tasks(
  id TEXT PRIMARY KEY,
  thread_id TEXT NOT NULL,
  channel TEXT NOT NULL CHECK(channel IN ('photon','web')),
  text TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('queued','running','needs_you','verifying','done','unverified','failed','cancelled')),
  mode TEXT CHECK(mode IN ('explore','replay')),
  skill TEXT, skill_version INTEGER,
  params_json TEXT NOT NULL DEFAULT '{}',
  effect_json TEXT,
  receipt_json TEXT,
  trace_id TEXT, notte_session_id TEXT, viewer_url TEXT, replay_url TEXT,
  attempt INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS tasks_thread ON tasks(thread_id, created_at);
CREATE INDEX IF NOT EXISTS tasks_state ON tasks(state, created_at);

CREATE TABLE IF NOT EXISTS events(
  id TEXT PRIMARY KEY, ts INTEGER NOT NULL, task_id TEXT,
  kind TEXT NOT NULL CHECK(kind IN ('msg_in','msg_out','obs','action','guidance','receipt','note')),
  author TEXT NOT NULL,
  channel TEXT NOT NULL,
  trust TEXT NOT NULL CHECK(trust IN ('trusted','provisional','tainted')),
  external_ref TEXT,
  text TEXT NOT NULL,
  meta_json TEXT NOT NULL DEFAULT '{}',
  UNIQUE(channel, external_ref));
CREATE INDEX IF NOT EXISTS events_task ON events(task_id, ts);
CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(text, content='events', content_rowid='rowid', tokenize='porter unicode61');
CREATE TRIGGER IF NOT EXISTS events_ai AFTER INSERT ON events BEGIN
  INSERT INTO events_fts(rowid, text) VALUES (new.rowid, new.text);
END;

CREATE TABLE IF NOT EXISTS items(
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('fact','preference','rule','site_note')),
  key TEXT NOT NULL,
  body_json TEXT NOT NULL,
  source_event_ids TEXT NOT NULL,
  version INTEGER NOT NULL, supersedes TEXT,
  status TEXT NOT NULL CHECK(status IN ('candidate','active','retired')),
  scope TEXT NOT NULL DEFAULT 'global',
  created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS items_key ON items(key, version);
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(key, body, content='', tokenize='porter unicode61');

CREATE TABLE IF NOT EXISTS skills(
  name TEXT NOT NULL, version INTEGER NOT NULL,
  level TEXT NOT NULL CHECK(level IN ('L2','L3')),
  status TEXT NOT NULL CHECK(status IN ('candidate','active','retired','rejected')),
  site TEXT NOT NULL, trigger TEXT NOT NULL,
  params_schema_json TEXT NOT NULL, effect_template_json TEXT NOT NULL, verify_json TEXT NOT NULL,
  code_path TEXT NOT NULL, code_sha TEXT NOT NULL,
  learned_from_json TEXT NOT NULL,
  validation_json TEXT, stats_json TEXT NOT NULL DEFAULT '{}',
  created_at INTEGER NOT NULL,
  PRIMARY KEY(name, version));
CREATE UNIQUE INDEX IF NOT EXISTS one_active_version ON skills(name) WHERE status='active';

CREATE TABLE IF NOT EXISTS questions(
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL, thread_id TEXT NOT NULL,
  card_json TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('open','answered','expired','cancelled')),
  answer_json TEXT, answer_event_id TEXT, opened_at INTEGER NOT NULL, answered_at INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_question_per_thread ON questions(thread_id) WHERE status='open';
CREATE INDEX IF NOT EXISTS questions_task ON questions(task_id, opened_at);

CREATE TABLE IF NOT EXISTS commits(
  business_key TEXT PRIMARY KEY, task_id TEXT NOT NULL, effect_json TEXT NOT NULL,
  approval_question_id TEXT,
  state TEXT NOT NULL CHECK(state IN ('reserved','sent','unknown','verified','failed')),
  confirmation TEXT, evidence_span TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS runs(
  id TEXT PRIMARY KEY, task_id TEXT, skill TEXT, skill_version INTEGER,
  mode TEXT NOT NULL CHECK(mode IN ('explore','replay','dry_run')),
  verified INTEGER, reached_commit INTEGER, interventions INTEGER NOT NULL DEFAULT 0,
  llm_calls INTEGER NOT NULL DEFAULT 0, nav_steps INTEGER NOT NULL DEFAULT 0, repairs INTEGER NOT NULL DEFAULT 0,
  seconds REAL, tokens_in INTEGER, tokens_out INTEGER, cached_tokens INTEGER, cost_usd REAL,
  trace_id TEXT, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS runs_skill ON runs(skill, created_at);

CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# Allowed task state edges (SPEC §5). Anything else raises IllegalTransition.
TRANSITIONS: set[tuple[str, str]] = {
    ("queued", "running"),
    ("running", "needs_you"),
    ("needs_you", "running"),
    ("needs_you", "queued"),
    ("running", "verifying"),
    ("verifying", "done"),
    ("verifying", "unverified"),
    ("running", "failed"),
    ("verifying", "failed"),
    ("queued", "cancelled"),
    ("running", "cancelled"),
    ("needs_you", "cancelled"),
}
TERMINAL = {"done", "unverified", "failed", "cancelled"}
ACTIVE = {"queued", "running", "needs_you", "verifying"}

_TASK_MUTABLE = {
    "mode", "skill", "skill_version", "params", "effect", "trace_id", "notte_session_id",
    "viewer_url", "replay_url", "error", "receipt", "attempt",
}


def _j(v: Any) -> str:
    if hasattr(v, "model_dump"):
        v = v.model_dump(mode="json")
    return json.dumps(v, ensure_ascii=False, default=str)


def _fts_quote(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


class Ledger:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._lock = threading.RLock()
        self._listeners: list[Callable[[str, str], None]] = []
        self._pending: list[tuple[str, str]] = []
        self._depth = 0
        self.init()

    # ------------------------------------------------------------ infra
    def init(self) -> None:
        with self._lock:
            self._conn.executescript(DDL)
            cur = self._conn.execute("SELECT value FROM kv WHERE key='schema_version'").fetchone()
            if cur is None:
                self._conn.execute("INSERT INTO kv(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def on_change(self, fn: Callable[[str, str], None]) -> None:
        self._listeners.append(fn)

    def _emit(self, kind: str, id_: str) -> None:
        self._pending.append((kind, id_))

    def _flush(self) -> None:
        pending, self._pending = self._pending, []
        for kind, id_ in pending:
            for fn in list(self._listeners):
                try:
                    fn(kind, id_)
                except Exception:  # listeners must never break writes
                    pass

    @contextmanager
    def tx(self):
        """Write transaction. Nested calls join the outer transaction."""
        with self._lock:
            outer = self._depth == 0
            if outer:
                self._conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self._conn
            except BaseException:
                self._depth -= 1
                if outer:
                    self._conn.execute("ROLLBACK")
                    self._pending = []
                raise
            else:
                self._depth -= 1
                if outer:
                    self._conn.execute("COMMIT")
                    self._flush()

    def _q(self, sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(args)).fetchall()

    def _q1(self, sql: str, args: Iterable[Any] = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, tuple(args)).fetchone()

    # ------------------------------------------------------------ tasks
    @staticmethod
    def _task(row: sqlite3.Row) -> Task:
        d = dict(row)
        return Task(
            id=d["id"], thread_id=d["thread_id"], channel=d["channel"], text=d["text"], state=d["state"],
            mode=d["mode"], skill=d["skill"], skill_version=d["skill_version"],
            params=json.loads(d["params_json"] or "{}"),
            effect=Effect.model_validate_json(d["effect_json"]) if d["effect_json"] else None,
            trace_id=d["trace_id"], notte_session_id=d["notte_session_id"], viewer_url=d["viewer_url"],
            replay_url=d["replay_url"], attempt=d["attempt"], error=d["error"],
            created_at=d["created_at"], updated_at=d["updated_at"],
        )

    def create_task(
        self, *, thread_id: str, channel: str, text: str, params: dict[str, Any] | None = None,
        skill: str | None = None, skill_version: int | None = None, mode: str | None = None,
        state: str = "queued",
    ) -> Task:
        """New tasks start 'queued' (ready) — or 'needs_you' when a missing_param card must be asked first."""
        if state not in ("queued", "needs_you"):
            raise IllegalTransition(f"new task cannot start in {state}")
        tid, ts = new_id("t"), now_ms()
        with self.tx() as c:
            c.execute(
                "INSERT INTO tasks(id,thread_id,channel,text,state,mode,skill,skill_version,params_json,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (tid, thread_id, channel, text, state, mode, skill, skill_version, _j(params or {}), ts, ts),
            )
            self._emit("task", tid)
        return self.get_task(tid)  # type: ignore[return-value]

    def get_task(self, task_id: str) -> Task | None:
        row = self._q1("SELECT * FROM tasks WHERE id=?", (task_id,))
        return self._task(row) if row else None

    def get_receipt(self, task_id: str) -> Receipt | None:
        row = self._q1("SELECT receipt_json FROM tasks WHERE id=?", (task_id,))
        return Receipt.model_validate_json(row["receipt_json"]) if row and row["receipt_json"] else None

    def list_tasks(self, *, thread_id: str | None = None, states: Iterable[str] | None = None, limit: int = 200) -> list[Task]:
        sql, args = "SELECT * FROM tasks WHERE 1=1", []
        if thread_id:
            sql += " AND thread_id=?"
            args.append(thread_id)
        if states:
            st = list(states)
            sql += f" AND state IN ({','.join('?' * len(st))})"
            args += st
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(limit)
        return [self._task(r) for r in self._q(sql, args)]

    def update_task(self, task_id: str, **fields: Any) -> Task:
        """Set non-state fields. State changes MUST go through transition()."""
        bad = set(fields) - _TASK_MUTABLE
        if bad:
            raise ValueError(f"update_task cannot set {bad}; use transition() for state")
        cols, args = [], []
        for k, v in fields.items():
            if k == "params":
                cols.append("params_json=?"); args.append(_j(v or {}))
            elif k == "effect":
                cols.append("effect_json=?"); args.append(_j(v) if v is not None else None)
            elif k == "receipt":
                cols.append("receipt_json=?"); args.append(_j(v) if v is not None else None)
            else:
                cols.append(f"{k}=?"); args.append(v)
        cols.append("updated_at=?"); args.append(now_ms())
        with self.tx() as c:
            c.execute(f"UPDATE tasks SET {', '.join(cols)} WHERE id=?", (*args, task_id))
            self._emit("task", task_id)
        return self.get_task(task_id)  # type: ignore[return-value]

    def transition(self, task_id: str, frm: str, to: str, **fields: Any) -> Task:
        """Compare-and-set state change along an allowed edge. Raises IllegalTransition otherwise."""
        if (frm, to) not in TRANSITIONS:
            raise IllegalTransition(f"illegal edge {frm} -> {to}")
        with self.tx() as c:
            cur = c.execute("SELECT state FROM tasks WHERE id=?", (task_id,)).fetchone()
            if cur is None:
                raise IllegalTransition(f"no task {task_id}")
            if cur["state"] != frm:
                raise IllegalTransition(f"task {task_id} is {cur['state']}, not {frm} (wanted -> {to})")
            c.execute("UPDATE tasks SET state=?, updated_at=? WHERE id=?", (to, now_ms(), task_id))
            if fields:
                self.update_task(task_id, **fields)
            self._emit("task", task_id)
        return self.get_task(task_id)  # type: ignore[return-value]

    def claim_next_queued(self) -> Task | None:
        """queued -> running for the oldest queued task; increments attempt. None if nothing queued."""
        with self.tx() as c:
            row = c.execute("SELECT id FROM tasks WHERE state='queued' ORDER BY created_at LIMIT 1").fetchone()
            if not row:
                return None
            c.execute(
                "UPDATE tasks SET state='running', attempt=attempt+1, error=NULL, updated_at=? WHERE id=? AND state='queued'",
                (now_ms(), row["id"]),
            )
            self._emit("task", row["id"])
        return self.get_task(row["id"])

    def finish(self, task_id: str, state: str, receipt: Receipt) -> Task:
        """verifying -> done|unverified with the receipt attached."""
        if state not in ("done", "unverified"):
            raise IllegalTransition(f"finish() only to done/unverified, not {state}")
        return self.transition(task_id, "verifying", state, receipt=receipt, replay_url=receipt.replay_url)

    def fail(self, task_id: str, error: BaseException | str) -> Task:
        """running|verifying -> failed, recording the error text."""
        msg = error if isinstance(error, str) else f"{type(error).__name__}: {error}"
        t = self.get_task(task_id)
        if t is None:
            raise IllegalTransition(f"no task {task_id}")
        return self.transition(task_id, t.state, "failed", error=msg[:2000])

    # ------------------------------------------------------------ events (L2)
    @staticmethod
    def _event(row: sqlite3.Row) -> Event:
        d = dict(row)
        return Event(
            id=d["id"], ts=d["ts"], task_id=d["task_id"], kind=d["kind"], author=d["author"],
            channel=d["channel"], trust=d["trust"], external_ref=d["external_ref"], text=d["text"],
            meta=json.loads(d["meta_json"] or "{}"),
        )

    def append_event(
        self, *, kind: str, author: str, channel: str, trust: str, text: str,
        task_id: str | None = None, external_ref: str | None = None, meta: dict[str, Any] | None = None,
    ) -> tuple[Event, bool]:
        """Append-only. Returns (event, created). Dedupes on (channel, external_ref)."""
        if external_ref:
            row = self._q1("SELECT * FROM events WHERE channel=? AND external_ref=?", (channel, external_ref))
            if row:
                return self._event(row), False
        eid = new_id("e")
        with self.tx() as c:
            c.execute(
                "INSERT INTO events(id,ts,task_id,kind,author,channel,trust,external_ref,text,meta_json)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (eid, now_ms(), task_id, kind, author, channel, trust, external_ref, text, _j(meta or {})),
            )
            self._emit("event", eid)
        return self.get_event(eid), True  # type: ignore[return-value]

    def get_event(self, event_id: str) -> Event | None:
        row = self._q1("SELECT * FROM events WHERE id=?", (event_id,))
        return self._event(row) if row else None

    def events_for_task(self, task_id: str, kinds: Iterable[str] | None = None) -> list[Event]:
        sql, args = "SELECT * FROM events WHERE task_id=?", [task_id]
        if kinds:
            k = list(kinds)
            sql += f" AND kind IN ({','.join('?' * len(k))})"
            args += k
        sql += " ORDER BY ts, rowid"
        return [self._event(r) for r in self._q(sql, args)]

    def thread_messages(self, thread_id: str, limit: int = 50) -> list[Event]:
        """msg_in / msg_out events whose meta.thread_id == thread_id, oldest first."""
        rows = self._q(
            "SELECT * FROM events WHERE kind IN ('msg_in','msg_out') AND json_extract(meta_json,'$.thread_id')=?"
            " ORDER BY ts DESC, rowid DESC LIMIT ?",
            (thread_id, limit),
        )
        return [self._event(r) for r in reversed(rows)]

    def event_neighbors(self, event_id: str, n: int = 2) -> list[Event]:
        row = self._q1("SELECT rowid FROM events WHERE id=?", (event_id,))
        if not row:
            return []
        rid = row["rowid"]
        rows = self._q("SELECT * FROM events WHERE rowid BETWEEN ? AND ? ORDER BY rowid", (rid - n, rid + n))
        return [self._event(r) for r in rows]

    def search_events(self, terms: Iterable[str], limit: int = 20) -> list[tuple[Event, float]]:
        """FTS5 OR-search. Returns (event, score) with higher = better (bm25 negated)."""
        q = " OR ".join(_fts_quote(t) for t in terms if t and t.strip())
        if not q:
            return []
        rows = self._q(
            "SELECT e.*, -bm25(events_fts) AS score FROM events_fts JOIN events e ON e.rowid = events_fts.rowid"
            " WHERE events_fts MATCH ? ORDER BY bm25(events_fts) LIMIT ?",
            (q, limit),
        )
        return [(self._event(r), float(r["score"])) for r in rows]

    # ------------------------------------------------------------ items (L1)
    @staticmethod
    def _item(row: sqlite3.Row) -> Item:
        d = dict(row)
        return Item(
            id=d["id"], kind=d["kind"], key=d["key"], body=json.loads(d["body_json"]),
            source_event_ids=json.loads(d["source_event_ids"]), version=d["version"],
            supersedes=d["supersedes"], status=d["status"], scope=d["scope"], created_at=d["created_at"],
        )

    def put_item(
        self, *, kind: str, key: str, body: dict[str, Any], source_event_ids: list[str],
        status: str = "candidate", scope: str = "global",
    ) -> Item:
        """Insert a new version of `key`. Provenance is required. If status='active', the previous
        active version of the same key is retired (supersedes chain)."""
        if not source_event_ids:
            raise ValueError("items require provenance (source_event_ids)")
        iid = new_id("i")
        with self.tx() as c:
            prev = c.execute("SELECT id, version FROM items WHERE key=? ORDER BY version DESC LIMIT 1", (key,)).fetchone()
            version = (prev["version"] + 1) if prev else 1
            if status == "active":
                c.execute("UPDATE items SET status='retired' WHERE key=? AND status='active'", (key,))
            c.execute(
                "INSERT INTO items(id,kind,key,body_json,source_event_ids,version,supersedes,status,scope,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (iid, kind, key, _j(body), _j(source_event_ids), version, prev["id"] if prev else None, status, scope, now_ms()),
            )
            rowid = c.execute("SELECT rowid FROM items WHERE id=?", (iid,)).fetchone()[0]
            c.execute("INSERT INTO items_fts(rowid, key, body) VALUES(?,?,?)", (rowid, key, _j(body)))
            self._emit("item", iid)
        return self.get_item(iid)  # type: ignore[return-value]

    def set_item_status(self, item_id: str, status: str, add_source_event_id: str | None = None) -> Item:
        with self.tx() as c:
            row = c.execute("SELECT key, source_event_ids FROM items WHERE id=?", (item_id,)).fetchone()
            if not row:
                raise KeyError(item_id)
            if status == "active":
                c.execute("UPDATE items SET status='retired' WHERE key=? AND status='active' AND id<>?", (row["key"], item_id))
            srcs = json.loads(row["source_event_ids"])
            if add_source_event_id and add_source_event_id not in srcs:
                srcs.append(add_source_event_id)
            c.execute("UPDATE items SET status=?, source_event_ids=? WHERE id=?", (status, _j(srcs), item_id))
            self._emit("item", item_id)
        return self.get_item(item_id)  # type: ignore[return-value]

    def get_item(self, item_id: str) -> Item | None:
        row = self._q1("SELECT * FROM items WHERE id=?", (item_id,))
        return self._item(row) if row else None

    def active_items(self, kind: str | None = None) -> list[Item]:
        sql, args = "SELECT * FROM items WHERE status='active'", []
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        return [self._item(r) for r in self._q(sql + " ORDER BY created_at", args)]

    def search_items(self, terms: Iterable[str], limit: int = 20, active_only: bool = True) -> list[tuple[Item, float]]:
        q = " OR ".join(_fts_quote(t) for t in terms if t and t.strip())
        if not q:
            return []
        rows = self._q(
            "SELECT i.*, -bm25(items_fts) AS score FROM items_fts JOIN items i ON i.rowid = items_fts.rowid"
            " WHERE items_fts MATCH ?" + (" AND i.status='active'" if active_only else "") +
            " ORDER BY bm25(items_fts) LIMIT ?",
            (q, limit),
        )
        return [(self._item(r), float(r["score"])) for r in rows]

    # ------------------------------------------------------------ skills
    @staticmethod
    def _skill(row: sqlite3.Row) -> SkillRow:
        d = dict(row)
        et = json.loads(d["effect_template_json"])
        return SkillRow(
            name=d["name"], version=d["version"], level=d["level"], status=d["status"], site=d["site"],
            trigger=d["trigger"], params_schema=json.loads(d["params_schema_json"]),
            effect_template=et or None, verify=json.loads(d["verify_json"]), code_path=d["code_path"],
            code_sha=d["code_sha"], learned_from=json.loads(d["learned_from_json"]),
            validation=json.loads(d["validation_json"]) if d["validation_json"] else None,
            stats=json.loads(d["stats_json"] or "{}"), created_at=d["created_at"],
        )

    def insert_skill(
        self, *, name: str, version: int, site: str, trigger: str, params_schema: dict, effect_template: dict | None,
        verify: dict, code_path: str, code_sha: str, learned_from: dict, status: str = "candidate", level: str = "L2",
    ) -> SkillRow:
        with self.tx() as c:
            c.execute(
                "INSERT INTO skills(name,version,level,status,site,trigger,params_schema_json,effect_template_json,"
                "verify_json,code_path,code_sha,learned_from_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (name, version, level, status, site, trigger, _j(params_schema), _j(effect_template or {}), _j(verify),
                 code_path, code_sha, _j(learned_from), now_ms()),
            )
            self._emit("skill", f"{name}:{version}")
        return self.get_skill(name, version)  # type: ignore[return-value]

    def get_skill(self, name: str, version: int) -> SkillRow | None:
        row = self._q1("SELECT * FROM skills WHERE name=? AND version=?", (name, version))
        return self._skill(row) if row else None

    def active_skill(self, name: str) -> SkillRow | None:
        row = self._q1("SELECT * FROM skills WHERE name=? AND status='active'", (name,))
        return self._skill(row) if row else None

    def active_skills(self) -> list[SkillRow]:
        return [self._skill(r) for r in self._q("SELECT * FROM skills WHERE status='active' ORDER BY name")]

    def skill_versions(self, name: str) -> list[SkillRow]:
        return [self._skill(r) for r in self._q("SELECT * FROM skills WHERE name=? ORDER BY version", (name,))]

    def list_skill_names(self) -> list[str]:
        return [r["name"] for r in self._q("SELECT DISTINCT name FROM skills ORDER BY name")]

    def next_skill_version(self, name: str) -> int:
        row = self._q1("SELECT MAX(version) AS v FROM skills WHERE name=?", (name,))
        return (row["v"] or 0) + 1 if row else 1

    def update_skill(self, name: str, version: int, *, status: str | None = None, level: str | None = None,
                     validation: dict | None = None, stats: dict | None = None) -> SkillRow:
        cols, args = [], []
        if status is not None:
            cols.append("status=?"); args.append(status)
        if level is not None:
            cols.append("level=?"); args.append(level)
        if validation is not None:
            cols.append("validation_json=?"); args.append(_j(validation))
        if stats is not None:
            cols.append("stats_json=?"); args.append(_j(stats))
        if not cols:
            return self.get_skill(name, version)  # type: ignore[return-value]
        with self.tx() as c:
            c.execute(f"UPDATE skills SET {', '.join(cols)} WHERE name=? AND version=?", (*args, name, version))
            self._emit("skill", f"{name}:{version}")
        return self.get_skill(name, version)  # type: ignore[return-value]

    def promote_skill(self, name: str, version: int, validation: dict | None = None) -> SkillRow:
        """Make (name, version) the single active L2 version; retire the previous active one."""
        with self.tx() as c:
            c.execute("UPDATE skills SET status='retired' WHERE name=? AND status='active' AND version<>?", (name, version))
            c.execute("UPDATE skills SET status='active', level='L2' WHERE name=? AND version=?", (name, version))
            if validation is not None:
                c.execute("UPDATE skills SET validation_json=? WHERE name=? AND version=?", (_j(validation), name, version))
            self._emit("skill", f"{name}:{version}")
        return self.get_skill(name, version)  # type: ignore[return-value]

    # ------------------------------------------------------------ questions
    @staticmethod
    def _question(row: sqlite3.Row) -> Question:
        d = dict(row)
        return Question(
            id=d["id"], task_id=d["task_id"], thread_id=d["thread_id"],
            card=NeedsYouCard.model_validate_json(d["card_json"]), status=d["status"],
            answer=Answer.model_validate_json(d["answer_json"]) if d["answer_json"] else None,
            answer_event_id=d["answer_event_id"], opened_at=d["opened_at"], answered_at=d["answered_at"],
        )

    def open_question(self, *, task_id: str, thread_id: str, card: NeedsYouCard) -> Question:
        """Raises sqlite3.IntegrityError if the thread already has an open question (AC1)."""
        qid = new_id("q")
        with self.tx() as c:
            c.execute(
                "INSERT INTO questions(id,task_id,thread_id,card_json,status,opened_at) VALUES(?,?,?,?, 'open', ?)",
                (qid, task_id, thread_id, _j(card), now_ms()),
            )
            self._emit("question", qid)
        return self.get_question(qid)  # type: ignore[return-value]

    def get_question(self, qid: str) -> Question | None:
        row = self._q1("SELECT * FROM questions WHERE id=?", (qid,))
        return self._question(row) if row else None

    def open_question_for_thread(self, thread_id: str) -> Question | None:
        row = self._q1("SELECT * FROM questions WHERE thread_id=? AND status='open'", (thread_id,))
        return self._question(row) if row else None

    def open_questions(self) -> list[Question]:
        return [self._question(r) for r in self._q("SELECT * FROM questions WHERE status='open' ORDER BY opened_at")]

    def questions_for_task(self, task_id: str) -> list[Question]:
        return [self._question(r) for r in self._q("SELECT * FROM questions WHERE task_id=? ORDER BY opened_at", (task_id,))]

    def answer_question(self, qid: str, answer: Answer) -> Question:
        with self.tx() as c:
            cur = c.execute("SELECT status FROM questions WHERE id=?", (qid,)).fetchone()
            if not cur or cur["status"] != "open":
                raise IllegalTransition(f"question {qid} is not open")
            c.execute(
                "UPDATE questions SET status='answered', answer_json=?, answer_event_id=?, answered_at=? WHERE id=?",
                (_j(answer), answer.event_id, answer.answered_at, qid),
            )
            self._emit("question", qid)
        return self.get_question(qid)  # type: ignore[return-value]

    def close_question(self, qid: str, status: str = "expired") -> None:
        if status not in ("expired", "cancelled"):
            raise ValueError(status)
        with self.tx() as c:
            c.execute("UPDATE questions SET status=? WHERE id=? AND status='open'", (status, qid))
            self._emit("question", qid)

    def approval_for(self, task_id: str, effect_hash: str) -> Answer | None:
        """The latest answered approval for this task whose effect_hash matches. None otherwise."""
        for q in reversed(self.questions_for_task(task_id)):
            if q.status == "answered" and q.card.kind == "approval" and q.answer and q.card.effect_hash == effect_hash:
                if q.answer.effect_hash in (None, effect_hash):
                    return q.answer
        return None

    # ------------------------------------------------------------ commits (idempotency)
    def get_commit(self, business_key: str) -> dict[str, Any] | None:
        row = self._q1("SELECT * FROM commits WHERE business_key=?", (business_key,))
        if not row:
            return None
        d = dict(row)
        d["effect"] = json.loads(d.pop("effect_json"))
        return d

    def reserve_commit(self, *, business_key: str, task_id: str, effect: Effect,
                       approval_question_id: str | None = None) -> tuple[bool, dict[str, Any]]:
        """INSERT state='reserved'. Returns (created, row). If a row exists it is returned untouched."""
        with self.tx() as c:
            existing = c.execute("SELECT 1 FROM commits WHERE business_key=?", (business_key,)).fetchone()
            if existing:
                return False, self.get_commit(business_key)  # type: ignore[return-value]
            ts = now_ms()
            c.execute(
                "INSERT INTO commits(business_key,task_id,effect_json,approval_question_id,state,created_at,updated_at)"
                " VALUES(?,?,?,?, 'reserved', ?, ?)",
                (business_key, task_id, _j(effect), approval_question_id, ts, ts),
            )
            self._emit("commit", business_key)
        return True, self.get_commit(business_key)  # type: ignore[return-value]

    def update_commit(self, business_key: str, state: str, *, confirmation: str | None = None,
                      evidence_span: str | None = None) -> dict[str, Any]:
        with self.tx() as c:
            c.execute(
                "UPDATE commits SET state=?, confirmation=COALESCE(?, confirmation),"
                " evidence_span=COALESCE(?, evidence_span), updated_at=? WHERE business_key=?",
                (state, confirmation, evidence_span, now_ms(), business_key),
            )
            self._emit("commit", business_key)
        return self.get_commit(business_key)  # type: ignore[return-value]

    def release_commit(self, business_key: str) -> None:
        """Delete a 'reserved' row that never reached the click (e.g. EffectChanged before click)."""
        with self.tx() as c:
            c.execute("DELETE FROM commits WHERE business_key=? AND state='reserved'", (business_key,))
            self._emit("commit", business_key)

    # ------------------------------------------------------------ runs
    @staticmethod
    def _run(row: sqlite3.Row) -> Run:
        d = dict(row)
        d["verified"] = None if d["verified"] is None else bool(d["verified"])
        d["reached_commit"] = None if d["reached_commit"] is None else bool(d["reached_commit"])
        return Run(**d)

    def record_run(self, *, task_id: str | None, metrics: RunMetrics, skill: str | None = None,
                   skill_version: int | None = None, trace_id: str | None = None) -> Run:
        rid = new_id("r")
        m = metrics
        with self.tx() as c:
            c.execute(
                "INSERT INTO runs(id,task_id,skill,skill_version,mode,verified,reached_commit,interventions,llm_calls,"
                "nav_steps,repairs,seconds,tokens_in,tokens_out,cached_tokens,cost_usd,trace_id,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, task_id, skill, skill_version, m.mode, None if m.verified is None else int(m.verified),
                 int(m.reached_commit), m.interventions, m.llm_calls, m.nav_steps, m.repairs, m.seconds, m.tokens_in,
                 m.tokens_out, m.cached_tokens, round(m.cost_usd, 6), trace_id, now_ms()),
            )
            self._emit("run", rid)
        return self.get_run(rid)  # type: ignore[return-value]

    def get_run(self, run_id: str) -> Run | None:
        row = self._q1("SELECT * FROM runs WHERE id=?", (run_id,))
        return self._run(row) if row else None

    def runs_for_task(self, task_id: str) -> list[Run]:
        return [self._run(r) for r in self._q("SELECT * FROM runs WHERE task_id=? ORDER BY created_at", (task_id,))]

    def list_runs(self, *, skill: str | None = None, modes: Iterable[str] | None = None, limit: int = 500) -> list[Run]:
        sql, args = "SELECT * FROM runs WHERE 1=1", []
        if skill:
            sql += " AND skill=?"
            args.append(skill)
        if modes:
            m = list(modes)
            sql += f" AND mode IN ({','.join('?' * len(m))})"
            args += m
        sql += " ORDER BY created_at LIMIT ?"
        args.append(limit)
        return [self._run(r) for r in self._q(sql, args)]

    # ------------------------------------------------------------ kv
    def kv_get(self, key: str, default: str | None = None) -> str | None:
        row = self._q1("SELECT value FROM kv WHERE key=?", (key,))
        return row["value"] if row else default

    def kv_set(self, key: str, value: str) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
            self._emit("kv", key)

    def kv_del(self, key: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM kv WHERE key=?", (key,))
            self._emit("kv", key)

    def kv_prefix(self, prefix: str) -> dict[str, str]:
        rows = self._q("SELECT key, value FROM kv WHERE key LIKE ? ESCAPE '\\'", (re.sub(r"([%_\\])", r"\\\1", prefix) + "%",))
        return {r["key"]: r["value"] for r in rows}


# ---------------------------------------------------------------- process-wide instance

_ledger: Ledger | None = None


def get_ledger() -> Ledger:
    global _ledger
    if _ledger is None:
        from .config import get_settings

        _ledger = Ledger(get_settings().db_path)
    return _ledger


def set_ledger(ledger: Ledger | None) -> None:
    """Tests / app factory inject a specific ledger (e.g. a temp file)."""
    global _ledger
    _ledger = ledger
