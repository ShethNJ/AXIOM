"""Certificate builders (solver side). The formats and their verifiers live in cpath.engine.checker, which
never imports this module or the solver; every builder here produces something checker.verify_any accepts.

    tight_cycle(state, sched, m, day)                  -> Certificate(kind="infeasible")   (weight -Delta*)
    feasible_schedule(state, sched, deadlines, ...)    -> Certificate(kind="feasible")
    inherent_contradiction(cycle, total)               -> Certificate(kind="infeasible", claim has {inherent})
    relaxation(state, milestone_id | None, ...)        -> RelaxationCertificate (kind="min_relaxation")
    zero_impact(state, m, lever_ids, old, new_sched)   -> Certificate(kind="zero_impact")
    conflicts(state, deadlines=None, k=5)              -> list[Certificate(kind="infeasible")] (edge-disjoint)
"""
from __future__ import annotations

from typing import Iterable, Optional

from cpath.engine import stn
from cpath.engine.checker import RelaxationCertificate
from cpath.schemas import Certificate, Constraint, Milestone, ProjectState


def levers_tag(lever_ids: Iterable[str]) -> str:
    return "{levers: " + ", ".join(lever_ids) + "}"


def tight_cycle(state: ProjectState, sched: stn.Schedule, m: Milestone, day: Optional[int] = None,
                lever_ids: Iterable[str] = ()) -> Certificate:
    required = m.required_day if day is None else day
    earliest = sched.ef[m.activity]
    cycle, total = stn.infeasibility_cycle(state, sched, m, day)
    path = " -> ".join(f"{a}({sched.ef[a] - sched.es[a]})" for a in stn.chain_activities(sched, m.activity, state))
    tag = f" {levers_tag(lever_ids)}" if lever_ids else ""
    return Certificate(
        kind="infeasible",
        claim=(f"{m.id} cannot finish by day {required}: the chain {path} needs {earliest} days "
               f"{{milestone: {m.id}}}{tag}"),
        constraints=cycle, total=total)


def feasible_schedule(state: ProjectState, sched: stn.Schedule, deadlines: dict[str, int], claim: str
                      ) -> Certificate:
    return Certificate(kind="feasible", claim=claim,
                       constraints=[stn.deadline_constraint(state, state.milestone(mid), day)
                                    for mid, day in deadlines.items()],
                       schedule=sched.as_dict())


def inherent_contradiction(cycle: list[Constraint], total: Optional[int]) -> Certificate:
    return Certificate(
        kind="infeasible",
        claim=(f"The network is contradictory without any deadline (cycle total {total}): no deadline "
               f"relaxation and no recovery lever that only shortens work can fix it {{inherent}}"),
        constraints=cycle, total=total)


def relaxation(state: ProjectState, milestone_id: Optional[str] = None,
               deadlines: Optional[dict[str, int]] = None, lever_ids: Iterable[str] = ()
               ) -> Optional[RelaxationCertificate]:
    """min_relaxation certificate (tight cycle + schedule at R + delta). None if G0 is contradictory."""
    lever_ids = list(lever_ids)
    st = stn.apply_levers(state, lever_ids) if lever_ids else state
    r = stn.minimum_relaxation(st, milestone_id, deadlines)
    if r["inherent_contradiction"]:
        return None
    per = r["per_milestone"]
    delta = r["delta"]
    cycle: list[Constraint] = []
    if delta > 0:
        cycle = per[r["binding"][0]]["cycle"]
    scope = (f"{milestone_id}" if milestone_id else
             f"all {len(per)} milestone deadline{'s' if len(per) != 1 else ''} relaxed together")
    if delta > 0:
        b = r["binding"][0]
        claim = (f"Minimum relaxation for {scope}: {delta} days. The chain to {b} needs "
                 f"{per[b]['earliest_day']} days against day {per[b]['required_day']} (cycle weight {-delta}); "
                 f"the earliest schedule meets every deadline + {delta}.")
    else:
        claim = f"No relaxation needed for {scope}: the earliest schedule meets every deadline."
    if lever_ids:
        claim += f" {levers_tag(lever_ids)}"
    return RelaxationCertificate(claim=claim, deadlines={k: v["required_day"] for k, v in per.items()},
                                 delta=delta, cycle=cycle, schedule=r["schedule"], levers=lever_ids)


def zero_impact(state: ProjectState, m: Milestone, lever_ids: list[str], old_finish: int,
                new_sched: stn.Schedule, claim: str) -> Certificate:
    """Zero-impact proof. Includes the binding chain under the levers when it avoids every edge the levers
    change (then the chain alone bounds the new finish from below by the old one)."""
    new_state = stn.apply_levers(state, lever_ids)
    chain = stn.binding_chain(new_state, new_sched, m.activity)
    changed = {(t, state.lever(l).kind) for l in lever_ids for t, _ in stn.lever_effects(state.lever(l))}
    touched = any((c.kind == "duration" and (c.frm[:-2], "shorten") in changed)
                  or (c.kind == "release" and (c.frm[:-2], "advance_release") in changed) for c in chain)
    length = -sum(c.weight for c in chain)
    # constraints are re-derived by the checker from the state WITH the levers: keep sources of the base data
    keep = chain if (not touched and length == old_finish) else []
    return Certificate(kind="zero_impact", claim=claim, constraints=keep, schedule=new_sched.as_dict())


def conflicts(state: ProjectState, deadlines: Optional[dict[str, int]] = None, k: int = 5) -> list[Certificate]:
    """Up to k edge-disjoint negative cycles of the network with deadlines (each an independent
    contradiction). These are witnesses of infeasibility; their weights are NOT Delta* (see relaxation)."""
    cons = stn.network_constraints(state, deadlines=deadlines)
    out = []
    for cycle, total in stn.find_conflicts(cons, k):
        has_deadline = any(c.kind == "deadline" for c in cycle)
        names = sorted({c.to[:-2] for c in cycle if c.kind == "deadline"})
        what = (f"deadline on {', '.join(names)}" if has_deadline else "the network itself {inherent}")
        out.append(Certificate(kind="infeasible", constraints=cycle, total=total,
                               claim=f"Conflict ({len(cycle)} constraints, total {total}) involving {what}"))
    return out
