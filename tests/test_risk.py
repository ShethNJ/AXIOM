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
    assert r["notes"] and "failed validation" in r["notes"][0]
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
