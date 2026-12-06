"""diagnose: earliest finish, slip, binding chain and a checkable certificate for every milestone."""
from __future__ import annotations

from typing import Optional

from cpath.engine import stn
from cpath.engine.checker import verify_certificate
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import (Certificate, Constraint, DiagnoseResult, Envelope, JobProgram, MilestoneStatus,
                           ProjectState, SourceRef)


def _dedupe_sources(constraints: list[Constraint]) -> list[SourceRef]:
    out: list[SourceRef] = []
    seen = set()
    for c in constraints:
        for s in c.sources:
            k = (s.doc_id, s.start, s.end)
            if k not in seen:
                seen.add(k)
                out.append(s)
    return out


def _min_confidence(state: ProjectState, constraints: list[Constraint]) -> float:
    keys = {(s.doc_id, s.start, s.end) for c in constraints for s in c.sources}
    confs = [f.confidence for f in state.facts if (f.source.doc_id, f.source.start, f.source.end) in keys]
    return min(confs) if confs else 1.0


def milestone_status(state: ProjectState, sched: stn.Schedule, m, day: Optional[int] = None) -> MilestoneStatus:
    required = m.required_day if day is None else day
    earliest = sched.ef[m.activity]
    chain = stn.binding_chain(state, sched, m.activity)
    path = " -> ".join(f"{a}({sched.ef[a] - sched.es[a]})" for a in stn.chain_activities(sched, m.activity))
    if earliest > required:
        cycle, total = stn.infeasibility_cycle(state, sched, m, day)
        cert = Certificate(
            kind="infeasible",
            claim=(f"{m.id} cannot finish by day {required}: the chain {path} needs {earliest} days "
                   f"{{milestone: {m.id}}}"),
            constraints=cycle, total=total)
    else:
        cert = Certificate(
            kind="feasible",
            claim=f"The earliest schedule finishes {m.id} on day {earliest} <= {required} {{milestone: {m.id}}}",
            constraints=[stn.deadline_constraint(state, m, day)], schedule=sched.as_dict())
    return MilestoneStatus(milestone_id=m.id, required_day=required, earliest_day=earliest,
                           slip_days=max(0, earliest - required), feasible=earliest <= required,
                           binding_chain=chain, certificate=cert)


class DiagnoseAnalyzer:
    name = "diagnose"
    description = ("Compute each milestone's earliest finish, days late, binding (critical) chain and per-activity "
                   "float, with a machine-checkable certificate (negative cycle if late, schedule if on time).")
    needs: set[str] = set()

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        sched = stn.compute_schedule(state)
        statuses = [milestone_status(state, sched, m) for m in state.milestones]
        result = DiagnoseResult(milestones=statuses, schedule=stn.schedule_rows(state, sched))
        chains = [c for s in statuses for c in s.binding_chain]
        checks = [verify_certificate(s.certificate, state) for s in statuses]
        for s, v in zip(statuses, checks):
            v.check = f"{v.check}:{s.milestone_id}"
        failed = [v for v in checks if not v.passed]
        return Envelope(
            run_id=new_run_id(), analyzer=self.name, result=result.model_dump(),
            sources=_dedupe_sources(chains), confidence=_min_confidence(state, chains),
            needs_human=bool(failed),
            reason=("certificate check failed: " + "; ".join(v.detail for v in failed)) if failed else None,
            checks=checks)


register_analyzer(DiagnoseAnalyzer())
