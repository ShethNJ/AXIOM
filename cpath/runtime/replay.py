"""Replay: re-run a job's recorded event log into a FRESH store and diff the two action logs.

The original job saw its events in batches (one batch per run: the `events_available` recorded on each
job_created / restart action). Replay feeds the same events in the same batches, so a faithful runtime
reproduces the same step-machine actions (step, kind, detail). Run-boundary records (job_created, restart,
report) are not compared: a crashed-and-restarted original has more of them than an uncrashed replay.

Expected, explained differences: after a crash between provider acceptance and the local ack, the original's
send outcome is "already_delivered" (the provider said duplicate) where the replay says "delivered"; these are
reported as `provider_outcome` differences and do not make the replay unfaithful. Simulated tool failures are
properties of the original transport and are not replayed (the replay transport does not fail).
"""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qsl, urlsplit

from cpath.runtime import jobs
from cpath.runtime.store import Store
from cpath.schemas import ProjectState

BOUNDARY = ("job_created", "restart", "report")
EQUIVALENT_OUTCOMES = {"delivered", "already_delivered", "reconciled"}


def _recorded_route(url: str) -> tuple[str, list[tuple[str, str]]]:
    parts = urlsplit(url)
    return parts.path, sorted(parse_qsl(parts.query, keep_blank_values=True))


def recorded_response(directory: Path, method: str, url: str, body: dict | None) -> tuple[int, Any] | None:
    """Match an API request to the recorder's manifest using method, URL and JSON body."""
    index = directory / "INDEX.json"
    if not index.is_file():
        return None
    requested_route = _recorded_route(url)
    requested_body = json.dumps(body, sort_keys=True)
    for entry in json.loads(index.read_text(encoding="utf-8"))["entries"]:
        if (entry["method"] != method or _recorded_route(entry["path"]) != requested_route
                or json.dumps(entry["request"], sort_keys=True) != requested_body):
            continue
        fixture = (directory / entry["file"]).resolve()
        if directory.resolve() not in fixture.parents or fixture.suffix != ".json":
            raise ValueError("invalid recorded fixture path")
        return entry["status"], json.loads(fixture.read_text(encoding="utf-8"))
    return None


def _steps(actions: list[dict]) -> list[dict]:
    return [{"step": a["step"], "kind": a["kind"], "detail": a.get("detail") or {}}
            for a in actions if a["kind"] not in BOUNDARY]


def _batches(actions: list[dict], max_seq: int) -> list[int]:
    marks = [(a.get("detail") or {}).get("events_available") for a in actions if a["kind"] in ("job_created", "restart")]
    if not marks or any(m is None for m in marks):  # log written before batches were recorded
        return [max_seq]
    out = []
    for m in marks:
        if not out or m != out[-1]:
            out.append(int(m))
    return out


def diff_actions(original: list[dict], replayed: list[dict]) -> dict:
    a, b = _steps(original), _steps(replayed)
    diffs = []
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else None
        y = b[i] if i < len(b) else None
        if x == y:
            continue
        kind = "missing_in_replay" if y is None else "extra_in_replay" if x is None else "different"
        if (kind == "different" and x["kind"] == y["kind"] == "send_delivered"
                and {k: v for k, v in x["detail"].items() if k != "outcome"}
                == {k: v for k, v in y["detail"].items() if k != "outcome"}
                and {x["detail"].get("outcome"), y["detail"].get("outcome")} <= EQUIVALENT_OUTCOMES):
            kind = "provider_outcome"
        diffs.append({"index": i, "type": kind, "original": x, "replay": y})
    unexplained = [d for d in diffs if d["type"] != "provider_outcome"]
    return {"identical": not diffs, "faithful": not unexplained, "original_steps": len(a), "replay_steps": len(b),
            "differences": diffs[:25], "n_differences": len(diffs), "n_unexplained": len(unexplained)}


def replay_store(store_dir: str | Path, state: ProjectState, floats_fn: Optional[Callable] = None,
                 keep: bool = False) -> dict:
    """Replay the job in `store_dir` against `state` into a fresh temporary store; returns the diff report."""
    src = Store(store_dir)
    js = src.load_state()
    if js is None:
        raise LookupError(f"no saved job in {store_dir}")
    events = [e for e in src.events() if e.seq < jobs.RUNTIME_SEQ_BASE]
    original = src.actions()
    batches = _batches(original, max((e.seq for e in events), default=0))
    tmp = Path(tempfile.mkdtemp(prefix="cpath-replay-"))
    try:
        fresh = Store(tmp / "job", backend=src.backend)
        signed = bool((js.data or {}).get("signed_only"))
        for upto in batches:
            jobs.run_job(state, js.program, [e for e in events if e.seq <= upto], fresh.dir, floats_fn=floats_fn,
                         require_signed_approvals=signed)
        report = diff_actions(original, fresh.actions())
        mb_a = [(m["key"], m["to"], m["subject"], m["body"]) for m in jobs.mailbox(store_dir)]
        mb_b = [(m["key"], m["to"], m["subject"], m["body"]) for m in jobs.mailbox(fresh.dir)]
        report.update({"job_id": js.job_id, "events_replayed": len(events), "batches": batches,
                       "mailbox_identical": sorted(mb_a) == sorted(mb_b), "mailbox_original": len(mb_a),
                       "mailbox_replay": len(mb_b), "replay_store": str(fresh.dir) if keep else None})
        return report
    finally:
        if not keep:
            shutil.rmtree(tmp, ignore_errors=True)
