"""Checker for the Probability primitive (V1). Own arithmetic; does NOT import the solver or the sampler.

It does not re-simulate. It checks, on the plan result dict:
- the plan is for the primitive's milestone and has a validated reliability claim;
- the validation sample is unweighted, has n > 0, and was drawn independently of the search sample
  (different (seed, stream) than the search set);
- Bonferroni over the claims displayed: with k claims (max of k_claims, len(claims), the record's k) the
  record's alpha must be <= 0.05 / k and z >= the one-sided normal quantile for 0.05 / k (k = 3: z = 2.128);
- the claim was validated against the right day: the job's Deadline for this milestone (from plan["program"],
  else the echoed plan["job_deadline_day"]), else the milestone's contract required day;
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


def _k_claims(plan: dict, v: dict) -> int:
    ks = [1]
    for src in (plan, plan.get("chance") if isinstance(plan.get("chance"), dict) else {}):
        if isinstance(src.get("k_claims"), int):
            ks.append(src["k_claims"])
        if isinstance(src.get("claims"), list):
            ks.append(len(src["claims"]))
    if isinstance(v.get("k"), int):
        ks.append(v["k"])
    return max(ks)


def _job_day(plan: dict, ms: str):
    prog = plan.get("program")
    if isinstance(prog, dict):
        days = [c.get("day") for c in prog.get("constraints") or []
                if isinstance(c, dict) and c.get("type") == "deadline" and c.get("milestone") == ms]
        days = [d for d in days if isinstance(d, int)]
        if days:
            return min(days), "job deadline (program)"
    if isinstance(plan.get("job_deadline_day"), int):
        return plan["job_deadline_day"], "job deadline (echoed by the analyzer)"
    return None, None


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
    k = _k_claims(plan, v)
    a_req = 0.05 / k
    z_req = NormalDist().inv_cdf(1 - a_req)
    if (a is not None and float(a) > a_req + 1e-12) or z < z_req - 1e-9:
        return Verdict(check=name, passed=False,
                       detail=(f"{k} claim(s) displayed: Bonferroni needs alpha <= {a_req:.4f} (z >= {z_req:.3f}); "
                               f"the record uses alpha {a} (z {z:.3f})"))
    try:
        contract = state.milestone(ms).required_day
    except StopIteration:
        return Verdict(check=name, passed=False, detail=f"no milestone {ms} in the project")
    job_day, src = _job_day(plan, ms)
    day, src = (job_day, src) if job_day is not None else (contract, "contract required day")
    if v.get("required_day") != day:
        return Verdict(check=name, passed=False,
                       detail=(f"claim validated against day {v.get('required_day')!r}, but the {src} for {ms} "
                               f"is day {day}"))
    own = _lcb(x, n, z)
    stated = v.get("lcb")
    if stated is not None and abs(float(stated) - own) > 1e-9:
        return Verdict(check=name, passed=False, detail=f"stated lower bound {float(stated):.6f} != recomputed {own:.6f}")
    ok = own >= minimum
    return Verdict(check=name, passed=ok,
                   detail=(f"{ms} by day {day}: validated modeled P(on time) lower bound {own:.4f} "
                           f"{'>=' if ok else '<'} target {minimum:.4f} ({x}/{n} on time, z={z:.3f} for {k} claim(s), "
                           f"validation stream "
                           f"{v.get('stream')} != search stream {search.get('stream')})"))


register_checker("probability", check_probability)
