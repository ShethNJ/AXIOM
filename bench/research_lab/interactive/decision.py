"""I2 exporter: act / ask / reserve / wait decision maps from the ACTUAL decision engine (cpath.engine.voi).

Every cell is one call to `voi.rank_questions` (the production joint engine that the `ask` analyzer and the
`ours` policy in cpath.engine.policies use) with the analyzer's own settings: approval latency
`cpath.analyzers.ask.APPROVAL_LATENCY_DAYS` (unless the sweep varies it), the contract's delay loss
(`chance.delay_loss_from`) when the rate equals the contract fact, the milestone's required day, exact enumeration
of the joint belief. The exporter only changes INPUTS:

Sweep "prior_cost" (the economics of one question):
  x = prior P(adverse outcome) of the question's latent activity: its duration probs become [1 - p, p] over its two
      outcomes (Project Alpha: Q-XFMR-WITNESS reveals XFMR-FAB, 60 d vs 67 d with rework);
  y = the question's cost in USD; facet = delay cost USD/day.
Sweep "rate_day" (stakes and timing):
  x = delay cost USD/day; y = decision day (the engine's `today` argument; lever prices, expiry and answer days
  follow it, project progress does not); facet = approval latency in days (`approval_latency_days`).
"""
from __future__ import annotations

import time
from typing import Optional, Sequence

from bench.research_lab.interactive import common

FIGURE_ID = "I2"
ENGINE_FUNCTIONS = ["cpath.engine.voi.rank_questions", "cpath.engine.chance.delay_loss_from",
                    "cpath.analyzers.ask.resolve", "cpath.analyzers.ask.APPROVAL_LATENCY_DAYS"]

DEFAULT_GRID = {
    "prior_cost": {
        "x": [round(0.05 * i, 2) for i in range(1, 13)],          # 0.05 .. 0.60
        "y": [1000.0 * i for i in range(0, 12)],                  # $0 .. $11,000
        "facet": [5000.0, 10000.0, 20000.0, 40000.0],
    },
    "rate_day": {
        "x": [0.0, 2500.0, 5000.0, 7500.0, 10000.0, 15000.0, 20000.0, 30000.0, 40000.0, 60000.0],
        "y": list(range(0, 12)),                                  # decision day 0 .. 11
        "facet": [0, 1, 2],
    },
}
TINY_GRID = {
    "prior_cost": {"x": [0.25, 0.5], "y": [0.0, 3000.0], "facet": [20000.0]},
    "rate_day": {"x": [20000.0], "y": [0, 4], "facet": [1]},
}

CLASSES = ["act now", "do nothing", "ask", "ask + commit now", "reserve+ask", "wait", "wait + commit now",
           "reserve+wait"]


def decision_class(res: dict) -> str:
    """The engine's chosen action as one of CLASSES (from decision.choice / option / lever fields)."""
    d = res["decision"]
    ch = d["choice"]
    if ch == "act now":
        bought = list(d.get("lever_ids_now") or []) + [x["lever_id"] for x in d.get("scheduled_purchases") or []]
        return "act now" if bought else "do nothing"
    if ch in ("ask", "wait") and (d.get("lever_ids_now") or d.get("scheduled_purchases")):
        return f"{ch} + commit now"
    return ch


def _cell(res: dict) -> dict:
    d = res["decision"]
    return {
        "class": decision_class(res),
        "choice": d["choice"], "option": d.get("option"), "rule": d.get("rule"),
        "question_id": d.get("question_id"), "reserve": d.get("reserve", []),
        "lever_ids_now": d.get("lever_ids_now", []),
        "scheduled_purchases": d.get("scheduled_purchases", []),
        "executes_day": d.get("executes_day"),
        "value": d.get("value"), "saving_vs_act": d.get("saving_vs_act"),
        "act": {"value": res["act"]["value"], "lever_ids": res["act"]["lever_ids"]},
        "nothing": res["act"]["nothing"],
        "options": [{"option": c["option"], "detail": c.get("detail"), "value": c.get("value"),
                     "chosen": bool(c.get("chosen"))} for c in res["comparison"]],
        "questions": [{"question_id": q["question_id"], "net_value": q["net_value"], "gross_value": q["gross_value"],
                       "value_if_free_and_instant": q["value_if_free_and_instant"], "Q_ask": q["Q_ask"],
                       "ask_alone": q["ask_alone"], "answer_day": q["answer_day"], "cost_usd": q["cost_usd"],
                       "reserve": q["reserve"], "commit_now": q["commit_now"],
                       "dont_chase": q.get("dont_chase")} for q in res["ask"]],
        "two_step": None if not res.get("two_step") else {
            "value": res["two_step"]["value"], "net_value": res["two_step"]["net_value"],
            "first_action": res["two_step"]["first_action"]},
        "belief": f"{res['belief']['method']} ({res['belief']['scenarios']} scenarios)",
        "needs_human_reason": res.get("needs_human_reason"),
    }


def _with_prior_and_cost(state, qid: str, p: Optional[float], cost: Optional[float]):
    s = state.model_copy(deep=True)
    q = next(x for x in s.questions if x.id == qid)
    if cost is not None:
        q.cost_usd = float(cost)
    if p is not None:
        a = s.activity(q.latent)
        if not a.duration.outcomes or len(a.duration.outcomes) != 2:
            raise ValueError(f"{q.latent}: the prior sweep needs exactly two outcomes")
        a.duration.probs = [round(1.0 - p, 12), round(p, 12)]
    return s


def rank_cell(state, milestone: str, rate: float, contract_loss, latency: int, today: Optional[int] = None):
    """One engine call, exactly as the exporter makes it (the tests call this to compare with a direct call)."""
    from cpath.engine import voi

    use_fact = contract_loss is not None and abs(contract_loss.usd_per_day - rate) < 1e-9
    m = state.milestone(milestone)
    return voi.rank_questions(state, milestone, float(rate), today=today, required_day=m.required_day,
                              approval_latency_days=int(latency), delay_loss=contract_loss if use_fact else None)


def export(state=None, grid: Optional[dict] = None, question_id: Optional[str] = None) -> dict:
    from cpath.analyzers import ask
    from cpath.engine import chance

    t0 = time.perf_counter()
    state = state if state is not None else common.load_state()
    grid = grid or DEFAULT_GRID
    m, req, usd, fid, _, _ = ask.resolve(state, None)
    dl, dprobs = chance.delay_loss_from(state, None, m.id)
    if dprobs:
        raise ValueError(f"delay cost unusable: {dprobs}")
    base = rank_cell(state, m.id, usd, dl, ask.APPROVAL_LATENCY_DAYS)
    qid = question_id or (base["ask"][0]["question_id"] if base["ask"] else state.questions[0].id)
    q = next(x for x in state.questions if x.id == qid)
    lat_act = state.activity(q.latent)
    lat = ask.APPROVAL_LATENCY_DAYS

    sweeps = []
    if "prior_cost" in grid:
        g = grid["prior_cost"]
        cells = []
        for fi, rate in enumerate(g["facet"]):
            for yi, cost in enumerate(g["y"]):
                for xi, p in enumerate(g["x"]):
                    s = _with_prior_and_cost(state, qid, p, cost)
                    cells.append({"f": fi, "xi": xi, "yi": yi, **_cell(rank_cell(s, m.id, rate, dl, lat))})
        sweeps.append({
            "id": "prior_cost",
            "title": f"Prior risk of {q.latent} x cost of asking {qid}",
            "x": {"param": "prior_p_adverse", "label": f"Prior P({q.latent} = {lat_act.duration.outcomes[-1]} d)",
                  "unit": "prob", "values": g["x"],
                  "base_value": lat_act.duration.probs[-1] if lat_act.duration.probs else None},
            "y": {"param": "question_cost_usd", "label": f"Cost of asking {qid} (modeled $)", "unit": "usd",
                  "values": g["y"], "base_value": q.cost_usd},
            "facet": {"param": "delay_cost_usd_per_day", "label": "Delay cost (modeled $/day)", "unit": "usd",
                      "values": g["facet"], "base_value": usd},
            "fixed": {"approval_latency_days": lat, "today": state.today, "required_day": req},
            "cells": cells,
        })
    if "rate_day" in grid:
        g = grid["rate_day"]
        cells = []
        for fi, latency in enumerate(g["facet"]):
            for yi, day in enumerate(g["y"]):
                for xi, rate in enumerate(g["x"]):
                    cells.append({"f": fi, "xi": xi, "yi": yi,
                                  **_cell(rank_cell(state, m.id, rate, dl, latency, today=int(day)))})
        sweeps.append({
            "id": "rate_day",
            "title": "Delay cost x decision day",
            "x": {"param": "delay_cost_usd_per_day", "label": "Delay cost (modeled $/day)", "unit": "usd",
                  "values": g["x"], "base_value": usd},
            "y": {"param": "today", "label": "Decision day", "unit": "day", "values": g["y"],
                  "base_value": state.today},
            "facet": {"param": "approval_latency_days", "label": "Approval latency (days)", "unit": "days",
                      "values": g["facet"], "base_value": lat},
            "fixed": {"prior": "project", "question_costs": "project", "required_day": req},
            "cells": cells,
        })

    levers = [{"id": lv.id, "name": lv.name, "valid_until_day": lv.valid_until_day,
               "cost_schedule": lv.cost_schedule, "reservation": None if lv.reservation is None else
               {"cost_usd": lv.reservation.cost_usd, "hold_days": lv.reservation.hold_days},
               "evidence": [e for e in (common.fact_evidence(state, f) for f in lv.fact_ids) if e]}
              for lv in state.levers if lv.valid_until_day is not None or lv.reservation is not None]
    questions = [{"id": x.id, "latent": x.latent, "cost_usd": x.cost_usd, "delay_days": x.delay_days,
                  "owner_role": x.owner_role,
                  "latent_outcomes": state.activity(x.latent).duration.outcomes,
                  "latent_probs": state.activity(x.latent).duration.probs,
                  "evidence": [e for e in (common.fact_evidence(state, f)
                                           for f in common.facts_mentioning(state, "question", x.id)) if e]}
                 for x in state.questions]
    n_cells = sum(len(s["cells"]) for s in sweeps)
    runtime = round(time.perf_counter() - t0, 2)
    return {
        "schema": "axiom.research.interactive.decision/v1",
        "figure_id": FIGURE_ID,
        "title": "Where asking, reserving, acting or waiting is the engine's choice (modeled, synthetic)",
        "provenance": common.provenance(
            FIGURE_ID, ENGINE_FUNCTIONS,
            parameters={"milestone": m.id, "required_day": req, "question_swept": qid, "grid": grid,
                        "approval_latency_days_default": lat, "two_step": True, "n_cells": n_cells},
            seeds={"seed": 0, "belief": base["belief"]["method"]},
            notes=["Each cell is one voi.rank_questions call; the chosen action, every option's expected total cost "
                   "(modeled $: purchases + question + reservation + expected delay loss) and each question's net "
                   "value of information are the engine's own outputs.",
                   "Decision rule: one-step, overridden by the two-step lookahead when it is cheaper by more than "
                   "$0.01 (voi.TWO_STEP_MARGIN); cells decided by the two-step rule carry rule = 'two-step'.",
                   "Changing the decision day moves lever prices, expiries and answer days; it does not advance "
                   "project progress (activity durations and the required day are unchanged)."],
            runtime_s=runtime),
        "project": {"project_id": state.project_id, "name": state.name, "day0_date": str(state.day0_date),
                    "today": state.today, "milestone_id": m.id, "milestone_name": m.name, "required_day": req,
                    "synthetic": True},
        "delay_cost_fact": None if fid is None else {"fact_id": fid, "usd_per_day": usd,
                                                     **common.fact_evidence(state, fid)},
        "classes": CLASSES,
        "baseline": {"params": {"delay_cost_usd_per_day": usd, "approval_latency_days": lat, "today": state.today},
                     **_cell(base)},
        "questions": questions,
        "levers": levers,
        "sweeps": sweeps,
    }
