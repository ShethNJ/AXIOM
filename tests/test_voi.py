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
