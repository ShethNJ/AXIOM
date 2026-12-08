"""I3 exporter: evidence-linked timeline of Project Alpha from the ACTUAL analyzers.

Engine outputs used (nothing recomputed here):
- diagnose (cpath.analyzers.diagnose): earliest/latest schedule and total float per activity, the milestone's
  infeasibility certificate (the closed chain of constraints whose weights sum below zero = the binding constraints,
  each with the source quotes the engine attached) and the minimum relaxation.
- recover (cpath.analyzers.recover): single-lever effects with their zero-impact certificates, the counterfactual
  flags over every lever subset (cpath.engine.counterfactual: zero_impact = never helps for any valid set,
  zero_alone, complementary, substitutes), and the cheapest certified recovery plan.
- risk (cpath.analyzers.risk): the cheapest lever set whose validated one-sided lower bound clears the owner's
  reliability target.
- ask (cpath.analyzers.ask): today's act / ask / reserve decision and the questions not worth chasing.
- diagnose again on stn.apply_levers(state, plan) for each plan: the nominal schedule after that plan.
Every marker carries the ids and verbatim quotes of its evidence (fact id, document id, character span).
"""
from __future__ import annotations

import time
from typing import Optional

from bench.research_lab.interactive import common

FIGURE_ID = "I3"
ENGINE_FUNCTIONS = ["cpath.analyzers.diagnose.DiagnoseAnalyzer.run", "cpath.analyzers.recover.RecoverAnalyzer.run",
                    "cpath.analyzers.risk.RiskAnalyzer.run", "cpath.analyzers.ask.AskAnalyzer.run",
                    "cpath.engine.counterfactual.analyze (via recover)", "cpath.engine.stn.apply_levers"]


def _node_activity(node: str) -> Optional[str]:
    if node in ("Z", "", None):
        return None
    return node.rsplit(".", 1)[0] if node.endswith((".s", ".f")) else node


def _schedule(env_result: dict) -> dict[str, dict]:
    return {r["activity_id"]: r for r in env_result["schedule"]}


def _constraint_marker(i: int, c: dict, sched: dict, required_day: int, milestone_activity: str) -> dict:
    kind = c["kind"]
    frm, to = _node_activity(c["frm"]), _node_activity(c["to"])
    if kind == "duration":
        act, day = frm, sched[frm]["ef"]
    elif kind == "precedence":
        act, day = frm, sched[frm]["es"]  # "frm starts after to finishes": marker where the successor starts
    elif kind == "release":
        act, day = frm, sched[frm]["es"]
    else:  # deadline: Z -> milestone finish
        act, day = to or milestone_activity, required_day
    return {"id": f"binding:{i}", "kind": "binding", "subkind": kind, "activity_id": act, "day": day,
            "label": c["description"], "weight": c["weight"], "frm": c["frm"], "to": c["to"],
            "evidence": [common.source_evidence(s) for s in c.get("sources", [])],
            "source": f"diagnose.result.milestones[0].certificate.constraints[{i}]"}


def _lever_evidence(state, lv_id: str) -> list[dict]:
    lv = state.lever(lv_id)
    return [e for e in (common.fact_evidence(state, f) for f in lv.fact_ids) if e]


def export(state=None) -> dict:
    from cpath import registry
    from cpath.engine import stn

    t0 = time.perf_counter()
    registry.load_plugins()
    state = state if state is not None else common.load_state()
    A = registry.ANALYZERS
    diag = A["diagnose"].run(state, None)
    rec = A["recover"].run(state, None)
    rsk = A["risk"].run(state, None)
    ask = A["ask"].run(state, None)
    D, R, K, Q = diag.result, rec.result, rsk.result, ask.result
    ms = D["milestones"][0]
    m = state.milestone(ms["milestone_id"])
    sched = _schedule(D)

    # ---- rows (baseline nominal schedule from diagnose)
    acts = {a.id: a for a in state.activities}
    rows = []
    for r in sorted(D["schedule"], key=lambda r: (r["es"], r["ef"], r["activity_id"])):
        a = acts[r["activity_id"]]
        rows.append({**{k: r[k] for k in ("activity_id", "name", "es", "ef", "ls", "lf", "total_float")},
                     "package": a.package, "nominal_days": a.duration.nominal_days,
                     "outcomes": a.duration.outcomes, "probs": a.duration.probs,
                     "evidence": [e for e in (common.fact_evidence(state, f) for f in a.fact_ids) if e]})

    markers: list[dict] = []
    cert = ms["certificate"]
    chain_acts: list[str] = []
    for i, c in enumerate(cert.get("constraints") or []):
        mk = _constraint_marker(i, c, sched, m.required_day, m.activity)
        markers.append(mk)
        if c["kind"] == "duration" and mk["activity_id"] not in chain_acts:
            chain_acts.append(mk["activity_id"])

    # ---- interventions: single-lever effects + counterfactual flags over every subset
    cf = (R.get("counterfactuals") or {}).get(m.id) or {}
    cf_levers = cf.get("levers") or {}
    effects = []
    for e in R.get("effects", []):
        lv = state.lever(e["lever_id"])
        flags = cf_levers.get(lv.id, {})
        cert_e = e.get("certificate") or {}
        eff = {"lever_id": lv.id, "name": lv.name, "target": lv.target, "effect_days": lv.effect_days,
               "cost_usd": e["cost_usd"], "days_gained": e["days_gained"], "zero_alone": e["zero_impact"],
               "zero_impact_all_subsets": flags.get("zero_impact"), "subsets_checked": flags.get("subsets_checked"),
               "complementary_with": flags.get("complementary_with", []),
               "substitutes_with": flags.get("substitutes_with", []), "reason": e["reason"],
               "certificate": None if not cert_e else {"kind": cert_e.get("kind"), "claim": cert_e.get("claim")},
               "valid_until_day": lv.valid_until_day, "evidence": _lever_evidence(state, lv.id)}
        effects.append(eff)
        if e["zero_impact"]:
            never = bool(flags.get("zero_impact"))
            label = (f"{lv.id} gains 0 days added to any of the {flags.get('subsets_checked')} combinations of the "
                     f"other levers" if never else
                     f"{lv.id} gains 0 days alone" + (f"; helps together with {', '.join(flags['complementary_with'])}"
                                                      if flags.get("complementary_with") else
                                                      "; helps only once other levers move the binding chain"))
            markers.append({"id": f"zero:{lv.id}", "kind": "zero_impact", "subkind": "never" if never else "alone",
                            "activity_id": lv.target, "day": sched[lv.target]["ef"], "lever_id": lv.id,
                            "label": label, "detail": e["reason"],
                            "certificate": eff["certificate"], "cost_usd": e["cost_usd"],
                            "evidence": eff["evidence"],
                            "source": f"recover.result.effects[{lv.id}] + recover.result.counterfactuals.{m.id}"})

    # ---- plans (recovery actions) and the schedule each produces at nominal durations
    plans = []
    bp = R.get("best_plan")
    if bp:
        plans.append({"id": "recover", "label": "Cheapest certified recovery (deterministic, nominal durations)",
                      "lever_ids": bp["lever_ids"], "cost_usd": bp["cost_usd"],
                      "new_earliest_day": bp["new_earliest_day"],
                      "claim": (R.get("optimality") or {}).get("claim"), "source": "recover.result.best_plan"})
    kb = K.get("best_plan")
    if kb:
        plans.append({"id": "risk", "label": f"Cheapest plan validated at the {K.get('minimum'):.0%} reliability "
                      "target (modeled)", "lever_ids": kb["lever_ids"], "cost_usd": kb["cost_usd"],
                      "new_earliest_day": kb.get("new_earliest_day"), "p_on_time": kb.get("p_on_time"),
                      "p_on_time_lcb": kb.get("p_on_time_lcb"),
                      "validation_n": (kb.get("validation") or {}).get("n"), "source": "risk.result.best_plan"})
    dec = Q.get("decision") or {}
    for p in plans:
        after = A["diagnose"].run(stn.apply_levers(state, p["lever_ids"]), None).result
        p["schedule"] = {r["activity_id"]: {"es": r["es"], "ef": r["ef"], "total_float": r["total_float"]}
                         for r in after["schedule"]}
        p["milestone_earliest_day"] = after["milestones"][0]["earliest_day"]
        for lid in p["lever_ids"]:
            lv = state.lever(lid)
            e = next((x for x in effects if x["lever_id"] == lid), None)
            loo = (cf.get("leave_one_out") or {}).get(lid) if p["id"] == "recover" else None
            markers.append({"id": f"plan:{p['id']}:{lid}", "kind": "recovery", "subkind": p["id"], "plan": p["id"],
                            "activity_id": lv.target, "day": sched[lv.target]["ef"], "lever_id": lid,
                            "plan_finish_day": p["schedule"][lv.target]["ef"],
                            "label": f"{lv.name}: {lv.target} shortened by {lv.effect_days} d "
                                     f"(${(R.get('prices') or {}).get(lid, lv.cost_usd):,.0f} modeled)",
                            "days_gained_alone": None if e is None else e["days_gained"],
                            "leave_one_out_days": loo, "cost_usd": (R.get("prices") or {}).get(lid),
                            "evidence": _lever_evidence(state, lid), "source": f"{p['source']}.lever_ids"})

    # ---- information actions: today's decision from the ask analyzer
    info = {"decision": {k: dec.get(k) for k in ("choice", "option", "question_id", "reserve", "lever_ids_now",
                                                  "executes_day", "value", "saving_vs_act", "rule")},
            "comparison": Q.get("comparison"), "approval_latency_days": Q.get("approval_latency_days")}
    asks = {a["question_id"]: a for a in Q.get("ask", [])}
    for qn in state.questions:
        a = asks.get(qn.id)
        ev = [e for e in (common.fact_evidence(state, f) for f in common.facts_mentioning(state, "question", qn.id))
              if e]
        dc = next((d for d in Q.get("dont_chase", []) if d["question_id"] == qn.id), None)
        if dec.get("question_id") == qn.id:
            markers.append({"id": f"ask:{qn.id}", "kind": "information", "subkind": "ask", "activity_id": qn.latent,
                            "day": Q["today"], "question_id": qn.id,
                            "label": f"Ask {qn.id} today ({dec.get('option')}); net value of information "
                                     f"${a['net_value']:,.2f} (modeled)" if a else f"Ask {qn.id}",
                            "net_value": a["net_value"] if a else None, "cost_usd": qn.cost_usd,
                            "evidence": ev, "source": "ask.result.decision"})
            if a:
                markers.append({"id": f"answer:{qn.id}", "kind": "information", "subkind": "answer",
                                "activity_id": qn.latent, "day": a["answer_day"], "question_id": qn.id,
                                "label": f"Answer to {qn.id} expected on day {a['answer_day']}",
                                "evidence": ev, "source": f"ask.result.ask[{qn.id}].answer_day"})
        elif dc is not None:
            markers.append({"id": f"dont_chase:{qn.id}", "kind": "information", "subkind": "dont_chase",
                            "activity_id": qn.latent, "day": Q["today"], "question_id": qn.id,
                            "label": f"Not worth asking {qn.id} ({dc['reason']})", "detail": dc.get("detail"),
                            "number": dc.get("number"), "evidence": ev, "source": "ask.result.dont_chase"})
    for lid in dec.get("reserve") or []:
        lv = state.lever(lid)
        markers.append({"id": f"reserve:{lid}", "kind": "information", "subkind": "reserve", "activity_id": lv.target,
                        "day": dec.get("executes_day"), "lever_id": lid,
                        "label": f"Hold {lid} for ${lv.reservation.cost_usd:,.0f} (modeled), {lv.reservation.hold_days}"
                                 f" days, executes day {dec.get('executes_day')}" if lv.reservation else f"Hold {lid}",
                        "evidence": _lever_evidence(state, lid), "source": "ask.result.decision.reserve"})
    for lv in state.levers:
        if lv.valid_until_day is not None and lv.valid_until_day >= state.today:
            markers.append({"id": f"expiry:{lv.id}", "kind": "information", "subkind": "expiry",
                            "activity_id": lv.target, "day": lv.valid_until_day, "lever_id": lv.id,
                            "label": f"Last day to buy {lv.id}: day {lv.valid_until_day}",
                            "evidence": _lever_evidence(state, lv.id), "source": f"project.levers[{lv.id}].valid_until_day"})

    req_ev = [e for e in (common.fact_evidence(state, f) for f in m.fact_ids) if e]
    runtime = round(time.perf_counter() - t0, 2)
    return {
        "schema": "axiom.research.interactive.timeline/v1",
        "figure_id": FIGURE_ID,
        "title": "Project Alpha timeline: binding chain, zero-impact levers and recovery actions, each linked to its evidence",
        "provenance": common.provenance(
            FIGURE_ID, ENGINE_FUNCTIONS,
            parameters={"milestone": m.id, "plans": [p["id"] for p in plans]},
            seeds={"risk": "cpath.analyzers.risk SEED=0, N_SEARCH=2000, N_VALID=10000", "ask": "exact enumeration"},
            notes=["Bars are the nominal earliest schedule (diagnose). Plan schedules apply the plan's levers at "
                   "nominal durations; the reliability of the chance-constrained plan is modeled, not shown by a bar.",
                   "Binding constraints are the edges of the engine's infeasibility certificate (a closed chain whose "
                   "weights sum below zero), each with the source spans the engine attached.",
                   "Run ids of the analyzer envelopes: " + ", ".join(f"{e.analyzer}={e.run_id}"
                                                                     for e in (diag, rec, rsk, ask))],
            runtime_s=runtime),
        "project": {"project_id": state.project_id, "name": state.name, "day0_date": str(state.day0_date),
                    "today": state.today, "milestone_id": m.id, "milestone_name": m.name,
                    "milestone_activity": m.activity, "required_day": m.required_day, "synthetic": True},
        "milestone": {"earliest_day": ms["earliest_day"], "slip_days": ms["slip_days"], "feasible": ms["feasible"],
                      "certificate": {"kind": cert.get("kind"), "claim": cert.get("claim"), "total": cert.get("total")},
                      "relaxation": {k: (D.get("relaxation") or {}).get(m.id, {}).get(k) for k in ("delta", "claim")},
                      "required_evidence": req_ev},
        "chain_activities": chain_acts,
        "rows": rows,
        "effects": effects,
        "plans": plans,
        "information": info,
        "markers": markers,
        "documents": common.document_meta(state),
    }
