"""Decision-aware meta-controller (C): which action next, by expected loss, VOI, VOC, cost and latency.

At each mission step the controller builds the admissible candidate set, values every candidate with the existing
engines, applies the **mandatory overrides first** (authorization, unresolved consequential ambiguity, mandatory
engineering / legal verification, invalidated plans, hard budget, model budget) and only then minimises

    score(a) = E[downstream loss | a] + direct cost(a) + latency cost(a)            (all USD, modeled)

over the admissible candidates. Every number is an `Estimate` with its source (measured / prior / conservative /
unknown) and `n`.

Valuation (no number here is produced by a language model):

* **Project actions** (act now, ask a question, reserve an expiring option then ask, do nothing) come from
  `cpath.engine.voi.rank_questions`, a finite-horizon expectimax over the *joint* belief of every uncertain duration
  and shared factor: exact enumeration when the scenario count is within the engine cap (method
  ``exact_expectimax``, horizon 2: act/ask now, then the best response to each answer), otherwise common-random-number
  Monte Carlo (method ``bounded_lookahead``; the engine reports the scenario method). VOI of a question =
  E[loss | act now] - E[loss | ask, then act optimally] (net of its cost and delay), straight from the engine.
* **Wait** is valued by an exact one-day lookahead: the same expectimax solved again at day + 1 (prices rise and
  options expire), so its opportunity cost is loss(day + 1) - loss(day).
* **Invoke a model** (interpretation / semantic check) is valued by the value of computation bound
  ``VOC <= P(misinterpretation) x consequence``. P comes from measured error / disagreement rates when available,
  never from model self-confidence; consequence is bounded by the spread of the plan losses
  (loss(do nothing) - loss(best plan)), the largest regret a misread contract can cause among the plans considered.
  With ``CPATH_V6_VOC=0`` (ablation, RQ3) the bound is ignored and the model is always invoked when allowed.
* **Compute** (a fresh validation run) is valued by the half-width of the current plan's loss estimate; with exact
  enumeration that is 0 and the action is never chosen.
"""
from __future__ import annotations

import os
import time
from typing import Any, Optional

from pydantic import BaseModel

from cpath.schemas import ProjectState
from cpath.v6.interfaces import Ambiguity, CandidateAction, DecisionRecord, Estimate, canonical_hash

MANDATORY_ORDER = ("replan", "clarify", "verify")


def voc_enabled() -> bool:
    return os.environ.get("CPATH_V6_VOC", "1") != "0"


class Pending(BaseModel):
    """The plan decision currently in flight (from the world model / conductor)."""

    decision_id: str
    kind: str  # the economic action the decision executes: "execute", "reserve", "investigate"
    lever_ids: list[str] = []
    question_id: Optional[str] = None
    approval_id: Optional[str] = None
    approval_status: str = "none"  # none / requested / granted / invalidated / expired / used
    approval_usable: bool = False
    approval_reason: str = ""


class MetaInput(BaseModel):
    mission_id: str
    day: int
    world_version: int = 0
    contract_hash: str = ""
    milestone: Optional[str] = None
    required_day: Optional[int] = None
    delay_cost_usd_per_day: Estimate = Estimate(unit="USD/day")
    budget_usd: Optional[float] = None  # hard budget term from the contract
    spent_usd: float = 0.0
    committed: list[str] = []  # lever ids already bought
    open_ambiguities: list[Ambiguity] = []  # unresolved
    invalidated_decisions: list[str] = []  # since the last plan
    unverified_mandatory: list[str] = []  # fact / claim ids the plan relies on that need human verification
    pending: Optional[Pending] = None
    executed_kinds: list[str] = []  # economic actions already executed in this mission
    completion_met: bool = False
    needs_economics: bool = True  # the contract asks for a schedule / cost decision
    llm_available: bool = False
    llm_used: bool = False
    model_budget_left_usd: float = 0.0
    llm_call_cost: Estimate = Estimate(value=0.05, unit="USD/call", source="prior",
                                       note="list-price token estimate for one interpretation call")
    p_misinterpretation: Estimate = Estimate(unit="probability", source="unknown")
    approval_latency_days: int = 1
    voc: Optional[bool] = None  # None = environment (CPATH_V6_VOC)
    reliability_target: Optional[float] = None  # chance constraint P(on time) >= target from the contract
    reliable_plan: Optional[dict] = None  # the validated plan (lever_ids, cost_usd, lower_bound, ...) meeting it


RESULT_CLASSES = {
    "exact_expectimax": "proven_optimal",  # exact enumeration of the joint belief: optimal for the stated model
    "bounded_lookahead": "estimated",  # Monte Carlo expectimax: an estimate with sampling error
    "myopic_voi": "heuristic",
    "rule_override": "mandatory_rule",  # chosen by a safety / authorization rule, not by optimization
    "deterministic_route": "deterministic_route",
}


def result_class(method: str) -> str:
    """How strong the claim behind a decision is: proven_optimal (for the model), validated_feasible (chance
    constraint certified on fresh samples), estimated (sampled), heuristic, or mandatory_rule."""
    return RESULT_CLASSES.get(method, "heuristic")


def _est(v: Optional[float], source: str, unit: str = "USD", n: int = 0, note: str = "", lo=None, hi=None) -> Estimate:
    return Estimate(value=None if v is None else round(float(v), 2), lo=lo, hi=hi, unit=unit, source=source, n=n,
                    note=note)  # type: ignore[arg-type]


def _lever_cost(state: ProjectState, ids: list[str], day: int) -> float:
    from cpath.engine import voi

    lv = {x.id: x for x in state.levers}
    return float(sum(voi.price(lv[i], day) for i in ids if i in lv))


def plan_economics(state: ProjectState, inp: MetaInput) -> dict:
    """Run the exact / bounded expectimax at `day` and at `day + 1` (for the cost of waiting)."""
    from cpath.engine import voi

    if not inp.milestone or inp.delay_cost_usd_per_day.value is None:
        return {"ok": False, "reason": "no milestone or no delay cost: the economics are undefined"}
    kw = dict(milestone=inp.milestone, delay_cost_usd_per_day=float(inp.delay_cost_usd_per_day.value),
              required_day=inp.required_day, max_usd=inp.budget_usd, committed=list(inp.committed),
              spent_usd=inp.spent_usd, approval_latency_days=inp.approval_latency_days)
    t0 = time.perf_counter()
    now = voi.rank_questions(state, today=inp.day, **kw)
    later = voi.rank_questions(state, today=inp.day + 1, **kw)
    return {"ok": now.get("needs_human_reason") is None, "reason": now.get("needs_human_reason") or "",
            "now": now, "later": later, "latency_ms": int((time.perf_counter() - t0) * 1000)}


def _project_candidates(state: ProjectState, inp: MetaInput, econ: dict) -> tuple[list[CandidateAction], dict]:
    now, later = econ["now"], econ["later"]
    exact = bool(now["belief"].get("exact"))
    src = "measured" if exact else "conservative"
    note = f"{now['belief'].get('method')} over {now['belief'].get('scenarios')} scenarios"
    out: list[CandidateAction] = []
    act = now["act"]
    act_cost = _lever_cost(state, act["lever_ids"], inp.day)
    out.append(CandidateAction(
        id="act_now", kind="execute", target="+".join(act["lever_ids"]) or "no levers",
        params={"lever_ids": act["lever_ids"], "option": "act now"},
        direct_cost_usd=_est(act_cost, "measured", note="lever prices today"),
        expected_loss_usd=_est(act["value"] - act_cost, src, note="E[delay loss] " + note),
        requires_approval=bool(act["lever_ids"])))
    out.append(CandidateAction(
        id="do_nothing", kind="escalate", target="accept the expected delay", params={"option": "do nothing"},
        expected_loss_usd=_est(act["nothing"], src, note="E[delay loss] with no recovery action, " + note),
        requires_approval=False))
    for q in now.get("ask", []):
        res = list(q.get("reserve") or [])
        res_cost = float(q.get("reservation_cost_usd") or 0.0) if res else 0.0
        direct = float(q["cost_usd"]) + res_cost + _lever_cost(state, list(q.get("commit_now") or []), inp.day)
        out.append(CandidateAction(
            id=f"ask:{q['question_id']}", kind="reserve" if res else "investigate", target=q["question_id"],
            params={"question_id": q["question_id"], "reserve": res, "commit_now": q.get("commit_now") or [],
                    "then": q.get("then", []), "answer_day": q.get("answer_day")},
            direct_cost_usd=_est(direct, "measured", note="question cost + reservation fee + levers bought now"),
            latency_days=_est(q.get("delay_days", 0), "prior", unit="days",
                              note="answer latency (in the model: no extra latency cost)"),
            expected_loss_usd=_est(q["Q_ask"] - direct, src, note="E[loss] after acting on the answer, " + note),
            value_of_information_usd=_est(q.get("net_value"), src,
                                          note="E[loss | act now] - E[loss | ask, then act]; net of cost and delay"),
            requires_approval=True))
    wait_v = later["decision"]["value"]
    out.append(CandidateAction(
        id="wait", kind="wait", target="one day", params={"until_day": inp.day + 1},
        latency_days=_est(1, "measured", unit="days"),
        expected_loss_usd=_est(wait_v, src, note="the same expectimax re-solved at day + 1 (prices, expiries)"),
        requires_approval=False))
    best_v = min(act["value"], now["decision"]["value"])
    info = {"exact": exact, "belief": now["belief"], "engine_decision": now["decision"],
            "loss_spread_usd": max(0.0, float(act["nothing"]) - float(best_v)), "best_value_usd": best_v,
            "wait_opportunity_cost_usd": round(float(wait_v) - float(now["decision"]["value"]), 2),
            "expiring": now.get("expiring", []), "dont_chase": now.get("dont_chase", [])}
    return out, info


def _reliability_candidates(state: ProjectState, inp: MetaInput, info: dict) -> list[CandidateAction]:
    """The chance-constrained plan as a candidate. Only it (or an approved execution of it) can satisfy the
    constraint; other project actions are inadmissible under it (see `_admissibility`)."""
    plan = inp.reliable_plan or {}
    remaining = [i for i in plan.get("lever_ids", []) if i not in set(inp.committed)]
    out: list[CandidateAction] = []
    if not remaining:
        return out
    cost = _lever_cost(state, remaining, inp.day)
    dpd = inp.delay_cost_usd_per_day.value
    edl = plan.get("expected_days_late")
    loss = _est(float(dpd) * float(edl), "measured", note="E[days late] on the validation samples x delay cost") if (
        dpd is not None and edl is not None) else _est(0.0, "conservative", note="no delay cost in the contract: "
                                                                                    "minimum cost subject to the "
                                                                                    "chance constraint")
    out.append(CandidateAction(
        id="act_reliable", kind="execute", target="+".join(remaining),
        params={"lever_ids": remaining, "option": "chance-constrained plan", "p_target": inp.reliability_target,
                "lower_bound": plan.get("lower_bound"), "result_class": "validated_feasible"},
        direct_cost_usd=_est(cost, "measured", note="lever prices today"), expected_loss_usd=loss,
        requires_approval=True))
    if inp.pending is not None and not any(c.id == "wait" for c in out):
        out.append(CandidateAction(id="wait", kind="wait", target="human authorization",
                                   params={"until_day": inp.day + 1}, expected_loss_usd=loss,
                                   latency_days=_est(1, "measured", unit="days"), requires_approval=False))
    return out


def _meta_candidates(inp: MetaInput, info: dict) -> list[CandidateAction]:
    out: list[CandidateAction] = []
    if inp.invalidated_decisions:
        out.append(CandidateAction(id="replan", kind="replan", target=",".join(inp.invalidated_decisions),
                                   params={"invalidated": inp.invalidated_decisions}))
    for a in inp.open_ambiguities:
        if a.consequential and not a.resolution:
            out.append(CandidateAction(id=f"clarify:{a.id}", kind="clarify", target=a.id,
                                       params={"question": a.question, "options": a.options},
                                       latency_days=_est(1, "prior", unit="days", note="human answer latency"),
                                       requires_approval=False))
    for fid in inp.unverified_mandatory:
        out.append(CandidateAction(id=f"verify:{fid}", kind="verify", target=fid,
                                   latency_days=_est(1, "prior", unit="days", note="engineer review latency"),
                                   params={"why": "engineering / legal fact: human-confirmed before consequential use"}))
    if inp.llm_available and not inp.llm_used:
        p = inp.p_misinterpretation
        p_val = p.value if p.value is not None else 0.10
        p_src = p.source if p.value is not None else "prior"
        cons = float(info.get("loss_spread_usd", 0.0))
        voc = p_val * cons
        out.append(CandidateAction(
            id="invoke_llm:interpret", kind="invoke_llm", target="interpret_objective",
            params={"purpose": "independent interpretation of the objective (second reading)"},
            direct_cost_usd=inp.llm_call_cost,
            value_of_computation_usd=_est(voc, "conservative" if p_src != "measured" else "measured",
                                          note=f"P(misinterpretation) {p_val:g} ({p_src}, n={p.n}) x consequence "
                                               f"bound {cons:,.0f} (loss spread across plans)"),
            expected_loss_usd=_est(max(0.0, float(info.get("best_value_usd", 0.0)) - voc), "conservative",
                                   note="best plan loss minus the VOC bound"),
            requires_approval=False))
    if "exact" in info:  # solver time: more scenarios / validation samples
        exact = bool(info["exact"])
        out.append(CandidateAction(
            id="compute:refine", kind="compute", target="expectimax",
            params={"purpose": "re-solve with more scenarios or validation samples"},
            direct_cost_usd=_est(0.0, "measured", note="local CPU only"),
            latency_days=_est(0, "measured", unit="days"),
            value_of_computation_usd=_est(0.0, "measured", note="exact enumeration: the decision cannot change")
            if exact else _est(None, "unknown", note="Monte Carlo: no measured sampling-error bound on the loss gap"),
            expected_loss_usd=_est(float(info.get("best_value_usd", 0.0)), "measured" if exact else "conservative",
                                   note="the best plan's loss after refining (unchanged when exact)"),
            requires_approval=False))
    if inp.completion_met:
        out.append(CandidateAction(id="complete", kind="complete", target="mission",
                                   expected_loss_usd=_est(0.0, "measured", note="every completion condition holds")))
    return out


def _admissibility(c: CandidateAction, inp: MetaInput) -> None:
    reasons = []
    consequential = c.kind in ("execute", "reserve", "investigate") and (c.requires_approval or c.kind != "wait")
    if consequential and c.id != "do_nothing":
        if any(a.consequential and not a.resolution for a in inp.open_ambiguities):
            reasons.append("a consequential ambiguity in the goal contract is unresolved (clarify first)")
        if inp.unverified_mandatory:
            reasons.append("the plan relies on engineering / legal facts not yet human-verified")
        if inp.invalidated_decisions:
            reasons.append("the evidence under an earlier decision changed (replan first)")
    if inp.budget_usd is not None and c.direct_cost_usd.value:
        if inp.spent_usd + float(c.direct_cost_usd.value) > inp.budget_usd + 1e-9 and c.kind != "invoke_llm":
            reasons.append(f"exceeds the contract budget ({inp.spent_usd + c.direct_cost_usd.value:,.0f} > "
                           f"{inp.budget_usd:,.0f} USD)")
    if c.kind == "invoke_llm":
        cost = float(inp.llm_call_cost.value or 0.0)
        if inp.model_budget_left_usd <= 0 or cost > inp.model_budget_left_usd:
            reasons.append("no authorized model budget left for this call")
        voc = c.value_of_computation_usd.value if c.value_of_computation_usd else 0.0
        use_voc = inp.voc if inp.voc is not None else voc_enabled()
        if use_voc and (voc or 0.0) < cost:
            reasons.append(f"value of computation bound {voc or 0:,.2f} USD < call cost {cost:,.2f} USD")
    if c.kind == "compute":
        v = c.value_of_computation_usd
        if v is None or v.value is None:
            reasons.append("value of computation unknown (no measured sampling-error bound): not chosen on economics")
        elif v.value <= float(c.direct_cost_usd.value or 0.0):
            reasons.append(f"value of computation {v.value:,.2f} USD does not exceed its cost")
    if c.kind == "complete" and (inp.pending is not None or inp.invalidated_decisions):
        reasons.append("a decision is still in flight")
    if inp.reliability_target is not None and c.id != "act_reliable" and not c.id.startswith("execute:"):
        p = inp.reliability_target
        if c.kind in ("execute", "reserve", "investigate") or c.id == "do_nothing":
            reasons.append(f"violates the chance constraint P(on time) >= {p:.0%}: only the validated plan "
                           f"certifies it")
        elif c.kind == "wait" and inp.pending is None:
            reasons.append(f"waiting is not certified to keep P(on time) >= {p:.0%} (options and prices move)")
    if c.kind in ("execute", "reserve", "investigate") and c.requires_approval and inp.pending is not None:
        p = inp.pending
        same = c.params.get("lever_ids", None) == p.lever_ids or c.target == (p.question_id or "")
        if same and p.approval_status == "requested":
            reasons.append("authorization requested; waiting for a human decision")
    if reasons:
        c.admissible = False
        c.inadmissible_reasons = reasons


def _score(c: CandidateAction) -> float:
    el = c.expected_loss_usd.value if c.expected_loss_usd and c.expected_loss_usd.value is not None else float("inf")
    return el + float(c.direct_cost_usd.value or 0.0)


def decide(state: ProjectState, inp: MetaInput, econ: Optional[dict] = None) -> tuple[DecisionRecord, dict]:
    """-> (DecisionRecord, info). Deterministic given (state, inp)."""
    assumptions = ["money is modeled USD; probabilities are modeled under the project's stated distributions",
                   "mandatory overrides (authorization, clarification, verification, replanning, budgets) are applied "
                   "before any economic comparison"]
    cands: list[CandidateAction] = []
    info: dict[str, Any] = {}
    method = "rule_override"
    if inp.needs_economics:
        econ = econ if econ is not None else plan_economics(state, inp)
        if econ.get("ok"):
            pc, info = _project_candidates(state, inp, econ)
            cands += pc
            method = "exact_expectimax" if info["exact"] else "bounded_lookahead"
            info["engine_latency_ms"] = econ.get("latency_ms", 0)
        else:
            info["economics_unavailable"] = econ.get("reason", "")
            if inp.reliable_plan is None:
                cands.append(CandidateAction(id="escalate", kind="escalate", target="needs_human",
                                             params={"reason": econ.get("reason", "")},
                                             expected_loss_usd=_est(None, "unknown")))
    if inp.reliable_plan is not None:
        rc = _reliability_candidates(state, inp, info)
        if any(c.id == "wait" for c in cands):
            rc = [c for c in rc if c.id != "wait"]
        cands += rc
    cands += _meta_candidates(inp, info)
    if inp.pending is not None and inp.pending.approval_usable:
        p = inp.pending
        cands.append(CandidateAction(id=f"execute:{p.decision_id}", kind="execute", target=p.decision_id,
                                     params={"decision_id": p.decision_id, "approval_id": p.approval_id,
                                             "lever_ids": p.lever_ids, "question_id": p.question_id},
                                     expected_loss_usd=_est(info.get("best_value_usd", 0.0), "measured",
                                                            note="the approved plan"),
                                     requires_approval=False))
    for c in cands:
        _admissibility(c, inp)
    admissible = [c for c in cands if c.admissible]
    chosen: Optional[CandidateAction] = None
    for kind in MANDATORY_ORDER:
        chosen = next((c for c in admissible if c.kind == kind), None)
        if chosen is not None:
            method = "rule_override"
            break
    if chosen is None:
        ex = next((c for c in admissible if c.id.startswith("execute:")), None)
        done = next((c for c in admissible if c.kind == "complete"), None)
        if ex is not None:
            chosen, method = ex, "rule_override"  # an approved, still-valid plan is executed, never re-litigated
        elif done is not None:
            chosen, method = done, "rule_override"
    if chosen is None and admissible:
        # ties (to the cent) go to making progress rather than waiting, then to the id (determinism)
        chosen = min(admissible, key=lambda c: (round(_score(c), 2), c.kind == "wait", c.id))
    if chosen is None:
        chosen = CandidateAction(id="escalate", kind="escalate", target="needs_human",
                                 params={"reason": "no admissible action"})
        cands.append(chosen)
    if inp.pending is not None and inp.pending.approval_status == "requested":
        blocked = [c for c in cands if not c.admissible and any("waiting for a human" in r for r in
                                                                c.inadmissible_reasons)]
        if blocked and _score(blocked[0]) <= _score(chosen):
            chosen = next((c for c in cands if c.id == "wait"), chosen)
            assumptions.append("the best plan awaits human authorization; the controller waits")
    rationale = _rationale(chosen, cands, method)
    info["value_table"] = value_table(cands, chosen.id)
    rec = DecisionRecord(id=f"DR-{inp.mission_id}-{inp.world_version}-{inp.day}-" +
                            canonical_hash([c.model_dump(mode="json") for c in cands])[:8],
                         mission_id=inp.mission_id, world_version=inp.world_version, contract_hash=inp.contract_hash,
                         day=inp.day, candidates=cands, chosen=chosen.id, method=method,  # type: ignore[arg-type]
                         horizon=2 if method in ("exact_expectimax", "bounded_lookahead") else 1,
                         rationale=rationale, assumptions=assumptions)
    return rec, info


def value_table(cands: list[CandidateAction], chosen: str) -> list[dict]:
    """One row per candidate action (act, ask, reserve, wait, escalate, clarify, verify, replan, invoke a model,
    compute, authorize/execute, complete): its value of information / computation, cost, latency and why it is
    (in)admissible. Numbers carry their source; unknown stays unknown."""
    def v(e: Optional[Estimate]):
        return None if e is None else {"value": e.value, "source": e.source, "note": e.note}

    return [{"id": c.id, "kind": c.kind, "chosen": c.id == chosen, "admissible": c.admissible,
             "reasons": c.inadmissible_reasons, "expected_loss_usd": v(c.expected_loss_usd),
             "direct_cost_usd": v(c.direct_cost_usd), "latency_days": v(c.latency_days),
             "voi_usd": v(c.value_of_information_usd), "voc_usd": v(c.value_of_computation_usd),
             "score_usd": None if not c.expected_loss_usd or c.expected_loss_usd.value is None else round(_score(c), 2),
             "result_class": c.params.get("result_class")} for c in cands]


def _rationale(c: CandidateAction, cands: list[CandidateAction], method: str) -> str:
    if method == "rule_override":
        return f"Mandatory rule: {c.kind} {c.target} comes before any economic choice."
    ranked = sorted((x for x in cands if x.admissible), key=lambda x: (round(_score(x), 2), x.kind == "wait", x.id))
    parts = [f"Chose {c.id} ({c.kind}): expected loss + cost {_score(c):,.0f} USD"]
    if len(ranked) > 1:
        nxt = next(x for x in ranked if x.id != c.id)
        parts.append(f"next best {nxt.id} at {_score(nxt):,.0f} USD (+{_score(nxt) - _score(c):,.0f})")
    if c.value_of_information_usd and c.value_of_information_usd.value:
        parts.append(f"value of information {c.value_of_information_usd.value:,.0f} USD")
    n_in = sum(1 for x in cands if not x.admissible)
    if n_in:
        parts.append(f"{n_in} candidate(s) inadmissible by mandatory rules")
    return "; ".join(parts) + "."


# --------------------------------------------------------------------------- decision boundaries (heatmaps)

PROJECT_PARAMS = {"delay_cost_usd_per_day", "day"}
VOC_PARAMS = {"p_misinterpretation", "consequence_usd", "model_cost_usd"}
_DEFAULT_RANGES = {"delay_cost_usd_per_day": (2_000.0, 200_000.0), "day": (0.0, 20.0),
                   "p_misinterpretation": (0.0, 0.5), "consequence_usd": (0.0, 500_000.0),
                   "model_cost_usd": (0.01, 5.0)}


def _grid(name: str, fixed: dict, n: int) -> list[float]:
    lo, hi = fixed.get(f"{name}_range", _DEFAULT_RANGES[name])
    if n == 1:
        return [float(lo)]
    vals = [float(lo) + (float(hi) - float(lo)) * i / (n - 1) for i in range(n)]
    return [round(v) for v in vals] if name == "day" else vals


def sweep(param_x: str, param_y: str, fixed: dict, n: int = 21) -> dict:
    """Decision boundaries of the controller over two parameters.

    Project sweep (x, y in {delay_cost_usd_per_day, day}): the expectimax choice (act now / ask / reserve+ask / wait
    / do nothing) on the demo project (or `fixed["project_path"]`). VOC sweep (x, y in {p_misinterpretation,
    consequence_usd, model_cost_usd}): whether the controller invokes a model for a second interpretation.
    Values are modeled; `label` says so."""
    n = max(2, min(int(n), 41))
    if {param_x, param_y} <= PROJECT_PARAMS and param_x != param_y:
        from cpath.engine import voi
        from cpath.project import load_project

        state = load_project(fixed["project_path"]) if fixed.get("project_path") else load_project()
        ms = fixed.get("milestone") or state.milestones[0].id
        xs, ys = _grid(param_x, fixed, n), _grid(param_y, fixed, n)
        cells = []
        for y in ys:
            for x in xs:
                p = {param_x: x, param_y: y}
                r = voi.rank_questions(state, ms, float(p.get("delay_cost_usd_per_day",
                                                              fixed.get("delay_cost_usd_per_day", 50_000.0))),
                                       today=int(p.get("day", fixed.get("day", 0))))
                cells.append({"x": x, "y": y, "choice": r["decision"]["choice"],
                              "value_usd": r["decision"]["value"], "act_usd": r["act"]["value"]})
        return {"kind": "project", "param_x": param_x, "param_y": param_y, "xs": xs, "ys": ys, "cells": cells,
                "milestone": ms, "label": "modeled", "method": "voi.rank_questions (exact joint enumeration)"}
    if {param_x, param_y} <= VOC_PARAMS and param_x != param_y:
        xs, ys = _grid(param_x, fixed, n), _grid(param_y, fixed, n)
        cells = []
        for y in ys:
            for x in xs:
                p = {"p_misinterpretation": fixed.get("p_misinterpretation", 0.1),
                     "consequence_usd": fixed.get("consequence_usd", 100_000.0),
                     "model_cost_usd": fixed.get("model_cost_usd", 0.05), param_x: x, param_y: y}
                voc = p["p_misinterpretation"] * p["consequence_usd"]
                cells.append({"x": x, "y": y, "choice": "invoke_llm" if voc >= p["model_cost_usd"] else "skip",
                              "voc_usd": round(voc, 4), "cost_usd": p["model_cost_usd"]})
        return {"kind": "voc", "param_x": param_x, "param_y": param_y, "xs": xs, "ys": ys, "cells": cells,
                "label": "modeled", "method": "VOC <= P(misinterpretation) x consequence vs call cost"}
    raise ValueError(f"unsupported sweep pair ({param_x}, {param_y}); use two of {sorted(PROJECT_PARAMS)} or two of "
                     f"{sorted(VOC_PARAMS)}")
