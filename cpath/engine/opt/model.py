"""Shared scheduling-optimisation contract (H1, OPT wave). Frozen: only H1 edits this file.

One problem representation for every scheduling optimiser in CriticalPath: the construction workflows
(cpath.engine.scheduler, cpath.specialists.logistics) and the public-benchmark adapters (SCHEDBench JSPLib,
RCPSP-SM / MM) build a `SchedProblem`; `cpath.engine.opt.dispatch.solve` picks a solver and returns a
`SchedSolution`. Nothing benchmark-specific belongs in cpath/.

Semantics (integer time units; a task in mode m occupies [start, start + duration_m)):
- Task.modes: >= 1 execution modes; exactly one is chosen. Mode.demands[r] units of renewable resource r are
  held for the whole interval. A job-shop step is a task with one mode demanding 1 unit of its machine
  (capacity 1).
- Precedence(before, after, min_lag, max_lag): start(after) >= finish(before) + min_lag and, if max_lag is not
  None, start(after) <= finish(before) + max_lag.
- Task.release: start >= release. Task.deadline: finish <= deadline (HARD). Task.due: soft, used by lateness
  objectives only.
- Resource.capacity: at every instant the summed demand of running tasks <= capacity.
- objective "makespan": minimise max finish. "max_lateness": minimise max(finish - due) over tasks with due.
  "sum_finish": minimise the sum of finishes of tasks with weight > 0, weighted.
- horizon: an upper bound on every finish the solver may use; None -> the solver derives a valid one and records
  it. The derived horizon MUST be at least
      R + sum(max mode duration) + sum(max(0, min_lag)) + sum(max(0, -max_lag))
  where R = max release (construction: also every booking-window day). Negative max lags force idle time and
  must be counted; positive max lags need not be (compression lemma, proof in gen/sched_ref.py). A horizon below
  this can make a feasible problem look infeasible (OPT-7, wOPT-D). "infeasible" within a derived horizon is
  only reported when the horizon meets this bound.

Rules every solver obeys:
1. Never silently ignore a constraint. Anything it cannot model -> status "unsupported" + `unsupported` reasons.
2. status "optimal" only when the solver PROVED it (CP-SAT OPTIMAL, or exhaustive enumeration). A timed-out run
   with an incumbent is "feasible" with `bound` = the proven lower bound (or None) and `gap_proven`
   = (objective - bound) / objective when both exist.
3. "infeasible" only when proved (CP-SAT INFEASIBLE or exhaustive). No incumbent and no proof -> "unknown".
4. Best-known / reference solutions are NEVER inputs. `hint` may only come from a heuristic the solver ran itself
   on the same problem.
5. Every returned schedule is checked by `cpath.engine.opt.dispatch.check` (production checker) before return;
   an independent verifier lives in gen/ and never imports cpath.engine.opt.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

SCHEMA_VERSION = "opt-1"


class Mode(BaseModel):
    duration: int = Field(ge=0)
    demands: dict[str, int] = {}  # resource id -> units held for the whole interval (>= 0)


class Task(BaseModel):
    id: str
    modes: list[Mode] = Field(min_length=1)
    release: int = 0
    deadline: Optional[int] = None  # hard: finish <= deadline
    due: Optional[int] = None  # soft: for max_lateness
    weight: int = 0  # for sum_finish
    label: str = ""  # human-readable name (construction activity name, "job 3 step 2", ...)


class Precedence(BaseModel):
    before: str
    after: str
    min_lag: int = 0
    max_lag: Optional[int] = None


class Resource(BaseModel):
    id: str
    capacity: int = Field(ge=0)
    label: str = ""


class SchedProblem(BaseModel):
    schema_version: str = SCHEMA_VERSION
    name: str = ""
    kind: Literal["jobshop", "rcpsp", "mrcpsp", "construction", "generic"] = "generic"  # a hint, never trusted
    tasks: list[Task]
    precedences: list[Precedence] = []
    resources: list[Resource] = []
    objective: Literal["makespan", "max_lateness", "sum_finish"] = "makespan"
    horizon: Optional[int] = None
    source: dict = {}  # provenance only (document ids, benchmark item id); never read by a solver

    def task(self, tid: str) -> Task:
        return next(t for t in self.tasks if t.id == tid)


Status = Literal["optimal", "feasible", "infeasible", "unknown", "unsupported", "error"]


class SchedSolution(BaseModel):
    status: Status
    starts: dict[str, int] = {}
    modes: dict[str, int] = {}  # task id -> chosen mode index (omitted = 0)
    objective: Optional[int] = None
    bound: Optional[int] = None  # proven lower bound on the objective (minimisation)
    gap_proven: Optional[float] = None  # (objective - bound) / objective
    solver: str = ""  # e.g. "cpsat-jobshop/9.15", "cpsat-rcpsp/9.15", "heuristic-gt-mwkr", "exhaustive"
    engine_version: str = ""  # e.g. "opt-1.0"
    time_s: float = 0.0
    budget_s: Optional[float] = None
    workers: Optional[int] = None
    seed: Optional[int] = None
    warm_start: Optional[str] = None  # name of the heuristic used as hint, or None
    horizon_used: Optional[int] = None
    deterministic_time: Optional[float] = None  # CP-SAT deterministic time (machine-independent work measure)
    first_solution_s: Optional[float] = None  # wall seconds to the first feasible incumbent (solution callback)
    fallback: Optional[str] = None  # name of the heuristic whose incumbent was returned because the solver had none
    checked: Optional[bool] = None  # production check passed (dispatch.check)
    check_detail: str = ""
    unsupported: list[str] = []
    notes: list[str] = []
