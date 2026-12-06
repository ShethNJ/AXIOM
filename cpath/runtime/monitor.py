"""Monitor (G6): typed Triggers evaluated when simulated time advances.

A `schemas.Trigger` names a metric, a milestone, a comparison and a threshold. Evaluation is ALLOWLISTED:
each metric maps to one function that reads one registered analyzer's public Envelope result; the
comparison is one of four operator functions. Nothing is parsed or eval()'d.

  metric               analyzer   value
  float_days           diagnose   required_day - earliest_day of the milestone (negative = late)
  p_on_time            risk       modeled P(on time) of the milestone with no levers (needs duration outcomes)
  expected_days_late   risk       modeled E[days late] of the milestone with no levers
  cost_to_target       recover    cost (USD) of the cheapest certified lever set meeting the required day;
                                  unknown (fail closed, fired=None) if no admissible set reaches it

Fail closed: a trigger whose metric cannot be evaluated (analyzer missing, engine error, milestone unknown)
is reported with fired=None and an error; the job runner treats that like a fired trigger (re-plan,
pending approvals invalidated) and says why.
"""
from __future__ import annotations

import math
import operator
from typing import Callable, Optional

from cpath.schemas import Deadline, JobProgram, ProjectState, Trigger

OPS: dict[str, Callable[[float, float], bool]] = {"<": operator.lt, "<=": operator.le, ">": operator.gt,
                                                  ">=": operator.ge}


def _analyzer_result(name: str, state: ProjectState, job: Optional[JobProgram], cache: dict) -> dict:
    key = (name, job.model_dump_json() if job else None)
    if key not in cache:
        from cpath import registry

        registry.load_plugins()
        an = registry.ANALYZERS.get(name)
        if an is None:
            raise LookupError(f"analyzer {name!r} is not registered")
        cache[key] = an.run(state, job).result
    return cache[key]


def _float_days(state: ProjectState, milestone: str, cache: dict) -> float:
    res = _analyzer_result("diagnose", state, None, cache)
    row = next((m for m in res.get("milestones", []) if m["milestone_id"] == milestone), None)
    if row is None:
        raise LookupError(f"diagnose has no milestone {milestone!r}")
    return float(row["required_day"] - row["earliest_day"])


def _risk_stat(key: str) -> Callable[[ProjectState, str, dict], float]:
    def fn(state: ProjectState, milestone: str, cache: dict) -> float:
        res = _analyzer_result("risk", state, None, cache)
        if "milestones" not in res:
            raise LookupError("risk analyzer gave no milestone statistics: " + "; ".join(res.get("unsupported", [])))
        stats = res["milestones"].get(milestone)
        if stats is None:
            raise LookupError(f"risk has no milestone {milestone!r}")
        return float(stats[key])
    return fn


def _cost_to_target(state: ProjectState, milestone: str, cache: dict) -> float:
    m = next((x for x in state.milestones if x.id == milestone), None)
    if m is None:
        raise LookupError(f"project has no milestone {milestone!r}")
    job = JobProgram(job_id="monitor", raw_text=f"monitor cost_to_target {milestone}", objective="min_cost",
                     constraints=[Deadline(milestone=milestone, day=m.required_day)])
    res = _analyzer_result("recover", state, job, cache)
    best = res.get("best_plan")
    if not best:  # fail closed: an unreachable target is "unknown", never a number
        raise LookupError(f"no admissible lever set brings {milestone} back to day {m.required_day}")
    return float(best["cost_usd"])


METRICS: dict[str, tuple[str, Callable[[ProjectState, str, dict], float]]] = {
    "float_days": ("diagnose", _float_days),
    "p_on_time": ("risk", _risk_stat("p_on_time")),
    "expected_days_late": ("risk", _risk_stat("expected_days_late")),
    "cost_to_target": ("recover", _cost_to_target),
}


def triggers(program: JobProgram) -> list[Trigger]:
    return [c for c in program.constraints if isinstance(c, Trigger)]


def state_on_day(state: ProjectState, day: int) -> ProjectState:
    """A deep copy of the project as seen on `day` (never mutates the caller's state)."""
    return state.model_copy(deep=True, update={"today": int(day)})


def evaluate(trigger: Trigger, state: ProjectState, cache: Optional[dict] = None) -> dict:
    """-> {"trigger", "metric", "analyzer", "value", "fired": True|False|None, "error", "detail"}."""
    cache = {} if cache is None else cache
    out = {"trigger": trigger.model_dump(), "metric": trigger.metric, "analyzer": None, "value": None,
           "fired": None, "error": None, "detail": ""}
    spec = METRICS.get(trigger.metric)
    op = OPS.get(trigger.op)
    if spec is None or op is None:  # unreachable through the schema; kept for hand-built dicts
        out["error"] = f"metric {trigger.metric!r} / op {trigger.op!r} is not allowlisted"
        return out
    out["analyzer"] = spec[0]
    try:
        value = spec[1](state, trigger.milestone, cache)
    except Exception as e:  # noqa: BLE001 - fail closed, with the reason
        out["error"] = f"{type(e).__name__}: {e}"
        out["detail"] = f"{trigger.metric} of {trigger.milestone} could not be evaluated: {out['error']}"
        return out
    out["value"] = value
    out["fired"] = bool(op(value, float(trigger.threshold)))
    out["detail"] = (f"{trigger.metric}({trigger.milestone}) = {value:g} {trigger.op} {trigger.threshold:g}: "
                     + ("FIRED" if out["fired"] else "not fired"))
    return out


def evaluate_all(program: JobProgram, state: ProjectState, day: Optional[int] = None) -> list[dict]:
    st = state if day is None else state_on_day(state, day)
    cache: dict = {}
    return [evaluate(t, st, cache) for t in triggers(program)]
