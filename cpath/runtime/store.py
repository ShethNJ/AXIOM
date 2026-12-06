"""Durable job store: one directory per job (default <repo>/var/<job_id>/).

Files:
- events.jsonl   append-only event log (schemas.Event, unique seq)
- actions.jsonl  append-only action log: every step the agent takes
- outbox.jsonl   append-only audit of outbox intents / deliveries
- state.json     JobState snapshot, written atomically (temp file + os.replace)
Every append is flushed and fsync'ed, so a kill never loses an acknowledged write.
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


def default_store_dir(job_id: str) -> Path:
    return VAR_DIR / job_id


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


class Store:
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

    def new_event(self, day: int, kind: str, payload: dict) -> Event:
        """Record an event the runtime itself observed (e.g. tool_failed)."""
        ev = Event(seq=self.max_seq() + 1, day=day, kind=kind, payload=payload)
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
