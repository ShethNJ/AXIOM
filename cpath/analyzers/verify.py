"""verify (F1-F3): which facts can change today's decision, what resolving each one is worth (EVPI, in USD, the
same loss as risk and ask), which verification is worth its cost and delay, and the mandatory floor (F2).

Readings come from Fact.alternatives, the uncertain durations and shared factors of the risk model, and the
evidence compiler's ambiguous claims (matched to facts by document span). See cpath.engine.verify_alloc.
`demo_properties(result)` returns the facts behind DEMO_SPEC property 11 for demo-verify.
"""
from __future__ import annotations

from typing import Optional

from cpath.checkers import verify_checks as vc
from cpath.engine import verify_alloc as va
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import Envelope, JobProgram, ProjectState


def demo_properties(result: dict) -> dict:
    return va.demo_properties(result)


def _evidence(state: ProjectState) -> tuple[Optional[dict], Optional[str]]:
    try:
        from cpath.evidence.analyzer import EvidenceAnalyzer

        return EvidenceAnalyzer().run(state).result, None
    except Exception as e:  # noqa: BLE001 - reported, never hidden
        return None, f"evidence compiler unavailable ({type(e).__name__}: {e}); only facts on record were valued"


class VerifyAnalyzer:
    name = "verify"
    description = ("Decision-critical verification: for every fact with more than one possible reading (ambiguous "
                   "dates, uncertain durations, shared risk factors), the value in dollars of knowing which reading "
                   "is true (EVPI against today's plan), the verification ladder (code check, second-model re-read, "
                   "ask a stakeholder) with each method's net value after its cost and delay, the facts that cannot "
                   "change today's decision (skipped), and the mandatory-verification floor.")
    needs: set[str] = set()

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        ev, ev_note = _evidence(state)
        res = va.analyse(state, job=job, evidence=ev)
        if res.get("status") != "ok":
            return Envelope(run_id=new_run_id(), analyzer=self.name, result=res, confidence=0.0, needs_human=True,
                            reason=res.get("reason"))
        if ev_note:
            res["assumptions"].append(ev_note)
        plan = (res.get("todays_plan") or {}).get("lever_ids") or []
        req = va.required_verifications(state, plan)
        res["todays_plan"]["required_verifications"] = req
        res["demo_properties"] = demo_properties(res)

        checks = [vc.check_evpi_arithmetic(res), vc.check_unlinked_zero(state, res),
                  vc.check_mandatory_floor(state, plan, req)]
        indep = vc.check_evpi_independent(state, res)
        if indep is not None:
            checks.append(indep)
        else:
            res["assumptions"].append("EVPI not re-derived independently (structure or size outside the "
                                      "independent checker); arithmetic checks only.")

        known = {f.id: f for f in state.facts}
        fids = [x["fact_id"] for x in res["items"] if x["fact_id"] in known]
        dc = (res.get("delay_loss") or {}).get("source", "")
        if dc.startswith("fact:"):
            fids.append(dc.split(":", 1)[1])
        srcs = [known[f].source for f in dict.fromkeys(fids) if f in known]
        confs = [known[f].confidence for f in dict.fromkeys(fids) if f in known and f in res["critical"]]
        failed = [c for c in checks if not c.passed]
        reasons = []
        if res.get("needs_human"):
            reasons.append(res.get("reason"))
        if req:
            reasons.append(f"today's plan depends on {len(req)} mandatory fact(s) not yet verified")
        if failed:
            reasons.append("check failed: " + "; ".join(c.detail for c in failed))
        return Envelope(run_id=new_run_id(), analyzer=self.name, result=res,
                        sources=list({(s.doc_id, s.start, s.end): s for s in srcs}.values()),
                        confidence=min(confs) if confs else 1.0, needs_human=bool(reasons),
                        reason="; ".join(r for r in reasons if r) or None, checks=checks,
                        assumptions=res["assumptions"])


register_analyzer(VerifyAnalyzer())
