"""Primitive checkers for Deadline and Budget. Own arithmetic on the plan result dict; no solver import.

plan_result_dict may be a RecoveryPlan dict (new_earliest_day, cost_usd), a RecoverResult dict (best_plan: {...}),
or a MilestoneStatus-like dict (earliest_day).
"""
from __future__ import annotations

from typing import Optional

from cpath.registry import register_checker
from cpath.schemas import ProjectState, Verdict


def _price_on(lever, day: int) -> float:
    """INTERFACES: price on day t = cost of the last cost_schedule entry with from_day <= t, else cost_usd."""
    price = float(lever.cost_usd)
    for from_day, cost in sorted(lever.cost_schedule or [], key=lambda e: e[0]):
        if from_day <= day:
            price = float(cost)
    return price


def _get(d, key):
    return d.get(key) if isinstance(d, dict) else getattr(d, key, None)


def _plan(plan: dict) -> dict:
    if isinstance(plan, dict) and isinstance(plan.get("best_plan"), dict):
        return plan["best_plan"]
    return plan or {}


def _finish_day(plan: dict, milestone: str) -> Optional[int]:
    p = _plan(plan)
    for key in ("new_earliest_day", "earliest_day"):
        if p.get(key) is not None:
            return int(p[key])
    for ms in (plan.get("milestones") or []) if isinstance(plan, dict) else []:
        if ms.get("milestone_id") == milestone:
            return int(ms["earliest_day"])
    return None


def check_deadline(primitive, state: ProjectState, plan: dict) -> Verdict:
    ms = _get(primitive, "milestone")
    day = _get(primitive, "day")
    if isinstance(plan, dict) and plan.get("milestone_id") not in (None, ms) and "best_plan" in plan:
        return Verdict(check="deadline", passed=False, detail=f"plan is for {plan.get('milestone_id')}, not {ms}")
    fin = _finish_day(plan, ms)
    if fin is None:
        return Verdict(check="deadline", passed=False, detail=f"no finish day for {ms} in plan")
    ok = fin <= day
    return Verdict(check="deadline", passed=ok, detail=f"{ms} finishes day {fin} {'<=' if ok else '>'} required day {day}")


def check_budget(primitive, state: ProjectState, plan: dict) -> Verdict:
    max_usd = float(_get(primitive, "max_usd"))
    p = _plan(plan)
    ids = p.get("lever_ids") or []
    levers = {lv.id: lv for lv in state.levers}
    unknown = [i for i in ids if i not in levers]
    if unknown:
        return Verdict(check="budget", passed=False, detail=f"unknown levers {unknown}")
    day = state.today
    own = sum(_price_on(levers[i], day) for i in ids)
    qid = plan.get("chosen_quote_id") if isinstance(plan, dict) else None
    if qid is not None:  # a quotation purchase (procurement specialist): its quoted price, read from the project
        q = next((x for x in state.quotes if x.id == qid), None)
        if q is None:
            return Verdict(check="budget", passed=False, detail=f"unknown quotation {qid}")
        own += float(q.price_usd)
    stated = p.get("cost_usd")
    if stated is not None and abs(float(stated) - own) > 0.005:
        return Verdict(check="budget", passed=False,
                       detail=f"stated cost ${float(stated):,.0f} != lever prices on day {day} ${own:,.0f}")
    ok = own <= max_usd + 1e-9
    return Verdict(check="budget", passed=ok, detail=f"cost ${own:,.0f} {'<=' if ok else '>'} budget ${max_usd:,.0f}")


register_checker("deadline", check_deadline)
register_checker("budget", check_budget)
