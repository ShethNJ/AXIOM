"""V1 chance-constrained recovery: cheapest lever set whose MODELED P(on time) meets a target.

Method (KICKOFF_v5 section 4, H1 task V1):
1. Candidates = every lever valid today (valid_until_day >= state.today). No criticality filter, no
   branch-and-bound: EVERY compatible subset (excludes respected, optional budget) is evaluated on one shared
   search set of n_search common-random-number samples (stream 0).
2. Candidates meeting the target on the search point estimate are ordered by (cost, #levers, ids).
   The first k (k = min(max_claims, #candidates), fixed before any validation) are each validated on their
   OWN fresh independent set of n_valid samples (streams 1..k) with a one-sided Wilson lower bound at
   alpha/k (Bonferroni across the k claims shown). The cheapest one whose LCB >= target is accepted; if the
   cheapest fails, the result says so and names the next cheapest that passed. Never re-tuned on a used set.
3. min_expected_loss: cost + usd_per_day * E[days late] (search set), re-estimated on a fresh set.
4. frontier: cheapest set at each modeled reliability level (Pareto: cost vs P(on time)).

Everything is a MODELED probability under the stated synthetic distributions, for a FIXED lever set bought
today (not an adaptive policy that could react to later information).
"""
from __future__ import annotations

from itertools import combinations
from statistics import NormalDist
from typing import Optional

import numpy as np

from cpath.engine import stochastic as st
from cpath.engine.stochastic import wilson_lower
from cpath.schemas import Lever, ProjectState

MAX_LEVERS = 16  # 65,536 subsets: still exhaustive; beyond this we refuse rather than prune
SEARCH_STREAM = 0
REPORT_STREAM = 1000
LOSS_STREAM = 2000

POLICY_NOTE = ("Reliability of a FIXED lever set bought today, not of an adaptive policy that could react to "
               "later information. Probabilities are modeled under the stated synthetic distributions: "
               "statistical estimates, not forecasts or guarantees.")
OPTIMALITY_NOTE = ("Cheapest lever set meeting the target on the sample-average problem, exact over every "
                   "compatible subset of the levers available today. Its modeled reliability is validated on "
                   "independent samples with a one-sided Wilson lower bound (Bonferroni across the claims shown).")


def price(lv: Lever, day: int) -> float:
    """Price on `day` = cost of the last cost_schedule entry with from_day <= day (else cost_usd)."""
    c = lv.cost_usd
    for from_day, cost in sorted(lv.cost_schedule or []):
        if from_day <= day:
            c = cost
    return float(c)


def available(state: ProjectState) -> tuple[list[Lever], list[str]]:
    """(levers buyable today, ids of expired ones)."""
    ok, expired = [], []
    for lv in state.levers:
        (ok if lv.valid_until_day is None or state.today <= lv.valid_until_day else expired).append(lv)
    return ok, [lv.id for lv in expired]


def _compatible(combo) -> bool:
    ids = {lv.id for lv in combo}
    return not any(x in ids for lv in combo for x in lv.excludes)


def lever_subsets(state: ProjectState, max_usd: Optional[float] = None):
    """Every compatible subset of today's levers: list of (ids, cost). Raises ValueError past MAX_LEVERS."""
    avail, _ = available(state)
    if len(avail) > MAX_LEVERS:
        raise ValueError(f"{len(avail)} levers available: exhaustive enumeration is capped at {MAX_LEVERS}")
    out = []
    for k in range(len(avail) + 1):
        for combo in combinations(avail, k):
            if not _compatible(combo):
                continue
            cost = sum(price(lv, state.today) for lv in combo)
            if max_usd is not None and cost > max_usd + 1e-9:
                continue
            out.append(([lv.id for lv in combo], cost))
    return out


def _z(alpha: float) -> float:
    return NormalDist().inv_cdf(1.0 - alpha)


def _eval_subsets(state, m, draws, subsets, net):
    rows = []
    for ids, cost in subsets:
        fin, _ = st.finish_days(state, draws.base, ids, net)
        f = fin[m.id]
        on = f <= m.required_day
        late = np.maximum(0, f - m.required_day)
        if draws.weights is None:
            p, edl, x = float(on.mean()), float(late.mean()), int(on.sum())
        else:
            p, edl, x = float(np.sum(draws.weights * on)), float(np.sum(draws.weights * late)), None
        rows.append({"lever_ids": ids, "cost_usd": cost, "p_on_time": p, "successes": x,
                     "expected_days_late": edl})
    return rows


def _nominal_finish(state, m, ids, net) -> int:
    fin, _ = st.finish_days(state, net.nominal[None, :], ids, net)
    return int(fin[m.id][0])


def _needs_human(reason: str, **extra) -> dict:
    return {"status": "needs_human", "needs_human": True, "reason": reason, "label": "modeled", **extra}


def min_cost_for_reliability(state: ProjectState, milestone: str, minimum: float, n_search: int = 2000,
                             n_valid: int = 10000, seed: int = 0, job=None, max_usd: Optional[float] = None,
                             max_claims: int = 3, alpha: float = 0.05) -> dict:
    problems = st.unsupported(state, job)
    if problems:
        return _needs_human("unsupported input: " + "; ".join(problems), unsupported=problems)
    if not (0.0 < minimum <= 1.0):
        return _needs_human(f"reliability target {minimum!r} is not a probability in (0, 1]")
    try:
        m = state.milestone(milestone)
    except StopIteration:
        return _needs_human(f"no milestone {milestone!r}")
    try:
        subsets = lever_subsets(state, max_usd)
    except ValueError as e:
        return _needs_human(str(e))
    net = st._net(state)
    _, expired = available(state)
    search = st.draw(state, n_search, seed, SEARCH_STREAM)
    rows = _eval_subsets(state, m, search, subsets, net)
    best = max(rows, key=lambda r: (r["p_on_time"], -r["cost_usd"], -len(r["lever_ids"])))
    cands = sorted([r for r in rows if r["p_on_time"] >= minimum],
                   key=lambda r: (r["cost_usd"], len(r["lever_ids"]), sorted(r["lever_ids"])))
    base = {
        "label": "modeled", "milestone_id": m.id, "required_day": m.required_day, "minimum": minimum,
        "policy_note": POLICY_NOTE, "optimality_note": OPTIMALITY_NOTE,
        "search": {"seed": seed, "stream": SEARCH_STREAM, "n": n_search, "weighted": False,
                   "subsets_evaluated": len(rows), "levers_considered": [lv.id for lv in available(state)[0]],
                   "levers_expired": expired, "budget_usd": max_usd},
        "candidates_meeting_point_estimate": len(cands),
        "best_achievable": {**best, "new_earliest_day": _nominal_finish(state, m, best["lever_ids"], net),
                            "p_on_time_lcb_search": wilson_lower(best["successes"], n_search)},
    }
    if not cands:
        b = best
        return {**base, "status": "unreachable", "needs_human": True, "accepted": None, "claims": [],
                "reason": (f"No combination of available levers reaches {minimum:.0%} modeled P(on time) for {m.id}: "
                           f"the best ({', '.join(b['lever_ids']) or 'no levers'}, ${b['cost_usd']:,.0f}) reaches "
                           f"{b['p_on_time']:.1%} on the search set (lower bound "
                           f"{base['best_achievable']['p_on_time_lcb_search']:.1%}).")}
    k = min(max_claims, len(cands))
    a_k = alpha / k
    z = _z(a_k)
    claims = []
    for i, c in enumerate(cands[:k]):
        stream = SEARCH_STREAM + 1 + i
        vd = st.draw(state, n_valid, seed, stream)
        f = st.finish_days(state, vd.base, c["lever_ids"], net)[0][m.id]
        x = int((f <= m.required_day).sum())
        lcb = wilson_lower(x, n_valid, z)
        claims.append({"rank": i + 1, "lever_ids": c["lever_ids"], "cost_usd": c["cost_usd"],
                       "p_on_time_search": c["p_on_time"],
                       "new_earliest_day": _nominal_finish(state, m, c["lever_ids"], net),
                       "validation": {"seed": seed, "stream": stream, "n": n_valid, "successes": x,
                                      "p_hat": x / n_valid, "lcb": lcb, "z": z, "alpha": a_k, "k": k,
                                      "weighted": False,
                                      "expected_days_late": float(np.maximum(0, f - m.required_day).mean())},
                       "passed": lcb >= minimum})
    acc = next((c for c in claims if c["passed"]), None)
    exact = st.enumerate_exact(state)
    if acc is not None and exact is not None:
        fe = st.finish_days(state, exact.base, acc["lever_ids"], net)[0][m.id]
        acc["p_on_time_exact"] = float(np.sum(exact.weights * (fe <= m.required_day)))
    notes = []
    if acc is not None and acc["rank"] > 1:
        notes.append(f"The cheapest candidate(s) by point estimate failed validation (lower bound below "
                     f"{minimum:.0%}); accepted the next cheapest candidate meeting the point estimate "
                     f"({', '.join(acc['lever_ids'])}, ${acc['cost_usd']:,.0f}).")
    reason = None
    if acc is None:
        reason = (f"None of the {k} cheapest candidates meeting {minimum:.0%} on the search estimate passed "
                  f"validation (one-sided Wilson lower bound at alpha {a_k:.4f} below target); not accepted.")
    return {**base, "status": "accepted" if acc else "not_validated", "needs_human": acc is None,
            "reason": reason, "notes": notes, "k_claims": k, "alpha_per_claim": a_k, "z": z,
            "claims": claims, "accepted": acc}


def min_expected_loss(state: ProjectState, milestone: str, usd_per_day: float, n_search: int = 2000,
                      n_valid: int = 10000, seed: int = 0, job=None, max_usd: Optional[float] = None) -> dict:
    """argmin over compatible subsets of cost + usd_per_day * E[days late] (search set); re-estimated fresh."""
    problems = st.unsupported(state, job)
    if problems:
        return _needs_human("unsupported input: " + "; ".join(problems), unsupported=problems)
    m = state.milestone(milestone)
    try:
        subsets = lever_subsets(state, max_usd)
    except ValueError as e:
        return _needs_human(str(e))
    net = st._net(state)
    search = st.draw(state, n_search, seed, SEARCH_STREAM)
    rows = _eval_subsets(state, m, search, subsets, net)
    for r in rows:
        r["expected_loss_usd"] = r["cost_usd"] + usd_per_day * r["expected_days_late"]
    best = min(rows, key=lambda r: (r["expected_loss_usd"], r["cost_usd"], len(r["lever_ids"])))
    vd = st.draw(state, n_valid, seed, LOSS_STREAM)
    f = st.finish_days(state, vd.base, best["lever_ids"], net)[0][m.id]
    late = np.maximum(0, f - m.required_day)
    edl = float(late.mean())
    se = float(late.std(ddof=1) / np.sqrt(n_valid))
    return {"status": "ok", "needs_human": False, "label": "modeled", "milestone_id": m.id,
            "usd_per_day": usd_per_day, "lever_ids": best["lever_ids"], "cost_usd": best["cost_usd"],
            "new_earliest_day": _nominal_finish(state, m, best["lever_ids"], net),
            "expected_days_late_search": best["expected_days_late"],
            "expected_loss_usd_search": best["expected_loss_usd"],
            "validation": {"seed": seed, "stream": LOSS_STREAM, "n": n_valid, "expected_days_late": edl,
                           "expected_days_late_ci95": [max(0.0, edl - 1.96 * se), edl + 1.96 * se],
                           "expected_loss_usd": best["cost_usd"] + usd_per_day * edl,
                           "p_on_time": float((f <= m.required_day).mean())},
            "search": {"seed": seed, "stream": SEARCH_STREAM, "n": n_search, "subsets_evaluated": len(rows)},
            "policy_note": POLICY_NOTE}


def frontier(state: ProjectState, milestone: str, n_search: int = 2000, seed: int = 0, job=None,
             max_usd: Optional[float] = None) -> list[dict]:
    """Cheapest lever set at each modeled reliability level (search set, CRN): strictly increasing P with cost."""
    if st.unsupported(state, job):
        return []
    m = state.milestone(milestone)
    net = st._net(state)
    rows = _eval_subsets(state, m, st.draw(state, n_search, seed, SEARCH_STREAM), lever_subsets(state, max_usd), net)
    rows.sort(key=lambda r: (r["cost_usd"], -r["p_on_time"], len(r["lever_ids"]), sorted(r["lever_ids"])))
    out, best_p = [], -1.0
    for r in rows:
        if r["p_on_time"] > best_p + 1e-12:
            best_p = r["p_on_time"]
            out.append({**r, "label": "modeled", "n": n_search, "seed": seed, "stream": SEARCH_STREAM})
    return out
