"""V1 stochastic engine: vectorised Monte Carlo (and exact enumeration) over discrete duration outcomes.

Model (INTERFACES.md, KICKOFF_v5 section 3):
- An activity with `duration.outcomes`/`probs` draws one outcome; others keep `nominal_days`.
- Shared latent factors are facts with value {"kind": "factor", "name", "p_active", "shift": {act: days}}.
  When a factor is active, `shift[act]` days are added to that activity's duration.
- Levers (deterministic, from cpath.engine.stn semantics): shorten -> max(0, d - sum(effects));
  advance_release -> release day moved earlier (only if the activity has a release day), floor at day 0.
- Each sample is one forward pass (max over predecessors + lag, release floor, + duration) in topological
  order: exact per sample for this class (monotone event-time functions).

Common random numbers: the uniforms depend only on (seed, stream, n) and the project's uncertainty structure,
never on the lever set, so lever comparisons are paired sample by sample.

Public API:
    unsupported(state, job=None) -> list[str]          (non-empty => caller must return needs_human)
    draw(state, n, seed, stream=0) -> Draws             (MC base durations, before levers)
    enumerate_exact(state, cap=EXACT_CAP) -> Draws|None (all scenarios with probability weights)
    evaluate(state, draws, lever_ids=()) -> SampleSet
    sample(state, n, seed, lever_ids=(), stream=0) -> SampleSet
    finish_days(state, durations, lever_ids=()) -> dict[milestone_id, np.ndarray]
    milestone_stats(finish, required_day, weights=None) -> dict   (P(on time), CI, LCB, E[days late], P50, P90)
All probabilities are MODELED probabilities under the stated (synthetic) distributions, not forecasts.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

import numpy as np

from cpath.engine import stn
from cpath.schemas import Lever, ProjectState

EXACT_CAP = 20000
PROB_TOL = 1e-6
Z95_ONE = 1.6448536269514722  # one-sided 95 %
Z95_TWO = 1.959963984540054  # two-sided 95 %


# --------------------------------------------------------------------------- model extraction


def factor_facts(state: ProjectState) -> list[dict]:
    """Factor definitions from facts, sorted by name (stable draw order). Each: {name, p_active, shift, fact_id}."""
    out = []
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "factor":
            out.append({"name": v.get("name"), "p_active": v.get("p_active"), "shift": v.get("shift") or {},
                        "fact_id": f.id})
    return sorted(out, key=lambda d: str(d["name"]))


def uncertain_activities(state: ProjectState) -> list:
    return [a for a in state.activities if a.duration.outcomes]


def unsupported(state: ProjectState, job=None) -> list[str]:
    """Reasons the stochastic model cannot represent this input exactly. Never silently ignored."""
    probs: list[str] = []
    act_ids = {a.id for a in state.activities}
    for a in state.activities:
        d = a.duration
        if d.outcomes is None and d.probs is not None:
            probs.append(f"{a.id}: probs given without outcomes")
            continue
        if not d.outcomes:
            continue
        if d.probs is None:
            probs.append(f"{a.id}: outcomes given without probs")
            continue
        if len(d.probs) != len(d.outcomes):
            probs.append(f"{a.id}: {len(d.outcomes)} outcomes but {len(d.probs)} probs")
            continue
        if any((not isinstance(p, (int, float))) or math.isnan(p) or p < 0 for p in d.probs):
            probs.append(f"{a.id}: probabilities must be non-negative numbers")
        elif abs(sum(d.probs) - 1.0) > PROB_TOL:
            probs.append(f"{a.id}: probabilities sum to {sum(d.probs):.6g}, not 1")
        if any(o < 0 for o in d.outcomes):
            probs.append(f"{a.id}: negative duration outcome")
        if d.nominal_days not in d.outcomes:
            probs.append(f"{a.id}: nominal_days {d.nominal_days} is not one of the outcomes {d.outcomes}")
    facs = factor_facts(state)
    names = [f["name"] for f in facs]
    for f in facs:
        if not isinstance(f["name"], str) or not f["name"]:
            probs.append(f"factor fact {f['fact_id']}: missing name")
            continue
        p = f["p_active"]
        if not isinstance(p, (int, float)) or not (0.0 <= p <= 1.0):
            probs.append(f"factor {f['name']}: p_active {p!r} is not a probability")
        if not isinstance(f["shift"], dict):
            probs.append(f"factor {f['name']}: shift must be a mapping activity -> days")
            continue
        for act, days in f["shift"].items():
            if act not in act_ids:
                probs.append(f"factor {f['name']}: shift names unknown activity {act!r}")
            elif not isinstance(days, int) or days < 0:
                probs.append(f"factor {f['name']}: shift for {act} must be a non-negative integer number of days")
    dup = sorted({n for n in names if names.count(n) > 1 and isinstance(n, str)})
    if dup:
        probs.append(f"factor defined more than once: {', '.join(dup)}")
    for a in state.activities:
        for fn in a.duration.factors:
            if fn not in names:
                probs.append(f"{a.id}: factor {fn!r} has no factor fact (kind 'factor') defining it")
    for lv in state.levers:
        if lv.target not in act_ids:
            probs.append(f"lever {lv.id}: unknown target activity {lv.target!r}")
        if lv.kind not in ("shorten", "advance_release"):
            probs.append(f"lever {lv.id}: kind {lv.kind!r} is outside the supported class")
        if lv.effect_days < 0:
            probs.append(f"lever {lv.id}: negative effect (non-monotone lever) is not supported")
    for p in state.precedences:
        if p.before not in act_ids or p.after not in act_ids:
            probs.append(f"precedence {p.before} -> {p.after} references an unknown activity")
        elif p.lag_days < 0:
            probs.append(f"precedence {p.before} -> {p.after}: negative lag (maximum-lag constraint) not supported")
    if not probs:
        try:
            stn.topo_order(state)
        except Exception as e:  # noqa: BLE001
            probs.append(f"network is not a DAG: {e}")
    for prim in (job.constraints if job is not None else []):
        t = getattr(prim, "type", None)
        if t == "resource_capacity":
            probs.append(f"unsupported_combination: resource capacity constraint on {prim.resource!r} "
                         "(shared-resource sequencing is not modelled by the V1 sampler)")
        elif t == "buffer":
            probs.append("unsupported_combination: buffer primitive is not modelled by the V1 sampler")
    return probs


# --------------------------------------------------------------------------- network


@dataclass
class _Net:
    ids: list[str]
    idx: dict[str, int]
    order: list[int]
    preds: dict[int, list[tuple[int, int]]]
    release: dict[str, Optional[int]]
    nominal: np.ndarray


def _net(state: ProjectState) -> _Net:
    ids = [a.id for a in state.activities]
    idx = {a: i for i, a in enumerate(ids)}
    order = [idx[a] for a in stn.topo_order(state)]
    preds: dict[int, list[tuple[int, int]]] = {i: [] for i in range(len(ids))}
    for p in state.precedences:
        preds[idx[p.after]].append((idx[p.before], p.lag_days))
    return _Net(ids=ids, idx=idx, order=order, preds=preds,
                release={a.id: a.release_day for a in state.activities},
                nominal=np.array([a.duration.nominal_days for a in state.activities], dtype=np.int64))


def _levers(state: ProjectState, lever_ids: Iterable) -> list[Lever]:
    return [state.lever(x) if isinstance(x, str) else x for x in lever_ids]


def finish_days(state: ProjectState, durations: np.ndarray, lever_ids: Iterable = (),
                net: Optional[_Net] = None) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Forward pass for a (n, n_activities) matrix of base durations (before levers).
    Returns ({milestone_id: finish days}, early-finish matrix (n, n_activities))."""
    net = net or _net(state)
    durations = np.asarray(durations, dtype=np.int64)
    if durations.ndim == 1:
        durations = durations[None, :]
    n = durations.shape[0]
    cut = np.zeros(len(net.ids), dtype=np.int64)
    release = dict(net.release)
    for lv in _levers(state, lever_ids):
        if lv.kind == "shorten":
            cut[net.idx[lv.target]] += lv.effect_days
        elif lv.kind == "advance_release":
            r = release[lv.target]
            if r is not None:
                release[lv.target] = r - lv.effect_days
    dur = np.maximum(0, durations - cut[None, :])
    ef = np.empty((n, len(net.ids)), dtype=np.int64)
    for j in net.order:
        es = np.full(n, stn.release_floor(release[net.ids[j]]), dtype=np.int64)
        for b, lag in net.preds[j]:
            np.maximum(es, ef[:, b] + lag, out=es)
        ef[:, j] = es + dur[:, j]
    fin = {m.id: ef[:, net.idx[m.activity]] for m in state.milestones}
    return fin, ef


# --------------------------------------------------------------------------- draws


@dataclass
class Draws:
    """Base durations per sample (factor shifts included, levers NOT applied)."""

    base: np.ndarray  # (n, n_activities) int
    seed: Optional[int]
    stream: Optional[int]
    exact: bool = False
    weights: Optional[np.ndarray] = None  # exact enumeration only (sums to 1)
    factors_active: dict[str, np.ndarray] = field(default_factory=dict)

    @property
    def n(self) -> int:
        return int(self.base.shape[0])


def rng_for(seed: int, stream: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence([int(seed), int(stream)]))


def draw(state: ProjectState, n: int, seed: int, stream: int = 0) -> Draws:
    """n Monte Carlo scenarios. Uniform matrix shape depends only on the project, so CRN hold across lever sets."""
    net = _net(state)
    unc = uncertain_activities(state)
    facs = factor_facts(state)
    rng = rng_for(seed, stream)
    U = rng.random((n, len(unc)))
    V = rng.random((n, len(facs)))
    base = np.tile(net.nominal, (n, 1))
    for k, a in enumerate(unc):
        cp = np.cumsum(np.asarray(a.duration.probs, dtype=float))
        cp = cp / cp[-1]
        pick = np.minimum(np.searchsorted(cp, U[:, k], side="right"), len(cp) - 1)
        base[:, net.idx[a.id]] = np.asarray(a.duration.outcomes, dtype=np.int64)[pick]
    active = {}
    for k, f in enumerate(facs):
        on = V[:, k] < float(f["p_active"])
        active[f["name"]] = on
        for act, days in f["shift"].items():
            base[:, net.idx[act]] += on.astype(np.int64) * int(days)
    return Draws(base=base, seed=seed, stream=stream, exact=False, factors_active=active)


def scenario_count(state: ProjectState) -> int:
    c = 1
    for a in uncertain_activities(state):
        c *= len(a.duration.outcomes)
    for _ in factor_facts(state):
        c *= 2
    return c


def enumerate_exact(state: ProjectState, cap: int = EXACT_CAP) -> Optional[Draws]:
    """Every scenario (factor on/off x every outcome) with its probability; None if more than `cap` scenarios."""
    if scenario_count(state) > cap:
        return None
    net = _net(state)
    unc = uncertain_activities(state)
    facs = factor_facts(state)
    sizes = [2] * len(facs) + [len(a.duration.outcomes) for a in unc]
    grid = np.indices(sizes).reshape(len(sizes), -1).T if sizes else np.zeros((1, 0), dtype=int)
    n = grid.shape[0]
    w = np.ones(n)
    base = np.tile(net.nominal, (n, 1))
    for k, a in enumerate(unc):
        col = grid[:, len(facs) + k]
        base[:, net.idx[a.id]] = np.asarray(a.duration.outcomes, dtype=np.int64)[col]
        w *= np.asarray(a.duration.probs, dtype=float)[col]
    active = {}
    for k, f in enumerate(facs):
        on = grid[:, k] == 1
        p = float(f["p_active"])
        w *= np.where(on, p, 1.0 - p)
        active[f["name"]] = on
        for act, days in f["shift"].items():
            base[:, net.idx[act]] += on.astype(np.int64) * int(days)
    return Draws(base=base, seed=None, stream=None, exact=True, weights=w / w.sum(), factors_active=active)


# --------------------------------------------------------------------------- evaluation


@dataclass
class SampleSet:
    finish: dict[str, np.ndarray]  # milestone id -> finish day per sample
    ef: np.ndarray  # (n, n_activities) early finish per activity
    activity_ids: list[str]
    lever_ids: list[str]
    seed: Optional[int]
    stream: Optional[int]
    exact: bool = False
    weights: Optional[np.ndarray] = None

    @property
    def n(self) -> int:
        return int(self.ef.shape[0])


def evaluate(state: ProjectState, draws: Draws, lever_ids: Iterable = (), net: Optional[_Net] = None) -> SampleSet:
    net = net or _net(state)
    lv = _levers(state, lever_ids)
    fin, ef = finish_days(state, draws.base, lv, net)
    return SampleSet(finish=fin, ef=ef, activity_ids=net.ids, lever_ids=[x.id for x in lv], seed=draws.seed,
                     stream=draws.stream, exact=draws.exact, weights=draws.weights)


def sample(state: ProjectState, n: int, seed: int, lever_ids: Sequence = (), stream: int = 0) -> SampleSet:
    """INTERFACES API. Same (seed, stream) => same underlying draws for every lever set."""
    return evaluate(state, draw(state, n, seed, stream), lever_ids)


# --------------------------------------------------------------------------- statistics


def wilson_lower(successes: int, n: int, z: float = Z95_ONE) -> float:
    """One-sided Wilson score lower bound (unweighted Bernoulli samples)."""
    if n <= 0:
        return 0.0
    p = successes / n
    den = 1 + z * z / n
    centre = p + z * z / (2 * n)
    rad = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - rad) / den)


def wilson_interval(successes: int, n: int, z: float = Z95_TWO) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 1.0
    p = successes / n
    den = 1 + z * z / n
    centre = p + z * z / (2 * n)
    rad = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - rad) / den), min(1.0, (centre + rad) / den)


def _quantile(sorted_x: np.ndarray, q: float, cum_w: Optional[np.ndarray] = None) -> int:
    """Smallest value v with P(X <= v) >= q."""
    if cum_w is not None:
        i = int(np.searchsorted(cum_w, q - 1e-12, side="left"))
        return int(sorted_x[min(i, len(sorted_x) - 1)])
    n = len(sorted_x)
    i = max(0, math.ceil(q * n) - 1)
    return int(sorted_x[min(i, n - 1)])


def _order_stat_ci(sorted_x: np.ndarray, q: float) -> tuple[int, int]:
    """Approximate 95 % distribution-free interval for the q-quantile from order statistics."""
    from scipy.stats import binom

    n = len(sorted_x)
    lo = int(binom.ppf(0.025, n, q))
    hi = int(binom.ppf(0.975, n, q)) + 1
    return int(sorted_x[max(0, min(lo, n) - 1)]), int(sorted_x[min(n, max(hi, 1)) - 1])


def milestone_stats(finish: np.ndarray, required_day: int, weights: Optional[np.ndarray] = None) -> dict:
    """P(on time) (+ two-sided 95 % Wilson interval, one-sided 95 % lower bound), expected days late, P50, P90.
    With weights (exact enumeration) the numbers are exact under the model and intervals collapse."""
    finish = np.asarray(finish)
    on = finish <= required_day
    late = np.maximum(0, finish - required_day)
    if weights is not None:
        order = np.argsort(finish, kind="stable")
        xs, cw = finish[order], np.cumsum(weights[order])
        p = float(np.sum(weights * on))
        edl = float(np.sum(weights * late))
        p50, p90 = _quantile(xs, 0.5, cw), _quantile(xs, 0.9, cw)
        return {"p_on_time": p, "p_on_time_ci95": [p, p], "p_on_time_lcb": p, "expected_days_late": edl,
                "expected_days_late_ci95": [edl, edl], "p50_day": p50, "p90_day": p90,
                "p50_ci95": [p50, p50], "p90_ci95": [p90, p90], "n": int(len(finish)), "successes": None,
                "method": "exact enumeration", "label": "modeled"}
    n = int(len(finish))
    x = int(on.sum())
    xs = np.sort(finish)
    edl = float(late.mean())
    se = float(late.std(ddof=1) / math.sqrt(n)) if n > 1 else 0.0
    lo, hi = wilson_interval(x, n)
    return {"p_on_time": x / n, "p_on_time_ci95": [lo, hi], "p_on_time_lcb": wilson_lower(x, n),
            "expected_days_late": edl, "expected_days_late_ci95": [max(0.0, edl - Z95_TWO * se), edl + Z95_TWO * se],
            "p50_day": _quantile(xs, 0.5), "p90_day": _quantile(xs, 0.9),
            "p50_ci95": list(_order_stat_ci(xs, 0.5)), "p90_ci95": list(_order_stat_ci(xs, 0.9)),
            "n": n, "successes": x, "method": "monte carlo", "label": "modeled"}


def summarize(state: ProjectState, ss: SampleSet) -> dict[str, dict]:
    """milestone_stats for every milestone of a SampleSet."""
    return {m.id: {**milestone_stats(ss.finish[m.id], m.required_day, ss.weights), "required_day": m.required_day}
            for m in state.milestones}
