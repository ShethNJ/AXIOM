"""Independent schedule oracle on the RAW project dict (the JSON of demo/project_alpha/project.json).

It does not use the production package and deliberately uses different formulations:
- earliest start/finish: brute-force enumeration of every backward path (no memoisation, no topological pass);
- feasibility: Floyd-Warshall all-pairs shortest paths on the distance graph (negative diagonal = infeasible);
- minimum deadline relaxation: binary search over d with Floyd-Warshall feasibility, and separately a
  linear program (scipy.optimize.linprog) "minimise d"; neither reads Delta* off a cycle weight;
- total float: all-pairs longest paths (max-plus Floyd-Warshall) from each activity to each milestone;
- cheapest recovery: exhaustive enumeration of every lever subset.

Conventions (documented decisions; the tests pin them):
- Time in integer project days, day 0 = project data date. Finish-to-start precedences:
  after.start >= before.finish + lag_days. Several precedences on one pair: all apply (the largest lag binds).
- Every activity starts on or after day 0, and on or after its release_day when one is given:
  start >= max(0, release_day). (Nothing starts before the data date.) `today` does not move this floor.
- Duration = nominal_days. Lever `shorten`: duration -> max(0, duration - effect_days) (floored at 0).
  Lever `advance_release`: release_day -> release_day - effect_days; on an activity with no release_day it
  has no effect. Because of the day-0 floor, advancing a release below 0 gains nothing past day 0.
  Several levers on one activity add up (then the floor applies). On an activity with duration.outcomes,
  apply_levers shortens every outcome too (floor 0, equal outcomes merged by summing probabilities), so
  nominal stays one of the outcomes. (Factor shifts are added after this in gen.oracle.scenarios on the
  modified project; FastNet instead floors outcome + shift - effect, which differs only when the floor binds.)
- Milestone m is met iff earliest finish of m.activity <= m.required_day.
- Delta*(m) = smallest integer d >= 0 such that the network plus the single deadline
  finish(m) <= required_day + d is feasible (other milestones' deadlines are not imposed).
  joint_delta_star = smallest d >= 0 such that all deadlines relaxed by the same d are feasible together.
- Total float of activity a = LS(a) - ES(a), LS(a) = min over milestones m reachable from a (a itself
  included) of required_day(m) - longest path from a.start to finish(m.activity). Activities from which no
  milestone is reachable get total float None (unconstrained).
- Levers available on day `today` (project["today"], default 0): valid_until_day is None or today <= it.
  Price on day t = cost of the last cost_schedule entry with from_day <= t, else cost_usd.
  Two levers are incompatible if either lists the other in `excludes`.
- Cheapest recovery: among all compatible subsets of available levers whose application meets every
  milestone deadline (or only the named milestone), the minimum total price on `today`. Ties are broken by
  fewer levers, then by the sorted id tuple; `ties` lists every minimum-cost subset.
"""
from __future__ import annotations

import copy
import itertools
import json
from pathlib import Path
from typing import Iterable, Optional

import numpy as np

INF = float("inf")
PATH_CAP = 2_000_000  # guard for the brute-force path enumeration


# --------------------------------------------------------------------------- loading and levers


def load(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _activities(project: dict) -> dict[str, dict]:
    return {a["id"]: a for a in project["activities"]}


def _duration(act: dict) -> int:
    d = act["duration"]
    return int(d["nominal_days"] if isinstance(d, dict) else d)


def _floor(act: dict) -> int:
    r = act.get("release_day")
    return 0 if r is None else max(0, int(r))


def lever_price(lever: dict, day: int) -> float:
    price = float(lever["cost_usd"])
    for from_day, cost in sorted(lever.get("cost_schedule") or [], key=lambda e: e[0]):
        if from_day <= day:
            price = float(cost)
    return price


def lever_available(lever: dict, day: int) -> bool:
    v = lever.get("valid_until_day")
    return v is None or day <= v


def compatible(levers: Iterable[dict]) -> bool:
    ids = [lv["id"] for lv in levers]
    s = set(ids)
    if len(s) != len(ids):
        return False
    return not any(x in s for lv in levers for x in (lv.get("excludes") or []))


def apply_levers(project: dict, lever_ids: Iterable[str]) -> dict:
    """Return a deep copy with the levers' effects applied (see module conventions)."""
    out = copy.deepcopy(project)
    acts = _activities(out)
    by_id = {lv["id"]: lv for lv in out.get("levers", [])}
    for lid in lever_ids:
        lv = by_id[lid]
        act = acts[lv["target"]]
        e = int(lv["effect_days"])
        if lv["kind"] == "shorten":
            if isinstance(act["duration"], dict):
                d = act["duration"]
                d["nominal_days"] = max(0, _duration(act) - e)
                if d.get("outcomes"):  # every outcome shortened (floor 0); equal outcomes merged
                    merged: dict[int, float] = {}
                    for o, p in zip(d["outcomes"], d.get("probs") or [1.0 / len(d["outcomes"])] * len(d["outcomes"])):
                        k = max(0, int(o) - e)
                        merged[k] = merged.get(k, 0.0) + float(p)
                    d["outcomes"] = sorted(merged)
                    d["probs"] = [merged[k] for k in d["outcomes"]]
            else:
                act["duration"] = max(0, _duration(act) - e)
        elif lv["kind"] == "advance_release":
            if act.get("release_day") is not None:
                act["release_day"] = int(act["release_day"]) - e
        else:
            raise ValueError(f"unknown lever kind {lv['kind']!r}")
    return out


# --------------------------------------------------------------------------- earliest times: path enumeration


def _preds(project: dict) -> dict[str, list[tuple[str, int]]]:
    preds: dict[str, list[tuple[str, int]]] = {a["id"]: [] for a in project["activities"]}
    for p in project.get("precedences", []):
        preds[p["after"]].append((p["before"], int(p.get("lag_days", 0))))
    return preds


def earliest_starts(project: dict) -> dict[str, int]:
    """ES(a) = max over every backward path v0 -> ... -> a of floor(v0) + sum(duration + lag) along it.

    Brute force: each path is enumerated explicitly (exponential in general; fine for oracle-sized nets).
    Raises ValueError on a precedence cycle.
    """
    acts = _activities(project)
    preds = _preds(project)
    counter = [0]

    def best_into(a: str, on_path: frozenset) -> int:
        # value of the best path that ends at a.start, enumerating every predecessor path without memo
        best = _floor(acts[a])
        for b, lag in preds[a]:
            if b in on_path:
                raise ValueError(f"precedence cycle through {b}")
            counter[0] += 1
            if counter[0] > PATH_CAP:
                raise RuntimeError("path enumeration cap exceeded")
            best = max(best, best_into(b, on_path | {b}) + _duration(acts[b]) + lag)
        return best

    return {a: best_into(a, frozenset({a})) for a in acts}


def earliest_finishes(project: dict) -> dict[str, int]:
    acts = _activities(project)
    es = earliest_starts(project)
    return {a: es[a] + _duration(acts[a]) for a in acts}


def milestone_finish(project: dict, milestone_id: str) -> int:
    m = next(m for m in project["milestones"] if m["id"] == milestone_id)
    return earliest_finishes(project)[m["activity"]]


# --------------------------------------------------------------------------- distance graph + Floyd-Warshall


def _distance_graph(project: dict, deadlines: dict[str, int]) -> tuple[list[str], np.ndarray]:
    """Nodes Z, a.s, a.f; W[i, j] = w for constraint t_j - t_i <= w (min over parallel edges)."""
    acts = _activities(project)
    nodes = ["Z"] + [f"{a}.{x}" for a in acts for x in ("s", "f")]
    idx = {n: i for i, n in enumerate(nodes)}
    W = np.full((len(nodes), len(nodes)), INF)
    np.fill_diagonal(W, 0.0)

    def edge(frm: str, to: str, w: float) -> None:
        i, j = idx[frm], idx[to]
        W[i, j] = min(W[i, j], w)

    for a, act in acts.items():
        d = _duration(act)
        edge(f"{a}.s", f"{a}.f", d)  # f - s <= d
        edge(f"{a}.f", f"{a}.s", -d)  # s - f <= -d
        edge(f"{a}.s", "Z", -_floor(act))  # Z - s <= -floor  (s >= floor)
    for p in project.get("precedences", []):
        edge(f"{p['after']}.s", f"{p['before']}.f", -int(p.get("lag_days", 0)))  # before.f - after.s <= -lag
    ms = {m["id"]: m for m in project["milestones"]}
    for mid, day in deadlines.items():
        edge("Z", f"{ms[mid]['activity']}.f", day)  # f - Z <= day
    return nodes, W


def floyd_warshall(W: np.ndarray) -> np.ndarray:
    D = W.copy()
    for k in range(D.shape[0]):
        D = np.minimum(D, D[:, k:k + 1] + D[k:k + 1, :])
    return D


def feasible(project: dict, deadlines: Optional[dict[str, int]] = None) -> bool:
    """Feasibility of the network with the given deadlines (default: every milestone's required_day)."""
    if deadlines is None:
        deadlines = {m["id"]: int(m["required_day"]) for m in project["milestones"]}
    _, W = _distance_graph(project, deadlines)
    D = floyd_warshall(W)
    return bool(np.all(np.diag(D) >= 0))


def earliest_times_fw(project: dict) -> dict[str, int]:
    """Earliest feasible time of every node = -(shortest distance node -> Z), no deadlines. Cross-check only."""
    nodes, W = _distance_graph(project, {})
    D = floyd_warshall(W)
    if np.any(np.diag(D) < 0):
        raise ValueError("network infeasible without deadlines")
    z = nodes.index("Z")
    return {n: int(-D[i, z]) for i, n in enumerate(nodes) if n != "Z"}


def _horizon(project: dict) -> int:
    acts = _activities(project)
    return (sum(_duration(a) for a in acts.values())
            + sum(max(0, int(p.get("lag_days", 0))) for p in project.get("precedences", []))
            + max([_floor(a) for a in acts.values()] + [0]))


def delta_star(project: dict, milestone_id: str) -> int:
    """Smallest d >= 0 with the single deadline required_day + d feasible (binary search, Floyd-Warshall)."""
    m = next(m for m in project["milestones"] if m["id"] == milestone_id)
    req = int(m["required_day"])
    if feasible(project, {milestone_id: req}):
        return 0
    lo, hi = 0, max(1, _horizon(project) - req + 1)  # lo infeasible, hi feasible
    if not feasible(project, {milestone_id: req + hi}):
        raise ValueError("network infeasible for any deadline (precedence cycle?)")
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if feasible(project, {milestone_id: req + mid}):
            hi = mid
        else:
            lo = mid
    return hi


def joint_delta_star(project: dict) -> int:
    """Smallest d >= 0 such that every milestone deadline relaxed by d is feasible simultaneously."""
    reqs = {m["id"]: int(m["required_day"]) for m in project["milestones"]}

    def ok(d: int) -> bool:
        return feasible(project, {k: v + d for k, v in reqs.items()})

    if ok(0):
        return 0
    lo, hi = 0, max(1, _horizon(project) - min(reqs.values()) + 1)
    if not ok(hi):
        raise ValueError("network infeasible for any deadline")
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if ok(mid) else (mid, hi)
    return hi


def delta_star_lp(project: dict, milestone_id: Optional[str] = None) -> float:
    """Same quantity by linear programming: minimise d s.t. all constraints, deadline(s) relaxed by d, d >= 0.

    milestone_id=None relaxes every milestone deadline by the same d (= joint_delta_star).
    """
    from scipy.optimize import linprog

    ms = [m for m in project["milestones"] if milestone_id is None or m["id"] == milestone_id]
    nodes, W = _distance_graph(project, {})
    n = len(nodes)
    idx = {x: i for i, x in enumerate(nodes)}
    rows, rhs = [], []
    for i in range(n):
        for j in range(n):
            if i != j and W[i, j] < INF:  # t_j - t_i <= W
                r = np.zeros(n + 1)
                r[j] += 1
                r[i] -= 1
                rows.append(r)
                rhs.append(W[i, j])
    for m in ms:  # t_f - t_Z - d <= req
        r = np.zeros(n + 1)
        r[idx[f"{m['activity']}.f"]] = 1
        r[idx["Z"]] = -1
        r[n] = -1
        rows.append(r)
        rhs.append(int(m["required_day"]))
    c = np.zeros(n + 1)
    c[n] = 1.0
    bounds = [(None, None)] * n + [(0, None)]
    bounds[idx["Z"]] = (0, 0)
    res = linprog(c, A_ub=np.array(rows), b_ub=np.array(rhs), bounds=bounds, method="highs")
    if res.status != 0:
        raise ValueError(f"LP failed: {res.message}")
    return float(res.x[n])


# --------------------------------------------------------------------------- total float: all-pairs longest paths


def total_floats(project: dict, sink_anchor: Optional[str] = None) -> dict[str, Optional[int]]:
    """Total float relative to milestone required days (module conventions).

    sink_anchor (alternative convention, used only to characterise production behaviour):
    "nonmilestone" also anchors every sink activity (no successors) that is not a milestone activity at the
    project horizon T = max(max earliest finish, max required_day); "all" anchors every sink at T.
    """
    acts = _activities(project)
    ids = list(acts)
    k = {a: i for i, a in enumerate(ids)}
    n = len(ids)
    NEG = -INF
    L = np.full((n, n), NEG)  # L[a, b] = longest path a.start -> b.start
    np.fill_diagonal(L, 0.0)
    for p in project.get("precedences", []):
        a, b = p["before"], p["after"]
        L[k[a], k[b]] = max(L[k[a], k[b]], _duration(acts[a]) + int(p.get("lag_days", 0)))
    for m in range(n):  # max-plus Floyd-Warshall
        L = np.maximum(L, L[:, m:m + 1] + L[m:m + 1, :])
    es = earliest_starts(project)
    anchors = [(m["activity"], int(m["required_day"])) for m in project["milestones"]]
    if sink_anchor is not None:
        T = max([es[a] + _duration(acts[a]) for a in ids] + [day for _, day in anchors])
        has_succ = {p["before"] for p in project.get("precedences", [])}
        m_acts = {m["activity"] for m in project["milestones"]}
        for s in ids:
            if s not in has_succ and (sink_anchor == "all" or s not in m_acts):
                anchors.append((s, T))
    out: dict[str, Optional[int]] = {}
    for a in ids:
        ls = INF
        for t, day in anchors:
            if L[k[a], k[t]] > NEG:
                ls = min(ls, day - (L[k[a], k[t]] + _duration(acts[t])))
        out[a] = None if ls == INF else int(ls - es[a])
    return out


# --------------------------------------------------------------------------- levers: gains and cheapest subset


def available_levers(project: dict, today: Optional[int] = None) -> list[dict]:
    t = int(project.get("today", 0)) if today is None else today
    return [lv for lv in project.get("levers", []) if lever_available(lv, t)]


def days_gained(project: dict, lever_ids: Iterable[str], milestone_id: str) -> int:
    return milestone_finish(project, milestone_id) - milestone_finish(apply_levers(project, lever_ids), milestone_id)


def cheapest_recovery(project: dict, milestone_id: Optional[str] = None, max_usd: Optional[float] = None,
                      today: Optional[int] = None) -> Optional[dict]:
    """Exhaustive: every compatible subset of available levers; keep those meeting the deadline(s)
    (Floyd-Warshall feasibility); return the cheapest. None if no subset works (or within max_usd)."""
    t = int(project.get("today", 0)) if today is None else today
    levers = available_levers(project, t)
    if milestone_id is None:
        deadlines = {m["id"]: int(m["required_day"]) for m in project["milestones"]}
    else:
        m = next(m for m in project["milestones"] if m["id"] == milestone_id)
        deadlines = {milestone_id: int(m["required_day"])}
    hits = []
    for r in range(len(levers) + 1):
        for combo in itertools.combinations(levers, r):
            if not compatible(combo):
                continue
            cost = sum(lever_price(lv, t) for lv in combo)
            if max_usd is not None and cost > max_usd + 1e-9:
                continue
            ids = tuple(sorted(lv["id"] for lv in combo))
            if feasible(apply_levers(project, ids), deadlines):
                hits.append((cost, len(ids), ids))
    if not hits:
        return None
    hits.sort()
    best = hits[0]
    ties = [list(h[2]) for h in hits if abs(h[0] - best[0]) < 1e-9]
    newp = apply_levers(project, best[2])
    finishes = {mid: milestone_finish(newp, mid) for mid in deadlines}
    return {"lever_ids": list(best[2]), "cost_usd": best[0], "unique": len(ties) == 1, "ties": ties,
            "new_finish": finishes, "n_subsets_meeting": len(hits)}


# --------------------------------------------------------------------------- one-call summary


def summarize(project: dict) -> dict:
    ef = earliest_finishes(project)
    ms = {}
    for m in project["milestones"]:
        ms[m["id"]] = {"required_day": int(m["required_day"]), "earliest_finish": ef[m["activity"]],
                       "delta_star": delta_star(project, m["id"])}
    return {"milestones": ms, "joint_delta_star": joint_delta_star(project), "feasible": feasible(project),
            "total_float": total_floats(project),
            "single_lever_gains": {lv["id"]: {mid: days_gained(project, [lv["id"]], mid) for mid in ms}
                                   for lv in project.get("levers", [])},
            "cheapest_recovery": cheapest_recovery(project)}


if __name__ == "__main__":  # python -m gen.oracle demo/project_alpha/project.json
    import sys

    print(json.dumps(summarize(load(sys.argv[1] if len(sys.argv) > 1 else "demo/project_alpha/project.json")),
                     indent=2))


# --------------------------------------------------------------------------- stochastic: exact enumeration (H3)
#
# Uncertainty model (INTERFACES / KICKOFF v5 §3): activity a with duration.outcomes takes outcome k with
# probs[k]; activities are independent given the factors. A factor fact {"kind": "factor", "name", "p_active",
# "shift": {activity: days}} is active independently with p_active and adds shift[a] days to a's duration
# when active (activities without outcomes use nominal_days + shift). The `shift` dict is authoritative
# (Activity.duration.factors is informational).
#
# `model` (optional) overrides the distribution WITHOUT changing the latent structure (used for "true" worlds
# that differ from the agent's model):
#   {"probs": {activity: [...]}, "factors": [{"name", "p_active", "shift"}] (replaces the fact factors),
#    "comonotone": rho}  # with probability rho every uncertain activity takes the SAME quantile u ~ U(0,1)
#                        # (marginals unchanged, dependence shifted); otherwise independent.


class FastNet:
    """Topological longest-path evaluator for many duration vectors (used for enumeration and simulation).

    Cross-checked in tests against the brute-force path enumeration above."""

    def __init__(self, project: dict):
        self.project = project
        acts = _activities(project)
        self.ids = list(acts)
        preds = _preds(project)
        order, seen, temp = [], set(), set()

        def visit(a: str) -> None:
            if a in seen:
                return
            if a in temp:
                raise ValueError(f"precedence cycle through {a}")
            temp.add(a)
            for b, _ in preds[a]:
                visit(b)
            temp.discard(a)
            seen.add(a)
            order.append(a)

        for a in self.ids:
            visit(a)
        self.order = order
        self.preds = preds
        self.release = {a: acts[a].get("release_day") for a in self.ids}
        self.nominal = {a: _duration(acts[a]) for a in self.ids}
        self.levers = {lv["id"]: lv for lv in project.get("levers", [])}

    def finishes(self, durations: Optional[dict] = None, lever_ids: Iterable[str] = ()) -> dict[str, int]:
        dur = dict(self.nominal)
        if durations:
            dur.update(durations)
        rel = dict(self.release)
        for lid in lever_ids:
            lv = self.levers[lid]
            t, e = lv["target"], int(lv["effect_days"])
            if lv["kind"] == "shorten":
                dur[t] = max(0, dur[t] - e)
            elif rel[t] is not None:
                rel[t] = rel[t] - e
        ef: dict[str, int] = {}
        for a in self.order:
            s = 0 if rel[a] is None else max(0, rel[a])
            for b, lag in self.preds[a]:
                s = max(s, ef[b] + lag)
            ef[a] = s + dur[a]
        return ef


def factor_defs(project: dict) -> list[dict]:
    return [f["value"] for f in project.get("facts", [])
            if isinstance(f.get("value"), dict) and f["value"].get("kind") == "factor"]


def uncertain_activities(project: dict) -> list[dict]:
    return [a for a in project["activities"] if isinstance(a["duration"], dict) and a["duration"].get("outcomes")]


def _quantile_index(probs: list[float], u: float) -> int:
    c = 0.0
    for k, p in enumerate(probs):
        c += p
        if u < c - 1e-15:
            return k
    return len(probs) - 1


def scenarios(project: dict, model: Optional[dict] = None, cap: int = 60_000):
    """Yield (probability, outcome_index {activity: k}, factor_state {name: bool}, durations {activity: days}).

    Exact enumeration of factors x items (x comonotone mixture). Raises if more than `cap` scenarios."""
    model = model or {}
    unc = uncertain_activities(project)
    probs = {a["id"]: list(model.get("probs", {}).get(a["id"], a["duration"]["probs"])) for a in unc}
    outs = {a["id"]: list(a["duration"]["outcomes"]) for a in unc}
    factors = model.get("factors", factor_defs(project))
    rho = float(model.get("comonotone", 0.0))
    nominal = {a["id"]: _duration(a) for a in project["activities"]}
    n_items = 1
    for a in unc:
        n_items *= len(outs[a["id"]])
    if n_items * 2 ** len(factors) > cap:
        raise ValueError(f"{n_items * 2 ** len(factors)} scenarios exceed the enumeration cap {cap}")

    # item joint: independent part (weight 1 - rho) + comonotone part (weight rho), merged by outcome tuple
    joint: dict[tuple, float] = {}
    ids = [a["id"] for a in unc]
    if rho < 1:
        for combo in itertools.product(*[range(len(outs[i])) for i in ids]):
            p = 1 - rho
            for i, k in zip(ids, combo):
                p *= probs[i][k]
            if p > 0:
                joint[combo] = joint.get(combo, 0.0) + p
    if rho > 0:
        cuts = sorted({0.0, 1.0} | {sum(probs[i][:k + 1]) for i in ids for k in range(len(probs[i]))})
        cuts = [c for c in cuts if 0 <= c <= 1]
        for lo, hi in zip(cuts, cuts[1:]):
            if hi - lo <= 1e-15:
                continue
            u = (lo + hi) / 2
            combo = tuple(_quantile_index(probs[i], u) for i in ids)
            joint[combo] = joint.get(combo, 0.0) + rho * (hi - lo)
    for fstate in itertools.product([True, False], repeat=len(factors)):
        pf = 1.0
        for f, on in zip(factors, fstate):
            pf *= f["p_active"] if on else 1 - f["p_active"]
        if pf <= 0:
            continue
        for combo, pi in joint.items():
            d = {i: outs[i][k] for i, k in zip(ids, combo)}
            for f, on in zip(factors, fstate):
                if on:
                    for a, add in f.get("shift", {}).items():
                        d[a] = d.get(a, nominal[a]) + int(add)
            yield (pf * pi, dict(zip(ids, combo)), {f["name"]: on for f, on in zip(factors, fstate)}, d)


def finish_distribution(project: dict, milestone_id: str, lever_ids: Iterable[str] = (),
                        model: Optional[dict] = None) -> dict[int, float]:
    """Exact pmf of the milestone finish day by enumeration (no sampling)."""
    net = FastNet(project)
    act = next(m for m in project["milestones"] if m["id"] == milestone_id)["activity"]
    lever_ids = list(lever_ids)
    pmf: dict[int, float] = {}
    for p, _, _, d in scenarios(project, model):
        f = net.finishes(d, lever_ids)[act]
        pmf[f] = pmf.get(f, 0.0) + p
    return dict(sorted(pmf.items()))


def p_on_time_exact(project: dict, milestone_id: str, lever_ids: Iterable[str] = (),
                    model: Optional[dict] = None, deadline: Optional[int] = None) -> dict:
    """Exact P(finish <= deadline), expected days late, P50/P90 (smallest day with CDF >= q) by enumeration."""
    m = next(m for m in project["milestones"] if m["id"] == milestone_id)
    req = int(m["required_day"]) if deadline is None else deadline
    pmf = finish_distribution(project, milestone_id, lever_ids, model)
    total = sum(pmf.values())
    cdf, q = 0.0, {}
    for day, p in pmf.items():
        cdf += p / total
        for name, level in (("p50", 0.5), ("p90", 0.9)):
            if name not in q and cdf >= level - 1e-12:
                q[name] = day
    return {"p_on_time": sum(p for d, p in pmf.items() if d <= req) / total,
            "expected_days_late": sum(p * max(0, d - req) for d, p in pmf.items()) / total,
            "p50": q["p50"], "p90": q["p90"], "pmf": pmf, "n_days": len(pmf), "deadline": req}
