"""Solver dispatcher (H1 contract, OPT wave). Workers A and B register solvers; only H1 edits this file.

solve(problem, budget_s=10.0, engine="auto", workers=8, seed=0, warm_start=True) -> SchedSolution
check(problem, solution) -> (ok: bool, detail: str, objective: int | None)

engine:
- "auto": jobshop structure (single mode, every demand is 1 unit of a capacity-1 resource, no lags beyond
  chain order) -> "cpsat-jobshop"; otherwise "cpsat-rcpsp". Falls back to "heuristic" only if OR-Tools is
  missing, and says so in notes.
- any registered name: that solver.

Solvers register with `register(name, fn)`, fn(problem, budget_s, workers, seed, warm_start) -> SchedSolution.
The dispatcher stamps time_s/budget_s/workers/seed/engine_version and runs `check` on every incumbent: a
schedule that fails the check is never returned as feasible (status "error" + detail).
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from cpath.engine.opt.model import SchedProblem, SchedSolution

ENGINE_VERSION = "opt-1.0"
_SOLVERS: dict[str, Callable[..., SchedSolution]] = {}


def register(name: str, fn: Callable[..., SchedSolution]) -> None:
    _SOLVERS[name] = fn


def solvers() -> list[str]:
    _load()
    return sorted(_SOLVERS)


def _load() -> None:
    """Import solver modules so they register (each is optional until its worker lands)."""
    for mod in ("cpath.engine.opt.jobshop", "cpath.engine.opt.rcpsp", "cpath.engine.opt.heuristics"):
        try:
            __import__(mod)
        except ImportError:
            pass


def is_jobshop(p: SchedProblem) -> bool:
    caps = {r.id: r.capacity for r in p.resources}
    for t in p.tasks:
        if len(t.modes) != 1:
            return False
        d = {r: u for r, u in t.modes[0].demands.items() if u}
        if len(d) != 1:
            return False
        (r, u), = d.items()
        if u != 1 or caps.get(r) != 1:
            return False
    return all(pr.min_lag == 0 and pr.max_lag is None for pr in p.precedences)


def check(p: SchedProblem, sol: SchedSolution) -> tuple[bool, str, Optional[int]]:
    """Production feasibility check of a complete schedule: every task started once in a valid mode, release,
    hard deadline, min/max lags, cumulative capacities (event sweep). Returns (ok, detail, objective)."""
    if set(sol.starts) != {t.id for t in p.tasks}:
        missing = {t.id for t in p.tasks} - set(sol.starts)
        return False, f"tasks without a start: {sorted(missing)[:5]}", None
    fin: dict[str, int] = {}
    use: list[tuple[int, int, dict[str, int]]] = []
    for t in p.tasks:
        m = sol.modes.get(t.id, 0)
        if not 0 <= m < len(t.modes):
            return False, f"{t.id}: mode {m} does not exist", None
        if p.horizon is not None and sol.starts[t.id] + t.modes[m].duration > p.horizon:  # OPT-1 (wOPT-D)
            return False, f"{t.id}: finish {sol.starts[t.id] + t.modes[m].duration} after horizon {p.horizon}", None
        if not 0 <= m < len(t.modes):
            return False, f"{t.id}: mode {m} does not exist", None
        s = sol.starts[t.id]
        if s < t.release or s < 0:
            return False, f"{t.id}: start {s} before release {t.release}", None
        f = s + t.modes[m].duration
        if t.deadline is not None and f > t.deadline:
            return False, f"{t.id}: finish {f} after deadline {t.deadline}", None
        fin[t.id] = f
        use.append((s, f, t.modes[m].demands))
    for pr in p.precedences:
        gap = sol.starts[pr.after] - fin[pr.before]
        if gap < pr.min_lag:
            return False, f"{pr.before}->{pr.after}: lag {gap} < {pr.min_lag}", None
        if pr.max_lag is not None and gap > pr.max_lag:
            return False, f"{pr.before}->{pr.after}: lag {gap} > max {pr.max_lag}", None
    caps = {r.id: r.capacity for r in p.resources}
    events = sorted({x for s, f, _ in use for x in (s, f)})
    for x in events:
        load: dict[str, int] = {}
        for s, f, dem in use:
            if s <= x < f:
                for r, u in dem.items():
                    if u:  # OPT-2 (wOPT-D): holding 0 units holds nothing
                        load[r] = load.get(r, 0) + u
        for r, u in load.items():
            if r not in caps:
                return False, f"demand on undeclared resource {r}", None
            if u > caps[r]:
                return False, f"resource {r} at t={x}: load {u} > capacity {caps[r]}", None
    if p.objective == "makespan":
        obj = max(fin.values(), default=0)
    elif p.objective == "max_lateness":
        lates = [fin[t.id] - t.due for t in p.tasks if t.due is not None]
        obj = max(lates) if lates else 0
    else:
        obj = sum(t.weight * fin[t.id] for t in p.tasks if t.weight > 0)
    return True, "ok", obj


def solve(problem: SchedProblem, budget_s: float = 10.0, engine: str = "auto", workers: int = 8, seed: int = 0,
          warm_start: bool = True) -> SchedSolution:
    _load()
    name = engine
    notes: list[str] = []
    if engine == "auto":
        name = "cpsat-jobshop" if is_jobshop(problem) else "cpsat-rcpsp"
        if name not in _SOLVERS:
            alt = "cpsat-rcpsp" if "cpsat-rcpsp" in _SOLVERS else "heuristic"
            notes.append(f"{name} not available; using {alt}")
            name = alt
    if name not in _SOLVERS:
        return SchedSolution(status="unsupported", unsupported=[f"no solver registered as {name!r}"],
                             solver=name, engine_version=ENGINE_VERSION, notes=notes)
    t0 = time.perf_counter()
    try:
        sol = _SOLVERS[name](problem, budget_s, workers, seed, warm_start)
    except Exception as exc:  # noqa: BLE001 - a solver crash is an error result, never a silent pass
        sol = SchedSolution(status="error", solver=name, notes=[f"{type(exc).__name__}: {exc}"])
    sol.time_s = round(time.perf_counter() - t0, 3)
    sol.budget_s, sol.workers, sol.seed = budget_s, workers, seed
    sol.engine_version = ENGINE_VERSION
    sol.notes = notes + sol.notes
    if sol.status in ("optimal", "feasible"):
        ok, detail, obj = check(problem, sol)
        sol.checked, sol.check_detail = ok, detail
        if not ok:
            sol.notes.append(f"incumbent failed the production check: {detail}")
            sol.status = "error"
        elif sol.objective is not None and obj != sol.objective:
            sol.notes.append(f"solver objective {sol.objective} != checked objective {obj}; using checked")
            sol.objective = obj
        else:
            sol.objective = obj
        if sol.bound is not None and sol.objective is not None and sol.bound > sol.objective:  # OPT-3 net
            sol.notes.append(f"reported bound {sol.bound} exceeds the checked objective {sol.objective}: "
                             "not a valid lower bound, dropped")
            sol.bound, sol.gap_proven = None, None
            if sol.status == "optimal":
                sol.status = "feasible"
                sol.notes.append("optimality claim withdrawn: no valid proof bound")
        if sol.bound is not None and sol.objective:
            sol.gap_proven = round((sol.objective - sol.bound) / sol.objective, 6) if sol.objective else 0.0
    return sol
