"""risk (V1): modeled P(on time), P50/P90, expected days late, and the cheapest lever set reliable at a target.

Target: the job's Probability primitive, else a fact {"kind": "reliability_target", "milestone", "minimum"}.
Delay cost: the job's DelayCost primitive, else a fact {"kind": "delay_cost", "milestone", "usd_per_day"}.
Delay loss is piecewise linear (rate, optional cap_usd, optional LD steps; see chance.DelayLoss).
`demo_properties(result)` returns the facts behind DEMO_SPEC properties 9 and 12 for demo-verify.
Every displayed number is in Envelope.result. All probabilities are MODELED (synthetic distributions) and are
the reliability of a FIXED lever set bought today, not of an adaptive policy.
"""
from __future__ import annotations

from typing import Optional

from cpath.analyzers.recover import best_plan as det_best_plan
from cpath.checkers.risk_checks import check_probability
from cpath.engine import chance
from cpath.engine import stochastic as st
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import Budget, Deadline, Envelope, JobProgram, Probability, ProjectState, Verdict

N_SEARCH = 2000
N_VALID = 10000
SEED = 0


def _fact_value(state: ProjectState, kind: str, milestone: Optional[str] = None):
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == kind and (milestone is None or v.get("milestone") == milestone):
            return f, v
    return None, None


def _target(state: ProjectState, job: Optional[JobProgram]):
    prim = next((p for p in (job.constraints if job else []) if isinstance(p, Probability)), None)
    if prim is not None:
        return prim.milestone, float(prim.minimum), "job", None
    f, v = _fact_value(state, "reliability_target")
    if v is not None:
        return v.get("milestone"), float(v.get("minimum")), "fact", f.id
    return None, None, None, None


def _plan_stats(state, m, draws, ids, cost, net, loss=None, required: Optional[int] = None) -> dict:
    """Reliability numbers against `required` (the job deadline if one was given, else the contract day);
    the delay loss is contractual, so it is always measured against the milestone's contract required day."""
    required = m.required_day if required is None else required
    fin, _, viol = st.forward(state, draws.base, ids, net)
    nom, _ = st.finish_days(state, net.nominal[None, :], ids, net)
    out = {"lever_ids": list(ids), "cost_usd": float(cost), "new_earliest_day": int(nom[m.id][0]),
           **st.milestone_stats(fin[m.id], required, draws.weights, violated=viol),
           "required_day": required,
           "sample": {"seed": draws.seed, "stream": draws.stream, "n": draws.n}}
    if loss is not None:
        ls = st.milestone_stats(fin[m.id], m.required_day, draws.weights, violated=viol, loss=loss)
        out["expected_loss_usd"] = ls["expected_loss_usd"]
        out["expected_loss_ci95"] = ls.get("expected_loss_ci95")
        out["expected_total_loss_usd"] = (None if ls["expected_loss_usd"] is None
                                          else out["cost_usd"] + ls["expected_loss_usd"])
    return out


def _job_deadline(job: Optional[JobProgram], milestone: str) -> Optional[int]:
    """The job's Deadline day for this milestone (the composite compiler emits day - buffer); the earliest if
    several are given."""
    days = [p.day for p in (job.constraints if job else []) if isinstance(p, Deadline) and p.milestone == milestone]
    return min(days) if days else None


def demo_properties(result: dict) -> dict:
    """Facts behind DEMO_SPEC properties 9 and 12, read from a risk Envelope.result (no recomputation).
    (9)  the deterministically feasible plan has modeled P(on time) < 0.70 and the cheapest plan accepted at the
         target is a different lever set.
    (12) some validated candidate has a point estimate (search or validation) >= target but a validated lower
         bound < target, and is reported "not accepted"."""
    det = result.get("deterministic_plan") or {}
    best = result.get("best_plan") or {}
    minimum = result.get("minimum")
    p9 = {"deterministic_lever_ids": det.get("lever_ids"), "deterministic_p_on_time": det.get("p_on_time"),
          "reliable_lever_ids": best.get("lever_ids"), "reliable_p_on_time_lcb": best.get("p_on_time_lcb")}
    p9["holds"] = bool(det and best and det.get("p_on_time") is not None and det["p_on_time"] < 0.70
                       and sorted(det["lever_ids"]) != sorted(best["lever_ids"]))
    claims = ((result.get("chance") or {}).get("claims")) or []
    hits = [{"lever_ids": c["lever_ids"], "cost_usd": c["cost_usd"], "p_on_time_search": c["p_on_time_search"],
             "p_hat_validation": c["validation"]["p_hat"], "lcb": c["validation"]["lcb"],
             "p_on_time_exact": c.get("p_on_time_exact"), "verdict": c.get("verdict")}
            for c in claims if minimum is not None and not c["passed"]
            and max(c["p_on_time_search"], c["validation"]["p_hat"]) >= minimum and c["validation"]["lcb"] < minimum]
    p12 = {"holds": bool(hits), "not_accepted": hits,
           "claims": [{"lever_ids": c["lever_ids"], "cost_usd": c["cost_usd"],
                       "p_on_time_search": c["p_on_time_search"], "p_hat_validation": c["validation"]["p_hat"],
                       "lcb": c["validation"]["lcb"], "p_on_time_exact": c.get("p_on_time_exact"),
                       "verdict": c.get("verdict")} for c in claims]}
    return {"9": p9, "12": p12}


class RiskAnalyzer:
    name = "risk"
    description = ("Modeled schedule risk under the stated duration distributions: P(on time) with a 95% lower "
                   "bound, P50/P90 finish days and expected days late per milestone; the cheapest lever set whose "
                   "modeled P(on time) meets a target (validated on independent samples); the cost-vs-reliability "
                   "frontier; and the minimum expected-loss lever set when a delay cost is known.")
    needs: set[str] = {"durations.outcomes"}

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        problems = st.unsupported(state, job)
        srcs, confs = self._sources(state)
        if problems:
            return Envelope(run_id=new_run_id(), analyzer=self.name, confidence=0.0, needs_human=True,
                            reason="unsupported input for the risk model: " + "; ".join(problems),
                            result={"label": "modeled", "unsupported": problems}, sources=srcs)
        net = st._net(state)
        ms_id, minimum, tsrc, tfact = _target(state, job)
        if ms_id is None:
            sched_late = [m for m in state.milestones]
            ms_id = sched_late[0].id if sched_late else None
        if ms_id is None:
            return Envelope(run_id=new_run_id(), analyzer=self.name, confidence=0.0, needs_human=True,
                            reason="project has no milestones", result={"label": "modeled"})
        m = state.milestone(ms_id)
        job_day = _job_deadline(job, m.id)
        required = m.required_day if job_day is None else job_day
        budget = next((p for p in (job.constraints if job else []) if isinstance(p, Budget)), None)
        max_usd = budget.max_usd if budget else None
        dl, dprobs = chance.delay_loss_from(state, job, m.id)
        if dprobs:
            return Envelope(run_id=new_run_id(), analyzer=self.name, confidence=0.0, needs_human=True,
                            reason="unsupported delay cost: " + "; ".join(dprobs),
                            result={"label": "modeled", "unsupported": dprobs, "milestone_id": m.id}, sources=srcs)
        usd_day = dl.usd_per_day if dl is not None else None
        dsrc = None if dl is None else ("job" if dl.source == "job" else "fact")
        dfact = dl.source.split(":", 1)[1] if dl is not None and dl.source.startswith("fact:") else None
        for fid in (tfact, dfact):
            if fid:
                f = state.fact(fid)
                srcs.append(f.source)
                confs.append(f.confidence)

        report = st.draw(state, N_VALID, SEED, chance.REPORT_STREAM)
        nominal = _plan_stats(state, m, report, [], 0.0, net, dl, required)
        rep = st.evaluate(state, report, [], net)
        days = {mm.id: (required if mm.id == m.id else (_job_deadline(job, mm.id) or mm.required_day))
                for mm in state.milestones}
        all_ms = {mm.id: {**st.milestone_stats(rep.finish[mm.id], days[mm.id], violated=rep.violated),
                          "required_day": days[mm.id]} for mm in state.milestones}
        det, _, _ = det_best_plan(state, m, required, max_usd)
        det_plan = None
        if det is not None:
            ids, cost, _, _ = det
            cost = sum(chance.price(state.lever(i), state.today) for i in ids)
            det_plan = _plan_stats(state, m, report, ids, cost, net, dl, required)

        result: dict = {
            "label": "modeled", "milestone_id": m.id, "milestone_name": m.name, "required_day": required,
            "contract_required_day": m.required_day, "job_deadline_day": job_day,
            "required_day_source": "job deadline" if job_day is not None else "contract",
            "loss_required_day": m.required_day,
            "minimum": minimum, "target_source": tsrc, "fixed_policy": True, "policy_note": chance.POLICY_NOTE,
            "scenario_count": st.scenario_count(state),
            "nominal": nominal, "milestones": all_ms, "deterministic_plan": det_plan,
            "delay_cost_usd_per_day": usd_day, "delay_cost_source": dsrc,
            "delay_loss": dl.describe() if dl is not None else None,
            "max_lag_note": ("least feasible schedule per sample (max lags enforced); samples with no feasible "
                             "schedule count as failures" if st.max_lags(state) else None),
        }
        notes: list[str] = []
        exact = st.enumerate_exact(state)
        if exact is not None:
            ex = st.evaluate(state, exact, [], net)
            result["nominal_exact"] = st.milestone_stats(ex.finish[m.id], required, exact.weights,
                                                         violated=ex.violated)

        result["frontier"] = chance.frontier(state, m.id, N_SEARCH, SEED, job, max_usd, required_day=required)
        ch = None
        if minimum is not None:
            ch = chance.min_cost_for_reliability(state, m.id, minimum, N_SEARCH, N_VALID, SEED, job, max_usd,
                                                 required_day=required)
            result["chance"] = ch
            result["search"] = ch.get("search")
        else:
            result["chance"] = None
            notes.append("No reliability target (Probability primitive or reliability_target fact): "
                         "no chance-constrained plan computed.")
        loss = None
        if dl is not None:
            loss = chance.min_expected_loss(state, m.id, dl, N_SEARCH, N_VALID, SEED, job, max_usd)
        result["expected_loss"] = loss

        objective = job.objective if job else None
        best = None
        if objective == "min_expected_loss":
            if loss is not None and not loss.get("needs_human"):
                v = loss["validation"]
                x = int(v["successes"])
                best = {"lever_ids": loss["lever_ids"], "cost_usd": loss["cost_usd"],
                        "new_earliest_day": loss["new_earliest_day"], "p_on_time": v["p_on_time"],
                        "p_on_time_lcb": st.wilson_lower(x, v["n"]), "expected_days_late": v["expected_days_late"],
                        "expected_loss_usd": v["expected_loss_usd"],
                        "validation": {"seed": v["seed"], "stream": v["stream"], "n": v["n"], "successes": x,
                                       "z": st.Z95_ONE, "alpha": 0.05, "k": 1, "weighted": False,
                                       "lcb": st.wilson_lower(x, v["n"]), "required_day": m.required_day}}
                result["search"] = loss["search"]
        elif ch is not None and ch.get("accepted"):
            a = ch["accepted"]
            vd = st.draw(state, N_VALID, SEED, a["validation"]["stream"])
            stats = _plan_stats(state, m, vd, a["lever_ids"], a["cost_usd"], net, dl, required)
            best = {**stats, "p_on_time": a["validation"]["p_hat"], "p_on_time_lcb": a["validation"]["lcb"],
                    "validation": a["validation"], "rank": a["rank"], "p_on_time_exact": a.get("p_on_time_exact")}
        result["best_plan"] = best
        result["notes"] = notes + (ch.get("notes", []) if ch else [])
        result["demo_properties"] = demo_properties(result)

        checks: list[Verdict] = []
        if minimum is not None and best is not None and objective != "min_expected_loss":
            checks.append(check_probability(Probability(milestone=m.id, minimum=minimum), state, result))
        reason = None
        if objective == "min_expected_loss" and usd_day is None:
            reason = f"no delay cost known for {m.id} (DelayCost primitive or delay_cost fact): cannot minimise expected loss"
        elif objective == "min_expected_loss" and loss is not None and loss.get("needs_human"):
            reason = loss.get("reason")
        elif objective != "min_expected_loss" and minimum is None:
            reason = notes[0]
        elif objective != "min_expected_loss" and ch is not None and ch.get("needs_human"):
            reason = ch.get("reason")
        failed = [c for c in checks if not c.passed]
        if failed:
            reason = "probability check failed: " + "; ".join(c.detail for c in failed)
        uniq = list({(s.doc_id, s.start, s.end): s for s in srcs}.values())
        return Envelope(run_id=new_run_id(), analyzer=self.name, result=result, sources=uniq,
                        confidence=min(confs) if confs else 1.0, needs_human=reason is not None, reason=reason,
                        checks=checks)

    @staticmethod
    def _sources(state: ProjectState):
        """Facts behind the uncertain durations (activity facts + factor facts)."""
        known = {f.id: f for f in state.facts}
        fids: list[str] = []
        for a in st.uncertain_activities(state):
            fids.extend(a.fact_ids)
        fids.extend(f["fact_id"] for f in st.factor_facts(state))
        facts = [known[i] for i in dict.fromkeys(fids) if i in known]
        return [f.source for f in facts], [f.confidence for f in facts]


register_analyzer(RiskAnalyzer())
