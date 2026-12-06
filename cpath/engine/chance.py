"""V1 chance-constrained recovery: cheapest lever set whose MODELED P(on time) meets a target.

Method (KICKOFF_v5 section 4, PLAN section 4.D):
1. Candidates = every lever valid today (valid_until_day >= state.today), priced on today's cost_schedule.
   No criticality filter. Lever sets respect `excludes` (either side), contract-v2 `prerequisites`, and an
   optional budget.
2. Search on one shared set of n_search common-random-number samples (stream 0):
   - up to TENSOR_MAX_LEVERS levers: the finish tensor F[lever_set, sample] for EVERY valid subset
     (exhaustive), cached under a key that covers everything it depends on (see `tensor_key`);
   - more levers, all flagged monotone and no maximum lags: exact branch-and-bound (`_bnb_*`, proof below);
   - otherwise exhaustive streaming enumeration up to MAX_LEVERS; beyond that needs_human (never a heuristic).
3. Candidates meeting the target on the search point estimate are ordered by (cost, #levers, ids). A superset
   from which ONE lever can be removed, leaving a valid set that is on time in exactly the same search samples,
   is skipped (that lever buys no reliability; it is not a distinct plan). The first k = min(max_claims, #candidates) are fixed BEFORE any
   validation and each is validated on its OWN fresh independent set of n_valid samples (streams from the
   per-(state, seed) ledger `validation_streams`: 1..k for the first query, never-used ones after) with a
   one-sided Wilson lower bound at alpha/k (Bonferroni; k = 3 => z = 2.128). The cheapest one whose LCB >= target
   is accepted; a candidate with point estimate >= target but LCB < target is reported as NOT ACCEPTED. Never
   re-tuned on a used validation set.
4. min_expected_loss: argmin cost + E[delay loss] where the delay loss is piecewise linear (`DelayLoss`: daily
   rate, optional cap, optional liquidated-damages steps), re-estimated on a fresh set.
5. frontier: cheapest set at each modeled reliability level (Pareto: cost vs P(on time)).
6. recompute(...): judge-mode API on the cached tensor (< 2 s on Project Alpha).

Branch-and-bound correctness (monotonicity proof). Fix the shared samples. In one sample every event time is
a composition of max(.,.), "+ constant", "+ duration", and the release floor max(r, 0); each is non-decreasing
in its arguments. A monotone lever only lowers inputs: shorten replaces d by max(0, d - e) <= d (e >= 0), and
advance_release replaces r by r - e <= r. Hence for lever sets S subset T, every sample's milestone finish
satisfies F_T(s) <= F_S(s); the on-time indicator 1[F <= D] is non-decreasing and the delay loss (non-negative
rate and steps) is non-increasing in the lever set. Therefore, for a branch that has fixed S and may still add
any of the remaining levers R, P(S u R) on the same samples bounds P of every set in the branch from above, and
cost(S) + E[loss(S u R)] bounds every set's expected total loss from below (prices are >= 0, so cost only
grows). Mutually exclusive or prerequisite-violating sets are only removed at the leaves, which keeps the bound
a valid relaxation. Pruning on these bounds therefore never removes a set that could beat the incumbent:
the result equals exhaustive enumeration on the same samples (tested). The argument FAILS with maximum lags
(shortening a predecessor can CREATE a max-lag violation, so the indicator is not monotone) or with a lever
flagged `monotone=False`; branch-and-bound is then disabled and the search is exhaustive.

Everything is a MODELED probability under the stated synthetic distributions, for a FIXED lever set bought
today (not an adaptive policy that could react to later information).
"""
from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from itertools import combinations
from statistics import NormalDist
from typing import Optional, Sequence

import numpy as np

from cpath.engine import stochastic as st
from cpath.engine.stochastic import price_at as price  # noqa: F401  (re-exported: chance.price)
from cpath.engine.stochastic import wilson_lower
from cpath.schemas import Lever, ProjectState

TENSOR_MAX_LEVERS = 12  # 4,096 subsets x n_search in memory
MAX_LEVERS = 16  # exhaustive streaming cap (65,536 subsets)
MAX_BNB_LEVERS = 20
SEARCH_STREAM = 0
REPORT_STREAM = 1000
LOSS_STREAM = 2000

STREAMS_NOTE = ("Validation streams come from a per-(state, seed) ledger: the first query on this state and seed is "
                "the pre-registered one (streams 1..k); every later query with a re-tuned target, deadline, budget "
                "or candidate list is validated on FRESH streams never used before in this session; repeating an "
                "identical query returns its own streams (same numbers). The streams used are in every record.")
POLICY_NOTE = ("Reliability of the FIXED lever set chosen today, not of an adaptive policy that could react to "
               "later information. Probabilities are modeled under the stated synthetic distributions: "
               "statistical estimates, not forecasts or guarantees.")
OPTIMALITY_NOTE = ("Cheapest lever set meeting the target on the sample-average problem, exact over every "
                   "compatible subset of the levers available today. Its modeled reliability is validated on "
                   "independent samples with a one-sided Wilson lower bound (Bonferroni across the claims shown).")


# --------------------------------------------------------------------------- delay loss


@dataclass(frozen=True)
class DelayLoss:
    """Piecewise-linear delay loss of `late` days (late = max(0, finish - required)):
    L = min(cap_usd, usd_per_day * late + sum(usd for (days, usd) in steps if late >= days)).
    Steps are liquidated-damages lumps triggered once lateness reaches `days` (>= 1). Non-decreasing in late."""

    usd_per_day: float
    cap_usd: Optional[float] = None
    steps: tuple = ()
    source: str = ""

    def __call__(self, late) -> np.ndarray:
        late = np.asarray(late)
        loss = self.usd_per_day * late.astype(float)
        for days, usd in self.steps:
            loss = loss + float(usd) * (late >= int(days))
        if self.cap_usd is not None:
            loss = np.minimum(loss, float(self.cap_usd))
        return loss

    def describe(self) -> dict:
        return {"usd_per_day": self.usd_per_day, "cap_usd": self.cap_usd,
                "steps": [list(s) for s in self.steps], "source": self.source}


def make_delay_loss(value, source: str = "") -> tuple[Optional[DelayLoss], list[str]]:
    """From a number (rate) or a dict {"usd_per_day", "cap_usd"?, "steps"?: [[days, usd], ...]}."""
    if value is None:
        return None, []
    if isinstance(value, DelayLoss):
        return value, []
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = {"usd_per_day": float(value)}
    if not isinstance(value, dict):
        return None, [f"delay cost {value!r} is neither a number nor a mapping"]
    probs = []
    rate = value.get("usd_per_day")
    if not isinstance(rate, (int, float)) or isinstance(rate, bool) or rate < 0:
        probs.append(f"delay cost usd_per_day {rate!r} must be a non-negative number")
    cap = value.get("cap_usd")
    if cap is not None and (not isinstance(cap, (int, float)) or cap < 0):
        probs.append(f"delay cost cap_usd {cap!r} must be a non-negative number")
    steps = []
    for s in value.get("steps") or []:
        try:
            d, u = int(s[0]), float(s[1])
        except (TypeError, ValueError, IndexError, KeyError):
            probs.append(f"delay cost step {s!r} must be [days_late, usd]")
            continue
        if d < 1 or u < 0:
            probs.append(f"delay cost step {s!r}: days_late must be >= 1 and usd >= 0")
        steps.append((d, u))
    if probs:
        return None, probs
    return DelayLoss(float(rate), None if cap is None else float(cap), tuple(sorted(steps)), source), []


def delay_loss_from(state: ProjectState, job, milestone: str) -> tuple[Optional[DelayLoss], list[str]]:
    """The job's DelayCost primitive (rate only; overrides the fact entirely), else the delay_cost fact."""
    for p in (job.constraints if job is not None else []):
        if getattr(p, "type", None) == "delay_cost" and p.milestone == milestone:
            return make_delay_loss(float(p.usd_per_day), "job")
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "delay_cost" and v.get("milestone") == milestone:
            return make_delay_loss(v, f"fact:{f.id}")
    return None, []


# --------------------------------------------------------------------------- lever sets


def available(state: ProjectState) -> tuple[list[Lever], list[str]]:
    """(levers buyable today, ids of expired ones)."""
    ok, expired = [], []
    for lv in state.levers:
        (ok if lv.valid_until_day is None or state.today <= lv.valid_until_day else expired).append(lv)
    return ok, [lv.id for lv in expired]


def _compatible(combo) -> bool:
    ids = {lv.id for lv in combo}
    return not any(x in ids for lv in combo for x in lv.excludes)


def _prereqs_ok(combo) -> bool:
    ids = {lv.id for lv in combo}
    return all(p in ids for lv in combo for p in (getattr(lv, "prerequisites", None) or []))


def valid_set(state: ProjectState, ids: Sequence[str]) -> Optional[str]:
    """None if the lever set can be bought today, else the reason."""
    known = {lv.id: lv for lv in state.levers}
    unknown = [i for i in ids if i not in known]
    if unknown:
        return f"unknown levers {unknown}"
    avail_ids = {lv.id for lv in available(state)[0]}
    exp = [i for i in ids if i not in avail_ids]
    if exp:
        return f"levers no longer available on day {state.today}: {exp}"
    combo = [known[i] for i in ids]
    if not _compatible(combo):
        return f"levers {list(ids)} include a mutually exclusive pair"
    if not _prereqs_ok(combo):
        return f"levers {list(ids)} miss a prerequisite"
    return None


def lever_subsets(state: ProjectState, max_usd: Optional[float] = None, cap: int = MAX_LEVERS):
    """Every valid subset of today's levers: list of (ids, cost). Raises ValueError past `cap` levers."""
    avail, _ = available(state)
    if len(avail) > cap:
        raise ValueError(f"{len(avail)} levers available: exhaustive enumeration is capped at {cap}")
    out = []
    for k in range(len(avail) + 1):
        for combo in combinations(avail, k):
            if not _compatible(combo) or not _prereqs_ok(combo):
                continue
            cost = sum(price(lv, state.today) for lv in combo)
            if max_usd is not None and cost > max_usd + 1e-9:
                continue
            out.append(([lv.id for lv in combo], cost))
    return out


def _monotone(state: ProjectState) -> bool:
    return all(getattr(lv, "monotone", True) for lv in state.levers) and not st.max_lags(state)


def _z(alpha: float) -> float:
    return NormalDist().inv_cdf(1.0 - alpha)


def _key(r) -> tuple:
    return (r["cost_usd"], len(r["lever_ids"]), sorted(r["lever_ids"]))


# --------------------------------------------------------------------------- finish tensor (cached)


@dataclass
class Tensor:
    """F[lever_set, sample] for every valid lever subset on one shared set of CRN samples."""

    key: str
    subsets: list[list[str]]
    costs: np.ndarray
    finish: dict[str, np.ndarray]  # milestone -> (n_subsets, n) int32
    violated: Optional[np.ndarray]  # (n_subsets, n) bool, None without max lags
    draws: st.Draws
    build_ms: int
    index: dict[frozenset, int] = field(default_factory=dict)

    def row(self, lever_ids: Sequence[str]) -> Optional[int]:
        return self.index.get(frozenset(lever_ids))

    def on_time(self, milestone_id: str, required_day: int) -> np.ndarray:
        on = self.finish[milestone_id] <= required_day
        return on if self.violated is None else on & ~self.violated


_CACHE: "OrderedDict[str, Tensor]" = OrderedDict()
CACHE_MAX = 8
CACHE_STATS = {"hits": 0, "misses": 0}


def _canon(x) -> str:
    return json.dumps(x, sort_keys=True, default=str, separators=(",", ":"))


def tensor_key(state: ProjectState, n: int, seed: int, stream: int = SEARCH_STREAM,
               max_usd: Optional[float] = None) -> str:
    """sha256 over everything the tensor depends on: constraint interpretation (activities incl. duration models,
    releases, modes/resources/windows; precedences incl. lags and max lags; which activity each milestone is),
    factor definitions, resource order, lever definitions incl. today's price and availability, the timing model,
    and the sampling parameters. Required days are NOT in the key: F does not depend on them."""
    avail_ids = {lv.id for lv in available(state)[0]}
    parts = {
        "constraints": {
            "activities": [a.model_dump(exclude={"name"}) for a in state.activities],
            "precedences": [p.model_dump() for p in state.precedences],
            "milestones": [(m.id, m.activity) for m in state.milestones],
        },
        "factors": st.factor_models(state),
        "resource_order": getattr(state, "resource_order", None),
        "levers": [{**lv.model_dump(exclude={"name", "owner_role", "fact_ids"}),
                    "price_today": price(lv, state.today), "available_today": lv.id in avail_ids}
                   for lv in state.levers],
        "today": state.today,
        "timing": st.TIMING_MODEL,
        "sampling": {"n": n, "seed": seed, "stream": stream, "max_usd": max_usd},
    }
    return hashlib.sha256(_canon(parts).encode()).hexdigest()


def finish_tensor(state: ProjectState, n: int = 2000, seed: int = 0, stream: int = SEARCH_STREAM,
                  max_usd: Optional[float] = None) -> Tensor:
    """Cached F[lever_set, sample]. Any change to an input in `tensor_key` is a new key (recomputed)."""
    key = tensor_key(state, n, seed, stream, max_usd)
    if key in _CACHE:
        CACHE_STATS["hits"] += 1
        _CACHE.move_to_end(key)
        return _CACHE[key]
    CACHE_STATS["misses"] += 1
    t0 = time.perf_counter()
    subsets = lever_subsets(state, max_usd, cap=TENSOR_MAX_LEVERS)
    net = st._net(state)
    draws = st.draw(state, n, seed, stream)
    fin = {m.id: np.empty((len(subsets), n), dtype=np.int32) for m in state.milestones}
    viol = np.zeros((len(subsets), n), dtype=bool) if net.max_lags else None
    for i, (ids, _) in enumerate(subsets):
        f, _, v = st.forward(state, draws.base, ids, net)
        for mid in fin:
            fin[mid][i] = f[mid]
        if viol is not None:
            viol[i] = v
    T = Tensor(key=key, subsets=[ids for ids, _ in subsets], costs=np.array([c for _, c in subsets], dtype=float),
               finish=fin, violated=viol, draws=draws, build_ms=int((time.perf_counter() - t0) * 1000),
               index={frozenset(ids): i for i, (ids, _) in enumerate(subsets)})
    _CACHE[key] = T
    while len(_CACHE) > CACHE_MAX:
        _CACHE.popitem(last=False)
    return T


def clear_cache() -> None:
    _CACHE.clear()
    CACHE_STATS.update(hits=0, misses=0)


# --------------------------------------------------------------------------- validation-stream ledger (R-MATH-12b)

_LEDGER: dict[str, dict] = {}
_RESERVED_FROM = 1000  # streams >= 1000 are reserved (report 1000, loss 2000, belief 3000/4000)
_OVERFLOW_START = 100_000


def _next_free(n: int) -> int:
    n += 1
    return _OVERFLOW_START if _RESERVED_FROM <= n < _OVERFLOW_START else n


def validation_streams(state: ProjectState, seed: int, query: tuple, k: int) -> list[int]:
    """k validation streams for `query` on (state, seed). The first query gets 1..k; any different query gets
    streams never handed out before for this (state, seed); an identical query gets its own streams back.
    The state key covers everything the samples depend on (see tensor_key); required days are part of `query`."""
    key = tensor_key(state, 0, seed, -1, None)
    led = _LEDGER.setdefault(key, {"last": SEARCH_STREAM, "queries": {}})
    sig = _canon(query)
    got = led["queries"].get(sig)
    if got is None or len(got) < k:
        got = list(got or [])
        while len(got) < k:
            led["last"] = _next_free(led["last"])
            got.append(led["last"])
        led["queries"][sig] = got
    return got[:k]


def clear_ledger() -> None:
    _LEDGER.clear()


# --------------------------------------------------------------------------- search back-ends


def _dominated(ids: list[str], row: np.ndarray, row_fn) -> bool:
    """True if removing ONE lever leaves a valid set that is on time in exactly the same search samples (that lever
    buys no reliability, so the set is not a distinct plan). Order-independent, so pruning stays exact."""
    for x in ids:
        sub = [i for i in ids if i != x]
        r = row_fn(sub)
        if r is not None and np.array_equal(r, row):
            return True
    return False


def _search_tensor(state, m, required, T: Tensor, minimum: Optional[float], k: int, loss=None) -> dict:
    on = T.on_time(m.id, required)
    F = T.finish[m.id]
    late = np.maximum(0, F - required)
    p = on.mean(axis=1)
    edl = late.mean(axis=1)
    el = None
    if loss is not None:
        el = loss(late).mean(axis=1)
        if T.violated is not None:  # no feasible schedule in some sample: lateness (and loss) undefined
            el = np.where(T.violated.any(axis=1), np.inf, el)
    rows = [{"lever_ids": ids, "cost_usd": float(T.costs[i]), "p_on_time": float(p[i]), "successes": int(on[i].sum()),
             "expected_days_late": float(edl[i]), "_i": i,
             **({"expected_loss_usd": float(T.costs[i] + el[i])} if el is not None else {})}
            for i, ids in enumerate(T.subsets)]
    out = {"rows": rows, "method": "exhaustive (cached finish tensor)", "subsets_evaluated": len(rows)}
    if minimum is not None:
        def row_fn(ids):
            j = T.row(ids)
            return None if j is None else on[j]

        kept: list[dict] = []
        for r in sorted([r for r in rows if r["p_on_time"] >= minimum], key=_key):
            if len(kept) >= k:
                break
            if not _dominated(r["lever_ids"], row_fn(r["lever_ids"]), row_fn):
                kept.append(r)
        out["candidates"] = kept
        out["n_candidates"] = sum(1 for r in rows if r["p_on_time"] >= minimum)
    return out


def _eval_set(state, m, required, draws, ids, net, loss=None) -> dict:
    fin, _, viol = st.forward(state, draws.base, ids, net)
    f = fin[m.id]
    on = f <= required
    if viol is not None:
        on &= ~viol
    late = np.maximum(0, f - required)
    r = {"lever_ids": list(ids), "p_on_time": float(on.mean()), "successes": int(on.sum()),
         "expected_days_late": float(late.mean()), "_row": on}
    if loss is not None:
        r["_eloss"] = float(loss(late).mean()) if viol is None or not viol.any() else float("inf")
    return r


def _stream_row_fn(state, m, required, draws, net):
    def row_fn(ids):
        if not _prereqs_ok([state.lever(i) for i in ids]):
            return None
        return _eval_set(state, m, required, draws, ids, net)["_row"]
    return row_fn


def _search_stream(state, m, required, draws, minimum, k, max_usd, net, loss=None) -> dict:
    """Exhaustive without storing the tensor (up to MAX_LEVERS levers)."""
    rows = []
    for ids, cost in lever_subsets(state, max_usd):
        r = _eval_set(state, m, required, draws, ids, net, loss)
        r["cost_usd"] = cost
        if loss is not None:
            r["expected_loss_usd"] = cost + r.pop("_eloss")
        rows.append(r)
    out = {"rows": rows, "method": "exhaustive (streaming)", "subsets_evaluated": len(rows)}
    if minimum is not None:
        row_fn = _stream_row_fn(state, m, required, draws, net)
        kept: list[dict] = []
        for r in sorted([r for r in rows if r["p_on_time"] >= minimum], key=_key):
            if len(kept) >= k:
                break
            if not _dominated(r["lever_ids"], r["_row"], row_fn):
                kept.append(r)
        out["candidates"] = kept
        out["n_candidates"] = sum(1 for r in rows if r["p_on_time"] >= minimum)
    return out


def _bnb_reliability(state, m, required, draws, minimum, k, max_usd, net) -> dict:
    """Exact branch-and-bound for the k cheapest (deduplicated) sets with P >= minimum. Monotone levers only."""
    avail = sorted(available(state)[0], key=lambda lv: price(lv, state.today))
    costs = [price(lv, state.today) for lv in avail]
    kept: list[dict] = []
    stats = {"nodes": 0, "leaves": 0, "pruned_bound": 0, "pruned_cost": 0}
    row_fn = _stream_row_fn(state, m, required, draws, net)

    def rec(i: int, S: list, cost: float) -> None:
        stats["nodes"] += 1
        if max_usd is not None and cost > max_usd + 1e-9:
            stats["pruned_cost"] += 1
            return
        if len(kept) >= k and cost > kept[k - 1]["cost_usd"]:
            stats["pruned_cost"] += 1
            return
        everything = [lv.id for lv in S] + [lv.id for lv in avail[i:]]
        r = _eval_set(state, m, required, draws, everything, net)
        if r["p_on_time"] < minimum:  # upper bound for every set in this branch
            stats["pruned_bound"] += 1
            return
        if i == len(avail):
            stats["leaves"] += 1
            if _prereqs_ok(S) and not _dominated(r["lever_ids"], r["_row"], row_fn):
                r["cost_usd"] = cost
                kept.append(r)
                kept.sort(key=_key)
            return
        lv = avail[i]
        if _compatible(S + [lv]):
            rec(i + 1, S + [lv], cost + costs[i])
        rec(i + 1, S, cost)

    rec(0, [], 0.0)
    return {"candidates": kept[:k], "n_candidates": None, "method": "exact branch-and-bound (monotone levers)",
            "subsets_evaluated": stats["nodes"], "bnb": stats}


def _bnb_loss(state, m, required, draws, loss: DelayLoss, max_usd, net) -> dict:
    """Exact branch-and-bound for min cost + E[loss]. Monotone levers only."""
    avail = sorted(available(state)[0], key=lambda lv: price(lv, state.today))
    costs = [price(lv, state.today) for lv in avail]
    best: dict = {}
    stats = {"nodes": 0, "pruned_bound": 0}

    def rec(i: int, S: list, cost: float) -> None:
        stats["nodes"] += 1
        if max_usd is not None and cost > max_usd + 1e-9:
            return
        everything = [lv.id for lv in S] + [lv.id for lv in avail[i:]]
        r = _eval_set(state, m, required, draws, everything, net, loss)
        lb = cost + r["_eloss"]
        if best and lb > best["expected_loss_usd"] + 1e-9:
            stats["pruned_bound"] += 1
            return
        if i == len(avail):
            if _prereqs_ok(S):
                cand = {**r, "cost_usd": cost, "expected_loss_usd": lb}
                if not best or (lb, cost, len(S)) < (best["expected_loss_usd"], best["cost_usd"], len(best["lever_ids"])):
                    best.clear()
                    best.update(cand)
            return
        lv = avail[i]
        if _compatible(S + [lv]):
            rec(i + 1, S + [lv], cost + costs[i])
        rec(i + 1, S, cost)

    rec(0, [], 0.0)
    return {"best": best or None, "method": "exact branch-and-bound (monotone levers)", "bnb": stats}


def _choose_method(state: ProjectState, method: str) -> tuple[Optional[str], Optional[str]]:
    """('tensor'|'bnb'|'stream', None) or (None, reason)."""
    n = len(available(state)[0])
    if method == "auto":
        if n <= TENSOR_MAX_LEVERS:
            return "tensor", None
        if _monotone(state) and n <= MAX_BNB_LEVERS:
            return "bnb", None
        if n <= MAX_LEVERS:
            return "stream", None
        why = "max lags present" if st.max_lags(state) else "a lever is flagged non-monotone"
        if _monotone(state):
            why = f"more than {MAX_BNB_LEVERS} levers"
        return None, (f"{n} levers available and {why}: exhaustive enumeration is capped at {MAX_LEVERS} levers "
                      f"and branch-and-bound at {MAX_BNB_LEVERS} monotone levers without max lags")
    if method == "bnb" and not _monotone(state):
        return None, "branch-and-bound requested but levers are not provably monotone (max lags or monotone=False)"
    if method == "tensor" and n > TENSOR_MAX_LEVERS:
        return None, f"tensor path supports at most {TENSOR_MAX_LEVERS} levers"
    if method == "stream" and n > MAX_LEVERS:
        return None, f"exhaustive enumeration is capped at {MAX_LEVERS} levers"
    return method, None


# --------------------------------------------------------------------------- public API


def _needs_human(reason: str, **extra) -> dict:
    return {"status": "needs_human", "needs_human": True, "reason": reason, "label": "modeled", **extra}


def _nominal_finish(state, m, ids, net) -> int:
    fin, _ = st.finish_days(state, net.nominal[None, :], ids, net)
    return int(fin[m.id][0])


def _strip(r: dict) -> dict:
    return {k: v for k, v in r.items() if not k.startswith("_")}


def _validate(state, m, required, ids, n, seed, stream, net) -> tuple[int, np.ndarray, Optional[np.ndarray]]:
    """(# on time, finish days, infeasible mask) of a lever set on fresh samples (seed, stream)."""
    vd = st.draw(state, n, seed, stream)
    fin, _, viol = st.forward(state, vd.base, ids, net)
    f = fin[m.id]
    on = f <= required
    if viol is not None:
        on &= ~viol
    return int(on.sum()), f, viol


def min_cost_for_reliability(state: ProjectState, milestone: str, minimum: float, n_search: int = 2000,
                             n_valid: int = 10000, seed: int = 0, job=None, max_usd: Optional[float] = None,
                             max_claims: int = 3, alpha: float = 0.05, required_day: Optional[int] = None,
                             method: str = "auto") -> dict:
    problems = st.unsupported(state, job)
    if problems:
        return _needs_human("unsupported input: " + "; ".join(problems), unsupported=problems)
    if not (0.0 < minimum <= 1.0):
        return _needs_human(f"reliability target {minimum!r} is not a probability in (0, 1]")
    try:
        m = state.milestone(milestone)
    except StopIteration:
        return _needs_human(f"no milestone {milestone!r}")
    required = m.required_day if required_day is None else int(required_day)
    meth, why = _choose_method(state, method)
    if meth is None:
        return _needs_human(why)
    net = st._net(state)
    avail, expired = available(state)
    if meth == "tensor":
        T = finish_tensor(state, n_search, seed, SEARCH_STREAM, max_usd)
        res = _search_tensor(state, m, required, T, minimum, max_claims)
        draws = T.draws
    else:
        draws = st.draw(state, n_search, seed, SEARCH_STREAM)
        res = (_bnb_reliability(state, m, required, draws, minimum, max_claims, max_usd, net) if meth == "bnb"
               else _search_stream(state, m, required, draws, minimum, max_claims, max_usd, net))
    if "rows" in res:
        b = max(res["rows"], key=lambda r: (r["p_on_time"], -r["cost_usd"], -len(r["lever_ids"])))
        best = {**_strip(b), "scope": "best over every valid subset (search set)"}
    else:  # branch-and-bound: one evaluation of every available lever together (monotone upper bound)
        b = _eval_set(state, m, required, draws, [lv.id for lv in avail], net)
        best = {**_strip(b), "cost_usd": sum(price(lv, state.today) for lv in avail),
                "scope": "all available levers together (upper bound by monotonicity, may be an invalid set)"}
    best["new_earliest_day"] = _nominal_finish(state, m, best["lever_ids"], net)
    best["p_on_time_search_label"] = "search-sample estimate (the sample used to select it), not validated"
    cands = res.get("candidates") or []
    base = {
        "label": "modeled", "milestone_id": m.id, "required_day": required, "minimum": minimum,
        "policy_note": POLICY_NOTE, "optimality_note": OPTIMALITY_NOTE, "fixed_policy": True,
        "search": {"seed": seed, "stream": SEARCH_STREAM, "n": n_search, "weighted": False,
                   "method": res["method"], "subsets_evaluated": res["subsets_evaluated"],
                   "levers_considered": [lv.id for lv in avail], "levers_expired": expired, "budget_usd": max_usd,
                   **({"bnb": res["bnb"]} if "bnb" in res else {})},
        "candidates_meeting_point_estimate": res.get("n_candidates"),
        "best_achievable": best,
        "max_lag_note": ("least feasible schedule per sample (max lags enforced); samples with no feasible "
                         "schedule count as failures" if st.max_lags(state) else None),
        "streams_note": STREAMS_NOTE,
    }
    if not cands:
        vstream = validation_streams(state, seed, ("unreachable", m.id, minimum, required, max_usd, n_valid,
                                                   sorted(best["lever_ids"])), 1)[0]
        x, _, _ = _validate(state, m, required, best["lever_ids"], n_valid, seed, vstream, net)
        best["validation"] = {"seed": seed, "stream": vstream, "n": n_valid, "successes": x, "p_hat": x / n_valid,
                              "lcb": wilson_lower(x, n_valid), "z": st.Z95_ONE, "alpha": 0.05, "k": 1,
                              "weighted": False, "required_day": required,
                              "label": "fresh independent samples (not a claim of meeting the target)"}
        return {**base, "status": "unreachable", "needs_human": True, "accepted": None, "claims": [], "notes": [],
                "reason": (f"No combination of available levers reaches {minimum:.0%} modeled P(on time) for {m.id} "
                           f"by day {required}: the best on the search set ({', '.join(best['lever_ids']) or 'no levers'}"
                           f", ${best['cost_usd']:,.0f}) reaches {best['p_on_time']:.1%} there; on fresh samples "
                           f"{x / n_valid:.1%} (one-sided 95% lower bound {best['validation']['lcb']:.1%}).")}
    k = len(cands)  # = min(max_claims, #distinct candidates), fixed before validation
    a_k = alpha / k
    z = _z(a_k)
    claims = []
    streams = validation_streams(state, seed, ("claims", m.id, minimum, required, max_usd, n_valid, alpha,
                                               [sorted(c["lever_ids"]) for c in cands]), k)
    for i, c in enumerate(cands):
        stream = streams[i]
        x, f, _ = _validate(state, m, required, c["lever_ids"], n_valid, seed, stream, net)
        lcb = wilson_lower(x, n_valid, z)
        passed = lcb >= minimum
        claims.append({"rank": i + 1, "lever_ids": c["lever_ids"], "cost_usd": c["cost_usd"],
                       "p_on_time_search": c["p_on_time"],
                       "new_earliest_day": _nominal_finish(state, m, c["lever_ids"], net),
                       "validation": {"seed": seed, "stream": stream, "n": n_valid, "successes": x,
                                      "p_hat": x / n_valid, "lcb": lcb, "z": z, "alpha": a_k, "k": k,
                                      "weighted": False, "required_day": required,
                                      "expected_days_late": float(np.maximum(0, f - required).mean())},
                       "passed": passed})
    acc = next((c for c in claims if c["passed"]), None)
    for c in claims:
        if not c["passed"]:
            c["verdict"] = "not accepted"
        elif c is acc:
            c["verdict"] = "accepted"
        else:
            c["verdict"] = "validated alternative (costlier)"
    exact = st.enumerate_exact(state)
    if exact is not None:
        for c in claims:
            fe, _, ve = st.forward(state, exact.base, c["lever_ids"], net)
            on = fe[m.id] <= required
            if ve is not None:
                on &= ~ve
            c["p_on_time_exact"] = float(np.sum(exact.weights * on))
    notes = []
    for c in claims:
        if not c["passed"]:
            notes.append(f"Not accepted: {', '.join(c['lever_ids']) or 'no levers'} (${c['cost_usd']:,.0f}): search "
                         f"estimate {c['p_on_time_search']:.1%} and validation estimate {c['validation']['p_hat']:.1%}, "
                         f"but validated lower bound {c['validation']['lcb']:.1%} < {minimum:.0%}.")
    if acc is not None and acc["rank"] > 1:
        notes.append(f"The cheapest candidate(s) by point estimate failed validation; accepted the next cheapest "
                     f"candidate meeting the point estimate ({', '.join(acc['lever_ids'])}, ${acc['cost_usd']:,.0f}).")
    reason = None
    if acc is None:
        reason = (f"None of the {k} cheapest candidates meeting {minimum:.0%} on the search estimate passed "
                  f"validation (one-sided Wilson lower bound at alpha {a_k:.4f} below target); not accepted.")
    return {**base, "status": "accepted" if acc else "not_validated", "needs_human": acc is None,
            "reason": reason, "notes": notes, "k_claims": k, "alpha_per_claim": a_k, "z": z,
            "claims": claims, "accepted": acc}


def min_expected_loss(state: ProjectState, milestone: str, usd_per_day=None, n_search: int = 2000,
                      n_valid: int = 10000, seed: int = 0, job=None, max_usd: Optional[float] = None,
                      required_day: Optional[int] = None, method: str = "auto", loss=None) -> dict:
    """argmin over valid subsets of cost + E[delay loss] (search set); re-estimated on a fresh set.
    `usd_per_day` may be a number, a dict (rate/cap/steps) or a DelayLoss; `loss` is an alias."""
    problems = st.unsupported(state, job)
    if problems:
        return _needs_human("unsupported input: " + "; ".join(problems), unsupported=problems)
    dl, lp = make_delay_loss(loss if loss is not None else usd_per_day, "argument")
    if lp or dl is None:
        return _needs_human("invalid or missing delay cost: " + "; ".join(lp or ["none given"]))
    m = state.milestone(milestone)
    required = m.required_day if required_day is None else int(required_day)
    meth, why = _choose_method(state, method)
    if meth is None:
        return _needs_human(why)
    net = st._net(state)
    pick = lambda rows: min(rows, key=lambda r: (r["expected_loss_usd"], r["cost_usd"], len(r["lever_ids"])))  # noqa: E731
    if meth == "tensor":
        T = finish_tensor(state, n_search, seed, SEARCH_STREAM, max_usd)
        rows = _search_tensor(state, m, required, T, None, 0, dl)["rows"]
        bestr, mname, n_eval = pick(rows), "exhaustive (cached finish tensor)", len(rows)
    elif meth == "bnb":
        out = _bnb_loss(state, m, required, st.draw(state, n_search, seed, SEARCH_STREAM), dl, max_usd, net)
        bestr, mname, n_eval = out["best"], out["method"], out["bnb"]["nodes"]
    else:
        rows = _search_stream(state, m, required, st.draw(state, n_search, seed, SEARCH_STREAM), None, 0, max_usd,
                              net, dl)["rows"]
        bestr, mname, n_eval = pick(rows), "exhaustive (streaming)", len(rows)
    if bestr is None:
        return _needs_human("no lever set within the budget")
    if not np.isfinite(bestr["expected_loss_usd"]):
        return _needs_human("every lever set has scenarios with no feasible schedule (contradictory max lags): "
                            "delay loss is undefined")
    vd = st.draw(state, n_valid, seed, LOSS_STREAM)
    fin, _, viol = st.forward(state, vd.base, bestr["lever_ids"], net)
    stats = st.milestone_stats(fin[m.id], required, violated=viol, loss=dl)
    if stats["expected_loss_usd"] is None:
        return _needs_human(f"{', '.join(bestr['lever_ids']) or 'no levers'}: some fresh validation scenarios have "
                            "no feasible schedule (contradictory max lags): delay loss is undefined")
    return {"status": "ok", "needs_human": False, "label": "modeled", "milestone_id": m.id,
            "usd_per_day": dl.usd_per_day, "delay_loss": dl.describe(),
            "lever_ids": bestr["lever_ids"], "cost_usd": bestr["cost_usd"],
            "new_earliest_day": _nominal_finish(state, m, bestr["lever_ids"], net),
            "expected_days_late_search": bestr["expected_days_late"],
            "expected_loss_usd_search": bestr["expected_loss_usd"],
            "validation": {"seed": seed, "stream": LOSS_STREAM, "n": n_valid,
                           "expected_days_late": stats["expected_days_late"],
                           "expected_days_late_ci95": stats["expected_days_late_ci95"],
                           "expected_delay_loss_usd": stats["expected_loss_usd"],
                           "expected_delay_loss_ci95": stats["expected_loss_ci95"],
                           "expected_loss_usd": bestr["cost_usd"] + stats["expected_loss_usd"],
                           "p_on_time": stats["p_on_time"], "successes": stats["successes"]},
            "search": {"seed": seed, "stream": SEARCH_STREAM, "n": n_search, "method": mname,
                       "subsets_evaluated": n_eval},
            "policy_note": POLICY_NOTE}


def frontier(state: ProjectState, milestone: str, n_search: int = 2000, seed: int = 0, job=None,
             max_usd: Optional[float] = None, required_day: Optional[int] = None) -> list[dict]:
    """Cheapest lever set at each modeled reliability level (search set, CRN): strictly increasing P with cost.
    Exhaustive only (tensor up to TENSOR_MAX_LEVERS, streaming up to MAX_LEVERS); [] if unsupported or larger."""
    if st.unsupported(state, job):
        return []
    m = state.milestone(milestone)
    required = m.required_day if required_day is None else int(required_day)
    n = len(available(state)[0])
    if n <= TENSOR_MAX_LEVERS:
        rows = _search_tensor(state, m, required, finish_tensor(state, n_search, seed, SEARCH_STREAM, max_usd),
                              None, 0)["rows"]
    elif n <= MAX_LEVERS:
        rows = _search_stream(state, m, required, st.draw(state, n_search, seed, SEARCH_STREAM), None, 0, max_usd,
                              st._net(state))["rows"]
    else:
        return []
    rows.sort(key=lambda r: (r["cost_usd"], -r["p_on_time"], len(r["lever_ids"]), sorted(r["lever_ids"])))
    out, best_p = [], -1.0
    for r in rows:
        if r["p_on_time"] > best_p + 1e-12:
            best_p = r["p_on_time"]
            out.append({**_strip(r), "label": "modeled", "n": n_search, "seed": seed, "stream": SEARCH_STREAM})
    return out


def recompute(state: ProjectState, target: Optional[float] = None, levers_on: Sequence[str] = (),
              delay_cost=None, milestone: Optional[str] = None, required_day: Optional[int] = None,
              n_search: int = 2000, n_valid: int = 10000, seed: int = 0, max_usd: Optional[float] = None,
              validate: bool = True) -> dict:
    """Judge-mode API: the numbers for a lever set the user toggled, plus the cheapest set reliable at `target`
    and the min-expected-loss set, all from the cached finish tensor (the search set is not re-simulated).
    `delay_cost`: number (USD/day), dict {usd_per_day, cap_usd?, steps?} or DelayLoss; None => the project's fact.
    `required_day` overrides the milestone's required day (F does not depend on it)."""
    t0 = time.perf_counter()
    problems = st.unsupported(state)
    if problems:
        return _needs_human("unsupported input: " + "; ".join(problems), unsupported=problems)
    m = state.milestone(milestone) if milestone else state.milestones[0]
    required = m.required_day if required_day is None else int(required_day)
    if len(available(state)[0]) > TENSOR_MAX_LEVERS:
        return _needs_human(f"judge mode uses the cached tensor: at most {TENSOR_MAX_LEVERS} available levers")
    bad = valid_set(state, list(levers_on))
    if bad:
        return _needs_human(f"lever set cannot be bought: {bad}")
    if delay_cost is None:
        dl, lp = delay_loss_from(state, None, m.id)
    else:
        dl, lp = make_delay_loss(delay_cost, "argument")
    if lp:
        return _needs_human("invalid delay cost: " + "; ".join(lp))
    misses0 = CACHE_STATS["misses"]
    T = finish_tensor(state, n_search, seed, SEARCH_STREAM, max_usd)
    i = T.row(levers_on)
    if i is None:
        return _needs_human(f"lever set {list(levers_on)} is outside the budget-limited candidate set")
    sel = {"lever_ids": list(T.subsets[i]), "cost_usd": float(T.costs[i]),
           **st.milestone_stats(T.finish[m.id][i], required, violated=None if T.violated is None else T.violated[i],
                                loss=dl),
           "sample": {"seed": seed, "stream": SEARCH_STREAM, "n": n_search}}
    if dl is not None:
        sel["expected_total_loss_usd"] = sel["cost_usd"] + sel["expected_loss_usd"]
    out = {"label": "modeled", "milestone_id": m.id, "required_day": required, "selected": sel,
           "policy_note": POLICY_NOTE, "tensor_key": T.key, "tensor_build_ms": T.build_ms,
           "delay_loss": dl.describe() if dl is not None else None}
    if target is not None:
        if validate:
            out["chance"] = min_cost_for_reliability(state, m.id, float(target), n_search, n_valid, seed,
                                                     max_usd=max_usd, required_day=required)
        else:
            res = _search_tensor(state, m, required, T, float(target), 3)
            out["chance"] = {"label": "modeled", "status": "search estimate only (not validated)",
                             "candidates": [_strip(c) for c in res["candidates"]]}
    if dl is not None:
        out["expected_loss"] = min_expected_loss(state, m.id, dl, n_search, n_valid, seed, max_usd=max_usd,
                                                 required_day=required)
    out["frontier"] = frontier(state, m.id, n_search, seed, max_usd=max_usd, required_day=required)
    out["tensor_cache_hit"] = CACHE_STATS["misses"] == misses0
    out["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
    return out
