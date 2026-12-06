"""Simple Temporal Network over a ProjectState (the solver).

Mathematics (stated here and in the report; tests/test_engine.py and tests/test_stn_props.py pin it)
-----------------------------------------------------------------------------------------------
Variables t_v for v in {Z, a.s, a.f}; t_Z = 0 is the data date. A constraint t_j - t_i <= w is the
distance-graph edge i -> j of weight w (`schemas.Constraint(frm=i, to=j, weight=w)`).

    duration d of a      a.f - a.s <= d   and   a.s - a.f <= -d          (a.s -> a.f : d,  a.f -> a.s : -d)
    release r            Z - a.s <= -max(r, 0)  (nothing starts before day 0)          (a.s -> Z : -r)
    precedence, lag l    b.s >= a.f + l  <=>  a.f - b.s <= -l                           (b.s -> a.f : -l)
    max lag u (v2)       b.s - a.f <= u                                                  (a.f -> b.s :  u)
    deadline R on m      m.f - Z <= R                                                    (Z -> m.f   :  R)

The network is consistent iff the distance graph has no negative cycle. Bellman-Ford is run from a
VIRTUAL SOURCE with a 0-weight edge to every node, so a contradiction that is not connected to Z is still
found (finding F-3).

Earliest times. Let G0 be the network without deadline edges. If G0 is consistent, the least solution is
ES_v = -d0(v, Z) (shortest distance from v to Z in G0); without max lags this equals the classic forward
CPM pass (longest path from Z on the ">=" graph), which is what `compute_schedule` uses then.

Minimum relaxation (finding F-2). Adding the single deadline edge Z -> m.f (weight R) to a consistent G0
creates a negative cycle iff R + d0(m.f, Z) < 0, i.e. iff R < EF_m. Hence

    Delta*_m = max(0, EF_m - R_m),

and the TIGHT certificate is the deadline edge closed by the shortest path m.f -> Z of G0 (the binding
chain): its weight is exactly R_m - EF_m = -Delta*_m. Any cycle that Bellman-Ford happens to return is
only *a* witness of infeasibility; its weight is never reported as Delta*. Minimality is proved by the
pair (tight cycle with the deadline at R + Delta* - 1 has weight -1 < 0; the earliest schedule meets
R + Delta*).

Several milestones: per-milestone Delta*_m as above (each relaxation alone, other deadlines not imposed)
and the joint minimum uniform relaxation d* (every deadline R_m + d). Because the earliest schedule is the
least solution, d* = max_m Delta*_m; `minimum_relaxation(state, None)` also finds d* independently by
binary search with a consistency check per step and raises if the two disagree.

With max lags G0 itself can be inconsistent: then no deadline relaxation helps and there is no Delta*;
`InherentContradiction` carries the deadline-free negative cycle as the certificate.

Total float (oracle finding F2; decision recorded here and in ScheduleRow): float is relative to
MILESTONE REQUIRED DAYS ONLY. LS_v = min over milestones m of R_m + d0(m.f, v.s) (the classic CPM backward
pass from the milestones). An activity from which no milestone deadline is reachable has LS = +infinity
("unconstrained"): it never limits the float of its predecessors. Rationale: a scheduler's float answers
"how many days can this slip before a committed date moves"; a branch with no committed date cannot move
one. For display and backward compatibility (ScheduleRow fields are ints), unconstrained rows carry the
slack to the project horizon T = max(max EF, max R) and are listed in `Schedule.unconstrained` and flagged
`unconstrained: true` in the diagnose result.

Public API (used by analyzers / UI / other engines):
    network_constraints(state, include_deadlines=True, deadlines=None) -> list[Constraint]
    bellman_ford(constraints) -> (dist, None | (cycle, total))      (virtual source)
    find_negative_cycle(constraints) -> (cycle, total) | None
    find_conflicts(constraints, k=5) -> list[(cycle, total)]       (edge-disjoint negative cycles)
    compute_schedule(state, method="auto") -> Schedule
    minimum_relaxation(state, milestone_id | None) -> dict
    binding_chain(state, sched, activity_id) -> list[Constraint]   (reading order Z -> activity finish)
    infeasibility_cycle(state, sched, milestone) -> (list[Constraint], total)   (the tight cycle)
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
    """The network has no schedule; `cycle` is a negative cycle of the constraint graph (if found)."""

    def __init__(self, msg: str, cycle: Optional[list[Constraint]] = None, total: Optional[int] = None):
        super().__init__(msg)
        self.cycle = cycle or []
        self.total = total


class InherentContradiction(PrecedenceCycleError):
    """The deadline-free network G0 is inconsistent (e.g. a max lag shorter than a forced gap): no deadline
    relaxation helps and there is no Delta*. `cycle` is a negative cycle of G0 (no deadline edge)."""


# --------------------------------------------------------------------------- constraints


def _sources(state: ProjectState, fact_ids: list[str]) -> list[SourceRef]:
    known = {f.id for f in state.facts}
    return state.sources_for([f for f in fact_ids if f in known])


def release_floor(release_day: Optional[int]) -> int:
    """Start >= max(release_day, 0): every start is also >= day 0."""
    return max(release_day or 0, 0)


def max_lag(p) -> Optional[int]:
    """Schema v2 Precedence.max_lag_days (read defensively so v1 objects work too)."""
    v = getattr(p, "max_lag_days", None)
    return None if v is None else int(v)


def has_max_lags(state: ProjectState) -> bool:
    return any(max_lag(p) is not None for p in state.precedences)


def is_max_lag_edge(c: Constraint) -> bool:
    return c.kind == "precedence" and c.frm.endswith(".f") and c.to.endswith(".s")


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


def max_lag_constraint(state: ProjectState, p) -> Constraint:
    u = max_lag(p)
    return Constraint(kind="precedence", frm=F(p.before), to=S(p.after), weight=u,
                      description=f"{p.after} starts at most {u} days after {p.before} finishes",
                      sources=_sources(state, p.fact_ids))


def deadline_constraint(state: ProjectState, m: Milestone, day: Optional[int] = None) -> Constraint:
    day = m.required_day if day is None else day
    return Constraint(kind="deadline", frm=Z, to=F(m.activity), weight=day,
                      description=f"{m.id} ({m.activity}) must finish by day {day}",
                      sources=_sources(state, m.fact_ids))


def network_constraints(state: ProjectState, include_deadlines: bool = True,
                        deadlines: Optional[dict[str, int]] = None) -> list[Constraint]:
    """All edges. `deadlines` (milestone id -> day) imposes exactly those deadlines instead of the required
    days; `include_deadlines=False` (and deadlines None) gives G0."""
    out: list[Constraint] = []
    for a in state.activities:
        out.extend(duration_constraints(state, a))
        out.append(release_constraint(state, a))
    for p in state.precedences:
        out.append(precedence_constraint(state, p))
        if max_lag(p) is not None:
            out.append(max_lag_constraint(state, p))
    if deadlines is not None:
        for mid, day in deadlines.items():
            out.append(deadline_constraint(state, state.milestone(mid), day))
    elif include_deadlines:
        for m in state.milestones:
            out.append(deadline_constraint(state, m))
    return out


# --------------------------------------------------------------------------- Bellman-Ford


def _nodes(constraints: list[Constraint]) -> list[str]:
    nodes: list[str] = []
    seen = set()
    for c in constraints:
        for n in (c.frm, c.to):
            if n not in seen:
                seen.add(n)
                nodes.append(n)
    return nodes


def bellman_ford(constraints: list[Constraint]) -> tuple[dict[str, int], Optional[tuple[list[Constraint], int]]]:
    """Shortest distances from a VIRTUAL source s with a 0-weight edge to every node (finding F-3: a negative
    cycle anywhere in the graph is found, connected to Z or not).

    Returns (dist, None) if consistent, else (dist, (cycle_constraints_in_order, total_weight)).
    When consistent, dist is shifted so that dist['Z'] == 0: a feasible (latest-possible) schedule.
    The returned cycle is A witness of inconsistency, NOT the tightest cycle (see minimum_relaxation).
    """
    nodes = _nodes(constraints)
    dist = {n: 0 for n in nodes}  # = the virtual source's 0-weight edges, already relaxed
    pred: dict[str, Optional[Constraint]] = {n: None for n in nodes}
    last = None
    for _ in range(len(nodes) + 1):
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
    # walk back |V| predecessor steps to land inside a cycle of the predecessor graph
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


def edge_key(c: Constraint) -> tuple:
    return (c.kind, c.frm, c.to, c.weight)


def find_conflicts(constraints: list[Constraint], k: int = 5) -> list[tuple[list[Constraint], int]]:
    """Up to k pairwise EDGE-DISJOINT negative cycles: find one (virtual-source Bellman-Ford), delete every
    edge of it, repeat. Each is a contradiction of its own: resolving one leaves the others."""
    rest = list(constraints)
    out: list[tuple[list[Constraint], int]] = []
    while len(out) < k:
        neg = find_negative_cycle(rest)
        if neg is None:
            break
        out.append(neg)
        used = {edge_key(c) for c in neg[0]}
        rest = [c for c in rest if edge_key(c) not in used]
    return out


def _shortest_from(nodes: list[str], constraints: list[Constraint], source: str, reverse: bool = False
                   ) -> Optional[dict[str, Optional[int]]]:
    """Single-source shortest distances (reverse=True: distances TO `source`); None = unreachable.
    Returns None if a reachable negative cycle prevents convergence (callers check consistency first)."""
    dist: dict[str, Optional[int]] = {n: None for n in nodes}
    dist[source] = 0
    for _ in range(len(nodes) + 1):
        changed = False
        for c in constraints:
            a, b = (c.to, c.frm) if reverse else (c.frm, c.to)
            da = dist[a]
            if da is not None and (dist[b] is None or da + c.weight < dist[b]):  # type: ignore[operator]
                dist[b] = da + c.weight
                changed = True
        if not changed:
            return dist
    return None


# --------------------------------------------------------------------------- schedules


@dataclass
class Schedule:
    order: list[str]
    es: dict[str, int]
    ef: dict[str, int]
    ls: dict[str, int] = field(default_factory=dict)
    lf: dict[str, int] = field(default_factory=dict)
    total_float: dict[str, int] = field(default_factory=dict)
    # binding lower bound on each start: ("release", None) or ("precedence", Precedence); general mode may
    # also give ("other", Constraint) (start pushed by its own finish through a max lag)
    binding: dict[str, tuple] = field(default_factory=dict)
    # activities with no path to any milestone deadline (LS = +inf); their ls/lf/total_float are display
    # values relative to the horizon (module docstring)
    unconstrained: set = field(default_factory=set)
    horizon: int = 0
    # shortest-path tree of G0 towards Z: node -> its out-edge on a shortest path to Z (binding constraint)
    tree: dict[str, Constraint] = field(default_factory=dict)
    method: str = "cpm"

    def as_dict(self) -> dict[str, int]:
        """node -> day (earliest schedule), suitable for a 'feasible' certificate."""
        out = {Z: 0}
        for a in self.order:
            out[S(a)] = self.es[a]
            out[F(a)] = self.ef[a]
        return out


def _try_topo(state: ProjectState) -> Optional[list[str]]:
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
    return order if len(order) == len(ids) else None


def topo_order(state: ProjectState) -> list[str]:
    order = _try_topo(state)
    if order is None:
        neg = find_negative_cycle(network_constraints(state, include_deadlines=False))
        raise PrecedenceCycleError("precedence graph has a cycle",
                                   neg[0] if neg else None, neg[1] if neg else None)
    return order


def required_days(state: ProjectState) -> dict[str, int]:
    """activity id -> tightest required day among the milestones on it."""
    required: dict[str, int] = {}
    for m in state.milestones:
        required[m.activity] = min(required.get(m.activity, m.required_day), m.required_day)
    return required


def compute_schedule(state: ProjectState, method: str = "auto") -> Schedule:
    """Earliest/latest times and floats. method: "cpm" (topological passes; acyclic, no max lags),
    "bf" (Bellman-Ford on the distance graph; general), "auto" (cpm when it applies, else bf).
    Raises InherentContradiction when the deadline-free network has no schedule."""
    if method not in ("auto", "cpm", "bf"):
        raise ValueError(f"unknown method {method}")
    if method in ("auto", "cpm") and not has_max_lags(state):
        order = _try_topo(state)
        if order is not None:
            return _cpm(state, order)
    if method == "cpm":
        raise PrecedenceCycleError("cpm needs an acyclic network without max lags")
    return _general(state)


def _finish_floats(state: ProjectState, sched: Schedule, ls_true: dict[str, Optional[int]]) -> None:
    """Fill ls/lf/total_float/unconstrained/horizon from the milestone-relative LS (None = +inf)."""
    acts = {a.id: a for a in state.activities}
    required = required_days(state)
    sched.horizon = max(list(sched.ef.values()) + list(required.values()) + [0])
    sched.unconstrained = {a for a in sched.order if ls_true[a] is None}
    ls_h: dict[str, int] = {}
    if sched.unconstrained:
        # display values: slack to the horizon (every successor of an unconstrained activity is unconstrained)
        succs: dict[str, list] = {a: [] for a in sched.order}
        for p in state.precedences:
            succs[p.before].append(p)
        for _ in range(len(sched.order) + 1):
            changed = False
            for a in sched.order:
                if a not in sched.unconstrained:
                    continue
                cands = [ls_h[p.after] - p.lag_days for p in succs[a] if p.after in ls_h]
                v = min(cands + [sched.horizon]) - acts[a].duration.nominal_days
                if ls_h.get(a) != v:
                    ls_h[a] = v
                    changed = True
            if not changed:
                break
    for a in sched.order:
        ls = ls_true[a] if ls_true[a] is not None else ls_h[a]
        sched.ls[a] = ls
        sched.lf[a] = ls + acts[a].duration.nominal_days
        sched.total_float[a] = ls - sched.es[a]


def _cpm(state: ProjectState, order: list[str]) -> Schedule:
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
    required = required_days(state)
    ls_true: dict[str, Optional[int]] = {}
    for a in reversed(order):
        cands = [ls_true[p.after] - p.lag_days for p in succs[a] if ls_true[p.after] is not None]  # type: ignore
        if a in required:
            cands.append(required[a])
        ls_true[a] = (min(cands) - acts[a].duration.nominal_days) if cands else None
    sched = Schedule(order=order, es=es, ef=ef, binding=binding, method="cpm")
    _finish_floats(state, sched, ls_true)
    return sched


def _tree_from_binding(state: ProjectState, sched: Schedule) -> None:
    acts = {a.id: a for a in state.activities}
    for a in sched.order:
        sched.tree[F(a)] = duration_constraints(state, acts[a])[1]
        kind, p = sched.binding[a]
        sched.tree[S(a)] = (precedence_constraint(state, p) if kind == "precedence"
                            else release_constraint(state, acts[a]))


def _rank(c: Constraint) -> int:
    """Preference among tight edges when building the binding tree (mirrors the CPM pass: release, then the
    first binding predecessor; a start pushed by its own finish or a finish pushed by a max lag last)."""
    if c.kind == "release" or (c.kind == "duration" and c.weight <= 0 and c.frm.endswith(".f")):
        return 0
    if c.kind == "precedence" and not is_max_lag_edge(c):
        return 1
    if c.kind == "duration":
        return 2
    return 3


def _general(state: ProjectState) -> Schedule:
    """Bellman-Ford schedule for any network (max lags, zero-length precedence cycles)."""
    g0 = network_constraints(state, include_deadlines=False)
    neg = find_negative_cycle(g0)
    if neg is not None:
        raise InherentContradiction(
            f"the network is contradictory without any deadline (cycle total {neg[1]}): no deadline "
            f"relaxation helps", neg[0], neg[1])
    nodes = _nodes(g0)
    if Z not in nodes:
        nodes.append(Z)
    to_z = _shortest_from(nodes, g0, Z, reverse=True)  # to_z[v] = d0(v, Z)
    assert to_z is not None
    order = _try_topo(state) or [a.id for a in state.activities]
    es = {a.id: -int(to_z[S(a.id)]) for a in state.activities}  # type: ignore[arg-type]
    ef = {a.id: -int(to_z[F(a.id)]) for a in state.activities}  # type: ignore[arg-type]
    # shortest-path tree towards Z, grown outward from Z over tight edges (acyclic by construction): each
    # step settles the nodes whose best tight edge into the settled set has the lowest rank
    out_edges: dict[str, list[tuple[int, Constraint]]] = {n: [] for n in nodes}
    for i, c in enumerate(g0):
        out_edges[c.frm].append((i, c))
    settled = {Z}
    tree: dict[str, Constraint] = {}
    while len(settled) < len(nodes):
        best: dict[str, tuple] = {}
        for v in nodes:
            if v in settled:
                continue
            for i, c in out_edges[v]:
                if c.to in settled and to_z[v] == to_z[c.to] + c.weight:  # type: ignore[operator]
                    key = (_rank(c), i)
                    if v not in best or key < best[v][0]:
                        best[v] = (key, c)
        if not best:  # pragma: no cover - every node reaches Z through its release edge
            raise RuntimeError("shortest-path tree construction did not converge")
        r = min(k[0] for k, _ in best.values())
        for v, (k, c) in best.items():
            if k[0] == r:
                tree[v] = c
                settled.add(v)
    # milestone-relative latest starts: LS_v = min_m R_m + d0(m.f, v.s)
    ls_true: dict[str, Optional[int]] = {a.id: None for a in state.activities}
    for act_id, r in required_days(state).items():
        d = _shortest_from(nodes, g0, F(act_id))
        assert d is not None
        for a in state.activities:
            x = d[S(a.id)]
            if x is not None:
                cur = ls_true[a.id]
                ls_true[a.id] = r + x if cur is None else min(cur, r + x)
    sched = Schedule(order=order, es=es, ef=ef, tree=tree, method="bf")
    prec_by_edge = {(S(p.after), F(p.before), -p.lag_days): p for p in state.precedences}
    for a in state.activities:
        c = tree[S(a.id)]
        if c.kind == "release":
            sched.binding[a.id] = ("release", None)
        elif c.kind == "precedence" and not is_max_lag_edge(c):
            sched.binding[a.id] = ("precedence", prec_by_edge[(c.frm, c.to, c.weight)])
        else:
            sched.binding[a.id] = ("other", c)
    _finish_floats(state, sched, ls_true)
    return sched


def earliest_finish(state: ProjectState, activity_id: str) -> int:
    return compute_schedule(state).ef[activity_id]


def _path_to_z(state: ProjectState, sched: Schedule, node: str) -> list[Constraint]:
    if not sched.tree:
        _tree_from_binding(state, sched)
    out: list[Constraint] = []
    v = node
    while v != Z:
        c = sched.tree[v]
        out.append(c)
        v = c.to
        if len(out) > 2 * len(sched.tree) + 2:  # pragma: no cover
            raise RuntimeError("binding tree has a cycle")
    return out


def chain_activities(sched: Schedule, activity_id: str, state: Optional[ProjectState] = None) -> list[str]:
    """Activities on the binding chain, first -> activity_id (those whose duration edge is on it)."""
    if not sched.tree and state is None:
        out = [activity_id]
        a = activity_id
        while sched.binding[a][0] == "precedence":
            a = sched.binding[a][1].before
            out.append(a)
        out.reverse()
        return out
    if not sched.tree:
        _tree_from_binding(state, sched)  # type: ignore[arg-type]
    out2: list[str] = []
    v = F(activity_id)
    while v != Z:
        c = sched.tree[v]
        if c.kind == "duration" and c.frm.endswith(".f") and c.frm[:-2] not in out2:
            out2.append(c.frm[:-2])
        v = c.to
    out2.reverse()
    return out2


def binding_chain(state: ProjectState, sched: Schedule, activity_id: str) -> list[Constraint]:
    """Constraints of the binding (critical) chain, reading order: release of the first activity, then
    alternating duration / precedence, ending with the duration of `activity_id`. Its weights sum to
    -EF(activity_id): it is the shortest path activity.f -> Z of G0, reversed for reading."""
    return list(reversed(_path_to_z(state, sched, F(activity_id))))


def infeasibility_cycle(state: ProjectState, sched: Schedule, m: Milestone,
                        day: Optional[int] = None) -> tuple[list[Constraint], int]:
    """The TIGHT cycle Z -deadline-> m.f -> ... -> Z. Total = required - earliest (= -Delta* when late)."""
    cycle = [deadline_constraint(state, m, day)] + _path_to_z(state, sched, F(m.activity))
    return cycle, sum(c.weight for c in cycle)


def schedule_rows(state: ProjectState, sched: Schedule) -> list[ScheduleRow]:
    acts = {a.id: a for a in state.activities}
    return [ScheduleRow(activity_id=a, name=acts[a].name, es=sched.es[a], ef=sched.ef[a], ls=sched.ls[a],
                        lf=sched.lf[a], total_float=sched.total_float[a]) for a in sched.order]


# --------------------------------------------------------------------------- minimum relaxation (A1)


def is_consistent(state: ProjectState, deadlines: Optional[dict[str, int]] = None) -> bool:
    return find_negative_cycle(network_constraints(state, deadlines=deadlines)) is None


def _relax_upper(state: ProjectState) -> int:
    """No earliest finish of a consistent network exceeds this: the longest path uses each positive edge at most
    once - every duration, positive min lag and negative max lag (B.s - A.f <= u < 0 pushes A.f to B.s - u) -
    after the latest floor."""
    return (sum(a.duration.nominal_days for a in state.activities)
            + sum(max(0, p.lag_days) for p in state.precedences)
            + sum(max(0, -p.max_lag_days) for p in state.precedences if getattr(p, "max_lag_days", None) is not None)
            + max([release_floor(a.release_day) for a in state.activities] + [0]))


def joint_relaxation_search(state: ProjectState, deadlines: dict[str, int]) -> int:
    """Smallest integer d >= 0 such that every deadline + d is consistent, by binary search (consistency is
    monotone in d) with a Bellman-Ford consistency check per step. Raises InherentContradiction if none."""
    def ok(d: int) -> bool:
        return is_consistent(state, {k: v + d for k, v in deadlines.items()})

    if ok(0):
        return 0
    lo, hi = 0, max(1, _relax_upper(state) - min(deadlines.values()) + 1)
    if not ok(hi):
        neg = find_negative_cycle(network_constraints(state, include_deadlines=False))
        raise InherentContradiction("no deadline relaxation is consistent", neg[0] if neg else None,
                                    neg[1] if neg else None)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if ok(mid) else (mid, hi)
    return hi


def minimum_relaxation(state: ProjectState, milestone_id: Optional[str] = None,
                       deadlines: Optional[dict[str, int]] = None) -> dict:
    """Delta* of one milestone, or the joint minimum uniform relaxation d* over `deadlines` (default: every
    milestone at its required day) when milestone_id is None.

    Returns {"inherent_contradiction": False, "delta": int, "per_milestone": {mid: {...}},
             "binding": [mids with Delta*_m == delta > 0], "schedule": earliest schedule (meets every R + delta),
             "search_delta": d found by binary search (joint only; equals delta)}
    per_milestone[m] = {"required_day", "earliest_day", "delta", "cycle": the tight cycle (list[Constraint],
                        empty when delta == 0), "cycle_total": -delta or None}.
    G0 contradictory: {"inherent_contradiction": True, "delta": None, "cycle": [...], "cycle_total": int, ...}.
    """
    try:
        sched = compute_schedule(state)
    except InherentContradiction as e:
        return {"inherent_contradiction": True, "delta": None, "cycle": e.cycle, "cycle_total": e.total,
                "per_milestone": {}, "binding": [], "schedule": None}
    if deadlines is None:
        deadlines = {m.id: m.required_day for m in state.milestones}
    if milestone_id is not None:
        deadlines = {milestone_id: deadlines.get(milestone_id, state.milestone(milestone_id).required_day)}
    per: dict[str, dict] = {}
    for mid, day in deadlines.items():
        m = state.milestone(mid)
        ef = sched.ef[m.activity]
        delta = max(0, ef - day)
        cyc: list[Constraint] = []
        tot: Optional[int] = None
        if delta > 0:
            cyc, tot = infeasibility_cycle(state, sched, m, day)
            if tot != -delta:  # pragma: no cover - would contradict the shortest-path argument
                raise RuntimeError(f"tight cycle weight {tot} != -Delta* {-delta}")
        per[mid] = {"required_day": day, "earliest_day": ef, "delta": delta, "cycle": cyc, "cycle_total": tot}
    delta = max([v["delta"] for v in per.values()] + [0])
    out = {"inherent_contradiction": False, "delta": delta, "per_milestone": per,
           "binding": [k for k, v in per.items() if v["delta"] == delta and delta > 0],
           "schedule": sched.as_dict()}
    if milestone_id is None and deadlines:
        found = joint_relaxation_search(state, deadlines)
        if found != delta:  # pragma: no cover - would contradict the least-solution argument
            raise RuntimeError(f"joint relaxation: binary search {found} != max Delta*_m {delta}")
        out["search_delta"] = found
    return out


# --------------------------------------------------------------------------- levers


def lever_effects(lv) -> list[tuple[str, int]]:
    """(target, days) pairs of a lever: the primary target plus schema-v2 `effects` (same kind)."""
    out = [(lv.target, int(lv.effect_days))]
    for t, d in getattr(lv, "effects", None) or []:
        out.append((t, int(d)))
    return out


def apply_levers(state: ProjectState, levers: Iterable[Union[str, Lever]]) -> ProjectState:
    """Return a deep copy of `state` with the levers applied. Never mutates `state`.
    shorten: duration -> max(0, duration - days); advance_release: release -> release - days (no effect on an
    activity without a release day; nothing starts before day 0 anyway). Several levers on one activity add."""
    new = state.model_copy(deep=True)
    acts = {a.id: a for a in new.activities}
    total: dict[tuple[str, str], int] = {}
    for lv in levers:
        if isinstance(lv, str):
            lv = state.lever(lv)
        if lv.kind not in ("shorten", "advance_release"):  # pragma: no cover
            raise ValueError(f"unknown lever kind {lv.kind}")
        for target, days in lever_effects(lv):
            if target not in acts:
                raise KeyError(f"lever {lv.id} targets unknown activity {target}")
            total[(lv.kind, target)] = total.get((lv.kind, target), 0) + days
    for (kind, target), days in total.items():  # effects on one activity add up, then the floor applies
        a = acts[target]
        if kind == "shorten":
            a.duration.nominal_days = max(0, a.duration.nominal_days - days)
        elif a.release_day is not None:
            a.release_day = a.release_day - days
    return new
