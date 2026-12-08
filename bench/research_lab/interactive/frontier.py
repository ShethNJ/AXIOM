"""I1 exporter: cost-reliability Pareto frontier from the ACTUAL risk engine (cpath.engine.chance) on Project Alpha.

What is called (nothing is re-implemented):
- chance.frontier(state, m, n_search, seed): the cheapest lever set at each modeled reliability level (search set).
- chance.recompute(state, levers_on=S, validate=False): judge-mode numbers for every one of the 2^K lever sets on the
  cached finish tensor (search set, stream 0): P(on time) with its Wilson 95 % interval, E[days late], E[delay loss].
- cpath.analyzers.risk._plan_stats on a fresh report draw (stochastic.draw, stream chance.REPORT_STREAM, n_valid):
  the same out-of-sample numbers the risk analyzer reports for its deterministic plan.
- cpath.analyzers.risk._plan_stats on stochastic.enumerate_exact(state): exact P(on time) under the model.
- chance.min_cost_for_reliability(state, m, target, ...) per target on the slider grid. The validation-stream
  ledger is cleared before each target (chance.clear_ledger), so each target's answer is exactly what a fresh
  session asking that target first would get (streams 1..k). Across targets the same streams are reused: the sweep
  is an exploration of the pre-registered procedure, not a family of independent tests.
- chance.min_expected_loss(state, m, rate, ...) per delay-cost rate (the contract fact's rate included).
"""
from __future__ import annotations

import time
from typing import Optional, Sequence

from bench.research_lab.interactive import common

FIGURE_ID = "I1"
ENGINE_FUNCTIONS = [
    "cpath.engine.chance.frontier",
    "cpath.engine.chance.recompute",
    "cpath.engine.chance.min_cost_for_reliability",
    "cpath.engine.chance.min_expected_loss",
    "cpath.engine.chance.clear_ledger",
    "cpath.engine.chance.delay_loss_from",
    "cpath.engine.stochastic.draw",
    "cpath.engine.stochastic.enumerate_exact",
    "cpath.analyzers.risk._plan_stats",
    "cpath.analyzers.recover.best_plan",
]
DEFAULT_TARGETS = tuple(round(0.50 + 0.01 * i, 2) for i in range(50))  # 0.50 .. 0.99
DEFAULT_RATES = (2500.0, 5000.0, 10000.0, 20000.0, 40000.0, 80000.0)
STAT_KEYS = ("p_on_time", "p_on_time_ci95", "p_on_time_lcb", "successes", "n", "expected_days_late",
             "expected_days_late_ci95", "p50_day", "p90_day", "expected_loss_usd", "expected_loss_ci95",
             "expected_total_loss_usd", "method")


def subset_key(ids: Sequence[str]) -> str:
    return "+".join(sorted(ids)) or "(none)"


def _pick(d: dict, keys=STAT_KEYS) -> dict:
    return {k: d.get(k) for k in keys if k in d}


def _claim(c: dict) -> dict:
    v = c["validation"]
    return {"rank": c["rank"], "key": subset_key(c["lever_ids"]), "lever_ids": c["lever_ids"],
            "cost_usd": c["cost_usd"], "p_on_time_search": c["p_on_time_search"],
            "p_on_time_exact": c.get("p_on_time_exact"), "new_earliest_day": c["new_earliest_day"],
            "verdict": c.get("verdict"), "passed": c["passed"],
            "validation": {k: v.get(k) for k in ("n", "successes", "p_hat", "lcb", "z", "alpha", "k", "stream",
                                                 "seed", "expected_days_late")}}


def export(state=None, targets: Sequence[float] = DEFAULT_TARGETS, rates: Sequence[float] = DEFAULT_RATES,
           n_search: Optional[int] = None, n_valid: Optional[int] = None, seed: Optional[int] = None) -> dict:
    from cpath.analyzers import risk
    from cpath.engine import chance
    from cpath.engine import stochastic as st

    t0 = time.perf_counter()
    state = state if state is not None else common.load_state()
    n_search = risk.N_SEARCH if n_search is None else n_search
    n_valid = risk.N_VALID if n_valid is None else n_valid
    seed = risk.SEED if seed is None else seed

    m_id, tf, _, tv = risk._target(state, None)
    m_id = m_id or state.milestones[0].id
    m = state.milestone(m_id)
    net = st._net(state)
    dl, dprobs = chance.delay_loss_from(state, None, m.id)
    if dprobs:
        raise ValueError(f"delay cost unusable: {dprobs}")
    dfact = dl.source.split(":", 1)[1] if dl is not None and dl.source.startswith("fact:") else None

    avail, expired = chance.available(state)
    levers = [{"id": lv.id, "name": lv.name, "kind": lv.kind, "target": lv.target, "effect_days": lv.effect_days,
               "price_today_usd": chance.price(lv, state.today), "valid_until_day": lv.valid_until_day,
               "available_today": lv in avail,
               "evidence": [e for e in (common.fact_evidence(state, f) for f in lv.fact_ids) if e]}
              for lv in state.levers]

    # --- frontier (search set) and every lever subset
    chance.clear_cache()
    fr = chance.frontier(state, m.id, n_search, seed)
    fr_keys = [subset_key(r["lever_ids"]) for r in fr]
    report = st.draw(state, n_valid, seed, chance.REPORT_STREAM)
    exact = st.enumerate_exact(state)
    T = chance.finish_tensor(state, n_search, seed, chance.SEARCH_STREAM)
    subsets = []
    for ids in T.subsets:
        rc = chance.recompute(state, levers_on=ids, n_search=n_search, n_valid=n_valid, seed=seed, validate=False)
        if rc.get("needs_human"):
            raise RuntimeError(f"recompute refused {ids}: {rc.get('reason')}")
        sel = rc["selected"]
        rep = risk._plan_stats(state, m, report, ids, sel["cost_usd"], net, dl)
        row = {"key": subset_key(ids), "lever_ids": list(ids), "n_levers": len(ids), "cost_usd": sel["cost_usd"],
               "new_earliest_day": rep["new_earliest_day"],
               "search": {**_pick(sel), "stream": chance.SEARCH_STREAM, "seed": seed},
               "report": {**_pick(rep), "stream": chance.REPORT_STREAM, "seed": seed},
               "on_frontier": subset_key(ids) in fr_keys}
        if exact is not None:
            ex = risk._plan_stats(state, m, exact, ids, sel["cost_usd"], net, dl)
            row["exact"] = {k: ex.get(k) for k in ("p_on_time", "expected_days_late", "expected_loss_usd",
                                                   "expected_total_loss_usd", "p50_day", "p90_day")}
        subsets.append(row)
    # Pareto dominance on the search estimate (the set the frontier is defined on): S is dominated if some other
    # set costs no more and is on time at least as often, strictly better in one of the two.
    for a in subsets:
        pa, ca = a["search"]["p_on_time"], a["cost_usd"]
        a["dominated"] = any((b["cost_usd"] <= ca and b["search"]["p_on_time"] >= pa)
                             and (b["cost_usd"] < ca or b["search"]["p_on_time"] > pa) for b in subsets if b is not a)
    subsets.sort(key=lambda r: (r["cost_usd"], -r["search"]["p_on_time"], r["key"]))

    # --- target slider: the engine's chance-constrained answer at each target
    tgt_rows = []
    for t in targets:
        chance.clear_ledger()
        res = chance.min_cost_for_reliability(state, m.id, float(t), n_search, n_valid, seed)
        acc = res.get("accepted")
        best = res.get("best_achievable") or {}
        bv = best.get("validation")
        tgt_rows.append({
            "target": float(t), "status": res.get("status"), "needs_human": res.get("needs_human"),
            "reason": res.get("reason"), "notes": res.get("notes", []),
            "k_claims": res.get("k_claims"), "z": res.get("z"), "alpha_per_claim": res.get("alpha_per_claim"),
            "candidates_meeting_point_estimate": res.get("candidates_meeting_point_estimate"),
            "accepted_key": subset_key(acc["lever_ids"]) if acc else None,
            "claims": [_claim(c) for c in res.get("claims", [])],
            "best_achievable": {"key": subset_key(best.get("lever_ids", [])), "lever_ids": best.get("lever_ids"),
                                "cost_usd": best.get("cost_usd"), "p_on_time_search": best.get("p_on_time"),
                                "validation": None if bv is None else {k: bv.get(k) for k in
                                                                       ("n", "successes", "p_hat", "lcb", "stream")}},
        })
    chance.clear_ledger()

    # --- expected-loss optimum per delay-cost rate
    el_rows = []
    fact_rate = dl.usd_per_day if dl is not None else None
    rate_list = sorted(set([float(r) for r in rates] + ([fact_rate] if fact_rate is not None else [])))
    for rate in rate_list:
        is_fact = fact_rate is not None and abs(rate - fact_rate) < 1e-9
        res = chance.min_expected_loss(state, m.id, dl if is_fact else rate, n_search, n_valid, seed)
        if res.get("needs_human"):
            el_rows.append({"usd_per_day": rate, "is_contract_fact": is_fact, "needs_human": True,
                            "reason": res.get("reason")})
            continue
        v = res["validation"]
        el_rows.append({"usd_per_day": rate, "is_contract_fact": is_fact, "needs_human": False,
                        "key": subset_key(res["lever_ids"]), "lever_ids": res["lever_ids"], "cost_usd": res["cost_usd"],
                        "new_earliest_day": res["new_earliest_day"],
                        "expected_loss_usd_search": res["expected_loss_usd_search"],
                        "validation": {k: v.get(k) for k in ("n", "stream", "seed", "p_on_time", "successes",
                                                             "expected_days_late", "expected_days_late_ci95",
                                                             "expected_delay_loss_usd", "expected_delay_loss_ci95",
                                                             "expected_loss_usd")}})

    from cpath.analyzers.recover import best_plan as det_best_plan

    det, _, _ = det_best_plan(state, m, m.required_day, None)
    det_plan = None if det is None else {"key": subset_key(det[0]), "lever_ids": list(det[0]),
                                         "source": "cpath.analyzers.recover.best_plan (as the risk analyzer's "
                                                   "deterministic_plan)"}
    rf = state.fact(tv) if tv else None
    df = state.fact(dfact) if dfact else None
    runtime = round(time.perf_counter() - t0, 2)
    return {
        "schema": "axiom.research.interactive.frontier/v1",
        "figure_id": FIGURE_ID,
        "title": "Cost-reliability frontier of Project Alpha's recovery levers (modeled, synthetic)",
        "provenance": common.provenance(
            FIGURE_ID, ENGINE_FUNCTIONS,
            parameters={"milestone": m.id, "required_day": m.required_day, "targets": list(targets),
                        "delay_rates_usd_per_day": rate_list, "n_search": n_search, "n_valid": n_valid,
                        "max_claims": 3, "alpha": 0.05, "levers": [lv.id for lv in state.levers]},
            seeds={"seed": seed, "search_stream": chance.SEARCH_STREAM, "report_stream": chance.REPORT_STREAM,
                   "loss_stream": chance.LOSS_STREAM, "validation_streams": "ledger 1..k, cleared per target"},
            notes=[chance.POLICY_NOTE, chance.OPTIMALITY_NOTE,
                   "search = the n_search common-random-number samples the frontier and the candidate ranking are "
                   "computed on (in-sample); report = fresh samples (stream 1000) never used for selection; "
                   "exact = full enumeration of the synthetic scenario space.",
                   "Dominance is judged on the search estimate, the sample the frontier is defined on."],
            runtime_s=runtime),
        "project": {"project_id": state.project_id, "name": state.name, "day0_date": str(state.day0_date),
                    "today": state.today, "milestone_id": m.id, "milestone_name": m.name,
                    "required_day": m.required_day, "synthetic": True},
        "target_fact": None if rf is None else {"fact_id": rf.id, "minimum": tf, **common.fact_evidence(state, rf.id)},
        "delay_cost_fact": None if df is None else {"fact_id": df.id, "usd_per_day": fact_rate,
                                                    **common.fact_evidence(state, df.id)},
        "levers": levers,
        "deterministic_plan": det_plan,
        "levers_expired": expired,
        "scenario_count": st.scenario_count(state),
        "frontier": [{"key": subset_key(r["lever_ids"]), "lever_ids": r["lever_ids"], "cost_usd": r["cost_usd"],
                      "p_on_time": r["p_on_time"], "successes": r.get("successes"), "n": r.get("n"),
                      "expected_days_late": r.get("expected_days_late")} for r in fr],
        "subsets": subsets,
        "targets": tgt_rows,
        "expected_loss": el_rows,
    }
