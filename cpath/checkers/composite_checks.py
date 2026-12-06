"""Checkers for the composable primitives Buffer and DelayCost (H1). Own arithmetic; no solver import.

Every primitive in a compiled job must have a checker, or dispatch hands the job to a human. These two make
"protect Hall 2 with a 3-day buffer" and "delays cost $20k per day" verifiable instead of merely parsed.
"""
from __future__ import annotations

from cpath.checkers.schedule_checks import _finish_day, _get
from cpath.registry import register_checker
from cpath.schemas import ProjectState, Verdict


def check_buffer(primitive, state: ProjectState, plan: dict) -> Verdict:
    ms_id, days = _get(primitive, "milestone"), int(_get(primitive, "days"))
    ms = next((m for m in state.milestones if m.id == ms_id), None)
    if ms is None:
        return Verdict(check="buffer", passed=False, detail=f"unknown milestone {ms_id}")
    fin = _finish_day(plan, ms_id)
    if fin is None:
        return Verdict(check="buffer", passed=False, detail=f"no finish day for {ms_id} in plan")
    limit = ms.required_day - days  # read from the project, not from the compiled Deadline
    ok = fin <= limit
    return Verdict(check="buffer", passed=ok,
                   detail=f"{ms_id} finishes day {fin}; required {ms.required_day} minus {days}-day buffer = {limit}")


def check_delay_cost(primitive, state: ProjectState, plan: dict) -> Verdict:
    want = float(_get(primitive, "usd_per_day"))
    used = plan.get("delay_cost_usd_per_day") if isinstance(plan, dict) else None
    if used is None:
        return Verdict(check="delay_cost", passed=False,
                       detail="the engine did not report which delay cost it used; cannot confirm it used yours")
    ok = abs(float(used) - want) < 0.005
    return Verdict(check="delay_cost", passed=ok,
                   detail=f"engine used ${float(used):,.0f}/day {'==' if ok else '!='} job's ${want:,.0f}/day")


register_checker("buffer", check_buffer)
register_checker("delay_cost", check_delay_cost)


def check_trigger(primitive, state: ProjectState, plan: dict) -> Verdict:
    """The result reports this trigger's evaluation, the comparison is right (own allowlisted operator table),
    and float_days (deterministic) is recomputed independently from the raw network. The trigger is a
    condition, not a goal: the verdict is "evaluated correctly", fired or not; "unknown" fails (cannot confirm)."""
    import operator

    from cpath.engine.checker import _Net

    ops = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
    metric, ms, op, thr = (_get(primitive, k) for k in ("metric", "milestone", "op", "threshold"))
    rows = plan.get("triggers") if isinstance(plan, dict) else None
    row = next((r for r in rows or [] if r.get("metric") == metric and r.get("milestone") == ms
                and r.get("op") == op and abs(float(r.get("threshold", float("nan"))) - float(thr)) < 1e-12), None)
    if row is None:
        return Verdict(check="trigger", passed=False, detail=f"trigger {metric} {op} {thr} on {ms} was not evaluated")
    if op not in ops:
        return Verdict(check="trigger", passed=False, detail=f"op {op!r} not allowed")
    v = row.get("value")
    if row.get("status") == "unknown" or v is None:
        return Verdict(check="trigger", passed=False, detail=f"{metric} of {ms} unknown: cannot confirm the trigger")
    if metric == "float_days":
        m = next((x for x in state.milestones if x.id == ms), None)
        if m is None:
            return Verdict(check="trigger", passed=False, detail=f"unknown milestone {ms}")
        own = m.required_day - _Net(state, []).earliest_finish()[m.activity]
        if own != v:
            return Verdict(check="trigger", passed=False, detail=f"float_days stated {v} != recomputed {own}")
    fired = ops[op](float(v), float(thr))
    if fired != (row.get("status") == "fired"):
        return Verdict(check="trigger", passed=False, detail=f"{metric} {v} {op} {thr} is {fired} but reported "
                                                              f"{row.get('status')}")
    return Verdict(check="trigger", passed=True,
                   detail=f"{metric} of {ms} = {v:g} {op} {thr:g}: {'fired' if fired else 'not fired'}"
                          + ("" if metric == "float_days" else " (value as computed by the engine)"))


register_checker("trigger", check_trigger)
