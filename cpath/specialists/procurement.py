"""Procurement specialist (objective select_quote): the cheapest technically compliant quotation that can be
ordered today, within budget, and keeps the milestones on time (and, with a Probability primitive, meets the
modelled reliability target). Every rejected quotation is listed with the reason and its source.

Model (stated, synthetic data):
- The order is placed on the decision day `state.today`. An order deadline is a Deadline on the pseudo
  milestone "<PREFIX>-ORDER" (e.g. SWGR-ORDER): met iff today <= its day. A quote can be ordered iff
  valid_until_day is None or today <= valid_until_day.
- Schedule impact: the quote's attributes["replaces"] lists the supply activities its lead time covers
  ("<lead> days after approved drawings, delivered to site"). The first gets duration = lead_time_days, the
  others 0, all deterministic (a quoted, firm lead time: their outcomes and factor shifts are removed). A
  quote without "replaces" has an unknown schedule impact and is rejected (never guessed).
- Milestones protected: the job's Deadlines on real milestones, else every project milestone at its required
  day (a purchase must not make the project late).
- Reliability (Probability primitive): search sample (stream 0) ranks; up to 5 candidates in price order are
  validated on independent streams with a one-sided Wilson lower bound at alpha/k (Bonferroni); the cheapest
  validated one is accepted - the protocol of cpath.engine.chance, checked by the probability checker.
"""
from __future__ import annotations

from statistics import NormalDist
from typing import Optional

from cpath.engine import stn
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import Budget, Deadline, Envelope, JobProgram, Probability, ProjectState, Quote
from cpath.specialists.common import logged, needs_human, norm_package, prims
from cpath.specialists.compliance import evaluate_quote, job_package, requirements_for

N_SEARCH, N_VALID, SEED, ALPHA, MAX_CLAIMS = 2000, 10000, 0, 0.05, 5


def quote_state(state: ProjectState, quote: Quote) -> Optional[ProjectState]:
    """The project with the quote's firm lead time in place of the supply activities it covers (None: unknown)."""
    rep = [x.strip() for x in str(quote.attributes.get("replaces", "")).split(",") if x.strip()]
    acts = {a.id: a for a in state.activities}
    if not rep or any(r not in acts for r in rep):
        return None
    new = state.model_copy(deep=True)
    nacts = {a.id: a for a in new.activities}
    for i, r in enumerate(rep):
        d = nacts[r].duration
        d.nominal_days = int(quote.lead_time_days) if i == 0 else 0
        d.outcomes, d.probs, d.factors = None, None, []
    for f in new.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "factor" and isinstance(v.get("shift"), dict):
            v = dict(v)
            v["shift"] = {a: (0 if a in rep else s) for a, s in v["shift"].items()}
            f.value = v
    return new


def _z(alpha: float) -> float:
    return NormalDist().inv_cdf(1 - alpha)


class ProcurementSpecialist:
    name = "procurement"
    description = ("Select the cheapest technically compliant quotation for a package that can be ordered today, "
                   "fits the budget and keeps the milestones on time (optionally with a modelled reliability "
                   "target). Lists every rejected quote with the failed requirement and its source. Synthetic data.")
    needs: set[str] = set()

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        return logged(self.name, lambda: self._run(state, job), state, job)

    def _run(self, state: ProjectState, job: Optional[JobProgram]) -> Envelope:
        pkg = job_package(state, job)
        if pkg is None:
            return needs_human(self.name, "which package? name exactly one package to buy")
        quotes = [q for q in state.quotes if norm_package(q.package) == norm_package(pkg)]
        if not quotes:
            return needs_human(self.name, f"no quotations for {pkg} in the project: ask vendors to quote first",
                               {"package": pkg})
        reqs = requirements_for(state, job, pkg)
        today = state.today
        budget = min((b.max_usd for b in prims(job, Budget)), default=None)
        order_dls = {d.milestone: d.day for d in prims(job, Deadline) if d.milestone.endswith("-ORDER")}
        real = {m.id for m in state.milestones}
        deadlines: dict[str, int] = {}
        for d in prims(job, Deadline):
            if d.milestone in real:
                deadlines[d.milestone] = min(deadlines.get(d.milestone, d.day), d.day)
        if not deadlines:
            deadlines = {m.id: m.required_day for m in state.milestones}
        probs = prims(job, Probability)
        rows = []
        for q in quotes:
            ev = evaluate_quote(state, q, reqs) if reqs else {"compliant": None, "failed": [], "requirements": [],
                                                               "deviations": []}
            reasons = []
            if reqs and not ev["compliant"]:
                reasons += [f"non-compliant: {x}" for x in ev["failed"]]
            if q.valid_until_day is not None and today > q.valid_until_day:
                reasons.append(f"expired: valid until day {q.valid_until_day}, today is day {today}")
            for mid, day in order_dls.items():
                if today > day:
                    reasons.append(f"order deadline {mid} day {day} already passed")
            if budget is not None and q.price_usd > budget + 1e-9:
                reasons.append(f"over budget: ${q.price_usd:,.0f} > ${budget:,.0f}")
            qs = quote_state(state, q)
            finish = {}
            if qs is None:
                reasons.append("schedule impact unknown: the quote does not say which supply activities it covers")
            else:
                try:
                    sched = stn.compute_schedule(qs)
                    finish = {mid: sched.ef[state.milestone(mid).activity] for mid in deadlines}
                    for mid, day in deadlines.items():
                        if finish[mid] > day:
                            reasons.append(f"late: {mid} finishes day {finish[mid]} > {day} with a "
                                           f"{q.lead_time_days}-day lead time")
                except stn.PrecedenceCycleError as e:
                    reasons.append(f"schedule contradictory with this quote: {e}")
            rows.append({"quote_id": q.id, "vendor": q.vendor, "price_usd": q.price_usd,
                         "lead_time_days": q.lead_time_days, "valid_until_day": q.valid_until_day,
                         "compliance": ev, "finish": finish, "rejected_because": reasons, "fact_ids": q.fact_ids})
        ok = sorted([r for r in rows if not r["rejected_because"]],
                    key=lambda r: (r["price_usd"], r["lead_time_days"], r["quote_id"]))
        result: dict = {"package": pkg, "decision_day": today, "budget_usd": budget, "deadlines": deadlines,
                        "order_deadlines": order_dls, "requirements": [r for r, _ in reqs], "quotes": rows,
                        "label": "synthetic quotations", "chosen_quote": None, "chosen_quote_id": None,
                        "lever_ids": [], "cost_usd": None}
        chosen = ok[0] if ok else None
        if probs and ok:
            chosen = self._reliability(state, quotes, ok, probs, result, job)
        if chosen is None:
            why = ("no quotation passes every requirement: " +
                   "; ".join(f"{r['quote_id']}: {', '.join(r['rejected_because']) or 'validated reliability too low'}"
                             for r in rows))
            return needs_human(self.name, why, result)
        result.update(chosen_quote=chosen, chosen_quote_id=chosen["quote_id"], cost_usd=chosen["price_usd"],
                      milestone_id=result.get("milestone_id") or next(iter(deadlines)),
                      milestones=[{"milestone_id": k, "earliest_day": v} for k, v in chosen["finish"].items()]
                      + [{"milestone_id": k, "earliest_day": today} for k in order_dls])
        q = next(x for x in quotes if x.id == chosen["quote_id"])
        spec = [r["spec_fact"] for r in chosen["compliance"]["requirements"] if r["spec_fact"]]
        srcs = {}
        for f in state.facts:
            if f.id in set(q.fact_ids) | set(spec):
                srcs[(f.source.doc_id, f.source.start, f.source.end)] = f.source
        return Envelope(run_id=new_run_id(), analyzer=self.name, result=result, sources=list(srcs.values()),
                        assumptions=["order placed today (day %d)" % today,
                                     "quoted lead time is firm and replaces the supply activities it lists",
                                     "synthetic quotations from fictional vendors"],
                        optimality_scope=f"cheapest among the {len(quotes)} quotations for {pkg} in the project")

    def _reliability(self, state, quotes, ok, probs, result, job=None):
        """Rank by the search sample, validate the cheapest candidates on independent streams (Wilson, alpha/k)."""
        from cpath.engine import stochastic as sto

        by_id = {q.id: q for q in quotes}
        pr = probs[0]
        mid, minimum = pr.milestone, float(pr.minimum)
        required = result["deadlines"].get(mid, state.milestone(mid).required_day)
        cands = []
        for r in ok:
            qs = quote_state(state, by_id[r["quote_id"]])
            why = sto.unsupported(qs)
            if why:
                r["rejected_because"].append("reliability not computable: " + "; ".join(why))
                continue
            ss = sto.sample(qs, N_SEARCH, SEED, stream=0)
            on = ss.finish[mid] <= required
            if ss.violated is not None:
                on &= ~ss.violated
            r["p_on_time_search"] = float(on.mean())
            cands.append((r, qs))
        cands = cands[:MAX_CLAIMS]
        k = max(1, len(cands))
        z = _z(ALPHA / k)
        result["search"] = {"seed": SEED, "stream": 0, "n": N_SEARCH}
        result["milestone_id"] = mid
        if mid in result["deadlines"] and any(d.milestone == mid for d in prims(job, Deadline)):
            result["job_deadline_day"] = required
        accepted = None
        for i, (r, qs) in enumerate(cands):
            stream = 1 + i
            ss = sto.sample(qs, N_VALID, SEED, stream=stream)
            on = ss.finish[mid] <= required
            if ss.violated is not None:
                on &= ~ss.violated
            x = int(on.sum())
            lcb = sto.wilson_lower(x, N_VALID, z)
            r["validation"] = {"seed": SEED, "stream": stream, "n": N_VALID, "successes": x, "p_hat": x / N_VALID,
                               "lcb": lcb, "z": z, "alpha": ALPHA / k, "k": k, "weighted": False,
                               "required_day": required}
            if lcb >= minimum and accepted is None:
                accepted = r
            elif lcb < minimum:
                r["rejected_because"].append(f"validated P(on time) lower bound {lcb:.3f} < {minimum:.2f}")
        result["accepted"] = accepted
        result["reliability_label"] = "modelled probability under the stated synthetic distributions"
        return accepted


register_analyzer(ProcurementSpecialist())
