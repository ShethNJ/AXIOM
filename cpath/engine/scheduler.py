"""Resource-feasible sequencing as a partial-order schedule (B5).

sequence(state, capacities, milestone_ids=None, max_contending=8, reliability_samples=2000, seed=0,
         scenario="p50", latest_start=None, optimiser="cpsat", budget_s=10.0, workers=8) -> dict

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

Fails closed (status "unsupported"): capacity windows on a ResourceCapacity (their meaning is not fixed by the
contract), an activity needing more units than the capacity.

CP-SAT path (optimiser="cpsat", the default; optimiser=None restores the enumeration-only behaviour). Used ONLY
where the exhaustive search above refuses: more than `max_contending` contending activities (was
"unsupported_scale"), alternative modes or max lags (were "unsupported"). Small cases the enumeration accepts
never reach it, so their results are unchanged. The project is mapped by cpath.engine.opt.construction
(from_project: exact booking windows, modes, min / max lags, releases, capacities) and solved by
dispatch.solve(engine="cpsat-rcpsp"); every schedule passes the production check (dispatch.check). The
ranking is the enumeration's, lexicographically, one CP-SAT call per criterion (budget_s each):
  1. latest_start given: the start windows are hard; if CP-SAT proves they cannot all be met, the schedule
     minimises the total days past them instead and nothing else is optimised (status "ok", windows unmet);
  2. maximum lateness over the milestones (no milestones: makespan);
  3. sum of milestone finishes, with every milestone held to its required day + the phase-2 lateness.
The result keeps the enumeration's keys (schedule, durations, finish, arcs, reliability, ...) and adds
solver, solver_status ("optimal" only when CP-SAT proved every phase; else "feasible"), bound (proven lower
bound on the primary criterion), objective, gap_proven, phases, checked and, with modes, the chosen mode per
activity ("modes") and their extra cost: a mode other than "base" spends money, so "mode_choice_needs_human"
is True. With modes, verify_sequence must be given `apply_modes(state, result["modes"])`, the project with
the chosen modes applied. If OR-Tools is unavailable the enumeration's fail-closed answer is returned with a
note; no heuristic is ever presented as exact.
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
    soft, hard = _unsupported_split(state, caps)
    return soft + hard


def _unsupported_split(state: ProjectState, caps: list[ResourceCapacity]) -> tuple[list[str], list[str]]:
    """(reasons the CP-SAT path can model: max lags, modes; reasons nothing here models)."""
    soft = []
    if stn.has_max_lags(state):
        soft.append("max lags are not supported by the sequencing search")
    for a in state.activities:
        if getattr(a, "modes", None):
            soft.append(f"{a.id} has alternative modes (needs a human choice)")
    out = []
    capmap = {}
    for c in caps:
        if c.windows:
            out.append(f"capacity windows on {c.resource} are not modelled")
        capmap[c.resource] = min(capmap.get(c.resource, c.capacity), c.capacity)
    for a in state.activities:
        for r, u in (getattr(a, "resources", None) or {}).items():
            if r in capmap and u > capmap[r]:
                out.append(f"{a.id} needs {u} units of {r} but the capacity is {capmap[r]}")
    return soft, out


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
             latest_start: Optional[dict[str, int]] = None, optimiser: Optional[str] = "cpsat",
             budget_s: float = 10.0, workers: int = 8) -> dict:
    """scenario "p50" (default) or "nominal" (the deterministic durations diagnose/recover use).
    latest_start {activity: day}: start windows; orders are ranked first by total days past these windows.
    optimiser "cpsat": CP-SAT where the enumeration refuses (scale, modes, max lags); None: never."""
    caps = list(capacities)
    cap: dict[str, int] = {}
    for c in caps:
        cap[c.resource] = min(cap.get(c.resource, c.capacity), c.capacity)
    mids = milestone_ids or [m.id for m in state.milestones]
    if scenario not in ("p50", "nominal"):
        raise ValueError(f"unknown scenario {scenario}")
    latest_start = dict(latest_start or {})
    base = {"scenario": "P50" if scenario == "p50" else "nominal", "capacities": cap, "policy_note": POLICY_NOTE}
    soft, hard = _unsupported_split(state, caps)
    if optimiser not in (None, "cpsat"):
        raise ValueError(f"unknown optimiser {optimiser}")
    if soft or hard:
        out = {**base, "status": "unsupported", "reason": "; ".join(soft + hard)}
        if hard or optimiser is None:
            return out
        if not _cpsat_available():
            return {**out, "note": CPSAT_MISSING}
        return _cpsat_sequence(state, caps, cap, mids, scenario, latest_start, base, reliability_samples, seed,
                               budget_s, workers, trigger="; ".join(soft))
    use = {a.id: dict(getattr(a, "resources", None) or {}) for a in state.activities}
    contending = [a.id for a in state.activities if any(use[a.id].get(r, 0) > 0 for r in cap)]
    if len(contending) > max_contending:
        out = {**base, "status": "unsupported_scale", "contending": contending,
               "reason": f"{len(contending)} contending activities > {max_contending}: exhaustive ordering not run"}
        if optimiser is None:
            return out
        if not _cpsat_available():
            return {**out, "note": CPSAT_MISSING}
        return _cpsat_sequence(state, caps, cap, mids, scenario, latest_start, base, reliability_samples, seed,
                               budget_s, workers, trigger=out["reason"])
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


# --------------------------------------------------------------------------- CP-SAT path (OPT wave)
CPSAT_MISSING = ("CP-SAT (OR-Tools) is unavailable: the solver cpsat-rcpsp is not registered, so the exhaustive "
                 "search's refusal stands (no heuristic is substituted)")
_CRITERIA = {"start_overrun": "total days past the latest starts", "max_lateness": "maximum milestone lateness",
             "makespan": "makespan", "sum_finish": "sum of milestone finishes"}


def _cpsat_available() -> bool:
    try:
        from cpath.engine.opt import dispatch
    except ImportError:
        return False
    return "cpsat-rcpsp" in dispatch.solvers()


def apply_modes(state: ProjectState, modes: dict[str, str]) -> ProjectState:
    """The project with each activity's chosen mode applied (duration and resources; modes cleared): the
    state a CP-SAT result with modes is checked against (verify_sequence) and sampled on (reliability)."""
    new = state.model_copy(deep=True)
    for a in new.activities:
        mid = modes.get(a.id, "base")
        if mid == "base" or not a.modes:
            a.modes = []
            continue
        m = next(x for x in a.modes if x.id == mid)
        a.duration = m.duration.model_copy(deep=True)
        if m.resources:
            a.resources = dict(m.resources)
        a.modes = []
    return new


def _cpsat_sequence(state: ProjectState, caps: list[ResourceCapacity], cap: dict[str, int], mids: list[str],
                    scenario: str, latest_start: dict[str, int], base: dict, n_samples: int, seed: int,
                    budget_s: float, workers: int, trigger: str) -> dict:
    from cpath.engine.opt import construction as C
    from cpath.engine.opt import dispatch as D

    phases: list[dict] = []

    def run(objective: str, hard_starts: bool, deadlines: Optional[dict[str, int]] = None):
        prob = C.from_project(state, caps, scenario, mids, objective=objective, deadlines=deadlines,
                              latest_start=latest_start if (hard_starts or objective == "start_overrun") else None)
        sol = D.solve(prob, budget_s=budget_s, engine="cpsat-rcpsp", workers=workers, seed=seed)
        obj, bnd = sol.objective, sol.bound
        if objective == "start_overrun":  # sum_finish of the ~over tasks = sum of latest days + overrun
            off = sum(latest_start.values())
            obj = C.start_overrun(prob, sol.starts) if sol.starts else None
            bnd = None if bnd is None else max(0, bnd - off)
        phases.append({"criterion": _CRITERIA[objective] + (" (start windows hard)" if hard_starts else ""),
                       "status": sol.status, "objective": obj, "bound": bnd,
                       "gap_proven": (0.0 if obj is not None and obj == bnd else
                                      round((obj - bnd) / obj, 6) if obj and obj > 0 and bnd is not None else None),
                       "time_s": sol.time_s, "solver": sol.solver, "checked": sol.checked})
        return prob, sol

    head = {**base, "via": "cpsat", "trigger": trigger}
    primary = "max_lateness" if mids else "makespan"
    try:
        prob, sol = run(primary, hard_starts=bool(latest_start))
        windows_unmet = False
        if latest_start and sol.status == "infeasible":
            windows_unmet = True
            prob, sol = run("start_overrun", hard_starts=False)
    except C.UnsupportedProject as e:
        return {**head, "status": "unsupported", "reason": "; ".join(e.reasons)}
    if sol.status not in ("optimal", "feasible"):
        why = "; ".join(sol.unsupported + sol.notes)
        status = {"infeasible": "infeasible", "unsupported": "unsupported"}.get(sol.status, "unknown")
        return {**head, "status": status, "solver": sol.solver, "solver_status": sol.status, "phases": phases,
                "reason": ("CP-SAT: " + why) if status != "unknown" else
                f"CP-SAT found no schedule within {budget_s}s and proved nothing ({why})"}
    first = sol
    primary_phase = phases[-1]
    if mids and not windows_unmet:
        prob2, sol2 = run("sum_finish", hard_starts=bool(latest_start),
                          deadlines={m: state.milestone(m).required_day + first.objective for m in mids})
        if sol2.status in ("optimal", "feasible"):
            prob, sol = prob2, sol2
    proved = all(ph["status"] == "optimal" for ph in phases if ph["status"] != "infeasible")

    opts = C.mode_options(state, scenario)
    chosen = {a.id: opts[a.id][sol.modes.get(a.id, 0)]["id"] for a in state.activities}
    dur = {a: opts[a][[o["id"] for o in opts[a]].index(chosen[a])]["duration"] for a in chosen}
    use = {a: {r: u for r, u in opts[a][[o["id"] for o in opts[a]].index(chosen[a])]["resources"].items()
               if r in cap and u > 0} for a in chosen}
    sched = {a.id: (sol.starts[a.id], sol.starts[a.id] + dur[a.id]) for a in state.activities}
    contending = [a.id for a in state.activities if use[a.id]]
    mact = {m: state.milestone(m).activity for m in mids}
    fins = {m: sched[mact[m]][1] for m in mids}
    req = {m: state.milestone(m).required_day for m in mids}
    existing = {(p.before, p.after) for p in state.precedences}
    arcs = [(i, j) for i, j in itertools.permutations(contending, 2)
            if any(use[i].get(r, 0) > 0 and use[j].get(r, 0) > 0 for r in cap)
            and sched[i][1] <= sched[j][0] and (i, j) not in existing]
    has_modes = any(a.modes for a in state.activities)
    resolved = apply_modes(state, chosen) if has_modes else state
    pos_state = with_arcs(resolved, arcs)
    status_word = "optimal" if proved else "feasible"
    crit = ("total days past the latest starts (the start windows cannot all be met; nothing else optimised)"
            if windows_unmet else
            "lexicographic (" + ", ".join(ph["criterion"] for ph in phases if ph["status"] != "infeasible") + ")")
    if proved:
        scope = (f"CP-SAT ({sol.solver}) proved optimal over all integer start days"
                 f"{' and modes' if has_modes else ''}: {crit}, {base['scenario']} scenario")
    else:
        scope = (f"CP-SAT ({sol.solver}) feasible, NOT proved optimal within {budget_s}s per phase: {crit}; "
                 f"primary criterion {primary_phase['objective']} with proven lower bound {primary_phase['bound']}, "
                 f"{base['scenario']} scenario")
    result = {**head, "status": "ok" if contending else "no_contention", "contending": contending,
              "order": sorted(contending, key=lambda a: (sched[a][0], sched[a][1], a)), "durations": dur,
              "schedule": {a: list(v) for a, v in sched.items()}, "finish": fins, "required": req,
              "arcs": [list(x) for x in arcs], "optimality_scope": scope,
              "solver": sol.solver, "solver_status": status_word,
              "objective": primary_phase["objective"], "bound": primary_phase["bound"],
              "gap_proven": primary_phase["gap_proven"], "phases": phases,
              "checked": bool(sol.checked), "check_detail": sol.check_detail,
              "windows_unmet": windows_unmet}
    if has_modes:
        cost = {a.id: next(o["cost_usd"] for o in opts[a.id] if o["id"] == chosen[a.id])
                for a in state.activities if a.modes}
        result["modes"] = {a: chosen[a] for a in cost}
        result["mode_cost_usd"] = cost
        result["mode_choice_needs_human"] = any(chosen[a] != "base" for a in cost)
        result["mode_note"] = ("schedule uses the chosen modes: check it against apply_modes(state, modes); a mode "
                               "other than 'base' changes cost and needs a human decision")
    result["reliability"], result["reliability_note"] = _reliability(pos_state, mids, n_samples, seed)
    return result
