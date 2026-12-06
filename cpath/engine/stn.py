"""Simple Temporal Network over a ProjectState (the solver).

Nodes: 'Z' (day 0), '<activity>.s', '<activity>.f'.
Each schemas.Constraint is a distance-graph edge frm -> to meaning t[to] - t[frm] <= weight.

Public API (used by analyzers / UI):
    network_constraints(state, include_deadlines=True) -> list[Constraint]
    find_negative_cycle(constraints) -> (list[Constraint], total) | None     (Bellman-Ford)
    compute_schedule(state) -> Schedule   (ES/EF/LS/LF/total float per activity, binding predecessors)
    binding_chain(state, sched, activity_id) -> list[Constraint]   (reading order Z -> activity finish)
    infeasibility_cycle(state, sched, milestone) -> (list[Constraint], total)   (cycle Z -> ... -> Z)
    apply_levers(state, levers) -> ProjectState   (copy; never mutates)
    schedule_rows(state, sched) -> list[ScheduleRow]
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional, Union

from cpath.schemas import Constraint, Lever, Milestone, ProjectState, ScheduleRow, SourceRef

Z = "Z"


def S(a: str) -> str:
    return f"{a}.s"


def F(a: str) -> str:
    return f"{a}.f"


class PrecedenceCycleError(ValueError):
    """The precedence graph has a cycle; `cycle` is a negative cycle of the constraint graph (if found)."""

    def __init__(self, msg: str, cycle: Optional[list[Constraint]] = None, total: Optional[int] = None):
        super().__init__(msg)
        self.cycle = cycle or []
        self.total = total


# --------------------------------------------------------------------------- constraints


def _sources(state: ProjectState, fact_ids: list[str]) -> list[SourceRef]:
    known = {f.id for f in state.facts}
    return state.sources_for([f for f in fact_ids if f in known])


def release_floor(release_day: Optional[int]) -> int:
    """Start >= max(release_day, 0): every start is also >= day 0."""
    return max(release_day or 0, 0)


def duration_constraints(state: ProjectState, act) -> list[Constraint]:
    d = act.duration.nominal_days
    src = _sources(state, act.fact_ids)
    return [
        Constraint(kind="duration", frm=S(act.id), to=F(act.id), weight=d,
                   description=f"{act.id} takes at most {d} days", sources=src),
        Constraint(kind="duration", frm=F(act.id), to=S(act.id), weight=-d,
                   description=f"{act.id} takes {d} days", sources=src),
    ]


def release_constraint(state: ProjectState, act) -> Constraint:
    r = release_floor(act.release_day)
    desc = (f"{act.id} cannot start before day {r}" if act.release_day is not None
            else f"{act.id} cannot start before day 0")
    return Constraint(kind="release", frm=S(act.id), to=Z, weight=-r, description=desc,
                      sources=_sources(state, act.fact_ids))


def precedence_constraint(state: ProjectState, p) -> Constraint:
    lag = f" + {p.lag_days} days" if p.lag_days else ""
    return Constraint(kind="precedence", frm=S(p.after), to=F(p.before), weight=-p.lag_days,
                      description=f"{p.after} starts after {p.before} finishes{lag}",
                      sources=_sources(state, p.fact_ids))


def deadline_constraint(state: ProjectState, m: Milestone, day: Optional[int] = None) -> Constraint:
    day = m.required_day if day is None else day
    return Constraint(kind="deadline", frm=Z, to=F(m.activity), weight=day,
                      description=f"{m.id} ({m.activity}) must finish by day {day}",
                      sources=_sources(state, m.fact_ids))


def network_constraints(state: ProjectState, include_deadlines: bool = True) -> list[Constraint]:
    out: list[Constraint] = []
    for a in state.activities:
        out.extend(duration_constraints(state, a))
        out.append(release_constraint(state, a))
    for p in state.precedences:
        out.append(precedence_constraint(state, p))
    if include_deadlines:
        for m in state.milestones:
            out.append(deadline_constraint(state, m))
    return out


# --------------------------------------------------------------------------- Bellman-Ford


def bellman_ford(constraints: list[Constraint]) -> tuple[dict[str, int], Optional[tuple[list[Constraint], int]]]:
    """Shortest distances from a virtual source (0-edge to every node).

    Returns (dist, None) if consistent, else (dist, (cycle_constraints_in_order, total_weight)).
    dist shifted so that dist['Z'] == 0 gives a feasible (latest-possible) schedule when consistent.
    """
    nodes: list[str] = []
    seen = set()
    for c in constraints:
        for n in (c.frm, c.to):
            if n not in seen:
                seen.add(n)
                nodes.append(n)
    dist = {n: 0 for n in nodes}
    pred: dict[str, Optional[Constraint]] = {n: None for n in nodes}
    last = None
    for _ in range(len(nodes)):
        last = None
        for c in constraints:
            if dist[c.frm] + c.weight < dist[c.to]:
                dist[c.to] = dist[c.frm] + c.weight
                pred[c.to] = c
                last = c.to
        if last is None:
            break
    if last is None:
        z = dist.get(Z, 0)
        return {n: v - z for n, v in dist.items()}, None
    # walk back |V| steps to land inside the cycle
    v = last
    for _ in range(len(nodes)):
        v = pred[v].frm  # type: ignore[union-attr]
    cycle: list[Constraint] = []
    u = v
    while True:
        c = pred[u]
        cycle.append(c)  # type: ignore[arg-type]
        u = c.frm  # type: ignore[union-attr]
        if u == v:
            break
    cycle.reverse()
    return dist, (cycle, sum(c.weight for c in cycle))


def find_negative_cycle(constraints: list[Constraint]) -> Optional[tuple[list[Constraint], int]]:
    return bellman_ford(constraints)[1]


# --------------------------------------------------------------------------- CPM passes


@dataclass
class Schedule:
    order: list[str]
    es: dict[str, int]
    ef: dict[str, int]
    ls: dict[str, int] = field(default_factory=dict)
    lf: dict[str, int] = field(default_factory=dict)
    total_float: dict[str, int] = field(default_factory=dict)
    # binding lower bound on each start: ("release", None) or ("precedence", Precedence)
    binding: dict[str, tuple] = field(default_factory=dict)

    def as_dict(self) -> dict[str, int]:
        """node -> day (earliest schedule), suitable for a 'feasible' certificate."""
        out = {Z: 0}
        for a in self.order:
            out[S(a)] = self.es[a]
            out[F(a)] = self.ef[a]
        return out


def topo_order(state: ProjectState) -> list[str]:
    ids = [a.id for a in state.activities]
    indeg = {i: 0 for i in ids}
    succ: dict[str, list[str]] = {i: [] for i in ids}
    for p in state.precedences:
        if p.before not in indeg or p.after not in indeg:
            raise KeyError(f"precedence references unknown activity: {p.before} -> {p.after}")
        succ[p.before].append(p.after)
        indeg[p.after] += 1
    queue = [i for i in ids if indeg[i] == 0]
    order: list[str] = []
    while queue:
        n = queue.pop(0)
        order.append(n)
        for m in succ[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                queue.append(m)
    if len(order) != len(ids):
        neg = find_negative_cycle(network_constraints(state, include_deadlines=False))
        raise PrecedenceCycleError("precedence graph has a cycle",
                                   neg[0] if neg else None, neg[1] if neg else None)
    return order


def compute_schedule(state: ProjectState) -> Schedule:
    order = topo_order(state)
    acts = {a.id: a for a in state.activities}
    preds: dict[str, list] = {i: [] for i in order}
    succs: dict[str, list] = {i: [] for i in order}
    for p in state.precedences:
        preds[p.after].append(p)
        succs[p.before].append(p)
    es: dict[str, int] = {}
    ef: dict[str, int] = {}
    binding: dict[str, tuple] = {}
    for a in order:
        best = release_floor(acts[a].release_day)
        why: tuple = ("release", None)
        for p in preds[a]:
            t = ef[p.before] + p.lag_days
            if t > best:
                best, why = t, ("precedence", p)
        es[a] = best
        ef[a] = best + acts[a].duration.nominal_days
        binding[a] = why
    required: dict[str, int] = {}
    for m in state.milestones:
        required[m.activity] = min(required.get(m.activity, m.required_day), m.required_day)
    horizon = max(list(ef.values()) + [m.required_day for m in state.milestones] + [0])
    ls: dict[str, int] = {}
    lf: dict[str, int] = {}
    for a in reversed(order):
        cands = [ls[p.after] - p.lag_days for p in succs[a]]
        if a in required:
            cands.append(required[a])
        lf[a] = min(cands) if cands else horizon
        ls[a] = lf[a] - acts[a].duration.nominal_days
    tf = {a: lf[a] - ef[a] for a in order}
    return Schedule(order=order, es=es, ef=ef, ls=ls, lf=lf, total_float=tf, binding=binding)


def earliest_finish(state: ProjectState, activity_id: str) -> int:
    return compute_schedule(state).ef[activity_id]


def chain_activities(sched: Schedule, activity_id: str) -> list[str]:
    """Activities on the binding chain, first -> activity_id."""
    out = [activity_id]
    a = activity_id
    while sched.binding[a][0] == "precedence":
        a = sched.binding[a][1].before
        out.append(a)
    out.reverse()
    return out


def binding_chain(state: ProjectState, sched: Schedule, activity_id: str) -> list[Constraint]:
    """Constraints of the binding (critical) chain, reading order: release of the first activity, then
    alternating duration / precedence, ending with the duration of `activity_id`."""
    acts = {a.id: a for a in state.activities}
    rev: list[Constraint] = []  # cycle order: from activity_id.f back to Z
    a = activity_id
    while True:
        rev.append(duration_constraints(state, acts[a])[1])  # a.f -> a.s, weight -d
        kind, p = sched.binding[a]
        if kind == "precedence":
            rev.append(precedence_constraint(state, p))  # a.s -> before.f
            a = p.before
        else:
            rev.append(release_constraint(state, acts[a]))  # a.s -> Z
            break
    return list(reversed(rev))


def infeasibility_cycle(state: ProjectState, sched: Schedule, m: Milestone,
                        day: Optional[int] = None) -> tuple[list[Constraint], int]:
    """Cycle Z -deadline-> m.f -> ... -> Z. Total = required - earliest (negative iff late)."""
    chain = binding_chain(state, sched, m.activity)
    cycle = [deadline_constraint(state, m, day)] + list(reversed(chain))
    return cycle, sum(c.weight for c in cycle)


def schedule_rows(state: ProjectState, sched: Schedule) -> list[ScheduleRow]:
    acts = {a.id: a for a in state.activities}
    return [ScheduleRow(activity_id=a, name=acts[a].name, es=sched.es[a], ef=sched.ef[a], ls=sched.ls[a],
                        lf=sched.lf[a], total_float=sched.total_float[a]) for a in sched.order]


# --------------------------------------------------------------------------- levers


def apply_levers(state: ProjectState, levers: Iterable[Union[str, Lever]]) -> ProjectState:
    """Return a deep copy of `state` with the levers applied. Never mutates `state`."""
    new = state.model_copy(deep=True)
    acts = {a.id: a for a in new.activities}
    for lv in levers:
        if isinstance(lv, str):
            lv = state.lever(lv)
        a = acts[lv.target]
        if lv.kind == "shorten":
            a.duration.nominal_days = max(0, a.duration.nominal_days - lv.effect_days)
        elif lv.kind == "advance_release":
            if a.release_day is not None:
                a.release_day = a.release_day - lv.effect_days
        else:  # pragma: no cover
            raise ValueError(f"unknown lever kind {lv.kind}")
    return new
