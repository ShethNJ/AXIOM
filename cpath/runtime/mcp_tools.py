"""MCP tools for the job runner (registered by cpath.mcp_server.build_server via register(server)).

Job state lives in <repo>/var/<job_store>/ (a plain name, never an arbitrary path). Events sent through these
tools are appended to that job's durable event log, so successive calls (and restarts) see the whole stream.

No tool here can grant an approval (audit finding F-1). An agent may only *request* one (`request_approval`);
a human grants it through `python -m cpath.cli approve` or the token-guarded local API. Every job these tools
run is signed-approvals-only: an approval_given event that was not signed with the local human token (which
no MCP tool can read) is recorded as rejected and never executed, and these tools refuse to submit one at all.
"""
from __future__ import annotations

import json
from typing import Any

from cpath.ir.compile import NeedsHuman, compile as compile_job
from cpath.project import new_run_id
from cpath.runtime import service
from cpath.runtime.jobs import action_log, mailbox, run_job, signed_approvals_only
from cpath.runtime.store import Store
from cpath.schemas import Envelope

DEFAULT_JOB = "Chase every submittal more than a week late"


def _hand_off(reason: str, analyzer: str = "job:chase") -> dict[str, Any]:
    return Envelope(run_id=new_run_id(), analyzer=analyzer, result={}, confidence=0.0, needs_human=True,
                    reason=reason).model_dump()


def _run(job_text: str, new_events: list[dict], job_store: str, project_path: str) -> dict[str, Any]:
    state = service.load_state(project_path)
    try:
        program = compile_job(job_text or DEFAULT_JOB, state)
    except NeedsHuman as e:
        return _hand_off(e.reason)
    if program.objective != "chase":
        return _hand_off(f"job compiled to objective {program.objective!r}; only 'chase' jobs run here — "
                         f"call the matching analyzer tool instead")
    d = service.store_dir(job_store or program.job_id)
    store = Store(d)
    store.set_meta("project_path", service.project_ref(project_path))
    store.set_meta("job_text", program.raw_text)
    service.append_events(store, new_events, state.today)  # refuses approval_given (human-only)
    with signed_approvals_only():
        env = run_job(state, program, service.external_events(store), d)
    out = env.model_dump()
    out["result"]["job_store"] = d.name
    return out


def run_chase_job(job_text: str = DEFAULT_JOB, events_json: str = "[]", job_store: str = "",
                  project_path: str = "") -> dict[str, Any]:
    """Run or resume a 'chase overdue submittals' job. events_json: list of {kind, day, payload} to append
    (e.g. submittal_reply, email_received, day_advanced). Nothing is sent until a HUMAN approves the plan hash
    (python -m cpath.cli approve); an agent cannot approve, it can only call request_approval."""
    try:
        return _run(job_text, json.loads(events_json or "[]"), job_store, project_path)
    except Exception as e:  # noqa: BLE001 - never crash the caller; hand off instead
        return _hand_off(f"{type(e).__name__}: {e}")


def request_approval(job_text: str = DEFAULT_JOB, job_store: str = "", project_path: str = "",
                     note: str = "", requested_by: str = "agent") -> dict[str, Any]:
    """Ask a human to approve the job's current plan. Records a pending request in the job's event log and
    returns what the human must review: the plan hash, the diff against the previous plan, and every action
    awaiting approval. This does NOT approve anything; the human approves with
    `python -m cpath.cli approve <job_store> <plan_hash>` (or the local web UI)."""
    try:
        ev = {"kind": "approval_requested", "payload": {"requested_by": requested_by, "note": note}}
        env = _run(job_text, [ev], job_store, project_path)
        if "job_store" not in env.get("result", {}):
            return env
        pending = service.pending_approval(env["result"]["job_store"])
        waiting = bool(pending["actions"])
        return Envelope(run_id=new_run_id(), analyzer="request_approval", needs_human=waiting,
                        reason=("a human must approve plan " + pending["plan_hash"] + ": " + pending["how_to_approve"]
                                if waiting else "nothing awaits approval"),
                        result={**pending, "approval_granted": False, "job_status": env["result"].get("status")}
                        ).model_dump()
    except Exception as e:  # noqa: BLE001
        return _hand_off(f"{type(e).__name__}: {e}", "request_approval")


def job_log(job_text: str = DEFAULT_JOB, job_store: str = "") -> dict[str, Any]:
    """Every step the job took, every event it saw, every message it sent, and its saved state."""
    try:
        d = service.store_dir(job_store or compile_job(job_text or DEFAULT_JOB).job_id)
        st = Store(d).load_state()
        return {"job_store": d.name, "state": st.model_dump() if st else None, "actions": action_log(d),
                "events": [e.model_dump() for e in Store(d).events()], "mailbox": mailbox(d)}
    except Exception as e:  # noqa: BLE001
        return _hand_off(f"{type(e).__name__}: {e}")


TOOLS = {"run_chase_job": run_chase_job, "request_approval": request_approval, "job_log": job_log}


def register(server) -> None:
    for name, fn in TOOLS.items():
        server.add_tool(fn, name=name)
