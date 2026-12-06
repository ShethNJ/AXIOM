"""Primitive checkers for Deadline and Budget. Own arithmetic on the plan result dict; no solver import.

plan_result_dict may be a RecoveryPlan dict (new_earliest_day, cost_usd), a RecoverResult dict (best_plan: {...}),
or a MilestoneStatus-like dict (earliest_day).

The finish day is never read from the plan (R-MATH-7): own_finish re-derives it from the raw state with the
independent checker's fixpoint (cpath.engine.checker._Net) and the plan's lever_ids; for a quotation purchase
with the quote's lead time in place of the supply activities it lists; for a resource-constrained sequence
from its schedule after cpath.engine.checker.verify_sequence has checked it (a feasible witness). A stated
finish that differs from the re-derived one fails the check.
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


def _quote_state(state: ProjectState, qid: str) -> tuple[Optional[ProjectState], str]:
    """Own model of a quotation purchase: the first activity of attributes["replaces"] takes the quoted lead
    time, the others 0 (the quote covers them)."""
    q = next((x for x in state.quotes if x.id == qid), None)
    if q is None:
        return None, f"unknown quotation {qid}"
    rep = [x.strip() for x in str((q.attributes or {}).get("replaces", "")).split(",") if x.strip()]
    acts = {a.id for a in state.activities}
    if not rep or any(r not in acts for r in rep):
        return None, f"quotation {qid} does not say which supply activities it covers"
    work = state.model_copy(deep=True)
    by = {a.id: a for a in work.activities}
    for i, r in enumerate(rep):
        by[r].duration.nominal_days = int(q.lead_time_days) if i == 0 else 0
    return work, f"with quotation {qid}'s {q.lead_time_days}-day lead time"


def own_finish(state: ProjectState, plan: dict, milestone: str) -> tuple[Optional[int], str]:
    """(finish day re-derived independently, how) or (None, why not)."""
    from cpath.engine.checker import _Net, verify_sequence

    plan = plan if isinstance(plan, dict) else {}
    if milestone.endswith("-ORDER") and plan.get("chosen_quote_id"):
        return int(state.today), "the order is placed on the decision day"
    m = next((x for x in state.milestones if x.id == milestone), None)
    if m is None:
        return None, f"unknown milestone {milestone}"
    if isinstance(plan.get("schedule"), dict) and plan.get("capacities") is not None and "arcs" in plan:
        v = verify_sequence(state, plan)
        if not v.passed:
            return None, f"sequence not verified: {v.detail}"
        nominal = {a.id: a.duration.nominal_days for a in state.activities}
        try:
            durs = {k: int(x) for k, x in plan["durations"].items()}
        except (KeyError, TypeError, ValueError):
            return None, "sequence without durations"
        if durs != nominal:
            return None, "the sequence's durations are not the nominal durations: deadline not confirmed"
        return int(plan["schedule"][m.activity][1]), "from the independently verified resource-feasible schedule"
    work, how = state, "re-derived from the network"
    if plan.get("chosen_quote_id"):
        work, how = _quote_state(state, plan["chosen_quote_id"])
        if work is None:
            return None, how
    ids = list(_plan(plan).get("lever_ids") or [])
    try:
        ef = _Net(work, ids).earliest_finish()
    except KeyError as e:
        return None, f"unknown lever or activity {e}"
    except ValueError as e:
        return None, str(e)
    return ef[m.activity], how + (f" with levers {', '.join(ids)}" if ids else "")


def check_deadline(primitive, state: ProjectState, plan: dict) -> Verdict:
    ms = _get(primitive, "milestone")
    day = _get(primitive, "day")
    if isinstance(plan, dict) and plan.get("milestone_id") not in (None, ms) and "best_plan" in plan:
        return Verdict(check="deadline", passed=False, detail=f"plan is for {plan.get('milestone_id')}, not {ms}")
    fin, how = own_finish(state, plan, ms)
    if fin is None:
        return Verdict(check="deadline", passed=False, detail=f"cannot re-derive the finish of {ms}: {how}")
    stated = _finish_day(plan, ms) if isinstance(plan, dict) else None
    if stated is not None and stated != fin and not ms.endswith("-ORDER"):
        return Verdict(check="deadline", passed=False,
                       detail=f"plan states {ms} finishes day {stated}; re-derived day {fin} ({how})")
    ok = fin <= day
    return Verdict(check="deadline", passed=ok,
                   detail=f"{ms} finishes day {fin} {'<=' if ok else '>'} required day {day} ({how})")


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
