"""Interactive mathematics for the "Under the hood" and "Try it yourself" views.

Every function takes a `ProjectState` (Project Alpha, a scenario session, or a public fixture) and returns JSON with
`label` ("modeled": computed under the project's stated distributions, never observed), `units`, `assumptions`,
`ranges` (accepted parameter ranges) and `result_class`:

* ``proven_optimal``      exact for the stated model (STN longest paths, exhaustive subset enumeration, exact
                          expectimax over the enumerated joint belief)
* ``validated_feasible``  a chance-constraint claim whose one-sided lower bound on fresh samples meets the target
* ``estimated``           a Monte Carlo estimate (sample size and seed given)
* ``heuristic``           a greedy / bounded method without an optimality guarantee

No number here comes from a language model. Engines: `cpath.engine.stn` (STN / CPM), `optimize` (exact
minimum-price lever subset), `counterfactual`, `chance` (stochastic recovery), `voi` (expectimax VOI),
`verify_alloc` (verification ranking), `cpath.v6.meta` (controller decision boundaries).
"""
from __future__ import annotations

import time
from typing import Any, Optional

import numpy as np

from cpath.schemas import ProjectState

LABEL = "modeled"
LIMITS = {"lever_ids": "subset of the project's levers", "delay_days": (1, 365), "required_day": (0, 2000),
          "p": (0.5, 0.999), "budget_usd": (0, 10_000_000), "delay_cost_usd_per_day": (0, 1_000_000),
          "n_search": (200, 20_000), "sweep_points": (2, 41)}


def _base(units: dict, assumptions: list[str], result_class: str, **data) -> dict:
    return {"label": LABEL, "units": units, "assumptions": assumptions, "ranges": LIMITS,
            "result_class": result_class, **data}


def _ms(state: ProjectState, milestone: Optional[str]):
    return state.milestone(milestone) if milestone else state.milestones[0]


def _check_levers(state: ProjectState, ids: list[str]) -> list[str]:
    known = {lv.id for lv in state.levers}
    bad = [i for i in ids if i not in known]
    if bad:
        raise ValueError(f"unknown lever(s): {bad}")
    return list(dict.fromkeys(ids))


def _rows(state: ProjectState) -> tuple[dict, list[dict]]:
    from cpath.engine import stn

    sched = stn.compute_schedule(state)
    names = {a.id: a.name for a in state.activities}
    rows = [{"activity_id": a, "name": names.get(a, a), "es": sched.es[a], "ef": sched.ef[a],
             "ls": sched.ls.get(a), "lf": sched.lf.get(a), "total_float": sched.total_float.get(a),
             "critical": sched.total_float.get(a) is not None and sched.total_float[a] <= 0 and
             a not in sched.unconstrained} for a in sched.order]
    ms = {m.id: {"required_day": m.required_day, "earliest_day": sched.ef[m.activity],
                 "slip_days": max(0, sched.ef[m.activity] - m.required_day)} for m in state.milestones}
    return ms, rows


ASSUME_STN = ["nominal durations (no uncertainty) on the precedence network with lags, releases and windows",
              "a lever shortens its target activity (or advances its release) by its stated effect days",
              "days are project days from day 0; float is relative to the milestone required days"]


def schedule(state: ProjectState, lever_ids: Optional[list[str]] = None) -> dict:
    """Before / after nominal schedules for a lever set (STN longest paths: exact)."""
    from cpath.engine import stn

    ids = _check_levers(state, lever_ids or [])
    ms0, before = _rows(state)
    ms1, after = _rows(stn.apply_levers(state, ids)) if ids else (ms0, before)
    by0 = {r["activity_id"]: r for r in before}
    moved = [{"activity_id": r["activity_id"], "ef_before": by0[r["activity_id"]]["ef"], "ef_after": r["ef"],
              "delta_days": r["ef"] - by0[r["activity_id"]]["ef"]} for r in after
             if r["ef"] != by0[r["activity_id"]]["ef"]]
    lv = {x.id: x for x in state.levers}
    return _base({"time": "project day", "cost": "USD (modeled list price)"}, ASSUME_STN, "proven_optimal",
                 lever_ids=ids, cost_usd=float(sum(lv[i].cost_usd for i in ids)), milestones_before=ms0,
                 milestones_after=ms1, before=before, after=after, moved=moved)


def graph(state: ProjectState, milestone: Optional[str] = None) -> dict:
    """Dependency graph with the critical (binding) chain to a milestone."""
    from cpath.engine import stn

    m = _ms(state, milestone)
    ms, rows = _rows(state)
    sched = stn.compute_schedule(state)
    chain = stn.chain_activities(sched, m.activity, state)
    nodes = [{"id": r["activity_id"], "name": r["name"], "es": r["es"], "ef": r["ef"], "float": r["total_float"],
              "critical": r["activity_id"] in chain} for r in rows]
    edges = [{"from": p.before, "to": p.after, "lag_days": p.lag_days, "max_lag_days": p.max_lag_days,
              "critical": p.before in chain and p.after in chain} for p in state.precedences]
    return _base({"time": "project day"}, ASSUME_STN, "proven_optimal", milestone_id=m.id, nodes=nodes,
                 edges=edges, critical_path=chain, milestone=ms[m.id])


def propagate(state: ProjectState, activity: str, delay_days: int, milestone: Optional[str] = None) -> dict:
    """Delay propagation: lengthen one activity and recompute every finish (exact on the STN)."""
    if not LIMITS["delay_days"][0] <= int(delay_days) <= LIMITS["delay_days"][1]:
        raise ValueError("delay_days must be 1..365")
    acts = {a.id: a for a in state.activities}
    if activity not in acts:
        raise ValueError(f"unknown activity {activity}")
    s2 = state.model_copy(deep=True)
    for a in s2.activities:
        if a.id == activity:
            a.duration.nominal_days += int(delay_days)
            if a.duration.outcomes:
                a.duration.outcomes = [o + int(delay_days) for o in a.duration.outcomes]
    ms0, before = _rows(state)
    ms1, after = _rows(s2)
    by0 = {r["activity_id"]: r for r in before}
    affected = [{"activity_id": r["activity_id"], "delta_days": r["ef"] - by0[r["activity_id"]]["ef"]}
                for r in after if r["ef"] != by0[r["activity_id"]]["ef"]]
    m = _ms(state, milestone)
    absorbed = int(delay_days) - (ms1[m.id]["earliest_day"] - ms0[m.id]["earliest_day"])
    return _base({"time": "days"}, ASSUME_STN, "proven_optimal", activity=activity, delay_days=int(delay_days),
                 milestone_id=m.id, milestone_before=ms0[m.id], milestone_after=ms1[m.id],
                 absorbed_by_float_days=absorbed, affected=affected)


def recovery(state: ProjectState, milestone: Optional[str] = None, required_day: Optional[int] = None,
             budget_usd: Optional[float] = None) -> dict:
    """Minimum-cost deterministic recovery: the cheapest lever subset meeting the deadline (exhaustive)."""
    from cpath.engine import optimize

    m = _ms(state, milestone)
    req = m.required_day if required_day is None else int(required_day)
    t0 = time.perf_counter()
    res = optimize.public(optimize.optimize(state, {m.id: req}, budget_usd))
    return _base({"cost": "USD (modeled)", "time": "project day"},
                 ASSUME_STN + ["minimum price over every valid lever subset (exclusions and prerequisites honoured)"],
                 "proven_optimal" if res.get("status") == "optimal" else "infeasible", milestone_id=m.id,
                 required_day=req, budget_usd=budget_usd, result=res,
                 solver={"method": "exhaustive subset enumeration", "n_subsets": res.get("n_subsets"),
                         "n_feasible": res.get("n_feasible"), "ms": int((time.perf_counter() - t0) * 1000)})


ASSUME_MC = ["durations follow the project's stated discrete outcome distributions with shared factors "
             "(common random numbers across lever sets)",
             "search set and validation set are independent streams; reported P is the search estimate unless "
             "labelled validation"]


def frontier(state: ProjectState, milestone: Optional[str] = None, required_day: Optional[int] = None,
             budget_usd: Optional[float] = None, n_search: int = 2000) -> dict:
    """Pareto frontier: cheapest lever set at each modeled P(on time)."""
    from cpath.engine import chance

    m = _ms(state, milestone)
    n = max(LIMITS["n_search"][0], min(int(n_search), LIMITS["n_search"][1]))
    pts = chance.frontier(state, m.id, n_search=n, max_usd=budget_usd, required_day=required_day)
    return _base({"cost": "USD (modeled)", "p_on_time": "probability"}, ASSUME_MC, "estimated", milestone_id=m.id,
                 required_day=required_day or m.required_day, n_search=n, seed=0,
                 points=[{"lever_ids": p["lever_ids"], "cost_usd": p["cost_usd"], "p_on_time": p["p_on_time"]}
                         for p in pts])


def distribution(state: ProjectState, lever_ids: Optional[list[str]] = None, milestone: Optional[str] = None,
                 n_search: int = 2000) -> dict:
    """Completion-day distribution of a milestone with a lever set (Monte Carlo, CRN)."""
    from cpath.engine import chance

    ids = _check_levers(state, lever_ids or [])
    m = _ms(state, milestone)
    n = max(LIMITS["n_search"][0], min(int(n_search), LIMITS["n_search"][1]))
    T = chance.finish_tensor(state, n, 0, chance.SEARCH_STREAM, None)
    i = T.row(ids)
    if i is None:
        raise ValueError("lever set is not a valid combination (exclusions / prerequisites)")
    f = np.asarray(T.finish[m.id][i])
    days, counts = np.unique(f, return_counts=True)
    return _base({"time": "project day", "probability": "fraction of samples"}, ASSUME_MC, "estimated",
                 milestone_id=m.id, required_day=m.required_day, lever_ids=ids, n=n, seed=0,
                 histogram=[{"day": int(d), "p": round(float(c) / n, 6)} for d, c in zip(days, counts)],
                 p_on_time=round(float(np.mean(f <= m.required_day)), 6), mean_day=round(float(f.mean()), 3),
                 p10=int(np.percentile(f, 10)), p50=int(np.percentile(f, 50)), p90=int(np.percentile(f, 90)))


ASSUME_VOI = ["the joint belief over every uncertain duration and shared factor is enumerated exactly when within "
              "the engine cap (else Monte Carlo, labelled)", "a question's answer arrives after its stated delay; "
              "prices and option expiries follow the lever schedules", "losses are modeled USD: lever spend plus "
              "delay cost per day late"]


def decision(state: ProjectState, delay_cost_usd_per_day: float, day: Optional[int] = None,
             milestone: Optional[str] = None, budget_usd: Optional[float] = None) -> dict:
    """Act now / ask / reserve-then-ask / wait / do nothing: expected losses of each option (expectimax)."""
    from cpath.engine import voi

    m = _ms(state, milestone)
    t = state.today if day is None else int(day)
    r = voi.rank_questions(state, m.id, float(delay_cost_usd_per_day), today=t, max_usd=budget_usd)
    if r.get("needs_human_reason"):
        raise ValueError(r["needs_human_reason"])
    later = voi.rank_questions(state, m.id, float(delay_cost_usd_per_day), today=t + 1, max_usd=budget_usd)
    opts = [{"option": "act now", "lever_ids": r["act"]["lever_ids"], "expected_loss_usd": r["act"]["value"]},
            {"option": "do nothing", "expected_loss_usd": r["act"]["nothing"]},
            {"option": "wait one day", "expected_loss_usd": later["decision"]["value"]}]
    for q in r.get("ask", []):
        opts.append({"option": ("reserve, then ask " if q.get("reserve") else "ask ") + q["question_id"],
                     "question_id": q["question_id"], "reserve": q.get("reserve") or [],
                     "expected_loss_usd": q["Q_ask"], "net_value_usd": q.get("net_value")})
    exact = bool(r["belief"].get("exact"))
    return _base({"loss": "USD (modeled)"}, ASSUME_VOI, "proven_optimal" if exact else "estimated",
                 milestone_id=m.id, day=t, delay_cost_usd_per_day=float(delay_cost_usd_per_day),
                 choice=r["decision"]["choice"], value_usd=r["decision"]["value"],
                 options=sorted(opts, key=lambda o: o["expected_loss_usd"]), belief=r["belief"])


def voi_ranking(state: ProjectState, delay_cost_usd_per_day: float, day: Optional[int] = None,
                milestone: Optional[str] = None) -> dict:
    """Questions ranked by net value of information (E[loss | act now] - E[loss | ask, then act], net of cost)."""
    from cpath.engine import voi

    m = _ms(state, milestone)
    r = voi.rank_questions(state, m.id, float(delay_cost_usd_per_day), today=state.today if day is None else int(day))
    if r.get("needs_human_reason"):
        raise ValueError(r["needs_human_reason"])
    rows = [{"question_id": q["question_id"], "gross_value_usd": q.get("gross_value"),
             "net_value_usd": q.get("net_value"), "cost_usd": q.get("cost_usd"), "delay_days": q.get("delay_days"),
             "worth_asking": (q.get("net_value") or 0) > 0} for q in r.get("ask", [])]
    rows.sort(key=lambda x: -(x["net_value_usd"] or 0))
    return _base({"value": "USD (modeled)"}, ASSUME_VOI, "proven_optimal" if r["belief"].get("exact") else "estimated",
                 milestone_id=m.id, ranking=rows, dont_chase=r.get("dont_chase", []))


def verification(state: ProjectState, budget_usd: Optional[float] = None) -> dict:
    """Which facts to verify first (greedy by marginal net value per dollar; heuristic, adaptive)."""
    from cpath.engine import verify_alloc

    r = verify_alloc.allocate(state, budget_usd)
    return _base({"value": "USD (modeled)", "cost": "USD"},
                 ["value of verifying a fact = expected reduction in decision loss given the stated reader "
                  "accuracies", "greedy allocation: not guaranteed optimal (a brute-force reference exists for "
                  "small instances)"], "heuristic", budget_usd=budget_usd,
                 plan=r.get("plan", []), spent_usd=r.get("spent_usd"), net_value_usd=r.get("net_value_usd"),
                 method=r.get("method"))


def counterfactuals(state: ProjectState, milestone: Optional[str] = None,
                    lever_ids: Optional[list[str]] = None) -> dict:
    """Single-lever, pair and leave-one-out effects on the milestone finish (exact re-solves)."""
    from cpath.engine import counterfactual

    m = _ms(state, milestone)
    r = counterfactual.analyze_direct(state, state.levers, m.id, chosen=_check_levers(state, lever_ids or []) or None)
    return _base({"time": "days"}, ASSUME_STN, "proven_optimal", milestone_id=m.id, result=r)


def infeasibility(state: ProjectState, milestone: Optional[str] = None, required_day: Optional[int] = None,
                  p: Optional[float] = None, budget_usd: Optional[float] = None) -> dict:
    """Why a deadline (and optionally a reliability target within a budget) cannot be met, and the minimal
    relaxations: STN minimum deadline relaxation with the conflict witness; chance-constraint relaxations."""
    from cpath.engine import stn

    m = _ms(state, milestone)
    req = m.required_day if required_day is None else int(required_day)
    s2 = state.model_copy(update={"milestones": [x.model_copy(update={"required_day": req}) if x.id == m.id else x
                                                 for x in state.milestones]})
    rel = stn.minimum_relaxation(s2, m.id)
    out = {"milestone_id": m.id, "required_day": req, "deterministic": rel}
    rc = "proven_optimal"
    if p is not None:
        if not LIMITS["p"][0] <= float(p) <= LIMITS["p"][1]:
            raise ValueError("p must be in [0.5, 0.999]")
        from cpath.v6.conductor import relaxations

        out["chance"] = relaxations(state, m.id, float(p), req, budget_usd)
        rc = "validated_feasible"
    return _base({"time": "days", "cost": "USD (modeled)"}, ASSUME_STN + ASSUME_MC, rc, **out)


def solver_stats() -> dict:
    from cpath.engine import chance

    return _base({}, ["process-local counters since start"], "estimated", chance_cache=dict(chance.CACHE_STATS))


def sweep(state: ProjectState, parameter: str, values: list[float], milestone: Optional[str] = None,
          budget_usd: Optional[float] = None, delay_cost_usd_per_day: Optional[float] = None) -> dict:
    """One-parameter sweeps: `reliability` (min validated cost per target), `deadline` (min deterministic recovery
    cost per required day), `delay_cost` (expectimax choice per USD/day), `budget` (best modeled P within budget)."""
    from cpath.engine import chance, optimize, voi

    if not LIMITS["sweep_points"][0] <= len(values) <= LIMITS["sweep_points"][1]:
        raise ValueError("2..41 sweep values")
    m = _ms(state, milestone)
    rows: list[dict[str, Any]] = []
    if parameter == "reliability":
        for v in values:
            r = chance.min_cost_for_reliability(state, m.id, float(v), max_usd=budget_usd)
            a = r.get("accepted")
            rows.append({"x": v, "status": r.get("status"), "cost_usd": a["cost_usd"] if a else None,
                         "lever_ids": a["lever_ids"] if a else None,
                         "lower_bound": a["validation"]["lcb"] if a else None})
        rc = "validated_feasible"
    elif parameter == "deadline":
        for v in values:
            r = optimize.optimize(state, {m.id: int(v)}, budget_usd)
            rows.append({"x": int(v), "status": r.get("status"), "cost_usd": r.get("cost_usd"),
                         "lever_ids": r.get("chosen")})
        rc = "proven_optimal"
    elif parameter == "delay_cost":
        for v in values:
            r = voi.rank_questions(state, m.id, float(v), max_usd=budget_usd)
            rows.append({"x": v, "choice": r["decision"]["choice"], "value_usd": r["decision"]["value"]})
        rc = "proven_optimal"
    elif parameter == "budget":
        pts = chance.frontier(state, m.id)
        for v in values:
            best = max((p for p in pts if p["cost_usd"] <= float(v)), key=lambda p: p["p_on_time"], default=None)
            rows.append({"x": v, "p_on_time": best["p_on_time"] if best else 0.0,
                         "lever_ids": best["lever_ids"] if best else []})
        rc = "estimated"
    else:
        raise ValueError("parameter must be one of reliability, deadline, delay_cost, budget")
    return _base({"x": {"reliability": "probability", "deadline": "project day", "delay_cost": "USD/day",
                        "budget": "USD"}[parameter]}, ASSUME_STN + ASSUME_MC, rc, parameter=parameter,
                 milestone_id=m.id, rows=rows)
