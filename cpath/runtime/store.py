"""Durable job store: one directory per job (default <repo>/var/<job_id>/), two interchangeable backends.

`Store(directory, backend=None)` opens a job store. Backend: the one already in the directory, else the
CPATH_STORE_BACKEND environment variable, else DEFAULT_BACKEND ("sqlite").

* "sqlite" (cpath.runtime.sqlite_store.SqliteStore): one runtime.sqlite file, WAL journal, every step is ONE
  `BEGIN IMMEDIATE` transaction (snapshot + action row + plans/approvals/outbox/... rows).
* "jsonl" (JsonlStore, below; kept as the plain-text export / audit format):
  - events.jsonl   append-only event log (schemas.Event, unique seq)
  - actions.jsonl  append-only action log: every step the agent takes
  - outbox.jsonl   append-only audit of outbox intents / deliveries
  - state.json     JobState snapshot, written atomically (temp file + os.replace)
  Every append is flushed and fsync'ed, so a kill never loses an acknowledged write.

Both backends keep the simulated mail provider in mailbox.jsonl: the provider is outside the store.

Store interface (both backends): dir, backend, mailbox_path; events(), max_seq(), append_event(ev) -> bool,
new_event(day, kind, payload); log_action(step, kind, detail), actions(); log_outbox(record);
load_state(), save_state(js), commit_step(js, kind, detail) (snapshot + action, atomically where the backend
can), persist(js) (snapshot only, no action row); get_meta(key), set_meta(key, value).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from cpath.project import ROOT
from cpath.schemas import Event, JobState

VAR_DIR = ROOT / "var"
FSYNC = True  # tests that simulate kills by exception (not power loss) may switch this off for speed
BACKENDS = ("sqlite", "jsonl")
DEFAULT_BACKEND = "sqlite"
BACKEND_ENV = "CPATH_STORE_BACKEND"
SQLITE_FILE = "runtime.sqlite"


class ConcurrentRunError(RuntimeError):
    """Another runner advanced this job's saved state while we were stepping it: stop, do not overwrite."""


def event_external_id(ev: Event) -> Optional[str]:
    """The provider-side id of an input event (e.g. an email Message-ID), used to detect duplicates."""
    x = getattr(ev, "external_id", None) or (ev.payload or {}).get("external_id")
    return str(x) if x else None


def detect_backend(directory: str | Path) -> Optional[str]:
    d = Path(directory)
    if (d / SQLITE_FILE).exists():
        return "sqlite"
    if any((d / f).exists() for f in ("state.json", "events.jsonl", "actions.jsonl", "meta.json")):
        return "jsonl"
    return None


def Store(directory: str | Path, backend: Optional[str] = None):  # noqa: N802 - kept as the public name
    """Open the job store in `directory` (see module docstring for backend selection)."""
    b = backend or detect_backend(directory) or os.environ.get(BACKEND_ENV) or DEFAULT_BACKEND
    if b == "sqlite":
        from cpath.runtime.sqlite_store import SqliteStore

        return SqliteStore(directory)
    if b == "jsonl":
        return JsonlStore(directory)
    raise ValueError(f"unknown store backend {b!r} (known: {', '.join(BACKENDS)})")


JOBS_ENV = "CPATH_JOBS_DIR"  # override the durable jobs root (tests, the replay recorder)


def jobs_root() -> Path:
    """Durable job stores live in <repo>/var/jobs/<job_id>/ (or $CPATH_JOBS_DIR/<job_id>/)."""
    p = os.environ.get(JOBS_ENV)
    return Path(p) if p else VAR_DIR / "jobs"


def default_store_dir(job_id: str) -> Path:
    return jobs_root() / job_id


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        if FSYNC:
            os.fsync(f.fileno())


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:  # torn last line after a hard kill: ignore it
            continue
    return out


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        if FSYNC:
            os.fsync(f.fileno())
    os.replace(tmp, path)


class JsonlStore:
    backend = "jsonl"

    def __init__(self, directory: str | Path):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.dir / "events.jsonl"
        self.actions_path = self.dir / "actions.jsonl"
        self.outbox_path = self.dir / "outbox.jsonl"
        self.state_path = self.dir / "state.json"
        self.mailbox_path = self.dir / "mailbox.jsonl"
        self._n_actions: Optional[int] = None
        self._seqs: Optional[set[int]] = None

    # ---------------------------------------------------------------- events
    def events(self) -> list[Event]:
        return [Event.model_validate(e) for e in read_jsonl(self.events_path)]

    def max_seq(self) -> int:
        return max((e.seq for e in self.events()), default=0)

    def append_event(self, event: Event) -> bool:
        """Append if this seq is not already logged. Returns True if appended."""
        if self._seqs is None:
            self._seqs = {e.seq for e in self.events()}
        if event.seq in self._seqs:
            return False
        _append_jsonl(self.events_path, event.model_dump())
        self._seqs.add(event.seq)
        return True

    def new_event(self, day: int, kind: str, payload: dict, *, external_id: str | None = None,
                  before_seq: int | None = None) -> Event:
        """Record a new input event with the next free seq."""
        seq = max((e.seq for e in self.events() if before_seq is None or e.seq < before_seq), default=0) + 1
        if before_seq is not None and seq >= before_seq:
            raise ValueError("input event sequence space is exhausted")
        ev = Event(seq=seq, day=day, kind=kind, payload=payload, external_id=external_id)
        self.append_event(ev)
        return ev

    # ---------------------------------------------------------------- actions
    def log_action(self, step: int, kind: str, detail: dict | None = None) -> None:
        if self._n_actions is None:
            self._n_actions = len(read_jsonl(self.actions_path))
        self._n_actions += 1
        _append_jsonl(self.actions_path, {"n": self._n_actions, "step": step, "kind": kind, "detail": detail or {}})

    def actions(self) -> list[dict]:
        return read_jsonl(self.actions_path)

    # ---------------------------------------------------------------- outbox audit
    def log_outbox(self, record: dict) -> None:
        _append_jsonl(self.outbox_path, record)

    # ---------------------------------------------------------------- job state
    def load_state(self) -> Optional[JobState]:
        if not self.state_path.exists():
            return None
        return JobState.model_validate_json(self.state_path.read_text(encoding="utf-8"))

    def save_state(self, state: JobState) -> None:
        atomic_write_text(self.state_path, state.model_dump_json(indent=1))

    def _check_step(self, js: JobState, expect_step: Optional[int]) -> None:
        if expect_step is None or not self.state_path.exists():
            return
        on_disk = json.loads(self.state_path.read_text(encoding="utf-8")).get("step", 0)
        if on_disk != expect_step:  # best effort (not atomic with the write below); SQLite checks atomically
            raise ConcurrentRunError(f"saved step is {on_disk}, expected {expect_step}: another runner advanced it")

    def commit_step(self, js: JobState, kind: str, detail: dict | None = None,
                    expect_step: Optional[int] = None) -> None:
        """Snapshot, then action log line (a kill between the two loses only the log line, never state)."""
        self._check_step(js, expect_step)
        self.save_state(js)
        self.log_action(js.step, kind, detail)

    def persist(self, js: JobState, expect_step: Optional[int] = None) -> None:
        self._check_step(js, expect_step)
        self.save_state(js)

    # ---------------------------------------------------------------- metadata (project path, job text)
    def get_meta(self, key: str, default=None):
        p = self.dir / "meta.json"
        if not p.exists():
            return default
        return json.loads(p.read_text(encoding="utf-8")).get(key, default)

    def set_meta(self, key: str, value) -> None:
        p = self.dir / "meta.json"
        meta = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        if meta.get(key) != value:
            meta[key] = value
            atomic_write_text(p, json.dumps(meta, sort_keys=True, indent=1))
