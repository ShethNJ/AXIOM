"""V2 decision-aware information acquisition: the v5 worked example reproduced exactly, plus hand cases."""
from __future__ import annotations

import pytest

from cpath.engine import voi
from cpath.schemas import (Activity, ContactPolicy, DelayCost, Document, Duration, Envelope, Fact, JobProgram,
                           Lever, Milestone, ProjectState, Question, Reservation, SourceRef, Submittal)

A = pytest.approx

TEXT = "Delay damages are $10,000 per day for the energize milestone."


def tiny(valid_until=5, reservation=None, q_cost=1000.0, delay=2, reliability=None, required=10,
         outcomes=(10, 20), probs=(0.6, 0.4), extra_questions=()):
    """Worked example (KICKOFF_v5 §5): one delivery X, 10 d nominal, 40 % chance it takes 20 d.
    Milestone M needs X by day 10. 'Miss' = 10 days late x $10,000/day = $100,000. Expedite (-10 d) = $14,000."""
    doc = Document(doc_id="d1", kind="note", sender="pm", sent_day=0, text=TEXT)
    fact = Fact(id="f-ld", value={"kind": "delay_cost", "milestone": "M", "usd_per_day": 10000.0},
                source=SourceRef(doc_id="d1", start=0, end=len(TEXT), quote=TEXT), role="required")
    return ProjectState(
        project_id="tiny", name="tiny", day0_date="2026-12-01", today=0, documents=[doc], facts=[fact],
        activities=[Activity(id="X", name="Transformer delivery",
                             duration=Duration(nominal_days=10, outcomes=list(outcomes), probs=list(probs)))],
        milestones=[Milestone(id="M", name="Energize", activity="X", required_day=required)],
        levers=[Lever(id="EXP", name="Expedite freight", kind="shorten", target="X", effect_days=10,
                      cost_usd=14000.0, valid_until_day=valid_until, reservation=reservation)],
        questions=[Question(id="Q1", latent="X", cost_usd=q_cost, delay_days=delay, owner_role="vendor",
                            reliability=reliability), *extra_questions])


def rank(state, **kw):
    return voi.rank_questions(state, "M", 10000.0, **kw)


# ----------------------------------------------------------------- the v5 worked example, row by row


def test_worked_example_ask_before_expiry():
    r = rank(tiny())
    q = r["ask"][0]
    assert r["act"]["value"] == A(14000.0)          # expedite now
    assert r["act"]["lever_ids"] == ["EXP"]
    assert r["act"]["nothing"] == A(40000.0)        # 0.4 x $100k
    assert q["Q_ask"] == A(6600.0)                  # $1k + 0.4 x $14k
    assert q["net_value"] == A(7400.0)
    assert r["decision"]["choice"] == "ask"
    assert r["decision"]["lever_ids_now"] == []
    assert r["dont_chase"] == []
    assert r["best_plan"] is None
    thens = {p["answer"]: p["then_buy"] for p in q["then"]}
    assert thens == {"answer says X 10 d": [], "answer says X 20 d": ["EXP"]}


def test_worked_example_slot_expires_before_answer():
    r = rank(tiny(valid_until=1))
    q = r["ask"][0]
    assert q["ask_alone"] == A(41000.0)             # $1k + $40k: asking alone is useless
    assert q["Q_ask"] == A(15000.0)                 # best is ask + commit now, still worse than acting
    assert r["decision"]["choice"] == "act now"
    assert r["decision"]["lever_ids_now"] == ["EXP"]
    assert r["decision"]["value"] == A(14000.0)
    dc = r["dont_chase"][0]
    assert dc["reason"] == "too_late" and dc["number"] == 2  # answer day 2 > valid until day 1
    assert r["best_plan"] == {"lever_ids": ["EXP"], "cost_usd": 14000.0, "new_earliest_day": 0}


def test_worked_example_slot_hold():
    r = rank(tiny(valid_until=1, reservation=Reservation(cost_usd=2000.0, hold_days=5)))
    q = r["ask"][0]
    assert q["Q_ask"] == A(8600.0)                  # $1k + $2k + 0.4 x $14k
    assert q["net_value"] == A(5400.0)              # saving against expediting now
    assert q["reserve"] == ["EXP"] and q["commit_now"] == []
    assert r["decision"]["choice"] == "reserve+ask"
    assert r["decision"]["saving_vs_act"] == A(5400.0)
    exp = r["expiring"][0]
    assert exp["reservation_cost_usd"] == 2000.0 and exp["reserve_recommended"]
    assert exp["reservation_value_usd"] == A(15000.0 - 8600.0)  # best ask without hold ($15k) - with hold
    opts = {c["option"]: c["value"] for c in r["comparison"]}
    assert opts == {"act now": A(14000.0), "do nothing": A(40000.0), "ask": A(41000.0), "reserve+ask": A(8600.0)}


def test_hold_too_short_is_not_offered():
    r = rank(tiny(valid_until=1, reservation=Reservation(cost_usd=2000.0, hold_days=1)))
    assert r["decision"]["choice"] == "act now"
    assert r["dont_chase"][0]["reason"] == "too_late"


# ----------------------------------------------------------------- more hand cases


def test_perfect_vs_85_percent_reliable():
    perfect = rank(tiny())["ask"][0]
    noisy = rank(tiny(reliability=[[0.85, 0.15], [0.15, 0.85]]))["ask"][0]
    # P(says late) = 0.6*0.15 + 0.4*0.85 = 0.43 -> expedite ($14k); P(says on time) = 0.57 -> P(late | says on
    # time) = 0.06/0.57, expected loss $10,526 < $14k -> do nothing. Q_ask = 1k + 0.43*14k + 0.06*100k = $13,020.
    assert noisy["Q_ask"] == A(13020.0)
    assert noisy["net_value"] == A(980.0)
    assert perfect["net_value"] > noisy["net_value"]


def test_no_flip_when_slack_absorbs():
    r = rank(tiny(required=25))  # even 20 days finishes 5 days early
    assert r["act"]["value"] == A(0.0) and r["act"]["lever_ids"] == []
    q = r["ask"][0]
    assert q["net_value"] == A(-1000.0)
    dc = r["dont_chase"][0]
    assert dc["reason"] == "no_flip" and dc["number"] == 5
    assert r["decision"]["choice"] == "act now" and r["decision"]["lever_ids_now"] == []


def test_costs_more():
    r = rank(tiny(q_cost=9000.0))  # gross value $8,400 < $9,000
    q = r["ask"][0]
    assert q["gross_value"] == A(8400.0) and q["net_value"] == A(-600.0)
    dc = r["dont_chase"][0]
    assert dc["reason"] == "costs_more" and dc["number"] == 9000.0
    assert r["decision"]["choice"] == "act now" and r["decision"]["lever_ids_now"] == ["EXP"]


def test_ranking_orders_by_net_value_and_price_over_time():
    cheap_slow = Question(id="Q2", latent="X", cost_usd=3000.0, delay_days=5, owner_role="inspector")
    st = tiny(valid_until=None, extra_questions=[cheap_slow])
    st.levers[0].cost_schedule = [(0, 14000.0), (4, 20000.0)]  # price rises on day 4
    r = rank(st)
    assert [q["question_id"] for q in r["ask"]] == ["Q1", "Q2"]
    q2 = r["ask"][1]
    # Q2's answer arrives day 5 at $20k: 3k + 0.4*20k = 11k; ask + commit now is worse -> net 14k - 11k = 3k
    assert q2["Q_ask"] == A(11000.0) and q2["net_value"] == A(3000.0)
    assert r["pairs"] and r["pairs"][0]["complementary"] is False


def test_budget_blocks_expedite():
    r = rank(tiny(), max_usd=10000.0)  # $14k expedite never fits
    assert r["act"]["value"] == A(40000.0) and r["act"]["lever_ids"] == []
    assert r["ask"][0]["net_value"] == A(-1000.0)


def test_wait_only_with_scheduled_event_inside_horizon():
    r0 = rank(tiny())
    assert r0["wait"]["best"] is None
    ev = [{"day": 3, "latent": "X", "name": "factory test report"}]
    r = rank(tiny(), events=ev)
    assert r["wait"]["best"]["value"] == A(5600.0)  # free answer on day 3, lever still open
    assert r["decision"]["choice"] == "wait" and r["decision"]["until_day"] == 3
    far = rank(tiny(), events=[{"day": 30, "latent": "X", "name": "late report"}])
    assert far["wait"]["best"] is None and far["wait"]["events_ignored_outside_horizon"] == ["late report"]


def test_excludes_respected():
    st = tiny()
    st.levers.append(Lever(id="AIR", name="Air freight", kind="shorten", target="X", effect_days=10,
                           cost_usd=1.0, excludes=["EXP"]))
    st.levers.append(Lever(id="HALF", name="Half shift", kind="shorten", target="X", effect_days=5,
                           cost_usd=1.0, excludes=["AIR"]))
    r = rank(st)
    assert r["act"]["lever_ids"] == ["AIR"] and r["act"]["value"] == A(1.0)


# ----------------------------------------------------------------- CHASE + analyzer + panels


def _with_submittals(st):
    st.submittals = [
        Submittal(id="S1", title="Transformer drawings", package="elec", vendor="V1", vendor_email="v1@example.com",
                  due_day=-10, status="open", gates_activity="X"),
        Submittal(id="S2", title="Paint spec", package="arch", vendor="V2", vendor_email="v2@example.com",
                  due_day=-9, status="open", gates_activity="X"),
    ]
    st.questions.append(Question(id="Q9", latent="X", cost_usd=9000.0, delay_days=2, owner_role="vendor"))
    return st


def test_chase_obeys_all_overdue_and_reports_avoidable():
    st = tiny(required=25)
    st = _with_submittals(st)
    r = rank(st)
    rep = voi.chase_report(st, r, ContactPolicy(rule="all_overdue", overdue_days=7))
    assert rep["contacts_made"] == 2 and rep["overrode_user"] is False
    assert rep["contacts_could_change_plan"] == 0
    assert rep["contacts_avoidable_under_recommended"] == 2
    st2 = _with_submittals(tiny())  # required day 10: Q1 is worth asking (net $7,400)
    rep2 = voi.chase_report(st2, rank(st2), ContactPolicy(rule="voi_positive_only"))
    assert rep2["contacts_made"] == 2 and rep2["contacts_avoidable_under_recommended"] == 0


def test_analyzer_envelope_and_panels():
    from cpath import registry
    from cpath.analyzers import ask  # noqa: F401  (registers)
    from cpath.ui.panels import ask as ask_panels  # noqa: F401

    st = tiny(valid_until=1, reservation=Reservation(cost_usd=2000.0, hold_days=5))
    env = registry.ANALYZERS["ask"].run(st, None)
    assert isinstance(env, Envelope) and not env.needs_human
    res = env.result
    assert res["milestone_id"] == "M" and res["delay_cost_usd_per_day"] == 10000.0
    assert res["decision"]["choice"] == "reserve+ask"
    assert any(s.doc_id == "d1" for s in env.sources)
    names = {p.name: p for p in registry.PANELS}
    for nm in ("Ask", "Reserve"):
        html = names[nm].render(env, st)
        assert "data-k" in html
    assert "8,600" in names["Reserve"].render(env, st)

    job = JobProgram(job_id="j", raw_text="x", objective="rank_risks",
                     constraints=[DelayCost(milestone="M", usd_per_day=20000.0)])
    assert registry.ANALYZERS["ask"].run(st, job).result["delay_cost_usd_per_day"] == 20000.0

    st.facts = []
    env2 = registry.ANALYZERS["ask"].run(st, None)
    assert env2.needs_human and "delay cost" in env2.reason


def test_information_never_hurts_randomised():
    """Free instant answers never raise expected cost; a noisy answer is never worth more than a perfect one."""
    import numpy as np
    rng = np.random.default_rng(7)
    for _ in range(40):
        outs = sorted(rng.choice(np.arange(5, 30), size=3, replace=False).tolist())
        pr = rng.dirichlet([1, 1, 1]).tolist()
        st = tiny(valid_until=None, q_cost=0.0, delay=0, outcomes=outs, probs=pr, required=int(rng.integers(5, 30)))
        st.activities[0].duration.nominal_days = outs[0]
        st.levers[0].cost_usd = float(rng.integers(1000, 60000))
        st.levers[0].effect_days = int(rng.integers(1, 15))
        perfect = rank(st)["ask"][0]
        assert perfect["net_value"] >= -1e-6
        st.questions[0].reliability = [[0.8, 0.1, 0.1], [0.1, 0.8, 0.1], [0.1, 0.1, 0.8]]
        noisy = rank(st)["ask"][0]
        assert -1e-6 <= noisy["net_value"] <= perfect["net_value"] + 1e-6


# ----------------------------------------------------------------- wave 2: joint engine vs the wave-1 reference


def _same(new, old):
    assert new["act"]["value"] == A(old["act"]["value"]) and new["act"]["lever_ids"] == old["act"]["lever_ids"]
    assert new["act"]["nothing"] == A(old["act"]["nothing"])
    for qn, qo in zip(new["ask"], old["ask"]):
        assert qn["question_id"] == qo["question_id"]
        for k in ("Q_ask", "ask_alone", "best_ask_without_reservation", "net_value", "gross_value",
                  "value_if_free_and_instant"):
            assert qn[k] == A(qo[k]), k
        assert (qn["commit_now"], qn["reserve"]) == (qo["commit_now"], qo["reserve"])
    assert new["decision"]["choice"] == old["decision"]["choice"]
    assert [(d["question_id"], d["reason"]) for d in new["dont_chase"]] == \
        [(d["question_id"], d["reason"]) for d in old["dont_chase"]]


@pytest.mark.parametrize("kw", [dict(), dict(valid_until=1), dict(valid_until=1, reservation=Reservation(
    cost_usd=2000.0, hold_days=5)), dict(reliability=[[0.85, 0.15], [0.15, 0.85]]), dict(required=25),
    dict(q_cost=9000.0)])
def test_joint_engine_agrees_with_one_latent_reference(kw):
    st = tiny(**kw)
    new = voi.rank_questions(st, "M", 10000.0, approval_latency_days=0, horizon=10 ** 6)
    old = voi.rank_questions_one_latent(st, "M", 10000.0)
    assert new["belief"]["exact"] and new["belief"]["scenarios"] == 2
    _same(new, old)


def test_joint_agrees_with_reference_randomised():
    import numpy as np
    rng = np.random.default_rng(11)
    for _ in range(30):
        outs = sorted(rng.choice(np.arange(5, 30), size=3, replace=False).tolist())
        st = tiny(valid_until=int(rng.integers(0, 6)), q_cost=float(rng.integers(0, 5000)),
                  delay=int(rng.integers(1, 6)), outcomes=outs, probs=rng.dirichlet([1, 1, 1]).tolist(),
                  required=int(rng.integers(5, 30)),
                  reservation=Reservation(cost_usd=float(rng.integers(0, 4000)), hold_days=int(rng.integers(1, 8))),
                  reliability=[[0.8, 0.1, 0.1], [0.1, 0.8, 0.1], [0.1, 0.1, 0.8]])
        st.activities[0].duration.nominal_days = outs[0]
        st.levers[0].effect_days = int(rng.integers(1, 20))
        st.levers[0].cost_schedule = [(0, 14000.0), (int(rng.integers(1, 6)), float(rng.integers(14000, 30000)))]
        _same(voi.rank_questions(st, "M", 10000.0, approval_latency_days=0, horizon=10 ** 6),
              voi.rank_questions_one_latent(st, "M", 10000.0))


# ----------------------------------------------------------------- E3: latency, horizon, sunk spend, budget, updates


def test_approval_latency_closes_a_same_day_slot():
    st = tiny(valid_until=0)
    assert rank(st, approval_latency_days=0)["act"]["value"] == A(14000.0)
    r = rank(st, approval_latency_days=1)  # the order executes on day 1, after the slot closed
    assert r["act"]["value"] == A(40000.0) and r["act"]["lever_ids"] == []
    assert r["approval_latency_days"] == 1


def test_finite_horizon_makes_late_answers_useless():
    r = rank(tiny(), horizon=1)  # plan locked after day 1; the answer comes on day 2
    q = r["ask"][0]
    assert q["ask_alone"] == A(41000.0) and q["Q_ask"] == A(15000.0)
    assert r["dont_chase"][0]["reason"] == "too_late"
    assert r["decision"]["choice"] == "act now"


def test_committed_spend_is_sunk():
    r = rank(tiny(), committed=["EXP"])
    assert r["act"]["value"] == A(0.0) and r["act"]["nothing"] == A(0.0)
    assert r["dont_chase"][0]["reason"] == "no_flip"
    assert "EXP" not in r["levers_considered"]


def test_remaining_budget_binds_across_steps():
    kw = dict(valid_until=1, reservation=Reservation(cost_usd=2000.0, hold_days=5))
    assert rank(tiny(**kw), max_usd=17000.0)["decision"]["choice"] == "reserve+ask"   # 1k + 2k + 14k fits
    r = rank(tiny(**kw), max_usd=17000.0, spent_usd=1000.0)                            # only $16k left
    assert r["remaining_budget_usd"] == 16000.0
    assert r["decision"]["choice"] == "act now" and r["decision"]["lever_ids_now"] == ["EXP"]


def test_scheduled_update_fact_drives_wait():
    st = tiny()
    st.facts.append(Fact(id="f-upd", value={"kind": "scheduled_update", "day": 3, "latent": "X",
                                            "name": "factory test report"},
                         source=st.facts[0].source, role="forecast"))
    r = rank(st)
    assert r["wait"]["best"]["value"] == A(5600.0) and r["wait"]["best"]["fact_id"] == "f-upd"
    assert r["decision"]["choice"] == "wait"


# ----------------------------------------------------------------- E2: sequential two-step


def seq_state():
    """X takes 10/20/30 d (1/3 each), due day 10, $10k/day. S1 (-10 d) $15k, S2 (-20 d) $40k.
    Q1 ($1k, 1 d) tells 10 from {20, 30}; Q2 ($1k, 1 d) tells 30 from {10, 20}."""
    st = tiny(outcomes=(10, 20, 30), probs=(1 / 3, 1 / 3, 1 / 3), valid_until=None)
    st.levers = [Lever(id="S1", name="S1", kind="shorten", target="X", effect_days=10, cost_usd=15000.0),
                 Lever(id="S2", name="S2", kind="shorten", target="X", effect_days=20, cost_usd=40000.0)]
    st.questions = [Question(id="Q1", latent="X", cost_usd=1000.0, delay_days=1, owner_role="a",
                             reliability=[[1, 0], [0, 1], [0, 1]]),
                    Question(id="Q2", latent="X", cost_usd=1000.0, delay_days=1, owner_role="b",
                             reliability=[[1, 0], [1, 0], [0, 1]])]
    return st


def test_sequential_two_step_beats_one_step_and_pair():
    r = rank(seq_state())
    assert r["act"]["value"] == A(40000.0)                      # S2 now
    one = {q["question_id"]: q["Q_ask"] for q in r["ask"]}
    assert one["Q1"] == A(1000 + 2 / 3 * 40000)                 # $27,666.67
    assert one["Q2"] == A(1000 + 2 / 3 * 15000 + 1 / 3 * 40000)  # $24,333.33
    pair = r["pairs"][0]
    assert pair["Q_ask"] == A(2000 + 1 / 3 * 15000 + 1 / 3 * 40000)  # $20,333.33 together
    seq = {(s["first"], s["then_maybe"]): s["value"] for s in r["sequential"]}
    # Q1 first; if it says "long" (P 2/3), Q2 is worth asking: 1k + 0.5*15k + 0.5*40k = 28.5k
    assert seq[("Q1", "Q2")] == A(1000 + 2 / 3 * 28500)          # $20,000
    assert r["two_step"]["value"] == A(20000.0)
    assert r["two_step"]["first_action"]["ask"] == "Q1"
    d = r["decision"]  # F4: the decision follows the strictly cheaper two-step plan; one-step kept for display
    assert (d["choice"], d["question_id"], d["rule"], d["value"]) == ("ask", "Q1", "two-step", A(20000.0))
    assert d["saving_vs_act"] == A(20000.0)
    assert (d["one_step"]["question_id"], d["one_step"]["value"]) == ("Q2", A(24333.33))
    chosen = [c for c in r["comparison"] if c["chosen"]]
    assert len(chosen) == 1 and chosen[0]["value"] == min(c["value"] for c in r["comparison"])
    assert _expectimax_value(seq_state(), 5) == A(20000.0)  # the independent optimum equals the two-step value


# ----------------------------------------------------------------- cross-check with the independent expectimax


def _random_instance(rng, n_questions):
    import numpy as np
    n_out = int(rng.integers(2, 4))
    outs = sorted(rng.choice(np.arange(4, 16), size=n_out, replace=False).tolist())
    st = tiny(outcomes=outs, probs=rng.dirichlet([1] * n_out).tolist(), required=int(rng.integers(4, 16)),
              valid_until=None)
    st.activities[0].duration.nominal_days = outs[0]
    st.levers = []
    for i in range(int(rng.integers(1, 4))):
        vu = [None, 1, 2, 3][int(rng.integers(0, 4))]
        c0 = float(rng.integers(1, 8) * 1000)
        lv = Lever(id=f"L{i}", name=f"L{i}", kind="shorten", target="X", effect_days=int(rng.integers(1, 9)),
                   cost_usd=c0, valid_until_day=vu)
        if rng.random() < 0.5:
            lv.cost_schedule = [(0, c0), (int(rng.integers(1, 4)), c0 + float(rng.integers(1, 5) * 1000))]
        if vu is not None and rng.random() < 0.6:
            lv.reservation = Reservation(cost_usd=float(rng.integers(0, 3) * 500), hold_days=int(rng.integers(1, 5)))
        st.levers.append(lv)
    if len(st.levers) >= 2 and rng.random() < 0.3:
        st.levers[0].excludes = [st.levers[1].id]
    st.questions = []
    for k in range(n_questions):
        rel = None
        if rng.random() < 0.5:
            rel = (0.8 * np.eye(n_out) + 0.2 / n_out).tolist()
        st.questions.append(Question(id=f"Q{k}", latent="X", cost_usd=float(rng.integers(0, 6) * 500),
                                     delay_days=int(rng.integers(1, 4)), owner_role="r", reliability=rel))
    return st


def _expectimax_value(st, H):
    from gen import expectimax as ex
    prob = ex.problem_from_project(st.model_dump(mode="json"), "M", H)
    return ex.value(prob)


def test_one_step_equals_expectimax_with_one_question():
    """With one question and non-decreasing prices the one-step policy is optimal: values must agree exactly."""
    import numpy as np
    rng = np.random.default_rng(2026)
    H = 5
    for _ in range(100):
        st = _random_instance(rng, 1)
        r = rank(st, approval_latency_days=0, horizon=H - 1)
        mine = min([r["act"]["value"]] + [q["Q_ask"] for q in r["ask"] if q["Q_ask"] is not None])
        assert mine == A(_expectimax_value(st, H), abs=0.006)  # results are rounded to cents


def test_two_step_bounds_against_expectimax():
    from cpath.checkers.ask_checks import run_ask_checks
    """With 2 questions: expectimax <= two-step <= one-step (regret is reported, never negative)."""
    import numpy as np
    rng = np.random.default_rng(7)
    H = 5
    for _ in range(25):
        st = _random_instance(rng, 2)
        r = rank(st, approval_latency_days=0, horizon=H - 1)
        assert all(v.passed for v in run_ask_checks(st, r))
        one = min([r["act"]["value"]] + [q["Q_ask"] for q in r["ask"] if q["Q_ask"] is not None])
        two = r["two_step"]["value"]
        opt = _expectimax_value(st, H)
        assert opt <= two + 0.006 and two <= one + 1e-6
        assert r["decision"]["value"] == A(two, abs=0.006)  # the decision takes the two-step value


def test_analyzer_applies_one_day_approval_latency():
    from cpath.analyzers.ask import APPROVAL_LATENCY_DAYS, AskAnalyzer
    st = tiny(valid_until=0)  # the slot closes today: with approval it cannot be bought
    env = AskAnalyzer().run(st, None)
    assert APPROVAL_LATENCY_DAYS == 1 and env.result["approval_latency_days"] == 1
    assert env.result["act"]["value"] == A(40000.0)


# ----------------------------------------------------------------- wave 2c: reserve+wait (F5) and the ask checks


def _update_fact(st, day=2, latent="X", name="factory test report"):
    st.facts.append(Fact(id=f"f-upd-{day}", value={"kind": "scheduled_update", "day": day, "latent": latent,
                                                     "name": name}, source=st.facts[0].source, role="forecast"))
    return st


def test_reserve_and_wait_for_a_free_update():
    """F5: offer open only today, $500 hold for 3 days, free update on day 2: hold, wait, buy only if needed."""
    st = _update_fact(tiny(valid_until=0, reservation=Reservation(cost_usd=500.0, hold_days=3)))
    st.questions = []
    r = rank(st)
    d = r["decision"]
    assert (d["choice"], d["reserve"], d["until_day"], d["value"]) == ("reserve+wait", ["EXP"], 2, A(6100.0))
    assert d["saving_vs_act"] == A(14000.0 - 6100.0)
    rows = {c["option"]: c["value"] for c in r["comparison"]}
    assert rows["wait"] == A(40000.0) and rows["reserve+wait"] == A(6100.0)
    st2 = _update_fact(tiny(valid_until=0, reservation=Reservation(cost_usd=500.0, hold_days=3)))
    r2 = rank(st2)  # a $1k question answering on day 2 is worse than the free update
    assert r2["ask"][0]["Q_ask"] == A(7100.0) and r2["decision"]["choice"] == "reserve+wait"


def test_ask_checks_pass_on_engine_results_and_catch_tampering():
    import copy

    from cpath.checkers.ask_checks import run_ask_checks
    cases = [tiny(), tiny(valid_until=1), tiny(valid_until=1, reservation=Reservation(cost_usd=2000.0, hold_days=5)),
             tiny(required=25), tiny(q_cost=9000.0), seq_state(),
             _update_fact(tiny(valid_until=0, reservation=Reservation(cost_usd=500.0, hold_days=3)))]
    for st in cases:
        for kw in (dict(), dict(max_usd=17000.0), dict(approval_latency_days=1)):
            r = rank(st, **kw)
            bad = [v for v in run_ask_checks(st, r) if not v.passed]
            assert not bad, (kw, bad)
    st = tiny(valid_until=1, reservation=Reservation(cost_usd=2000.0, hold_days=5))
    r = rank(st)
    t1 = copy.deepcopy(r)
    t1["decision"]["saving_vs_act"] += 100
    t2 = copy.deepcopy(r)
    for c in t2["comparison"]:
        c["chosen"] = c["option"] == "act now"
    st3 = tiny(reservation=Reservation(cost_usd=2000.0, hold_days=5))
    t3 = copy.deepcopy(rank(st3))
    t3["decision"]["reserve"] = ["EXP"]  # offer still open when the answer arrives: holding is pointless
    t4 = copy.deepcopy(rank(tiny(required=25)))
    t4["ask"][0]["value_if_free_and_instant"] = 500.0
    t5 = copy.deepcopy(r)
    t5["remaining_budget_usd"] = 5000.0
    for tampered, check in [(t1, "ask.saving"), (t2, "ask.chosen_is_min"), (t3, "ask.reserve_needed"),
                            (t4, "ask.no_flip"), (t5, "ask.budget")]:
        st_ = {"ask.no_flip": tiny(required=25), "ask.reserve_needed": st3}.get(check, st)
        failed = {v.check for v in run_ask_checks(st_, tampered) if not v.passed}
        assert check in failed, (check, failed)


def test_contact_value_for_chase():
    st = _with_submittals(tiny())  # S1, S2 gate X; Q1 ($1k) net +$7,400; Q9 ($9k) costs more
    v = voi.contact_value(st, "S1")
    assert v == {**v, "could_change_plan": True, "question_id": "Q1", "valued": True, "reason_code": "voi_positive"}
    assert v["net_value_usd"] == A(7400.0)
    q9 = voi.contact_value(st, "Q9")
    assert q9["reason_code"] == "costs_more" and q9["could_change_plan"] is True and q9["net_value_usd"] == A(-600.0)
    slack = _with_submittals(tiny(required=25))
    nf = voi.contact_value(slack, "S2")
    assert (nf["could_change_plan"], nf["reason_code"]) == (False, "no_flip")
    unknown = voi.contact_value(st, "NOPE")
    assert unknown["valued"] is False and unknown["could_change_plan"] is True  # fail closed
    r = rank(st)
    assert voi.contact_value(st, "S1", ranking=r)["net_value_usd"] == A(7400.0)
