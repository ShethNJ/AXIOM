"""Job-level operations shared by the MCP tools, the CLI and the local API.

Nothing here grants an approval: the only approval-granting function is cpath.runtime.human.grant_approval,
which the CLI and the token-guarded API call and the MCP server never imports.

Job stores live in <repo>/var/jobs/<job_store>/ where job_store is a plain name (never an arbitrary path).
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


def job_view(state: ProjectState, program) -> ProjectState:
    """The project as the job sees it: a chase with Scope.packages only sees those packages (the same view
    cpath.dispatch gives it). Every path that runs or resumes a job uses this, so the plan hash is stable."""
    try:
        from cpath.specialists.conductor import scoped_state
    except ImportError:  # specialists not installed: no scoping
        return state
    return scoped_state(state, program)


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
    state = job_view(load_state(ref), js.program)
    env = jobs.run_job(state, js.program, external_events(st), st.dir, require_signed_approvals=signed_only)
    out = env.model_dump()
    out["result"]["job_store"] = st.dir.name
    st.set_meta("last_envelope", out)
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
    if st.get_meta("created_at") is None:
        st.set_meta("created_at", _now())
    st.set_meta("last_envelope", out)
    return out


def replay(job_store: str, project_path: Optional[str] = None) -> dict:
    from cpath.runtime.replay import replay_store

    st, js = open_job(job_store)
    if js.program.objective != "chase":
        raise ServiceError("replay applies to event-driven (chase) jobs; analyzer runs are recomputed by run_job")
    ref = project_path if project_path is not None else (st.get_meta("project_path") or "")
    return {"job_store": st.dir.name, **replay_store(st.dir, job_view(load_state(ref), js.program))}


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


# --------------------------------------------------------------------------- job listing / detail (local API)


def _now() -> str:
    import datetime as _dt

    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _updated_at(d: Path) -> Optional[str]:
    import datetime as _dt

    files = [f for f in d.iterdir() if f.is_file()] if d.exists() else []
    if not files:
        return None
    ts = max(f.stat().st_mtime for f in files)
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).isoformat(timespec="seconds")


def list_jobs() -> list[dict]:
    from cpath.runtime.store import jobs_root

    root = jobs_root()
    out = []
    for d in sorted(root.iterdir()) if root.exists() else []:
        if not d.is_dir() or not _NAME.fullmatch(d.name):
            continue
        from cpath.runtime.store import detect_backend

        if detect_backend(d) is None:  # not a job store: never create one by listing
            continue
        try:
            st = Store(d)
            js = st.load_state()
        except Exception:  # noqa: BLE001 - a broken store is listed as such, never hidden
            out.append({"job_id": d.name, "text": None, "objective": None, "status": "unreadable",
                        "updated_at": _updated_at(d)})
            continue
        if js is None:
            continue
        out.append({"job_id": d.name, "text": js.program.raw_text, "objective": js.program.objective,
                    "status": js.status, "updated_at": _updated_at(d)})
    return sorted(out, key=lambda r: r["updated_at"] or "", reverse=True)


def job_detail(job_store: str) -> dict:
    st, js = open_job(job_store)
    data = js.data or {}
    env = st.get_meta("last_envelope") or {}
    out = {"job_id": st.dir.name, "text": js.program.raw_text, "objective": js.program.objective,
           "status": js.status, "step": js.step, "plan_hash": js.plan_hash or None, "program": js.program.model_dump(),
           "updated_at": _updated_at(st.dir), "created_at": st.get_meta("created_at"),
           "project_path": st.get_meta("project_path"), "backend": getattr(st, "backend", "jsonl"),
           "steps": [a for a in st.actions() if a["kind"] not in ("job_created", "restart", "report")],
           "specialist_calls": env.get("specialist_calls") or [],
           "needs_human": env.get("needs_human"), "reason": env.get("reason"),
           "checks": env.get("checks") or [], "envelope": env or None,
           "pending_approval": None, "invalidated_approvals": [], "rejected_approvals": [],
           "approved_awaiting_dispatch": [], "dispatch": None}
    if js.program.objective == "chase" and data.get("plan"):
        p = pending_approval(job_store)
        out["pending_approval"] = p if p["actions"] else None
        out["approved_awaiting_dispatch"] = staged_approvals(job_store)
        out["dispatch"] = "pending" if out["approved_awaiting_dispatch"] else None
        keys = ("action_id", "plan_hash", "approved_by", "day", "reason", "channel")
        out["invalidated_approvals"] = [{k: r.get(k) for k in keys}
                                        for r in staged_approvals(job_store, "invalidated")]
        out["invalidated_approvals"] += [{k: r.get(k) for k in keys} for r in data.get("approvals", [])
                                         if r.get("status") == "invalidated"]
        out["rejected_approvals"] = [{k: r.get(k) for k in keys} for r in data.get("approvals", [])
                                     if r.get("status") == "rejected"]
    return out


STAGED_KEY = "staged_approvals"  # store meta: human approvals recorded by the API, not yet dispatched


def _public(rec: dict) -> dict:
    p = rec.get("payload") or {}
    return {"id": rec.get("id"), "action_id": p.get("action_id"), "plan_hash": p.get("plan_hash"),
            "approved_by": p.get("approved_by"), "channel": p.get("channel"), "day": rec.get("day"),
            "status": rec.get("status"), "reason": rec.get("reason")}


def staged_approvals(job_store: str, status: Optional[str] = "staged") -> list[dict]:
    """Approvals recorded through the API and not dispatched yet (status 'staged'), without signatures."""
    st, _ = open_job(job_store)
    return [_public(r) for r in st.get_meta(STAGED_KEY) or [] if status is None or r.get("status") == status]


def _invalidate_stale(st, current: str, why: str) -> list[dict]:
    """Staged approvals whose plan hash is no longer the job's current plan -> invalidated (never sent)."""
    staged = list(st.get_meta(STAGED_KEY) or [])
    out = []
    for r in staged:
        if r.get("status") == "staged" and (r.get("payload") or {}).get("plan_hash") != current:
            r["status"] = "invalidated"
            r["reason"] = (f"the plan changed ({str((r.get('payload') or {}).get('plan_hash'))[:10]} -> "
                           f"{str(current)[:10]}) after this approval and before dispatch: {why}")
            out.append(_public(r))
    if out:
        st.set_meta(STAGED_KEY, staged)
    return out


def advance(job_store: str) -> dict:
    """The explicit dispatch step. Staged human approvals are revalidated against the job's CURRENT plan hash
    immediately before they are delivered (a stale one is invalidated, never delivered); the job then runs
    forward, and the runtime checks each approval's signature and plan hash again before anything is sent."""
    from collections import Counter

    st, js = open_job(job_store)
    if js.program.objective != "chase":
        raise ServiceError(f"objective {js.program.objective!r} has no dispatch step")
    data = js.data or {}
    before = js.plan_hash or (data.get("plan") or {}).get("hash")
    n_inv = sum(1 for r in data.get("approvals", []) if r.get("status") == "invalidated")
    n_mail = len(jobs.mailbox(st.dir))
    stale = _invalidate_stale(st, before, "revalidated at dispatch")
    staged = list(st.get_meta(STAGED_KEY) or [])
    deliver = [r for r in staged if r.get("status") == "staged"]
    if deliver:
        append_events(st, [{"kind": "approval_given", "day": r["day"], "payload": r["payload"]} for r in deliver],
                      int(data.get("today", 0)), allow_human_only=True)
        for r in deliver:
            r["status"] = "dispatched"
        st.set_meta(STAGED_KEY, staged)
    env = resume(job_store, signed_only=True)
    _, js2 = open_job(job_store)
    mail = jobs.mailbox(st.dir)
    keys = [m.get("key") for m in mail]
    inv = [r for r in js2.data.get("approvals", []) if r.get("status") == "invalidated"][n_inv:]
    pend = pending_approval(job_store)
    return {"job_id": st.dir.name, "status": js2.status, "step": js2.step, "plan_hash_before": before,
            "plan_hash_after": js2.plan_hash or (js2.data.get("plan") or {}).get("hash"),
            "approvals_consumed": [_public(r) for r in deliver], "dispatched": len(mail) - n_mail,
            "mailbox_messages": len(mail),
            "duplicate_messages": sum(c - 1 for c in Counter(keys).values() if c > 1),
            "invalidated_approvals": stale + [{k: r.get(k) for k in ("action_id", "plan_hash", "reason")}
                                              for r in inv],
            "awaiting_approval": bool(pend["actions"]), "envelope": env}


def job_events(job_store: str) -> dict:
    st, js = open_job(job_store)
    dups = st.duplicate_events() if hasattr(st, "duplicate_events") else {}
    evs = []
    for e in st.events():
        p = dict(e.payload or {})
        if "sig" in p:  # the HMAC of a human approval is not a secret, but nothing needs to display it
            p["sig"] = "(signed)"
        evs.append({"seq": e.seq, "day": e.day, "kind": e.kind, "payload": p,
                    "source": "runtime" if e.seq >= jobs.RUNTIME_SEQ_BASE else "input",
                    "duplicate_of": dups.get(e.seq)})
    return {"job_id": st.dir.name, "events": sorted(evs, key=lambda x: (x["seq"] >= jobs.RUNTIME_SEQ_BASE, x["seq"]))}


def inject_event(job_store: str, event: dict) -> dict:
    """Append one input event to a chase job and resume it: the job re-plans, and any approval whose plan hash
    no longer matches is invalidated. approval_given is refused (human channels only)."""
    st, js = open_job(job_store)
    if js.program.objective != "chase":
        raise ServiceError(f"objective {js.program.objective!r} is not event-driven; run the job again instead")
    before = js.plan_hash or (js.data.get("plan") or {}).get("hash")
    n_inv = sum(1 for r in js.data.get("approvals", []) if r.get("status") == "invalidated")
    data = js.data or {}
    append_events(st, [event], int(data.get("today", 0)))
    env = resume(job_store, signed_only=True)
    _, js2 = open_job(job_store)
    inv = [r for r in js2.data.get("approvals", []) if r.get("status") == "invalidated"][n_inv:]
    after = js2.plan_hash or (js2.data.get("plan") or {}).get("hash") or env["result"].get("plan_hash")
    staged_inv = _invalidate_stale(st, after, f"new {event.get('kind')} event") if after else []
    return {"job_id": st.dir.name, "plan_hash_before": before, "plan_hash_after": env["result"].get("plan_hash"),
            "replanned": before != env["result"].get("plan_hash"),
            "invalidated_approvals": staged_inv + [{k: r.get(k) for k in ("action_id", "plan_hash", "reason")}
                                                   for r in inv],
            "envelope": env}


def verify_certificate(cert: dict, job_id: Optional[str] = None, project_path: str = "") -> dict:
    """Read-only: re-check any certificate kind with cpath.engine.checker.verify_any against the current project
    state; with a job id, the job's program is passed so the job-aware checks (the job's deadlines) run too."""
    import hashlib

    from cpath.engine.checker import verify_any

    job = None
    if job_id:
        st, js = open_job(job_id)
        job = js.program
        project_path = st.get_meta("project_path") or project_path
    state = load_state(project_path)
    v = verify_any(cert, state, job=job)
    return {**v.model_dump(), "checked_by": "cpath.engine.checker.verify_any", "job_id": job_id or None,
            "job_aware": job is not None, "project": project_ref(project_path),
            "state_sha256": hashlib.sha256(state.model_dump_json().encode("utf-8")).hexdigest()}


def restart_sim(job_store: str, crash_step: Optional[int] = None, mode: str = "after") -> dict:
    """Kill-and-restart simulation of a chase job, in subprocesses, on a scratch copy of its event log:
    process 1 replays the job and is hard-killed at step `crash_step` (default: the middle of the job's
    steps); process 2 restarts from the saved state and finishes. Reports where it resumed, whether the
    result matches the original (replay diff), and duplicate messages in the scratch mailbox (must be 0)."""
    import json
    import shutil
    import subprocess
    import sys
    import tempfile
    from collections import Counter

    from cpath.project import ROOT
    from cpath.runtime.crashsim import KILLED
    from cpath.runtime.replay import diff_actions

    st, js = open_job(job_store)
    if js.program.objective != "chase":
        raise ServiceError("restart simulation applies to event-driven (chase) jobs")
    if mode not in ("after", "before"):
        raise ServiceError("mode must be 'after' (killed after a step commits) or 'before' (mid-step)")
    total = js.step
    k = int(crash_step) if crash_step is not None else max(1, total // 2)
    if not 1 <= k <= max(1, total):
        raise ServiceError(f"crash_step must be between 1 and {total} (the job's steps so far)")
    project = st.get_meta("project_path") or ""
    tmp = Path(tempfile.mkdtemp(prefix="cpath-restart-"))
    try:
        dst = tmp / "job"
        base = [sys.executable, "-m", "cpath.runtime.crashsim", "--src", str(st.dir), "--dst", str(dst),
                "--project", project]
        p1 = subprocess.run(base + [f"--crash-{mode}", str(k)], cwd=ROOT, capture_output=True, text=True,
                            timeout=600)
        p2 = subprocess.run(base, cwd=ROOT, capture_output=True, text=True, timeout=600)
        if p2.returncode != 0:
            raise ServiceError(f"restart process failed (exit {p2.returncode}): {p2.stderr[-500:]}")
        sim = Store(dst)
        acts = sim.actions()
        try:
            resumed = json.loads(p2.stdout.strip().splitlines()[-1]).get("resumed_from_step")
        except (ValueError, IndexError):
            resumed = None
        keys = [m["key"] for m in jobs.mailbox(dst)]
        dup = sum(c - 1 for c in Counter(keys).values() if c > 1)
        rep = diff_actions(st.actions(), acts)
        fin = sim.load_state()
        return {"job_id": st.dir.name, "mode": mode, "crash_step": k, "steps_in_original": total,
                "killed": p1.returncode == KILLED, "kill_exit_code": p1.returncode,
                "resumed_at_step": resumed,
                "final_status": fin.status if fin else None, "final_step": fin.step if fin else None,
                "mailbox_messages": len(keys), "duplicate_messages": dup, "faithful": rep["faithful"],
                "identical": rep["identical"], "differences": rep["differences"],
                "note": ("simulation on a scratch copy of the job's event log in separate processes; the job "
                         "itself is not modified")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
