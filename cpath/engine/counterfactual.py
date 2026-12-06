"""Counterfactuals over lever subsets (B3). Gains are exact re-solves, never sums.

For milestone m with finish F(S) under lever subset S (F(∅) = today's earliest finish):
    gain(S)                 = F(∅) - F(S)
    single gain of a        = gain({a})
    leave-one-out of a in P = F(P \\ {a}) - F(P)      (days lost if a is dropped from the chosen plan P)
    interaction I(a, b)     = gain({a, b}) - gain({a}) - gain({b})
Flags per lever:
    zero_alone      gain({a}) == 0
    zero_impact     F(S ∪ {a}) == F(S) for EVERY S such that S and S ∪ {a} are valid subsets (it can never help)
    complementary   I(a, b) > 0 for some b (listed): together they gain more than the sum of the singles
    substitutes     I(a, b) < 0 for some b (listed): together they gain less (they relieve the same chain)
Pairs that cannot be bought together (excludes / mode group) are reported as `incompatible` and not flagged.

analyze(table, milestone_id, chosen_mask=None) works on an optimize.SubsetTable (<= 16 levers, exact over
every subset). analyze_direct(state, levers, milestone_id) re-solves singles and pairs only (any number of
levers; `zero_impact` is then None: it needs every subset).
"""
from __future__ import annotations

from itertools import combinations
from typing import Optional

import numpy as np

from cpath.engine import stn
from cpath.engine.optimize import CONTRADICTION, SubsetTable


def _pair_ok(table: SubsetTable, i: int, j: int) -> bool:
    """The pair can be bought together (excludes / mode problems absent; missing prerequisites do not
    make the physical counterfactual meaningless)."""
    return int(table.problem[(1 << i) | (1 << j)]) not in (1, 3)


def analyze(table: SubsetTable, milestone_id: str, chosen_mask: Optional[int] = None) -> dict:
    F = table.col(milestone_id).astype(np.int64)
    ids = table.lever_ids
    K = len(ids)
    base = int(F[0])
    valid = table.valid() & (F != CONTRADICTION)

    def gain(mask: int) -> Optional[int]:
        f = int(F[mask])
        return None if f == CONTRADICTION else base - f

    single = {ids[k]: gain(1 << k) for k in range(K)}
    pairs = []
    comp: dict[str, list[str]] = {i: [] for i in ids}
    subs: dict[str, list[str]] = {i: [] for i in ids}
    for i, j in combinations(range(K), 2):
        rec = {"a": ids[i], "b": ids[j], "gain_a": single[ids[i]], "gain_b": single[ids[j]],
               "gain_ab": gain((1 << i) | (1 << j))}
        if not _pair_ok(table, i, j):
            rec.update(interaction=None, flag="incompatible")
        elif None in (rec["gain_a"], rec["gain_b"], rec["gain_ab"]):
            rec.update(interaction=None, flag="contradiction")
        else:
            inter = rec["gain_ab"] - rec["gain_a"] - rec["gain_b"]
            flag = "complementary" if inter > 0 else ("substitutes" if inter < 0 else "additive")
            rec.update(interaction=inter, flag=flag)
            if inter > 0:
                comp[ids[i]].append(ids[j])
                comp[ids[j]].append(ids[i])
            elif inter < 0:
                subs[ids[i]].append(ids[j])
                subs[ids[j]].append(ids[i])
        pairs.append(rec)
    masks = np.arange(table.n, dtype=np.int64)
    flags: dict[str, dict] = {}
    for k, lid in enumerate(ids):
        bit = 1 << k
        without = masks[(masks & bit) == 0]
        joinable = valid[without] & valid[without | bit]
        if joinable.any():
            zero_impact = bool(np.all(F[without][joinable] == F[without | bit][joinable]))
            n_join = int(joinable.sum())
        else:
            zero_impact, n_join = None, 0
        names = []
        if single[lid] == 0:
            names.append("zero_alone")
        if zero_impact:
            names.append("zero_impact")
        if comp[lid]:
            names.append("complementary")
        if subs[lid]:
            names.append("substitutes")
        flags[lid] = {"flags": names, "zero_alone": single[lid] == 0, "zero_impact": zero_impact,
                      "subsets_checked": n_join, "complementary_with": comp[lid], "substitutes_with": subs[lid]}
    loo = None
    if chosen_mask is not None:
        loo = {}
        fc = int(F[chosen_mask])
        for k, lid in enumerate(ids):
            if (chosen_mask >> k) & 1:
                f = int(F[chosen_mask & ~(1 << k)])
                loo[lid] = None if CONTRADICTION in (f, fc) else f - fc
    return {"milestone_id": milestone_id, "baseline_finish": base, "single_gain": single,
            "leave_one_out": loo, "pairs": pairs, "levers": flags, "exact_over_subsets": table.n}


def analyze_direct(state, levers, milestone_id: str, chosen: Optional[list[str]] = None) -> dict:
    """Singles, pairs and leave-one-out by direct re-solves (no subset table): for > 16 levers."""
    m = state.milestone(milestone_id)

    def fin(ids) -> Optional[int]:
        try:
            return stn.compute_schedule(stn.apply_levers(state, ids)).ef[m.activity]
        except stn.PrecedenceCycleError:
            return None

    base = fin([])
    ids = [lv.id for lv in levers]
    excl = {lv.id: set(lv.excludes or []) for lv in levers}
    mode = {lv.id: getattr(lv, "mode_of", None) for lv in levers}
    single = {i: (None if (f := fin([i])) is None or base is None else base - f) for i in ids}
    pairs = []
    for a, b in combinations(ids, 2):
        rec = {"a": a, "b": b, "gain_a": single[a], "gain_b": single[b]}
        if b in excl[a] or a in excl[b] or (mode[a] and mode[a] == mode[b]):
            rec.update(gain_ab=None, interaction=None, flag="incompatible")
        else:
            f = fin([a, b])
            g = None if f is None or base is None else base - f
            rec["gain_ab"] = g
            if None in (g, single[a], single[b]):
                rec.update(interaction=None, flag="contradiction")
            else:
                inter = g - single[a] - single[b]  # type: ignore[operator]
                rec.update(interaction=inter,
                           flag="complementary" if inter > 0 else ("substitutes" if inter < 0 else "additive"))
        pairs.append(rec)
    flags = {}
    for i in ids:
        comp = [p["b"] if p["a"] == i else p["a"] for p in pairs if i in (p["a"], p["b"]) and p["flag"] == "complementary"]
        subs = [p["b"] if p["a"] == i else p["a"] for p in pairs if i in (p["a"], p["b"]) and p["flag"] == "substitutes"]
        names = (["zero_alone"] if single[i] == 0 else []) + (["complementary"] if comp else []) \
            + (["substitutes"] if subs else [])
        flags[i] = {"flags": names, "zero_alone": single[i] == 0, "zero_impact": None, "subsets_checked": 0,
                    "complementary_with": comp, "substitutes_with": subs}
    loo = None
    if chosen:
        fc = fin(chosen)
        loo = {i: (None if fc is None or (f := fin([x for x in chosen if x != i])) is None else f - fc)
               for i in chosen}
    return {"milestone_id": milestone_id, "baseline_finish": base, "single_gain": single, "leave_one_out": loo,
            "pairs": pairs, "levers": flags, "exact_over_subsets": None}
