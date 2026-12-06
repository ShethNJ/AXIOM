"""Checkers for Window and ResourceCapacity. Own code; the resource check uses the independent
cpath.engine.checker.verify_sequence (which never imports the solver).

window             the activity's start day lies inside [earliest, latest]. The start is never read on trust:
                   from a sequenced result, only after verify_sequence accepts its schedule (a feasible
                   witness); otherwise re-derived as the earliest start with the plan's levers by the
                   checker's own fixpoint (cpath.engine.checker._Net).
resource_capacity  the result carries a sequenced schedule whose capacity for the resource is <= the
                   primitive's, and verify_sequence accepts it (within capacity; unordered pairs overlapped).
"""
from __future__ import annotations

from typing import Optional

from cpath.registry import register_checker
from cpath.schemas import ProjectState, Verdict


def _get(d, key):
    return d.get(key) if isinstance(d, dict) else getattr(d, key, None)


def _start(state: ProjectState, plan: dict, act: str) -> tuple[Optional[int], str]:
    from cpath.engine.checker import _Net, verify_sequence

    plan = plan if isinstance(plan, dict) else {}
    sch = plan.get("schedule")
    if isinstance(sch, dict) and plan.get("capacities") is not None and "arcs" in plan:
        v = verify_sequence(state, plan)
        if not v.passed:
            return None, f"sequence not verified: {v.detail}"
        if not isinstance(sch.get(act), (list, tuple)):
            return None, f"no start for {act} in the sequence"
        return int(sch[act][0]), "verified sequenced schedule"
    bp = plan.get("best_plan") if isinstance(plan.get("best_plan"), dict) else plan
    ids = list(bp.get("lever_ids") or [])
    try:
        return _Net(state, ids).earliest_start()[act], "earliest start re-derived" + (
            f" with levers {', '.join(ids)}" if ids else "")
    except KeyError as e:
        return None, f"unknown lever or activity {e}"
    except ValueError as e:
        return None, str(e)


def check_window(primitive, state: ProjectState, plan: dict) -> Verdict:
    act, lo, hi = _get(primitive, "activity"), _get(primitive, "earliest"), _get(primitive, "latest")
    if act not in {a.id for a in state.activities}:
        return Verdict(check="window", passed=False, detail=f"unknown activity {act}")
    s, how = _start(state, plan, act)
    if s is None:
        return Verdict(check="window", passed=False, detail=f"cannot confirm the start of {act}: {how}")
    ok = (lo is None or s >= lo) and (hi is None or s <= hi)
    return Verdict(check="window", passed=ok, detail=f"{act} starts day {s} ({how}); window [{lo}, {hi}]")


def check_resource_capacity(primitive, state: ProjectState, plan: dict) -> Verdict:
    from cpath.engine.checker import verify_sequence

    res, cap = _get(primitive, "resource"), int(_get(primitive, "capacity"))
    if _get(primitive, "windows"):
        return Verdict(check="resource_capacity", passed=False, detail="capacity windows are not supported")
    if not isinstance(plan, dict) or not isinstance(plan.get("capacities"), dict) or "schedule" not in plan:
        return Verdict(check="resource_capacity", passed=False, detail="the result has no sequenced schedule")
    used = plan["capacities"].get(res)
    if used is None or int(used) > cap:
        return Verdict(check="resource_capacity", passed=False,
                       detail=f"result sequenced {res} with capacity {used}, job allows {cap}")
    v = verify_sequence(state, plan)
    return Verdict(check="resource_capacity", passed=v.passed, detail=f"{res} <= {cap}: {v.detail}")


register_checker("window", check_window)
register_checker("resource_capacity", check_resource_capacity)
