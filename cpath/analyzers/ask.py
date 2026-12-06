"""ask: which questions are worth asking before spending (V2, KICKOFF_v5 §5): act / ask / reserve+ask / wait."""
from __future__ import annotations

from typing import Optional

from cpath.checkers.ask_checks import run_ask_checks
from cpath.engine import chance, stn, voi
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import Budget, ContactPolicy, Deadline, DelayCost, Envelope, JobProgram, ProjectState


def _delay_cost_facts(state: ProjectState) -> dict[str, tuple[float, str]]:
    out = {}
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "delay_cost" and "milestone" in v and "usd_per_day" in v:
            out[v["milestone"]] = (float(v["usd_per_day"]), f.id)
    return out


def resolve(state: ProjectState, job: Optional[JobProgram]):
    """(milestone, required_day, usd_per_day or None, delay_cost_fact_id or None, budget, contact_policy)."""
    prims = job.constraints if job else []
    dc = next((p for p in prims if isinstance(p, DelayCost)), None)
    dl = next((p for p in prims if isinstance(p, Deadline)), None)
    budget = next((p for p in prims if isinstance(p, Budget)), None)
    policy = next((p for p in prims if isinstance(p, ContactPolicy)), None)
    facts = _delay_cost_facts(state)
    mid = (dc.milestone if dc else None) or (dl.milestone if dl else None)
    if mid is None:
        sched = stn.compute_schedule(state)
        late = [m.id for m in state.milestones if sched.ef[m.activity] > m.required_day]
        mid = next((m for m in late if m in facts), None) or next(iter(facts), None) \
            or (late[0] if late else state.milestones[0].id)
    m = state.milestone(mid)
    req = dl.day if (dl and dl.milestone == mid) else m.required_day
    if dc is not None and dc.milestone == mid:
        usd, fid = dc.usd_per_day, None
    elif mid in facts:
        usd, fid = facts[mid]
    else:
        usd, fid = None, None
    return m, req, usd, fid, budget, policy


APPROVAL_LATENCY_DAYS = 1  # every purchase / hold waits for a human approval (configurable here)


class AskAnalyzer:
    name = "ask"
    description = ("Decide whether to act now, ask a question first (optionally reserving an expiring option), or "
                   "wait for a scheduled update: values each question by how much it lowers expected cost "
                   "(net value of information), and lists who is not worth chasing and why.")
    needs: set[str] = {"questions"}

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        m, req, usd, fid, budget, policy = resolve(state, job)
        if usd is None:
            return Envelope(run_id=new_run_id(), analyzer=self.name,
                            result={"milestone_id": m.id, "delay_cost_usd_per_day": None},
                            needs_human=True,
                            reason=(f"No delay cost known for {m.id}: give a DelayCost (USD per day late) or a "
                                    f"delay_cost fact; the value of asking cannot be computed without it."))
        try:
            dl, dl_probs = chance.delay_loss_from(state, job, m.id)
            if dl_probs:
                return Envelope(run_id=new_run_id(), analyzer=self.name,
                                result={"milestone_id": m.id, "delay_cost_usd_per_day": usd}, needs_human=True,
                                reason="delay cost cannot be used: " + "; ".join(dl_probs))
            if dl is not None and abs(dl.usd_per_day - usd) > 1e-9:
                dl = None  # the job's DelayCost (a plain rate) overrides the fact
            res = voi.rank_questions(state, m.id, usd, required_day=req,
                                     max_usd=budget.max_usd if budget else None,
                                     approval_latency_days=APPROVAL_LATENCY_DAYS, delay_loss=dl)
        except Exception as e:  # noqa: BLE001 - surfaced to a human, never swallowed silently
            return Envelope(run_id=new_run_id(), analyzer=self.name,
                            result={"milestone_id": m.id, "delay_cost_usd_per_day": usd},
                            needs_human=True, reason=f"ask analysis failed: {e}")
        res["delay_cost_source"] = "job DelayCost" if fid is None else f"fact {fid}"
        if policy is not None or (job is not None and job.objective == "chase"):
            res["chase"] = voi.chase_report(state, res, policy or ContactPolicy(rule="all_overdue"))

        # sources: facts behind the delay cost, the questions' latent activities, and the levers considered
        fact_ids = [fid] if fid else []
        for q in state.questions:
            fact_ids += state.activity(q.latent).fact_ids
        for lid in res["levers_considered"]:
            fact_ids += state.lever(lid).fact_ids
        for f in state.facts:
            if isinstance(f.value, dict) and f.value.get("kind") == "scheduled_update":
                fact_ids.append(f.id)
        known = {f.id: f for f in state.facts}
        srcs = [known[f].source for f in dict.fromkeys(fact_ids) if f in known]
        confs = [known[f].confidence for f in dict.fromkeys(fact_ids) if f in known]
        unsupported = [d for d in res["dont_chase"] if d["reason"] == "unsupported"]
        unsupported += [{"question_id": x["question_id"],
                         "detail": f"Monte Carlo posterior too thin (effective sample size {x['ess']:.0f} < "
                                   f"{voi.MIN_ESS}); the weighted estimate is not reliable"}
                        for x in res.get("belief", {}).get("low_ess", [])]
        if res.get("needs_human_reason"):
            unsupported.append({"question_id": "levers", "detail": res["needs_human_reason"]})
        checks = run_ask_checks(state, res)
        failed = [v for v in checks if not v.passed]
        unsupported += [{"question_id": v.check, "detail": f"independent check failed: {v.detail}"} for v in failed]
        return Envelope(
            run_id=new_run_id(), analyzer=self.name, result=res, checks=checks,
            sources=list({(s.doc_id, s.start, s.end): s for s in srcs}.values()),
            confidence=min(confs) if confs else 1.0,
            needs_human=bool(unsupported),
            reason=("; ".join(f"{d['question_id']}: {d['detail']}" for d in unsupported) or None))


register_analyzer(AskAnalyzer())
