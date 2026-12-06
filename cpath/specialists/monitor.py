"""Monitor specialist (objective monitor): evaluate typed Triggers over the current project state and, when one
fires, re-plan (cheapest certified recovery). The re-plan has a new plan hash, so approvals given for the
previous plan no longer apply (the runtime binds approvals to cpath.runtime.approvals.plan_hash).

One trigger semantics: metric values come from cpath.runtime.monitor.METRICS (float_days from diagnose,
p_on_time / expected_days_late from the risk analyzer's modelled no-lever statistics, cost_to_target from
recover), compared by cpath.ir.evaluate (no eval()). Fail closed: a metric that cannot be evaluated, or
cost_to_target when no lever set reaches the target, is "unknown" and the job is handed to a human.
"""
from __future__ import annotations

from typing import Optional

from cpath.ir.evaluate import TriggerError, evaluate_on_state
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import Envelope, JobProgram, ProjectState, Trigger
from cpath.specialists.common import logged, needs_human, prims


def plan_fingerprint(state: ProjectState, lever_ids: list[str], program: Optional[JobProgram] = None) -> str:
    """The runtime's plan hash of a lever plan (program, levers, prices on the decision day, lever facts,
    belief version): what an approval binds to."""
    from cpath.runtime.approvals import plan_contents, plan_hash

    ids = sorted(lever_ids)
    facts = [f for i in ids for f in state.lever(i).fact_ids]
    prog = program or JobProgram(job_id="monitor-replan", raw_text="re-plan", objective="min_cost")
    return plan_hash(plan_contents(state, prog, [], lever_ids=ids, fact_ids=facts))


class MonitorSpecialist:
    name = "monitor"
    description = ("Evaluate typed triggers (P(on time), float, expected days late, cost to target) on the current "
                   "project state; when one fires, re-plan and report that approvals of the old plan are void.")
    needs: set[str] = set()

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        return logged(self.name, lambda: self._run(state, job), state, job)

    def _run(self, state: ProjectState, job: Optional[JobProgram]) -> Envelope:
        trigs = prims(job, Trigger)
        if not trigs:
            return needs_human(self.name, "monitor job without a trigger: say what to watch (e.g. 'P(on time) "
                                          "below 80%')")
        known = {m.id for m in state.milestones}
        rows, all_metrics, cache = [], {}, {}
        for t in trigs:
            if t.milestone not in known:
                return needs_human(self.name, f"trigger on unknown milestone {t.milestone}")
            try:
                r = evaluate_on_state(t, state, cache).as_dict()
            except TriggerError as e:
                return needs_human(self.name, f"trigger rejected: {e}")
            r["note"] = ("modelled under the stated synthetic distributions (risk analyzer, no levers)"
                         if t.metric in ("p_on_time", "expected_days_late") else "")
            rows.append(r)
            all_metrics.setdefault(t.milestone, {})[t.metric] = r["value"]
        fired = [r for r in rows if r["status"] == "fired"]
        unknown = [r for r in rows if r["status"] == "unknown"]
        result: dict = {"triggers": rows, "fired": bool(fired), "metrics": all_metrics, "replan": None,
                        "decision_day": state.today}
        reason = None
        if unknown:
            reason = "trigger could not be evaluated: " + "; ".join(r["detail"] + (f" ({r['note']})" if r["note"] else "")
                                                                   for r in unknown)
        elif fired:
            from cpath import registry

            registry.load_plugins()
            env = registry.ANALYZERS["recover"].run(state, None)
            bp = env.result.get("best_plan")
            result["replan"] = {
                "lever_ids": (bp or {}).get("lever_ids"), "cost_usd": (bp or {}).get("cost_usd"),
                "new_earliest_day": (bp or {}).get("new_earliest_day"), "status": env.result.get("status"),
                "plan_fingerprint": plan_fingerprint(state, (bp or {}).get("lever_ids") or []),
                "plan_hash_kind": "cpath.runtime.approvals.plan_hash",
                "reason": env.reason}
            result["approval_note"] = ("a trigger fired: the re-plan needs a new approval; approvals bound to "
                                       "another plan fingerprint are void")
            reason = "trigger fired: " + "; ".join(r["detail"] for r in fired) + ". Re-plan needs approval."
        return Envelope(run_id=new_run_id(), analyzer=self.name, result=result, needs_human=bool(fired or unknown),
                        reason=reason, assumptions=["modelled probabilities under the stated synthetic distributions"])


def approval_still_valid(approved_fingerprint: str, monitor_result: dict) -> bool:
    """For the runtime: an approval stays valid only if no re-plan happened or the re-plan is the same plan."""
    rp = monitor_result.get("replan")
    return rp is None or rp.get("plan_fingerprint") == approved_fingerprint


register_analyzer(MonitorSpecialist())
