"""V2 on Project Alpha (demo data): joint belief over 192 exact scenarios.

The exact-path numbers are asserted to the cent and reconciled with wC-data's independent hand-check script
(DATA.md "Phase B scenario": act $56,274, ask-alone $57,148, hold+ask $48,620 net +$7,654, Q-UPS-ETA no_flip
-$150; robustness $15k/day +$2,578 and $25k/day +$9,094). Monte Carlo numbers are asserted with a tolerance.
"""
from __future__ import annotations

import pytest

from cpath.engine import voi
from cpath.project import load_project

A = pytest.approx
M = "ENERGIZE-H2"
SD_CS_AIR = ["L-SWGR-AIR", "L-SD-FAST", "L-CS-FAST"]


@pytest.fixture(scope="module")
def alpha():
    return load_project()


@pytest.mark.parametrize("latency", [0, 1])
def test_alpha_exact(alpha, latency):
    r = voi.rank_questions(alpha, M, 20000.0, approval_latency_days=latency)
    assert r["belief"] == {"method": "exact enumeration", "scenarios": 192, "exact": True, "low_ess": []}
    assert r["act"]["value"] == A(56273.75, abs=0.005) and r["act"]["lever_ids"] == SD_CS_AIR
    assert r["act"]["nothing"] == A(194000.0)
    w = next(q for q in r["ask"] if q["question_id"] == "Q-XFMR-WITNESS")
    assert w["ask_alone"] == A(57147.76, abs=0.005)
    assert w["Q_ask"] == A(48620.09, abs=0.005) and w["net_value"] == A(7653.66, abs=0.005)
    assert w["reserve"] == ["L-XFMR-EXPRESS"] and w["commit_now"] == []
    then = {p["answer"]: (p["p_answer"], p["then_buy"]) for p in w["then"]}
    assert then["answer says XFMR-FAB 60 d"] == (A(0.745), SD_CS_AIR)
    assert then["answer says XFMR-FAB 67 d"] == (A(0.255), SD_CS_AIR + ["L-XFMR-EXPRESS"])
    u = next(q for q in r["ask"] if q["question_id"] == "Q-UPS-ETA")
    assert u["Q_ask"] == A(56423.75, abs=0.005) and u["net_value"] == A(-150.0)
    dc = {d["question_id"]: d for d in r["dont_chase"]}
    assert dc["Q-UPS-ETA"]["reason"] == "no_flip" and dc["Q-UPS-ETA"]["number"] == 15.0  # day 73 vs 88
    d = r["decision"]
    assert (d["choice"], d["question_id"], d["reserve"]) == ("reserve+ask", "Q-XFMR-WITNESS", ["L-XFMR-EXPRESS"])
    assert r["best_plan"] is None
    # two-step: asking UPS too never helps; the optimum is still hold + witness
    assert r["two_step"]["value"] == A(48620.09, abs=0.005)
    assert r["pairs"][0]["net_value"] == A(7503.66, abs=0.005) and not r["pairs"][0]["complementary"]


@pytest.mark.parametrize("usd,net,act_levers", [(15000.0, 2577.75, SD_CS_AIR),
                                                 (25000.0, 9093.64, SD_CS_AIR + ["L-XFMR-EXPRESS"])])
def test_alpha_robustness_matches_data_md(alpha, usd, net, act_levers):
    r = voi.rank_questions(alpha, M, usd)
    assert r["decision"]["choice"] == "reserve+ask"
    assert r["decision"]["saving_vs_act"] == A(net, abs=0.005)
    assert r["act"]["lever_ids"] == act_levers
    assert next(d for d in r["dont_chase"] if d["question_id"] == "Q-UPS-ETA")["reason"] == "no_flip"


def test_alpha_monte_carlo_path_agrees(alpha):
    exact = voi.rank_questions(alpha, M, 20000.0)
    mc = voi.rank_questions(alpha, M, 20000.0, n_mc=16000, seed=0)
    assert not mc["belief"]["exact"] and mc["belief"]["low_ess"] == []
    assert mc["decision"]["choice"] == exact["decision"]["choice"]
    assert mc["decision"]["question_id"] == exact["decision"]["question_id"]
    assert mc["act"]["value"] == A(exact["act"]["value"], rel=0.03)
    for qm, qe in zip(mc["ask"], exact["ask"]):
        assert qm["question_id"] == qe["question_id"]
        assert qm["Q_ask"] == A(qe["Q_ask"], rel=0.03)
        assert qm["net_value"] == A(qe["net_value"], abs=600.0)
        assert qm["min_branch_ess"] >= voi.MIN_ESS


def test_alpha_analyzer(alpha):
    from cpath.analyzers.ask import AskAnalyzer
    env = AskAnalyzer().run(alpha, None)
    assert not env.needs_human
    assert env.result["milestone_id"] == M and env.result["delay_cost_usd_per_day"] == 20000.0
    assert env.result["delay_cost_source"] == "fact F-CONTRACT-LD"
    assert {s.doc_id for s in env.sources}


@pytest.mark.skipif(not __import__("os").environ.get("CPATH_SLOW"), reason="~3 min; set CPATH_SLOW=1")
def test_alpha_matches_independent_expectimax(alpha):
    """gen.expectimax over the same 192 states, horizon 7 (answers on day 5 can still be acted on)."""
    import json

    from cpath.project import DEMO_PROJECT
    from gen import expectimax as ex
    from pathlib import Path

    p = Path(DEMO_PROJECT)
    raw = json.loads((p / "project.json" if p.is_dir() else p).read_text(encoding="utf-8"))
    opt = ex.value(ex.problem_from_project(raw, M, 7))
    mine = voi.rank_questions(alpha, M, 20000.0, approval_latency_days=0, horizon=6)
    assert mine["decision"]["value"] == A(opt, abs=0.005)  # 48,620.09
