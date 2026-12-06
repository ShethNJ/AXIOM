"""Typed Trigger evaluator: an allowlist of metric x op x threshold. No eval(), no expression language.

One trigger semantics: the metric values come from cpath.runtime.monitor.METRICS (the runtime's allowlisted
metric functions) and the comparison from cpath.runtime.monitor.OPS. This module adds the fail-closed reading
used by the specialists and the checker: a metric that cannot be evaluated, or a non-finite value (e.g.
cost_to_target = +inf when no lever set reaches the target), is "unknown" -> the job goes to a human; it is
never compared as a number.

    evaluate_on_state(trigger, state, cache=None) -> TriggerResult     (value via runtime.monitor.METRICS)
    evaluate(trigger, metrics) -> TriggerResult
        metrics: {metric_name: value or None} for the trigger's milestone, computed by the caller (the monitor
        specialist computes them with the engines). A metric the caller could not compute (None / missing)
        makes the result "unknown" - never silently "not fired".

Metrics (schemas.Trigger.metric): p_on_time (probability in [0, 1]), float_days (days, may be negative),
expected_days_late (days >= 0), cost_to_target (USD >= 0; None = no lever set reaches the target).
Ops: <, <=, >, >= mapped to the operator module; nothing else is accepted.
"""
from __future__ import annotations

import math
import operator
from dataclasses import asdict, dataclass
from typing import Any, Optional

try:
    from cpath.runtime.monitor import OPS  # the one comparison table
except ImportError:  # pragma: no cover - runtime package absent
    OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
METRICS = {
    "p_on_time": (0.0, 1.0),
    "float_days": (-math.inf, math.inf),
    "expected_days_late": (0.0, math.inf),
    "cost_to_target": (0.0, math.inf),
}


class TriggerError(ValueError):
    pass


@dataclass
class TriggerResult:
    metric: str
    milestone: str
    op: str
    threshold: float
    value: Optional[float]
    status: str  # "fired" | "not_fired" | "unknown"
    detail: str

    @property
    def fired(self) -> bool:
        return self.status == "fired"

    def as_dict(self) -> dict:
        return asdict(self)


def _get(t: Any, k: str):
    return t.get(k) if isinstance(t, dict) else getattr(t, k, None)


def validate(trigger: Any) -> tuple[str, str, str, float]:
    """Type-check a Trigger (model or dict) against the allowlists. Raises TriggerError."""
    metric, op, ms, thr = _get(trigger, "metric"), _get(trigger, "op"), _get(trigger, "milestone"), _get(trigger, "threshold")
    if metric not in METRICS:
        raise TriggerError(f"metric {metric!r} is not allowed (allowed: {', '.join(METRICS)})")
    if op not in OPS:
        raise TriggerError(f"op {op!r} is not allowed (allowed: {', '.join(OPS)})")
    if not isinstance(ms, str) or not ms:
        raise TriggerError("trigger needs a milestone id")
    if isinstance(thr, bool) or not isinstance(thr, (int, float)) or not math.isfinite(float(thr)):
        raise TriggerError(f"threshold {thr!r} is not a finite number")
    lo, hi = METRICS[metric]
    if not (lo <= float(thr) <= hi):
        raise TriggerError(f"threshold {thr} is outside the range of {metric} [{lo}, {hi}]")
    return metric, op, ms, float(thr)


def evaluate(trigger: Any, metrics: dict[str, Optional[float]]) -> TriggerResult:
    metric, op, ms, thr = validate(trigger)
    v = metrics.get(metric)
    if v is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return TriggerResult(metric, ms, op, thr, None, "unknown",
                             f"{metric} of {ms} could not be computed: the trigger cannot be evaluated")
    fired = OPS[op](float(v), thr)
    return TriggerResult(metric, ms, op, thr, float(v), "fired" if fired else "not_fired",
                         f"{metric} of {ms} = {float(v):g} {op} {thr:g} is {'true' if fired else 'false'}")


def evaluate_on_state(trigger: Any, state, cache: Optional[dict] = None) -> TriggerResult:
    """Value from the runtime's metric function for this metric (same semantics as the job runner), then the
    fail-closed comparison above. An evaluation error or a non-finite value -> "unknown" with the reason."""
    metric, op, ms, thr = validate(trigger)
    from cpath.runtime import monitor as rtm

    spec = rtm.METRICS.get(metric)
    if spec is None:
        return TriggerResult(metric, ms, op, thr, None, "unknown", f"metric {metric} has no runtime evaluator")
    try:
        v = spec[1](state, ms, {} if cache is None else cache)
    except Exception as e:  # noqa: BLE001 - fail closed with the reason
        return TriggerResult(metric, ms, op, thr, None, "unknown",
                             f"{metric} of {ms} could not be evaluated ({type(e).__name__}: {e}): the trigger "
                             f"cannot be evaluated")
    if v is not None and isinstance(v, (int, float)) and math.isinf(float(v)) and metric == "cost_to_target":
        return TriggerResult(metric, ms, op, thr, None, "unknown",
                             f"no admissible lever set brings {ms} back to its required day: cost_to_target is "
                             f"undefined (not a number to compare)")
    return evaluate(trigger, {metric: v})
