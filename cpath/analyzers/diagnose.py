"""diagnose: earliest finish, slip (Delta*), binding chain and checkable certificates for every milestone.

Result = DiagnoseResult (milestones, schedule) plus:
    relaxation        {milestone: min_relaxation certificate}  (tight cycle + schedule at R + Delta*)
    joint_relaxation  min_relaxation certificate for all deadlines relaxed together (d* = max Delta*_m,
                      found independently by binary search)
    conflicts         up to 5 edge-disjoint negative cycles of the network with deadlines (independent
                      contradictions; witnesses only, their weights are not Delta*)
    unconstrained     activities with no path to any milestone deadline (LS = +inf; their schedule rows show
                      slack to the horizon and carry unconstrained: true)
    inherent_contradiction  (only when the network has no schedule even without deadlines) - then there is no
                      Delta*, milestones/schedule are empty and needs_human is set.
"""
from __future__ import annotations

from typing import Optional

from cpath.engine import certs, stn
from cpath.engine.checker import verify_any, verify_certificate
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
    if earliest > required:
        cert = certs.tight_cycle(state, sched, m, day)  # weight exactly required - earliest = -Delta*
    else:
        cert = Certificate(
            kind="feasible",
            claim=f"The earliest schedule finishes {m.id} on day {earliest} <= {required} {{milestone: {m.id}}}",
            constraints=[stn.deadline_constraint(state, m, day)], schedule=sched.as_dict())
    return MilestoneStatus(milestone_id=m.id, required_day=required, earliest_day=earliest,
                           slip_days=max(0, earliest - required), feasible=earliest <= required,
                           binding_chain=chain, certificate=cert)


def _unsupported(state: ProjectState) -> list[str]:
    out = []
    for a in state.activities:
        if getattr(a, "modes", None):
            out.append(f"{a.id} has alternative execution modes (not modelled)")
        if getattr(a, "windows", None):
            out.append(f"{a.id} has booking windows (window snapping not modelled by the deterministic engine)")
    return out


class DiagnoseAnalyzer:
    name = "diagnose"
    description = ("Compute each milestone's earliest finish, days late, binding (critical) chain and per-activity "
                   "float, with a machine-checkable certificate (negative cycle if late, schedule if on time) and a "
                   "minimum-relaxation certificate.")
    needs: set[str] = set()

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        try:
            sched = stn.compute_schedule(state)
        except stn.PrecedenceCycleError as e:
            cert = certs.inherent_contradiction(e.cycle, e.total)
            confl = certs.conflicts(state, None)
            checks = [verify_any(cert, state)] + [verify_any(c, state) for c in confl]
            result = DiagnoseResult(milestones=[], schedule=[]).model_dump()
            result.update(inherent_contradiction=cert.model_dump(), conflicts=[c.model_dump() for c in confl],
                          relaxation={}, joint_relaxation=None, unconstrained=[])
            return Envelope(run_id=new_run_id(), analyzer=self.name, result=result, needs_human=True,
                            reason=f"inherent contradiction (no Delta*: no deadline relaxation helps): {e}",
                            checks=checks, sources=_dedupe_sources(e.cycle))
        statuses = [milestone_status(state, sched, m) for m in state.milestones]
        rows = [r.model_dump() for r in stn.schedule_rows(state, sched)]
        for r in rows:
            r["unconstrained"] = r["activity_id"] in sched.unconstrained
        result = DiagnoseResult(milestones=statuses, schedule=stn.schedule_rows(state, sched)).model_dump()
        result["schedule"] = rows
        chains = [c for s in statuses for c in s.binding_chain]
        checks = [verify_certificate(s.certificate, state) for s in statuses]
        for s, v in zip(statuses, checks):
            v.check = f"{v.check}:{s.milestone_id}"
        relax = {}
        for m in state.milestones:
            rc = certs.relaxation(state, m.id)
            relax[m.id] = rc.model_dump()
            v = verify_any(rc, state)
            v.check = f"{v.check}:{m.id}"
            checks.append(v)
        joint = certs.relaxation(state, None) if state.milestones else None
        if joint is not None:
            v = verify_any(joint, state)
            v.check = f"{v.check}:joint"
            checks.append(v)
        confl = certs.conflicts(state, None)
        for i, c in enumerate(confl):
            v = verify_any(c, state)
            v.check = f"{v.check}:conflict{i + 1}"
            checks.append(v)
        result.update(relaxation=relax, joint_relaxation=joint.model_dump() if joint else None,
                      conflicts=[c.model_dump() for c in confl], unconstrained=sorted(sched.unconstrained))
        failed = [v for v in checks if not v.passed]
        unsupported = _unsupported(state)
        reason = None
        if failed:
            reason = "certificate check failed: " + "; ".join(v.detail for v in failed)
        elif unsupported:
            reason = "unsupported: " + "; ".join(unsupported)
        return Envelope(
            run_id=new_run_id(), analyzer=self.name, result=result,
            sources=_dedupe_sources(chains), confidence=_min_confidence(state, chains),
            needs_human=bool(failed) or bool(unsupported), reason=reason, checks=checks,
            assumptions=["deterministic nominal durations",
                         "float is relative to milestone required days; activities with no path to a milestone "
                         "are unconstrained"])


register_analyzer(DiagnoseAnalyzer())
