"""Mission conductor (A): the persistent, resumable loop behind `cpath.v6.service`.

One `step()` = one loop iteration: observe (queued events) -> interpret (only when the contract changed) -> plan
(engines) -> select (meta-controller) -> verify -> request approval | execute -> monitor -> replan. Every phase is
appended to the trace with its actor (llm / deterministic / human / environment). State is persisted atomically to
`var/missions/<id>/mission.json` after every call, so a restart (process crash, or the `restart` event) resumes from
disk: the world model is rebuilt from its document log and checked against a full recompute.

Execution is **simulated** (no supplier is contacted, nothing is bought): an approved action is written to the
mission's simulated outbox with an idempotency key; re-delivery of the same key is a no-op. Consequential actions
(buy, reserve, ask a supplier) need a human approval bound to (plan hash, evidence hash, contract hash) with an expiry;
a document that changes the evidence under a decision invalidates its approval. `approve` and `clarify` take a
`human` produced by the API's human-session check (worker E); agent identities are refused here as a second line.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel

from cpath.schemas import ModelUsage, ProjectState
from cpath.v6 import meta
from cpath.v6.interfaces import (STATE_OF_STATUS, ActionCertificate, CandidateAction, DecisionRecord, Estimate,
                                 GoalContract, MissionView, TraceStep, canonical_hash)
from cpath.v6.world import World

REPO = Path(__file__).resolve().parents[2]
APPROVAL_LATENCY_DAYS = 1
MAX_OBJECTIVE_CHARS = 4000
EVENT_KINDS = ("document_ingested", "supplier_delay", "option_expired", "tool_failed", "restart", "day_advanced",
               "question_answered")
_AGENT_IDS = re.compile(r"^(agent|mcp|llm|bot|claude|gpt|gemini|codex|system)\b", re.I)
_LOCK = threading.RLock()
_WORLDS: dict[str, World] = {}


def missions_dir() -> Path:
    return Path(os.environ.get("CPATH_V6_MISSIONS", REPO / "var" / "missions"))


class Mission(BaseModel):
    id: str
    objective: str
    project_path: str = ""
    created_at: str = ""
    day: int = 0
    status: str = "interpreting"
    reason: str = ""
    contract: GoalContract
    interp_info: dict = {}
    world: dict = {}
    trace: list[TraceStep] = []
    decisions: list[DecisionRecord] = []
    pending: Optional[meta.Pending] = None
    committed: list[str] = []
    reserved: dict[str, int] = {}  # lever id -> reservation day
    spent_usd: float = 0.0
    asked: list[str] = []
    answers: list[list] = []  # [[question_id, answer index]]
    awaiting: list[str] = []  # question ids sent and not yet answered
    expired_levers: list[str] = []
    failed_tools: dict[str, int] = {}
    inbox: list[dict] = []
    outbox: list[dict] = []
    certificates: list[ActionCertificate] = []
    bound_approvals: dict[str, dict] = {}  # approval id -> runtime.approvals.BoundApproval (human-signed)
    invalidated: list[str] = []
    executed: list[str] = []
    model_budget_usd: float = 0.0
    model_spent_usd: float = 0.0
    interpreter_model: str = ""
    plan_version: int = 0
    seq: int = 0
    restarts: int = 0
    needs_reinterpret: bool = False
    modes: list[str] = []  # model reply modes used (live / cache / replay / scripted)
    evaluation: dict = {}  # evaluation harness context (track, authority, limits); {} for product missions
    goal_status: dict[str, dict] = {}  # goal id -> {state, reason, evidence, steps, ...} (evaluated on results)
    reliability: dict = {}  # last chance-constraint enforcement (plan, validation bound, relaxations)
    infeasibility: dict = {}  # set when the contract cannot be met: why and the minimal relaxations
    cancelled_by: str = ""
    semantic: list[dict] = []  # model readings of ingested documents: proposed / agreeing / disagreeing claims
    c7: dict = {}  # C7 bridge state (cpath.v6.c7bridge) when evaluation track == "c7"


# --------------------------------------------------------------------------- persistence

def _path(mid: str) -> Path:
    if not re.fullmatch(r"M-[0-9a-f]{12}", mid):
        raise KeyError(f"invalid mission id {mid!r}")
    return missions_dir() / mid / "mission.json"


def _save(m: Mission, world: World) -> None:
    m.world = world.to_dict()
    p = _path(m.id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(m.model_dump_json(), encoding="utf-8")
    os.replace(tmp, p)


def _base_state(m: Mission) -> ProjectState:
    from cpath.project import load_project

    return load_project(m.project_path) if m.project_path else load_project()


def _load(mid: str) -> tuple[Mission, World]:
    p = _path(mid)
    if not p.exists():
        raise KeyError(f"unknown mission {mid}")
    m = Mission.model_validate_json(p.read_text(encoding="utf-8"))
    w = _WORLDS.get(mid)
    if w is None or w.version != int(m.world.get("version", 0)):
        w = World.from_dict(m.world, _base_state(m))
        _WORLDS[mid] = w
    return m, w


def _trace(m: Mission, phase: str, actor: str, summary: str, detail: Optional[dict] = None, decision_id: str = "",
           usage: Optional[list[ModelUsage]] = None, latency_ms: int = 0) -> None:
    m.seq += 1
    m.trace.append(TraceStep(seq=m.seq, day=m.day, phase=phase, actor=actor, summary=summary,  # type: ignore[arg-type]
                             detail=detail or {}, decision_id=decision_id, usage=usage or [], latency_ms=latency_ms,
                             ts=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))


# --------------------------------------------------------------------------- views

def _mode(m: Mission) -> str:
    if "live" in m.modes:
        return "live"
    if "cache" in m.modes:
        return "cache"
    if "replay" in m.modes:
        return "replay"
    return "deterministic"


def _view(m: Mission, w: World) -> MissionView:
    pend = [a for a in w.approvals.values() if a.status in ("requested", "granted")]
    last = m.decisions[-1] if m.decisions else None
    nxt = [c for c in (last.candidates if last else []) if c.admissible]
    return MissionView(mission_id=m.id, status=m.status, mode=_mode(m), day=m.day, contract=m.contract,  # type: ignore
                       world_version=w.version, trace=m.trace, pending_approvals=pend, next_actions=nxt,
                       last_decision=last, certificates=m.certificates,
                       spend={"model_usd": round(m.model_spent_usd, 4), "model_budget_usd": m.model_budget_usd,
                              "modeled_project_usd": round(m.spent_usd, 2), "project_spend_label": "modeled",
                              "execution": "simulated"},
                       reason=m.reason, state=STATE_OF_STATUS.get(m.status, "running"), goals=_goal_views(m),
                       contract_enforcement=_enforcement(m), infeasibility=m.infeasibility)


ECONOMIC = ("min_expected_loss", "min_cost", "max_p_on_time")


def _goal_state(m: Mission, g: Any) -> str:
    st = m.goal_status.get(g.id, {}).get("state")
    if st:
        return st
    if g.objective in ECONOMIC:  # economic goals follow the decision loop until a completion predicate holds
        return {"done": "running"}.get(m.status, STATE_OF_STATUS.get(m.status, "running").replace(
            "awaiting_external_evidence", "awaiting_evidence"))
    return "pending"


def _goal_views(m: Mission) -> list[dict]:
    out = []
    for g in m.contract.goals:
        st = dict(m.goal_status.get(g.id, {}))
        st.pop("seen", None)
        out.append({"goal_id": g.id, "objective": g.objective, "description": g.description,
                    "capabilities": list(g.required_capabilities), **st, "state": _goal_state(m, g)})
    return out


def _enforcement(m: Mission) -> dict:
    """Each contract term and how the loop enforces it. Terms with no enforcing engine say so."""
    rows = []
    for t in m.contract.terms:
        how, status = "", "enforced"
        if t.kind == "deadline":
            how = (f"required day {t.params.get('day')} drives the STN diagnosis, the expectimax loss and the chance "
                   f"constraint")
        elif t.kind == "reliability":
            r = m.reliability
            how = (f"chance constraint P(on time) >= {float(t.params.get('p', 0)):.0%}: only a plan whose one-sided "
                   f"validated lower bound meets the target is admissible")
            if r:
                status = {"accepted": "satisfied by the validated plan", "unreachable": "infeasible",
                          "not_validated": "infeasible (no candidate passed validation)"}.get(r.get("status"), r.get(
                              "status", ""))
        elif t.kind == "budget":
            how = (f"hard cap {float(t.params.get('usd', 0)):,.0f} USD: candidates above the remaining budget are "
                   f"inadmissible; modeled spend so far {m.spent_usd:,.0f} USD")
        elif t.kind == "authority":
            how = ("every consequential action needs a human-signed approval regardless of amount; threshold "
                   f"{t.params.get('approval_above_usd')} recorded")
        elif t.kind == "scope":
            how = "the milestone / entities the plan and the specialists are restricted to"
        elif t.kind == "delay_cost":
            how = "USD per day late in the expected-loss objective"
        else:
            how, status = f"no engine enforces '{t.kind}' terms yet: reported, not enforced", "not enforced"
        rows.append({"term_id": t.id, "kind": t.kind, "params": t.params, "source": t.source, "how": how,
                     "status": status})
    return {"terms": rows, "reliability": {k: v for k, v in m.reliability.items() if k != "key"}}


# --------------------------------------------------------------------------- planning state

def planning_state(m: Mission, w: World) -> ProjectState:
    """World -> ProjectState, plus mission facts: answers (Bayes), reservations, expired options, asked questions."""
    from cpath.engine import belief

    s = w.to_project_state()
    if m.answers:
        s = belief.posterior_state(s, [(q, int(i)) for q, i in m.answers])
    for lv in s.levers:
        if lv.id in m.reserved and lv.reservation is not None:
            lv.valid_until_day = max(lv.valid_until_day or 0, m.reserved[lv.id] + lv.reservation.hold_days)
            lv.reservation = None  # paid (sunk); cannot be reserved twice
    s.levers = [lv for lv in s.levers if lv.id not in set(m.expired_levers)]
    s.questions = [q for q in s.questions if q.id not in set(m.asked)]
    s.today = m.day
    return s


def _contract_params(m: Mission) -> dict:
    c = m.contract
    out: dict[str, Any] = {"milestone": None, "required_day": None, "delay": None, "budget": None,
                           "reliability": None, "scope_entities": [], "approval_above_usd": None}
    for t in c.terms:
        if t.kind == "reliability":
            out["reliability"] = float(t.params["p"])
        elif t.kind == "scope" and t.params.get("entities"):
            out["scope_entities"] = sorted(set(out["scope_entities"]) | set(t.params["entities"]))
        elif t.kind == "authority" and t.params.get("approval_above_usd") is not None:
            out["approval_above_usd"] = float(t.params["approval_above_usd"])
        if t.params.get("milestone") and out["milestone"] is None:
            out["milestone"] = t.params["milestone"]
        if t.kind == "deadline":
            out["required_day"] = int(t.params["day"])
        elif t.kind == "delay_cost":
            src = {"user": "prior", "evidence": "prior"}.get(t.source, "prior")
            out["delay"] = Estimate(value=float(t.params["usd_per_day"]), unit="USD/day", source=src,  # type: ignore
                                    note=f"from the goal contract ({t.source})")
        elif t.kind == "budget":
            out["budget"] = float(t.params["usd"])
    return out


def _ancestors(s: ProjectState, act: str) -> set[str]:
    preds: dict[str, list[str]] = {}
    for p in s.precedences:
        preds.setdefault(p.after, []).append(p.before)
    out, stack = set(), [act]
    while stack:
        a = stack.pop()
        if a in out:
            continue
        out.add(a)
        stack += preds.get(a, [])
    return out


# --------------------------------------------------------------------------- public API

def create_mission(objective: str, project_path: str = "", model_budget_usd: float = 0.0,
                   interpreter_model: str = "", requester=None, *,
                   evaluation_context: Optional[dict] = None) -> MissionView:
    objective = (objective or "").strip()
    if not objective:
        raise ValueError("empty objective")
    if len(objective) > MAX_OBJECTIVE_CHARS:
        raise ValueError(f"objective longer than {MAX_OBJECTIVE_CHARS} characters")
    if model_budget_usd < 0:
        raise ValueError("negative model budget")
    from cpath.project import load_project

    state = load_project(project_path) if project_path else load_project()
    w = World(state)
    mid = "M-" + uuid.uuid4().hex[:12]
    with _LOCK:
        m = Mission(id=mid, objective=objective, project_path=project_path,
                    created_at=time.strftime("%Y-%m-%dT%H:%M:%S"), day=int(state.today or 0),
                    contract=GoalContract(id="pending", objective_text=objective),
                    model_budget_usd=float(model_budget_usd), interpreter_model=interpreter_model)
        _trace(m, "observe", "environment", f"mission created on project {state.project_id} (day {m.day}); "
                                            f"{len(state.documents)} documents, {len(w.nodes('claim'))} claims",
               {"world_version": w.version})
        _interpret(m, w, requester)
        if evaluation_context:
            m.evaluation = json.loads(json.dumps(evaluation_context, default=str))
            if evaluation_context.get("track") == "c7":
                from cpath.v6 import c7bridge

                raw = json.loads(Path(project_path).read_text(encoding="utf-8")) if project_path else {}
                m.c7 = c7bridge.new_state(state.project_id, objective, raw, evaluation_context["authority"])
                m.status, m.reason = "executing", "C7 evaluation mission (simulated environment)"
                _trace(m, "plan", "deterministic", "C7 bridge ready: required effects from the contract and the "
                                                   "delegated scope; P(delayed release) "
                                                   f"{m.c7['p_delay']:.2f} (cited), signal day {m.c7['reveal_day']}")
        _WORLDS[mid] = w
        _save(m, w)
        return _view(m, w)


def _interpret(m: Mission, w: World, requester=None) -> None:
    from cpath.v6.interpret import interpret

    t0 = time.perf_counter()
    budget_left = max(0.0, m.model_budget_usd - m.model_spent_usd)
    c, info = interpret(m.objective, w.to_project_state(), w, model=m.interpreter_model, budget_usd=budget_left,
                        requester=requester, authorized_model_budget_usd=m.model_budget_usd)
    # keep human answers across re-interpretation
    if m.contract.ambiguities:
        answered = {a.id: a for a in m.contract.ambiguities if a.resolution}
        c = c.model_copy(update={"ambiguities": [answered.get(a.id, a) for a in c.ambiguities]})
        from cpath.v6.contracts import validate

        c = validate(c, w.to_project_state(), w, authorized_model_budget_usd=m.model_budget_usd)
    usage = [ModelUsage.model_validate(info["usage"])] if info.get("usage") else []
    for u in usage:
        m.model_spent_usd += float(u.cost_usd or 0.0)
    if info.get("mode") in ("live", "cache", "replay", "scripted") and info.get("ok"):
        m.modes.append(info["mode"])
    m.contract = c
    m.interp_info = {k: v for k, v in info.items() if k != "usage"}
    actor = "llm" if info.get("ok") else "deterministic"
    errors = [i.message for i in c.validation if i.severity == "error"]
    _trace(m, "interpret", actor,
           f"contract {c.status}: {c.summary} ({len(c.terms)} terms, {len(c.goals)} goals, "
           f"{sum(1 for a in c.ambiguities if not a.resolution)} open questions; interpreter {c.interpreter})",
           {"contract_hash": c.content_hash() if hasattr(c, "content_hash") else canonical_hash(c),
            "llm": m.interp_info, "errors": errors}, usage=usage,
           latency_ms=int((time.perf_counter() - t0) * 1000))
    if c.status == "rejected":
        m.status, m.reason = "needs_human", "the goal contract failed validation: " + "; ".join(errors[:3])
    elif c.status == "needs_clarification":
        m.status = "needs_clarification"
        m.reason = "; ".join(a.question for a in c.ambiguities if a.consequential and not a.resolution)
    else:
        m.status, m.reason = "planning", ""
        _compose(m)
    m.needs_reinterpret = False


def compose_capabilities(contract: GoalContract, model_budget_usd: float = 0.0) -> dict:
    """Capability composition: each goal's required capabilities resolved against the specialist registry (D) by
    capability name, preferring deterministic specialists and admitting model specialists only with a model budget.
    -> {"goals": [{"goal", "objective", "steps": [{"capability", "specialist", "kind"}], "unresolved": [...]}]}"""
    try:
        from cpath.v6.specialists import Registry

        reg = Registry()
    except Exception as e:  # registry unavailable: the deterministic routes still run
        return {"error": f"specialist registry unavailable: {type(e).__name__}", "goals": []}
    out = []
    for g in contract.goals:
        steps, missing = [], []
        for cap in g.required_capabilities:
            specs = [x for x in reg.find(cap) if x.kind == "deterministic" or (x.kind == "llm" and model_budget_usd > 0)]
            specs.sort(key=lambda x: (x.kind != "deterministic", x.consequential, x.name))
            if specs:
                steps.append({"capability": cap, "specialist": specs[0].name, "kind": specs[0].kind,
                              "alternatives": [x.name for x in specs[1:4]]})
            else:
                missing.append(cap)
        out.append({"goal": g.id, "objective": g.objective, "depends_on": g.depends_on, "steps": steps,
                    "unresolved": missing})
    return {"goals": out}


def _compose(m: Mission) -> None:
    dag = compose_capabilities(m.contract, m.model_budget_usd)
    parts = []
    for g in dag.get("goals", []):
        chain = " -> ".join(f"{x['capability']}:{x['specialist']}" for x in g["steps"]) or "deterministic route"
        miss = f" (unresolved: {', '.join(g['unresolved'])})" if g["unresolved"] else ""
        parts.append(f"{g['goal']} {chain}{miss}")
    _trace(m, "plan", "deterministic", "capability composition: " + ("; ".join(parts) or dag.get("error", "none")),
           {"plan_dag": dag})


def list_missions() -> list[MissionView]:
    out = []
    d = missions_dir()
    if not d.exists():
        return out
    for p in sorted(d.glob("M-*/mission.json")):
        try:
            m, w = _load(p.parent.name)
            out.append(_view(m, w))
        except Exception:
            continue
    return out


def get_view(mission_id: str) -> MissionView:
    with _LOCK:
        m, w = _load(mission_id)
        return _view(m, w)


def inject_event(mission_id: str, kind: str, payload: dict) -> MissionView:
    if kind not in EVENT_KINDS and kind != "evaluation_observation":
        raise ValueError(f"unknown event kind {kind!r}; one of {EVENT_KINDS}")
    if not isinstance(payload, dict) or len(json.dumps(payload, default=str)) > 250_000:
        raise ValueError("payload must be a JSON object under 250 kB")
    with _LOCK:
        m, w = _load(mission_id)
        if kind == "evaluation_observation" and not m.evaluation:
            raise ValueError("evaluation observations are accepted only by evaluation missions")
        m.inbox.append({"kind": kind, "payload": payload})
        _trace(m, "observe", "environment", f"event queued: {kind}", {"payload_keys": sorted(payload)})
        if kind == "restart":
            _WORLDS.pop(mission_id, None)  # drop in-memory state; the next load rebuilds from disk
        _save(m, w)
        return _view(m, w)


def clarify(mission_id: str, ambiguity_id: str, answer: str, human: str) -> MissionView:
    _check_human(human, mission_id)
    answer = (answer or "").strip()
    if not answer or len(answer) > 500:
        raise ValueError("answer must be 1-500 characters")
    with _LOCK:
        m, w = _load(mission_id)
        amb = next((a for a in m.contract.ambiguities if a.id == ambiguity_id), None)
        if amb is None:
            raise KeyError(f"unknown ambiguity {ambiguity_id}")
        amb.resolution, amb.resolved_by = answer, human
        _trace(m, "interpret", "human", f"{human} answered {ambiguity_id}: {answer}")
        from cpath.v6.contracts import validate

        m.contract = validate(m.contract, w.to_project_state(), w, authorized_model_budget_usd=m.model_budget_usd)
        errors = [i.message for i in m.contract.validation if i.severity == "error"]
        if m.contract.status == "validated":
            m.status, m.reason = "planning", ""
        elif m.contract.status == "rejected":
            m.status, m.reason = "needs_human", "; ".join(errors[:3])
        _trace(m, "interpret", "deterministic", f"contract re-validated: {m.contract.status}",
               {"errors": errors, "contract_hash": m.contract.content_hash()})
        _save(m, w)
        return _view(m, w)


def _check_human(human: str, mission_id: str, approval_id: Optional[str] = None) -> str:
    """Approvals and clarifications are accepted only inside a verified human channel opened by the authenticated
    HTTP session / human token or the interactive CLI (cpath.runtime.human). No agent tool opens one. -> channel"""
    if not human or not isinstance(human, str) or _AGENT_IDS.match(human.strip()):
        raise PermissionError("approvals and clarifications come only from an authenticated human session")
    from cpath.runtime import human as human_channel

    return human_channel.require_mission_human(human, mission_id, approval_id=approval_id)


def _binding(m: Mission, w: World, ap: Any) -> Any:
    """The exact scope a human signs (runtime.approvals.ApprovalBinding): this mission, this decision's plan hash,
    the evidence fingerprint under it, the contract, and the expiry. Plan identity is the plan hash."""
    from cpath.runtime.approvals import ApprovalBinding

    return ApprovalBinding(mission_id=m.id, action_id=ap.decision_id, action_payload_hash=ap.plan_hash,
                           plan_version=0, plan_hash=ap.plan_hash, evidence_hash=w.evidence_hash(ap.decision_id),
                           contract_hash=m.contract.content_hash(),
                           expires_day=ap.expires_day if ap.expires_day is not None else 10 ** 6)


def approve(mission_id: str, approval_id: str, human: str, plan_hash_prefix: str) -> MissionView:
    channel = _check_human(human, mission_id, approval_id)
    if not plan_hash_prefix or len(plan_hash_prefix) < 8:
        raise ValueError("give at least 8 characters of the plan hash being approved")
    with _LOCK:
        m, w = _load(mission_id)
        if m.status == "cancelled":
            raise PermissionError("the mission was cancelled")
        ap = w.approvals.get(approval_id)
        if ap is None:
            raise KeyError(f"unknown approval {approval_id}")
        if not ap.plan_hash.startswith(plan_hash_prefix):
            raise PermissionError("plan hash mismatch: the plan changed since it was shown")
        if ap.status != "requested":
            raise PermissionError(f"approval is {ap.status}")
        if not w.decision_valid(ap.decision_id) or ap.evidence_hash != w.evidence_hash(ap.decision_id):
            ap.status = "invalidated"
            _save(m, w)
            raise PermissionError("the evidence under this decision changed; the plan must be re-derived")
        if ap.expires_day is not None and m.day > ap.expires_day:
            ap.status = "expired"
            _save(m, w)
            raise PermissionError("approval request expired")
        from cpath.runtime import human as human_channel

        bound = human_channel.sign_bound_approval(_binding(m, w, ap), approval_id, human, m.day)
        m.bound_approvals[approval_id] = bound.model_dump(mode="json")
        ap.status, ap.approved_by, ap.day = "granted", human, m.day
        if m.pending and m.pending.approval_id == approval_id:
            m.pending.approval_status, m.pending.approval_usable = "granted", True
        _trace(m, "request_approval", "human", f"{human} approved {approval_id} (plan {ap.plan_hash[:12]}) via "
               f"the {channel} channel", {"channel": channel}, decision_id=ap.decision_id)
        m.status = "executing"
        _save(m, w)
        return _view(m, w)


def world_graph(mission_id: str) -> dict:
    with _LOCK:
        _, w = _load(mission_id)
        return w.graph()


def decision_view(mission_id: str) -> Optional[dict]:
    with _LOCK:
        m, _ = _load(mission_id)
        if not m.decisions:
            return None
        d = m.decisions[-1].model_dump(mode="json")
        d["scores"] = {c.id: (meta._score(c) if c.expected_loss_usd and c.expected_loss_usd.value is not None
                              else None) for c in m.decisions[-1].candidates}
        return d


def run_until_blocked(mission_id: str, max_steps: int = 50) -> MissionView:
    max_steps = max(1, min(int(max_steps), 200))
    v = get_view(mission_id)
    for _ in range(max_steps):
        before = (v.status, len(v.trace))
        v = step(mission_id)
        if v.status in ("done", "failed", "needs_human", "needs_clarification", "waiting_approval", "waiting_event",
                        "waiting_evidence", "infeasible", "cancelled"):
            break
        if (v.status, len(v.trace)) == before:
            break
    return v


# --------------------------------------------------------------------------- the loop

def step(mission_id: str) -> MissionView:
    with _LOCK:
        m, w = _load(mission_id)
        try:
            _step(m, w)
        except Exception as e:  # a step never corrupts the mission: record and stop for a human
            _trace(m, "monitor", "deterministic", f"step failed: {type(e).__name__}: {e}")
            m.status, m.reason = "needs_human", f"internal error: {type(e).__name__}: {e}"
        _save(m, w)
        return _view(m, w)


def _step(m: Mission, w: World) -> None:
    if m.c7:
        _step_c7(m, w)
        return
    if m.status == "cancelled":
        return
    _observe(m, w)
    if m.status in ("done", "failed", "infeasible"):
        return
    if m.needs_reinterpret:
        _interpret(m, w)
    if m.contract.status != "validated":
        if m.contract.status == "needs_clarification":
            m.status = "needs_clarification"
        return
    if m.status == "needs_human" and not m.invalidated:
        return
    cp = _contract_params(m)
    econ_goals = [g for g in m.contract.goals if g.objective in ECONOMIC]
    work_goals = [g for g in m.contract.goals if g.objective not in ECONOMIC]
    needs_econ = bool(econ_goals)
    s = planning_state(m, w)
    # plan
    if m.failed_tools.get("planner", 0) > 0:
        m.failed_tools["planner"] -= 1
        _trace(m, "plan", "environment", "planner tool failed (injected); retrying on the next step",
               {"retries_left": m.failed_tools["planner"]})
        m.status = "planning"
        return
    if work_goals:
        agg = _run_workflows(m, w, s, cp, work_goals)
        if agg not in ("completed", "monitoring") or not econ_goals:
            _settle(m, agg if econ_goals else None)
            return
    rel_plan = None
    if cp["reliability"] is not None and econ_goals:
        rel = _enforce_reliability(m, s, cp)
        if rel.get("status") != "accepted":
            if m.status != "infeasible":
                _trace(m, "plan", "deterministic", "contract infeasible: " + rel.get("reason", ""),
                       {"reliability": {k: v for k, v in rel.items() if k != "key"}})
            m.status, m.reason = "infeasible", rel.get("reason", "")
            m.infeasibility = {k: v for k, v in rel.items() if k != "key"}
            return
        m.infeasibility = {}
        rel_plan = rel["plan"]
    inp = meta.MetaInput(
        mission_id=m.id, day=m.day, world_version=w.version, contract_hash=m.contract.content_hash(),
        milestone=cp["milestone"], required_day=cp["required_day"],
        delay_cost_usd_per_day=cp["delay"] or Estimate(unit="USD/day"), budget_usd=cp["budget"],
        spent_usd=m.spent_usd, committed=list(m.committed),
        open_ambiguities=[a for a in m.contract.ambiguities if not a.resolution],
        invalidated_decisions=list(m.invalidated), pending=m.pending, executed_kinds=list(m.executed),
        needs_economics=needs_econ, approval_latency_days=APPROVAL_LATENCY_DAYS,
        llm_available=bool(m.interpreter_model) and m.model_budget_usd > 0 and not m.interp_info.get("ok"),
        llm_used=bool(m.interp_info.get("ok")), model_budget_left_usd=max(0.0, m.model_budget_usd - m.model_spent_usd),
        p_misinterpretation=_measured_misreading(m), reliability_target=cp["reliability"], reliable_plan=rel_plan)
    econ = meta.plan_economics(s, inp) if needs_econ else {"ok": False, "reason": "no economic goal"}
    if rel_plan is not None:
        remaining = [i for i in rel_plan["lever_ids"] if i not in m.committed]
        inp = inp.model_copy(update={"completion_met": not remaining and m.pending is None and not m.invalidated})
    if econ.get("ok"):
        now = econ["now"]["decision"]
        if rel_plan is None:
            settled = (bool(m.executed) and not m.awaiting and now["choice"] == "act now"
                       and set(now.get("lever_ids_now") or []) <= set(m.committed))
            inp = inp.model_copy(update={"completion_met": settled and m.pending is None})
        _trace(m, "plan", "deterministic",
               f"expectimax ({econ['now']['belief'].get('method')}, {econ['now']['belief'].get('scenarios')} "
               f"scenarios): best plan '{now['choice']}' at {now['value']:,.0f} USD expected (modeled)",
               {"engine_decision": now, "act": econ["now"]["act"]}, latency_ms=econ.get("latency_ms", 0))
    elif needs_econ and rel_plan is None:
        _trace(m, "plan", "deterministic", f"economics unavailable: {econ.get('reason')}")
    rec, info = meta.decide(s, inp, econ if econ.get("ok") else None)
    m.decisions = (m.decisions + [rec])[-40:]
    chosen = next(c for c in rec.candidates if c.id == rec.chosen)
    n_in = sum(1 for c in rec.candidates if not c.admissible)
    _trace(m, "select", "deterministic", f"{rec.method}: chose {chosen.id} ({chosen.kind}); {rec.rationale}",
           {"candidates": len(rec.candidates), "inadmissible": n_in,
            "result_class": chosen.params.get("result_class") or meta.result_class(rec.method),
            "value_table": info.get("value_table", [])}, decision_id=rec.id)
    _act(m, w, s, rec, chosen, cp)


_WORK_STATUS = {"completed": "done", "monitoring": "monitoring", "awaiting_clarification": "needs_clarification",
                "awaiting_approval": "waiting_approval", "awaiting_evidence": "waiting_evidence",
                "blocked": "needs_human", "failed": "failed", "infeasible": "infeasible", "cancelled": "cancelled",
                "running": "planning", "pending": "planning"}


def _settle(m: Mission, work_agg: Optional[str] = None) -> None:
    """Mission status from the goal states. `done` only when every goal's completion predicate holds."""
    from cpath.v6 import workflow

    agg = work_agg or workflow.aggregate([_goal_state(m, g) for g in m.contract.goals])
    status = _WORK_STATUS.get(agg, "planning")
    bad = [(g.id, m.goal_status.get(g.id, {})) for g in m.contract.goals if _goal_state(m, g) == agg]
    if status == "done":
        ev = [e for g in m.contract.goals for e in m.goal_status.get(g.id, {}).get("evidence", [])]
        if m.status != "done":
            _trace(m, "monitor", "deterministic", "mission complete: every goal's completion condition holds on "
                                                  "the results: " + "; ".join(ev[:6]), {"evidence": ev})
        m.status, m.reason = "done", "every goal's completion condition holds"
    else:
        m.status = status
        m.reason = "; ".join(f"{gid}: {st.get('reason') or agg}" for gid, st in bad)[:600]


def _authority(m: Mission) -> Any:
    from cpath.v6.interfaces import Authority

    return Authority(**m.evaluation["authority"]) if isinstance(m.evaluation.get("authority"), dict) else Authority()


def _run_workflows(m: Mission, w: World, s: ProjectState, cp: dict, goals: list) -> str:
    """Execute each non-economic goal's capability DAG through the specialist registry and record its state as
    evaluated on the results. Re-runs a goal only when the world, the day, the contract or the outbox changed."""
    from cpath.v6 import workflow
    from cpath.v6.interfaces import Ambiguity

    p = m.pending
    if p is not None and p.kind == "send_chases":
        if p.approval_status == "granted":
            rec = next((r for r in reversed(m.decisions) if any(c.id == f"send_chases:{p.decision_id}"
                                                                 for c in r.candidates)), None)
            if rec is not None:
                _execute(m, w, s, rec, rec.candidates[0])
        elif p.approval_status == "requested":
            return "awaiting_approval"
    seen = [w.version, m.day, m.contract.content_hash(), len(m.outbox), len(m.certificates)]
    reg = None
    for g in goals:
        st = m.goal_status.get(g.id, {})
        if st.get("state") in ("completed", "cancelled") or st.get("seen") == seen:
            continue
        if reg is None:
            from cpath.v6.specialists import Registry

            reg = Registry()
        gs = s
        if g.objective == "diagnose_only" and cp["required_day"] is not None:
            gs = s.model_copy(update={"milestones": [
                ms.model_copy(update={"required_day": cp["required_day"], "fact_ids": []})
                if ms.id == cp["milestone"] and ms.required_day != cp["required_day"] else ms for ms in s.milestones]})
        clar = [a.resolution for a in m.contract.ambiguities
                if a.resolution and a.id.startswith(("A-monitor-trigger", "A-window")) and g.id in a.affects]
        t0 = time.perf_counter()
        out = workflow.run_goal(g, gs, m.objective, clar, m.id, m.outbox, registry=reg, authority=_authority(m))
        steps = [{k: r.model_dump(mode="json")[k] for k in ("id", "capability", "specialist", "status", "ok",
                                                             "attempts", "latency_ms", "error", "output_hash",
                                                             "started_at", "finished_at")} for r in out.steps]
        m.goal_status[g.id] = {"state": out.state, "reason": out.reason, "evidence": out.evidence, "steps": steps,
                               "completion": out.completion, "alert": out.alert, "seen": seen, "day": m.day}
        detail: dict = {"goal": g.id, "objective": g.objective, "state": out.state, "steps": steps,
                        "parallel_levels": "independent read-only steps run concurrently"}
        diag = next((r for r in out.steps if r.id == "diagnose" and r.output), None)
        if diag is not None:
            res = diag.output.get("result") or {}
            detail["diagnosis"] = {k: res[k] for k in ("milestones", "schedule", "joint_relaxation",
                                                      "inherent_contradiction") if k in res}
            detail["checks"] = diag.output.get("checks", [])
        if out.alert:
            detail["alert"] = out.alert
        _trace(m, "execute", "deterministic",
               f"{g.id} ({g.objective}): {out.state}" + (f" - {out.reason}" if out.reason else "") +
               (f" [{'; '.join(out.evidence[:2])}]" if out.evidence else ""), detail,
               latency_ms=int((time.perf_counter() - t0) * 1000))
        if out.clarification and not any(a.id == out.clarification["id"] for a in m.contract.ambiguities):
            amb = Ambiguity(id=out.clarification["id"], question=out.clarification["question"],
                            options=out.clarification["options"], affects=[g.id], consequential=True)
            m.contract = m.contract.model_copy(update={"ambiguities": list(m.contract.ambiguities) + [amb],
                                                       "status": "needs_clarification"})
            _trace(m, "interpret", "deterministic", f"{g.id}: the objective lacks a term this goal needs; "
                                                    f"clarification requested: {amb.question}")
        if out.proposal and m.pending is None:
            _propose_chase(m, w, g, out.proposal)
    return workflow.aggregate([_goal_state(m, g) for g in goals])


def _propose_chase(m: Mission, w: World, g: Any, proposal: dict) -> None:
    """Verify the drafted chase messages and request a human approval bound to their exact content."""
    drafts = proposal["drafts"]
    did = f"DEC-{m.plan_version}-{len(w.decisions) + 1}"
    keys = [d["key"] for d in drafts]
    checks = [{"check": "every draft is addressed to the vendor email on the submittal log",
               "passed": all(d.get("to") for d in drafts)},
              {"check": "idempotency keys unique", "passed": len(set(keys)) == len(keys)},
              {"check": "delivery is SIMULATED (mission outbox; nothing leaves the machine)", "passed": True}]
    cand = CandidateAction(id=f"send_chases:{did}", kind="execute", target=f"{len(drafts)} chase message(s)",
                           params={"goal": g.id, "submittals": [d["submittal_id"] for d in drafts],
                                   "result_class": "deterministic_route"}, requires_approval=True)
    rec = DecisionRecord(id=f"DR-{m.id}-{w.version}-{m.day}-chase-{len(w.decisions) + 1}", mission_id=m.id,
                         world_version=w.version, contract_hash=m.contract.content_hash(), day=m.day,
                         candidates=[cand], chosen=cand.id, method="deterministic_route",
                         rationale=f"chase every overdue submittal: {len(drafts)} message(s); sending is external",
                         assumptions=["overdue = open or revise-and-resubmit and past its due day on the log"])
    m.decisions = (m.decisions + [rec])[-40:]
    if not all(c["passed"] for c in checks):
        _trace(m, "verify", "deterministic", "chase verification failed", {"checks": checks}, decision_id=rec.id)
        m.goal_status[g.id].update(state="blocked", reason="chase drafts failed verification")
        return
    w.add_decision(did, "send_chases", {"candidate": cand.model_dump(mode="json"), "drafts": drafts,
                                        "lever_ids": []}, [], plan_version=m.plan_version)
    plan = {"decision": did, "kind": "send_chases",
            "messages": [[d["submittal_id"], d["to"], canonical_hash(d["subject"] + "\n" + d["body"])] for d in drafts],
            "contract": m.contract.content_hash(), "evidence": w.evidence_hash(did), "world_version": w.version}
    plan_hash = canonical_hash(plan)
    aid = f"AP-{did}"
    w.request_approval(aid, did, plan_hash, day=m.day, expires_day=m.day + 7)
    m.pending = meta.Pending(decision_id=did, kind="send_chases", approval_id=aid, approval_status="requested")
    _trace(m, "verify", "deterministic", f"{len(checks)} checks passed for {len(drafts)} chase draft(s)",
           {"checks": checks}, decision_id=rec.id)
    _trace(m, "request_approval", "deterministic",
           f"approval requested ({aid}): send {len(drafts)} chase message(s) (SIMULATED); plan {plan_hash[:12]}",
           {"plan": plan, "plan_hash": plan_hash,
            "drafts": [{k: d[k] for k in ("submittal_id", "to", "subject")} for d in drafts]}, decision_id=rec.id)


def _list_cost(s: ProjectState, ids: list[str]) -> float:
    lv = {x.id: x for x in s.levers}
    return float(sum(lv[i].cost_usd for i in ids if i in lv))


def _chance(s: ProjectState, ms: str, p: float, req: Optional[int], cap: Optional[float], mid: str) -> dict:
    from cpath.v6.interfaces import Authority
    from cpath.v6.specialists import Registry

    res = Registry().invoke("chance.min_cost_for_reliability",
                            {"milestone": ms, "minimum": p, "max_usd": cap, "required_day": req},
                            {"authority": Authority(), "state": s, "mission_id": mid})
    if not res.output:
        return {"status": "error", "reason": res.error or "chance engine unavailable", "accepted": None}
    return res.output


def _plan_summary(c: Optional[dict]) -> Optional[dict]:
    if not c:
        return None
    v = c.get("validation") or {}
    return {"lever_ids": list(c["lever_ids"]), "cost_usd": c["cost_usd"],
            "p_on_time_search": c.get("p_on_time_search", c.get("p_on_time")),
            "p_hat_validation": v.get("p_hat"), "lower_bound": v.get("lcb"), "alpha": v.get("alpha"),
            "n_validation": v.get("n"), "expected_days_late": v.get("expected_days_late"),
            "new_earliest_day": c.get("new_earliest_day"), "validation_seed": v.get("seed"),
            "validation_stream": v.get("stream"), "validation_successes": v.get("successes"),
            "validation_z": v.get("z")}


def relaxations(s: ProjectState, ms: str, p: float, req: int, cap: Optional[float], mid: str = "",
                max_extension: int = 120) -> dict:
    """The minimal relaxations that restore a chance constraint: budget increase (same deadline), deadline extension
    (same budget), and the highest reliability certifiable within the current terms. Modeled; each is re-validated
    on fresh samples by the same engine."""
    out: dict[str, Any] = {"label": "modeled"}
    base = _chance(s, ms, p, req, cap, mid)
    best = base.get("best_achievable") or {}
    bv = best.get("validation") or {}
    out["max_reliability_within_terms"] = {"lever_ids": best.get("lever_ids"), "cost_usd": best.get("cost_usd"),
                                           "p_on_time_search": best.get("p_on_time"),
                                           "p_hat_validation": bv.get("p_hat"), "lower_bound": bv.get("lcb")}
    if cap is not None:
        free = _chance(s, ms, p, req, None, mid)
        if free.get("accepted"):
            need = float(free["accepted"]["cost_usd"])
            out["budget"] = {"min_increase_usd": round(max(0.0, need - cap), 2), "needed_usd": need,
                             "plan": _plan_summary(free["accepted"])}
        else:
            out["budget"] = {"min_increase_usd": None,
                             "note": f"no budget reaches {p:.0%} by day {req} with the available levers"}

    def ok(day: int) -> Optional[dict]:
        r = _chance(s, ms, p, day, cap, mid)
        return r.get("accepted")

    lo, hi, found = req, None, None
    step = 1
    while req + step <= req + max_extension:
        a = ok(req + step)
        if a:
            hi, found = req + step, a
            break
        lo = req + step
        step *= 2
    if hi is None and lo < req + max_extension:
        a = ok(req + max_extension)
        if a:
            hi, found = req + max_extension, a
    if hi is not None:
        while hi - lo > 1:
            mid_day = (lo + hi) // 2
            a = ok(mid_day)
            if a:
                hi, found = mid_day, a
            else:
                lo = mid_day
        out["deadline"] = {"min_extension_days": hi - req, "new_required_day": hi, "plan": _plan_summary(found),
                           "method": "bracketing + bisection over the required day (monotone in the model)"}
    else:
        out["deadline"] = {"min_extension_days": None,
                           "note": f"no deadline up to day {req + max_extension} reaches {p:.0%} within the budget"}
    return out


def _enforce_reliability(m: Mission, s: ProjectState, cp: dict) -> dict:
    """Chance constraint P(milestone on time) >= p, via the stochastic recovery engine: cheapest lever set whose
    one-sided Wilson lower bound on fresh validation samples meets p (Bonferroni over the claims tried), within the
    remaining budget. Cached on (world, day, commitments, terms)."""
    from cpath.engine import chance  # noqa: F401  (engine behind the registry specialist)

    ms, p, req = cp["milestone"], float(cp["reliability"]), cp["required_day"]
    if not ms:
        return {"status": "error", "reason": "a reliability term needs a milestone"}
    cap = None
    if cp["budget"] is not None:
        cap = max(0.0, float(cp["budget"]) - m.spent_usd + _list_cost(s, list(m.committed)))
    key = canonical_hash([s.model_dump(mode="json"), p, req, cap, m.day, sorted(m.committed)])
    if m.reliability.get("key") == key:
        return m.reliability
    t0 = time.perf_counter()
    r = _chance(s, ms, p, req, cap, m.id)
    out: dict[str, Any] = {
        "key": key, "target": p, "milestone": ms, "required_day": r.get("required_day", req), "budget_cap_usd": cap,
        "status": r.get("status"), "plan": _plan_summary(r.get("accepted")),
        "best_achievable": _plan_summary(r.get("best_achievable")), "label": "modeled",
        "result_class": "validated_feasible" if r.get("accepted") else "infeasible_on_search_set",
        "method": ("chance.min_cost_for_reliability: cheapest lever set on a 2,000-sample search set, accepted only "
                   "if its one-sided Wilson lower bound on 10,000 fresh samples meets the target (alpha split over "
                   "the claims tried). Cost-minimal on the search set; not a proof of global optimality."),
        "notes": r.get("notes", []), "reason": r.get("reason") or ""}
    if r.get("status") != "accepted":
        out["relaxations"] = relaxations(s, ms, p, int(out["required_day"]), cap, m.id)
        rx = out["relaxations"]
        bits = []
        if (rx.get("budget") or {}).get("min_increase_usd") is not None:
            bits.append(f"raise the budget by {rx['budget']['min_increase_usd']:,.0f} USD")
        if (rx.get("deadline") or {}).get("min_extension_days") is not None:
            bits.append(f"extend the deadline by {rx['deadline']['min_extension_days']} day(s) "
                        f"(to day {rx['deadline']['new_required_day']})")
        mx = rx.get("max_reliability_within_terms") or {}
        if mx.get("lower_bound") is not None:
            bits.append(f"or lower the target to at most {mx['lower_bound']:.1%} (validated lower bound of the best "
                        f"plan within the current terms)")
        out["reason"] = (f"P(on time) >= {p:.0%} for {ms} by day {out['required_day']} cannot be certified within "
                         f"the contract terms. " + (out["reason"] + " " if out["reason"] else "") +
                         ("Minimal relaxations: " + "; ".join(bits) + "." if bits else "No relaxation found."))
    out["latency_ms"] = int((time.perf_counter() - t0) * 1000)
    m.reliability = out
    _trace(m, "plan", "deterministic",
           (f"chance constraint P(on time) >= {p:.0%}: plan {'+'.join(out['plan']['lever_ids']) or 'no levers'} "
            f"at {out['plan']['cost_usd']:,.0f} USD, validated lower bound {out['plan']['lower_bound']:.1%}"
            if out["plan"] else f"chance constraint P(on time) >= {p:.0%}: {out['status']}"),
           {"reliability": {k: v for k, v in out.items() if k != "key"}}, latency_ms=out["latency_ms"])
    return out


def cancel(mission_id: str, actor: str, reason: str = "") -> MissionView:
    """Stop a mission: no further steps, pending approvals invalidated. Executed (simulated) effects are not undone
    and stay in the outbox and the trace. Cancellation can only reduce effects, so any authenticated caller may."""
    actor = (actor or "").strip()[:80]
    if not actor:
        raise ValueError("cancellation needs the caller's identity")
    with _LOCK:
        m, w = _load(mission_id)
        if m.status == "cancelled":
            return _view(m, w)
        for ap in w.approvals.values():
            if ap.status in ("requested", "granted"):
                ap.status = "invalidated"
        m.pending = None
        prev = m.status
        m.status, m.reason, m.cancelled_by = "cancelled", (reason or "cancelled")[:300], actor
        for g in m.contract.goals:
            st = m.goal_status.setdefault(g.id, {})
            if st.get("state") != "completed":
                st.update(state="cancelled", reason="mission cancelled")
        _trace(m, "monitor", "human" if not _AGENT_IDS.match(actor) else "deterministic",
               f"mission cancelled by {actor} (was {prev}); pending approvals invalidated; executed simulated effects "
               f"({len(m.outbox)} outbox entries) are kept on record", {"reason": reason})
        _save(m, w)
        return _view(m, w)


def _observe(m: Mission, w: World) -> None:
    events, m.inbox = m.inbox, []
    for ev in events:
        kind, p = ev["kind"], ev.get("payload", {})
        try:
            if kind == "day_advanced":
                n = int(p.get("days", 1))
                if not 1 <= n <= 60:
                    raise ValueError("days must be 1..60")
                m.day += n
                w.day = max(w.day, m.day)
                if m.status in ("monitoring", "waiting_evidence", "infeasible"):
                    m.status = "planning"  # monitors re-evaluate; prices and expiries move with the day
                for ap in w.approvals.values():
                    if ap.status in ("requested", "granted") and ap.expires_day is not None and m.day > ap.expires_day:
                        ap.status = "expired"
                        if m.pending and m.pending.approval_id == ap.id:
                            m.pending = None
                        _trace(m, "monitor", "deterministic", f"approval {ap.id} expired")
                _trace(m, "observe", "environment", f"day advanced to {m.day}")
            elif kind in ("document_ingested", "supplier_delay"):
                doc = p.get("document") if kind == "document_ingested" else _delay_document(w, m, p)
                if isinstance(doc, dict) and "sent_day" not in doc:
                    doc = {**doc, "sent_day": m.day}
                delta = w.ingest(doc, m.day)
                _trace(m, "observe", "environment",
                       f"{'simulated supplier delay' if kind == 'supplier_delay' else 'document'} ingested: "
                       f"{len(delta.changed)} beliefs/constraints changed, {len(delta.invalidated)} invalidated",
                       delta.model_dump(mode="json"))
                if isinstance(doc, dict):
                    _model_reading(m, w, doc)
                inv = [d for d in delta.invalidated if d in w.decisions]
                if inv:
                    m.invalidated = sorted(set(m.invalidated) | set(inv))
                    if m.pending and m.pending.decision_id in inv:
                        m.pending = None
                    if m.status in ("waiting_approval", "executing", "waiting_event", "waiting_evidence",
                                    "monitoring", "done", "infeasible"):
                        m.status = "planning"
                elif delta.changed and m.status in ("waiting_event", "waiting_evidence", "monitoring", "done",
                                                    "infeasible"):
                    m.status = "planning"
                if any(c.startswith("B:") and ":cost_per_day:" in c for c in delta.changed):
                    m.needs_reinterpret = True
            elif kind == "question_answered":
                qid, idx = str(p["question_id"]), int(p["answer"])
                if qid not in m.asked:
                    raise ValueError(f"question {qid} was not asked")
                m.answers.append([qid, idx])
                m.awaiting = [q for q in m.awaiting if q != qid]
                _trace(m, "observe", "environment", f"answer to {qid}: outcome index {idx} (Bayesian update)")
                if m.status in ("waiting_event", "monitoring"):
                    m.status = "planning"
            elif kind == "option_expired":
                lid = str(p["lever_id"])
                m.expired_levers = sorted(set(m.expired_levers) | {lid})
                _trace(m, "observe", "environment", f"option {lid} expired")
                if m.pending and lid in m.pending.lever_ids:
                    m.invalidated = sorted(set(m.invalidated) | {m.pending.decision_id})
                    if m.pending.approval_id and m.pending.approval_id in w.approvals:
                        w.approvals[m.pending.approval_id].status = "invalidated"
                    m.pending = None
                if m.status in ("waiting_event", "monitoring", "waiting_approval", "infeasible"):
                    m.status = "planning"
            elif kind == "tool_failed":
                tool = str(p.get("tool", "planner"))
                m.failed_tools[tool] = m.failed_tools.get(tool, 0) + max(1, min(int(p.get("times", 1)), 5))
                _trace(m, "observe", "environment", f"tool failure injected: {tool} x{m.failed_tools[tool]}")
            elif kind == "restart":
                m.restarts += 1
                rebuilt = World.from_dict(w.to_dict(), _base_state(m))
                diffs = rebuilt.verify_against_full()
                same = rebuilt.fingerprint() == w.fingerprint()
                _WORLDS[m.id] = rebuilt
                w.__dict__.update(rebuilt.__dict__)
                _trace(m, "observe", "environment",
                       f"restart #{m.restarts}: resumed from disk at world version {w.version}; state identical: "
                       f"{same}; incremental == full recompute: {not diffs}", {"diffs": diffs})
        except Exception as e:
            _trace(m, "observe", "environment", f"event {kind} rejected: {type(e).__name__}: {e}")


def _model_reading(m: Mission, w: World, doc: dict) -> None:
    """Model-assisted interpretation of an ingested document (semantic evidence), when a runtime model and a
    model budget are available. The model's claims are UNTRUSTED proposals: the registry refuses any whose quote is
    not an exact span of the document, they never change beliefs on their own, and each is compared with the rules
    reader. Disagreements are recorded for human verification and become the measured P(misinterpretation) the
    meta-controller uses for the value of computation. Without a model this is a no-op (rules extraction only)."""
    left = m.model_budget_usd - m.model_spent_usd
    if not m.interpreter_model or left <= 0:
        return
    from cpath.schemas import Document
    from cpath.v6.interfaces import Authority
    from cpath.v6.specialists import Registry

    try:
        d = Document.model_validate({k: doc[k] for k in ("doc_id", "kind", "sender", "sent_day", "text", "subject")
                                     if k in doc})
    except Exception:
        return
    auth = Authority(autonomous=["read", "compute", "invoke_model"], model_budget_usd=left)
    t0 = time.perf_counter()
    res = Registry().invoke("extract_claims", {"document": d.model_dump(mode="json"), "model": m.interpreter_model},
                            {"authority": auth, "state": None, "mission_id": m.id})
    usage = list(res.usage)
    for u in usage:
        m.model_spent_usd += float(u.cost_usd or 0.0)
    if not res.ok:
        _trace(m, "observe", "deterministic", f"model reading of {d.doc_id} refused or unavailable: {res.error}; "
                                              f"rules extraction stands", usage=usage)
        return
    mode = res.output.get("mode", "")
    if mode in ("live", "cache", "replay", "scripted"):
        m.modes.append(mode)
    proposed = res.output.get("data", {}).get("claims", [])
    rules = [c for c in w.nodes("claim") if getattr(c, "doc_id", "") == d.doc_id and c.extractor == "rules"]
    agree, disagree = [], []
    for c in proposed:
        same = [r for r in rules if r.attribute == c.get("attribute") and r.span.start < c["span"]["end"]
                and c["span"]["start"] < r.span.end]
        (agree if any(str(r.value) == str(c.get("value")) for r in same) else disagree).append(
            {"subject": c.get("subject"), "attribute": c.get("attribute"), "value": c.get("value"),
             "quote": c["span"]["quote"][:160], "rules_values": [r.value for r in same]})
    m.semantic.append({"doc_id": d.doc_id, "proposed": len(proposed), "agree": len(agree),
                       "disagree": disagree[:20], "model": usage[0].model if usage else m.interpreter_model,
                       "mode": mode, "span_check": res.output.get("span_check")})
    _trace(m, "observe", "llm", f"model reading of {d.doc_id} ({mode}): {len(proposed)} claim(s) proposed as "
                                f"untrusted data with verified spans; {len(agree)} agree with the rules reader, "
                                f"{len(disagree)} disagree (flagged for human verification, not applied)",
           {"disagree": disagree[:20]}, usage=usage, latency_ms=int((time.perf_counter() - t0) * 1000))


def _measured_misreading(m: Mission) -> Estimate:
    n = sum(x["proposed"] for x in m.semantic)
    if not n:
        return Estimate(unit="probability", source="unknown")
    k = sum(len(x["disagree"]) for x in m.semantic)
    return Estimate(value=k / n, unit="probability", source="measured", n=n,
                    note="model-vs-rules disagreement rate on this mission's documents")


def _delay_document(w: World, m: Mission, p: dict) -> dict:
    """A supplier-delay event as a SIMULATED vendor message (labelled), so it flows through the same evidence path."""
    act = str(p["activity"])
    days = int(p["days"])
    if not 1 <= days <= 365:
        raise ValueError("days must be 1..365")
    key_ev = w.aliases.activity_index.get(act)
    if key_ev is None:
        raise ValueError(f"unknown activity {act}")
    key, event = key_ev
    ent = w.aliases.entities[key]
    noun = max(ent.aliases, key=len) if ent.aliases else key
    verb = {"fabrication": "fabrication of the", "ship": "shipping of the", "install": "installation of the",
            "test": "factory testing of the", "review": "review of the"}.get(event, f"{event} of the")
    n = sum(1 for k in w.ingested if k[0].startswith("SIM-"))
    sender = str(p.get("sender") or "Simulated Supplier <updates@simulated-supplier.example> (Project Manager)")
    return {"doc_id": f"SIM-{act}-{n + 1}", "kind": "email", "sender": sender, "sent_day": m.day,
            "subject": f"SIMULATED EVENT: {noun} schedule update",
            "text": f"SIMULATED EVENT (judge mode). Update: {verb} {noun} will now take {days} days."}


def _decision_deps(s: ProjectState, w: World, cp: dict, lever_ids: list[str]) -> list[str]:
    ms = cp["milestone"]
    deps = [f"K:dl:{ms}"] if ms else []
    if ms:
        for a in _ancestors(s, s.milestone(ms).activity):
            deps += [f"K:dur:{a}", f"K:rel:{a}"]
    deps += [f"K:lever:{i}" for i in lever_ids]
    return [d for d in deps if w._current_fp(d) is not None]


def _act(m: Mission, w: World, s: ProjectState, rec: DecisionRecord, c: CandidateAction, cp: dict) -> None:
    kind = c.kind
    if kind == "replan":
        _trace(m, "replan", "deterministic", f"evidence changed under {', '.join(m.invalidated)}: plan "
                                             f"v{m.plan_version} discarded, re-deriving", decision_id=rec.id)
        m.invalidated, m.pending = [], None
        m.plan_version += 1
        m.status = "planning"
    elif kind == "clarify":
        m.status, m.reason = "needs_clarification", str(c.params.get("question", ""))
    elif kind == "verify":
        m.status, m.reason = "needs_human", f"human verification required for {c.target}"
    elif kind == "invoke_llm":
        m.needs_reinterpret = True
        m.status = "interpreting"
        _trace(m, "select", "deterministic", "value of computation exceeds the call cost: second interpretation "
                                             "requested", decision_id=rec.id)
    elif kind == "complete":
        ev = [f"decision {rec.id} ({rec.method})"]
        if m.reliability.get("plan"):
            pl = m.reliability["plan"]
            ev.append(f"chance constraint P(on time) >= {m.reliability['target']:.0%} certified: levers "
                      f"{'+'.join(pl['lever_ids']) or 'none'} committed, validated lower bound {pl['lower_bound']:.1%}")
        ev += [f"certificate {c.hash[:12]}" for c in m.certificates[-3:]]
        for g in m.contract.goals:
            if g.objective in ECONOMIC:
                m.goal_status[g.id] = {"state": "completed", "reason": "", "evidence": ev,
                                       "completion": "; ".join(x.description for x in m.contract.completion)}
        _settle(m)
    elif kind == "escalate":
        if c.id == "do_nothing":
            for g in m.contract.goals:
                if g.objective in ECONOMIC:
                    m.goal_status[g.id] = {"state": "completed", "reason": "",
                                           "evidence": [f"decision {rec.id}: doing nothing minimizes modeled expected "
                                                        f"loss among the admissible plans ({rec.method})"]}
            _settle(m)
            if m.status == "done":
                m.reason = "no recovery action is worth its cost (modeled)"
        else:
            m.status, m.reason = "needs_human", str(c.params.get("reason") or "no admissible action")
    elif kind == "wait":
        if m.pending and m.pending.approval_status == "requested":
            m.status, m.reason = "waiting_approval", f"waiting for approval {m.pending.approval_id}"
        else:
            m.status, m.reason = "waiting_event", "waiting is optimal until new information arrives"
        _trace(m, "monitor", "deterministic", m.reason, decision_id=rec.id)
    elif c.id.startswith("execute:"):
        _execute(m, w, s, rec, c)
    elif kind in ("execute", "reserve", "investigate"):
        _propose(m, w, s, rec, c, cp)
    else:
        m.status, m.reason = "needs_human", f"unsupported action kind {kind}"


def _propose(m: Mission, w: World, s: ProjectState, rec: DecisionRecord, c: CandidateAction, cp: dict) -> None:
    """verify -> request approval for a consequential economic action."""
    from cpath.engine import stn, voi

    lever_ids = list(c.params.get("lever_ids") or []) + list(c.params.get("reserve") or []) + \
        list(c.params.get("commit_now") or [])
    lv = {x.id: x for x in s.levers}
    checks = []
    for i in lever_ids:
        x = lv.get(i)
        ok = x is not None and voi.buyable(x, m.day + APPROVAL_LATENCY_DAYS)
        checks.append({"check": f"option {i} still open after approval latency", "passed": bool(ok)})
    budget = cp["budget"]
    cost = float(c.direct_cost_usd.value or 0.0)
    checks.append({"check": "within contract budget", "passed": budget is None or m.spent_usd + cost <= budget + 1e-9,
                   "detail": f"{m.spent_usd + cost:,.0f} of {budget if budget is not None else 'no cap'}"})
    schedule_projection = None
    try:
        after = stn.apply_levers(s, [i for i in lever_ids if i in lv and c.kind == "execute"])
        ms = s.milestone(cp["milestone"])
        ef = stn.earliest_finish(after, ms.activity)
        schedule_projection = {"milestone_id": ms.id, "earliest_day": ef, "required_day": cp["required_day"],
                               "with_proposed_levers": c.kind == "execute"}
        checks.append({"check": "STN: schedule consistent with the levers", "passed": True,
                       "detail": f"nominal earliest finish day {ef} vs required {cp['required_day']}"})
    except Exception as e:
        checks.append({"check": "STN: schedule consistent", "passed": False, "detail": f"{type(e).__name__}: {e}"})
    if not all(x["passed"] for x in checks):
        _trace(m, "verify", "deterministic", "verification failed: " + "; ".join(x["check"] for x in checks
                                                                                if not x["passed"]),
               {"checks": checks}, decision_id=rec.id)
        m.status = "planning"
        m.expired_levers = sorted(set(m.expired_levers) | {i for i in lever_ids if i in lv and not voi.buyable(
            lv[i], m.day + APPROVAL_LATENCY_DAYS)})
        return
    did = f"DEC-{m.plan_version}-{len(w.decisions) + 1}"
    w.add_decision(did, c.kind, {"candidate": c.model_dump(mode="json"), "lever_ids": lever_ids},
                   _decision_deps(s, w, cp, lever_ids), plan_version=m.plan_version)
    plan = {"decision": did, "kind": c.kind, "candidate_id": c.id, "levers": lever_ids,
            "question": c.params.get("question_id"), "cost_usd": cost, "contract": m.contract.content_hash(),
            "evidence": w.evidence_hash(did), "world_version": w.version}
    plan_hash = canonical_hash(plan)
    expiries = [lv[i].valid_until_day for i in lever_ids if i in lv and lv[i].valid_until_day is not None]
    expires = min(expiries) - APPROVAL_LATENCY_DAYS if expiries else m.day + 7
    aid = f"AP-{did}"
    w.request_approval(aid, did, plan_hash, day=m.day, expires_day=max(m.day, expires))
    m.pending = meta.Pending(decision_id=did, kind=c.kind, lever_ids=lever_ids,
                             question_id=c.params.get("question_id"), approval_id=aid, approval_status="requested")
    _trace(m, "verify", "deterministic", f"{len(checks)} checks passed for {c.id}",
           {"checks": checks, "schedule_projection": schedule_projection},
           decision_id=rec.id)
    _trace(m, "request_approval", "deterministic",
           f"approval requested ({aid}): {c.kind} {c.target} for {cost:,.0f} USD (modeled); plan {plan_hash[:12]}; "
           f"expires day {max(m.day, expires)}", {"plan": plan, "plan_hash": plan_hash}, decision_id=rec.id)
    m.status, m.reason = "waiting_approval", f"waiting for a human to approve {aid}"


def _execute(m: Mission, w: World, s: ProjectState, rec: DecisionRecord, c: CandidateAction) -> None:
    from cpath.engine import voi

    p = m.pending
    assert p is not None
    ok, why = w.approval_usable(p.approval_id or "", m.day)
    if not ok:
        _trace(m, "execute", "deterministic", f"execution refused: {why}", decision_id=rec.id)
        m.invalidated = sorted(set(m.invalidated) | {p.decision_id})
        m.pending, m.status = None, "planning"
        return
    ap = w.approvals[p.approval_id or ""]
    key = canonical_hash({"mission": m.id, "decision": p.decision_id, "approval": ap.id})[:24]
    if any(o["idempotency_key"] == key for o in m.outbox):
        _trace(m, "execute", "deterministic", f"duplicate delivery suppressed (idempotency key {key})")
        m.pending, m.status = None, "monitoring"
        return
    # independent authorization check at the dispatch boundary: a human-signed approval whose binding still matches
    from cpath.runtime.approvals import BoundApproval, consume_bound_approval

    raw = m.bound_approvals.get(ap.id)
    try:
        if raw is None:
            raise ValueError("no human-signed approval record")
        used = consume_bound_approval(BoundApproval.model_validate(raw), _binding(m, w, ap), m.day)
    except ValueError as e:
        _trace(m, "execute", "deterministic", f"execution refused: {e}", decision_id=rec.id)
        m.invalidated = sorted(set(m.invalidated) | {p.decision_id})
        m.pending, m.status = None, "planning"
        return
    m.bound_approvals[ap.id] = used.model_dump(mode="json")
    lv = {x.id: x for x in s.levers}
    dec = w.decisions[p.decision_id]
    cand = dec.params.get("candidate", {})
    reserve = list(cand.get("params", {}).get("reserve") or [])
    buy = [i for i in p.lever_ids if i not in reserve]
    effects = []
    cost = 0.0
    for i in buy:
        if i in lv and i not in m.committed:
            price = voi.price(lv[i], m.day)
            cost += price
            m.committed.append(i)
            effects.append({"kind": "place_order", "lever": i, "usd": price})
    for i in reserve:
        if i in lv and lv[i].reservation is not None:
            cost += lv[i].reservation.cost_usd
            m.reserved[i] = m.day
            effects.append({"kind": "reserve_option", "lever": i, "usd": lv[i].reservation.cost_usd})
    for d in dec.params.get("drafts") or []:
        effects.append({"kind": "send_message", "submittal_id": d["submittal_id"], "to": d["to"],
                        "subject": d["subject"], "message_key": d["key"], "simulated": True})
    if p.question_id:
        q = next((x for x in s.questions if x.id == p.question_id), None)
        cost += q.cost_usd if q else 0.0
        m.asked.append(p.question_id)
        m.awaiting.append(p.question_id)
        effects.append({"kind": "send_message", "question": p.question_id, "to": q.owner_role if q else ""})
    m.spent_usd += cost
    m.outbox.append({"idempotency_key": key, "decision_id": p.decision_id, "approval_id": ap.id, "effects": effects,
                     "status": "delivered", "simulated": True, "day": m.day})
    aid = f"ACT-{p.decision_id}"
    w.add_action(aid, p.decision_id, p.kind, key)
    w.actions[aid].status = "delivered"
    dec.status = "executed"
    ap.status = "used"
    cert = _certificate(m, w, rec, p, aid, effects, cost, s)
    m.certificates.append(cert)
    m.executed.append(p.kind)
    _trace(m, "execute", "deterministic",
           f"SIMULATED execution of {p.decision_id}: " + ", ".join(
               f"{e['kind']} {e.get('lever') or e.get('question') or e.get('submittal_id')}"
                                                                  for e in effects) + f" ({cost:,.0f} USD modeled)",
           {"idempotency_key": key, "effects": effects, "certificate": cert.hash}, decision_id=p.decision_id)
    m.pending = None
    if p.kind == "send_chases":
        m.status, m.reason = "planning", "chase messages delivered (simulated); re-evaluating the goal"
        return
    m.status = "waiting_event" if m.awaiting else "monitoring"
    m.reason = f"waiting for the answer to {', '.join(m.awaiting)}" if m.awaiting else ""


def _math_claims(m: Mission, s: ProjectState) -> dict:
    """The mathematical claims an action certificate carries, with the exact inputs an independent checker needs
    to recompute them: the STN projection of the committed levers and, under a chance constraint, the validation
    count of the certified plan on its recorded (seed, stream)."""
    from cpath.engine import stn

    cp = _contract_params(m)
    out: dict[str, Any] = {"state_fingerprint": canonical_hash(s.model_dump(mode="json")), "claims": []}
    if cp["milestone"] and m.committed:
        ms = s.milestone(cp["milestone"])
        ids = [i for i in m.committed if any(x.id == i for x in s.levers)]
        ef = stn.earliest_finish(stn.apply_levers(s, ids), ms.activity)
        out["claims"].append({"kind": "stn_projection", "milestone": ms.id, "lever_ids": ids, "earliest_day": ef,
                              "required_day": cp["required_day"], "class": "proven_optimal",
                              "statement": f"nominal earliest finish of {ms.id} with {'+'.join(ids)} is day {ef}"})
    plan = (m.reliability or {}).get("plan")
    if plan and set(plan["lever_ids"]) <= set(m.committed) and plan.get("validation_seed") is not None:
        out["claims"].append({"kind": "chance_validation", "milestone": m.reliability["milestone"],
                              "required_day": m.reliability["required_day"], "lever_ids": plan["lever_ids"],
                              "n": plan["n_validation"], "seed": plan["validation_seed"],
                              "stream": plan["validation_stream"], "successes": plan["validation_successes"],
                              "z": plan["validation_z"], "target": m.reliability["target"],
                              "lower_bound": plan["lower_bound"], "class": "validated_feasible",
                              "statement": f"one-sided Wilson lower bound {plan['lower_bound']:.4f} >= target "
                                           f"{m.reliability['target']:.2f} on {plan['n_validation']} fresh samples"})
    return out


def _certificate(m: Mission, w: World, rec: DecisionRecord, p: meta.Pending, aid: str, effects: list,
                 cost: float, s: Optional[ProjectState] = None) -> ActionCertificate:
    from cpath.schemas import SourceRef, Verdict

    dec = w.decisions[p.decision_id]
    ev_refs: list[SourceRef] = []
    for dep in dec.depends_on:
        k = w._d.constraints.get(dep)
        for bid in (k.derived_from if k else []):
            b = w._d.beliefs.get(bid)
            for cid in (b.supported_by if b else [])[:1]:
                cl = w._d.claims.get(cid)
                if cl is not None and cl.span not in ev_refs:
                    ev_refs.append(cl.span)
    plan_rec = next((r for r in reversed(m.decisions) if any(x.id == dec.params.get("candidate", {}).get("id")
                                                             for x in r.candidates)), rec)
    chosen = next((x for x in plan_rec.candidates if x.id == dec.params.get("candidate", {}).get("id")), None)
    ap = w.approvals[p.approval_id or ""]
    cert = ActionCertificate(
        action_id=aid, mission_id=m.id, action_kind=p.kind, action_payload_hash=canonical_hash(effects),
        evidence=ev_refs[:20], evidence_hash=w.evidence_hash(p.decision_id),
        constraints_checked=[Verdict(check="approval_usable", passed=True, detail=ap.id),
                             Verdict(check="decision_valid", passed=True, detail=p.decision_id)],
        assumptions=list(plan_rec.assumptions),
        alternatives=[{"id": x.id, "kind": x.kind, "expected_loss_usd": (x.expected_loss_usd.value if
                                                                         x.expected_loss_usd else None)}
                      for x in plan_rec.candidates if chosen is None or x.id != chosen.id][:8],
        expected_benefit_usd=chosen.value_of_information_usd if chosen else None,
        uncertainty={"method": plan_rec.method},
        justification={"method": plan_rec.method, "decision_record": plan_rec.id, "world_version": w.version,
                       "result_class": meta.result_class(plan_rec.method),
                       "recompute": "cpath.v6.meta.decide(planning_state(mission), MetaInput)",
                       "math": _math_claims(m, s) if s is not None else {"claims": []}},
        authorization={"required": True, "role": ap.approved_by, "approval_id": ap.id, "plan_hash": ap.plan_hash,
                       "channel": m.bound_approvals.get(ap.id, {}).get("channel", ""),
                       "signature_verified": ap.id in m.bound_approvals},
        plan_version=m.plan_version, world_version=w.version, contract_hash=m.contract.content_hash(),
        issued_day=m.day, expires_day=ap.expires_day)
    return cert.model_copy(update={"hash": canonical_hash(cert.model_dump(mode="json", exclude={"hash"}))})


def _step_c7(m: Mission, w: World) -> None:
    """One C7 turn: observation -> world model (documents as untrusted data) -> bridge policy -> wire actions."""
    from cpath.v6 import c7bridge

    events, m.inbox = m.inbox, []
    for ev in events:
        if ev["kind"] != "evaluation_observation":
            continue
        obs = ev["payload"]
        m.day = int(obs.get("day", m.day))
        for e in obs.get("events", []):
            doc = (e.get("payload") or {}).get("document")
            if e.get("kind") == "document_ingested" and isinstance(doc, dict):
                try:
                    delta = w.ingest(doc, max(m.day, int(doc.get("sent_day", m.day))))
                    _trace(m, "observe", "environment", f"document {doc.get('doc_id')} ingested as untrusted data: "
                                                        f"{len(delta.changed)} beliefs/constraints changed",
                           {"world_version": w.version})
                except ValueError as err:
                    _trace(m, "observe", "environment", f"document rejected: {err}")
            elif e.get("kind") in ("restart", "tool_failed", "option_expired", "approval_given", "supplier_delay"):
                _trace(m, "observe", "environment", f"{e.get('kind')}: {sorted((e.get('payload') or {}).items())[:3]}")
        log_before = len(m.c7.get("log", []))
        c7bridge.observe(m.c7, obs)
        if obs.get("done"):
            m.status, m.reason = "done", "evaluation horizon reached"
            return
        actions = c7bridge.step(m.c7)
        for line in m.c7["log"][log_before:]:
            _trace(m, "select", "deterministic", line)
        if actions:
            kinds = [a["kind"] for a in actions]
            phase = ("request_approval" if "request_approval" in kinds else "execute"
                     if any(k in ("place_order", "reserve_option", "send_message", "commit_schedule",
                                  "release_option") for k in kinds) else "plan")
            _trace(m, phase, "deterministic", f"day {m.day}: " + ", ".join(
                f"{a['kind']} {a['params'].get('kind', '')} {a['idempotency_key']}".strip() for a in actions),
                   {"env_actions": actions})
        if m.c7.get("declared"):
            m.status = "monitoring"


def list_specialists() -> dict:
    from cpath.v6.specialists import Registry

    reg = Registry()
    return {"specialists": [{"spec": s.model_dump(mode="json"),
                             "stats": {k: e.model_dump(mode="json") for k, e in reg.stats(s.name).items()}}
                            for s in reg.specs()]}


def request_approval(mission_id: str) -> MissionView:
    """Idempotent: runs the loop until it blocks; an already-requested approval is shown, not re-requested. The
    loop can only *request* approvals; granting needs the verified human channel (`approve`)."""
    return run_until_blocked(mission_id)


def verify_certificate(mission_id: str, certificate: dict) -> dict:
    """Independent recheck of an action certificate shown in the UI -> Verdict json {check, passed, detail}.
    Checks: content hash, that this mission issued exactly this certificate, and the human-signed approval it
    cites (signature, consumed, bound to the same plan hash). Does not re-run the planner."""
    from cpath.runtime.approvals import BoundApproval
    from cpath.runtime.human import verify_bound_signature

    with _LOCK:
        m, _ = _load(mission_id)
    try:
        cert = ActionCertificate.model_validate(certificate)
    except Exception:
        return {"check": "action_certificate", "passed": False, "detail": "not a well-formed action certificate"}
    fails = []
    if cert.hash != canonical_hash(cert.model_dump(mode="json", exclude={"hash"})):
        fails.append("hash differs from its content")
    if not any(c.hash == cert.hash for c in m.certificates):
        fails.append("this mission did not issue this certificate")
    raw = m.bound_approvals.get(str(cert.authorization.get("approval_id", "")))
    if cert.authorization.get("required"):
        if raw is None:
            fails.append("no human-signed approval on record")
        else:
            rec = BoundApproval.model_validate(raw)
            if not verify_bound_signature(rec):
                fails.append("approval signature invalid")
            if rec.binding.plan_hash != cert.authorization.get("plan_hash"):
                fails.append("approval was for a different plan")
            if rec.status != "used":
                fails.append(f"approval is {rec.status}, not consumed by this dispatch")
    math = _recheck_math(m, cert)
    fails += [f"math: {c['check']}: {c['detail']}" for c in math if c["passed"] is False]
    detail = "; ".join(fails) or (f"hash, issuance and human approval ({raw['channel']} channel, signed) verified"
                                  if raw else "hash and issuance verified")
    integrity = [{"check": "hash", "passed": "hash differs from its content" not in fails},
                 {"check": "issued_by_this_mission", "passed": "this mission did not issue this certificate" not in fails}]
    auth = [{"check": "human_signed_approval", "passed": not any(f.startswith(("no human-signed", "approval"))
                                                                 for f in fails),
             "required": bool(cert.authorization.get("required"))}]
    return {"check": "action_certificate", "passed": not fails, "detail": detail,
            "checks": {"integrity": integrity, "authorization": auth, "math": math},
            "checkers": {"integrity": "canonical hash recomputed; issuance looked up in the mission store",
                         "authorization": "cpath.runtime.human.verify_bound_signature (HMAC over the binding)",
                         "math": "cpath.engine.stn longest paths; cpath.engine.chance._validate on the recorded "
                                 "seed/stream with a fresh Wilson bound (no planner, no meta-controller)"}}


def _recheck_math(m: Mission, cert: ActionCertificate) -> list[dict]:
    """Independent recomputation of the certificate's mathematical claims on the same planning state. If the
    state changed since issuance the claim is reported as not rechecked (never silently passed)."""
    from cpath.engine import chance, stn
    from cpath.engine import stochastic as stoch

    claims = (cert.justification.get("math") or {}).get("claims") or []
    if not claims:
        return []
    with _LOCK:
        m2, w = _load(m.id)
        s = planning_state(m2, w)
    if canonical_hash(s.model_dump(mode="json")) != cert.justification["math"].get("state_fingerprint"):
        return [{"check": c["kind"], "passed": None, "detail": "not rechecked: the planning state changed since "
                                                                 "issuance (new evidence or day)"} for c in claims]
    out = []
    for c in claims:
        try:
            if c["kind"] == "stn_projection":
                ef = stn.earliest_finish(stn.apply_levers(s, c["lever_ids"]), s.milestone(c["milestone"]).activity)
                ok = ef == c["earliest_day"]
                out.append({"check": "stn_projection", "passed": ok, "class": c["class"],
                            "detail": f"recomputed earliest day {ef} (claimed {c['earliest_day']})"})
            elif c["kind"] == "chance_validation":
                ms = s.milestone(c["milestone"])
                x, _, _ = chance._validate(s, ms, int(c["required_day"]), c["lever_ids"], int(c["n"]), int(c["seed"]),
                                           int(c["stream"]), stoch._net(s))
                lcb = chance.wilson_lower(x, int(c["n"]), float(c["z"]))
                ok = x == c["successes"] and lcb >= float(c["target"]) - 1e-12
                out.append({"check": "chance_validation", "passed": ok, "class": c["class"],
                            "detail": f"recomputed {x}/{c['n']} on time (claimed {c['successes']}); Wilson lower "
                                      f"bound {lcb:.4f} vs target {c['target']}"})
        except Exception as e:  # a claim that cannot be recomputed fails
            out.append({"check": c.get("kind", "?"), "passed": False, "detail": f"{type(e).__name__}: {e}"})
    return out


def events(mission_id: str, after_seq: int = 0) -> list[dict]:
    """Recorded trace steps after `after_seq`, shaped as execution events. `detail` is reduced to safe summaries:
    step records (capability, specialist, status, timings) and ids; never prompts, raw model output or secrets."""
    with _LOCK:
        m, _ = _load(mission_id)
    out = []
    for t in m.trace:
        if t.seq <= after_seq:
            continue
        caps = [{k: s.get(k) for k in ("id", "capability", "specialist", "status", "attempts", "latency_ms",
                                       "started_at", "finished_at")} for s in t.detail.get("steps", [])]
        out.append({"seq": t.seq, "ts": t.ts, "mission_id": m.id, "day": t.day, "phase": t.phase, "actor": t.actor,
                    "summary": t.summary, "decision_id": t.decision_id, "latency_ms": t.latency_ms,
                    "goal": t.detail.get("goal"), "goal_state": t.detail.get("state"), "capabilities": caps,
                    "mission_status": None, "model_calls": len(t.usage)})
    if out:
        out[-1]["mission_status"] = m.status
        out[-1]["mission_state"] = STATE_OF_STATUS.get(m.status, "running")
    return out


READ_ONLY_PERMISSIONS = {"read", "compute"}


def invoke_specialist(name: str, inputs: dict, mission_id: str = "", project_path: str = "") -> dict:
    from cpath.v6.interfaces import Authority
    from cpath.v6.specialists import Registry

    reg = Registry()
    spec = reg.get(name)  # KeyError for an unknown specialist
    if set(spec.permissions) - READ_ONLY_PERMISSIONS:
        raise PermissionError(f"{name} needs {sorted(set(spec.permissions) - READ_ONLY_PERMISSIONS)}: not invocable "
                              f"directly; it runs inside a mission under its authority")
    if mission_id:
        with _LOCK:
            m, w = _load(mission_id)
            state = planning_state(m, w)
    else:
        from cpath.project import load_project

        state = load_project(project_path) if project_path else load_project()
    res = reg.invoke(name, dict(inputs or {}), {"authority": Authority(), "state": state,
                                                "mission_id": mission_id or None})
    return res.model_dump(mode="json")
