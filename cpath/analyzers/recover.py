"""recover: per-lever counterfactuals (incl. zero-impact proofs) and the cheapest certified lever set.

Thin analyzer over cpath.engine.optimize (exact subset search), cpath.engine.counterfactual and
cpath.engine.certs; every certificate it emits is re-checked by cpath.engine.checker.

Deadlines: the job's Deadline primitives (jointly; several on one milestone -> the tightest), each tightened by
a Buffer on the same milestone to (required day - buffer). Without a Deadline: every milestone at its required
day (minus any Buffer), jointly. The "primary" milestone (RecoverResult.milestone_id, effects, slip_days) is the
first job deadline, else the first late milestone, else the first milestone.
"""
from __future__ import annotations

from typing import Optional

from cpath.engine import certs, counterfactual, optimize, stn
from cpath.engine.checker import verify_certificate, verify_optimality
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import (Budget, Buffer, Deadline, Envelope, JobProgram, Lever, LeverEffect,
                           ProjectState, RecoverResult, RecoveryPlan)

MAX_ENUM_LEVERS = optimize.MAX_ENUM_LEVERS


def _tag(lever_ids: list[str]) -> str:
    return certs.levers_tag(lever_ids)


def available_levers(state: ProjectState) -> list[Lever]:
    return optimize.candidate_levers(state)[0]


def _compatible(levers: tuple[Lever, ...]) -> bool:
    ids = {lv.id for lv in levers}
    return not any(x in ids for lv in levers for x in lv.excludes)


def unsupported_fields(state: ProjectState) -> list[str]:
    """Schema-v2 fields the deterministic engine does not model: fail closed (needs_human)."""
    out = []
    for a in state.activities:
        if getattr(a, "modes", None):
            out.append(f"{a.id} has alternative execution modes (not modelled: needs a human choice)")
        if getattr(a, "windows", None):
            out.append(f"{a.id} has booking windows (window snapping is not modelled by the deterministic engine)")
    return out


def invalid_levers(state: ProjectState) -> list[str]:
    acts = {a.id for a in state.activities}
    return [f"{lv.id} targets unknown activity {t}" for lv in state.levers for t, _ in stn.lever_effects(lv)
            if t not in acts]


def lever_effect(state: ProjectState, sched: stn.Schedule, m, lv: Lever) -> LeverEffect:
    """Raises stn.PrecedenceCycleError if the lever makes the network contradictory (max lags)."""
    old = sched.ef[m.activity]
    new_sched = stn.compute_schedule(stn.apply_levers(state, [lv]))
    new = new_sched.ef[m.activity]
    gained = old - new
    tf = sched.total_float[lv.target]
    free = lv.target in sched.unconstrained
    verb = "shortening it" if lv.kind == "shorten" else "moving its release earlier"
    if gained == 0:
        path = " -> ".join(stn.chain_activities(new_sched, m.activity))
        binder = _parallel_binder(state, new_sched, lv.target) if tf <= 0 and not free else None
        if free:
            reason = (f"{lv.target} is not on any path to a milestone deadline (unconstrained); {verb} by "
                      f"{lv.effect_days} days cannot move {m.id} (binding chain stays {path})")
        elif binder is not None:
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
        claim = (f"Applying {lv.id} ({lv.kind} {lv.target} by {lv.effect_days} days) leaves {m.id} earliest "
                 f"finish at day {old} {_tag([lv.id])} {{milestone: {m.id}}}")
        cert = certs.zero_impact(state, m, [lv.id], old, new_sched, claim)
    else:
        reason = (f"{verb.split()[0].capitalize()} {lv.target} by {lv.effect_days} days moves {m.id} from day {old} "
                  f"to day {new} ({gained} days gained; {lv.target} float was {tf:+d})")
        cert = None
    return LeverEffect(lever_id=lv.id, name=lv.name, cost_usd=optimize.lever_price(lv, state.today),
                       days_gained=gained, zero_impact=gained == 0, reason=reason, certificate=cert)


def _parallel_binder(state: ProjectState, new_sched: stn.Schedule, target: str):
    """With the lever applied, find a successor of `target` whose start is still bound by another branch.
    Returns (binding_predecessor, successor) or None."""
    for p in state.precedences:
        if p.before != target:
            continue
        kind, bp = new_sched.binding.get(p.after, ("release", None))
        if kind == "precedence" and bp.before != target:
            return bp.before, p.after
    return None


def add_synergy(state: ProjectState, m, effects: list[LeverEffect], partners: list[Lever]) -> None:
    """For zero-gain levers on a non-positive-float branch, find a partner lever whose pair gains more than the
    sum of the singles; append it to the reason and tag the certificate claim with {synergy_with: ...}."""
    sched = stn.compute_schedule(state)
    old = sched.ef[m.activity]
    gains = {e.lever_id: e.days_gained for e in effects}
    for e in effects:
        lv = state.lever(e.lever_id)
        if e.days_gained != 0 or sched.total_float[lv.target] > 0 or lv.target in sched.unconstrained:
            continue
        best = None
        for q in partners:
            if q.id == lv.id or not _compatible((lv, q)):
                continue
            try:
                pair = old - stn.compute_schedule(stn.apply_levers(state, [lv, q])).ef[m.activity]
            except stn.PrecedenceCycleError:
                continue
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


def explain_complementary(effects: list[LeverEffect], table: dict) -> None:
    """A zero-gain lever that the exact counterfactual table flags complementary (with some lever, together
    they gain more than the sum of the singles) must not read as "cannot move": say it pays off in combination
    (R-MATH-13: add_synergy only searches non-positive-float branches and the plan's levers)."""
    rows = table.get("levers") or {}
    pairs = table.get("pairs") or []
    for e in effects:
        info = rows.get(e.lever_id) or {}
        comp = info.get("complementary_with") or []
        if e.days_gained != 0 or not comp or "Combined with" in e.reason:
            continue
        best = max((p for p in pairs if e.lever_id in (p["a"], p["b"]) and p.get("flag") == "complementary"),
                   key=lambda p: (p["interaction"], p["b"] if p["a"] == e.lever_id else p["a"]), default=None)
        if best is None:
            continue
        q = best["b"] if best["a"] == e.lever_id else best["a"]
        gq = best["gain_b"] if best["a"] == e.lever_id else best["gain_a"]
        e.reason = e.reason.replace(" cannot move ", " alone cannot move ")
        e.reason += (f" Combined with {q} it gains {best['gain_ab']} days instead of {gq}"
                     f" (it pays off only together with {q}).")
        if e.certificate is not None and "{synergy_with:" not in e.certificate.claim:
            e.certificate.claim += f" {{synergy_with: {q}}}"


def best_plan(state: ProjectState, m, required: int, max_usd: Optional[float] = None):
    """Compatibility wrapper (used by the risk analyzer): cheapest valid lever subset reaching `required` for
    milestone m alone. Returns (plan or None, best_reachable or None, candidate levers) with
    plan = (ids, price_on_today, finish, Schedule) and best_reachable = (finish, ids)."""
    res = optimize.optimize(state, {m.id: required}, max_usd)
    avail = available_levers(state)
    reach = res.get("best_reachable")
    best_all = (reach["finish"][m.id], reach["lever_ids"]) if reach else None
    if res["status"] != "optimal":
        return None, best_all, avail
    ids = res["chosen"]
    sched = stn.compute_schedule(stn.apply_levers(state, ids))
    return (ids, res["cost_usd"], res["finish"][m.id], sched), best_all, avail


def resolve_deadlines(state: ProjectState, job: Optional[JobProgram], sched: stn.Schedule):
    """-> (deadlines {milestone: day}, primary milestone id, notes)."""
    prims = list(job.constraints) if job else []
    notes: list[str] = []
    dls = [p for p in prims if isinstance(p, Deadline)]
    if dls:
        deadlines: dict[str, int] = {}
        for d in dls:
            state.milestone(d.milestone)  # unknown milestone -> StopIteration -> needs_human upstream
            deadlines[d.milestone] = min(deadlines.get(d.milestone, d.day), d.day)
    else:
        deadlines = {m.id: m.required_day for m in state.milestones}
    for b in (p for p in prims if isinstance(p, Buffer)):
        limit = state.milestone(b.milestone).required_day - b.days
        if limit < deadlines.get(b.milestone, limit + 1):
            notes.append(f"{b.milestone}: deadline tightened to day {limit} by the {b.days}-day buffer")
        deadlines[b.milestone] = min(deadlines.get(b.milestone, limit), limit)
    if dls:
        primary = dls[0].milestone
    else:
        late = [mid for mid, day in deadlines.items() if sched.ef[state.milestone(mid).activity] > day]
        primary = late[0] if late else next(iter(deadlines))
    return deadlines, primary, notes


def _needs_human(name: str, reason: str, result: dict, checks=None) -> Envelope:
    return Envelope(run_id=new_run_id(), analyzer=name, result=result, needs_human=True, reason=reason,
                    checks=checks or [])


class RecoverAnalyzer:
    name = "recover"
    description = ("For a late milestone, measure what each recovery lever gains (proving zero-impact ones) and find "
                   "the cheapest lever set that restores the required date, with a checkable schedule certificate "
                   "and a certificate that every cheaper lever combination fails.")
    needs: set[str] = {"levers"}

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        if not state.milestones:
            return _needs_human(self.name, "the project has no milestone to recover", {})
        unsupported = unsupported_fields(state) + invalid_levers(state)
        if unsupported:
            return _needs_human(self.name, "unsupported: " + "; ".join(unsupported), {"unsupported": unsupported})
        try:
            sched = stn.compute_schedule(state)
        except stn.PrecedenceCycleError as e:
            cert = certs.inherent_contradiction(e.cycle, e.total)
            from cpath.engine.checker import verify_any
            v = verify_any(cert, state)
            return _needs_human(self.name, f"inherent contradiction: {e}",
                                {"inherent_contradiction": cert.model_dump()}, [v])
        try:
            deadlines, primary, notes = resolve_deadlines(state, job, sched)
        except StopIteration:
            return _needs_human(self.name, "the job names a milestone that is not in the project", {})
        budget = next((p for p in (job.constraints if job else []) if isinstance(p, Budget)), None)
        max_usd = budget.max_usd if budget else None
        m = state.milestone(primary)
        required = deadlines[primary]
        old = sched.ef[m.activity]

        effects = []
        contradictory: dict[str, str] = {}
        for lv in state.levers:
            try:
                effects.append(lever_effect(state, sched, m, lv))
            except stn.PrecedenceCycleError as e:  # reported, never given a made-up gain
                contradictory[lv.id] = f"applying {lv.id} alone makes the network contradictory: {e}"
        res = optimize.optimize(state, deadlines, max_usd)
        avail = [state.lever(i) for i in res["candidates"]]
        partners = [state.lever(i) for i in res["chosen"]] if res["status"] == "optimal" else avail
        add_synergy(state, m, effects, partners)
        for e in effects:
            if e.lever_id in res["excluded"]:
                e.reason += f" [expired: valid until day {state.lever(e.lever_id).valid_until_day}]"

        plan = None
        infeasible_reason = None
        opt_cert = None
        if res["status"] == "optimal":
            ids, cost = res["chosen"], res["cost_usd"]
            fin = res["finish"][primary]
            new_sched = stn.compute_schedule(stn.apply_levers(state, ids))
            others = "".join(f", {k} on day {v} <= {deadlines[k]}" for k, v in res["finish"].items() if k != primary)
            claim = (f"With {', '.join(ids) or 'no levers'} (${cost:,.0f}) the earliest schedule finishes "
                     f"{m.id} on day {fin} <= {required}{others} {_tag(ids)} {{milestone: {m.id}}}")
            plan = RecoveryPlan(lever_ids=ids, cost_usd=cost, new_earliest_day=fin, feasible=True,
                                certificate=certs.feasible_schedule(state, new_sched, deadlines, claim))
            opt_cert = optimize.optimality_certificate(state, res)
        elif res["status"] == "unsupported_scale":
            infeasible_reason = (f"unsupported_scale: {len(res['candidates'])} candidate levers > {MAX_ENUM_LEVERS}; "
                                 f"the exact search was not run and no heuristic answer is offered as optimal.")
        else:
            reach = res.get("best_reachable")
            lim = f" within the ${max_usd:,.0f} budget" if max_usd is not None else ""
            if reach:
                fin_all = reach["finish"][primary]
                ids_all = reach["lever_ids"]
            else:
                fin_all, ids_all = old, []
            target = (f"day {required}" if len(deadlines) == 1 else
                      "every deadline (" + ", ".join(f"{k} by day {v}" for k, v in deadlines.items()) + ")")
            infeasible_reason = (
                f"No admissible combination of the {len(avail)} available levers{lim} restores {target}: "
                f"the best ({', '.join(ids_all) or 'none'}) reaches day {fin_all}"
                + (f", still {fin_all - required} days late." if fin_all > required else
                   f" for {m.id} but misses another deadline."))
            cheap = res.get("cheapest_ignoring_budget")
            if cheap:
                infeasible_reason += (f" The cheapest combination that does meet it is "
                                      f"{', '.join(cheap['lever_ids'])} at ${cheap['cost_usd']:,.0f}, "
                                      f"over the ${max_usd:,.0f} budget.")

        cf = {}
        if res.get("table") is not None:
            for mid in deadlines:
                cf[mid] = counterfactual.analyze(res["table"], mid, res.get("chosen_mask"))
        elif res["status"] == "unsupported_scale":
            cf[primary] = counterfactual.analyze_direct(state, avail, primary, res.get("chosen"))

        if primary in cf:
            explain_complementary(effects, cf[primary])
        result = RecoverResult(milestone_id=m.id, slip_days=max(0, old - required), effects=effects,
                               best_plan=plan, infeasible_reason=infeasible_reason).model_dump()
        pub = optimize.public(res)
        result.update({
            "status": res["status"], "deadlines": deadlines, "budget_usd": max_usd, "notes": notes,
            "candidates": pub["candidates"], "excluded_levers": pub["excluded"], "prices": pub["prices"],
            "decision_day": state.today, "n_subsets": pub["n_subsets"], "n_valid": pub["n_valid"],
            "n_feasible": pub["n_feasible"], "plan_finish": pub["finish"], "plan_slack": pub["slack"],
            "best_reachable": pub["best_reachable"], "cheapest_ignoring_budget": pub["cheapest_ignoring_budget"],
            "optimality": opt_cert.model_dump() if opt_cert else None,
            "optimality_scope": pub.get("optimality_scope", ""), "counterfactuals": cf,
            "contradictory_levers": contradictory,
        })
        checks = []
        for e in effects:
            if e.certificate is not None:
                v = verify_certificate(e.certificate, state)
                v.check = f"{v.check}:{e.lever_id}"
                checks.append(v)
        if plan is not None:
            v = verify_certificate(plan.certificate, state, job=job)
            v.check = f"{v.check}:best_plan"
            checks.append(v)
        if opt_cert is not None:
            checks.append(verify_optimality(opt_cert, state, job))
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
        assumptions = [f"prices and availability as of day {state.today}",
                       "deterministic nominal durations (no uncertainty in this analyzer)"]
        return Envelope(
            run_id=new_run_id(), analyzer=self.name, result=result,
            sources=list({(s.doc_id, s.start, s.end): s for s in srcs}.values()),
            confidence=min(confs) if confs else 1.0,
            needs_human=bool(failed) or plan is None, reason=reason, checks=checks,
            assumptions=assumptions, optimality_scope=result["optimality_scope"])


register_analyzer(RecoverAnalyzer())
