"""recover: per-lever counterfactuals (incl. zero-impact proofs) and the cheapest certified lever set."""
from __future__ import annotations

from itertools import combinations
from typing import Optional

from cpath.engine import stn
from cpath.engine.checker import verify_certificate
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import (Budget, Certificate, Deadline, Envelope, JobProgram, Lever, LeverEffect, ProjectState,
                           RecoverResult, RecoveryPlan)

MAX_ENUM_LEVERS = 16


def _tag(lever_ids: list[str]) -> str:
    return "{levers: " + ", ".join(lever_ids) + "}"


def available_levers(state: ProjectState) -> list[Lever]:
    return [lv for lv in state.levers if lv.valid_until_day is None or lv.valid_until_day >= state.today]


def _compatible(levers: tuple[Lever, ...]) -> bool:
    ids = {lv.id for lv in levers}
    return not any(x in ids for lv in levers for x in lv.excludes)


def lever_effect(state: ProjectState, sched: stn.Schedule, m, lv: Lever) -> LeverEffect:
    old = sched.ef[m.activity]
    new_state = stn.apply_levers(state, [lv])
    new_sched = stn.compute_schedule(new_state)
    new = new_sched.ef[m.activity]
    gained = old - new
    tf = sched.total_float[lv.target]
    verb = "shortening it" if lv.kind == "shorten" else "moving its release earlier"
    if gained == 0:
        path = " -> ".join(stn.chain_activities(new_sched, m.activity))
        binder = _parallel_binder(state, new_sched, lv.target) if tf <= 0 else None
        if binder is not None:
            b, succ = binder
            bd = new_sched.ef[b] - new_sched.es[b]
            reason = (f"Alone it gains 0 days: {b} ({bd} d) still finishes after {lv.target}, so {succ} doesn't "
                      f"move and {m.id} stays at day {old}.")
        elif tf <= 0:
            reason = (f"Alone it gains 0 days: {lv.target} is on a near-critical parallel branch ({tf:+d} days float) "
                      f"but the binding chain stays {path}.")
        else:
            reason = (f"{lv.target} has {tf:+d} days float; {verb} by {lv.effect_days} days cannot move {m.id} "
                      f"(binding chain stays {path})")
        cert = Certificate(
            kind="zero_impact",
            claim=(f"Applying {lv.id} ({lv.kind} {lv.target} by {lv.effect_days} days) leaves {m.id} earliest "
                   f"finish at day {old} {_tag([lv.id])} {{milestone: {m.id}}}"),
            schedule=new_sched.as_dict())
    else:
        reason = (f"{verb.split()[0].capitalize()} {lv.target} by {lv.effect_days} days moves {m.id} from day {old} "
                  f"to day {new} ({gained} days gained; {lv.target} float was {tf:+d})")
        cert = None
    return LeverEffect(lever_id=lv.id, name=lv.name, cost_usd=lv.cost_usd, days_gained=gained,
                       zero_impact=gained == 0, reason=reason, certificate=cert)


def _parallel_binder(state: ProjectState, new_sched: stn.Schedule, target: str):
    """With the lever applied, find a successor of `target` whose start is still bound by another branch.
    Returns (binding_predecessor, successor) or None."""
    for p in state.precedences:
        if p.before != target:
            continue
        kind, bp = new_sched.binding[p.after]
        if kind == "precedence" and bp.before != target:
            return bp.before, p.after
    return None


def add_synergy(state: ProjectState, m, effects: list[LeverEffect], partners: list[Lever]) -> None:
    """For zero-gain levers on a non-positive-float branch, find a partner lever whose pair gains more than the
    sum of the singles; append it to the reason and tag the certificate claim with {synergy_with: ...}."""
    old = stn.compute_schedule(state).ef[m.activity]
    gains = {e.lever_id: e.days_gained for e in effects}
    sched = stn.compute_schedule(state)
    for e in effects:
        lv = state.lever(e.lever_id)
        if e.days_gained != 0 or sched.total_float[lv.target] > 0:
            continue
        best = None
        for q in partners:
            if q.id == lv.id or not _compatible((lv, q)):
                continue
            pair = old - stn.compute_schedule(stn.apply_levers(state, [lv, q])).ef[m.activity]
            extra = pair - (gains.get(q.id, 0) + e.days_gained)
            if extra > 0 and (best is None or extra > best[0]):
                best = (extra, q, pair)
        if best is None:
            continue
        _, q, pair = best
        e.reason += (f" Combined with {q.id} it gains {pair} days instead of {gains.get(q.id, 0)}"
                     f" (it pays off only together with {q.id}).")
        if e.certificate is not None:
            e.certificate.claim += f" {{synergy_with: {q.id}}}"


def best_plan(state: ProjectState, m, required: int, max_usd: Optional[float] = None):
    """Cheapest compatible lever subset reaching `required`; ties -> fewer levers, then ids.
    Returns (plan or None, finish_with_all_compatible_available, all_ids)."""
    avail = available_levers(state)[:MAX_ENUM_LEVERS]
    best = None
    best_key = None
    best_all = None  # (finish, ids) earliest finish among all admissible subsets
    for k in range(len(avail) + 1):
        for combo in combinations(avail, k):
            if not _compatible(combo):
                continue
            cost = sum(lv.cost_usd for lv in combo)
            if max_usd is not None and cost > max_usd + 1e-9:
                continue
            ids = [lv.id for lv in combo]
            sched = stn.compute_schedule(stn.apply_levers(state, combo))
            fin = sched.ef[m.activity]
            if best_all is None or fin < best_all[0]:
                best_all = (fin, ids)
            if fin <= required:
                key = (cost, len(ids), sorted(ids))
                if best_key is None or key < best_key:
                    best_key, best = key, (ids, cost, fin, sched)
    return best, best_all, avail


class RecoverAnalyzer:
    name = "recover"
    description = ("For a late milestone, measure what each recovery lever gains (proving zero-impact ones) and find "
                   "the cheapest lever set that restores the required date, with a checkable schedule certificate.")
    needs: set[str] = {"levers"}

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        sched = stn.compute_schedule(state)
        deadline = next((p for p in (job.constraints if job else []) if isinstance(p, Deadline)), None)
        budget = next((p for p in (job.constraints if job else []) if isinstance(p, Budget)), None)
        if deadline is not None:
            m = state.milestone(deadline.milestone)
            required = deadline.day
        else:
            late = [m for m in state.milestones if sched.ef[m.activity] > m.required_day]
            m = late[0] if late else state.milestones[0]
            required = m.required_day
        old = sched.ef[m.activity]
        effects = [lever_effect(state, sched, m, lv) for lv in state.levers]
        best, best_all, avail = best_plan(state, m, required, budget.max_usd if budget else None)
        partners = [state.lever(i) for i in best[0]] if best is not None else avail
        add_synergy(state, m, effects, partners)
        unavailable = {lv.id for lv in state.levers} - {lv.id for lv in available_levers(state)}
        for e in effects:
            if e.lever_id in unavailable:
                e.reason += f" [expired: valid until day {state.lever(e.lever_id).valid_until_day}]"
        plan = None
        infeasible_reason = None
        if best is not None:
            ids, cost, fin, new_sched = best
            plan = RecoveryPlan(
                lever_ids=ids, cost_usd=cost, new_earliest_day=fin, feasible=True,
                certificate=Certificate(
                    kind="feasible",
                    claim=(f"With {', '.join(ids) or 'no levers'} (${cost:,.0f}) the earliest schedule finishes "
                           f"{m.id} on day {fin} <= {required} {_tag(ids)} {{milestone: {m.id}}}"),
                    constraints=[stn.deadline_constraint(state, m, required)],
                    schedule=new_sched.as_dict()))
        else:
            fin_all, ids_all = best_all if best_all else (old, [])
            lim = f" within the ${budget.max_usd:,.0f} budget" if budget else ""
            infeasible_reason = (
                f"No admissible combination of the {len(avail)} available levers{lim} restores day {required}: "
                f"the best ({', '.join(ids_all) or 'none'}) reaches day {fin_all}, still {fin_all - required} days late.")

        result = RecoverResult(milestone_id=m.id, slip_days=max(0, old - required), effects=effects,
                               best_plan=plan, infeasible_reason=infeasible_reason)
        checks = []
        for e in effects:
            if e.certificate is not None:
                v = verify_certificate(e.certificate, state)
                v.check = f"{v.check}:{e.lever_id}"
                checks.append(v)
        if plan is not None:
            v = verify_certificate(plan.certificate, state)
            v.check = f"{v.check}:best_plan"
            checks.append(v)
        failed = [v for v in checks if not v.passed]
        lever_ids = plan.lever_ids if plan else []
        fact_ids = [f for lid in lever_ids for f in state.lever(lid).fact_ids]
        known = {f.id: f for f in state.facts}
        srcs = [known[f].source for f in fact_ids if f in known]
        confs = [known[f].confidence for f in fact_ids if f in known]
        reason = None
        if failed:
            reason = "certificate check failed: " + "; ".join(v.detail for v in failed)
        elif plan is None:
            reason = infeasible_reason
        return Envelope(
            run_id=new_run_id(), analyzer=self.name, result=result.model_dump(),
            sources=list({(s.doc_id, s.start, s.end): s for s in srcs}.values()),
            confidence=min(confs) if confs else 1.0,
            needs_human=bool(failed) or plan is None, reason=reason, checks=checks)


register_analyzer(RecoverAnalyzer())
