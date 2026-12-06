"""Checker for the Probability primitive (V1). Own arithmetic; does NOT import the solver or the sampler.

It does not re-simulate. It checks, on the plan result dict:
- the plan is for the primitive's milestone and has a validated reliability claim;
- the validation sample is unweighted, has n > 0, and was drawn independently of the search sample
  (different (seed, stream) than the search set);
- the stated lower bound equals a one-sided Wilson lower bound recomputed here from (successes, n, z),
  with z consistent with the stated alpha;
- that lower bound >= the primitive's minimum.
Accepted shapes: the risk analyzer result ({"milestone_id", "best_plan": {..., "validation"}, "search"}) or a
chance.min_cost_for_reliability dict ({"milestone_id", "accepted": {..., "validation"}, "search"}).
"""
from __future__ import annotations

import math
from statistics import NormalDist

from cpath.registry import register_checker
from cpath.schemas import ProjectState, Verdict


def _get(d, key):
    return d.get(key) if isinstance(d, dict) else getattr(d, key, None)


def _lcb(x: int, n: int, z: float) -> float:
    p = x / n
    den = 1 + z * z / n
    return max(0.0, (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / den)


def check_probability(primitive, state: ProjectState, plan: dict) -> Verdict:
    name = "probability"
    ms, minimum = _get(primitive, "milestone"), float(_get(primitive, "minimum"))
    if not isinstance(plan, dict):
        return Verdict(check=name, passed=False, detail="no plan result to check")
    if plan.get("milestone_id") not in (None, ms):
        return Verdict(check=name, passed=False, detail=f"plan is for {plan.get('milestone_id')}, not {ms}")
    chosen = plan.get("best_plan") if isinstance(plan.get("best_plan"), dict) else plan.get("accepted")
    if not isinstance(chosen, dict):
        return Verdict(check=name, passed=False, detail=f"no accepted lever set for {ms}: nothing validated")
    v = chosen.get("validation")
    search = plan.get("search")
    if not isinstance(v, dict) or not isinstance(search, dict):
        return Verdict(check=name, passed=False, detail="plan has no validation / search sample record")
    if v.get("weighted"):
        return Verdict(check=name, passed=False, detail="validation sample is weighted; Wilson bound needs unweighted samples")
    n, x = v.get("n"), v.get("successes")
    if not isinstance(n, int) or n <= 0 or not isinstance(x, int) or not (0 <= x <= n):
        return Verdict(check=name, passed=False, detail=f"invalid validation counts successes={x!r} n={n!r}")
    if (v.get("seed"), v.get("stream")) == (search.get("seed"), search.get("stream")) or v.get("stream") is None:
        return Verdict(check=name, passed=False,
                       detail="validation sample is not independent of the search sample (same seed and stream)")
    z = float(v.get("z") or 0.0)
    a = v.get("alpha")
    if a is not None and abs(NormalDist().inv_cdf(1 - float(a)) - z) > 1e-6:
        return Verdict(check=name, passed=False, detail=f"z {z:.4f} does not match alpha {a}")
    if z < NormalDist().inv_cdf(0.95) - 1e-9:
        return Verdict(check=name, passed=False, detail=f"z {z:.4f} is below the one-sided 95 % value")
    own = _lcb(x, n, z)
    stated = v.get("lcb")
    if stated is not None and abs(float(stated) - own) > 1e-9:
        return Verdict(check=name, passed=False, detail=f"stated lower bound {float(stated):.6f} != recomputed {own:.6f}")
    ok = own >= minimum
    return Verdict(check=name, passed=ok,
                   detail=(f"{ms}: validated modeled P(on time) lower bound {own:.4f} {'>=' if ok else '<'} "
                           f"target {minimum:.4f} ({x}/{n} on time, z={z:.3f}, validation stream "
                           f"{v.get('stream')} != search stream {search.get('stream')})"))


register_checker("probability", check_probability)
