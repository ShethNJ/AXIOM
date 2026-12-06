"""Resource-feasible sequencing as a partial-order schedule (B5).

sequence(state, capacities, milestone_ids=None, max_contending=8, reliability_samples=2000, seed=0) -> dict

1. Scenario: "P50" durations - each activity's median outcome (smallest outcome with cumulative probability
   >= 0.5; nominal_days if it has no outcomes), plus the shift of every shared factor with p_active > 0.5.
2. Contending activities: those that use a capacity-limited resource (Activity.resources[r] > 0 for a
   ResourceCapacity r). More than `max_contending` -> status "unsupported_scale" (no CP-SAT here; never a
   heuristic presented as optimal).
3. Exhaustive search over every priority order of the contending activities: a serial schedule-generation
   pass places activities in topological order (contending ones by priority) at the earliest start that
   respects precedences, releases, booking windows (Activity.windows: the start snaps to the next window start)
   and every resource capacity. The order with the smallest (maximum lateness over the milestones, sum of
   milestone finishes, order index) is chosen: exact over the stated orders for the P50 scenario.
4. The chosen schedule becomes a partial order: for every pair of activities sharing a resource with
   f_i <= s_j an arc i -> j is added. Any activities left unordered overlapped in the P50 schedule, so they
   pairwise intersect and (intervals on a line) were all running at one instant: the partial order keeps
   every resource within capacity for ANY durations.
5. Reliability: P(on time) of that fixed sequencing policy under the modelled duration distributions
   (cpath.engine.stochastic, common random numbers) - a LOWER BOUND on an adaptive policy that may re-sequence
   as durations become known. Not computed (None + reason) when the stochastic model refuses the input or
   booking windows are present (the sampler does not snap to windows).

Fails closed (status "unsupported"): alternative modes, capacity windows on a ResourceCapacity (their meaning
is not fixed by the contract), max lags, an activity needing more units than the capacity.
"""
from __future__ import annotations

import bisect
import itertools
from typing import Optional

from cpath.engine import stn
from cpath.schemas import Precedence, ProjectState, ResourceCapacity

POLICY_NOTE = ("reliability of this fixed sequencing policy under the modelled (synthetic) distributions: a lower "
               "bound on an adaptive policy that may re-sequence")


def p50_durations(state: ProjectState) -> dict[str, int]:
    shift: dict[str, int] = {}
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "factor" and float(v.get("p_active") or 0) > 0.5:
            for a, d in (v.get("shift") or {}).items():
                shift[a] = shift.get(a, 0) + int(d)
    out = {}
    for a in state.activities:
        d = a.duration
        if d.outcomes and d.probs and len(d.outcomes) == len(d.probs):
            cum = 0.0
            med = None
            for o, p in sorted(zip(d.outcomes, d.probs)):
                cum += p
                if cum >= 0.5 - 1e-12:
                    med = o
                    break
            base = med if med is not None else max(d.outcomes)
        else:
            base = d.nominal_days
        out[a.id] = int(base) + shift.get(a.id, 0)
    return out


def _unsupported(state: ProjectState, caps: list[ResourceCapacity]) -> list[str]:
    out = []
    if stn.has_max_lags(state):
        out.append("max lags are not supported by the sequencing search")
    for a in state.activities:
        if getattr(a, "modes", None):
            out.append(f"{a.id} has alternative modes (needs a human choice)")
    capmap = {}
    for c in caps:
        if c.windows:
            out.append(f"capacity windows on {c.resource} are not modelled")
        capmap[c.resource] = min(capmap.get(c.resource, c.capacity), c.capacity)
    for a in state.activities:
        for r, u in (getattr(a, "resources", None) or {}).items():
            if r in capmap and u > capmap[r]:
                out.append(f"{a.id} needs {u} units of {r} but the capacity is {capmap[r]}")
    return out


def _snap(t: int, windows: list[int]) -> Optional[int]:
    if not windows:
        return t
    ws = sorted(windows)
    i = bisect.bisect_left(ws, t)
    return ws[i] if i < len(ws) else None


def _sgs(state: ProjectState, dur: dict[str, int], topo: list[str], prio: dict[str, int],
         use: dict[str, dict[str, int]], cap: dict[str, int]) -> Optional[dict[str, tuple[int, int]]]:
    """Serial schedule generation. Returns {activity: (start, finish)} or None if a window cannot be met."""
    acts = {a.id: a for a in state.activities}
    preds: dict[str, list] = {a: [] for a in topo}
    for p in state.precedences:
        preds[p.after].append(p)
    pos = {a: i for i, a in enumerate(topo)}
    indeg = {a: len(preds[a]) for a in topo}
    succs: dict[str, list[str]] = {a: [] for a in topo}
    for p in state.precedences:
        succs[p.before].append(p.after)
    ready = [a for a in topo if indeg[a] == 0]
    profile: dict[str, dict[int, int]] = {r: {} for r in cap}
    out: dict[str, tuple[int, int]] = {}
    while ready:
        ready.sort(key=lambda a: (prio.get(a, -1), pos[a]))  # non-contending first (they use no resource)
        a = ready.pop(0)
        t = max([stn.release_floor(acts[a].release_day)] + [out[p.before][1] + p.lag_days for p in preds[a]])
        windows = list(getattr(acts[a], "windows", None) or [])
        need = {r: u for r, u in use.get(a, {}).items() if r in cap and u > 0}
        while True:
            s = _snap(t, windows)
            if s is None:
                return None
            d = dur[a]
            clash = None
            for r, u in need.items():
                for x in range(s, s + d):
                    if profile[r].get(x, 0) + u > cap[r]:
                        clash = x
                        break
                if clash is not None:
                    break
            if clash is None:
                break
            t = clash + 1
        for r, u in need.items():
            for x in range(s, s + dur[a]):
                profile[r][x] = profile[r].get(x, 0) + u
        out[a] = (s, s + dur[a])
        for b in succs[a]:
            indeg[b] -= 1
            if indeg[b] == 0:
                ready.append(b)
    return out


def sequence(state: ProjectState, capacities: list[ResourceCapacity], milestone_ids: Optional[list[str]] = None,
             max_contending: int = 8, reliability_samples: int = 2000, seed: int = 0, scenario: str = "p50",
             latest_start: Optional[dict[str, int]] = None) -> dict:
    """scenario "p50" (default) or "nominal" (the deterministic durations diagnose/recover use).
    latest_start {activity: day}: start windows; orders are ranked first by total days past these windows."""
    caps = list(capacities)
    cap: dict[str, int] = {}
    for c in caps:
        cap[c.resource] = min(cap.get(c.resource, c.capacity), c.capacity)
    mids = milestone_ids or [m.id for m in state.milestones]
    if scenario not in ("p50", "nominal"):
        raise ValueError(f"unknown scenario {scenario}")
    latest_start = dict(latest_start or {})
    base = {"scenario": "P50" if scenario == "p50" else "nominal", "capacities": cap, "policy_note": POLICY_NOTE}
    bad = _unsupported(state, caps)
    if bad:
        return {**base, "status": "unsupported", "reason": "; ".join(bad)}
    use = {a.id: dict(getattr(a, "resources", None) or {}) for a in state.activities}
    contending = [a.id for a in state.activities if any(use[a.id].get(r, 0) > 0 for r in cap)]
    if len(contending) > max_contending:
        return {**base, "status": "unsupported_scale", "contending": contending,
                "reason": f"{len(contending)} contending activities > {max_contending}: exhaustive ordering not run"}
    dur = p50_durations(state) if scenario == "p50" else {a.id: a.duration.nominal_days for a in state.activities}
    topo = stn.topo_order(state)
    req = {m: state.milestone(m).required_day for m in mids}
    mact = {m: state.milestone(m).activity for m in mids}
    best = None
    n_orders = 0
    for k, perm in enumerate(itertools.permutations(contending)):
        n_orders += 1
        prio = {a: i for i, a in enumerate(perm)}
        sched = _sgs(state, dur, topo, prio, use, cap)
        if sched is None:
            continue
        fins = {m: sched[mact[m]][1] for m in mids}
        over = sum(max(0, sched[a][0] - d) for a, d in latest_start.items() if a in sched)
        key = (over, max([fins[m] - req[m] for m in mids] + [-10**9]), sum(fins.values()), k)
        if best is None or key < best[0]:
            best = (key, perm, sched, fins)
    if best is None:
        return {**base, "status": "infeasible", "contending": contending, "n_orders": n_orders,
                "reason": "no order meets the booking windows"}
    _, perm, sched, fins = best
    arcs = []
    existing = {(p.before, p.after) for p in state.precedences}
    for i, j in itertools.permutations(contending, 2):
        shared = any(use[i].get(r, 0) > 0 and use[j].get(r, 0) > 0 for r in cap)
        if shared and sched[i][1] <= sched[j][0] and (i, j) not in existing:
            arcs.append((i, j))
    pos_state = with_arcs(state, arcs)
    result = {**base, "status": "ok" if contending else "no_contention", "contending": contending,
              "order": list(perm), "n_orders": n_orders, "durations": dur,
              "schedule": {a: list(v) for a, v in sched.items()}, "finish": fins, "required": req,
              "arcs": [list(x) for x in arcs], "optimality_scope":
              f"exact over the {n_orders} priority orders of {len(contending)} contending activities, "
              f"{base['scenario']} scenario"}
    result["reliability"], result["reliability_note"] = _reliability(pos_state, mids, reliability_samples, seed)
    return result


def with_arcs(state: ProjectState, arcs) -> ProjectState:
    new = state.model_copy(deep=True)
    new.precedences = list(new.precedences) + [Precedence(before=i, after=j) for i, j in arcs]
    return new


def _reliability(pos_state: ProjectState, mids: list[str], n: int, seed: int):
    if any(getattr(a, "windows", None) for a in pos_state.activities):
        return None, "not computed: the sampler does not snap to booking windows"
    try:
        from cpath.engine import stochastic as sto
    except Exception as e:  # noqa: BLE001
        return None, f"not computed: stochastic engine unavailable ({e})"
    # the sequencing arcs already keep every resource within capacity for any durations (verify_sequence), so
    # the sampler evaluates the partial order with resource usage removed
    pos_state = pos_state.model_copy(deep=True)
    for a in pos_state.activities:
        a.resources = {}
    why = sto.unsupported(pos_state)
    if why:
        return None, "not computed: " + "; ".join(why)
    ss = sto.sample(pos_state, n, seed)
    out = {}
    for m in mids:
        out[m] = sto.milestone_stats(ss.finish[m], pos_state.milestone(m).required_day)
    return out, POLICY_NOTE
