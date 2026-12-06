"""Resumable job runner (Kaya 1.1 + 1.3): the "chase overdue submittals" job.

run_job() is a step machine. Every step is chosen from the persisted job state alone (no hidden program
counter), mutates JobState.data, and is committed atomically together with its action-log row
(store.commit_step: one SQLite transaction, or snapshot-then-log for JSONL). So a kill after ANY step resumes
correctly: run_job() again with the same store_dir and the (same or longer) event list.

Step order (first rule that applies runs):
  1. init           - copy the submittal log into job data
  2. assess_risk    - total float per gated activity (from the "diagnose" analyzer, or an injected floats_fn)
  3. plan           - (re)draft one chase email per qualifying submittal; plan_hash per PLAN Â§3
                      (approvals.plan_contents: program, levers, action params, prices, facts, belief_version)
  4. ingest_event   - next event with seq > last_seq (approvals, replies, new emails, day_advanced...).
                      Duplicates (same external_id) are ignored and logged (duplicate_event_ignored); a world
                      event effective earlier than what was already processed re-plans from its day; a
                      day_advanced evaluates the job's typed Triggers (cpath.runtime.monitor).
  5. revalidate     - before anything is dispatched, recompute the plan hash from the CURRENT state; if it
                      differs (the project changed under the job), log revalidation_failed and re-plan: the
                      approval no longer covers the plan, so nothing is sent under it.
  6. deliver        - outbox row intent|dispatched -> (approval re-check) -> mark dispatched (persisted) ->
                      provider send with the idempotency key -> acknowledged. A row whose approval went stale
                      becomes obsolete (never sent). Tool failure -> bounded exponential backoff, then
                      needs_human.
  7. send_intent    - outbox intent for the next draft with an approval bound to the CURRENT plan hash
                      (committed in the same transaction as the step).
Nothing is sent without an approval for the current plan hash; stale approvals are reported, never used.
"""
from __future__ import annotations

import contextlib
import contextvars
import datetime as _dt
import time
from pathlib import Path
from typing import Callable, Optional

from cpath import registry
from cpath.project import new_run_id
from cpath.runtime import human, monitor
from cpath.runtime.approvals import ApprovalBook, plan_contents, plan_diff, plan_hash
from cpath.runtime.outbox import ACKED, IN_FLIGHT, MailboxTransport, Outbox, TransportError, idempotency_key
from cpath.runtime.store import Store, default_store_dir, event_external_id
from cpath.schemas import (
    ContactPolicy, Envelope, Event, JobProgram, JobState, OutboxMessage, ProjectState, Verdict,
)

AT_RISK_FLOAT_DAYS = 5  # DEMO_SPEC rule: at risk if total float of the gated activity <= 5 days
MAX_ATTEMPTS_PER_RUN = 3  # provider attempts per action per run; then needs_human
RETRY_BASE_S = 0.05  # exponential backoff before retry n (n >= 1): min(RETRY_BASE_S * 2**(n-1), RETRY_CAP_S)
RETRY_CAP_S = 2.0
RUNTIME_SEQ_BASE = 1_000_000  # events the runtime itself observes (tool_failed) use seq >= this
WORLD_EVENTS = ("email_received", "submittal_reply", "document_ingested")  # carry an effective day

FloatsFn = Callable[[ProjectState], dict]

registry.register_event_kind("approval_requested",
                             "an agent asked a human to approve the current plan (payload: requested_by, note)")
registry.register_event_kind("document_ingested",
                             "a document was ingested for this job (payload: document, submittal_id?)")

# Approvals only count when signed by a human channel (cpath.runtime.human) while this is set. Every MCP-driven
# run sets it, so an agent cannot approve its own plan by writing an approval_given event. In-process callers
# (tests, the scripted demo) may leave it off; once a job has run signed-only it stays signed-only.
_SIGNED_ONLY: contextvars.ContextVar[bool] = contextvars.ContextVar("cpath_signed_approvals_only", default=False)


@contextlib.contextmanager
def signed_approvals_only():
    tok = _SIGNED_ONLY.set(True)
    try:
        yield
    finally:
        _SIGNED_ONLY.reset(tok)


class CrashForTest(RuntimeError):
    """Raised to simulate the agent process being killed."""


def backoff_s(retry: int) -> float:
    """Delay before retry number `retry` (1 = first retry): exponential, capped."""
    return min(RETRY_BASE_S * (2 ** (retry - 1)), RETRY_CAP_S)


# --------------------------------------------------------------------------- floats


def diagnose_floats(state: ProjectState) -> dict[str, int]:
    """Total float per activity, ONLY via the registered "diagnose" analyzer's public result."""
    from cpath import registry

    registry.load_plugins()
    analyzer = registry.ANALYZERS.get("diagnose")
    if analyzer is None:
        raise LookupError("analyzer 'diagnose' is not registered")
    env = analyzer.run(state)
    return {row["activity_id"]: int(row["total_float"]) for row in env.result["schedule"]}


# --------------------------------------------------------------------------- helpers


def _policy(program: JobProgram) -> ContactPolicy:
    for c in program.constraints:
        if isinstance(c, ContactPolicy):
            return c
    return ContactPolicy(rule="all_overdue", overdue_days=7)


def _date(state: ProjectState, day: int) -> str:
    try:
        return (_dt.date.fromisoformat(state.day0_date) + _dt.timedelta(days=day)).isoformat()
    except ValueError:
        return f"day {day}"


def _activity_name(state: ProjectState, act_id: str) -> str:
    try:
        return state.activity(act_id).name
    except StopIteration:
        return act_id


def _risk(floats: dict, act_id: str) -> tuple[Optional[int], Optional[bool], str]:
    if act_id not in floats:
        return None, None, f"total float of {act_id} unavailable: risk not assessed"
    f = int(floats[act_id])
    if f <= AT_RISK_FLOAT_DAYS:
        return f, True, (f"gates {act_id} with total float {f:+d} days (<= {AT_RISK_FLOAT_DAYS}): "
                         f"a further slip here moves a required milestone")
    return f, False, (f"gates {act_id} with total float {f:+d} days (> {AT_RISK_FLOAT_DAYS}): "
                      f"chasing it cannot change the plan")


def _draft(state: ProjectState, job_id: str, sub, rec: dict, days_late: int) -> dict:
    aid = f"chase:{sub.id}"
    gates = _activity_name(state, sub.gates_activity)
    lines = [
        f"Hello {sub.vendor} team,",
        "",
        f"Our submittal log for {state.name} shows {sub.id} \"{sub.title}\" was due on "
        f"{_date(state, sub.due_day)} and is now {days_late} days late.",
        f"It gates \"{gates}\" ({sub.gates_activity}): that work cannot start until this submittal is approved.",
    ]
    for m in rec.get("messages", []):
        lines.append(f"We have your message of {_date(state, m['day'])} ({m['doc_id']}): \"{m['excerpt']}\".")
    lines += ["", "Please send the submittal, or reply with a firm submission date.", "", "Thank you."]
    return {
        "action_id": aid,
        "submittal_id": sub.id,
        "vendor": sub.vendor,
        "to": sub.vendor_email,
        "subject": f"[{state.name}] Overdue submittal {sub.id}: {sub.title} ({days_late} days late)",
        "body": "\n".join(lines),
        "days_late": days_late,
        "gates": sub.gates_activity,
        "key": idempotency_key(job_id, aid),
    }



def _make_plan(state: ProjectState, program: JobProgram, data: dict) -> dict:
    pol = _policy(program)
    overdue = pol.overdue_days if pol.overdue_days is not None else 0
    today = data["today"]
    chases, skipped = [], []
    for sub in state.submittals:
        aid = f"chase:{sub.id}"
        rec = data["log"][sub.id]
        if aid in data["outbox"]:  # already committed to (intent/dispatched/acknowledged): frozen
            chases.append(data["outbox"][aid]["draft"])
            continue
        days_late = today - sub.due_day
        if rec["status"] != "open":
            skipped.append({"id": sub.id, "reason": f"status is {rec['status']}: nothing to chase"})
        elif days_late <= overdue:
            why = "not overdue" if days_late <= 0 else f"{days_late} days late, not more than {overdue}"
            skipped.append({"id": sub.id, "reason": why})
        elif pol.rule == "none":
            skipped.append({"id": sub.id, "reason": "contact policy 'none': no vendor contact allowed"})
        elif pol.rule == "voi_positive_only" and _risk(data["floats"], sub.gates_activity)[1] is not True:
            skipped.append({"id": sub.id, "reason": "contact policy 'voi_positive_only': chasing cannot change the plan"})
        else:
            chases.append(_draft(state, program.job_id, sub, rec, days_late))
    by_id = {s.id: s for s in state.submittals}
    fact_ids = [f for c in chases for f in (by_id[c["submittal_id"]].fact_ids if c["submittal_id"] in by_id else [])]
    extra = {"monitor_fired": data["trigger_fires"]} if data.get("trigger_fires") else None
    contents = plan_contents(state, program, chases, lever_ids=(), fact_ids=fact_ids, day=today, extra=extra)
    return {"chases": chases, "skipped": skipped, "hash": plan_hash(contents)}


def current_plan_hash(state: ProjectState, program: JobProgram, data: dict) -> str:
    """The plan hash recomputed from the CURRENT project state and job data (G4 revalidation)."""
    return _make_plan(state, program, data)["hash"]


def _excerpt(text: str, n: int = 120) -> str:
    t = " ".join(text.split())
    return t if len(t) <= n else t[: n - 3] + "..."


def _affected_submittals(state: ProjectState, payload: dict) -> list[str]:
    if payload.get("submittal_id"):
        return [payload["submittal_id"]]
    doc = payload.get("document") or {}
    text = f"{doc.get('subject', '')} {doc.get('text', '')}"
    ids = [s.id for s in state.submittals if s.id in text]
    if ids:
        return ids
    sender = (doc.get("sender") or "").lower()
    return [s.id for s in state.submittals if sender and s.vendor_email.lower() == sender]


# --------------------------------------------------------------------------- the step machine


# --------------------------------------------------------------------------- the step machine

_DATA_DEFAULTS = {"obsolete": list, "reconciliation": list, "retries": list, "external_ids": dict,
                  "duplicates": list, "out_of_order": list, "monitor": list, "trigger_fires": list,
                  "approval_requests": list}


def _ensure_keys(data: dict) -> None:
    """Keys added after the first release: older saved jobs get empty defaults."""
    for k, factory in _DATA_DEFAULTS.items():
        data.setdefault(k, factory())
    data.setdefault("high_water_day", None)


def run_job(
    state: ProjectState,
    program: JobProgram,
    events: list[Event | dict],
    store_dir: str | Path | None = None,
    floats_fn: Optional[FloatsFn] = None,
    crash_after_step: Optional[int] = None,
    *,
    crash_before_persist: Optional[int] = None,
    transport: Optional[MailboxTransport] = None,
    require_signed_approvals: Optional[bool] = None,
    sleep: Optional[Callable[[float], None]] = None,
) -> Envelope:
    """Run (or resume) the chase job until it must wait (approval / external event) or is done.

    events: the full event stream seen so far (seq-ordered or not); already-processed seqs are skipped.
    crash_after_step=k: raise CrashForTest right after step k is persisted (simulated kill).
    crash_before_persist=k: raise CrashForTest after step k's side effect but BEFORE it is persisted (for a
    deliver step: after the provider accepted the message, before the local ack commits).
    require_signed_approvals: only approvals signed by a human channel count (default: signed_approvals_only()).
    sleep: the backoff sleeper (default time.sleep).
    """
    if program.objective != "chase":
        return Envelope(run_id=new_run_id(), analyzer="job:chase", result={"job_id": program.job_id},
                        needs_human=True, reason=f"run_job only executes objective 'chase', got {program.objective!r}")
    store = Store(store_dir if store_dir is not None else default_store_dir(program.job_id))
    transport = transport or MailboxTransport(store.mailbox_path)
    floats_fn = floats_fn or diagnose_floats
    events = sorted((e if isinstance(e, Event) else Event.model_validate(e) for e in events), key=lambda e: e.seq)
    available = max((e.seq for e in events), default=0)

    js = store.load_state()
    if js is None:
        js = JobState(job_id=program.job_id, program=program, status="pending")
        store.log_action(0, "job_created", {"raw_text": program.raw_text, "events_available": available})
    else:
        store.log_action(js.step, "restart", {"resumed_at_step": js.step, "status": js.status,
                                              "events_available": available})
    js.status = "running" if js.status != "done" else js.status
    data = js.data
    if "log" in data:
        _ensure_keys(data)
    if require_signed_approvals or (require_signed_approvals is None and _SIGNED_ONLY.get()):
        data["signed_only"] = True  # sticky: persisted with the next step

    def persist() -> None:  # mid-step write (no action row), e.g. outbox row -> dispatched before a send
        js.plan_hash = data.get("plan", {}).get("hash", "")
        store.persist(js, expect_step=js.step)

    run = {"attempts": {}, "exhausted": set(), "sleep": time.sleep if sleep is None else sleep,
           "persist": persist, "revalidations": 0, "halt": None}

    while True:
        step = js.step + 1
        kind, detail = _next_step(state, program, data, events, store, transport, floats_fn, run, step)
        if kind is None:
            break
        js.plan_hash = data.get("plan", {}).get("hash", "")
        if crash_before_persist == step:
            raise CrashForTest(f"killed during step {step} ({kind}) before persisting")
        js.step = step
        store.commit_step(js, kind, detail, expect_step=step - 1)  # one transaction on SQLite
        if crash_after_step == step:
            raise CrashForTest(f"killed after step {step} ({kind})")

    result = _report(state, program, data)
    js.status = result["status"]
    js.plan_hash = result["plan_hash"]
    store.commit_step(js, "report", {"status": js.status, "contacts_made": result["contacts_made"],
                                     "at_risk_count": result["at_risk_count"]}, expect_step=js.step)

    checks = _run_checks(program, state, result)
    waiting = result["awaiting_approval"]
    reasons = []
    if waiting:
        how = (f"a human approves with `python -m cpath.cli approve <job_store> {result['plan_hash']}`"
               if data.get("signed_only") else
               "(approval_given event with action_id '*' or a chase action id)")
        reasons.append(f"approval required: send {len(waiting)} chase email(s); approve plan_hash "
                       f"{result['plan_hash']} {how}")
    if result["status"] == "waiting_event":
        if run["exhausted"]:
            reasons.append(f"mail transport failing: {len(run['exhausted'])} message(s) failed "
                           f"{MAX_ATTEMPTS_PER_RUN} attempts with exponential backoff; needs a human (check the "
                           f"mail server, then re-run: undelivered messages keep their idempotency keys)")
        else:
            reasons.append("mail transport failing: undelivered intents will be retried on the next run")
    if result["uncertain_actions"]:
        reasons.append("cannot tell whether these reached the provider: " + "; ".join(result["uncertain_actions"]))
    if run["halt"]:
        reasons.append(run["halt"])
    needs_human = bool(reasons)
    return Envelope(run_id=new_run_id(), analyzer="job:chase", result=result, needs_human=needs_human,
                    reason=" | ".join(reasons) or None, checks=checks,
                    confidence=1.0 if not result.get("floats_error") else 0.5)


def _next_step(state, program, data, events, store, transport, floats_fn, run, step):
    # 1. init
    if "log" not in data:
        data["today"] = state.today
        data["log"] = {s.id: {"status": s.status, "messages": [], "replies": []} for s in state.submittals}
        data["last_seq"] = 0
        data["approvals"] = []
        data["outbox"] = {}
        data["tool_failures"] = []
        data["cancelled"] = []
        data["dirty"] = None
        _ensure_keys(data)
        return "init", {"submittals": len(state.submittals), "today": state.today}

    # 2. assess risk (once; persisted so a restart never recomputes differently)
    if "floats" not in data:
        try:
            fl = floats_fn(state)
            data["floats"] = {k: int(v) for k, v in fl.items()}
            data["floats_error"] = None
        except Exception as e:  # noqa: BLE001 - engine missing or failing: report, do not guess
            data["floats"] = {}
            data["floats_error"] = repr(e)
        return "assess_risk", {"activities": len(data["floats"]), "error": data["floats_error"]}

    book = ApprovalBook(data["approvals"])

    # 3. plan / replan
    if "plan" not in data or data["dirty"]:
        why = data["dirty"] or "initial plan"
        old = data.get("plan", {}).get("hash")
        if old and "plan" in data:
            data["previous_plan"] = data["plan"]
        data["plan"] = _make_plan(state, program, data)
        data["dirty"] = None
        stale = book.on_replan(data["plan"]["hash"], why) if old and old != data["plan"]["hash"] else []
        detail = {"why": why, "plan_hash": data["plan"]["hash"], "previous_hash": old,
                  "chases": [c["action_id"] for c in data["plan"]["chases"]],
                  "invalidated_approvals": [(r["action_id"], r["plan_hash"]) for r in stale]}
        if data.get("replan_from_day") is not None:
            detail["replan_from_day"] = data.pop("replan_from_day")
        return "plan", detail

    # 4. ingest the next event
    nxt = next((e for e in events if e.seq > data["last_seq"]), None)
    if nxt is not None:
        store.append_event(nxt)
        ext = event_external_id(nxt)
        seen = data["external_ids"]
        if ext is not None and seen.get(ext, nxt.seq) != nxt.seq:
            dup = {"seq": nxt.seq, "kind": nxt.kind, "external_id": ext, "first_seq": seen[ext]}
            data["duplicates"].append(dup)
            data["last_seq"] = nxt.seq
            return "duplicate_event_ignored", dup
        if ext is not None:
            seen[ext] = nxt.seq
        detail = _ingest(state, program, data, book, nxt)
        data["last_seq"] = nxt.seq
        return "ingest_event", {"seq": nxt.seq, "kind": nxt.kind, **detail}

    cur = data["plan"]["hash"]
    ob = Outbox(data["outbox"], transport, store.log_outbox)

    # 5. revalidate the approval against the CURRENT state immediately before dispatching anything
    work = bool(ob.pending()) or any(d["action_id"] not in data["outbox"] and book.find(d["action_id"], cur)
                                     for d in data["plan"]["chases"])
    if work and run["halt"] is None:
        fresh = current_plan_hash(state, program, data)
        if fresh != cur:
            run["revalidations"] += 1
            if run["revalidations"] > 3:  # the plan does not settle: never dispatch on an unstable plan
                run["halt"] = "plan hash does not settle under revalidation: dispatch halted, needs a human"
                return None, None
            why = (f"revalidation before dispatch: the current state gives plan hash {fresh[:10]}, not "
                   f"{cur[:10]} (the project changed under the job)")
            data["dirty"] = why
            notes = _reconcile_sent(data, why)
            return "revalidation_failed", {"plan_hash": cur, "current_plan_hash": fresh,
                                           "reconciliation": [n["action_id"] for n in notes]}
    if run["halt"] is not None:
        return None, None

    # 6. deliver: outbox rows intent|dispatched
    for aid in ob.pending():
        rec = data["outbox"][aid]
        if aid in run["exhausted"] or rec.get("uncertain"):
            continue
        if book.find(aid, cur) is None:
            # the plan changed while this row was in flight: it must not be sent under a stale approval
            why = f"its approval (plan {rec['plan_hash'][:10]}) does not cover the current plan {cur[:10]}"
            if rec["state"] == "dispatched":
                has = ob.provider_has(aid)  # it may already be at the provider: ask, never re-send stale
                if has is True:
                    ob.mark_acknowledged(aid, "reconciled")
                    notes = _reconcile_sent(data, f"{aid} reached the provider before its approval went stale ({why})",
                                            action_ids={aid})
                    return "send_reconciled", {"action_id": aid, "outcome": "reconciled",
                                               "note": notes[0]["proposal"] if notes else ""}
                if has is None:
                    rec["uncertain"] = (f"{aid} was dispatched without an acknowledgement and {why}; the provider "
                                        f"offers no status query")
                    return "send_uncertain", {"action_id": aid, "reason": rec["uncertain"]}
            state_before = rec["state"]
            ob.mark_obsolete(aid, why, data["obsolete"])
            data["cancelled"].append(aid)
            data["dirty"] = f"intent {aid} cancelled: its approval is no longer valid"
            return "send_cancelled", {"action_id": aid, "reason": why, "state_before": state_before}
        n = run["attempts"].get(aid, 0)
        if n >= MAX_ATTEMPTS_PER_RUN:
            run["exhausted"].add(aid)
            continue
        wait = backoff_s(n) if n > 0 else 0.0
        if wait:
            run["sleep"](wait)
        run["attempts"][aid] = n + 1
        ob.mark_dispatched(aid)
        run["persist"]()  # durable BEFORE the provider call: a crash after acceptance re-sends with the same key
        try:
            outcome = ob.send(aid)
        except TransportError as e:
            data["tool_failures"].append({"action_id": aid, "tool": "send_email", "error": str(e), "day": data["today"]})
            data["retries"].append({"action_id": aid, "attempt": rec["attempts"], "backoff_s": wait,
                                    "outcome": f"failed: {e}"})
            ev = Event(seq=RUNTIME_SEQ_BASE + len(data["tool_failures"]), day=data["today"], kind="tool_failed",
                       payload={"tool": "send_email", "action_id": aid, "error": str(e)})
            store.append_event(ev)
            last = n + 1 >= MAX_ATTEMPTS_PER_RUN
            if last:
                run["exhausted"].add(aid)
            return "send_failed", {"action_id": aid, "error": str(e), "will_retry": not last, "attempt": n + 1,
                                   "next_backoff_s": None if last else backoff_s(n + 1)}
        if n > 0:
            data["retries"].append({"action_id": aid, "attempt": rec["attempts"], "backoff_s": wait,
                                    "outcome": outcome})
        ob.mark_acknowledged(aid, outcome)
        return "send_delivered", {"action_id": aid, "outcome": outcome, "to": rec["msg"]["to"]}

    # 7. record the intent for the next approved draft (committed with this step)
    for d in data["plan"]["chases"]:
        if d["action_id"] in data["outbox"]:
            continue
        appr = book.find(d["action_id"], cur)
        if appr is None:
            continue
        msg = OutboxMessage(key=d["key"], job_id=program.job_id, action_id=d["action_id"], to=d["to"],
                            subject=d["subject"], body=d["body"])
        rec = ob.record_intent(msg, cur, {"approved_by": appr["approved_by"], "plan_hash": appr["plan_hash"],
                                          "action_id": appr["action_id"], "day": appr["day"]}, day=data["today"])
        rec["draft"] = d
        return "send_intent", {"action_id": d["action_id"], "to": d["to"], "plan_hash": cur,
                               "approved_by": appr["approved_by"]}
    return None, None


def _reconcile_sent(data: dict, why: str, action_ids: Optional[set] = None, since_day: Optional[int] = None) -> list[dict]:
    """Already-sent actions stay sent and recorded; each affected one gets a reconciliation note proposing a
    follow-up (which would be a NEW action needing a NEW approval). Nothing is "unsent"."""
    notes = []
    for aid, rec in data["outbox"].items():
        if rec["state"] not in ACKED or (action_ids is not None and aid not in action_ids):
            continue
        if since_day is not None and rec.get("day") is not None and rec["day"] < since_day:
            continue
        note = {"action_id": aid, "sent_under_plan": rec["plan_hash"], "sent_day": rec.get("day"), "why": why,
                "proposal": (f"review {aid}: a follow-up message may be needed (a new action that needs a new "
                             f"approval); the sent message stays recorded, nothing is unsent")}
        data["reconciliation"].append(note)
        notes.append(note)
    return notes


def _ingest(state: ProjectState, program: JobProgram, data: dict, book: ApprovalBook, ev: Event) -> dict:
    p = ev.payload or {}
    cur = data["plan"]["hash"]
    frozen = set(data["outbox"])
    if ev.kind == "approval_given":
        rec = book.add(p.get("action_id", "*"), p.get("plan_hash", ""), p.get("approved_by", "unknown"), ev.day, cur)
        if p.get("channel"):
            rec["channel"] = p["channel"]
            rec["simulated_human"] = bool(p.get("simulated_human"))
        if data.get("signed_only"):
            ok, why = human.verify_payload(program.job_id, ev.day, p)
            if not ok:
                rec["status"] = "rejected"
                rec["reason"] = why
        return {"approval": rec["status"], "action_id": rec["action_id"]}
    if ev.kind == "approval_requested":
        data["approval_requests"].append(
            {"seq": ev.seq, "day": ev.day, "plan_hash": cur, "requested_by": p.get("requested_by", "agent"),
             "note": p.get("note", "")})
        return {"approval_requested": cur, "requested_by": p.get("requested_by", "agent")}
    if ev.kind == "approval_revoked":
        return {"revoked": book.revoke(p.get("action_id", "*"))}
    if ev.kind == "day_advanced":
        new = int(p.get("day", data["today"]))
        if new < data["today"]:
            rec = {"seq": ev.seq, "kind": ev.kind, "effective_day": new, "processed_day": data["today"],
                   "action": "ignored: time does not move backwards"}
            data["out_of_order"].append(rec)
            return {"today": data["today"], "out_of_order": True, "ignored": rec["action"]}
        data["today"] = new
        data["high_water_day"] = max(new, data["high_water_day"] if data["high_water_day"] is not None else new)
        data["dirty"] = f"day advanced to {new}"
        out = {"today": new}
        if monitor.triggers(program):
            evals = monitor.evaluate_all(program, state, day=new)
            data["monitor"].append({"day": new, "seq": ev.seq, "evaluations": evals})
            hits = [e for e in evals if e["fired"] is not False]  # fired, or could not be evaluated (fail closed)
            if hits:
                data["trigger_fires"].append({"day": new, "seq": ev.seq,
                                              "triggers": [{"detail": e["detail"], "fired": e["fired"]} for e in hits]})
                data["dirty"] = (f"day advanced to {new}; monitor: " + "; ".join(e["detail"] for e in hits)
                                 + " -> re-plan, pending approvals invalidated")
            out["triggers"] = [{"metric": e["metric"], "value": e["value"], "fired": e["fired"], "detail": e["detail"]}
                               for e in evals]
        return out
    if ev.kind in WORLD_EVENTS:
        doc = p.get("document") or {}
        eff = int(p.get("effective_day", ev.day))
        hw = data["high_water_day"]
        sids = [s for s in _affected_submittals(state, p) if s in data["log"]]
        for sid in sids:
            rec = data["log"][sid]
            if ev.kind == "submittal_reply":
                if p.get("new_status"):
                    rec["status"] = p["new_status"]
                rec["replies"].append({"day": ev.day, "new_status": p.get("new_status"),
                                       "doc_id": doc.get("doc_id", f"event-{ev.seq}")})
            else:
                rec["messages"].append({"day": ev.day, "doc_id": doc.get("doc_id", f"event-{ev.seq}"),
                                        "excerpt": _excerpt(doc.get("text", ""))})
        unfrozen = [s for s in sids if f"chase:{s}" not in frozen]
        out = {"submittals": sids, "replans": bool(unfrozen)}
        if unfrozen:
            data["dirty"] = f"{ev.kind} (seq {ev.seq}) about {', '.join(unfrozen)}"
        if hw is not None and eff < hw:
            why = (f"out-of-order {ev.kind} (seq {ev.seq}): effective day {eff} is earlier than day {hw} already "
                   f"processed: re-plan from day {eff}")
            notes = _reconcile_sent(data, why, action_ids={f"chase:{s}" for s in sids}, since_day=eff)
            data["out_of_order"].append({"seq": ev.seq, "kind": ev.kind, "effective_day": eff, "processed_day": hw,
                                         "action": f"re-plan from day {eff}",
                                         "reconciliation": [n["action_id"] for n in notes]})
            data["dirty"] = why
            data["replan_from_day"] = eff
            out.update({"out_of_order": True, "replan_from_day": eff, "replans": True})
        data["high_water_day"] = eff if hw is None else max(hw, eff)
        return out
    return {"note": "logged only"}


def _report(state: ProjectState, program: JobProgram, data: dict) -> dict:
    plan = data["plan"]
    pol = _policy(program)
    floats = data["floats"]
    chased = []
    for d in plan["chases"]:
        f, at_risk, reason = _risk(floats, d["gates"])
        ob = data["outbox"].get(d["action_id"])
        sent = bool(ob and ob["state"] in ACKED)
        sub_log = data["log"][d["submittal_id"]]
        chased.append({
            "id": d["submittal_id"], "vendor": d["vendor"], "to": d["to"], "action_id": d["action_id"],
            "days_late": d["days_late"], "gates": d["gates"], "float": f, "at_risk": at_risk, "reason": reason,
            "sent": sent, "approval": ob["approval"] if sent else None,
            "sent_plan_hash": ob["plan_hash"] if sent else None,
            "log_status": sub_log["status"], "replies": sub_log["replies"],
        })
    awaiting = [c["action_id"] for c in chased if not c["sent"] and c["action_id"] not in data["outbox"]]
    undelivered = [a for a, r in data["outbox"].items() if r["state"] in IN_FLIGHT]
    status = "waiting_approval" if awaiting else ("waiting_event" if undelivered else "done")
    n_risk = sum(1 for c in chased if c["at_risk"])
    n_safe = sum(1 for c in chased if c["at_risk"] is False)
    rec = ""
    if pol.rule == "all_overdue" and n_safe:
        rec = (f"{n_safe} of the {len(chased)} chases cannot change the plan (float > {AT_RISK_FLOAT_DAYS} days); "
               f"next time consider contact_policy=voi_positive_only. Recommendation only: the explicit "
               f"instruction (chase all) was followed.")
    contacts = sum(1 for c in chased if c["sent"])
    risky = ", ".join(f"{c['id']} (float {c['float']:+d})" for c in chased if c["at_risk"]) or "none"
    summary = (f"{len(chased)} submittals more than {pol.overdue_days} days late; {contacts} chase emails sent"
               f"{'' if not awaiting else f', {len(awaiting)} awaiting approval'}. "
               f"{n_risk} put the schedule at risk: {risky}.")
    return {
        "job_id": program.job_id,
        "objective": program.objective,
        "policy": pol.model_dump(),
        "today": data["today"],
        "status": status,
        "plan_hash": plan["hash"],
        "chased": chased,
        "skipped": plan["skipped"],
        "at_risk_count": n_risk,
        "contacts_made": contacts,
        "awaiting_approval": awaiting,
        "undelivered": undelivered,
        "drafts": [{k: d[k] for k in ("action_id", "to", "subject", "body")} for d in plan["chases"]],
        "invalidated_approvals": [{k: r.get(k) for k in ("action_id", "plan_hash", "approved_by", "day", "reason")}
                                  for r in ApprovalBook(data["approvals"]).invalidated()],
        "rejected_approvals": [{k: r.get(k) for k in ("action_id", "plan_hash", "approved_by", "day", "reason")}
                               for r in data["approvals"] if r["status"] == "rejected"],
        "signed_approvals_only": bool(data.get("signed_only")),
        "plan_diff": plan_diff(data.get("previous_plan"), plan),
        "cancelled_intents": list(data["cancelled"]),
        "obsolete_actions": [{"action_id": r["msg"]["action_id"], "plan_hash": r["plan_hash"], "reason": r["reason"]}
                             for r in data["obsolete"]],
        "uncertain_actions": [r["uncertain"] for r in data["outbox"].values() if r.get("uncertain")],
        "reconciliation": list(data["reconciliation"]),
        "duplicates_ignored": list(data["duplicates"]),
        "out_of_order": list(data["out_of_order"]),
        "monitor": list(data["monitor"]),
        "submittal_log": data["log"],
        "tool_failures": len(data["tool_failures"]),
        "retries": list(data["retries"]),
        "floats_error": data.get("floats_error"),
        "recommendation": rec,
        "summary": summary,
    }


def _run_checks(program: JobProgram, state: ProjectState, result: dict) -> list[Verdict]:
    import cpath.checkers.policy_checks  # noqa: F401  (registers contact_policy / approval_required)
    from cpath import registry

    out = []
    for c in program.constraints:
        fn = registry.CHECKERS.get(c.type)
        if fn is None:
            continue
        try:
            out.append(fn(c, state, result))
        except Exception as e:  # noqa: BLE001
            out.append(Verdict(check=c.type, passed=False, detail=f"checker error: {e!r}"))
    return out


def action_log(store_dir: str | Path) -> list[dict]:
    """Every step the agent took (for the UI / demo)."""
    return Store(store_dir).actions()


def mailbox(store_dir: str | Path) -> list[dict]:
    """Every message the mock mail transport accepted."""
    return MailboxTransport(Store(store_dir).mailbox_path).messages()
