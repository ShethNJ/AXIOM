"""Checkers for Window and ResourceCapacity. Own code; the resource check uses the independent
cpath.engine.checker.verify_sequence (which never imports the solver).

window             the activity's start day in the result lies inside [earliest, latest]. Start read from, in
                   order: result["schedule"][act] ([start, finish]), the best plan's certificate schedule
                   ("<act>.s"), or the diagnose schedule rows (es).
resource_capacity  the result carries a sequenced schedule whose capacity for the resource is <= the
                   primitive's, and verify_sequence accepts it (within capacity; unordered pairs overlapped).
"""
from __future__ import annotations

from typing import Optional

from cpath.registry import register_checker
from cpath.schemas import ProjectState, Verdict


def _get(d, key):
    return d.get(key) if isinstance(d, dict) else getattr(d, key, None)


def _start(plan: dict, act: str) -> Optional[int]:
    if not isinstance(plan, dict):
        return None
    sch = plan.get("schedule")
    if isinstance(sch, dict) and isinstance(sch.get(act), (list, tuple)):
        return int(sch[act][0])
    bp = plan.get("best_plan")
    if isinstance(bp, dict):
        cs = (bp.get("certificate") or {}).get("schedule") or {}
        if f"{act}.s" in cs:
            return int(cs[f"{act}.s"])
    if isinstance(sch, list):
        row = next((r for r in sch if isinstance(r, dict) and r.get("activity_id") == act), None)
        if row is not None:
            return int(row["es"])
    return None


def check_window(primitive, state: ProjectState, plan: dict) -> Verdict:
    act, lo, hi = _get(primitive, "activity"), _get(primitive, "earliest"), _get(primitive, "latest")
    if act not in {a.id for a in state.activities}:
        return Verdict(check="window", passed=False, detail=f"unknown activity {act}")
    s = _start(plan, act)
    if s is None:
        return Verdict(check="window", passed=False, detail=f"no start day for {act} in the result")
    ok = (lo is None or s >= lo) and (hi is None or s <= hi)
    return Verdict(check="window", passed=ok, detail=f"{act} starts day {s}; window [{lo}, {hi}]")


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
