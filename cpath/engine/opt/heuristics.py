"""Constructive scheduling heuristics (wOPT-A, OPT wave). Pure Python, no OR-Tools.

Registered engines (cpath.engine.opt.dispatch):
- "heuristic-gt": Giffler-Thompson active-schedule generation with the MWKR priority rule. Disjunctive
  (job-shop-like) problems only: every task holds at most one capacity-1 resource, 1 unit.
- "heuristic": best of several priority rules. Disjunctive problems -> Giffler-Thompson with each rule in
  GT_RULES; any other single- or multi-mode renewable-resource problem -> serial schedule-generation scheme
  (SGS) with each rule in SGS_RULES. The schedule with the best objective (that also meets every hard
  deadline) wins.

Constraints honoured: precedences with min_lag (any sign), release, hard deadline (a schedule that misses one
is never returned as feasible: the heuristic cannot repair it, so the result is "unknown"), renewable
capacities, zero-duration tasks. max_lag is NOT handled by these constructive rules -> "unsupported".
Multi-mode tasks: the heuristic fixes each task to its shortest mode that fits the capacities (a valid
choice, stated in notes); optimising the mode choice is left to the CP-SAT engines.

Building blocks reused by the CP-SAT engines: `prepare`, `run_rules`, `lower_bound`, `objective_of`.
"""
from __future__ import annotations

import bisect
import math
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from cpath.engine.opt import dispatch
from cpath.engine.opt.model import SchedProblem, SchedSolution

GT_RULES = ("mwkr", "lrpt", "mopnr", "spt")
SGS_RULES = ("lft", "lst", "mts", "grpw", "spt")


@dataclass
class Inst:
    """Index-based view of a SchedProblem with one mode fixed per task."""
    ids: list[str]
    dur: list[int]
    mode: list[int]
    dem: list[dict[str, int]]
    release: list[int]
    deadline: list[Optional[int]]
    due: list[Optional[int]]
    weight: list[int]
    preds: list[list[tuple[int, int]]]  # (pred index, min_lag)
    succs: list[list[tuple[int, int]]]  # (succ index, min_lag)
    topo: list[int]
    caps: dict[str, int]
    objective: str
    unary: bool  # every task holds at most one capacity-1 resource with 1 unit
    horizon: Optional[int] = None  # SchedProblem.horizon: no finish may exceed it
    machine: list[Optional[str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.ids)


@dataclass
class Cand:
    """One heuristic schedule (index-based starts), its objective and whether it meets every hard deadline."""
    name: str
    starts: list[int]
    objective: int
    meets_deadlines: bool


class Unsupported(Exception):
    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


class ProvedInfeasible(Exception):
    pass


def prepare(p: SchedProblem) -> Inst:
    """Validate and index the problem. Raises Unsupported (cannot model) or ProvedInfeasible (trivially)."""
    reasons: list[str] = []
    caps = {r.id: r.capacity for r in p.resources}
    idx = {t.id: i for i, t in enumerate(p.tasks)}
    if len(idx) != len(p.tasks):
        reasons.append("duplicate task ids")
    dur, mode, dem, notes = [], [], [], []
    multi = 0
    for t in p.tasks:
        fits = []
        for k, m in enumerate(t.modes):
            for r, u in m.demands.items():
                if u < 0:
                    reasons.append(f"{t.id}: negative demand on {r}")
                elif u and r not in caps:
                    reasons.append(f"{t.id}: demand on undeclared resource {r}")
            if all(u <= caps.get(r, 0) for r, u in m.demands.items() if u > 0):
                fits.append((m.duration, k))
        if not fits:
            if reasons:
                break
            raise ProvedInfeasible(f"{t.id}: every mode demands more than a resource's capacity")
        d, k = min(fits)
        multi += len(t.modes) > 1
        dur.append(d)
        mode.append(k)
        dem.append({r: u for r, u in t.modes[k].demands.items() if u > 0})
    preds: list[list[tuple[int, int]]] = [[] for _ in p.tasks]
    succs: list[list[tuple[int, int]]] = [[] for _ in p.tasks]
    for pr in p.precedences:
        if pr.before not in idx or pr.after not in idx:
            reasons.append(f"precedence {pr.before}->{pr.after} names an unknown task")
            continue
        if pr.max_lag is not None:
            reasons.append(f"precedence {pr.before}->{pr.after}: max_lag is not handled by the constructive "
                           "heuristics")
            continue
        a, b = idx[pr.before], idx[pr.after]
        preds[b].append((a, pr.min_lag))
        succs[a].append((b, pr.min_lag))
    if reasons:
        raise Unsupported(sorted(set(reasons))[:20])
    indeg = [len(x) for x in preds]
    topo = [i for i in range(len(p.tasks)) if indeg[i] == 0]
    for i in topo:  # Kahn: topo grows while iterated
        for j, _ in succs[i]:
            indeg[j] -= 1
            if indeg[j] == 0:
                topo.append(j)
    if len(topo) != len(p.tasks):
        raise Unsupported(["precedence graph has a cycle"])
    if multi:
        notes.append(f"{multi} multi-mode task(s): heuristic fixed each to its shortest capacity-feasible mode")
    machine: list[Optional[str]] = []
    unary = True
    for d in dem:
        if not d:
            machine.append(None)
        elif len(d) == 1 and next(iter(d.values())) == 1 and caps[next(iter(d))] == 1:
            machine.append(next(iter(d)))
        else:
            machine.append(None)
            unary = False
    return Inst(ids=[t.id for t in p.tasks], dur=dur, mode=mode, dem=dem,
                release=[t.release for t in p.tasks], deadline=[t.deadline for t in p.tasks],
                due=[t.due for t in p.tasks], weight=[t.weight for t in p.tasks], preds=preds, succs=succs,
                topo=topo, caps=caps, objective=p.objective, unary=unary, horizon=p.horizon, machine=machine,
                notes=notes)


# ---------------------------------------------------------------- static measures (heads, tails, work)

def heads(ins: Inst) -> list[int]:
    """Earliest start ignoring resources (releases + precedence lags), floored at 0."""
    h = [max(0, r) for r in ins.release]
    for i in ins.topo:
        for j, lag in ins.succs[i]:
            h[j] = max(h[j], h[i] + ins.dur[i] + lag)
    return h


def tails(ins: Inst) -> list[int]:
    """Longest path from a task's start to the end of the project, including its own duration."""
    q = list(ins.dur)
    for i in reversed(ins.topo):
        for j, lag in ins.succs[i]:
            q[i] = max(q[i], ins.dur[i] + lag + q[j])
    return q


def _descendant_sums(ins: Inst) -> tuple[list[int], list[int]]:
    """(work, count): duration / number of tasks in {i} + all transitive successors."""
    n = ins.n
    if all(len(s) <= 1 for s in ins.succs):  # in-forest (job chains): descendants form a chain
        work, cnt = list(ins.dur), [1] * n
        for i in reversed(ins.topo):
            for j, _ in ins.succs[i]:
                work[i] += work[j]
                cnt[i] += cnt[j]
        return work, cnt
    desc = [0] * n
    for i in reversed(ins.topo):
        b = 0
        for j, _ in ins.succs[i]:
            b |= desc[j] | (1 << j)
        desc[i] = b
    work, cnt = [], []
    for i in range(n):
        b, w, c, k = desc[i], ins.dur[i], 1, 0
        while b:
            low = b & -b
            k = low.bit_length() - 1
            w += ins.dur[k]
            c += 1
            b ^= low
        work.append(w)
        cnt.append(c)
    return work, cnt


def objective_of(ins: Inst, starts: list[int]) -> int:
    fin = [s + d for s, d in zip(starts, ins.dur)]
    if ins.objective == "makespan":
        return max(fin, default=0)
    if ins.objective == "max_lateness":
        lates = [f - du for f, du in zip(fin, ins.due) if du is not None]
        return max(lates) if lates else 0
    return sum(w * f for w, f in zip(ins.weight, fin) if w > 0)


def _meets_deadlines(ins: Inst, starts: list[int]) -> bool:
    """Hard deadlines and the problem horizon (if given) are met."""
    return all((dl is None or s + d <= dl) and (ins.horizon is None or s + d <= ins.horizon)
               for s, d, dl in zip(starts, ins.dur, ins.deadline))


def lower_bound(ins: Inst) -> int:
    """Simple proven lower bound on the objective: longest path (heads/tails, releases) and, for makespan,
    per-resource load (min head + total work / capacity + min tail). Valid for the mode-fixed instance only,
    so callers use it only when every task has a single mode."""
    h, q = heads(ins), tails(ins)
    if ins.objective == "makespan":
        lb = max((h[i] + q[i] for i in range(ins.n)), default=0)
        users: dict[str, list[int]] = {}
        for i, d in enumerate(ins.dem):
            for r in d:
                users.setdefault(r, []).append(i)
        for r, us in users.items():
            work = sum(ins.dur[i] * ins.dem[i][r] for i in us)
            if not work:
                continue
            cap = ins.caps[r]
            pos = [i for i in us if ins.dur[i] > 0]
            lb = max(lb, min(h[i] for i in pos) + math.ceil(work / cap)
                     + min(q[i] - ins.dur[i] for i in pos))
        return lb
    if ins.objective == "max_lateness":
        lates = [h[i] + ins.dur[i] - ins.due[i] for i in range(ins.n) if ins.due[i] is not None]
        return max(lates) if lates else 0
    return sum(ins.weight[i] * (h[i] + ins.dur[i]) for i in range(ins.n) if ins.weight[i] > 0)


# ---------------------------------------------------------------- Giffler-Thompson (disjunctive problems)

def _gt_priority(ins: Inst, rule: str) -> list[tuple]:
    work, cnt = _descendant_sums(ins)
    tail = tails(ins)
    n = ins.n
    if rule == "mwkr":
        return [(work[i], -i) for i in range(n)]
    if rule == "lrpt":
        return [(tail[i], work[i], -i) for i in range(n)]
    if rule == "mopnr":
        return [(cnt[i], work[i], -i) for i in range(n)]
    if rule == "spt":
        return [(-ins.dur[i], work[i], -i) for i in range(n)]
    if rule == "edd":
        big = 1 << 60
        return [(-(ins.due[i] if ins.due[i] is not None else big), work[i], -i) for i in range(n)]
    raise ValueError(f"unknown GT rule {rule!r}")


def giffler_thompson(ins: Inst, rule: str = "mwkr") -> list[int]:
    """Active schedule: repeatedly take the schedulable task with the earliest completion c*, build the
    conflict set on its machine (tasks that could start before c*), and start the highest-priority one."""
    if not ins.unary:
        raise ValueError("Giffler-Thompson needs a disjunctive (unary-resource) problem")
    prio = _gt_priority(ins, rule)
    n = ins.n
    est = [max(0, r) for r in ins.release]
    left = [len(p) for p in ins.preds]
    ready = {i for i in range(n) if left[i] == 0}
    mready: dict[str, int] = {}
    starts = [0] * n
    while ready:
        first = None
        for i in ready:
            m = ins.machine[i]
            e = max(est[i], mready.get(m, 0)) if m is not None else est[i]
            key = (e + ins.dur[i], e)
            if first is None or key < first[0]:
                first = (key, i)
        (c_star, _), f = first
        m_star = ins.machine[f]
        if m_star is None:
            pick, s = f, est[f]
        else:
            mr = mready.get(m_star, 0)
            conflict = [i for i in ready if ins.machine[i] == m_star and max(est[i], mr) < c_star] or [f]
            pick = max(conflict, key=lambda i: prio[i])
            s = max(est[pick], mr)
            mready[m_star] = s + ins.dur[pick]
        starts[pick] = s
        ready.discard(pick)
        for j, lag in ins.succs[pick]:
            est[j] = max(est[j], s + ins.dur[pick] + lag)
            left[j] -= 1
            if left[j] == 0:
                ready.add(j)
    return starts


# ---------------------------------------------------------------- serial SGS (general renewable resources)

class _Profile:
    """Piecewise-constant usage of one resource: usage us[k] on [ts[k], ts[k+1]), last segment unbounded."""

    def __init__(self) -> None:
        self.ts, self.us = [0], [0]

    def _split(self, t: int) -> int:
        k = bisect.bisect_right(self.ts, t) - 1
        if self.ts[k] != t:
            self.ts.insert(k + 1, t)
            self.us.insert(k + 1, self.us[k])
            k += 1
        return k

    def conflict(self, s: int, f: int, need: int) -> Optional[int]:
        """None if `need` more units fit on [s, f); else the end of the first overloaded segment."""
        k = bisect.bisect_right(self.ts, s) - 1
        while k < len(self.ts) and self.ts[k] < f:
            if self.us[k] > need:  # the last segment (after every finish) has usage 0, so k + 1 exists
                return self.ts[k + 1]
            k += 1
        return None

    def add(self, s: int, f: int, u: int) -> None:
        a, b = self._split(s), self._split(f)
        for k in range(a, b):
            self.us[k] += u


def _sgs_priority(ins: Inst, rule: str) -> list[tuple]:
    h, q = heads(ins), tails(ins)
    ub = max((h[i] + q[i] for i in range(ins.n)), default=0) + sum(ins.dur)
    work, cnt = _descendant_sums(ins)
    n = ins.n
    if rule == "lft":
        return [(-(ub - q[i] + ins.dur[i]), -i) for i in range(n)]
    if rule == "lst":
        return [(-(ub - q[i]), -i) for i in range(n)]
    if rule == "mts":
        return [(cnt[i], -i) for i in range(n)]
    if rule == "grpw":
        return [(ins.dur[i] + sum(ins.dur[j] for j, _ in ins.succs[i]), -i) for i in range(n)]
    if rule == "spt":
        return [(-ins.dur[i], -i) for i in range(n)]
    if rule == "edd":
        big = 1 << 60
        return [(-(ins.due[i] if ins.due[i] is not None else big), -i) for i in range(n)]
    raise ValueError(f"unknown SGS rule {rule!r}")


def serial_sgs(ins: Inst, rule: str = "lft") -> list[int]:
    """Serial SGS: take the eligible task of highest priority, start it at the earliest precedence- and
    resource-feasible time (capacity-feasible insertion into the partial profile)."""
    prio = _sgs_priority(ins, rule)
    n = ins.n
    est = [max(0, r) for r in ins.release]
    left = [len(p) for p in ins.preds]
    eligible = {i for i in range(n) if left[i] == 0}
    prof = {r: _Profile() for r in ins.caps}
    starts = [0] * n
    while eligible:
        i = max(eligible, key=lambda k: prio[k])
        eligible.discard(i)
        t, d = est[i], ins.dur[i]
        if d > 0:
            moved = True
            while moved:
                moved = False
                for r, u in ins.dem[i].items():
                    nxt = prof[r].conflict(t, t + d, ins.caps[r] - u)
                    if nxt is not None:
                        t, moved = nxt, True
                        break
            for r, u in ins.dem[i].items():
                prof[r].add(t, t + d, u)
        starts[i] = t
        for j, lag in ins.succs[i]:
            est[j] = max(est[j], t + d + lag)
            left[j] -= 1
            if left[j] == 0:
                eligible.add(j)
    return starts


# ---------------------------------------------------------------- rule portfolio + registered engines

def rules_for(ins: Inst) -> tuple[str, Callable[[Inst, str], list[int]], tuple[str, ...]]:
    extra = ("edd",) if ins.objective == "max_lateness" and any(d is not None for d in ins.due) else ()
    if ins.unary:
        return "gt", giffler_thompson, GT_RULES + extra
    return "sgs", serial_sgs, SGS_RULES + extra


def run_rules(ins: Inst, rules: Optional[tuple[str, ...]] = None) -> list[Cand]:
    """Every rule's schedule, best first (deadline-feasible before infeasible, then objective, then order)."""
    fam, fn, default = rules_for(ins)
    out = []
    for k, rule in enumerate(rules or default):
        st = fn(ins, rule)
        out.append((not _meets_deadlines(ins, st), objective_of(ins, st), k,
                    Cand(f"heuristic-{fam}-{rule}", st, objective_of(ins, st), _meets_deadlines(ins, st))))
    return [c for *_, c in sorted(out, key=lambda x: x[:3])]


def to_solution(p: SchedProblem, ins: Inst, cand: Cand, solver: str, notes: list[str]) -> SchedSolution:
    if not cand.meets_deadlines:
        return SchedSolution(status="unknown", solver=solver, notes=notes + [
            f"{cand.name}: best heuristic schedule misses a hard deadline or the horizon; no feasible schedule "
            "found, no proof"])
    lb = lower_bound(ins) if all(len(t.modes) == 1 for t in p.tasks) else None
    status = "optimal" if lb is not None and cand.objective <= lb else "feasible"
    if status == "optimal":
        notes = notes + ["objective equals a proven lower bound"]
    return SchedSolution(status=status, solver=solver, objective=cand.objective, bound=lb,
                         starts={ins.ids[i]: s for i, s in enumerate(cand.starts)},
                         modes={ins.ids[i]: m for i, m in enumerate(ins.mode) if m},
                         horizon_used=max((s + d for s, d in zip(cand.starts, ins.dur)), default=0),
                         notes=notes + [f"selected rule: {cand.name}"])


def _solve(p: SchedProblem, rules: Optional[tuple[str, ...]], solver: str, need_unary: bool) -> SchedSolution:
    t0 = time.perf_counter()
    try:
        ins = prepare(p)
    except Unsupported as exc:
        return SchedSolution(status="unsupported", solver=solver, unsupported=exc.reasons)
    except ProvedInfeasible as exc:
        return SchedSolution(status="infeasible", solver=solver, notes=[f"proved: {exc}"])
    if need_unary and not ins.unary:
        return SchedSolution(status="unsupported", solver=solver, unsupported=[
            "Giffler-Thompson needs every task to hold at most one capacity-1 resource (1 unit); "
            "use engine 'heuristic' (serial SGS) for general resources"])
    cands = run_rules(ins, rules)
    if not cands:  # no tasks
        cands = [Cand(f"{solver}-empty", [], 0, True)]
    sol = to_solution(p, ins, cands[0], solver if rules else cands[0].name, ins.notes)
    sol.notes.append(f"{len(cands)} rule(s) tried in {time.perf_counter() - t0:.3f}s")
    return sol


def solve_gt(p: SchedProblem, budget_s: float = 10.0, workers: int = 1, seed: int = 0,
             warm_start: bool = True, rule: str = "mwkr") -> SchedSolution:
    return _solve(p, (rule,), f"heuristic-gt-{rule}", need_unary=True)


def solve_best(p: SchedProblem, budget_s: float = 10.0, workers: int = 1, seed: int = 0,
               warm_start: bool = True) -> SchedSolution:
    return _solve(p, None, "heuristic", need_unary=False)


dispatch.register("heuristic-gt", solve_gt)
dispatch.register("heuristic", solve_best)
