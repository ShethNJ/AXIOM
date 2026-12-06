"""Deterministic recovery: exact search over lever subsets (B1, B2, B4).

optimize(state, deadlines, budget_usd=None, day=None) -> dict
    Every subset of the candidate levers is evaluated exactly with the schedule engine (gains are not
    additive: they are re-solved, never summed). Candidates = levers buyable on `day`
    (valid_until_day is None or day <= valid_until_day). A subset is VALID iff it respects `excludes`,
    is closed under `prerequisites` and has at most one lever per `mode_of` group (schema v2 fields read
    with getattr defaults). Price on `day` = last cost_schedule entry with from_day <= day, else cost_usd.
    FEASIBLE = valid, within the budget, and every deadline met (finish <= deadline, jointly).
    Objective: minimum price; ties broken lexicographically by (larger minimum slack to the deadlines, fewer
    levers, sorted ids).
    <= 16 candidates: full enumeration, the longest-path pass vectorised with numpy over all subsets
    (networks with max lags or precedence cycles fall back to one exact STN solve per subset).
    > 16 candidates: status "unsupported_scale" (no CP-SAT in this environment) - never a greedy answer
    presented as optimal.

The result carries everything the optimality certificate needs (`optimality_certificate`), and the subset
table used by cpath.engine.counterfactual.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional

import numpy as np

from cpath.engine import stn
from cpath.engine.checker import OptimalityCertificate, SubsetRecord
from cpath.schemas import Lever, ProjectState

MAX_ENUM_LEVERS = 16
EPS = 1e-6
CHUNK = 8192
CONTRADICTION = -1  # finish value of a subset whose network has no schedule

PROBLEM_NAMES = {0: None, 1: "excludes", 2: "prerequisite", 3: "mode"}


def lever_price(lv: Lever, day: int) -> float:
    """INTERFACES: price on day t = cost of the last cost_schedule entry with from_day <= t, else cost_usd."""
    price = float(lv.cost_usd)
    for from_day, cost in sorted(lv.cost_schedule or [], key=lambda e: e[0]):
        if from_day <= day:
            price = float(cost)
    return price


def is_available(lv: Lever, day: int) -> bool:
    return lv.valid_until_day is None or day <= lv.valid_until_day


def candidate_levers(state: ProjectState, day: Optional[int] = None) -> tuple[list[Lever], dict[str, str]]:
    day = state.today if day is None else day
    cands = [lv for lv in state.levers if is_available(lv, day)]
    excluded = {lv.id: "expired" for lv in state.levers if not is_available(lv, day)}
    return cands, excluded


@dataclass
class SubsetTable:
    """All 2^K subsets of `lever_ids` (bit k of the mask = lever_ids[k])."""

    lever_ids: list[str]
    milestones: list[str]  # columns of `finish`
    finish: np.ndarray  # [2^K, M] int64 earliest finish per milestone; CONTRADICTION if no schedule
    cost: np.ndarray  # [2^K] float64 price on `day`
    problem: np.ndarray  # [2^K] int8: 0 valid, 1 excludes, 2 prerequisite, 3 mode (first problem found)
    day: int
    prices: dict[str, float] = field(default_factory=dict)

    @property
    def n(self) -> int:
        return 1 << len(self.lever_ids)

    def ids(self, mask: int) -> list[str]:
        return [lid for k, lid in enumerate(self.lever_ids) if (mask >> k) & 1]

    def mask(self, ids: Iterable[str]) -> int:
        pos = {lid: k for k, lid in enumerate(self.lever_ids)}
        out = 0
        for i in ids:
            out |= 1 << pos[i]
        return out

    def col(self, milestone_id: str) -> np.ndarray:
        return self.finish[:, self.milestones.index(milestone_id)]

    def valid(self) -> np.ndarray:
        return self.problem == 0


def _bits(masks: np.ndarray, k: int) -> np.ndarray:
    return ((masks[:, None] >> np.arange(k, dtype=np.int64)) & 1).astype(np.int64)


def _problems(levers: list[Lever], masks: np.ndarray) -> np.ndarray:
    """First problem per subset, in the checker's order: excludes, then prerequisites, then modes."""
    k = len(levers)
    pos = {lv.id: i for i, lv in enumerate(levers)}
    bits = _bits(masks, k).astype(bool)
    prob = np.zeros(len(masks), dtype=np.int8)
    excl = np.zeros(len(masks), dtype=bool)
    for i, lv in enumerate(levers):
        for x in lv.excludes or []:
            if x in pos:
                excl |= bits[:, i] & bits[:, pos[x]]
    prereq = np.zeros(len(masks), dtype=bool)
    for i, lv in enumerate(levers):
        for x in getattr(lv, "prerequisites", None) or []:
            prereq |= bits[:, i] & (~bits[:, pos[x]] if x in pos else True)
    mode = np.zeros(len(masks), dtype=bool)
    groups: dict[str, list[int]] = {}
    for i, lv in enumerate(levers):
        g = getattr(lv, "mode_of", None)
        if g:
            groups.setdefault(g, []).append(i)
    for members in groups.values():
        if len(members) > 1:
            mode |= bits[:, members].sum(axis=1) > 1
    prob[mode] = 3
    prob[prereq] = 2
    prob[excl] = 1
    return prob


def _vectorisable(state: ProjectState) -> bool:
    return not stn.has_max_lags(state) and stn._try_topo(state) is not None


def _finish_vectorised(state: ProjectState, levers: list[Lever], milestone_acts: list[str],
                       masks: np.ndarray) -> np.ndarray:
    """Earliest finish of each milestone activity for every subset in `masks` (forward CPM pass, numpy over
    subsets). Same semantics as stn.apply_levers + stn.compute_schedule."""
    acts = state.activities
    idx = {a.id: j for j, a in enumerate(acts)}
    A, K = len(acts), len(levers)
    dur0 = np.array([a.duration.nominal_days for a in acts], dtype=np.int64)
    has_rel = np.array([a.release_day is not None for a in acts])
    rel0 = np.array([a.release_day if a.release_day is not None else 0 for a in acts], dtype=np.int64)
    short = np.zeros((K, A), dtype=np.int64)
    adv = np.zeros((K, A), dtype=np.int64)
    for k, lv in enumerate(levers):
        for t, d in stn.lever_effects(lv):
            (short if lv.kind == "shorten" else adv)[k, idx[t]] += d
    bits = _bits(masks, K)
    dur = np.maximum(dur0[None, :] - bits @ short, 0)
    rel = np.where(has_rel[None, :], rel0[None, :] - bits @ adv, 0)
    floor = np.maximum(rel, 0)
    preds: dict[int, list[tuple[int, int]]] = {j: [] for j in range(A)}
    for p in state.precedences:
        preds[idx[p.after]].append((idx[p.before], p.lag_days))
    es = np.zeros((len(masks), A), dtype=np.int64)
    for a in stn.topo_order(state):
        j = idx[a]
        v = floor[:, j].copy()
        for b, lag in preds[j]:
            np.maximum(v, es[:, b] + dur[:, b] + lag, out=v)
        es[:, j] = v
    ef = es + dur
    return np.stack([ef[:, idx[a]] for a in milestone_acts], axis=1) if milestone_acts else np.zeros((len(masks), 0))


def _finish_general(state: ProjectState, levers: list[Lever], milestone_acts: list[str],
                    masks: np.ndarray) -> np.ndarray:
    out = np.zeros((len(masks), len(milestone_acts)), dtype=np.int64)
    for r, mask in enumerate(masks):
        ids = [lv for k, lv in enumerate(levers) if (int(mask) >> k) & 1]
        try:
            sched = stn.compute_schedule(stn.apply_levers(state, ids))
            out[r] = [sched.ef[a] for a in milestone_acts]
        except stn.PrecedenceCycleError:
            out[r] = CONTRADICTION
    return out


def evaluate_subsets(state: ProjectState, levers: list[Lever], milestone_ids: list[str],
                     day: Optional[int] = None) -> SubsetTable:
    if len(levers) > MAX_ENUM_LEVERS:
        raise ValueError(f"{len(levers)} levers > {MAX_ENUM_LEVERS}: unsupported_scale")
    day = state.today if day is None else day
    K = len(levers)
    n = 1 << K
    masks = np.arange(n, dtype=np.int64)
    m_acts = [state.milestone(m).activity for m in milestone_ids]
    fn = _finish_vectorised if _vectorisable(state) else _finish_general
    parts = [fn(state, levers, m_acts, masks[i:i + CHUNK]) for i in range(0, n, CHUNK)]
    finish = np.concatenate(parts, axis=0).astype(np.int64)
    prices = {lv.id: lever_price(lv, day) for lv in levers}
    cost = _bits(masks, K).astype(np.float64) @ np.array([prices[lv.id] for lv in levers], dtype=np.float64) \
        if K else np.zeros(1)
    return SubsetTable(lever_ids=[lv.id for lv in levers], milestones=list(milestone_ids), finish=finish,
                       cost=cost, problem=_problems(levers, masks), day=day, prices=prices)


def _slack(table: SubsetTable, deadlines: dict[str, int]) -> np.ndarray:
    cols = [deadlines[m] - table.col(m) for m in table.milestones]
    return np.min(np.stack(cols, axis=1), axis=1) if cols else np.zeros(table.n, dtype=np.int64)


def _order_key(table: SubsetTable, mask: int, slack: np.ndarray) -> tuple:
    return (float(table.cost[mask]), -int(slack[mask]), bin(mask).count("1"), tuple(sorted(table.ids(mask))))


def optimize(state: ProjectState, deadlines: dict[str, int], budget_usd: Optional[float] = None,
             day: Optional[int] = None, levers: Optional[list[Lever]] = None) -> dict:
    """Exact minimum-price lever subset meeting every deadline in `deadlines` (milestone -> day) jointly.

    Returns a dict with keys: status ("optimal" | "no_feasible_subset" | "unsupported_scale" | "no_deadlines"),
    day, deadlines, budget_usd, candidates, excluded, prices, n_subsets, n_valid, n_feasible,
    chosen (ids) / chosen_mask / cost_usd / finish {mid: day} / slack, best_reachable, cheapest_ignoring_budget,
    table (SubsetTable, not JSON), optimality_scope (wording for the Envelope).
    """
    day = state.today if day is None else day
    if levers is None:
        cands, excluded = candidate_levers(state, day)
    else:
        cands, excluded = list(levers), {lv.id: "expired" for lv in state.levers
                                          if lv.id not in {c.id for c in levers}}
    out: dict = {"day": day, "deadlines": dict(deadlines), "budget_usd": budget_usd,
                 "candidates": [lv.id for lv in cands], "excluded": excluded,
                 "prices": {lv.id: lever_price(lv, day) for lv in cands},
                 "chosen": None, "chosen_mask": None, "cost_usd": None, "finish": None, "slack": None,
                 "best_reachable": None, "cheapest_ignoring_budget": None, "table": None,
                 "n_subsets": 1 << len(cands) if len(cands) <= 62 else None, "n_valid": None, "n_feasible": None}
    if not deadlines:
        out["status"] = "no_deadlines"
        out["optimality_scope"] = ""
        return out
    if len(cands) > MAX_ENUM_LEVERS:
        out["status"] = "unsupported_scale"
        out["optimality_scope"] = (f"not searched: {len(cands)} candidate levers > {MAX_ENUM_LEVERS} "
                                   f"(exact enumeration limit; no CP-SAT available)")
        return out
    mids = list(deadlines)
    table = evaluate_subsets(state, cands, mids, day)
    out["table"] = table
    valid = table.valid()
    sound = np.all(table.finish != CONTRADICTION, axis=1)
    meets = np.ones(table.n, dtype=bool)
    for m in mids:
        meets &= table.col(m) <= deadlines[m]
    in_budget = np.ones(table.n, dtype=bool) if budget_usd is None else table.cost <= budget_usd + EPS
    feasible = valid & sound & meets & in_budget
    slack = _slack(table, deadlines)
    out["n_valid"] = int(valid.sum())
    out["n_feasible"] = int(feasible.sum())
    out["slack_all"] = slack
    K = len(cands)
    out["optimality_scope"] = (f"exact over the {table.n} subsets of the {K} lever{'s' if K != 1 else ''} "
                               f"buyable on day {day} (prices of that day)")
    # explanation material for "no plan"
    reach = np.nonzero(valid & sound & in_budget)[0]
    if len(reach):
        late = -slack[reach]
        best = min(reach[late == late.min()], key=lambda i: _order_key(table, int(i), slack))
        b = int(best)
        out["best_reachable"] = {"lever_ids": table.ids(b), "cost_usd": float(table.cost[b]),
                                 "finish": {m: int(table.col(m)[b]) for m in mids}, "days_late": int(max(0, -slack[b]))}
    if budget_usd is not None:
        ok_nb = np.nonzero(valid & sound & meets)[0]
        if len(ok_nb):
            c = int(min(ok_nb, key=lambda i: _order_key(table, int(i), slack)))
            out["cheapest_ignoring_budget"] = {"lever_ids": table.ids(c), "cost_usd": float(table.cost[c]),
                                               "finish": {m: int(table.col(m)[c]) for m in mids}}
    idx = np.nonzero(feasible)[0]
    if not len(idx):
        out["status"] = "no_feasible_subset"
        return out
    best_i = int(min(idx, key=lambda i: _order_key(table, int(i), slack)))
    out.update(status="optimal", chosen=table.ids(best_i), chosen_mask=best_i, cost_usd=float(table.cost[best_i]),
               finish={m: int(table.col(m)[best_i]) for m in mids}, slack=int(slack[best_i]))
    return out


def optimality_certificate(state: ProjectState, res: dict) -> Optional[OptimalityCertificate]:
    """Every subset ordered before the chosen one (price <= chosen price), with the reason it is not chosen."""
    if res.get("status") != "optimal":
        return None
    table: SubsetTable = res["table"]
    deadlines = res["deadlines"]
    budget = res["budget_usd"]
    slack = res["slack_all"]
    best = res["chosen_mask"]
    cost = res["cost_usd"]
    recs: list[SubsetRecord] = []
    for i in np.nonzero(table.cost <= cost + EPS)[0]:
        i = int(i)
        if i == best:
            continue
        ids = sorted(table.ids(i))
        c = float(table.cost[i])
        p = PROBLEM_NAMES[int(table.problem[i])]
        fin = {m: int(table.col(m)[i]) for m in table.milestones}
        if p is not None:
            recs.append(SubsetRecord(levers=ids, cost_usd=c, reason=p))
        elif budget is not None and c > budget + EPS:
            recs.append(SubsetRecord(levers=ids, cost_usd=c, reason="budget"))
        elif any(v == CONTRADICTION for v in fin.values()):
            recs.append(SubsetRecord(levers=ids, cost_usd=c, reason="contradiction"))
        elif any(fin[m] > d for m, d in deadlines.items()):
            late = {m: fin[m] for m, d in deadlines.items() if fin[m] > d}
            recs.append(SubsetRecord(levers=ids, cost_usd=c, reason="deadline", finish=fin,
                                     detail="; ".join(f"{m} day {f} > {deadlines[m]}" for m, f in late.items())))
        else:
            recs.append(SubsetRecord(levers=ids, cost_usd=c, reason="tie_break", finish=fin,
                                     detail=f"same price; order (slack, levers, ids) {_order_key(table, i, slack)[1:]} "
                                            f"after {_order_key(table, best, slack)[1:]}"))
    K = len(table.lever_ids)
    claim = (f"{', '.join(sorted(res['chosen'])) or 'no levers'} at ${cost:,.0f} is the cheapest among the "
             f"{table.n} subsets of these {K} levers on day {res['day']} meeting "
             + ", ".join(f"{m} by day {d}" for m, d in deadlines.items())
             + (f" within ${budget:,.0f}" if budget is not None else "")
             + f"; the {len(recs)} subsets costing no more are listed with the reason each fails.")
    return OptimalityCertificate(
        claim=claim, day=res["day"], candidates=list(table.lever_ids), excluded=dict(res["excluded"]),
        deadlines=dict(deadlines), budget_usd=budget, chosen=sorted(res["chosen"]), chosen_cost_usd=cost,
        chosen_finish=dict(res["finish"]), n_subsets=table.n, preceding=recs)


def public(res: dict) -> dict:
    """JSON-safe view of an optimize() result (drops the numpy table)."""
    return {k: v for k, v in res.items() if k not in ("table", "slack_all", "chosen_mask")}
