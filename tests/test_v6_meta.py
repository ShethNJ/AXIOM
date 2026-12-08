"""v6 meta-controller (C): exact expectimax economics, mandatory overrides, VOC routing, sweeps."""
from __future__ import annotations

import pytest

from cpath.project import load_project
from cpath.v6.interfaces import Ambiguity, Estimate
from cpath.v6.meta import MetaInput, Pending, decide, plan_economics, sweep


@pytest.fixture(scope="module")
def state():
    return load_project()


def _inp(**kw) -> MetaInput:
    base = dict(mission_id="t", day=0, milestone="ENERGIZE-H2", required_day=95,
                delay_cost_usd_per_day=Estimate(value=50_000, source="prior", unit="USD/day"))
    base.update(kw)
    return MetaInput(**base)


def test_economic_choice_matches_engine_expectimax(state):
    inp = _inp()
    econ = plan_economics(state, inp)
    rec, info = decide(state, inp, econ)
    assert rec.method == "exact_expectimax" and info["exact"]
    chosen = next(c for c in rec.candidates if c.id == rec.chosen)
    # the controller's minimum equals the engine's own optimal value (no double counting of costs)
    assert round(chosen.expected_loss_usd.value + chosen.direct_cost_usd.value, 2) == econ["now"]["decision"]["value"]
    assert chosen.kind in ("reserve", "investigate") and chosen.value_of_information_usd.value > 0
    assert all(c.expected_loss_usd is None or c.expected_loss_usd.source in ("measured", "conservative", "prior",
                                                                             "unknown") for c in rec.candidates)


def test_waiting_has_opportunity_cost_after_expiry(state):
    rec, info = decide(state, _inp(day=9))
    assert info["wait_opportunity_cost_usd"] > 0  # with one day of approval latency, day-10 options are lost
    assert rec.chosen != "wait"


@pytest.mark.parametrize("override,kind", [
    ({"invalidated_decisions": ["D1"]}, "replan"),
    ({"open_ambiguities": [Ambiguity(id="A1", question="which hall?")]}, "clarify"),
    ({"unverified_mandatory": ["F-EOR-1"]}, "verify"),
])
def test_mandatory_overrides_beat_economics(state, override, kind):
    rec, _ = decide(state, _inp(**override))
    assert rec.method == "rule_override"
    assert next(c for c in rec.candidates if c.id == rec.chosen).kind == kind
    blocked = [c for c in rec.candidates if c.kind in ("execute", "reserve", "investigate")]
    assert blocked and all(not c.admissible and c.inadmissible_reasons for c in blocked)


def test_budget_is_hard(state):
    rec, _ = decide(state, _inp(budget_usd=10_000))
    assert all(c.direct_cost_usd.value <= 10_000 for c in rec.candidates if c.admissible)
    over = [c for c in rec.candidates if (c.direct_cost_usd.value or 0) > 10_000]
    assert all(not c.admissible and any("budget" in r for r in c.inadmissible_reasons) for c in over)


def test_approved_plan_executes_and_requested_plan_waits(state):
    p = Pending(decision_id="DEC-1", kind="reserve", question_id="Q-XFMR-WITNESS", approval_id="AP-1",
                approval_status="granted", approval_usable=True)
    rec, _ = decide(state, _inp(pending=p))
    assert rec.chosen == "execute:DEC-1"
    p2 = p.model_copy(update={"approval_status": "requested", "approval_usable": False})
    rec2, _ = decide(state, _inp(pending=p2))
    assert rec2.chosen == "wait"


def test_voc_routing_and_ablation(state, monkeypatch):
    common = dict(llm_available=True, model_budget_left_usd=1.0)
    low = _inp(p_misinterpretation=Estimate(value=1e-9, source="measured", n=40), **common)
    rec, _ = decide(state, low)
    llm = next(c for c in rec.candidates if c.kind == "invoke_llm")
    assert not llm.admissible and "value of computation" in llm.inadmissible_reasons[0]
    rec_ab, _ = decide(state, low.model_copy(update={"voc": False}))
    assert next(c for c in rec_ab.candidates if c.kind == "invoke_llm").admissible
    nobudget, _ = decide(state, _inp(llm_available=True, model_budget_left_usd=0.0))
    assert "no authorized model budget" in next(c for c in nobudget.candidates
                                                 if c.kind == "invoke_llm").inadmissible_reasons[0]


def test_deterministic(state):
    a, _ = decide(state, _inp())
    b, _ = decide(state, _inp())
    assert a.model_dump() == b.model_dump()


def test_sweeps():
    s = sweep("p_misinterpretation", "consequence_usd", {}, n=5)
    assert s["kind"] == "voc" and len(s["cells"]) == 25 and {c["choice"] for c in s["cells"]} == {"skip", "invoke_llm"}
    p = sweep("delay_cost_usd_per_day", "day", {}, n=3)
    assert p["kind"] == "project" and len(p["cells"]) == 9 and p["label"] == "modeled"
    with pytest.raises(ValueError):
        sweep("day", "p_misinterpretation", {}, n=3)
