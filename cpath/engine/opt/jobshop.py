"""CP-SAT job-shop solver (wOPT-A, OPT wave). Registered as "cpsat-jobshop".

Scope: problems with job-shop structure (`dispatch.is_jobshop`): single mode, every task holds exactly one
capacity-1 resource with 1 unit. Anything else -> status "unsupported" with reasons (never coerced).

Model (OR-Tools CP-SAT):
- one fixed-size interval per task; start in [head, H - tail] (heads/tails = longest precedence paths with
  releases: valid domain reductions, since every finish is <= H);
- precedences start(after) >= finish(before) + min_lag (and <= finish + max_lag if present);
- release (start >= release), hard deadline (finish <= deadline);
- AddNoOverlap per machine;
- objective: makespan (default), max_lateness over tasks with `due`, or weighted sum_finish.

Horizon H: SchedProblem.horizon if given; else, for makespan, the best heuristic makespan (an optimal schedule
is never longer than a feasible one); else the safe bound max(release) + sum(durations) + sum(positive lags)
(every regular objective has a left-justified optimum within it). Recorded in horizon_used.

Warm start (warm_start=True): AddHint from the best Giffler-Thompson schedule (heuristics.run_rules), recorded
in SchedSolution.warm_start. The heuristic incumbent is also kept as a fallback: if CP-SAT returns nothing
(UNKNOWN), or a worse schedule, the heuristic schedule is returned as "feasible" with the proven bound.

Status: OPTIMAL -> "optimal"; FEASIBLE -> "feasible" with bound = max(ceil(BestObjectiveBound), simple LB)
(and "optimal" if that bound meets the objective); INFEASIBLE -> "infeasible"; UNKNOWN -> heuristic incumbent
as "feasible" (bound = CP-SAT bound or the simple LB), or "unknown" if there is none.
Best-known solutions are never inputs.
"""
from __future__ import annotations

import math
import time

import ortools
from ortools.sat.python import cp_model

from cpath.engine.opt import dispatch
from cpath.engine.opt import heuristics as H
from cpath.engine.opt.model import SchedProblem, SchedSolution

NAME = "cpsat-jobshop"
SOLVER = f"{NAME}/{ortools.__version__}"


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


def _safe_horizon(p: SchedProblem, ins: H.Inst) -> int:
    lags = sum(max(0, pr.min_lag) + max(0, pr.max_lag or 0) for pr in p.precedences)
    return max([0] + ins.release) + sum(ins.dur) + lags


def solve(p: SchedProblem, budget_s: float = 10.0, workers: int = 8, seed: int = 0,
          warm_start: bool = True) -> SchedSolution:
    t0 = time.perf_counter()
    reasons = jobshop_reasons(p)
    if reasons:
        return SchedSolution(status="unsupported", solver=SOLVER, unsupported=reasons)
    try:
        ins = H.prepare(p)
    except H.Unsupported as exc:
        return SchedSolution(status="unsupported", solver=SOLVER, unsupported=exc.reasons)
    except H.ProvedInfeasible as exc:
        return SchedSolution(status="infeasible", solver=SOLVER, notes=[f"proved: {exc}"])
    notes: list[str] = []
    n = ins.n
    if n == 0:
        return SchedSolution(status="optimal", solver=SOLVER, objective=0, bound=0, horizon_used=0,
                             notes=["no tasks"])

    # 1. heuristic incumbent (hint + fallback)
    cands = H.run_rules(ins)
    inc = cands[0] if cands and cands[0].meets_deadlines else None
    notes.append(f"heuristic: {cands[0].name} objective {cands[0].objective}"
                 + ("" if inc else " (misses a deadline/horizon: not an incumbent)")
                 + f" ({time.perf_counter() - t0:.3f}s)")
    lb = H.lower_bound(ins)

    # 2. horizon
    hz = _safe_horizon(p, ins)
    src = "safe bound max(release)+sum(durations)+lags"
    if p.horizon is not None:
        hz, src = p.horizon, "problem horizon"
    if p.objective == "makespan" and inc is not None and inc.objective < hz:
        hz, src = inc.objective, f"heuristic incumbent makespan ({inc.name})"
    notes.append(f"horizon {hz} from {src}")
    head, tail = H.heads(ins), H.tails(ins)
    ub = [min(hz, ins.deadline[i] if ins.deadline[i] is not None else hz) - ins.dur[i] for i in range(n)]
    ub = [min(ub[i], hz - tail[i]) for i in range(n)]
    empty = [ins.ids[i] for i in range(n) if ub[i] < head[i]]
    if empty:
        why = (f"tasks {empty[:5]} cannot fit between their earliest start (releases + precedences) and their "
               f"latest start (deadline / horizon {hz})")
        return SchedSolution(status="infeasible", solver=SOLVER, horizon_used=hz, notes=notes + [why])

    # 3. CP-SAT model
    m = cp_model.CpModel()
    start = [m.NewIntVar(head[i], ub[i], f"s{i}") for i in range(n)]
    ends = [start[i] + ins.dur[i] for i in range(n)]
    by_machine: dict[str, list] = {}
    for i in range(n):
        iv = m.NewFixedSizeIntervalVar(start[i], ins.dur[i], f"iv{i}")
        by_machine.setdefault(ins.machine[i], []).append(iv)
    for ivs in by_machine.values():
        if len(ivs) > 1:
            m.AddNoOverlap(ivs)
    idx = {tid: i for i, tid in enumerate(ins.ids)}
    for pr in p.precedences:
        a, b = idx[pr.before], idx[pr.after]
        m.Add(start[b] >= start[a] + ins.dur[a] + pr.min_lag)
        if pr.max_lag is not None:
            m.Add(start[b] <= start[a] + ins.dur[a] + pr.max_lag)
    for i in range(n):  # release / deadline also enforced explicitly (not only via domains)
        m.Add(start[i] >= ins.release[i])
        if ins.deadline[i] is not None:
            m.Add(ends[i] <= ins.deadline[i])
    obj_var = None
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
            notes.append("max_lateness with no due dates: objective is identically 0")
    else:
        ws = [i for i in range(n) if ins.weight[i] > 0]
        if ws:
            m.Minimize(sum(ins.weight[i] * ends[i] for i in ws))
        else:
            notes.append("sum_finish with no positive weights: objective is identically 0")
    hinted = None
    if warm_start and inc is not None and all(head[i] <= inc.starts[i] <= ub[i] for i in range(n)):
        for i in range(n):
            m.AddHint(start[i], inc.starts[i])
        if obj_var is not None:
            m.AddHint(obj_var, inc.objective)
        hinted = inc.name

    # 4. solve
    solver = cp_model.CpSolver()
    remaining = budget_s - (time.perf_counter() - t0)
    solver.parameters.max_time_in_seconds = max(0.01, remaining)
    solver.parameters.num_workers = max(1, int(workers))
    solver.parameters.random_seed = int(seed)
    solver.parameters.log_search_progress = False
    st = solver.Solve(m)
    name = solver.StatusName(st)
    notes.append(f"CP-SAT {name} after {solver.WallTime():.3f}s wall, {solver.NumConflicts()} conflicts, "
                 f"{solver.NumBranches()} branches")

    def mk(status: str, starts: list[int], obj: int, bound) -> SchedSolution:
        if bound is not None and status == "feasible" and obj <= bound:
            status = "optimal"
            notes.append("objective meets the proven lower bound")
        return SchedSolution(status=status, solver=SOLVER, starts={ins.ids[i]: s for i, s in enumerate(starts)},
                             objective=obj, bound=bound, warm_start=hinted, horizon_used=hz, notes=notes)

    def cp_bound() -> int | None:
        b = solver.BestObjectiveBound()
        if obj_var is None and p.objective != "sum_finish":
            return 0
        if not math.isfinite(b) or abs(b) > 1e15:
            return None
        return math.ceil(b - 1e-9)

    if st == cp_model.OPTIMAL:
        starts = [solver.Value(start[i]) for i in range(n)]
        obj = H.objective_of(ins, starts)
        return mk("optimal", starts, obj, obj)
    if st == cp_model.FEASIBLE:
        starts = [solver.Value(start[i]) for i in range(n)]
        obj = H.objective_of(ins, starts)
        if inc is not None and inc.objective < obj:
            notes.append(f"CP-SAT incumbent {obj} worse than heuristic {inc.objective}; returning heuristic")
            starts, obj = list(inc.starts), inc.objective
        b = cp_bound()
        bound = lb if b is None else max(b, lb)
        return mk("feasible", starts, obj, bound)
    if st == cp_model.INFEASIBLE:
        notes.append("proved infeasible" + (f" within the problem horizon {p.horizon}" if p.horizon is not None
                                            else ""))
        return SchedSolution(status="infeasible", solver=SOLVER, horizon_used=hz, warm_start=hinted, notes=notes)
    if st == cp_model.MODEL_INVALID:
        return SchedSolution(status="error", solver=SOLVER, horizon_used=hz,
                             notes=notes + [f"model invalid: {m.Validate()}"])
    # UNKNOWN: no CP-SAT solution, no proof
    if inc is not None:
        b = cp_bound()
        bound = lb if b is None else max(b, lb)
        notes.append("CP-SAT found no solution within the budget; returning the heuristic incumbent")
        return mk("feasible", list(inc.starts), inc.objective, bound)
    return SchedSolution(status="unknown", solver=SOLVER, horizon_used=hz, warm_start=hinted,
                         notes=notes + ["no incumbent and no proof within the budget"])


dispatch.register(NAME, solve)
