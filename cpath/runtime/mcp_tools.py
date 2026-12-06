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
from cpath.runtime import jobs
from cpath.runtime.jobs import action_log, mailbox, signed_approvals_only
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
        env = jobs.run_job(service.job_view(state, program), program, service.external_events(store), d)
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
        if not d.exists():
            raise service.ServiceError(f"no job store named {d.name!r}")
        st = Store(d).load_state()
        return {"job_store": d.name, "state": st.model_dump() if st else None, "actions": action_log(d),
                "events": [e.model_dump() for e in Store(d).events()], "mailbox": mailbox(d)}
    except Exception as e:  # noqa: BLE001
        return _hand_off(f"{type(e).__name__}: {e}")


# --------------------------------------------------------------------------- G7: the directive's tool list
# (diagnose and every other registered analyzer are generated from the registry by cpath.mcp_server.)


def _guard(analyzer: str, fn, *a, **kw) -> dict[str, Any]:
    try:
        out = fn(*a, **kw)
        return out.model_dump() if hasattr(out, "model_dump") else out
    except Exception as e:  # noqa: BLE001 - never crash the caller; hand off instead
        return _hand_off(f"{type(e).__name__}: {e}", analyzer)


def _analyzer_env(name: str, project_path: str, job_text: str = "") -> Envelope:
    from cpath import registry

    registry.load_plugins()
    an = registry.ANALYZERS.get(name)
    if an is None:
        raise LookupError(f"analyzer {name!r} is not installed")
    state = service.load_state(project_path)
    job = compile_job(job_text, state) if job_text else None
    return an.run(state, job)


def run_job(job_text: str, events_json: str = "[]", job_store: str = "", project_path: str = "") -> dict[str, Any]:
    """Run any construction job described in plain English, durably. Chase jobs run on the resumable runtime
    (events_json appends input events; nothing is sent until a HUMAN approves the plan hash); other jobs run
    their analyzer and the run is recorded. Returns the Envelope (with result.job_store)."""
    return _guard("run_job", lambda: service.run_any(job_text, json.loads(events_json or "[]"), job_store,
                                                     project_path))


def ingest_document(document_json: str, job_store: str = "", job_text: str = "", project_path: str = "",
                    effective_day: int | None = None) -> dict[str, Any]:
    """Ingest one document (schemas.Document JSON: doc_id, kind, sender, sent_day, subject, text). Returns the
    submittals it concerns; if job_store or job_text is given, appends it to that chase job (a re-ingested
    document is a logged duplicate) and returns the resumed job's Envelope under "job"."""
    return _guard("ingest_document", lambda: service.ingest_document(json.loads(document_json), job_store, job_text,
                                                                     project_path, effective_day))


def plan_recovery(project_path: str = "", job_text: str = "") -> dict[str, Any]:
    """Cheapest certified lever set that restores the required date (alias of the `recover` analyzer)."""
    return _guard("recover", _analyzer_env, "recover", project_path, job_text)


def rank_questions(project_path: str = "", job_text: str = "") -> dict[str, Any]:
    """Act / ask / reserve / wait: which questions are worth asking before acting (the `ask` analyzer)."""
    return _guard("ask", _analyzer_env, "ask", project_path, job_text)


def counterfactuals(project_path: str = "", lever_ids_json: str = "[]") -> dict[str, Any]:
    """What each recovery lever would gain on its own (zero-impact levers proven, with certificates), from the
    `recover` analyzer's lever effects. lever_ids_json filters to some lever ids."""
    def go():
        env = _analyzer_env("recover", project_path)
        want = set(json.loads(lever_ids_json or "[]"))
        effects = [e for e in env.result.get("effects", []) if not want or e["lever_id"] in want]
        unknown = sorted(want - {e["lever_id"] for e in env.result.get("effects", [])})
        return Envelope(run_id=env.run_id, analyzer="counterfactuals", sources=env.sources, checks=env.checks,
                        confidence=env.confidence, needs_human=env.needs_human or bool(unknown),
                        reason=(f"unknown lever ids: {', '.join(unknown)}" if unknown else env.reason),
                        result={"milestone_id": env.result.get("milestone_id"),
                                "slip_days": env.result.get("slip_days"), "effects": effects})
    return _guard("counterfactuals", go)


def verify_constraints(job_text: str, result_json: str, project_path: str = "") -> dict[str, Any]:
    """Independently check a result against EVERY constraint of the compiled job (each primitive's registered
    checker; a primitive without a checker fails). Returns an Envelope whose checks are the verdicts."""
    def go():
        from cpath import registry
        from cpath.dispatch import check_all

        registry.load_plugins()
        state = service.load_state(project_path)
        program = compile_job(job_text, state)
        verdicts = check_all(program, state, json.loads(result_json))
        failed = [v for v in verdicts if not v.passed]
        return Envelope(run_id=new_run_id(), analyzer="verify_constraints", checks=verdicts,
                        needs_human=bool(failed),
                        reason=("; ".join(f"{v.check}: {v.detail}" for v in failed) or None),
                        result={"program": program.model_dump(), "all_passed": not failed,
                                "verdicts": [v.model_dump() for v in verdicts]})
    return _guard("verify_constraints", go)


def list_actions(job_store: str) -> dict[str, Any]:
    """Every step a job took (its durable action log)."""
    return _guard("list_actions", service.list_actions, job_store)


def get_job_status(job_store: str) -> dict[str, Any]:
    """A job's saved status, plan hash, and what (if anything) awaits a human approval."""
    def go():
        out = service.job_status(job_store)
        if out["objective"] == "chase":
            out["pending_approval"] = service.pending_approval(job_store)
        return out
    return _guard("get_job_status", go)


def replay(job_store: str) -> dict[str, Any]:
    """Re-run a job's recorded event log into a fresh store and diff the action logs (faithful = no
    unexplained differences)."""
    return _guard("replay", service.replay, job_store)


TOOLS = {"run_chase_job": run_chase_job, "request_approval": request_approval, "job_log": job_log,
         "run_job": run_job, "ingest_document": ingest_document, "plan_recovery": plan_recovery,
         "rank_questions": rank_questions, "counterfactuals": counterfactuals,
         "verify_constraints": verify_constraints, "list_actions": list_actions, "get_job_status": get_job_status,
         "replay": replay}


def register(server) -> None:
    for name, fn in TOOLS.items():
        server.add_tool(fn, name=name)
