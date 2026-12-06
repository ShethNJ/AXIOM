"""Monitor specialist (objective monitor): evaluate typed Triggers over the current project state and, when one
fires, re-plan (cheapest certified recovery) - the new plan has a new fingerprint, so any approval given for
the previous plan no longer applies (approvals are bound to the plan hash by the runtime).

Metrics per milestone (computed here with the engines; compared by cpath.ir.evaluate, no eval()):
    float_days          required day - earliest finish (deterministic; negative = late)
    p_on_time           modelled P(on time), Monte Carlo (stochastic engine, 2000 samples, seed 0)
    expected_days_late  modelled E[days late], same sample
    cost_to_target      price of the cheapest certified lever set meeting the required day (0 if on time);
                        unknown when no lever set reaches it
A metric that cannot be computed makes the trigger "unknown" and the job is handed to a human.
"""
from __future__ import annotations

from typing import Optional

from cpath.engine import optimize, stn
from cpath.ir.evaluate import TriggerError, evaluate
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import Envelope, JobProgram, ProjectState, Trigger
from cpath.specialists.common import digest, logged, needs_human, prims

N, SEED = 2000, 0


def plan_fingerprint(state: ProjectState, lever_ids: list[str]) -> str:
    """What an approval binds to: the lever set, its prices on the decision day and the belief version."""
    ids = sorted(lever_ids)
    return digest({"levers": ids, "prices": [optimize.lever_price(state.lever(i), state.today) for i in ids],
                   "today": state.today, "belief_version": getattr(state, "belief_version", 0)})


def metrics(state: ProjectState, milestone_id: str, needed: set[str]) -> tuple[dict, dict]:
    m = state.milestone(milestone_id)
    out: dict = {}
    notes: dict = {}
    sched = stn.compute_schedule(state)
    if "float_days" in needed:
        out["float_days"] = m.required_day - sched.ef[m.activity]
    if needed & {"p_on_time", "expected_days_late"}:
        from cpath.engine import stochastic as sto

        why = sto.unsupported(state)
        if why:
            notes["p_on_time"] = notes["expected_days_late"] = "; ".join(why)
            out["p_on_time"] = out["expected_days_late"] = None
        else:
            ss = sto.sample(state, N, SEED)
            st = sto.milestone_stats(ss.finish[m.id], m.required_day, violated=ss.violated)
            out["p_on_time"], out["expected_days_late"] = st["p_on_time"], st["expected_days_late"]
            notes["p_on_time"] = f"modelled, {N} samples, seed {SEED}, 95% CI {st.get('p_on_time_ci95')}"
    if "cost_to_target" in needed:
        res = optimize.optimize(state, {m.id: m.required_day})
        out["cost_to_target"] = res["cost_usd"] if res["status"] == "optimal" else None
        if res["status"] != "optimal":
            notes["cost_to_target"] = f"no lever set reaches day {m.required_day} ({res['status']})"
    return out, notes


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
        rows, all_metrics = [], {}
        for t in trigs:
            if t.milestone not in known:
                return needs_human(self.name, f"trigger on unknown milestone {t.milestone}")
            try:
                vals, notes = metrics(state, t.milestone, {t.metric})
                r = evaluate(t, vals).as_dict()
            except TriggerError as e:
                return needs_human(self.name, f"trigger rejected: {e}")
            r["note"] = notes.get(t.metric, "")
            rows.append(r)
            all_metrics.setdefault(t.milestone, {}).update(vals)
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
