"""CP-SAT job-shop solver (wOPT-A, OPT wave). Registered as "cpsat-jobshop" and "cpsat-jobshop-cold".

Scope: problems with job-shop structure (`dispatch.is_jobshop`): single mode, every task holds exactly one
capacity-1 resource with 1 unit. Anything else -> status "unsupported" with reasons (never coerced).

CP-SAT model:
- one fixed-size interval per task; start in [head, H - tail] (heads/tails = longest precedence paths with
  releases: valid domain reductions, since every finish is <= H);
- precedences start(after) >= finish(before) + min_lag (and <= finish + max_lag if present);
- release (start >= release), hard deadline (finish <= deadline);
- AddNoOverlap per machine;
- objective: makespan (default), max_lateness over tasks with `due`, or weighted sum_finish.

"cpsat-jobshop" (hybrid):
1. Giffler-Thompson rule portfolio (heuristics.run_rules) -> incumbent.
2. Horizon H: SchedProblem.horizon if given; for makespan, min(that, incumbent makespan) (an optimal schedule
   is never longer than a feasible one); else the contract's safe bound (model.py, OPT-7: max release + sum of max
   mode durations + positive min lags + |negative max lags|; positive max lags are added too)
   (every regular objective has a left-justified optimum within it). Recorded in horizon_used.
3. If the tabu search applies (job chains, makespan, no deadlines / horizon): CP-SAT runs in a background thread
   (max(1, workers - 1) workers; CP-SAT releases the GIL) while the N5 tabu search (heuristics.tabu_search)
   improves the incumbent in this thread. Phase A: CP-SAT for 40% of the remaining budget, hinted with the GT
   schedule; if not proved optimal, phase B: CP-SAT again with H = best incumbent so far (CP-SAT A or tabu) and
   that schedule as hint, until the budget ends. The tabu search stops when CP-SAT finishes.
   Otherwise: one CP-SAT run with all workers, hinted with the GT schedule.
4. Result = best schedule found (CP-SAT or tabu); bound = max(CP-SAT bounds, simple lower bound). A proved
   CP-SAT optimum is always the returned schedule (deterministic for 1 worker + fixed seed when proved).
warm_start=True means AddHint only (warm_start records the hint's name); with warm_start=False no hint is
given, but the heuristic incumbent still sets the horizon and serves as fallback.

"cpsat-jobshop-cold": pure CP-SAT, no heuristic for anything: horizon = problem horizon or the safe bound, no
hint, no tabu search, no fallback incumbent (fallback=None); UNKNOWN -> "unknown".

Status: OPTIMAL -> "optimal"; FEASIBLE -> "feasible" with bound = max(ceil(BestObjectiveBound), simple LB) (and
"optimal" if that bound meets the objective); INFEASIBLE -> "infeasible"; UNKNOWN -> heuristic incumbent as
"feasible" with fallback=<heuristic name> (bound = CP-SAT bound or the simple LB), or "unknown" without one.
Best-known solutions are never inputs.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Optional

import ortools
from ortools.sat.python import cp_model

from cpath.engine.opt import dispatch
from cpath.engine.opt import heuristics as H
from cpath.engine.opt.model import SchedProblem, SchedSolution

NAME = "cpsat-jobshop"
COLD = "cpsat-jobshop-cold"
SOLVER = f"{NAME}/{ortools.__version__}"
SOLVER_COLD = f"{COLD}/{ortools.__version__}"
PHASE_A_SHARE = 0.4
MIN_CPSAT_S = 0.02


def jobshop_reasons(p: SchedProblem) -> list[str]:
    """Why `p` is not job-shop structured (empty when dispatch.is_jobshop(p))."""
    caps = {r.id: r.capacity for r in p.resources}
    out: list[str] = []
    for t in p.tasks:
        if len(t.modes) != 1:
            out.append(f"{t.id}: {len(t.modes)} modes (job shop needs exactly 1)")
            continue
        d = {r: u for r, u in t.modes[0].demands.items() if u}
        if len(d) != 1:
            out.append(f"{t.id}: demands {len(d)} resources (job shop needs exactly 1 machine)")
            continue
        (r, u), = d.items()
        if u != 1 or caps.get(r) != 1:
            out.append(f"{t.id}: demand {u} on {r} with capacity {caps.get(r)} (job shop needs 1 unit of a "
                       "capacity-1 machine)")
    for pr in p.precedences:
        if pr.min_lag != 0 or pr.max_lag is not None:
            out.append(f"precedence {pr.before}->{pr.after} has lags (min {pr.min_lag}, max {pr.max_lag})")
    if not out and not dispatch.is_jobshop(p):
        out.append("dispatch.is_jobshop is false")
    return out[:20]


def _safe_horizon(p: SchedProblem) -> int:
    """Contract bound (model.py, OPT-7): max release + sum of max mode durations + sum of positive min lags +
    sum of |negative max lags|; positive max lags are added too (harmless: a larger horizon is still valid)."""
    return (max([0] + [t.release for t in p.tasks]) + sum(max(m.duration for m in t.modes) for t in p.tasks)
            + sum(max(0, pr.min_lag) for pr in p.precedences)
            + sum(abs(pr.max_lag) for pr in p.precedences if pr.max_lag is not None))


@dataclass
class _Run:
    """Outcome of one CP-SAT call."""
    phase: str
    status: str  # CP-SAT status name
    starts: Optional[list[int]]
    objective: Optional[int]
    bound: Optional[int]
    wall: float
    dtime: float
    first_s: Optional[float]  # seconds from the start of solve() to this run's first solution
    note: str


class _FirstSolution(cp_model.CpSolverSolutionCallback):
    def __init__(self, t0: float):
        super().__init__()
        self.t0, self.first = t0, None

    def on_solution_callback(self) -> None:
        if self.first is None:
            self.first = time.perf_counter() - self.t0


def _cpsat(p: SchedProblem, ins: H.Inst, hz: int, hint: Optional[list[int]], time_limit: float, workers: int,
           seed: int, t0: float, phase: str) -> _Run:
    n = ins.n
    head, tail = H.heads(ins), H.tails(ins)
    ub = [min(hz, ins.deadline[i] if ins.deadline[i] is not None else hz) - ins.dur[i] for i in range(n)]
    ub = [min(ub[i], hz - tail[i]) for i in range(n)]
    empty = [ins.ids[i] for i in range(n) if ub[i] < head[i]]
    if empty:  # proof by valid bounds: earliest start > latest start
        return _Run(phase, "INFEASIBLE", None, None, None, 0.0, 0.0, None,
                    f"tasks {empty[:5]} cannot fit between their earliest start (releases + precedences) and "
                    f"latest start (deadline / horizon {hz})")
    m = cp_model.CpModel()
    start = [m.NewIntVar(head[i], ub[i], f"s{i}") for i in range(n)]
    ends = [start[i] + ins.dur[i] for i in range(n)]
    by_machine: dict[str, list] = {}
    for i in range(n):
        by_machine.setdefault(ins.machine[i], []).append(m.NewFixedSizeIntervalVar(start[i], ins.dur[i], f"iv{i}"))
    for ivs in by_machine.values():
        if len(ivs) > 1:
            m.AddNoOverlap(ivs)
    idx = {tid: i for i, tid in enumerate(ins.ids)}
    for pr in p.precedences:
        a, b = idx[pr.before], idx[pr.after]
        m.Add(start[b] >= start[a] + ins.dur[a] + pr.min_lag)
        if pr.max_lag is not None:
            m.Add(start[b] <= start[a] + ins.dur[a] + pr.max_lag)
    for i in range(n):  # release / deadline also stated explicitly (not only through the domains)
        m.Add(start[i] >= ins.release[i])
        if ins.deadline[i] is not None:
            m.Add(ends[i] <= ins.deadline[i])
    lb = H.lower_bound(ins)
    obj_var, has_obj = None, True
    if p.objective == "makespan":
        obj_var = m.NewIntVar(min(lb, hz), hz, "makespan")
        neg = any(lag < 0 for s in ins.succs for _, lag in s)
        for i in range(n):
            if neg or not ins.succs[i]:
                m.Add(obj_var >= ends[i])
        m.Minimize(obj_var)
    elif p.objective == "max_lateness":
        dues = [i for i in range(n) if ins.due[i] is not None]
        if dues:
            lo = min(lb, min(head[i] + ins.dur[i] - ins.due[i] for i in dues))
            obj_var = m.NewIntVar(lo, hz - min(ins.due[i] for i in dues), "max_lateness")
            for i in dues:
                m.Add(obj_var >= ends[i] - ins.due[i])
            m.Minimize(obj_var)
        else:
            has_obj = False
    else:
        ws = [i for i in range(n) if ins.weight[i] > 0]
        if ws:
            m.Minimize(sum(ins.weight[i] * ends[i] for i in ws))
        else:
            has_obj = False
    if hint is not None and all(head[i] <= hint[i] <= ub[i] for i in range(n)):
        for i in range(n):
            m.AddHint(start[i], hint[i])
        if obj_var is not None:
            m.AddHint(obj_var, H.objective_of(ins, hint))
    else:
        hint = None
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(MIN_CPSAT_S, time_limit)
    solver.parameters.num_workers = max(1, int(workers))
    solver.parameters.random_seed = int(seed)
    solver.parameters.log_search_progress = False
    cb = _FirstSolution(t0)
    st = solver.Solve(m, cb)
    name = solver.StatusName(st)
    starts = obj = bound = None
    if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        starts = [solver.Value(start[i]) for i in range(n)]
        obj = H.objective_of(ins, starts)
    if not has_obj:
        bound = 0
    elif st == cp_model.OPTIMAL:
        bound = obj
    else:
        b = solver.BestObjectiveBound()
        if math.isfinite(b) and abs(b) < 1e15:
            bound = math.ceil(b - 1e-9)
    note = (f"CP-SAT {phase}: {name}, objective {obj}, bound {bound}, horizon {hz}, hint {'yes' if hint else 'no'}"
            f", {solver.WallTime():.3f}s wall, {solver.ResponseProto().deterministic_time:.3f} deterministic, "
            f"{solver.NumConflicts()} conflicts, {solver.NumBranches()} branches")
    if st == cp_model.MODEL_INVALID:
        note += f"; model invalid: {m.Validate()}"
    return _Run(phase, name, starts, obj, bound, solver.WallTime(), solver.ResponseProto().deterministic_time, cb.first, note)


def solve(p: SchedProblem, budget_s: float = 10.0, workers: int = 8, seed: int = 0,
          warm_start: bool = True, cold: bool = False) -> SchedSolution:
    t0 = time.perf_counter()
    deadline = t0 + budget_s
    label = SOLVER_COLD if cold else SOLVER
    reasons = jobshop_reasons(p)
    if reasons:
        return SchedSolution(status="unsupported", solver=label, unsupported=reasons)
    try:
        ins = H.prepare(p)
    except H.Unsupported as exc:
        return SchedSolution(status="unsupported", solver=label, unsupported=exc.reasons)
    except H.ProvedInfeasible as exc:
        return SchedSolution(status="infeasible", solver=label, notes=[f"proved: {exc}"])
    if ins.n == 0:
        return SchedSolution(status="optimal", solver=label, objective=0, bound=0, horizon_used=0,
                             notes=["no tasks"])
    notes: list[str] = []
    lb = H.lower_bound(ins)

    # 1. heuristic incumbent (not in cold mode)
    inc: Optional[H.Cand] = None
    if not cold:
        cands = H.run_rules(ins)
        inc = cands[0] if cands[0].meets_deadlines else None
        notes.append(f"heuristic: {cands[0].name} objective {cands[0].objective}"
                     + ("" if inc else " (misses a deadline/horizon: not an incumbent)")
                     + f" ({time.perf_counter() - t0:.3f}s)")

    # 2. horizon
    hz, src = _safe_horizon(p), "safe bound (max release + sum of durations + lags, model.py OPT-7)"
    if p.horizon is not None:
        hz, src = p.horizon, "problem horizon"
    if p.objective == "makespan" and inc is not None and inc.objective < hz:
        hz, src = inc.objective, f"heuristic incumbent makespan ({inc.name})"
    notes.append(f"horizon {hz} from {src}")
    hint = inc.starts if (warm_start and inc is not None) else None

    # 3. search
    runs: list[_Run] = []
    ts_best: dict = {}
    hybrid = inc is not None and H.tabu_applicable(ins)
    if cold or not hybrid:
        if not cold and inc is not None and deadline - time.perf_counter() < MIN_CPSAT_S:
            notes.append("budget spent by the heuristic; CP-SAT not run")
        else:
            runs.append(_cpsat(p, ins, hz, hint, deadline - time.perf_counter(), workers, seed, t0, "single"))
    else:
        ts_best.update(starts=list(inc.starts), objective=inc.objective, iters=0)
        lock = threading.Lock()
        done = threading.Event()
        errors: list[BaseException] = []
        w_cp = max(1, int(workers) - 1)

        def on_improve(starts: list[int], c: int) -> None:
            with lock:
                if c < ts_best["objective"]:
                    ts_best.update(starts=starts, objective=c)

        def controller() -> None:
            try:
                left = deadline - time.perf_counter()
                if left < MIN_CPSAT_S:
                    return
                a = _cpsat(p, ins, hz, hint, PHASE_A_SHARE * left, w_cp, seed, t0, "phase A")
                runs.append(a)
                if a.status not in ("FEASIBLE", "UNKNOWN"):
                    return
                with lock:
                    best = (ts_best["objective"], list(ts_best["starts"]))
                if a.objective is not None and a.objective < best[0]:
                    best = (a.objective, a.starts)
                left = deadline - time.perf_counter()
                if left >= MIN_CPSAT_S:
                    runs.append(_cpsat(p, ins, min(hz, best[0]), best[1] if warm_start else None, left, w_cp,
                                       seed + 1, t0, "phase B"))
            except BaseException as exc:  # noqa: BLE001 - re-raised in the calling thread
                errors.append(exc)
            finally:
                done.set()

        th = threading.Thread(target=controller, name="cpsat-jobshop", daemon=True)
        th.start()
        _, _, iters = H.tabu_search(ins, inc.starts, max(0.0, deadline - time.perf_counter()), seed=seed,
                                    stop=done.is_set, on_improve=on_improve)
        th.join()
        if errors:
            raise errors[0]
        ts_best["iters"] = iters
        notes.append(f"tabu search (N5): best {ts_best['objective']} after {iters} iterations")
    notes.extend(r.note for r in runs)

    # 4. assemble
    dtime = round(sum(r.dtime for r in runs), 6) if runs else None
    firsts = [r.first_s for r in runs if r.first_s is not None]
    common = dict(solver=label, horizon_used=hz, deterministic_time=dtime,
                  first_solution_s=round(min(firsts), 4) if firsts else None,
                  warm_start=(inc.name if hint is not None and runs else None))
    for r in runs:
        if r.status == "OPTIMAL":
            return SchedSolution(status="optimal", starts={ins.ids[i]: s for i, s in enumerate(r.starts)},
                                 objective=r.objective, bound=r.objective, notes=notes, **common)
    for r in runs:
        if r.status == "INFEASIBLE":
            notes.append("proved infeasible" + (f" within the problem horizon {p.horizon}"
                                                if p.horizon is not None else ""))
            return SchedSolution(status="infeasible", notes=notes, **common)
        if r.status == "MODEL_INVALID":
            return SchedSolution(status="error", notes=notes, **common)
    pool: list[tuple[int, int, list[int], str]] = []  # (objective, preference, starts, source)
    for k, r in enumerate(reversed(runs)):
        if r.starts is not None:
            pool.append((r.objective, k, r.starts, f"CP-SAT {r.phase}"))
    if ts_best:
        pool.append((ts_best["objective"], 10, ts_best["starts"], "tabu search"))
    if inc is not None:
        pool.append((inc.objective, 11, list(inc.starts), inc.name))
    if not pool:
        return SchedSolution(status="unknown", notes=notes + ["no incumbent and no proof within the budget"],
                             **common)
    obj, _, starts, source = min(pool, key=lambda x: x[:2])
    bounds = [r.bound for r in runs if r.bound is not None]
    bound = max(bounds + [lb])
    fallback = None
    if not any(r.starts is not None for r in runs):
        fallback = "tabu-search" if source == "tabu search" else inc.name
        notes.append(f"CP-SAT returned no schedule; returning the heuristic incumbent ({source})")
    notes.append(f"returned schedule from {source}")
    status = "feasible"
    if bound is not None and obj <= bound:
        status = "optimal"
        notes.append("objective meets the proven lower bound")
    return SchedSolution(status=status, starts={ins.ids[i]: s for i, s in enumerate(starts)}, objective=obj,
                         bound=bound, fallback=fallback, notes=notes, **common)


def solve_cold(p: SchedProblem, budget_s: float = 10.0, workers: int = 8, seed: int = 0,
               warm_start: bool = True) -> SchedSolution:
    """Pure CP-SAT: no heuristic horizon, hint, tabu search or fallback (warm_start is ignored: nothing to hint)."""
    return solve(p, budget_s, workers, seed, warm_start=False, cold=True)


dispatch.register(NAME, solve)
dispatch.register(COLD, solve_cold)
