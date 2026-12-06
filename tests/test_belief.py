"""D3 belief tests: exact posterior by hand, reweighting vs exact, ESS fallback, exploration labelling,
fresh unweighted re-validation. Synthetic fixtures only."""
from __future__ import annotations

import numpy as np
import pytest

from cpath.checkers.risk_checks import check_probability
from cpath.engine import belief
from cpath.engine import stochastic as st
from cpath.schemas import Probability, Question
from test_risk import LEVERS, tiny


def qstate(reliability=((0.9, 0.1), (0.2, 0.8))):
    s = tiny(series=True, factor=True, levers=LEVERS)
    s.questions = [Question(id="QA", latent="A", cost_usd=100, delay_days=2, owner_role="vendor",
                            reliability=[list(r) for r in reliability] if reliability is not None else None)]
    return s


def test_posterior_probs_by_hand():
    s = qstate()
    # prior A {2: .5, 4: .5}; answer "2" (index 0): .5*.9 = .45 vs .5*.2 = .10
    assert belief.posterior_probs(s, [("QA", 0)])["A"] == pytest.approx([0.45 / 0.55, 0.10 / 0.55])
    # two answers multiply
    post = belief.posterior_probs(s, [("QA", 0), ("QA", 0)])["A"]
    assert post == pytest.approx([0.5 * 0.81 / (0.5 * 0.81 + 0.5 * 0.04), 0.5 * 0.04 / (0.5 * 0.81 + 0.5 * 0.04)])
    # perfectly reliable answer
    s2 = qstate(reliability=None)
    assert belief.posterior_probs(s2, [("QA", 1)])["A"] == [0.0, 1.0]


def test_reweighted_exact_equals_posterior_state_exact():
    s = qstate()
    ans = [("QA", 1)]
    ex = st.enumerate_exact(s)
    w = belief.posterior_weights(s, ex, ans)
    p_rw = float(np.sum(w * (st.evaluate(s, ex).finish["M"] <= 7)))
    ps = belief.posterior_state(s, ans)
    ex2 = st.enumerate_exact(ps)
    p_ex = float(np.sum(ex2.weights * (st.evaluate(ps, ex2).finish["M"] <= 7)))
    assert p_rw == pytest.approx(p_ex)
    # by hand: A' = A + 2F (F ~ .5); posterior A after answer "4": {2: .05/.45, 4: .40/.45}; P(A'+B<=7)
    pa = {2: 1 / 9, 4: 8 / 9}
    pb = {3: 0.7, 5: 0.3}
    hand = sum(pa[a] * 0.5 * pb[b] for a in pa for b in pb for f in (0, 2) if a + f + b <= 7)
    assert p_ex == pytest.approx(hand)


def test_weighted_is_exploration_without_interval():
    s = qstate()
    ss = belief.posterior(s, [("QA", 1)], n=4000, seed=0)
    assert ss.kind == "exploration" and ss.label == "exploration" and not ss.resampled
    assert ss.ess == pytest.approx(st.ess(ss.weights)) and 500 <= ss.ess < 4000
    stats = st.milestone_stats(ss.finish["M"], 7, ss.weights, kind=ss.kind)
    assert stats["label"] == "exploration" and stats["p_on_time_lcb"] is None and stats["p_on_time_ci95"] is None
    ps = belief.posterior_state(s, [("QA", 1)])
    ex = st.enumerate_exact(ps)
    exact = float(np.sum(ex.weights * (st.evaluate(ps, ex).finish["M"] <= 7)))
    assert abs(stats["p_on_time"] - exact) < 4 * np.sqrt(exact * (1 - exact) / ss.ess)


def test_ess_formula_and_fallback_resamples():
    assert st.ess(np.ones(10)) == pytest.approx(10)
    assert st.ess(np.array([1.0, 0, 0, 0])) == pytest.approx(1)
    s = qstate(reliability=((0.999, 0.001), (0.001, 0.999)))
    # strong answers about a latent: ESS ~ n/2 per answer; three answers on 600 samples -> below 500
    ss = belief.posterior(s, [("QA", 1), ("QA", 1), ("QA", 1)], n=600, seed=1)
    assert ss.resampled and ss.kind == "mc" and ss.weights is None and ss.ess == 600
    assert ss.label == "modeled (posterior)"
    # the resampled set really is the posterior: A is (almost) always 4
    assert np.mean(ss.outcome_idx["A"] == 1) > 0.99


def test_revalidate_on_fresh_unweighted_posterior_samples():
    s = qstate()
    r = belief.revalidate(s, [("QA", 0)], ["L3"], "M", 0.95, n=10000, seed=0)
    v = r["validation"]
    assert not v["weighted"] and v["n"] == 10000 and v["stream"] == belief.VALID_STREAM
    assert v["lcb"] == pytest.approx(st.wilson_lower(v["successes"], 10000))
    assert r["passed"] == (v["lcb"] >= 0.95)
    # the probability checker accepts it (independent stream) and refuses a weighted record
    plan = {"milestone_id": "M", "best_plan": {"lever_ids": ["L3"], "validation": v},
            "search": {"seed": 0, "stream": 0}}
    assert check_probability(Probability(milestone="M", minimum=0.5), s, plan).passed
    bad = {**plan, "best_plan": {**plan["best_plan"], "validation": {**v, "weighted": True}}}
    assert not check_probability(Probability(milestone="M", minimum=0.5), s, bad).passed


def test_invalid_answers_raise():
    s = qstate()
    with pytest.raises(ValueError):
        belief.posterior_probs(s, [("NOPE", 0)])
    with pytest.raises(ValueError):
        belief.posterior_probs(s, [("QA", 5)])
    s.questions[0].reliability = [[0.5, 0.4], [0.2, 0.8]]
    with pytest.raises(ValueError):
        belief.posterior_probs(s, [("QA", 0)])
    s2 = qstate(reliability=None)
    with pytest.raises(ValueError):  # impossible: answer 0 then answer 1 from a perfect source
        belief.posterior_probs(s2, [("QA", 0), ("QA", 1)])
