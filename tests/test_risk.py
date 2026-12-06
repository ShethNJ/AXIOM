"""V1 risk tests: hand-computed tiny networks, MC vs exact, CRN pairing, Wilson LCB, exclusions, needs_human.
All distributions here are synthetic test fixtures (not Project Alpha data)."""
from __future__ import annotations

import math

import numpy as np
import pytest

from cpath.analyzers.risk import RiskAnalyzer
from cpath.checkers.risk_checks import check_probability
from cpath.engine import chance, stn
from cpath.engine import stochastic as st
from cpath.schemas import (Activity, DelayCost, Document, Duration, Fact, JobProgram, Lever, Milestone, Precedence,
                           Probability, ProjectState, ResourceCapacity, SourceRef)
from test_engine import alpha as alpha_det


def _doc_fact(fid: str, value) -> tuple[Document, Fact]:
    text = f"synthetic fixture {fid}"
    d = Document(doc_id=f"D-{fid}", kind="note", sender="fixture", sent_day=0, text=text)
    return d, Fact(id=fid, value=value, role="forecast",
                   source=SourceRef(doc_id=d.doc_id, start=0, end=len(text), quote=text))


def tiny(series: bool = True, factor: bool = False, required: int = 7, levers=None) -> ProjectState:
    """A: {2: .5, 4: .5}; B: {3: .7, 5: .3}. Series: B after A, milestone = B.
    Parallel: C (1 day) after A and B, milestone = C."""
    acts = [Activity(id="A", name="A", duration=Duration(nominal_days=2, outcomes=[2, 4], probs=[0.5, 0.5]),
                     release_day=0, fact_ids=["F-A"]),
            Activity(id="B", name="B", duration=Duration(nominal_days=3, outcomes=[3, 5], probs=[0.7, 0.3]),
                     release_day=0)]
    precs = []
    if series:
        precs.append(Precedence(before="A", after="B"))
        ms = Milestone(id="M", name="M", activity="B", required_day=required)
    else:
        acts.append(Activity(id="C", name="C", duration=Duration(nominal_days=1)))
        precs += [Precedence(before="A", after="C"), Precedence(before="B", after="C")]
        ms = Milestone(id="M", name="M", activity="C", required_day=required)
    docs, facts = [], []
    d, f = _doc_fact("F-A", {"activity": "A"})
    docs.append(d)
    facts.append(f)
    if factor:
        acts[0].duration.factors = ["congestion"]
        d, f = _doc_fact("F-FAC", {"kind": "factor", "name": "congestion", "p_active": 0.5, "shift": {"A": 2}})
        docs.append(d)
        facts.append(f)
    return ProjectState(project_id="tiny", name="tiny (synthetic)", day0_date="2026-12-07", documents=docs,
                        facts=facts, activities=acts, precedences=precs, milestones=[ms], levers=levers or [])


LEVERS = [
    Lever(id="L1", name="L1", kind="shorten", target="A", effect_days=2, cost_usd=100),
    Lever(id="L2", name="L2", kind="shorten", target="B", effect_days=2, cost_usd=300),
    Lever(id="L3", name="L3", kind="shorten", target="B", effect_days=2, cost_usd=50, excludes=["L1", "L2"]),
    Lever(id="L4", name="L4 expired", kind="shorten", target="B", effect_days=5, cost_usd=1, valid_until_day=-1),
]


# --------------------------------------------------------------------------- hand-computed exact values


def test_series_by_hand():
    s = tiny(series=True)
    ex = st.enumerate_exact(s)
    stats = st.milestone_stats(st.evaluate(s, ex).finish["M"], 7, ex.weights)
    # A+B: 5 (.35), 7 (.15 + .35), 9 (.15)
    assert stats["p_on_time"] == pytest.approx(0.85)
    assert stats["expected_days_late"] == pytest.approx(0.30)
    assert stats["p50_day"] == 7 and stats["p90_day"] == 9


def test_parallel_by_hand():
    s = tiny(series=False, required=5)
    ex = st.enumerate_exact(s)
    stats = st.milestone_stats(st.evaluate(s, ex).finish["M"], 5, ex.weights)
    # max(A,B)+1 <= 5  <=>  A=2,B=3 (.35) or A=4,B=3 (.35)
    assert stats["p_on_time"] == pytest.approx(0.70)
    assert stats["expected_days_late"] == pytest.approx(0.30)  # late 1 day with prob .3


def test_factor_by_hand():
    s = tiny(series=True, factor=True)
    ex = st.enumerate_exact(s)
    assert ex.n == 8
    p = st.milestone_stats(st.evaluate(s, ex).finish["M"], 7, ex.weights)["p_on_time"]
    # A' = A + 2F in {2: .25, 4: .5, 6: .25}; P(A'+B <= 7) = .25 + .5*.7 = .60
    assert p == pytest.approx(0.60)


def test_mc_matches_exact():
    s = tiny(series=True, factor=True)
    ex = st.enumerate_exact(s)
    for ids in ([], ["L1"], ["L2"]):
        pe = st.milestone_stats(st.evaluate(s.model_copy(update={"levers": LEVERS}), ex, ids).finish["M"], 7,
                                ex.weights)["p_on_time"] if ids else 0.60
        ss = st.sample(s.model_copy(update={"levers": LEVERS}), 20000, seed=3, lever_ids=ids)
        pm = float((ss.finish["M"] <= 7).mean())
        assert abs(pm - pe) < 4 * math.sqrt(pe * (1 - pe) / 20000) + 1e-9


def test_nominal_equals_deterministic_engine():
    s = alpha_det()
    for ids in ([], ["L-SD-FAST"], ["L-SD-FAST", "L-CS-FAST", "L-SWGR-CREW"], ["L-SWGR-AIR"]):
        fin, ef = st.finish_days(s, np.array([a.duration.nominal_days for a in s.activities]), ids)
        sched = stn.compute_schedule(stn.apply_levers(s, ids))
        assert int(fin["ENERGIZE-H2"][0]) == sched.ef["ENERGIZE-H2"]
        assert {a.id: int(ef[0, i]) for i, a in enumerate(s.activities)} == sched.ef
    assert int(st.finish_days(s, np.array([a.duration.nominal_days for a in s.activities]))[0]["ENERGIZE-H2"][0]) == 102


# --------------------------------------------------------------------------- CRN and statistics


def test_crn_pairing():
    s = tiny(series=True, factor=True, levers=LEVERS)
    a = st.sample(s, 500, seed=11)
    b = st.sample(s, 500, seed=11, lever_ids=["L1"])
    a2 = st.sample(s, 500, seed=11)
    assert np.array_equal(a.finish["M"], a2.finish["M"])
    assert np.all(a.finish["M"] - b.finish["M"] == 2)  # A >= 2 always, so shortening by 2 moves every sample by 2
    c = st.sample(s, 500, seed=12)
    assert not np.array_equal(a.finish["M"], c.finish["M"])


def test_wilson_lcb():
    assert st.wilson_lower(0, 100) == 0.0
    assert st.wilson_lower(100, 100) < 1.0
    lo = st.wilson_lower(9000, 10000)
    assert 0.894 < lo < 0.9  # ~ .9 - 1.645 * .003
    assert st.wilson_lower(9000, 10000, z=2.13) < lo  # Bonferroni z is more conservative
    assert st.wilson_lower(900, 1000) < lo  # fewer samples => looser bound


# --------------------------------------------------------------------------- chance-constrained search


def test_chance_cheapest_and_validation():
    s = tiny(series=True, levers=LEVERS)
    r = chance.min_cost_for_reliability(s, "M", 0.95, n_search=2000, n_valid=10000, seed=0)
    assert r["status"] == "accepted" and not r["needs_human"]
    acc = r["accepted"]
    # L3 ($50) alone: A{2,4}+B{1,3} <= 7 always -> P=1 and it is the cheapest
    assert acc["lever_ids"] == ["L3"] and acc["cost_usd"] == 50
    assert acc["validation"]["stream"] != r["search"]["stream"]
    assert acc["validation"]["lcb"] >= 0.95
    assert acc["p_on_time_exact"] == pytest.approx(1.0)
    assert r["label"] == "modeled" and "FIXED" in r["policy_note"]
    k = r["k_claims"]
    assert r["alpha_per_claim"] == pytest.approx(0.05 / k)
    assert "L4" in r["search"]["levers_expired"] and "L4" not in r["search"]["levers_considered"]
    v = check_probability(Probability(milestone="M", minimum=0.95), s, r)
    assert v.passed, v.detail


def test_exclusions_respected():
    s = tiny(series=True, required=5, levers=LEVERS)
    subsets = [set(ids) for ids, _ in chance.lever_subsets(s)]
    assert {"L1", "L3"} not in subsets and not any({"L1", "L3"} <= x for x in subsets)
    assert not any("L4" in x for x in subsets)
    r = chance.min_cost_for_reliability(s, "M", 0.99)
    # needs A+B <= 5 surely: L1+L2 ($400); L1+L3 ($150) would do it but is excluded
    assert r["accepted"]["lever_ids"] == ["L1", "L2"] and r["accepted"]["cost_usd"] == 400


def test_unreachable_target():
    s = tiny(series=True, required=3, levers=LEVERS[:2])
    r = chance.min_cost_for_reliability(s, "M", 0.9)
    assert r["status"] == "unreachable" and r["needs_human"] and "No combination" in r["reason"]


def test_frontier_monotone():
    s = tiny(series=True, required=5, levers=LEVERS)
    fr = chance.frontier(s, "M")
    costs = [x["cost_usd"] for x in fr]
    ps = [x["p_on_time"] for x in fr]
    assert costs == sorted(costs) and all(b > a for a, b in zip(ps, ps[1:]))
    assert fr[0]["lever_ids"] == [] and fr[-1]["p_on_time"] == pytest.approx(1.0)


def test_min_expected_loss():
    s = tiny(series=True, levers=LEVERS)
    r = chance.min_expected_loss(s, "M", usd_per_day=1000)
    # no levers: E[late] = .3 day -> $300 loss; L3 ($50) removes all lateness -> $50
    assert r["lever_ids"] == ["L3"] and r["validation"]["expected_loss_usd"] == pytest.approx(50)


def test_checker_rejects_bad_claims():
    s = tiny(series=True, levers=LEVERS)
    r = chance.min_cost_for_reliability(s, "M", 0.95)
    bad = {**r, "accepted": {**r["accepted"], "validation": {**r["accepted"]["validation"], "stream": 0}}}
    assert not check_probability(Probability(milestone="M", minimum=0.95), s, bad).passed
    bad2 = {**r, "accepted": {**r["accepted"], "validation": {**r["accepted"]["validation"], "lcb": 0.9999}}}
    assert not check_probability(Probability(milestone="M", minimum=0.95), s, bad2).passed
    assert not check_probability(Probability(milestone="M", minimum=0.9999), s, r).passed


# --------------------------------------------------------------------------- unsupported input


@pytest.mark.parametrize("mutate,needle", [
    (lambda s: setattr(s.activities[0].duration, "probs", None), "without probs"),
    (lambda s: setattr(s.activities[0].duration, "probs", [0.5, 0.4]), "sum to"),
    (lambda s: setattr(s.activities[0].duration, "factors", ["ghost"]), "no factor fact"),
])
def test_unsupported_needs_human(mutate, needle):
    s = tiny(series=True, levers=LEVERS)
    mutate(s)
    probs = st.unsupported(s)
    assert any(needle in p for p in probs)
    env = RiskAnalyzer().run(s)
    assert env.needs_human and needle in env.reason
    assert chance.min_cost_for_reliability(s, "M", 0.9)["needs_human"]


def test_resource_capacity_needs_human():
    s = tiny(series=True, levers=LEVERS)
    job = JobProgram(job_id="j", raw_text="x", objective="max_p_on_time",
                     constraints=[Probability(milestone="M", minimum=0.9),
                                  ResourceCapacity(resource="crane", capacity=1)])
    env = RiskAnalyzer().run(s, job)
    assert env.needs_human and "resource capacity" in env.reason


# --------------------------------------------------------------------------- analyzer + panel on a stochastic Alpha


def alpha_stoch() -> ProjectState:
    """Project Alpha network with SYNTHETIC test distributions (not the demo's priors)."""
    s = alpha_det()
    acts = {a.id: a for a in s.activities}
    acts["SWGR-FAB"].duration = Duration(nominal_days=56, outcomes=[56, 63, 70], probs=[0.6, 0.3, 0.1],
                                         factors=["vendor-congestion"])
    acts["XFMR-FAB"].duration = Duration(nominal_days=60, outcomes=[60, 67, 74], probs=[0.5, 0.35, 0.15])
    acts["SWGR-SHIP"].duration = Duration(nominal_days=14, outcomes=[14, 18], probs=[0.8, 0.2])
    acts["SWGR-FAB"].fact_ids = ["F-SWGR-FAB"]
    d1, f1 = _doc_fact("F-SWGR-FAB", {"activity": "SWGR-FAB"})
    d2, f2 = _doc_fact("F-CONG", {"kind": "factor", "name": "vendor-congestion", "p_active": 0.2,
                                  "shift": {"SWGR-FAB": 7}})
    d3, f3 = _doc_fact("F-TARGET", {"kind": "reliability_target", "milestone": "ENERGIZE-H2", "minimum": 0.35})
    s.documents, s.facts = [d1, d2, d3], [f1, f2, f3]
    return s


def test_analyzer_and_panel():
    from cpath.ui.panels.risk import render
    from cpath.ui.render import collect_numbers

    s = alpha_stoch()
    env = RiskAnalyzer().run(s)
    r = env.result
    assert r["milestone_id"] == "ENERGIZE-H2" and r["target_source"] == "fact" and r["minimum"] == 0.35
    assert r["nominal"]["p_on_time"] == 0.0  # nominal is 7 days late and outcomes only lengthen
    assert r["nominal"]["new_earliest_day"] == 102
    bp = r["best_plan"]
    assert bp is not None and bp["p_on_time_lcb"] >= 0.35 and bp["p_on_time"] >= bp["p_on_time_lcb"]
    assert not env.needs_human, env.reason
    assert all(c.passed for c in env.checks)
    assert {x.doc_id for x in env.sources} >= {"D-F-SWGR-FAB", "D-F-CONG"}
    # exact enumeration available (3*3*2*2 = 36 scenarios): the validated plan's exact P >= target
    assert bp["p_on_time_exact"] >= 0.35
    html = render(env, s)
    nums = collect_numbers(html)
    assert nums["risk.reliable.p_on_time_lcb"] == bp["p_on_time_lcb"]
    assert nums["risk.nominal.p90_day"] == r["nominal"]["p90_day"]
    assert any(k.startswith("risk.frontier.") for k in nums)


def test_analyzer_job_targets_and_delay_cost():
    s = alpha_stoch()
    job = JobProgram(job_id="j", raw_text="x", objective="min_expected_loss",
                     constraints=[DelayCost(milestone="ENERGIZE-H2", usd_per_day=5000)])
    env = RiskAnalyzer().run(s, job)
    assert env.result["delay_cost_usd_per_day"] == 5000 and env.result["delay_cost_source"] == "job"
    assert env.result["best_plan"]["lever_ids"] == env.result["expected_loss"]["lever_ids"]
    job2 = JobProgram(job_id="j2", raw_text="x", objective="min_expected_loss", constraints=[])
    env2 = RiskAnalyzer().run(s, job2)
    assert env2.needs_human and "no delay cost" in env2.reason


def test_cheapest_fails_validation_then_next():
    """No levers has true P = .85 exactly: when the search estimate happens to reach .85, the fresh-sample
    lower bound must reject it and the next cheapest candidate meeting the point estimate is accepted."""
    s = tiny(series=True, levers=LEVERS)
    for seed in range(40):
        r = chance.min_cost_for_reliability(s, "M", 0.85, n_search=2000, n_valid=10000, seed=seed)
        if r["claims"] and r["claims"][0]["lever_ids"] == []:
            break
    else:
        pytest.fail("no seed with the empty set meeting the point estimate")
    c0 = r["claims"][0]
    assert not c0["passed"] and c0["validation"]["lcb"] < 0.85
    assert r["accepted"]["rank"] > 1 and r["accepted"]["lever_ids"] == ["L3"]
    assert any("failed validation" in n for n in r["notes"]) and any(n.startswith("Not accepted") for n in r["notes"])
    assert r["z"] == pytest.approx(chance._z(0.05 / r["k_claims"]))
    streams = {c["validation"]["stream"] for c in r["claims"]} | {r["search"]["stream"]}
    assert len(streams) == len(r["claims"]) + 1  # every validation set is fresh


def test_panel_renders_needs_human():
    from cpath.ui.panels.risk import render

    s = tiny(series=True, levers=LEVERS)
    s.activities[0].duration.probs = [0.5, 0.6]
    html = render(RiskAnalyzer().run(s), s)
    assert "NEEDS HUMAN" in html and "sum to" in html


def test_levers_monotone_per_sample():
    s = alpha_stoch()
    d = st.draw(s, 1000, seed=5)
    base = st.evaluate(s, d, ["L-SD-FAST"]).finish["ENERGIZE-H2"]
    more = st.evaluate(s, d, ["L-SD-FAST", "L-CS-FAST", "L-SWGR-AIR"]).finish["ENERGIZE-H2"]
    assert np.all(more <= base) and np.any(more < base)


# =========================================================================== wave 2 (D1, D2, D5, D6, D8, coverage)

import time as _time
from typing import Optional as _Opt

from cpath.analyzers.risk import demo_properties
from cpath.schemas import Lever as _Lever


class PrecedenceV2(Precedence):  # contract v2 field, until schemas.py adds it
    max_lag_days: _Opt[int] = None


class LeverV2(_Lever):  # contract v2 fields
    prerequisites: list[str] = []
    monotone: bool = True


def test_multistate_factor_by_hand():
    s = tiny(series=True)
    s.activities[0].duration.factors = ["weather"]
    d, f = _doc_fact("F-W", {"kind": "factor", "name": "weather", "states": [
        {"p": 0.5, "shift": {}}, {"p": 0.3, "shift": {"A": 1}}, {"p": 0.2, "shift": {"A": 3}}]})
    s.documents.append(d)
    s.facts.append(f)
    assert st.unsupported(s) == [] and st.scenario_count(s) == 12
    ex = st.enumerate_exact(s)
    p = st.milestone_stats(st.evaluate(s, ex).finish["M"], 7, ex.weights)["p_on_time"]
    # A' = A + shift: P(A'+B <= 7). A=2: shift 0 -> B any (1); 1 -> B=3 (.7); 3 -> B=3 (.7) wait 2+3+3=8 > 7 -> 0
    pa2 = 0.5 * 1 + 0.3 * 0.7 + 0.2 * 0.0
    pa4 = 0.5 * 0.7 + 0.3 * 0.0 + 0.2 * 0.0  # 4+0+3=7 ok, 4+1+3=8 late
    assert p == pytest.approx(0.5 * pa2 + 0.5 * pa4)
    ss = st.sample(s, 40000, seed=1)
    pm = float((ss.finish["M"] <= 7).mean())
    assert abs(pm - p) < 4 * math.sqrt(p * (1 - p) / 40000)


def test_bad_multistate_factor_needs_human():
    s = tiny(series=True)
    d, f = _doc_fact("F-W", {"kind": "factor", "name": "w", "states": [{"p": 0.5, "shift": {}}, {"p": 0.4, "shift": {}}]})
    s.documents.append(d)
    s.facts.append(f)
    assert any("sum to" in p for p in st.unsupported(s))


def test_tensor_cache_key_and_invalidation():
    chance.clear_cache()
    s = tiny(series=True, levers=LEVERS)
    t1 = chance.finish_tensor(s, 500, seed=0)
    t2 = chance.finish_tensor(s, 500, seed=0)
    assert t1 is t2 and chance.CACHE_STATS == {"hits": 1, "misses": 1}
    # changing a required day does not change F: same key
    s_req = s.model_copy(deep=True)
    s_req.milestones[0].required_day = 99
    assert chance.tensor_key(s_req, 500, 0) == t1.key
    # changing ONE lever's effect invalidates, and the new tensor reflects it
    s2 = s.model_copy(deep=True)
    s2.levers[0].effect_days = 1
    assert chance.tensor_key(s2, 500, 0) != t1.key
    t3 = chance.finish_tensor(s2, 500, seed=0)
    assert t3 is not t1 and chance.CACHE_STATS["misses"] == 2
    i1, i3 = t1.row(["L1"]), t3.row(["L1"])
    assert not np.array_equal(t1.finish["M"][i1], t3.finish["M"][i3])
    # price schedule, expiry/today, durations, precedences, seed: all in the key
    for mutate in (lambda x: setattr(x.levers[1], "cost_schedule", [(0, 999.0)]),
                   lambda x: setattr(x, "today", 1),
                   lambda x: setattr(x.activities[1].duration, "probs", [0.6, 0.4]),
                   lambda x: setattr(x.precedences[0], "lag_days", 1)):
        sx = s.model_copy(deep=True)
        mutate(sx)
        assert chance.tensor_key(sx, 500, 0) != t1.key
    assert chance.tensor_key(s, 500, 1) != t1.key


def _random_instance(rng: np.random.Generator, n_levers: int) -> ProjectState:
    """Random small DAG with 2-3 outcome durations and random monotone levers (synthetic test data)."""
    n = 6
    acts = []
    for i in range(n):
        base = int(rng.integers(2, 8))
        k = int(rng.integers(1, 4))
        outs = sorted({base + int(x) for x in rng.integers(0, 5, size=k)} | {base})
        pr = rng.dirichlet(np.ones(len(outs))).round(6)
        pr[-1] = round(1.0 - float(pr[:-1].sum()), 6)
        acts.append(Activity(id=f"T{i}", name=f"T{i}", release_day=0,
                             duration=Duration(nominal_days=base, outcomes=outs if len(outs) > 1 else None,
                                               probs=list(map(float, pr)) if len(outs) > 1 else None)))
    precs = [Precedence(before=f"T{i}", after=f"T{j}") for i in range(n) for j in range(i + 1, n) if rng.random() < 0.4]
    levers = [_Lever(id=f"L{i}", name=f"L{i}", kind="shorten", target=f"T{int(rng.integers(0, n))}",
                     effect_days=int(rng.integers(1, 4)), cost_usd=float(rng.integers(1, 20) * 100))
              for i in range(n_levers)]
    if n_levers >= 2:
        levers[1].excludes = ["L0"]
    s = ProjectState(project_id="r", name="r", day0_date="2026-12-07", activities=acts, precedences=precs,
                     milestones=[Milestone(id="M", name="M", activity=f"T{n - 1}", required_day=0)], levers=levers)
    nominal = stn.compute_schedule(s).ef[f"T{n - 1}"]
    s.milestones[0].required_day = nominal  # roughly half-way: interesting reliability levels
    return s


def test_bnb_equals_exhaustive():
    rng = np.random.default_rng(42)
    checked = 0
    for _ in range(25):
        s = _random_instance(rng, 7)
        for minimum in (0.5, 0.8, 0.95):
            a = chance.min_cost_for_reliability(s, "M", minimum, n_search=400, n_valid=400, method="stream")
            b = chance.min_cost_for_reliability(s, "M", minimum, n_search=400, n_valid=400, method="bnb")
            c = chance.min_cost_for_reliability(s, "M", minimum, n_search=400, n_valid=400, method="tensor")
            assert a["status"] == b["status"] == c["status"]
            ca = [sorted(x["lever_ids"]) for x in a["claims"]]
            assert ca == [sorted(x["lever_ids"]) for x in b["claims"]] == [sorted(x["lever_ids"]) for x in c["claims"]]
            checked += bool(ca)
        la = chance.min_expected_loss(s, "M", {"usd_per_day": 300, "steps": [[2, 500]]}, n_search=400, n_valid=400,
                                      method="stream")
        lb = chance.min_expected_loss(s, "M", {"usd_per_day": 300, "steps": [[2, 500]]}, n_search=400, n_valid=400,
                                      method="bnb")
        assert la["expected_loss_usd_search"] == pytest.approx(lb["expected_loss_usd_search"])
    assert checked > 20


def test_bnb_actually_prunes():
    rng = np.random.default_rng(7)
    s = _random_instance(rng, 10)
    r = chance.min_cost_for_reliability(s, "M", 0.6, n_search=300, n_valid=300, method="bnb")
    assert r["search"]["bnb"]["pruned_bound"] + r["search"]["bnb"]["pruned_cost"] > 0


def _maxlag_state(levers=None) -> ProjectState:
    """A {2,4} -> B (release 4, 3 days), max lag 1 between A finish and B start."""
    s = tiny(series=True, required=10, levers=levers)
    s.activities[1].release_day = 4
    s.activities[1].duration = Duration(nominal_days=3)
    s.precedences = [PrecedenceV2(before="A", after="B", max_lag_days=1)]
    return s


def test_max_lag_least_feasible_schedule():
    """Max lags use the least feasible schedule per sample (as the STN): A {2,4} -> B (release 4), max lag 1.
    A=2 must END no earlier than day 3 (B cannot start before 4), so A runs 1-3 and B 4-7: on time, no failure."""
    s = _maxlag_state(levers=[LEVERS[0]])
    assert st.max_lags(s) == [("A", "B", 1)]
    ex = st.enumerate_exact(s)
    for ids in ([], ["L1"]):
        ss = st.evaluate(s, ex, ids)
        stats = st.milestone_stats(ss.finish["M"], 10, ex.weights, violated=ss.violated)
        assert stats["p_on_time"] == pytest.approx(1.0) and stats["p_max_lag_violation"] == 0.0
        assert "least feasible" in stats["max_lag_note"]
        a_idx = ss.activity_ids.index("A")
        for k in range(ex.n):  # per scenario: equals the deterministic STN with the sampled durations
            t = stn.apply_levers(s, ids)
            t.activities[0].duration.nominal_days = max(0, int(ex.base[k, 0]) - (2 if ids else 0))
            t.activities[0].duration.outcomes = t.activities[0].duration.probs = None
            sched = stn.compute_schedule(t)
            assert sched.ef["B"] == ss.finish["M"][k] and sched.ef["A"] == ss.ef[k, a_idx]
    # with max lags branch-and-bound is refused (monotonicity is not proven); exhaustive search still runs
    assert chance.min_cost_for_reliability(s, "M", 0.4, method="bnb")["needs_human"]
    r = chance.min_cost_for_reliability(s, "M", 0.4)
    assert r["accepted"]["lever_ids"] == [] and r["max_lag_note"]


def test_max_lag_contradiction_is_failure_and_loss_undefined():
    """lag 3 but max lag 1 between A and B: no schedule exists in any scenario."""
    s = _maxlag_state()
    s.precedences = [PrecedenceV2(before="A", after="B", lag_days=3, max_lag_days=1)]
    ss = st.sample(s, 300, seed=0)
    assert ss.violated.all() and not ss.on_time("M", 100).any()
    r = chance.min_expected_loss(s, "M", 1000.0, n_search=200, n_valid=300)
    assert r["needs_human"] and "no feasible schedule" in r["reason"]
    stats = st.milestone_stats(ss.finish["M"], 100, violated=ss.violated, loss=chance.make_delay_loss(10.0)[0])
    assert stats["expected_loss_usd"] is None


def test_sampler_equals_stn_with_random_max_lags():
    rng = np.random.default_rng(5)
    checked = 0
    for _ in range(30):
        s = _random_instance(rng, 0)
        precs = list(s.precedences)
        if not precs:
            continue
        i = int(rng.integers(0, len(precs)))
        p0 = precs[i]
        precs[i] = PrecedenceV2(before=p0.before, after=p0.after, lag_days=0, max_lag_days=int(rng.integers(0, 3)))
        s.precedences = precs
        d = st.draw(s, 40, seed=int(rng.integers(0, 1000)))
        ss = st.evaluate(s, d)
        for k in range(d.n):
            t = s.model_copy(deep=True)
            for j, a in enumerate(t.activities):
                a.duration = Duration(nominal_days=int(d.base[k, j]))
            try:
                ef = stn.compute_schedule(t).ef[s.milestones[0].activity]
            except Exception:  # noqa: BLE001  (inconsistent network)
                assert ss.violated[k]
                continue
            assert not ss.violated[k] and ss.finish["M"][k] == ef
            checked += 1
    assert checked > 200


def test_prerequisites_and_nonmonotone_flag():
    lv = [LeverV2(id="P", name="P", kind="shorten", target="A", effect_days=1, cost_usd=10),
          LeverV2(id="Q", name="Q", kind="shorten", target="B", effect_days=2, cost_usd=10, prerequisites=["P"])]
    s = tiny(series=True, levers=lv)
    subsets = [set(ids) for ids, _ in chance.lever_subsets(s)]
    assert {"Q"} not in subsets and {"P", "Q"} in subsets
    lv[0].monotone = False
    assert chance.min_cost_for_reliability(s, "M", 0.9, method="bnb")["needs_human"]


def test_piecewise_delay_loss():
    dl, probs = chance.make_delay_loss({"usd_per_day": 100, "cap_usd": 1000, "steps": [[3, 250], [10, 5000]]})
    assert probs == []
    late = np.array([0, 1, 2, 3, 5, 12])
    assert dl(late).tolist() == [0, 100, 200, 550, 750, 1000]
    assert chance.make_delay_loss({"usd_per_day": 100, "steps": [[0, 5]]})[1]  # step must be >= 1 day late
    assert chance.make_delay_loss({"usd_per_day": -1})[1]
    # backward compatible: a plain rate fact still works; a steps fact changes the loss
    s = tiny(series=True, levers=LEVERS)
    d, f = _doc_fact("F-LD", {"kind": "delay_cost", "milestone": "M", "usd_per_day": 100, "steps": [[2, 1000]]})
    s.documents.append(d)
    s.facts.append(f)
    dl2, _ = chance.delay_loss_from(s, None, "M")
    ex = st.enumerate_exact(s)
    stats = st.milestone_stats(st.evaluate(s, ex).finish["M"], 7, ex.weights, loss=dl2)
    # late 2 days with prob .15 -> 2*100 + 1000
    assert stats["expected_loss_usd"] == pytest.approx(0.15 * 1200)
    bad = tiny(series=True, levers=LEVERS)
    d, f = _doc_fact("F-LD", {"kind": "delay_cost", "milestone": "M", "usd_per_day": 100, "steps": [["x"]]})
    bad.documents.append(d)
    bad.facts.append(f)
    env = RiskAnalyzer().run(bad)
    assert env.needs_human and "delay cost" in env.reason


def test_recompute_fast_on_alpha_and_consistent():
    from cpath.project import DEMO_PROJECT, load_project

    if not DEMO_PROJECT.exists():
        pytest.skip("demo project not present")
    s = load_project()
    if not st.uncertain_activities(s):
        pytest.skip("demo project has no duration outcomes")
    chance.clear_cache()
    t0 = _time.perf_counter()
    cold = chance.recompute(s, 0.9, [])
    cold_s = _time.perf_counter() - t0
    t0 = _time.perf_counter()
    warm = chance.recompute(s, 0.9, ["L-SWGR-AIR", "L-SD-FAST"], delay_cost=20000.0)
    warm_s = _time.perf_counter() - t0
    assert warm["tensor_cache_hit"] and not cold["tensor_cache_hit"]
    assert warm_s < 2.0 and cold_s < 10.0
    # the selected row equals a direct evaluation on the same CRN draws
    ss = st.sample(s, 2000, seed=0, lever_ids=["L-SWGR-AIR", "L-SD-FAST"])
    assert warm["selected"]["p_on_time"] == pytest.approx(float(ss.on_time("ENERGIZE-H2", 95).mean()))
    assert chance.recompute(s, 0.9, ["L-NOPE"])["needs_human"]
    # the required-day override reuses the tensor
    again = chance.recompute(s, None, [], required_day=100)
    assert again["tensor_cache_hit"] and again["required_day"] == 100


def test_demo_properties_on_alpha():
    from cpath.project import DEMO_PROJECT, load_project

    if not DEMO_PROJECT.exists():
        pytest.skip("demo project not present")
    s = load_project()
    if not st.uncertain_activities(s):
        pytest.skip("demo project has no duration outcomes")
    env = RiskAnalyzer().run(s)
    props = env.result["demo_properties"]
    assert props["9"]["holds"], props["9"]
    assert props["9"]["deterministic_p_on_time"] < 0.70
    # (12) is reported either way; when it holds the panel marks the candidate NOT ACCEPTED
    p12 = props["12"]
    for c in p12["not_accepted"]:
        assert c["verdict"] == "not accepted" and c["lcb"] < env.result["minimum"]


def test_demo_property_12_fixture():
    s = tiny(series=True, levers=LEVERS)
    for seed in range(40):
        r = chance.min_cost_for_reliability(s, "M", 0.85, seed=seed)
        if r["claims"] and r["claims"][0]["lever_ids"] == []:
            break
    p = demo_properties({"minimum": 0.85, "chance": r})["12"]
    assert p["holds"] and p["not_accepted"][0]["verdict"] == "not accepted"


# --------------------------------------------------------------------------- statistical acceptance


def test_lcb_coverage_simulation():
    """1,000 independent replications on a small exact case: the one-sided Wilson LCB at the acceptance z
    (Bonferroni k = 3, z = 2.128) must cover the exact modeled P in >= 95 % of replications."""
    s = tiny(series=True, factor=True)
    p_exact = 0.60
    net = st._net(s)
    hits_bonf = hits_95 = 0
    reps, n = 1000, 1000
    z3 = chance._z(0.05 / 3)
    for r in range(reps):
        d = st.draw(s, n, seed=10_000 + r, stream=1)
        x = int((st.finish_days(s, d.base, [], net)[0]["M"] <= 7).sum())
        hits_bonf += st.wilson_lower(x, n, z3) <= p_exact
        hits_95 += st.wilson_lower(x, n) <= p_exact
    assert hits_bonf / reps >= 0.95
    assert hits_95 / reps >= 0.94  # nominal 95 % (observed 0.952); allows MC error of the 1,000-rep estimate


def test_mc_within_3se_of_exact_on_50_cases():
    rng = np.random.default_rng(2026)
    worst = 0.0
    for case in range(50):
        s = _random_instance(rng, 0)
        ex = st.enumerate_exact(s)
        assert ex is not None
        pe = st.milestone_stats(st.evaluate(s, ex).finish["M"], s.milestones[0].required_day, ex.weights)["p_on_time"]
        ss = st.sample(s, 4000, seed=case)
        pm = float((ss.finish["M"] <= s.milestones[0].required_day).mean())
        se = math.sqrt(max(pe * (1 - pe), 1e-12) / 4000)
        worst = max(worst, abs(pm - pe) / se if se > 1e-9 else 0.0)
        assert abs(pm - pe) <= 3 * se + 1e-12, (case, pm, pe)
    assert worst > 0  # the comparison is not vacuous


def test_crn_variance_reduction_on_alpha_like():
    s = alpha_stoch()
    a, b = ["L-SWGR-AIR", "L-SD-FAST"], ["L-SWGR-AIR", "L-SD-FAST", "L-SWGR-CREW"]
    crn, ind = [], []
    for r in range(40):
        d1 = st.draw(s, 1000, seed=r)
        d2 = st.draw(s, 1000, seed=r + 500)
        pa = float(st.evaluate(s, d1, a).on_time("ENERGIZE-H2", 95).mean())
        pb_same = float(st.evaluate(s, d1, b).on_time("ENERGIZE-H2", 95).mean())
        pb_ind = float(st.evaluate(s, d2, b).on_time("ENERGIZE-H2", 95).mean())
        crn.append(pb_same - pa)
        ind.append(pb_ind - pa)
    assert np.var(crn) < 0.5 * np.var(ind)


# --------------------------------------------------------------------------- stable helpers used by voi


def test_factor_facts_keeps_wave1_shape():
    s = tiny(series=True, factor=True)
    ff = st.factor_facts(s)
    assert ff == [{"name": "congestion", "p_active": 0.5, "shift": {"A": 2}, "fact_id": "F-FAC"}]
    d = st.draw(s, 200, seed=0)
    assert set(d.factors_active) == {"congestion"}
    assert np.array_equal(d.factors_active["congestion"], d.factor_state["congestion"] == 0)
    # k-state factors: listed with worst-case shift and k_state flag, never in factors_active
    d2, f2 = _doc_fact("F-W", {"kind": "factor", "name": "weather", "states": [
        {"p": 0.5, "shift": {}}, {"p": 0.5, "shift": {"B": 3}}]})
    s.documents.append(d2)
    s.facts.append(f2)
    w = next(f for f in st.factor_facts(s) if f["name"] == "weather")
    assert w["k_state"] and w["shift"] == {"B": 3} and w["p_active"] is None
    assert "weather" not in st.draw(s, 50, seed=0).factors_active


def test_own_outcome_index_matches_shift_removal():
    s = tiny(series=True, factor=True)
    for d in (st.draw(s, 500, seed=3), st.enumerate_exact(s)):
        idx = st.own_outcome_index(s, d, "A")
        own = d.base[:, 0] - d.factors_active["congestion"].astype(int) * 2
        assert np.array_equal(np.asarray([2, 4])[idx], own)
    par = tiny(series=False)
    with pytest.raises(ValueError):  # C has no duration outcomes
        st.own_outcome_index(par, st.draw(par, 5, seed=0), "C")


def test_property_12_via_judge_mode_on_alpha():
    """DEMO property 12 through judge mode: target 0.91, seed 0. {L-SWGR-OT, L-SWGR-AIR, L-XFMR-EXPRESS}
    ($66,000) meets the target on the search estimate but its validated lower bound does not: NOT ACCEPTED.
    Property 9 stays at the data target (0.90)."""
    from cpath.project import DEMO_PROJECT, load_project

    if not DEMO_PROJECT.exists():
        pytest.skip("demo project not present")
    s = load_project()
    if not st.uncertain_activities(s):
        pytest.skip("demo project has no duration outcomes")
    rc = chance.recompute(s, 0.91, [], seed=0)
    ch = rc["chance"]
    props = demo_properties({"minimum": 0.91, "chance": ch})["12"]
    assert props["holds"]
    hit = next(c for c in props["not_accepted"]
               if sorted(c["lever_ids"]) == sorted(["L-SWGR-OT", "L-SWGR-AIR", "L-XFMR-EXPRESS"]))
    assert hit["cost_usd"] == 66000 and hit["verdict"] == "not accepted"
    assert hit["p_on_time_search"] >= 0.91 > hit["lcb"]
    assert hit["p_on_time_exact"] < 0.91  # the search estimate was optimistic; validation caught it
    assert ch["accepted"]["cost_usd"] == 59500
    env = RiskAnalyzer().run(s)
    assert env.result["minimum"] == 0.9 and env.result["demo_properties"]["9"]["holds"]


# --------------------------------------------------------------------------- R-MATH-1 / R-MATH-8 regression


def test_job_deadline_day_drives_reliability_and_check():
    from cpath import dispatch
    from cpath.schemas import Deadline

    s = ProjectState(project_id="d", name="d", day0_date="2026-12-07",
                     activities=[Activity(id="X", name="X", release_day=0,
                                          duration=Duration(nominal_days=6, outcomes=[6, 9], probs=[0.5, 0.5]))],
                     milestones=[Milestone(id="M", name="M", activity="X", required_day=10)],
                     levers=[_Lever(id="E", name="E", kind="shorten", target="X", effect_days=3, cost_usd=1000)])
    job = JobProgram(job_id="j", raw_text="t", objective="max_p_on_time",
                     constraints=[Deadline(milestone="M", day=8), Probability(milestone="M", minimum=0.9)])
    env = RiskAnalyzer().run(s, job)
    r = env.result
    assert not env.needs_human, env.reason
    assert r["required_day"] == 8 and r["contract_required_day"] == 10 and r["required_day_source"] == "job deadline"
    assert r["best_plan"]["lever_ids"] == ["E"] and r["best_plan"]["validation"]["required_day"] == 8
    assert r["nominal"]["p_on_time"] == pytest.approx(0.5, abs=0.03)
    assert all(v.passed for v in dispatch.check_all(job, s, r))
    # a claim validated against the contract day is rejected when the job asks for day 8
    wrong = {**r, "best_plan": {**r["best_plan"],
                                "validation": {**r["best_plan"]["validation"], "required_day": 10}}}
    assert not check_probability(Probability(milestone="M", minimum=0.9), s, wrong).passed
    prog = {**wrong, "job_deadline_day": None, "program": job.model_dump()}
    assert not check_probability(Probability(milestone="M", minimum=0.9), s, prog).passed


def test_checker_enforces_bonferroni_k():
    s = tiny(series=True, levers=LEVERS)
    r = chance.min_cost_for_reliability(s, "M", 0.95)
    acc = r["accepted"]
    ok = check_probability(Probability(milestone="M", minimum=0.95), s, r)
    assert ok.passed, ok.detail
    k = r["k_claims"]
    if k > 1:
        lax = {**r, "accepted": {**acc, "validation": {**acc["validation"], "z": st.Z95_ONE, "alpha": 0.05,
                                                        "lcb": st.wilson_lower(acc["validation"]["successes"],
                                                                               acc["validation"]["n"])}}}
        assert not check_probability(Probability(milestone="M", minimum=0.95), s, lax).passed


def test_validation_stream_ledger():
    """R-MATH-12b: identical query -> identical streams (and numbers); re-tuned target -> fresh streams."""
    chance.clear_ledger()
    s = tiny(series=True, levers=LEVERS)
    a = chance.min_cost_for_reliability(s, "M", 0.95, n_search=500, n_valid=2000)
    a2 = chance.min_cost_for_reliability(s, "M", 0.95, n_search=500, n_valid=2000)
    sa = [c["validation"]["stream"] for c in a["claims"]]
    assert sa == list(range(1, len(sa) + 1))  # the first (pre-registered) query gets 1..k
    assert sa == [c["validation"]["stream"] for c in a2["claims"]]
    assert [c["validation"]["lcb"] for c in a["claims"]] == [c["validation"]["lcb"] for c in a2["claims"]]
    b = chance.min_cost_for_reliability(s, "M", 0.9, n_search=500, n_valid=2000)
    sb = [c["validation"]["stream"] for c in b["claims"]]
    assert sb and not set(sb) & set(sa) and min(sb) > max(sa)
    c = chance.min_cost_for_reliability(s, "M", 0.95, n_search=500, n_valid=2000, required_day=8)  # re-tuned deadline
    sc = [x["validation"]["stream"] for x in c["claims"]]
    assert not set(sc) & (set(sa) | set(sb))
    assert all(x < 1000 for x in sa + sb + sc) and "pre-registered" in a["streams_note"]
