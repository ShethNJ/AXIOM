"""SQLite job store (stdlib sqlite3): same interface as store.JsonlStore, one file <dir>/runtime.sqlite.

* WAL journal; synchronous=FULL (OFF only when store.FSYNC is switched off by kill-by-exception tests).
* Every write is one `BEGIN IMMEDIATE` transaction. `commit_step` writes, in ONE transaction: the JobState
  snapshot (jobs), the action row (actions), and the relational projection of the job's data: plans,
  approvals, outbox (intent -> dispatched -> acknowledged | obsolete), tool_failures, retries, documents and
  claims. So the outbox intent row commits in the same transaction as the step that created it, and the
  tables can never disagree with the snapshot the step machine resumes from.
* events: seq is the primary key (unique); external_id is unique among non-duplicate rows. A second event
  with an already-seen external_id is still recorded (so the log replays faithfully) but marked
  duplicate_of=<first seq>; the step machine ignores it and says so in the action log.
* A connection is opened per operation and closed at once (no handles left open; Windows can delete the dir).
* Optimistic concurrency: a step commit names the step it expects to find saved; if another runner moved
  the job on, the commit is refused (store.ConcurrentRunError) instead of overwriting.
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import json
import sqlite3
from pathlib import Path
from typing import Iterator, Optional

from cpath.runtime import store as _store
from cpath.schemas import Event, JobState

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY, step INTEGER NOT NULL, status TEXT NOT NULL, plan_hash TEXT NOT NULL,
    state_json TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY, external_id TEXT, duplicate_of INTEGER, day INTEGER NOT NULL, kind TEXT NOT NULL,
    payload TEXT NOT NULL, recorded_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS events_external_id ON events(external_id)
    WHERE external_id IS NOT NULL AND duplicate_of IS NULL;
CREATE TABLE IF NOT EXISTS actions (
    n INTEGER PRIMARY KEY, step INTEGER NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS plans (
    hash TEXT NOT NULL, job_id TEXT NOT NULL, step INTEGER NOT NULL, why TEXT, body TEXT NOT NULL,
    PRIMARY KEY (job_id, step));
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, action_id TEXT NOT NULL, plan_hash TEXT NOT NULL,
    approved_by TEXT, day INTEGER, status TEXT NOT NULL, reason TEXT, channel TEXT);
CREATE TABLE IF NOT EXISTS outbox (
    job_id TEXT NOT NULL, action_id TEXT NOT NULL, key TEXT NOT NULL, plan_hash TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('intent', 'dispatched', 'acknowledged', 'obsolete')),
    attempts INTEGER NOT NULL, result TEXT, reason TEXT, msg TEXT NOT NULL, ord INTEGER NOT NULL,
    PRIMARY KEY (job_id, ord));
CREATE UNIQUE INDEX IF NOT EXISTS outbox_live_key ON outbox(key) WHERE state != 'obsolete';
CREATE TABLE IF NOT EXISTS outbox_audit (
    id INTEGER PRIMARY KEY, phase TEXT NOT NULL, action_id TEXT, key TEXT, record TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tool_failures (
    id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, action_id TEXT, tool TEXT, error TEXT, day INTEGER);
CREATE TABLE IF NOT EXISTS retries (
    id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, action_id TEXT, attempt INTEGER, backoff_s REAL,
    outcome TEXT);
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT NOT NULL, job_id TEXT NOT NULL, submittal_id TEXT NOT NULL, day INTEGER, kind TEXT,
    excerpt TEXT, PRIMARY KEY (job_id, doc_id, submittal_id));
CREATE TABLE IF NOT EXISTS claims (
    id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, subject TEXT NOT NULL, attribute TEXT NOT NULL,
    value TEXT, day INTEGER, doc_id TEXT);
"""

_PROJECTED = ("approvals", "outbox", "tool_failures", "retries", "documents", "claims")


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


def _j(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class SqliteStore:
    backend = "sqlite"

    def __init__(self, directory: str | Path):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / _store.SQLITE_FILE
        self.mailbox_path = self.dir / "mailbox.jsonl"  # the simulated provider lives outside the store
        self._audit_buffer: list[dict] = []
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(SCHEMA)
        finally:
            con.close()

    # ------------------------------------------------------------------ plumbing
    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        con.execute("PRAGMA busy_timeout=30000")
        con.execute("PRAGMA synchronous=" + ("FULL" if _store.FSYNC else "OFF"))
        return con

    @contextlib.contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        con = self._connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            yield con
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.close()

    def _read(self, sql: str, args: tuple = ()) -> list[tuple]:
        con = self._connect()
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    # ------------------------------------------------------------------ events
    def events(self) -> list[Event]:
        rows = self._read("SELECT seq, day, kind, payload, external_id FROM events ORDER BY seq")
        return [Event(seq=s, day=d, kind=k, payload=json.loads(p), external_id=e) for s, d, k, p, e in rows]

    def duplicate_events(self) -> dict[int, int]:
        """seq -> seq of the first event with the same external_id."""
        return dict(self._read("SELECT seq, duplicate_of FROM events WHERE duplicate_of IS NOT NULL"))

    def max_seq(self) -> int:
        return self._read("SELECT COALESCE(MAX(seq), 0) FROM events")[0][0]

    def append_event(self, event: Event) -> bool:
        """Append if this seq is not already logged. Returns True if appended."""
        with self._tx() as con:
            if con.execute("SELECT 1 FROM events WHERE seq=?", (event.seq,)).fetchone():
                return False
            self._insert_event(con, event)
        return True

    @staticmethod
    def _insert_event(con: sqlite3.Connection, event: Event) -> None:
        ext = _store.event_external_id(event)
        dup = None
        if ext is not None:
            row = con.execute("SELECT seq FROM events WHERE external_id=? AND duplicate_of IS NULL",
                              (ext,)).fetchone()
            dup = row[0] if row else None
        con.execute("INSERT INTO events (seq, external_id, duplicate_of, day, kind, payload, recorded_at) "
                    "VALUES (?,?,?,?,?,?,?)", (event.seq, ext, dup, event.day, event.kind,
                                               _j(event.payload or {}), _now()))

    def new_event(self, day: int, kind: str, payload: dict, *, external_id: str | None = None,
                  before_seq: int | None = None) -> Event:
        """Record a new input event with the next free seq (allocated inside the write transaction)."""
        with self._tx() as con:
            if before_seq is None:
                seq = con.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM events").fetchone()[0]
            else:
                seq = con.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE seq < ?",
                                  (before_seq,)).fetchone()[0]
                if seq >= before_seq:
                    raise ValueError("input event sequence space is exhausted")
            ev = Event(seq=seq, day=day, kind=kind, payload=payload, external_id=external_id)
            self._insert_event(con, ev)
        return ev

    # ------------------------------------------------------------------ actions
    @staticmethod
    def _insert_action(con: sqlite3.Connection, step: int, kind: str, detail: Optional[dict]) -> None:
        n = con.execute("SELECT COALESCE(MAX(n), 0) + 1 FROM actions").fetchone()[0]
        con.execute("INSERT INTO actions (n, step, kind, detail, at) VALUES (?,?,?,?,?)",
                    (n, step, kind, _j(detail or {}), _now()))

    def log_action(self, step: int, kind: str, detail: dict | None = None) -> None:
        with self._tx() as con:
            self._insert_action(con, step, kind, detail)

    def actions(self) -> list[dict]:
        rows = self._read("SELECT n, step, kind, detail FROM actions ORDER BY n")
        return [{"n": n, "step": s, "kind": k, "detail": json.loads(d)} for n, s, k, d in rows]

    # ------------------------------------------------------------------ outbox audit
    def log_outbox(self, record: dict) -> None:
        """Buffered: written in the transaction of the next commit, so the audit never shows an
        intent whose step was not committed."""
        self._audit_buffer.append(record)

    def outbox_audit(self) -> list[dict]:
        return [json.loads(r[0]) for r in self._read("SELECT record FROM outbox_audit ORDER BY id")]

    def outbox_rows(self) -> list[dict]:
        rows = self._read("SELECT action_id, key, plan_hash, state, attempts, result, reason FROM outbox "
                          "ORDER BY ord")
        cols = ("action_id", "key", "plan_hash", "state", "attempts", "result", "reason")
        return [dict(zip(cols, r)) for r in rows]

    def table(self, name: str) -> list[dict]:
        """Rows of one projected table (for tests, the API and audits)."""
        if name not in _PROJECTED + ("plans", "events", "actions", "jobs", "meta"):
            raise ValueError(f"unknown table {name!r}")
        con = self._connect()
        try:
            cur = con.execute(f"SELECT * FROM {name}")  # noqa: S608 - name is allowlisted above
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
        finally:
            con.close()

    # ------------------------------------------------------------------ job state
    def load_state(self) -> Optional[JobState]:
        rows = self._read("SELECT state_json FROM jobs LIMIT 1")
        return JobState.model_validate_json(rows[0][0]) if rows else None

    def _write_state(self, con: sqlite3.Connection, js: JobState, expect_step: Optional[int]) -> None:
        if expect_step is not None:
            row = con.execute("SELECT step FROM jobs WHERE job_id=?", (js.job_id,)).fetchone()
            on_disk = row[0] if row else 0
            if on_disk != expect_step:
                raise _store.ConcurrentRunError(
                    f"saved step is {on_disk}, expected {expect_step}: another runner advanced this job")
        con.execute("INSERT INTO jobs (job_id, step, status, plan_hash, state_json, updated_at) VALUES (?,?,?,?,?,?) "
                    "ON CONFLICT(job_id) DO UPDATE SET step=excluded.step, status=excluded.status, "
                    "plan_hash=excluded.plan_hash, state_json=excluded.state_json, updated_at=excluded.updated_at",
                    (js.job_id, js.step, js.status, js.plan_hash, js.model_dump_json(), _now()))
        self._project(con, js)
        for rec in self._audit_buffer:
            con.execute("INSERT INTO outbox_audit (phase, action_id, key, record) VALUES (?,?,?,?)",
                        (rec.get("phase", ""), rec.get("action_id"), rec.get("key"), _j(rec)))

    def save_state(self, state: JobState) -> None:
        self.persist(state)

    def persist(self, js: JobState, expect_step: Optional[int] = None) -> None:
        with self._tx() as con:
            self._write_state(con, js, expect_step)
        self._audit_buffer.clear()

    def commit_step(self, js: JobState, kind: str, detail: dict | None = None,
                    expect_step: Optional[int] = None) -> None:
        """Snapshot + projections + action row in ONE transaction."""
        with self._tx() as con:
            self._write_state(con, js, expect_step)
            self._insert_action(con, js.step, kind, detail)
            if kind == "plan":
                plan = (js.data or {}).get("plan") or {}
                con.execute("INSERT OR REPLACE INTO plans (hash, job_id, step, why, body) VALUES (?,?,?,?,?)",
                            (plan.get("hash", ""), js.job_id, js.step, (detail or {}).get("why"), _j(plan)))
        self._audit_buffer.clear()

    # ------------------------------------------------------------------ relational projection of JobState.data
    @staticmethod
    def _project(con: sqlite3.Connection, js: JobState) -> None:
        data, jid = js.data or {}, js.job_id
        for t in _PROJECTED:
            con.execute(f"DELETE FROM {t} WHERE job_id=?", (jid,))  # noqa: S608 - fixed table names
        for r in data.get("approvals", []):
            con.execute("INSERT INTO approvals (job_id, action_id, plan_hash, approved_by, day, status, reason, "
                        "channel) VALUES (?,?,?,?,?,?,?,?)",
                        (jid, r.get("action_id"), r.get("plan_hash", ""), r.get("approved_by"), r.get("day"),
                         r.get("status", ""), r.get("reason"), r.get("channel")))
        rows = list((data.get("outbox") or {}).values()) + list(data.get("obsolete") or [])
        for i, r in enumerate(rows):
            msg = r.get("msg") or {}
            con.execute("INSERT INTO outbox (job_id, action_id, key, plan_hash, state, attempts, result, reason, "
                        "msg, ord) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (jid, msg.get("action_id"), msg.get("key", ""), r.get("plan_hash", ""),
                         _outbox_state(r.get("state")), int(r.get("attempts", 0)), r.get("result"),
                         r.get("reason"), _j(msg), i))
        for r in data.get("tool_failures", []):
            con.execute("INSERT INTO tool_failures (job_id, action_id, tool, error, day) VALUES (?,?,?,?,?)",
                        (jid, r.get("action_id"), r.get("tool", "send_email"), r.get("error"), r.get("day")))
        for r in data.get("retries", []):
            con.execute("INSERT INTO retries (job_id, action_id, attempt, backoff_s, outcome) VALUES (?,?,?,?,?)",
                        (jid, r.get("action_id"), r.get("attempt"), r.get("backoff_s"), r.get("outcome")))
        for sid, rec in (data.get("log") or {}).items():
            for m in rec.get("messages", []):
                con.execute("INSERT OR IGNORE INTO documents (doc_id, job_id, submittal_id, day, kind, excerpt) "
                            "VALUES (?,?,?,?,?,?)", (m.get("doc_id"), jid, sid, m.get("day"), "email",
                                                     m.get("excerpt")))
            for m in rec.get("replies", []):
                con.execute("INSERT OR IGNORE INTO documents (doc_id, job_id, submittal_id, day, kind, excerpt) "
                            "VALUES (?,?,?,?,?,?)", (m.get("doc_id"), jid, sid, m.get("day"), "reply", None))
                if m.get("new_status"):
                    con.execute("INSERT INTO claims (job_id, subject, attribute, value, day, doc_id) "
                                "VALUES (?,?,?,?,?,?)", (jid, sid, "status", m["new_status"], m.get("day"),
                                                         m.get("doc_id")))

    # ------------------------------------------------------------------ metadata
    def get_meta(self, key: str, default=None):
        rows = self._read("SELECT value FROM meta WHERE key=?", (key,))
        return json.loads(rows[0][0]) if rows else default

    def set_meta(self, key: str, value) -> None:
        with self._tx() as con:
            con.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, _j(value)))


def _outbox_state(s: Optional[str]) -> str:
    """Runtime record state -> outbox table state (legacy 'delivered' == acknowledged)."""
    return {"delivered": "acknowledged"}.get(s or "intent", s or "intent")
