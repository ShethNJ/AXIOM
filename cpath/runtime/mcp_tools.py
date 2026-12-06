"""MCP tools for the job runner (registered by cpath.mcp_server.build_server via register(server)).

Job state lives in <repo>/var/<job_store>/ (a plain name, never an arbitrary path). Events sent through these
tools are appended to that job's durable event log, so successive calls (and restarts) see the whole stream.
"""
from __future__ import annotations

import json
import re
from typing import Any

from cpath.ir.compile import NeedsHuman, compile as compile_job
from cpath.project import load_project, new_run_id
from cpath.runtime.jobs import RUNTIME_SEQ_BASE, action_log, mailbox, run_job
from cpath.runtime.store import Store, default_store_dir
from cpath.schemas import Envelope, Event

DEFAULT_JOB = "Chase every submittal more than a week late"


def _store_dir(job_store: str, job_id: str):
    name = job_store or job_id
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name) or name in (".", ".."):
        raise ValueError("job_store must be a simple name (letters, digits, _ . -)")
    return default_store_dir(name)


def _state(project_path: str):
    from cpath.mcp_server import _resolve_project

    return load_project(_resolve_project(project_path))


def _hand_off(reason: str) -> dict[str, Any]:
    return Envelope(run_id=new_run_id(), analyzer="job:chase", result={}, confidence=0.0, needs_human=True,
                    reason=reason).model_dump()


def _run(job_text: str, new_events: list[dict], job_store: str, project_path: str) -> dict[str, Any]:
    state = _state(project_path)
    try:
        program = compile_job(job_text or DEFAULT_JOB, state)
    except NeedsHuman as e:
        return _hand_off(e.reason)
    if program.objective != "chase":
        return _hand_off(f"job compiled to objective {program.objective!r}; only 'chase' jobs run here — "
                         f"call the matching analyzer tool instead")
    d = _store_dir(job_store, program.job_id)
    store = Store(d)
    old = [e for e in store.events() if e.seq < RUNTIME_SEQ_BASE]
    seq = max((e.seq for e in old), default=0)
    events = list(old)
    for raw in new_events:
        seq += 1
        ev = Event(seq=seq, day=int(raw.get("day", state.today)), kind=raw["kind"], payload=raw.get("payload", {}))
        store.append_event(ev)  # durable before the job runs, so a crash cannot lose it
        events.append(ev)
    env = run_job(state, program, events, d)
    out = env.model_dump()
    out["result"]["job_store"] = d.name
    return out


def run_chase_job(job_text: str = DEFAULT_JOB, events_json: str = "[]", job_store: str = "",
                  project_path: str = "") -> dict[str, Any]:
    """Run or resume a 'chase overdue submittals' job. events_json: list of {kind, day, payload} to append
    (e.g. submittal_reply, email_received, day_advanced). Nothing is sent without approve_job."""
    try:
        return _run(job_text, json.loads(events_json or "[]"), job_store, project_path)
    except Exception as e:  # noqa: BLE001 - never crash the caller; hand off instead
        return _hand_off(f"{type(e).__name__}: {e}")


def approve_job(plan_hash: str, approved_by: str, job_text: str = DEFAULT_JOB, action_id: str = "*",
                job_store: str = "", project_path: str = "") -> dict[str, Any]:
    """Human approval of the CURRENT plan (plan_hash from run_chase_job). A stale hash is reported, never executed."""
    try:
        ev = {"kind": "approval_given", "payload": {"action_id": action_id, "plan_hash": plan_hash,
                                                    "approved_by": approved_by}}
        return _run(job_text, [ev], job_store, project_path)
    except Exception as e:  # noqa: BLE001
        return _hand_off(f"{type(e).__name__}: {e}")


def job_log(job_text: str = DEFAULT_JOB, job_store: str = "") -> dict[str, Any]:
    """Every step the job took, every event it saw, every message it sent, and its saved state."""
    try:
        d = _store_dir(job_store, compile_job(job_text or DEFAULT_JOB).job_id)
        st = Store(d).load_state()
        return {"job_store": d.name, "state": st.model_dump() if st else None, "actions": action_log(d),
                "events": [e.model_dump() for e in Store(d).events()], "mailbox": mailbox(d)}
    except Exception as e:  # noqa: BLE001
        return _hand_off(f"{type(e).__name__}: {e}")


def register(server) -> None:
    server.add_tool(run_chase_job, name="run_chase_job")
    server.add_tool(approve_job, name="approve_job")
    server.add_tool(job_log, name="job_log")
