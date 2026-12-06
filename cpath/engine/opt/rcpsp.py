"""CP-SAT project scheduler "cpsat-rcpsp" (OPT wave, worker B): single- and multi-mode RCPSP with generalised
precedences, releases, hard deadlines and three objectives, on the shared `SchedProblem` model.

Model (OR-Tools CP-SAT):
- one start s_i and finish e_i per task; one OPTIONAL fixed-size interval per mode, exactly one present
  (single-mode tasks get one mandatory interval); e_i = s_i + sum_m d_m * present_m;
- a mode whose positive duration demands more than a resource's capacity is impossible and is removed; a task
  with no possible mode makes the problem infeasible (proved here, with the reason);
- AddCumulative per renewable resource over the mode intervals with positive duration and demand (zero-duration
  intervals hold nothing: the production check sweeps [s, f)); intervals demanding more than half the
  capacity are also pairwise disjoint (AddNoOverlap: implied, so it only strengthens propagation);
- precedences: s_after >= e_before + min_lag and, if set, s_after <= e_before + max_lag;
- releases: s_i >= max(release, 0) (every start is >= 0); hard deadlines: e_i <= deadline;
- horizon: problem.horizon, else derived as documented in model.py: max(0, max release) + sum of max mode
  durations + sum of positive min lags + sum of |negative max lags| (the idle time they force; OPT-7) + sum of
  positive max lags (not required by the compression lemma, only looser). This meets the contract's proven
  bound, so "infeasible" within it is a proof; the note still names the derived horizon.
  For makespan the horizon is then tightened to the makespan M of a warm-start schedule that passed the
  production check (max lags and deadlines included): the optimum is <= M, and the optimum's own schedule
  finishes every task by its makespan, so no optimal schedule is cut off.
- objectives: makespan (max finish), max_lateness (max finish - due over tasks with a due; 0 if none),
  sum_finish (sum weight * finish over tasks with weight > 0; 0 if none).

Warm start: `serial_sgs` (below; latest-finish-time priority, earliest-finishing feasible mode) is run on the
same problem and given to CP-SAT as a hint. When it passes the production check and the objective is makespan,
the horizon is tightened to its makespan (some optimal schedule finishes every task by then). If CP-SAT finds
nothing within the budget, that checked schedule is returned as "feasible" with fallback="sgs-lft" and the
best proven bound (CP-SAT's, or the precedence / resource-energy bound for makespan).
"cpsat-rcpsp-cold" (same signature) uses no heuristic at all: no hint, no tightening, no fallback.
Every result records deterministic_time (CP-SAT) and first_solution_s (wall seconds from the call to the first
incumbent, via a solution callback; the SGS finish time when its schedule is the fallback).

Status mapping: OPTIMAL -> "optimal" (bound = objective); FEASIBLE -> "feasible" with bound = ceil(CP-SAT best
bound); INFEASIBLE -> "infeasible"; UNKNOWN -> SGS incumbent ("feasible") or "unknown"; MODEL_INVALID -> "error".
Inputs this solver cannot interpret (duplicate ids, unknown task or resource references, negative demands) are
"unsupported" with reasons, never guessed.
"""
from __future__ import annotations

import math
import time
from typing import Optional

from cpath.engine.opt import dispatch
from cpath.engine.opt.model import SchedProblem, SchedSolution

try:
    import ortools
    from ortools.sat.python import cp_model

    ORTOOLS_VERSION = ".".join(ortools.__version__.split(".")[:2])
except ImportError:  # pragma: no cover - the dispatcher reports the missing solver
    cp_model = None
    ORTOOLS_VERSION = ""

NAME = "cpsat-rcpsp"
NAME_COLD = "cpsat-rcpsp-cold"  # no heuristic at all: no hint, no horizon tightening, no fallback
WARM_START = "sgs-lft"


# ----------------------------------------------------------------------------------------- input validation
def unsupported_reasons(p: SchedProblem) -> list[str]:
    out: list[str] = []
    ids = [t.id for t in p.tasks]
    if len(set(ids)) != len(ids):
        out.append("duplicate task ids")
    rids = [r.id for r in p.resources]
    if len(set(rids)) != len(rids):
        out.append("duplicate resource ids (ambiguous capacity)")
    known_r = set(rids)
    for t in p.tasks:
        for k, m in enumerate(t.modes):
            for r, u in m.demands.items():
                if u < 0:
                    out.append(f"{t.id} mode {k}: negative demand {u} on {r}")
                elif u > 0 and r not in known_r:
                    out.append(f"{t.id} mode {k}: demand on undeclared resource {r}")
        if t.weight < 0:
            out.append(f"{t.id}: negative weight {t.weight} (sum_finish minimises non-negative weights only)")
    known_t = set(ids)
    for pr in p.precedences:
        if pr.before not in known_t or pr.after not in known_t:
            out.append(f"precedence {pr.before}->{pr.after} names an unknown task")
    return out


def impossible_modes(p: SchedProblem) -> dict[str, list[int]]:
    """task id -> indices of modes that can never run: positive duration and some demand > capacity."""
    cap = {r.id: r.capacity for r in p.resources}
    out: dict[str, list[int]] = {}
    for t in p.tasks:
        bad = [k for k, m in enumerate(t.modes)
               if m.duration > 0 and any(u > cap.get(r, 0) for r, u in m.demands.items() if u > 0)]
        if bad:
            out[t.id] = bad
    return out


def derive_horizon(p: SchedProblem) -> int:
    rel = max([0] + [t.release for t in p.tasks])
    dur = sum(max(m.duration for m in t.modes) for t in p.tasks)
    lags = sum(max(0, pr.min_lag) for pr in p.precedences)
    neg = sum(max(0, -pr.max_lag) for pr in p.precedences if pr.max_lag is not None)  # forced idle (OPT-7)
    mlags = sum(max(0, pr.max_lag) for pr in p.precedences if pr.max_lag is not None)  # not needed; only looser
    return rel + dur + lags + neg + mlags


def earliest_finishes(p: SchedProblem) -> Optional[dict[str, int]]:
    """Resource-free earliest finish of every task (releases, min lags, shortest possible mode): a lower bound on
    its finish in ANY feasible schedule. None if the precedence graph has a cycle."""
    bad = impossible_modes(p)
    tasks = {t.id: t for t in p.tasks}
    ok = {i: [m for k, m in enumerate(t.modes) if k not in bad.get(i, [])] or t.modes for i, t in tasks.items()}
    dmin = {i: min(m.duration for m in ms) for i, ms in ok.items()}
    preds: dict[str, list] = {i: [] for i in tasks}
    succs: dict[str, list] = {i: [] for i in tasks}
    for pr in p.precedences:
        preds[pr.after].append(pr)
        succs[pr.before].append(pr)
    indeg = {i: len(v) for i, v in preds.items()}
    ready, es, n = [i for i in tasks if indeg[i] == 0], {}, 0
    while ready:
        i = ready.pop()
        n += 1
        es[i] = max([max(0, tasks[i].release)] + [es[pr.before] + dmin[pr.before] + pr.min_lag for pr in preds[i]])
        for pr in succs[i]:
            indeg[pr.after] -= 1
            if indeg[pr.after] == 0:
                ready.append(pr.after)
    if n != len(tasks):
        return None
    return {i: es[i] + dmin[i] for i in tasks}


def makespan_lower_bound(p: SchedProblem) -> Optional[int]:
    """max(longest release + min-lag path on shortest possible durations, max over resources of
    ceil(sum of each task's smallest possible energy / capacity)): valid for any feasible schedule. None if
    the precedence graph has a cycle."""
    ef = earliest_finishes(p)
    if ef is None:
        return None
    bad = impossible_modes(p)
    ok = {t.id: [m for k, m in enumerate(t.modes) if k not in bad.get(t.id, [])] or t.modes for t in p.tasks}
    lb = max(list(ef.values()) + [0])
    for r in p.resources:
        energy = sum(min(m.duration * m.demands.get(r.id, 0) for m in ms) for ms in ok.values())
        if energy and r.capacity > 0:
            lb = max(lb, -(-energy // r.capacity))
    return lb


def lower_bound(p: SchedProblem) -> Optional[int]:
    """A sound lower bound on the objective of any feasible schedule, derived without search (None if none):
    makespan as above; max_lateness: max over due tasks of (earliest finish - due) (0 if no task has a due: the
    objective is then identically 0); sum_finish: sum of weight * earliest finish (0 if no weights)."""
    if p.objective == "makespan":
        return makespan_lower_bound(p)
    ef = earliest_finishes(p)
    if p.objective == "max_lateness":
        due = [t for t in p.tasks if t.due is not None]
        if not due:
            return 0
        return None if ef is None else max(ef[t.id] - t.due for t in due)
    w = [t for t in p.tasks if t.weight > 0]
    if not w:
        return 0
    return None if ef is None else sum(t.weight * ef[t.id] for t in w)


# ----------------------------------------------------------------------------------------- serial SGS
def serial_sgs(p: SchedProblem) -> Optional[tuple[dict[str, int], dict[str, int]]]:
    """Serial schedule generation: tasks in precedence order by smallest latest-finish time (resource-free
    backward pass on minimum durations), each placed in the mode that finishes earliest at the earliest start
    meeting releases, min lags and every capacity. Max lags and deadlines are NOT enforced here (the result is
    checked before use). Returns (starts, modes) or None (precedence cycle / no possible mode)."""
    bad = impossible_modes(p)
    allowed = {t.id: [k for k in range(len(t.modes)) if k not in bad.get(t.id, [])] for t in p.tasks}
    if any(not v for v in allowed.values()):
        return None
    tasks = {t.id: t for t in p.tasks}
    idx = {t.id: i for i, t in enumerate(p.tasks)}
    preds: dict[str, list] = {i: [] for i in tasks}
    succs: dict[str, list] = {i: [] for i in tasks}
    for pr in p.precedences:
        preds[pr.after].append(pr)
        succs[pr.before].append(pr)
    indeg = {i: len(preds[i]) for i in tasks}
    order, ready = [], [i for i in tasks if indeg[i] == 0]
    while ready:
        i = ready.pop()
        order.append(i)
        for pr in succs[i]:
            indeg[pr.after] -= 1
            if indeg[pr.after] == 0:
                ready.append(pr.after)
    if len(order) != len(tasks):
        return None
    dmin = {i: min(tasks[i].modes[k].duration for k in allowed[i]) for i in tasks}
    es: dict[str, int] = {}
    for i in order:
        es[i] = max([max(0, tasks[i].release)] + [es[pr.before] + dmin[pr.before] + pr.min_lag for pr in preds[i]])
    hz = max([es[i] + dmin[i] for i in tasks] + [0])
    lf: dict[str, int] = {}
    for i in reversed(order):
        lf[i] = min([hz] + [lf[pr.after] - dmin[pr.after] - pr.min_lag for pr in succs[i]])
    cap = {r.id: r.capacity for r in p.resources}
    placed: list[tuple[int, int, dict[str, int]]] = []
    starts: dict[str, int] = {}
    modes: dict[str, int] = {}
    left = {i: len(preds[i]) for i in tasks}
    elig = [i for i in tasks if left[i] == 0]
    while elig:
        i = min(elig, key=lambda x: (lf[x], idx[x]))
        elig.remove(i)
        t0 = max([max(0, tasks[i].release)] + [starts[pr.before] + tasks[pr.before].modes[modes[pr.before]].duration
                                              + pr.min_lag for pr in preds[i]])
        best = None
        for k in allowed[i]:
            m = tasks[i].modes[k]
            s = _earliest_fit(placed, cap, t0, m.duration, {r: u for r, u in m.demands.items() if u > 0})
            if best is None or s + m.duration < best[0]:
                best = (s + m.duration, s, k)
        _, s, k = best
        m = tasks[i].modes[k]
        starts[i], modes[i] = s, k
        if m.duration > 0:
            placed.append((s, s + m.duration, {r: u for r, u in m.demands.items() if u > 0}))
        for pr in succs[i]:
            left[pr.after] -= 1
            if left[pr.after] == 0:
                elig.append(pr.after)
    return starts, modes


def _earliest_fit(placed, cap, t: int, d: int, need: dict[str, int]) -> int:
    if d == 0 or not need:
        return t
    while True:
        pts = [t] + sorted({s for s, _, _ in placed if t < s < t + d})
        nxt = None
        for x in pts:
            active = [(s, f, dem) for s, f, dem in placed if s <= x < f]
            if any(sum(dem.get(r, 0) for _, _, dem in active) + u > cap[r] for r, u in need.items()):
                nxt = min(f for _, f, _ in active)
                break
        if nxt is None:
            return t
        t = max(nxt, t + 1)


# ----------------------------------------------------------------------------------------- CP-SAT
def _sol(status: str, **kw) -> SchedSolution:
    return SchedSolution(status=status, solver=f"{NAME}/{ORTOOLS_VERSION}", **kw)


def solve(p: SchedProblem, budget_s: float = 10.0, workers: int = 8, seed: int = 0,
          warm_start: bool = True) -> SchedSolution:
    """warm_start=False is the cold variant ("cpsat-rcpsp-cold"): no SGS, so no hint, no horizon tightening and
    no fallback incumbent - CP-SAT alone."""
    t_start = time.perf_counter()
    why = unsupported_reasons(p)
    if why:
        return _sol("unsupported", unsupported=why)
    if cp_model is None:
        return _sol("unsupported", unsupported=["OR-Tools is not installed"])
    horizon = p.horizon if p.horizon is not None else derive_horizon(p)
    notes = [f"horizon {horizon} ({'given' if p.horizon is not None else 'derived: max release + sum of max mode durations + positive min lags + |negative max lags| + positive max lags'})"]
    has_max_lag = any(pr.max_lag is not None for pr in p.precedences)
    bad = impossible_modes(p)
    for t in p.tasks:
        if len(bad.get(t.id, [])) == len(t.modes):
            cap = {r.id: r.capacity for r in p.resources}
            m = t.modes[0]
            over = [f"{r}: {u} > capacity {cap.get(r, 0)}" for r, u in m.demands.items() if u > cap.get(r, 0)]
            return _sol("infeasible", horizon_used=horizon,
                        notes=notes + [f"{t.id}: every mode demands more than a capacity"
                                       + (f" ({'; '.join(over)})" if len(t.modes) == 1 else "")])
    allowed = {t.id: [k for k in range(len(t.modes)) if k not in bad.get(t.id, [])] for t in p.tasks}
    if not p.tasks:
        return _sol("optimal", starts={}, modes={}, objective=0, bound=0, horizon_used=horizon, notes=notes)

    sgs, sgs_ok, sgs_why = (serial_sgs(p) if warm_start else None), False, ""
    sgs_s = round(time.perf_counter() - t_start, 4)
    if sgs is not None:
        sgs_ok, sgs_why, _ = dispatch.check(p, SchedSolution(status="feasible", starts=sgs[0], modes=sgs[1]))
        sgs_ms = max(sgs[0][t.id] + t.modes[sgs[1][t.id]].duration for t in p.tasks)
        if sgs_ok and sgs_ms > horizon:
            sgs_ok, sgs_why = False, f"finishes at {sgs_ms} > horizon {horizon}"
        if sgs_ok and p.objective == "makespan" and sgs_ms < horizon:
            horizon = sgs_ms  # some optimal schedule finishes every task by the incumbent's makespan
            notes.append(f"horizon tightened to {horizon}, the makespan of the checked {WARM_START} schedule "
                         "(valid for the makespan objective)")

    m = cp_model.CpModel()
    S, E, P = {}, {}, {}
    per_res: dict[str, list[tuple[object, int]]] = {r.id: [] for r in p.resources}
    cap = {r.id: r.capacity for r in p.resources}
    for t in p.tasks:
        ks = allowed[t.id]
        dmin = min(t.modes[k].duration for k in ks)
        lb = max(0, t.release)
        ub_f = horizon if t.deadline is None else min(horizon, t.deadline)
        if lb + dmin > ub_f:
            lim = "deadline" if t.deadline is not None and t.deadline < horizon else "horizon"
            return _sol("infeasible", horizon_used=horizon,
                        notes=notes + [f"{t.id}: release {lb} + shortest duration {dmin} > {lim} {ub_f}"])
        s = m.NewIntVar(lb, ub_f - dmin, f"s_{t.id}")
        e = m.NewIntVar(lb + dmin, ub_f, f"e_{t.id}")
        S[t.id], E[t.id] = s, e
        if len(ks) == 1:
            k = ks[0]
            d = t.modes[k].duration
            m.Add(e == s + d)
            iv = m.NewFixedSizeIntervalVar(s, d, f"i_{t.id}")
            P[t.id] = k  # single mode: its index
            for r, u in t.modes[k].demands.items():
                if u > 0 and d > 0:
                    per_res[r].append((iv, u))
        else:
            lits = {}
            for k in ks:
                lit = m.NewBoolVar(f"p_{t.id}_{k}")
                lits[k] = lit
                d = t.modes[k].duration
                iv = m.NewOptionalFixedSizeIntervalVar(s, d, lit, f"i_{t.id}_{k}")
                for r, u in t.modes[k].demands.items():
                    if u > 0 and d > 0:
                        per_res[r].append((iv, u))
            m.AddExactlyOne(lits.values())
            m.Add(e == s + sum(t.modes[k].duration * lit for k, lit in lits.items()))
            P[t.id] = lits
    for r, items in per_res.items():
        if not items:
            continue
        m.AddCumulative([iv for iv, _ in items], [u for _, u in items], cap[r])
        big = [iv for iv, u in items if 2 * u > cap[r]]
        if len(big) > 1:
            m.AddNoOverlap(big)
    for pr in p.precedences:
        m.Add(S[pr.after] >= E[pr.before] + pr.min_lag)
        if pr.max_lag is not None:
            m.Add(S[pr.after] <= E[pr.before] + pr.max_lag)

    obj_var = None
    if p.objective == "makespan":
        obj_var = m.NewIntVar(0, horizon, "makespan")
        m.AddMaxEquality(obj_var, list(E.values()))
    elif p.objective == "max_lateness":
        due = [t for t in p.tasks if t.due is not None]
        if due:
            lo = min(max(0, t.release) - t.due for t in due)
            obj_var = m.NewIntVar(min(lo, 0) - 1, horizon - min(t.due for t in due), "max_lateness")
            m.AddMaxEquality(obj_var, [E[t.id] - t.due for t in due])
    else:
        w = [t for t in p.tasks if t.weight > 0]
        if w:
            obj_var = m.NewIntVar(0, horizon * sum(t.weight for t in w), "sum_finish")
            m.Add(obj_var == sum(t.weight * E[t.id] for t in w))
    if obj_var is not None:
        m.Minimize(obj_var)

    warm = None
    if sgs is not None:
        st, md = sgs
        for i, v in st.items():
            m.AddHint(S[i], v)
            if isinstance(P[i], dict):
                for k, lit in P[i].items():
                    m.AddHint(lit, 1 if k == md[i] else 0)
        warm = WARM_START

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(budget_s)
    solver.parameters.num_workers = int(workers)
    solver.parameters.random_seed = int(seed)
    cb = _FirstSolution(t_start)
    code = solver.Solve(m, cb)
    notes.append(f"CP-SAT {solver.StatusName(code)}: wall {solver.wall_time:.3f}s, "
                 f"deterministic time {solver.deterministic_time:.3f}")

    simple = lower_bound(p)

    def bound(cpsat_has_bound: bool) -> Optional[int]:
        """CP-SAT's best bound only after a solve that produced a solution (FEASIBLE: the bound is then proved;
        after UNKNOWN the field is an unset default, e.g. 0, and is ignored), combined with the sound
        search-free bound. Never a default."""
        out = None
        if cpsat_has_bound and obj_var is not None:
            b = solver.BestObjectiveBound()
            if b is not None and not math.isinf(b) and not math.isnan(b):
                out = int(math.ceil(b - 1e-6))
        if simple is not None:
            out = simple if out is None else max(out, simple)
        return out

    def extract() -> tuple[dict[str, int], dict[str, int]]:
        st = {t.id: solver.Value(S[t.id]) for t in p.tasks}
        md = {}
        for t in p.tasks:
            if not isinstance(P[t.id], dict):
                md[t.id] = P[t.id]
            else:
                md[t.id] = next(k for k, lit in P[t.id].items() if solver.Value(lit))
        return st, md

    common = dict(horizon_used=horizon, warm_start=warm, deterministic_time=round(solver.deterministic_time, 4),
                  first_solution_s=cb.first_s)
    if code == cp_model.OPTIMAL:
        st, md = extract()
        obj = int(round(solver.ObjectiveValue())) if obj_var is not None else 0
        return _sol("optimal", starts=st, modes=md, objective=obj, bound=obj, notes=notes, **common)
    if code == cp_model.FEASIBLE:
        st, md = extract()
        obj = int(round(solver.ObjectiveValue())) if obj_var is not None else 0
        return _sol("feasible", starts=st, modes=md, objective=obj, bound=bound(True),
                    notes=notes + [f"time limit {budget_s}s reached: best schedule found, optimality not proved"],
                    **common)
    if code == cp_model.INFEASIBLE:
        scope = (" within the derived horizon (it meets the contract's proven bound, max lags included)"
                 if has_max_lag and p.horizon is None else
                 " within the given horizon" if p.horizon is not None else "")
        return _sol("infeasible", notes=notes + [f"CP-SAT proved that no schedule meets every constraint{scope}"],
                    **common)
    if code == cp_model.MODEL_INVALID:
        return _sol("error", notes=notes + [f"CP-SAT model invalid: {m.Validate()}"], **common)
    # UNKNOWN: no solution and no proof within the budget
    if sgs is not None:
        st, md = sgs
        ok, detail, obj = dispatch.check(p, SchedSolution(status="feasible", starts=st, modes=md))
        if ok and sgs_ok:
            return _sol("feasible", starts=st, modes=md, objective=obj, bound=bound(False),
                        notes=notes + [f"CP-SAT found no schedule within {budget_s}s; returning the {WARM_START} "
                                       "warm-start schedule (checked), optimality not proved"],
                        **{**common, "first_solution_s": sgs_s, "fallback": WARM_START})
        notes.append(f"{WARM_START} schedule violates a constraint ({detail if not ok else sgs_why}); not returned")
    return _sol("unknown", bound=bound(False), notes=notes + [f"no schedule found and no proof within {budget_s}s"],
                **common)


class _FirstSolution(cp_model.CpSolverSolutionCallback if cp_model is not None else object):
    """Records the wall time (from the start of solve) of CP-SAT's first incumbent."""

    def __init__(self, t0: float):
        super().__init__()
        self.t0, self.first_s = t0, None

    def on_solution_callback(self) -> None:
        if self.first_s is None:
            self.first_s = round(time.perf_counter() - self.t0, 4)


def _registered(p, budget_s, workers, seed, warm_start):
    return solve(p, budget_s, workers, seed, warm_start)


def _registered_cold(p, budget_s, workers, seed, warm_start):
    sol = solve(p, budget_s, workers, seed, False)
    sol.solver = f"{NAME_COLD}/{ORTOOLS_VERSION}"
    return sol


if cp_model is not None:
    dispatch.register(NAME, _registered)
    dispatch.register(NAME_COLD, _registered_cold)
