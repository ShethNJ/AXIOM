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
from cpath.v6.interfaces import (ActionCertificate, CandidateAction, DecisionRecord, Estimate, GoalContract,
                                 MissionView, TraceStep, canonical_hash)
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
                             detail=detail or {}, decision_id=decision_id, usage=usage or [], latency_ms=latency_ms))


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
                       reason=m.reason)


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
    out: dict[str, Any] = {"milestone": None, "required_day": None, "delay": None, "budget": None}
    for t in c.terms:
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
        if v.status in ("done", "failed", "needs_human", "needs_clarification", "waiting_approval", "waiting_event"):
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
    _observe(m, w)
    if m.status in ("done", "failed"):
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
    needs_econ = any(g.objective in ("min_expected_loss", "min_cost", "max_p_on_time") for g in m.contract.goals)
    s = planning_state(m, w)
    # plan
    if m.failed_tools.get("planner", 0) > 0:
        m.failed_tools["planner"] -= 1
        _trace(m, "plan", "environment", "planner tool failed (injected); retrying on the next step",
               {"retries_left": m.failed_tools["planner"]})
        m.status = "planning"
        return
    inp = meta.MetaInput(
        mission_id=m.id, day=m.day, world_version=w.version, contract_hash=m.contract.content_hash(),
        milestone=cp["milestone"], required_day=cp["required_day"],
        delay_cost_usd_per_day=cp["delay"] or Estimate(unit="USD/day"), budget_usd=cp["budget"],
        spent_usd=m.spent_usd, committed=list(m.committed),
        open_ambiguities=[a for a in m.contract.ambiguities if not a.resolution],
        invalidated_decisions=list(m.invalidated), pending=m.pending, executed_kinds=list(m.executed),
        needs_economics=needs_econ, approval_latency_days=APPROVAL_LATENCY_DAYS,
        llm_available=bool(m.interpreter_model) and m.model_budget_usd > 0 and not m.interp_info.get("ok"),
        llm_used=bool(m.interp_info.get("ok")), model_budget_left_usd=max(0.0, m.model_budget_usd - m.model_spent_usd))
    econ = meta.plan_economics(s, inp) if needs_econ else {"ok": False, "reason": "no economic goal"}
    if econ.get("ok"):
        now = econ["now"]["decision"]
        settled = (bool(m.executed) and not m.awaiting and now["choice"] == "act now"
                   and set(now.get("lever_ids_now") or []) <= set(m.committed))
        inp = inp.model_copy(update={"completion_met": settled and m.pending is None})
        _trace(m, "plan", "deterministic",
               f"expectimax ({econ['now']['belief'].get('method')}, {econ['now']['belief'].get('scenarios')} "
               f"scenarios): best plan '{now['choice']}' at {now['value']:,.0f} USD expected (modeled)",
               {"engine_decision": now, "act": econ["now"]["act"]}, latency_ms=econ.get("latency_ms", 0))
    elif needs_econ:
        _trace(m, "plan", "deterministic", f"economics unavailable: {econ.get('reason')}")
    else:
        inp = inp.model_copy(update={"needs_economics": False, "completion_met": bool(m.executed)})
        if not m.executed:
            _run_analysis(m, s)
            inp = inp.model_copy(update={"completion_met": True})
    rec, info = meta.decide(s, inp, econ if econ.get("ok") else None)
    m.decisions = (m.decisions + [rec])[-40:]
    chosen = next(c for c in rec.candidates if c.id == rec.chosen)
    n_in = sum(1 for c in rec.candidates if not c.admissible)
    _trace(m, "select", "deterministic", f"{rec.method}: chose {chosen.id} ({chosen.kind}); {rec.rationale}",
           {"candidates": len(rec.candidates), "inadmissible": n_in}, decision_id=rec.id)
    _act(m, w, s, rec, chosen, cp)


def _run_analysis(m: Mission, s: ProjectState) -> None:
    """Non-economic goals: run the deterministic route of each goal (existing analyzers) and record the result."""
    from cpath import registry

    registry.load_plugins()
    done = []
    for g in m.contract.goals:
        name = {"diagnose_only": "diagnose", "chase": "chase", "monitor": "monitor",
                "select_quote": "select_quote", "coordinate_windows": "windows"}.get(g.objective)
        an = registry.ANALYZERS.get(name) if name else None
        if an is None:
            _trace(m, "plan", "deterministic", f"{g.id}: no deterministic specialist for '{g.objective}' "
                                               f"(capabilities {g.required_capabilities})")
            continue
        try:
            env = an.run(s) if hasattr(an, "run") else an(s)
            done.append(g.id)
            _trace(m, "execute", "deterministic", f"{g.id}: ran {name} (needs_human={env.needs_human})",
                   {"result_keys": sorted((env.result or {}).keys())[:20]})
        except Exception as e:
            _trace(m, "execute", "deterministic", f"{g.id}: {name} failed: {type(e).__name__}: {e}")
    m.executed += [f"analysis:{g}" for g in done]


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
                inv = [d for d in delta.invalidated if d in w.decisions]
                if inv:
                    m.invalidated = sorted(set(m.invalidated) | set(inv))
                    if m.pending and m.pending.decision_id in inv:
                        m.pending = None
                    if m.status in ("waiting_approval", "executing", "waiting_event", "monitoring", "done"):
                        m.status = "planning"
                elif delta.changed and m.status in ("waiting_event", "monitoring", "done"):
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
                if m.status in ("waiting_event", "monitoring", "waiting_approval"):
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
        m.status, m.reason = "done", "every completion condition holds"
        _trace(m, "monitor", "deterministic", "mission complete: " + "; ".join(x.description for x in
                                                                               m.contract.completion))
    elif kind == "escalate":
        if c.id == "do_nothing":
            m.status, m.reason = "done", "no recovery action is worth its cost (modeled)"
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
    try:
        after = stn.apply_levers(s, [i for i in lever_ids if i in lv and c.kind == "execute"])
        ms = s.milestone(cp["milestone"])
        ef = stn.earliest_finish(after, ms.activity)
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
    _trace(m, "verify", "deterministic", f"{len(checks)} checks passed for {c.id}", {"checks": checks},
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
    cert = _certificate(m, w, rec, p, aid, effects, cost)
    m.certificates.append(cert)
    m.executed.append(p.kind)
    _trace(m, "execute", "deterministic",
           f"SIMULATED execution of {p.decision_id}: " + ", ".join(f"{e['kind']} {e.get('lever') or e.get('question')}"
                                                                  for e in effects) + f" ({cost:,.0f} USD modeled)",
           {"idempotency_key": key, "effects": effects, "certificate": cert.hash}, decision_id=p.decision_id)
    m.pending = None
    m.status = "waiting_event" if m.awaiting else "monitoring"
    m.reason = f"waiting for the answer to {', '.join(m.awaiting)}" if m.awaiting else ""


def _certificate(m: Mission, w: World, rec: DecisionRecord, p: meta.Pending, aid: str, effects: list,
                 cost: float) -> ActionCertificate:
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
                       "recompute": "cpath.v6.meta.decide(planning_state(mission), MetaInput)"},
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
    detail = "; ".join(fails) or (f"hash, issuance and human approval ({raw['channel']} channel, signed) verified"
                                  if raw else "hash and issuance verified")
    return {"check": "action_certificate", "passed": not fails, "detail": detail}
