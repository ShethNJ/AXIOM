"""Executable capability composition and goal-level completion (non-economic goals).

A goal of the contract (diagnose / chase / select a quote / monitor / coordinate windows) is executed as a small DAG
of **capability contracts**. Each contract names the specialist that serves it (resolved through the typed
`cpath.v6.specialists.Registry`, which validates inputs, outputs, permissions and preconditions on every call), its
dependencies, side effects, evidence requirement, permissions, measured cost / latency (from the registry's call
log; `unknown` until measured), its completion condition and its failure behaviour. Independent read-only steps of
the same level run in parallel; a transient failure is retried a bounded number of times; a refusal (permission,
precondition, schema) is never retried and is escalated as a typed goal state.

The **goal status is evaluated against the results, never against the attempt**:

* ``completed``            the goal's completion predicate holds on the specialist outputs (with the evidence)
* ``monitoring``           a monitor is armed (a monitor goal never "completes" while its horizon is open)
* ``awaiting_clarification`` the objective is missing a term the goal needs (e.g. the monitor trigger)
* ``awaiting_approval``    a consequential effect (sending chase messages) waits for a human approval
* ``awaiting_evidence``    an external input does not exist yet (e.g. no supplier quotation on file)
* ``blocked``              a specialist refused or needs human review
* ``failed``               a specialist kept failing after its retries

Chase drafting and delivery are runtime capabilities (the registry's analyzer refuses chase sub-jobs outside the
authorized runtime); they are declared with the same contract fields and executed here by trusted code. Delivery is
SIMULATED: the conductor writes to the mission outbox only after a human-signed approval.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Literal, Optional

from pydantic import BaseModel

from cpath.schemas import ProjectState
from cpath.v6.interfaces import Authority, Estimate

GoalState = Literal["pending", "running", "completed", "monitoring", "awaiting_clarification", "awaiting_approval",
                    "awaiting_evidence", "blocked", "failed", "infeasible", "cancelled"]
TRANSIENT = ("specialist failed", "specialist call log unavailable")


class CapabilityContract(BaseModel):
    id: str  # step id within the goal
    capability: str
    objective: str
    specialist: str  # registry specialist name, or "runtime:<name>" for trusted runtime capabilities
    inputs: list[str] = []  # input fields the conductor supplies (the registry spec carries the full JSON schema)
    outputs: list[str] = []
    preconditions: list[str] = []  # state data needs + named predicates
    depends_on: list[str] = []
    effects: list[str] = ["none"]
    evidence_required: bool = False
    permissions: list[str] = ["read", "compute"]
    read_only: bool = True
    cost_usd: Estimate = Estimate(unit="USD/call")
    latency_ms: Estimate = Estimate(unit="ms")
    completion: str = ""
    on_failure: Literal["retry_then_escalate", "escalate", "block", "await_evidence", "clarify"] = "retry_then_escalate"
    max_retries: int = 1


def _c(**kw) -> CapabilityContract:
    return CapabilityContract(**kw)


WORKFLOWS: dict[str, list[CapabilityContract]] = {
    "diagnose_only": [
        _c(id="evidence", capability="extract_evidence", objective="dated claims with exact source spans",
           specialist="evidence", inputs=["state"], outputs=["claims"], evidence_required=True,
           completion="every claim cites a span that matches a project document"),
        _c(id="diagnose", capability="diagnose_delay", objective="late milestones, binding chain, minimum relaxation",
           specialist="diagnose", inputs=["state", "job"], outputs=["milestones", "schedule", "joint_relaxation"],
           completion="the diagnosis ran without a human-review flag and every analyzer check passed"),
    ],
    "select_quote": [
        _c(id="quotes", capability="quotations_on_file", objective="supplier quotations exist for the package",
           specialist="runtime:quotes_on_file", inputs=["state", "job"], outputs=["quotes"],
           preconditions=["state.quotes non-empty for the requested package"], on_failure="await_evidence",
           completion="at least one quotation for the package is on file"),
        _c(id="select", capability="select_quote", objective="the quotation that best meets the contract terms",
           specialist="procurement", inputs=["state", "job"], outputs=["selected", "ranking"], depends_on=["quotes"],
           preconditions=["quotes"], evidence_required=True,
           completion="a selected quotation id that exists in state.quotes, with its source"),
    ],
    "monitor": [
        _c(id="trigger", capability="monitor_trigger", objective="a measurable trigger compiled from the objective",
           specialist="runtime:compile_trigger", inputs=["objective", "clarifications"], outputs=["job"],
           on_failure="clarify", completion="the rule compiler produced a monitor job with at least one trigger"),
        _c(id="arm", capability="monitor_triggers", objective="evaluate the triggers on the current world model",
           specialist="monitor", inputs=["state", "job"], outputs=["triggers", "fired", "metrics"],
           depends_on=["trigger"], completion="the monitor is armed (state: monitoring); a fired trigger raises an "
                                              "alert and a re-plan proposal, never an autonomous action"),
    ],
    "chase": [
        _c(id="overdue", capability="find_overdue", objective="every open submittal past its due day",
           specialist="runtime:overdue_submittals", inputs=["state", "job"], outputs=["overdue"],
           completion="the overdue set is computed from the submittal log"),
        _c(id="draft", capability="draft_chases", objective="one chase message per overdue submittal",
           specialist="runtime:draft_chases", inputs=["state", "overdue"], outputs=["drafts"], depends_on=["overdue"],
           effects=["draft_message"], permissions=["read", "draft"],
           completion="a draft exists for every overdue submittal"),
        _c(id="send", capability="send_chases", objective="deliver the chases (SIMULATED outbox) after approval",
           specialist="runtime:send_chases", inputs=["drafts", "approval"], outputs=["delivered"],
           depends_on=["draft"], effects=["outbox_intent"], permissions=["read", "send_external"], read_only=False,
           on_failure="escalate", max_retries=0,
           completion="every overdue submittal has a delivered (simulated, idempotent) chase message"),
    ],
    "coordinate_windows": [
        _c(id="window_job", capability="window_terms", objective="package and date window from the objective",
           specialist="runtime:compile_window", inputs=["objective", "clarifications"], outputs=["job"],
           on_failure="clarify", completion="the rule compiler produced a window job"),
        _c(id="windows", capability="coordinate_windows", objective="delivery / install windows that fit the plan",
           specialist="logistics", inputs=["state", "job"], outputs=["windows"], depends_on=["window_job"],
           completion="the logistics analyzer returned windows without a human-review flag"),
    ],
}
NON_ECONOMIC = set(WORKFLOWS)


def describe(objective: str, registry=None) -> list[dict]:
    """The contracts of a goal with the registry's schemas, permissions and measured statistics filled in."""
    out = []
    for c in WORKFLOWS.get(objective, []):
        d = c.model_dump(mode="json")
        if registry is not None and not c.specialist.startswith("runtime:"):
            try:
                spec = registry.get(c.specialist)
                st = registry.stats(c.specialist)
                d.update(input_schema=spec.input_schema, output_schema=spec.output_schema,
                         permissions=list(spec.permissions), preconditions=list(spec.needs) + c.preconditions,
                         cost_usd=st["cost_usd"].model_dump(mode="json"),
                         latency_ms=st["latency_p50_ms"].model_dump(mode="json"),
                         success_rate=st["success_rate"].model_dump(mode="json"))
            except Exception:
                d["registry"] = "unavailable"
        out.append(d)
    return out


# --------------------------------------------------------------------------- execution

class StepRecord(BaseModel):
    id: str
    capability: str
    specialist: str
    ok: bool = False
    status: str = "pending"  # ok / failed / refused / skipped / needs_human
    error: str = ""
    attempts: int = 0
    latency_ms: int = 0
    started_at: str = ""
    finished_at: str = ""
    output: dict = {}
    output_hash: str = ""
    sources: int = 0


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def run_dag(steps: list[CapabilityContract], run: Callable[[CapabilityContract, dict], StepRecord],
            parallel: bool = True) -> dict[str, StepRecord]:
    """Dependency order; independent read-only steps of one level in parallel; bounded retries on transient errors;
    a step whose dependency did not succeed is skipped (partial completion is reported, never hidden)."""
    done: dict[str, StepRecord] = {}
    remaining = list(steps)
    while remaining:
        level = [c for c in remaining if all(d in done for d in c.depends_on)]
        if not level:  # cycle / unknown dependency: report, never loop
            for c in remaining:
                done[c.id] = StepRecord(id=c.id, capability=c.capability, specialist=c.specialist, status="skipped",
                                        error="unsatisfiable dependency")
            break
        remaining = [c for c in remaining if c not in level]
        runnable, skipped = [], []
        for c in level:
            bad = [d for d in c.depends_on if not done[d].ok]
            (skipped if bad else runnable).append((c, bad))
        for c, bad in skipped:
            done[c.id] = StepRecord(id=c.id, capability=c.capability, specialist=c.specialist, status="skipped",
                                    error=f"dependency did not succeed: {', '.join(bad)}")

        def attempt(c: CapabilityContract) -> StepRecord:
            rec = StepRecord(id=c.id, capability=c.capability, specialist=c.specialist, started_at=_now())
            for i in range(c.max_retries + 1):
                rec = run(c, {k: v for k, v in done.items()})
                rec.attempts = i + 1
                if rec.ok or not any(rec.error.startswith(t) for t in TRANSIENT):
                    break
            rec.finished_at = _now()
            return rec

        par = [c for c, _ in runnable if c.read_only]
        seq = [c for c, _ in runnable if not c.read_only]
        if parallel and len(par) > 1:
            with ThreadPoolExecutor(max_workers=min(4, len(par))) as ex:
                for c, rec in zip(par, ex.map(attempt, par)):
                    done[c.id] = rec
        else:
            for c in par:
                done[c.id] = attempt(c)
        for c in seq:
            done[c.id] = attempt(c)
    return done


class GoalOutcome(BaseModel):
    goal_id: str
    objective: str
    state: GoalState
    reason: str = ""
    evidence: list[str] = []  # what establishes the state (specialist outputs, source counts, outbox keys)
    steps: list[StepRecord] = []
    clarification: Optional[dict] = None  # {"id", "question", "options"}
    proposal: Optional[dict] = None  # consequential effect awaiting approval
    alert: Optional[dict] = None
    completion: str = ""


def _compile(text: str, state: ProjectState):
    from cpath.ir.compile import NeedsHuman, compile as rule_compile

    try:
        return rule_compile(text, state), ""
    except NeedsHuman as e:
        return None, str(e)


def run_goal(goal: Any, state: ProjectState, objective_text: str, clarifications: list[str], mission_id: str,
             outbox: list[dict], registry=None, authority: Optional[Authority] = None) -> GoalOutcome:
    """Execute one non-economic goal and evaluate its completion predicate on the results."""
    from cpath.v6.specialists import Registry

    reg = registry or Registry()
    auth = authority or Authority()
    if goal.objective not in WORKFLOWS:  # e.g. an "open" goal or a model-proposed objective with no workflow
        return GoalOutcome(goal_id=goal.id, objective=goal.objective, state="blocked",
                           reason=f"no executable workflow for objective {goal.objective!r}: needs a human",
                           completion="a registered workflow exists for the objective")
    steps = WORKFLOWS[goal.objective]
    ctx = {"authority": auth, "state": state, "mission_id": mission_id}
    text = " ".join([objective_text, *clarifications]).strip()
    job, job_reason = None, ""
    if goal.objective in ("select_quote", "diagnose_only", "chase"):
        job, job_reason = _compile(objective_text, state)
        if job is not None and job.objective != goal.objective:
            job = None  # a composite objective: the goal runs with the default job

    def run(c: CapabilityContract, done: dict[str, StepRecord]) -> StepRecord:
        nonlocal job, job_reason
        rec = StepRecord(id=c.id, capability=c.capability, specialist=c.specialist, started_at=_now())
        t0 = time.perf_counter()
        try:
            if c.specialist.startswith("runtime:"):
                rec.output = _runtime(c.specialist.split(":", 1)[1], state, job, text, done, outbox)
                if rec.output.get("needs") == "clarification":
                    rec.status, rec.error = "needs_human", rec.output.get("reason", "")
                elif rec.output.get("needs") == "evidence":
                    rec.status, rec.error = "needs_human", rec.output.get("reason", "")
                elif rec.output.get("needs") == "approval":
                    rec.status, rec.error = "awaiting_approval", "approval required"
                else:
                    rec.ok, rec.status = True, "ok"
                if c.id in ("trigger", "window_job") and rec.ok:
                    job = rec.output["_job"]
            else:
                inputs: dict = {}
                if "job" in c.inputs and job is not None:
                    inputs["job"] = job.model_dump(mode="json")
                res = reg.invoke(c.specialist, inputs, ctx)
                rec.output = res.output if isinstance(res.output, dict) else {}
                rec.output_hash, rec.sources = res.output_hash, len(res.sources)
                rec.ok = bool(res.ok)
                rec.error = res.error
                rec.status = ("ok" if res.ok else "failed" if any(res.error.startswith(t) for t in TRANSIENT)
                              else "refused" if res.error and not rec.output else "needs_human")
        except Exception as e:  # trusted runtime code failed: transient by contract
            rec.ok, rec.status, rec.error = False, "failed", f"specialist failed ({type(e).__name__}: {e})"
        rec.latency_ms = int((time.perf_counter() - t0) * 1000)
        rec.finished_at = _now()
        return rec

    recs = run_dag(steps, run)
    out = GoalOutcome(goal_id=goal.id, objective=goal.objective, state="running", steps=list(recs.values()),
                      completion=steps[-1].completion)
    return _evaluate(goal.objective, out, recs, state, outbox)


def _runtime(name: str, state: ProjectState, job, text: str, done: dict, outbox: list[dict]) -> dict:
    from cpath.engine import voi

    if name == "compile_trigger":
        j, why = _compile(text, state)
        if j is None or j.objective != "monitor":
            return {"needs": "clarification", "reason": why or "the objective names no monitor trigger"}
        return {"_job": j, "job": j.model_dump(mode="json")}
    if name == "compile_window":
        j, why = _compile(text, state)
        if j is None or j.objective != "coordinate_windows":
            return {"needs": "clarification", "reason": why or "the objective names no package and date window"}
        return {"_job": j, "job": j.model_dump(mode="json")}
    if name == "quotes_on_file":
        pk = []
        for c in (job.constraints if job is not None else []):
            pk += list(getattr(c, "packages", None) or [])
        quotes = [q for q in (state.quotes or []) if not pk or getattr(q, "package", None) in pk]
        if not quotes:
            return {"needs": "evidence", "reason": f"no supplier quotations on file for {', '.join(pk) or 'the package'}:"
                                                   " request quotations from vendors and ingest them"}
        return {"quotes": [q.id for q in quotes]}
    if name == "overdue_submittals":
        od = voi.overdue_submittals(state, 0, state.today)
        return {"overdue": [{"id": s.id, "vendor": s.vendor, "due_day": s.due_day, "days_late": state.today - s.due_day}
                            for s in od], "today": state.today}
    if name == "draft_chases":
        from cpath.runtime.jobs import _draft

        by_id = {s.id: s for s in state.submittals}
        drafts = []
        for row in done["overdue"].output.get("overdue", []):
            d = _draft(state, "v6-chase", by_id[row["id"]], {"messages": []}, int(row["days_late"]))
            drafts.append({k: d[k] for k in ("action_id", "submittal_id", "vendor", "to", "subject", "body",
                                             "days_late", "key")})
        return {"drafts": drafts}
    if name == "send_chases":
        delivered = {e.get("submittal_id") for o in outbox if o.get("status") == "delivered"
                     for e in o.get("effects", []) if e.get("kind") == "send_message" and e.get("submittal_id")}
        drafts = done["draft"].output.get("drafts", [])
        missing = [d for d in drafts if d["submittal_id"] not in delivered]
        if missing:
            return {"needs": "approval", "drafts": missing, "delivered": sorted(delivered)}
        return {"delivered": sorted(delivered)}
    raise ValueError(f"unknown runtime capability {name}")


def _evaluate(objective: str, out: GoalOutcome, recs: dict[str, StepRecord], state: ProjectState,
              outbox: list[dict]) -> GoalOutcome:
    def first_bad():
        return next((r for r in recs.values() if not r.ok), None)

    bad = first_bad()
    if objective == "diagnose_only":
        d = recs["diagnose"]
        checks = d.output.get("checks", []) if d.output else []
        if d.ok and all(c.get("passed", True) for c in checks):
            ms = (d.output.get("result") or {}).get("milestones", [])
            out.state = "completed"
            out.evidence = [f"diagnose: {len(ms)} milestone(s) analyzed, {len(checks)} checks passed"] + (
                [f"evidence: {recs['evidence'].sources} cited spans"] if recs["evidence"].ok else
                [f"evidence step: {recs['evidence'].error or recs['evidence'].status} (partial)"])
        else:
            out.state, out.reason = ("failed" if d.status == "failed" else "blocked"), d.error or "diagnosis needs review"
        return out
    if objective == "select_quote":
        if not recs["quotes"].ok:
            r = recs["quotes"]
            out.state = "failed" if r.status == "failed" else "awaiting_evidence"
            out.reason = r.error
            return out
        s = recs["select"]
        res = s.output.get("result") or {}
        sel = res.get("selected") or res.get("quote_id") or (res.get("best") or {}).get("id")
        ids = {q.id for q in state.quotes or []}
        sel_id = sel.get("id") if isinstance(sel, dict) else sel
        if s.ok and sel_id in ids:
            out.state, out.evidence = "completed", [f"selected quotation {sel_id} ({s.sources} sources)"]
        else:
            out.state, out.reason = "blocked", s.error or "the procurement analyzer selected no quotation on file"
        return out
    if objective == "monitor":
        t = recs["trigger"]
        if not t.ok:
            if t.status == "failed":
                out.state, out.reason = "failed", t.error
                return out
            out.state, out.reason = "awaiting_clarification", t.error
            out.clarification = {"id": "A-monitor-trigger", "question": "What should trigger an alert for this monitor?",
                                 "options": ["float of the milestone goes negative",
                                             "P(on time) drops below 80%",
                                             "the cost to recover exceeds $20k"]}
            return out
        a = recs["arm"]
        res = a.output.get("result") or {}
        if res.get("triggers") is not None:
            out.state = "monitoring"
            out.evidence = [f"{len(res['triggers'])} trigger(s) armed: " + "; ".join(
                x.get("detail", "") for x in res["triggers"])]
            if res.get("fired"):
                out.alert = {"fired": True, "triggers": [x for x in res["triggers"] if x.get("status") == "fired"],
                             "replan": res.get("replan"), "note": "an alert, not an action: re-planning needs approval"}
                out.reason = a.error or "trigger fired"
        else:
            out.state, out.reason = ("failed" if a.status == "failed" else "blocked"), a.error or "monitor not armed"
        return out
    if objective == "chase":
        if not recs["overdue"].ok or not recs["draft"].ok:
            r = recs["overdue"] if not recs["overdue"].ok else recs["draft"]
            out.state, out.reason = ("failed" if r.status == "failed" else "blocked"), r.error
            return out
        overdue = recs["overdue"].output.get("overdue", [])
        if not overdue:
            out.state, out.evidence = "completed", ["no open submittal is past its due day: nothing to chase"]
            return out
        s = recs["send"]
        if s.ok:
            out.state = "completed"
            out.evidence = [f"{len(overdue)} overdue submittal(s); every one has a delivered SIMULATED chase "
                            f"message in the outbox: {', '.join(r['id'] for r in overdue)}"]
        elif s.status == "awaiting_approval":
            out.state, out.reason = "awaiting_approval", (
                f"{len(s.output.get('drafts', []))} chase message(s) drafted; sending is an external action "
                f"and needs a human approval")
            out.proposal = {"kind": "send_chases", "drafts": s.output.get("drafts", []),
                            "already_delivered": s.output.get("delivered", [])}
        else:
            out.state, out.reason = "failed", s.error
        return out
    if objective == "coordinate_windows":
        t = recs["window_job"]
        if not t.ok:
            out.state, out.reason = ("failed", t.error) if t.status == "failed" else ("awaiting_clarification", t.error)
            if out.state == "awaiting_clarification":
                out.clarification = {"id": "A-window", "question": "Which package and which date window?",
                                     "options": []}
            return out
        w = recs["windows"]
        if w.ok:
            out.state, out.evidence = "completed", ["logistics windows computed"]
        else:
            out.state, out.reason = ("failed" if w.status == "failed" else "blocked"), w.error
        return out
    out.state, out.reason = "blocked", (bad.error if bad else f"no workflow for {objective}")
    return out


STATE_PRIORITY = ("cancelled", "infeasible", "failed", "awaiting_clarification", "awaiting_approval", "blocked",
                  "awaiting_evidence", "running", "pending", "monitoring", "completed")


def aggregate(states: list[str]) -> str:
    """Mission state from goal states: completed only when every goal is completed."""
    if not states:
        return "running"
    for s in STATE_PRIORITY:
        if s in states:
            return s
    return "running"
