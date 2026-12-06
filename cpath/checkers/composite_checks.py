"""Checkers for the composable primitives Buffer and DelayCost (H1). Own arithmetic; no solver import.

Every primitive in a compiled job must have a checker, or dispatch hands the job to a human. These two make
"protect Hall 2 with a 3-day buffer" and "delays cost $20k per day" verifiable instead of merely parsed.
"""
from __future__ import annotations

from cpath.checkers.schedule_checks import _finish_day, _get, own_finish
from cpath.registry import register_checker
from cpath.schemas import ProjectState, Verdict


def check_buffer(primitive, state: ProjectState, plan: dict) -> Verdict:
    ms_id, days = _get(primitive, "milestone"), int(_get(primitive, "days"))
    ms = next((m for m in state.milestones if m.id == ms_id), None)
    if ms is None:
        return Verdict(check="buffer", passed=False, detail=f"unknown milestone {ms_id}")
    fin, how = own_finish(state, plan, ms_id)  # R-MATH-7: re-derived, never the solver's number
    if fin is None:
        return Verdict(check="buffer", passed=False, detail=f"cannot re-derive the finish of {ms_id}: {how}")
    stated = _finish_day(plan, ms_id) if isinstance(plan, dict) else None
    if stated is not None and stated != fin:
        return Verdict(check="buffer", passed=False,
                       detail=f"plan states {ms_id} finishes day {stated}; re-derived day {fin} ({how})")
    limit = ms.required_day - days  # read from the project, not from the compiled Deadline
    ok = fin <= limit
    return Verdict(check="buffer", passed=ok,
                   detail=f"{ms_id} finishes day {fin} ({how}); required {ms.required_day} minus {days}-day "
                          f"buffer = {limit}")


def check_delay_cost(primitive, state: ProjectState, plan: dict) -> Verdict:
    """The rate is the job's (read from the primitive, R-MATH-15), every rate the result reports equals it, a
    job rate carries no cap / steps (the job's DelayCost replaces the fact entirely), and the expected-loss
    figure is re-derived from the reported cost and expected days late at the job's rate."""
    want = float(_get(primitive, "usd_per_day"))
    plan = plan if isinstance(plan, dict) else {}
    used = plan.get("delay_cost_usd_per_day")
    if used is None:
        return Verdict(check="delay_cost", passed=False,
                       detail="the engine did not report which delay cost it used; cannot confirm it used yours")
    rates = [("delay_cost_usd_per_day", used)]
    loss = plan.get("expected_loss") if isinstance(plan.get("expected_loss"), dict) else None
    descs = [("delay_loss", plan.get("delay_loss"))]
    if loss is not None:
        rates.append(("expected_loss.usd_per_day", loss.get("usd_per_day")))
        descs.append(("expected_loss.delay_loss", loss.get("delay_loss")))
    for k, d in descs:
        if isinstance(d, dict):
            rates.append((f"{k}.usd_per_day", d.get("usd_per_day")))
            if d.get("cap_usd") is not None or d.get("steps"):
                return Verdict(check="delay_cost", passed=False,
                               detail=f"{k} has a cap or steps, but the job's DelayCost is a flat ${want:,.0f}/day")
    for k, r in rates:
        if r is None:
            continue
        if abs(float(r) - want) >= 0.005:
            return Verdict(check="delay_cost", passed=False,
                           detail=f"{k} = ${float(r):,.2f}/day != job's ${want:,.0f}/day")
    extra = ""
    if loss is not None and loss.get("expected_loss_usd_search") is not None:
        try:
            own = float(loss.get("cost_usd") or 0.0) + want * float(loss["expected_days_late_search"])
            got = float(loss["expected_loss_usd_search"])
        except (KeyError, TypeError, ValueError):
            return Verdict(check="delay_cost", passed=False, detail="expected loss reported without its parts")
        if abs(own - got) > 1e-6 * max(1.0, abs(own)):
            return Verdict(check="delay_cost", passed=False,
                           detail=f"expected loss ${got:,.2f} != cost + ${want:,.0f}/day x E[days late] = ${own:,.2f}")
        extra = f"; expected loss ${got:,.0f} re-derived at that rate"
    return Verdict(check="delay_cost", passed=True,
                   detail=f"engine used ${float(used):,.0f}/day == job's ${want:,.0f}/day{extra}")


register_checker("buffer", check_buffer)
register_checker("delay_cost", check_delay_cost)


def check_trigger(primitive, state: ProjectState, plan: dict) -> Verdict:
    """The result reports this trigger's evaluation and it is right. One semantics: the comparison table is
    cpath.runtime.monitor.OPS. float_days is recomputed independently from the raw network (checker._Net);
    the modelled metrics (p_on_time, expected_days_late, cost_to_target) are re-evaluated through the runtime's
    metric functions and must match the reported value exactly (seeded, so reproducible). The trigger is a
    condition, not a goal: the verdict is "evaluated correctly", fired or not. "unknown" fails (fail closed)."""
    from cpath.engine.checker import _Net
    from cpath.runtime.monitor import OPS

    metric, ms, op, thr = (_get(primitive, k) for k in ("metric", "milestone", "op", "threshold"))
    rows = plan.get("triggers") if isinstance(plan, dict) else None
    row = next((r for r in rows or [] if r.get("metric") == metric and r.get("milestone") == ms
                and r.get("op") == op and abs(float(r.get("threshold", float("nan"))) - float(thr)) < 1e-12), None)
    if row is None:
        return Verdict(check="trigger", passed=False, detail=f"trigger {metric} {op} {thr} on {ms} was not evaluated")
    if op not in OPS:
        return Verdict(check="trigger", passed=False, detail=f"op {op!r} not allowed")
    v = row.get("value")
    if row.get("status") == "unknown" or v is None:
        return Verdict(check="trigger", passed=False,
                       detail=f"{metric} of {ms} unknown: cannot confirm the trigger ({row.get('detail', '')})")
    m = next((x for x in state.milestones if x.id == ms), None)
    if m is None:
        return Verdict(check="trigger", passed=False, detail=f"unknown milestone {ms}")
    if metric == "float_days":
        try:
            own = m.required_day - _Net(state, []).earliest_finish()[m.activity]
        except ValueError as e:
            return Verdict(check="trigger", passed=False, detail=str(e))
        how = "recomputed independently"
    else:
        from cpath.ir.evaluate import evaluate_on_state

        again = evaluate_on_state(primitive, state)
        if again.status == "unknown":
            return Verdict(check="trigger", passed=False, detail=again.detail)
        own, how = again.value, "re-evaluated by the runtime metric function"
    if abs(float(own) - float(v)) > 1e-9:
        return Verdict(check="trigger", passed=False, detail=f"{metric} stated {v} != {how} {own}")
    fired = OPS[op](float(v), float(thr))
    if fired != (row.get("status") == "fired"):
        return Verdict(check="trigger", passed=False,
                       detail=f"{metric} {v} {op} {thr} is {fired} but reported {row.get('status')}")
    return Verdict(check="trigger", passed=True,
                   detail=f"{metric} of {ms} = {float(v):g} {op} {float(thr):g}: {'fired' if fired else 'not fired'} "
                          f"({how})")


register_checker("trigger", check_trigger)
