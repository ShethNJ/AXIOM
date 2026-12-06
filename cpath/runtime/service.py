"""Job-level operations shared by the MCP tools, the CLI and the local API.

Nothing here grants an approval: the only approval-granting function is cpath.runtime.human.grant_approval,
which the CLI and the token-guarded API call and the MCP server never imports.

Job stores live in <repo>/var/<job_store>/ where job_store is a plain name (never an arbitrary path).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from cpath.project import DEMO_PROJECT, ROOT, load_project
from cpath.runtime import jobs
from cpath.runtime.store import Store, default_store_dir
from cpath.schemas import Event, ProjectState

# Event kinds an agent (MCP caller) may never submit: they are written only by the human channels.
HUMAN_ONLY_EVENT_KINDS = frozenset({"approval_given"})
_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")


class ServiceError(ValueError):
    """A request the service refuses (bad name, unknown job, forbidden event kind)."""


def store_dir(job_store: str) -> Path:
    if not _NAME.fullmatch(job_store or "") or job_store in (".", ".."):
        raise ServiceError("job_store must be a simple name (letters, digits, _ . -)")
    return default_store_dir(job_store)


def resolve_project(project_path: str) -> Path:
    """Projects must live inside the repo (no arbitrary file reads)."""
    if not project_path:
        return DEMO_PROJECT
    p = (ROOT / project_path).resolve()
    if ROOT not in p.parents or p.suffix != ".json":
        raise ServiceError("project_path must be a .json file inside the CriticalPath repo")
    return p


def project_ref(project_path: str) -> str:
    """The project path as stored in job metadata (relative to the repo)."""
    return resolve_project(project_path).relative_to(ROOT).as_posix()


def load_state(project_path: str) -> ProjectState:
    return load_project(resolve_project(project_path))


def external_events(store) -> list[Event]:
    """The job's input event stream (events the runtime itself recorded, e.g. tool_failed, excluded)."""
    return [e for e in store.events() if e.seq < jobs.RUNTIME_SEQ_BASE]


def append_events(store, raws: list[dict], default_day: int, allow_human_only: bool = False) -> list[Event]:
    """Durably append new input events (seq assigned here) BEFORE the job runs, so a crash cannot lose them."""
    for raw in raws:
        if not isinstance(raw, dict) or not raw.get("kind"):
            raise ServiceError("each event must be an object with a 'kind'")
        if raw["kind"] in HUMAN_ONLY_EVENT_KINDS and not allow_human_only:
            raise ServiceError(f"event kind {raw['kind']!r} can only come from a human channel: a human approves "
                               f"with `python -m cpath.cli approve <job_store> <plan_hash>` or the local web UI")
    out = []
    for raw in raws:
        seq = max((e.seq for e in external_events(store)), default=0) + 1
        ev = Event(seq=seq, day=int(raw.get("day", default_day)), kind=raw["kind"], payload=raw.get("payload") or {})
        store.append_event(ev)
        out.append(ev)
    return out


def open_job(job_store: str) -> tuple[Any, Any]:
    """(store, JobState) for an existing job, or ServiceError."""
    d = store_dir(job_store)
    if not d.exists():
        raise ServiceError(f"no job store named {job_store!r}")
    st = Store(d)
    js = st.load_state()
    if js is None:
        raise ServiceError(f"job store {job_store!r} has no saved job state")
    return st, js


def resume(job_store: str, project_path: Optional[str] = None, signed_only: bool = True) -> dict:
    """Run a saved chase job forward over its own event log (e.g. after a human approval). Returns the Envelope."""
    st, js = open_job(job_store)
    ref = project_path if project_path is not None else (st.get_meta("project_path") or "")
    state = load_state(ref)
    env = jobs.run_job(state, js.program, external_events(st), st.dir, require_signed_approvals=signed_only)
    out = env.model_dump()
    out["result"]["job_store"] = st.dir.name
    return out


def job_status(job_store: str) -> dict:
    st, js = open_job(job_store)
    data = js.data or {}
    plan = data.get("plan") or {}
    awaiting = [c["action_id"] for c in plan.get("chases", []) if c["action_id"] not in data.get("outbox", {})]
    return {"job_store": st.dir.name, "job_id": js.job_id, "status": js.status, "step": js.step,
            "objective": js.program.objective, "raw_text": js.program.raw_text, "plan_hash": js.plan_hash,
            "today": data.get("today"), "awaiting_approval": awaiting,
            "signed_approvals_only": bool(data.get("signed_only")), "backend": getattr(st, "backend", "jsonl"),
            "project_path": st.get_meta("project_path")}


def pending_approval(job_store: str) -> dict:
    """What a human must look at before approving: the plan hash, the plan diff and the actions."""
    from cpath.runtime.approvals import plan_diff

    st, js = open_job(job_store)
    data = js.data or {}
    plan = data.get("plan") or {}
    outbox = data.get("outbox", {})
    actions = [{k: c.get(k) for k in ("action_id", "to", "subject", "body")} for c in plan.get("chases", [])
               if c["action_id"] not in outbox]
    return {"job_store": st.dir.name, "job_id": js.job_id, "status": js.status, "plan_hash": plan.get("hash", ""),
            "plan_diff": plan_diff(data.get("previous_plan"), plan) if plan else None,
            "actions": actions, "already_committed": sorted(outbox),
            "how_to_approve": (f"a human runs: python -m cpath.cli approve {st.dir.name} {plan.get('hash', '')}"
                               if actions else "nothing awaits approval")}


def list_actions(job_store: str) -> dict:
    st, js = open_job(job_store)
    return {"job_store": st.dir.name, "job_id": js.job_id, "actions": st.actions()}


def outbox(job_store: str) -> dict:
    """Outbox rows (live + obsolete) and what the simulated provider holds."""
    st, js = open_job(job_store)
    data = js.data or {}
    rows = []
    for r in list((data.get("outbox") or {}).values()) + list(data.get("obsolete") or []):
        m = r.get("msg") or {}
        rows.append({"action_id": m.get("action_id"), "key": m.get("key"), "to": m.get("to"),
                     "subject": m.get("subject"), "state": "acknowledged" if r.get("state") == "delivered"
                     else r.get("state"), "plan_hash": r.get("plan_hash"), "attempts": r.get("attempts"),
                     "result": r.get("result"), "reason": r.get("reason")})
    return {"job_store": st.dir.name, "job_id": js.job_id, "rows": rows, "mailbox": jobs.mailbox(st.dir),
            "note": "simulated mailbox: exactly-once effect via idempotency keys; real email providers differ"}


def run_any(job_text: str, new_events: list[dict], job_store: str, project_path: str) -> dict:
    """Any job, durably: compile -> cpath.dispatch.do_job. A chase job runs on the durable step machine in
    var/<job_store> (signed approvals only); any other objective runs its analyzer and the run is recorded
    (job state + action log) in the same kind of store."""
    from cpath.dispatch import do_job
    from cpath.ir.compile import NeedsHuman, compile as compile_job
    from cpath.schemas import JobState

    state = load_state(project_path)
    try:
        program = compile_job(job_text, state)
    except NeedsHuman as e:
        env = do_job(job_text, state)  # the dispatcher's own needs_human envelope (with the reason)
        out = env.model_dump()
        out["result"].setdefault("compile_error", e.reason)
        return out
    d = store_dir(job_store or program.job_id)
    st = Store(d)
    st.set_meta("project_path", project_ref(project_path))
    st.set_meta("job_text", program.raw_text)
    if program.objective == "chase":
        append_events(st, new_events, state.today)  # refuses approval_given (human-only)
        with jobs.signed_approvals_only():
            env = do_job(job_text, state, events=external_events(st), store_dir=d)
    else:
        if new_events:
            raise ServiceError(f"objective {program.objective!r} takes no events")
        env = do_job(job_text, state)
        js = st.load_state() or JobState(job_id=program.job_id, program=program, status="pending")
        js.step += 1
        js.status = "needs_human" if env.needs_human else "done"
        js.data = {"last_run": {"run_id": env.run_id, "analyzer": env.analyzer, "needs_human": env.needs_human,
                                "reason": env.reason}}
        st.commit_step(js, "analyzed", {"analyzer": env.analyzer, "needs_human": env.needs_human,
                                        "reason": env.reason, "run_id": env.run_id,
                                        "checks": [v.model_dump() for v in env.checks]},
                       expect_step=js.step - 1)
    out = env.model_dump()
    out["result"]["job_store"] = d.name
    return out


def replay(job_store: str, project_path: Optional[str] = None) -> dict:
    from cpath.runtime.replay import replay_store

    st, js = open_job(job_store)
    if js.program.objective != "chase":
        raise ServiceError("replay applies to event-driven (chase) jobs; analyzer runs are recomputed by run_job")
    ref = project_path if project_path is not None else (st.get_meta("project_path") or "")
    return {"job_store": st.dir.name, **replay_store(st.dir, load_state(ref))}


def ingest_document(document: dict, job_store: str = "", job_text: str = "", project_path: str = "",
                    effective_day: Optional[int] = None) -> dict:
    """Validate a document, find the submittals it is about, and (if a job is named) append it to that chase
    job's event log as an input event (external_id = doc_id@v<version>, so re-ingesting it is a logged
    duplicate) and resume the job."""
    from cpath.schemas import Document

    doc = Document.model_validate(document)
    state = load_state(project_path)
    payload = {"document": doc.model_dump(), "external_id": f"{doc.doc_id}@v{getattr(doc, 'version', 1)}"}
    if effective_day is not None:
        payload["effective_day"] = int(effective_day)
    sids = jobs._affected_submittals(state, payload)
    out = {"doc_id": doc.doc_id, "kind": doc.kind, "submittals": sids, "external_id": payload["external_id"]}
    if not (job_store or job_text):
        return {**out, "attached_to_job": None}
    kind = "email_received" if doc.kind == "email" else "document_ingested"
    env = run_any(job_text or "Chase every submittal more than a week late",
                  [{"kind": kind, "day": doc.sent_day, "payload": payload}], job_store, project_path)
    return {**out, "attached_to_job": env["result"].get("job_store"), "job": env}
