"""V1 stochastic engine: vectorised Monte Carlo (and exact enumeration) over discrete duration outcomes.

Model (INTERFACES.md, KICKOFF_v5 section 3):
- An activity with `duration.outcomes`/`probs` draws one outcome; others keep `nominal_days`.
  Item outcomes are independent of each other and of the factors (conditionally independent given the factors,
  with the factor acting as an additive shift).
- Shared latent factors are facts. Two accepted shapes:
    binary : {"kind": "factor", "name", "p_active": p, "shift": {activity: days}}
    k-state: {"kind": "factor", "name", "states": [{"p": p_0, "shift": {...}}, {"p": p_1, "shift": {...}}, ...]}
  In state s, `shift[activity]` days are added to that activity's duration. Internally a binary factor is the
  2-state factor [active (p), inactive (1-p)], so state index 0 = active (keeps the original CRN mapping
  `active <=> V < p_active`).
- Levers (cpath.engine.stn semantics): shorten -> max(0, d - sum(effects)); advance_release -> the release day
  moves earlier (only if the activity has one), floor at day 0. Contract-v2 `Lever.effects` extra
  (target, days) pairs are applied with the lever's kind.
- Each sample is one forward pass (max over predecessors + lag, release floor, + duration) in topological
  order: exact per sample for this class (monotone event-time functions).
- Maximum lags (contract v2 `Precedence.max_lag_days`, read with getattr): each sample uses the LEAST FEASIBLE
  schedule (the earliest schedule satisfying every min and max lag, as cpath.engine.stn), so P(on time), finish
  days and delay loss all follow the same rule. A sample with NO feasible schedule (contradictory max lags)
  counts as a FAILURE for P(on time), and its delay loss is undefined (expected loss: needs_human / excluded).

Common random numbers: the uniforms depend only on (seed, stream, n) and the project's uncertainty structure,
never on the lever set, so lever comparisons are paired sample by sample.

Sample kinds (`SampleSet.kind`, `milestone_stats(kind=...)`):
  "mc"          unweighted Monte Carlo: Wilson intervals / one-sided lower bounds allowed.
  "exact"       exact enumeration with probability weights: numbers are exact under the model.
  "exploration" importance-reweighted MC (posterior weights, see cpath.engine.belief): point estimates for
                interactive exploration only, labelled so, NEVER given a Wilson interval or a lower bound.

Public API:
    unsupported(state, job=None) -> list[str]          (non-empty => caller must return needs_human)
    draw(state, n, seed, stream=0) -> Draws             (MC base durations + latent indices, before levers)
    enumerate_exact(state, cap=EXACT_CAP) -> Draws|None (all scenarios with probability weights)
    evaluate(state, draws, lever_ids=()) -> SampleSet
    sample(state, n, seed, lever_ids=(), stream=0) -> SampleSet
    forward(state, durations, lever_ids=()) -> (finish by milestone, early finishes, max-lag violated mask)
    finish_days(state, durations, lever_ids=()) -> (finish by milestone, early finishes)
    milestone_stats(finish, required_day, weights=None, kind=None, violated=None, loss=None) -> dict
    factor_models(state) -> list[dict]                  (full binary + k-state factor models)
STABLE helpers used by other modules (keep shapes):
    factor_facts(state) -> list[{name, p_active, shift, fact_id}]   (wave-1 shape; k-state: worst-case shift)
    Draws.factors_active -> {binary factor name: bool array}        (state 0 = active)
    own_outcome_index(state, draws, activity_id) -> np.ndarray       (own outcome index per sample, pre-shift)
All probabilities are MODELED probabilities under the stated (synthetic) distributions, not forecasts.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional, Sequence

import numpy as np

from cpath.engine import stn
from cpath.schemas import Lever, ProjectState

EXACT_CAP = 59049  # 3^10 joint scenarios (factors x items), v5 section 3
PROB_TOL = 1e-6
Z95_ONE = 1.6448536269514722  # one-sided 95 %
Z95_TWO = 1.959963984540054  # two-sided 95 %
TIMING_MODEL = ("least-feasible-schedule/v3 (release floor 0, FS lags, shorten=max(0,d-e), max lags pushed "
                "Bellman-Ford style, infeasible sample=failure)")


# --------------------------------------------------------------------------- model extraction


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and not math.isnan(float(x))


def factor_models(state: ProjectState) -> list[dict]:
    """Normalised factor models (binary and k-state), sorted by name (stable draw order).
    Each: {name, states: [{"p", "shift"}], binary: bool, fact_id}. Malformed ones are reported by unsupported()."""
    out = []
    for f in state.facts:
        v = f.value
        if not (isinstance(v, dict) and v.get("kind") == "factor"):
            continue
        if "states" in v:
            states = [{"p": s.get("p") if isinstance(s, dict) else None,
                       "shift": (s.get("shift") or {}) if isinstance(s, dict) else None}
                      for s in (v.get("states") or [])]
            binary = False
        else:
            p = v.get("p_active")
            states = [{"p": p, "shift": v.get("shift") or {}},
                      {"p": (1.0 - p) if _num(p) else None, "shift": {}}]
            binary = True
        out.append({"name": v.get("name"), "states": states, "binary": binary, "fact_id": f.id})
    return sorted(out, key=lambda d: str(d["name"]))


def factor_facts(state: ProjectState) -> list[dict]:
    """STABLE wave-1 shape (used by cpath.engine.voi): one dict per factor, sorted by name, with keys
    {name, p_active, shift, fact_id}. Binary factors: exactly the fact's p_active and shift.
    k-state factors additionally carry {"states", "k_state": True}; their p_active is None and `shift` is the
    worst case (per-activity maximum over states), so it is only an upper bound. Use factor_models() for the full
    model and own_outcome_index() to recover an activity's own outcome per sample."""
    out = []
    for f in factor_models(state):
        if f["binary"]:
            out.append({"name": f["name"], "p_active": f["states"][0]["p"], "shift": f["states"][0]["shift"],
                        "fact_id": f["fact_id"]})
        else:
            worst: dict = {}
            for s_ in f["states"]:
                for act, days in (s_["shift"] or {}).items() if isinstance(s_["shift"], dict) else []:
                    worst[act] = max(worst.get(act, 0), days) if isinstance(days, int) else worst.get(act, 0)
            out.append({"name": f["name"], "p_active": None, "shift": worst, "fact_id": f["fact_id"],
                        "states": f["states"], "k_state": True})
    return out


def uncertain_activities(state: ProjectState) -> list:
    return [a for a in state.activities if a.duration.outcomes]


def max_lags(state: ProjectState) -> list[tuple[str, str, int]]:
    """(before, after, max_lag_days) for every precedence with a maximum lag (contract v2 field, via getattr)."""
    return [(p.before, p.after, int(p.max_lag_days)) for p in state.precedences
            if getattr(p, "max_lag_days", None) is not None]


def lever_targets(lv: Lever) -> list[tuple[str, int]]:
    """(activity, days) pairs a lever acts on: its target plus contract-v2 `effects` extra pairs."""
    return [(lv.target, lv.effect_days)] + [(t, int(d)) for t, d in (getattr(lv, "effects", None) or [])]


def unsupported(state: ProjectState, job=None) -> list[str]:
    """Reasons the stochastic model cannot represent this input exactly. Never silently ignored."""
    probs: list[str] = []
    act_ids = {a.id for a in state.activities}
    for a in state.activities:
        d = a.duration
        if getattr(a, "modes", None):
            probs.append(f"unsupported_combination: {a.id} has alternative execution modes (V1 refuses modes)")
        if getattr(a, "resources", None):
            probs.append(f"unsupported_combination: {a.id} uses shared resources {sorted(a.resources)}; the V1 "
                         "sampler has no resource-feasible sequencing (partial-order schedule) to evaluate")
        if getattr(a, "windows", None):
            probs.append(f"unsupported_combination: {a.id} has booking windows (not modelled by this sampler)")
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
        if any(not _num(p) or p < 0 for p in d.probs):
            probs.append(f"{a.id}: probabilities must be non-negative numbers")
        elif abs(sum(d.probs) - 1.0) > PROB_TOL:
            probs.append(f"{a.id}: probabilities sum to {sum(d.probs):.6g}, not 1")
        if any(o < 0 for o in d.outcomes):
            probs.append(f"{a.id}: negative duration outcome")
        if d.nominal_days not in d.outcomes:
            probs.append(f"{a.id}: nominal_days {d.nominal_days} is not one of the outcomes {d.outcomes}")
    facs = factor_models(state)
    names = [f["name"] for f in facs]
    for f in facs:
        if not isinstance(f["name"], str) or not f["name"]:
            probs.append(f"factor fact {f['fact_id']}: missing name")
            continue
        if not f["states"]:
            probs.append(f"factor {f['name']}: no states")
            continue
        ps = [s["p"] for s in f["states"]]
        if any(not _num(p) or not (0.0 <= p <= 1.0) for p in ps):
            probs.append(f"factor {f['name']}: state probabilities {ps!r} are not probabilities")
        elif abs(sum(ps) - 1.0) > PROB_TOL:
            probs.append(f"factor {f['name']}: state probabilities sum to {sum(ps):.6g}, not 1")
        for s in f["states"]:
            if not isinstance(s["shift"], dict):
                probs.append(f"factor {f['name']}: shift must be a mapping activity -> days")
                continue
            for act, days in s["shift"].items():
                if act not in act_ids:
                    probs.append(f"factor {f['name']}: shift names unknown activity {act!r}")
                elif not isinstance(days, int) or isinstance(days, bool) or days < 0:
                    probs.append(f"factor {f['name']}: shift for {act} must be a non-negative integer number of days")
    dup = sorted({n for n in names if names.count(n) > 1 and isinstance(n, str)})
    if dup:
        probs.append(f"factor defined more than once: {', '.join(dup)}")
    for a in state.activities:
        for fn in a.duration.factors:
            if fn not in names:
                probs.append(f"{a.id}: factor {fn!r} has no factor fact (kind 'factor') defining it")
    for lv in state.levers:
        for t, days in lever_targets(lv):
            if t not in act_ids:
                probs.append(f"lever {lv.id}: unknown target activity {t!r}")
            if days < 0:
                probs.append(f"lever {lv.id}: negative effect on {t} (lengthens work) is outside the supported class")
        if lv.kind not in ("shorten", "advance_release"):
            probs.append(f"lever {lv.id}: kind {lv.kind!r} is outside the supported class")
        if getattr(lv, "mode_of", None):
            probs.append(f"unsupported_combination: lever {lv.id} selects an execution mode (V1 refuses modes)")
        if price_at(lv, state.today) < 0:
            probs.append(f"lever {lv.id}: negative price")
    for p in state.precedences:
        if p.before not in act_ids or p.after not in act_ids:
            probs.append(f"precedence {p.before} -> {p.after} references an unknown activity")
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


def price_at(lv: Lever, day: int) -> float:
    """Price on `day` = cost of the last cost_schedule entry with from_day <= day (else cost_usd)."""
    c = lv.cost_usd
    for from_day, cost in sorted(lv.cost_schedule or []):
        if from_day <= day:
            c = cost
    return float(c)


# --------------------------------------------------------------------------- network


@dataclass
class _Net:
    ids: list[str]
    idx: dict[str, int]
    order: list[int]
    preds: dict[int, list[tuple[int, int]]]
    release: dict[str, Optional[int]]
    nominal: np.ndarray
    max_lags: list[tuple[int, int, int]]


def _net(state: ProjectState) -> _Net:
    ids = [a.id for a in state.activities]
    idx = {a: i for i, a in enumerate(ids)}
    order = [idx[a] for a in stn.topo_order(state)]
    preds: dict[int, list[tuple[int, int]]] = {i: [] for i in range(len(ids))}
    for p in state.precedences:
        preds[idx[p.after]].append((idx[p.before], p.lag_days))
    return _Net(ids=ids, idx=idx, order=order, preds=preds,
                release={a.id: a.release_day for a in state.activities},
                nominal=np.array([a.duration.nominal_days for a in state.activities], dtype=np.int64),
                max_lags=[(idx[b], idx[a], m) for b, a, m in max_lags(state)])


def _levers(state: ProjectState, lever_ids: Iterable) -> list[Lever]:
    return [state.lever(x) if isinstance(x, str) else x for x in lever_ids]


def forward(state: ProjectState, durations: np.ndarray, lever_ids: Iterable = (),
            net: Optional[_Net] = None) -> tuple[dict[str, np.ndarray], np.ndarray, Optional[np.ndarray]]:
    """Least feasible (earliest) schedule per sample for a (n, n_activities) matrix of base durations (before
    levers): a topological forward pass, plus, when maximum lags exist, Bellman-Ford style rounds that push a
    predecessor's start later until every max lag holds (the least solution of the difference constraints, the
    same schedule cpath.engine.stn computes). A simple longest path uses each max-lag edge at most once, so a
    feasible sample is stable after |max lags| + 1 rounds; a sample still moving is infeasible (positive cycle).
    Returns ({milestone_id: finish days}, early-finish matrix, infeasible mask (n,) or None without max lags).
    Finish days of infeasible samples are meaningless; they count as failures."""
    net = net or _net(state)
    durations = np.asarray(durations, dtype=np.int64)
    if durations.ndim == 1:
        durations = durations[None, :]
    n = durations.shape[0]
    cut = np.zeros(len(net.ids), dtype=np.int64)
    release = dict(net.release)
    for lv in _levers(state, lever_ids):
        for target, days in lever_targets(lv):
            if lv.kind == "shorten":
                cut[net.idx[target]] += days
            elif lv.kind == "advance_release":
                r = release[target]
                if r is not None:
                    release[target] = r - days
    dur = np.maximum(0, durations - cut[None, :])
    floor = np.array([stn.release_floor(release[a]) for a in net.ids], dtype=np.int64)
    lb = np.tile(floor, (n, 1))  # lower bounds on each start (release floor, raised by max-lag pushes)
    ef = np.empty((n, len(net.ids)), dtype=np.int64)
    violated = None
    rounds = len(net.max_lags) + 2
    for it in range(rounds):
        for j in net.order:
            es = lb[:, j].copy()
            for b, lag in net.preds[j]:
                np.maximum(es, ef[:, b] + lag, out=es)
            ef[:, j] = es + dur[:, j]
        if not net.max_lags:
            break
        bad = np.zeros(n, dtype=bool)
        for b, a, m in net.max_lags:
            need = (ef[:, a] - dur[:, a]) - m - dur[:, b]  # start of b so that b.f >= a.s - max_lag
            push = need > ef[:, b] - dur[:, b]
            if push.any():
                bad |= push
                lb[:, b] = np.where(push, np.maximum(lb[:, b], need), lb[:, b])
        if not bad.any():
            violated = np.zeros(n, dtype=bool)
            break
        if it == rounds - 1:
            violated = bad  # still moving after |max lags| + 1 pushes: positive cycle, no feasible schedule
    fin = {m.id: ef[:, net.idx[m.activity]] for m in state.milestones}
    return fin, ef, violated


def finish_days(state: ProjectState, durations: np.ndarray, lever_ids: Iterable = (),
                net: Optional[_Net] = None) -> tuple[dict[str, np.ndarray], np.ndarray]:
    fin, ef, _ = forward(state, durations, lever_ids, net)
    return fin, ef


# --------------------------------------------------------------------------- draws


@dataclass
class Draws:
    """Base durations per sample (factor shifts included, levers NOT applied) and the latent indices behind them."""

    base: np.ndarray  # (n, n_activities) int
    seed: Optional[int]
    stream: Optional[int]
    exact: bool = False
    weights: Optional[np.ndarray] = None  # exact enumeration only (sums to 1)
    outcome_idx: dict[str, np.ndarray] = field(default_factory=dict)  # activity -> outcome index per sample
    factor_state: dict[str, np.ndarray] = field(default_factory=dict)  # factor -> state index per sample
    binary_factors: tuple = ()  # names of binary (p_active) factors

    @property
    def n(self) -> int:
        return int(self.base.shape[0])

    @property
    def factors_active(self) -> dict[str, np.ndarray]:
        """STABLE wave-1 view: binary factors only (state 0 = active). k-state factors are not listed."""
        return {k: v == 0 for k, v in self.factor_state.items() if k in self.binary_factors}


def rng_for(seed: int, stream: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence([int(seed), int(stream)]))


def _apply_factor(base: np.ndarray, net: _Net, f: dict, state_idx: np.ndarray) -> None:
    for s_i, s in enumerate(f["states"]):
        on = (state_idx == s_i).astype(np.int64)
        for act, days in s["shift"].items():
            base[:, net.idx[act]] += on * int(days)


def draw(state: ProjectState, n: int, seed: int, stream: int = 0) -> Draws:
    """n Monte Carlo scenarios. Uniform matrix shape depends only on the project, so CRN hold across lever sets."""
    net = _net(state)
    unc = uncertain_activities(state)
    facs = factor_models(state)
    rng = rng_for(seed, stream)
    U = rng.random((n, len(unc)))
    V = rng.random((n, len(facs)))
    base = np.tile(net.nominal, (n, 1))
    oidx = {}
    for k, a in enumerate(unc):
        cp = np.cumsum(np.asarray(a.duration.probs, dtype=float))
        cp = cp / cp[-1]
        pick = np.minimum(np.searchsorted(cp, U[:, k], side="right"), len(cp) - 1)
        oidx[a.id] = pick
        base[:, net.idx[a.id]] = np.asarray(a.duration.outcomes, dtype=np.int64)[pick]
    fstate = {}
    for k, f in enumerate(facs):
        cp = np.cumsum([float(s["p"]) for s in f["states"]])
        cp = cp / cp[-1]
        si = np.minimum(np.searchsorted(cp, V[:, k], side="right"), len(cp) - 1)
        fstate[f["name"]] = si
        _apply_factor(base, net, f, si)
    return Draws(base=base, seed=seed, stream=stream, exact=False, outcome_idx=oidx, factor_state=fstate,
                 binary_factors=tuple(f["name"] for f in facs if f["binary"]))


def own_outcome_index(state: ProjectState, draws, activity_id: str) -> np.ndarray:
    """STABLE: per sample/scenario, the index (into activity.duration.outcomes) of `activity_id`'s OWN outcome,
    before any factor shift. Works on Draws (MC or exact) and on SampleSets made from them."""
    a = state.activity(activity_id)
    if not a.duration.outcomes:
        raise ValueError(f"{activity_id} has no duration outcomes")
    idx = getattr(draws, "outcome_idx", None) or {}
    if activity_id not in idx:
        raise ValueError(f"{activity_id}: these samples carry no outcome index (draw them with stochastic.draw)")
    return np.asarray(idx[activity_id], dtype=np.int64)


def scenario_count(state: ProjectState) -> int:
    c = 1
    for a in uncertain_activities(state):
        c *= len(a.duration.outcomes)
    for f in factor_models(state):
        c *= len(f["states"])
    return c


def enumerate_exact(state: ProjectState, cap: int = EXACT_CAP) -> Optional[Draws]:
    """Every joint scenario (factor states x item outcomes) with its probability; None if more than `cap`."""
    if scenario_count(state) > cap:
        return None
    net = _net(state)
    unc = uncertain_activities(state)
    facs = factor_models(state)
    sizes = [len(f["states"]) for f in facs] + [len(a.duration.outcomes) for a in unc]
    grid = np.indices(sizes).reshape(len(sizes), -1).T if sizes else np.zeros((1, 0), dtype=int)
    n = grid.shape[0]
    w = np.ones(n)
    base = np.tile(net.nominal, (n, 1))
    oidx = {}
    for k, a in enumerate(unc):
        col = grid[:, len(facs) + k]
        oidx[a.id] = col
        base[:, net.idx[a.id]] = np.asarray(a.duration.outcomes, dtype=np.int64)[col]
        w *= np.asarray(a.duration.probs, dtype=float)[col]
    fstate = {}
    for k, f in enumerate(facs):
        col = grid[:, k]
        fstate[f["name"]] = col
        w *= np.asarray([float(s["p"]) for s in f["states"]])[col]
        _apply_factor(base, net, f, col)
    return Draws(base=base, seed=None, stream=None, exact=True, weights=w / w.sum(), outcome_idx=oidx,
                 factor_state=fstate, binary_factors=tuple(f["name"] for f in facs if f["binary"]))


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
    violated: Optional[np.ndarray] = None  # no feasible schedule (contradictory max lags): counts as failure
    outcome_idx: dict[str, np.ndarray] = field(default_factory=dict)
    factor_state: dict[str, np.ndarray] = field(default_factory=dict)
    kind: str = "mc"  # "mc" | "exact" | "exploration"
    ess: Optional[float] = None
    resampled: bool = False
    label: str = "modeled"

    @property
    def n(self) -> int:
        return int(self.ef.shape[0])

    def on_time(self, milestone_id: str, required_day: int) -> np.ndarray:
        on = self.finish[milestone_id] <= required_day
        return on if self.violated is None else on & ~self.violated


def evaluate(state: ProjectState, draws: Draws, lever_ids: Iterable = (), net: Optional[_Net] = None) -> SampleSet:
    net = net or _net(state)
    lv = _levers(state, lever_ids)
    fin, ef, viol = forward(state, draws.base, lv, net)
    return SampleSet(finish=fin, ef=ef, activity_ids=net.ids, lever_ids=[x.id for x in lv], seed=draws.seed,
                     stream=draws.stream, exact=draws.exact, weights=draws.weights, violated=viol,
                     outcome_idx=draws.outcome_idx, factor_state=draws.factor_state,
                     kind="exact" if draws.exact else "mc")


def sample(state: ProjectState, n: int, seed: int, lever_ids: Sequence = (), stream: int = 0) -> SampleSet:
    """INTERFACES API. Same (seed, stream) => same underlying draws for every lever set."""
    return evaluate(state, draw(state, n, seed, stream), lever_ids)


# --------------------------------------------------------------------------- statistics


def wilson_lower(successes: int, n: int, z: float = Z95_ONE) -> float:
    """One-sided Wilson score lower bound (unweighted Bernoulli samples only)."""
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


def ess(weights: np.ndarray) -> float:
    """Effective sample size (sum w)^2 / sum w^2."""
    w = np.asarray(weights, dtype=float)
    s2 = float(np.sum(w * w))
    return float(np.sum(w)) ** 2 / s2 if s2 > 0 else 0.0


def _quantile(sorted_x: np.ndarray, q: float, cum_w: Optional[np.ndarray] = None) -> int:
    """Smallest value v with P(X <= v) >= q."""
    if cum_w is not None:
        i = int(np.searchsorted(cum_w, q * cum_w[-1] - 1e-12, side="left"))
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


def milestone_stats(finish: np.ndarray, required_day: int, weights: Optional[np.ndarray] = None,
                    kind: Optional[str] = None, violated: Optional[np.ndarray] = None,
                    loss: Optional[Callable[[np.ndarray], np.ndarray]] = None) -> dict:
    """P(on time), expected days late, P50, P90 (+ expected delay loss if `loss` is given).
    kind "mc": two-sided 95 % Wilson interval and one-sided 95 % lower bound. kind "exact" (weights from
    enumeration): exact under the model. kind "exploration" (posterior weights): point estimates only, no interval.
    A sample with no feasible schedule (`violated`) counts as not on time; with a `loss`, the expected loss is
    then undefined (None) because lateness is undefined."""
    finish = np.asarray(finish)
    kind = kind or ("mc" if weights is None else "exact")
    on = finish <= required_day
    if violated is not None:
        on = on & ~violated
    late = np.maximum(0, finish - required_day)
    extra: dict = {}
    if violated is not None:
        extra["p_max_lag_violation"] = float(violated.mean() if weights is None else np.sum(weights * violated) / np.sum(weights))
        extra["max_lag_note"] = ("least feasible schedule per sample (max lags enforced); samples with no feasible "
                                 "schedule count as failures")
    loss_undefined = loss is not None and violated is not None and bool(np.any(violated))
    if weights is not None:
        w = np.asarray(weights, dtype=float) / float(np.sum(weights))
        order = np.argsort(finish, kind="stable")
        xs, cw = finish[order], np.cumsum(w[order])
        p = float(np.sum(w * on))
        edl = float(np.sum(w * late))
        p50, p90 = _quantile(xs, 0.5, cw), _quantile(xs, 0.9, cw)
        if loss is not None:
            extra["expected_loss_usd"] = None if loss_undefined else float(np.sum(w * loss(late)))
        if kind == "exploration":
            return {"p_on_time": p, "p_on_time_ci95": None, "p_on_time_lcb": None, "expected_days_late": edl,
                    "expected_days_late_ci95": None, "p50_day": p50, "p90_day": p90, "p50_ci95": None,
                    "p90_ci95": None, "n": int(len(finish)), "successes": None, "ess": ess(w),
                    "method": "importance-reweighted monte carlo", "label": "exploration",
                    "note": "weighted estimate for interactive exploration only; no interval; not a validated claim",
                    **extra}
        return {"p_on_time": p, "p_on_time_ci95": [p, p], "p_on_time_lcb": p, "expected_days_late": edl,
                "expected_days_late_ci95": [edl, edl], "p50_day": p50, "p90_day": p90,
                "p50_ci95": [p50, p50], "p90_ci95": [p90, p90], "n": int(len(finish)), "successes": None,
                "method": "exact enumeration", "label": "modeled", **extra}
    n = int(len(finish))
    x = int(on.sum())
    xs = np.sort(finish)
    edl = float(late.mean())
    se = float(late.std(ddof=1) / math.sqrt(n)) if n > 1 else 0.0
    lo, hi = wilson_interval(x, n)
    if loss_undefined:
        extra["expected_loss_usd"] = None
        extra["expected_loss_ci95"] = None
        extra["loss_note"] = "undefined: some samples have no feasible schedule"
    elif loss is not None:
        lv = loss(late)
        lse = float(lv.std(ddof=1) / math.sqrt(n)) if n > 1 else 0.0
        extra["expected_loss_usd"] = float(lv.mean())
        extra["expected_loss_ci95"] = [max(0.0, float(lv.mean()) - Z95_TWO * lse), float(lv.mean()) + Z95_TWO * lse]
    return {"p_on_time": x / n, "p_on_time_ci95": [lo, hi], "p_on_time_lcb": wilson_lower(x, n),
            "expected_days_late": edl, "expected_days_late_ci95": [max(0.0, edl - Z95_TWO * se), edl + Z95_TWO * se],
            "p50_day": _quantile(xs, 0.5), "p90_day": _quantile(xs, 0.9),
            "p50_ci95": list(_order_stat_ci(xs, 0.5)), "p90_ci95": list(_order_stat_ci(xs, 0.9)),
            "n": n, "successes": x, "method": "monte carlo", "label": "modeled", **extra}


def summarize(state: ProjectState, ss: SampleSet) -> dict[str, dict]:
    """milestone_stats for every milestone of a SampleSet."""
    return {m.id: {**milestone_stats(ss.finish[m.id], m.required_day, ss.weights, ss.kind, ss.violated),
                   "required_day": m.required_day}
            for m in state.milestones}
