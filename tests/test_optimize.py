"""B1-B4, B6: exact lever-subset search, counterfactuals, and the optimal_over_candidates certificate."""
from __future__ import annotations

import random

import numpy as np
import pytest

from cpath.analyzers.recover import RecoverAnalyzer
from cpath.engine import counterfactual, optimize, stn
from cpath.engine.checker import OptimalityCertificate, SubsetRecord, verify_any, verify_optimality
from cpath.project import load_project
from cpath.schemas import (Activity, Budget, Buffer, Deadline, Duration, JobProgram, Lever, Milestone, Precedence,
                           ProjectState, RecoverResult)

M = "ENERGIZE-H2"


def _st(acts, precs, milestones, levers, today=0):
    return ProjectState(
        project_id="o", name="opt (synthetic)", day0_date="2026-12-07", today=today,
        activities=[Activity(id=i, name=i, duration=Duration(nominal_days=d), release_day=r) for i, d, r in acts],
        precedences=[Precedence(before=b, after=a, lag_days=lag) for b, a, lag in precs],
        milestones=[Milestone(id=m, name=m, activity=a, required_day=d) for m, a, d in milestones],
        levers=levers)


def _lv(i, target, days, cost, **kw):
    return Lever(id=i, name=i, kind=kw.pop("kind", "shorten"), target=target, effect_days=days, cost_usd=cost, **kw)


def _job(*prims):
    return JobProgram(job_id="j", raw_text="", objective="min_cost", constraints=list(prims))


def _run(st, job=None):
    env = RecoverAnalyzer().run(st, job)
    return env, RecoverResult.model_validate(env.result)


def parallel():
    """Two parallel 10-day branches into E (1 d); required day 6: each branch must lose 5 days."""
    return _st([("A", 10, 0), ("B", 10, 0), ("E", 1, None)], [("A", "E", 0), ("B", "E", 0)], [("M", "E", 6)],
               [_lv("LA", "A", 5, 1000), _lv("LB", "B", 5, 1000), _lv("LA2", "A", 5, 1500)])


# --------------------------------------------------------------------------- Project Alpha acceptance


def test_alpha_13000_plan_is_certified_optimal():
    env, r = _run(load_project())
    assert sorted(r.best_plan.lever_ids) == ["L-CS-FAST", "L-SD-FAST", "L-SWGR-CREW"]
    assert r.best_plan.cost_usd == 13000 and r.best_plan.new_earliest_day == 95
    assert env.result["status"] == "optimal" and env.result["n_subsets"] == 128
    assert env.optimality_scope.startswith("exact over the 128 subsets of the 7 levers")
    cert = OptimalityCertificate.model_validate(env.result["optimality"])
    v = verify_optimality(cert, load_project())
    assert v.passed, v.detail
    assert all(x.reason == "deadline" for x in cert.preceding) and len(cert.preceding) == 7
    assert all(c.passed for c in env.checks) and not env.needs_human
    # prices on the decision day are used (L-XFMR-EXPRESS has a schedule)
    assert env.result["prices"]["L-XFMR-EXPRESS"] == 22000.0


def test_alpha_optimality_certificate_tamper():
    st = load_project()
    cert = OptimalityCertificate.model_validate(RecoverAnalyzer().run(st).result["optimality"])
    dropped = cert.model_copy(deep=True)
    dropped.preceding = dropped.preceding[1:]
    assert not verify_optimality(dropped, st).passed  # incomplete enumeration
    lie = cert.model_copy(deep=True)
    lie.preceding[0] = SubsetRecord(levers=lie.preceding[0].levers, cost_usd=lie.preceding[0].cost_usd,
                                    reason="budget")
    assert not verify_optimality(lie, st).passed  # no budget in this claim
    cheap = cert.model_copy(update={"chosen_cost_usd": 12000.0})
    assert not verify_optimality(cheap, st).passed
    hidden = cert.model_copy(deep=True)
    hidden.candidates = [c for c in hidden.candidates if c != "L-SWGR-OT"]
    hidden.n_subsets = 64
    assert not verify_optimality(hidden, st).passed  # a buyable lever silently left out
    bogus = cert.model_copy(deep=True)
    bogus.deadlines = {M: 94}
    assert not verify_optimality(bogus, st).passed


def test_alpha_two_day_buffer_plan():
    st = load_project()
    env, r = _run(st, _job(Deadline(milestone=M, day=93), Buffer(milestone=M, days=2)))
    assert sorted(r.best_plan.lever_ids) == ["L-CS-FAST", "L-SD-FAST", "L-SWGR-OT"]
    assert r.best_plan.cost_usd == 22000 and r.best_plan.new_earliest_day == 93
    # Buffer alone (no Deadline) gives the same deadline
    job2 = _job(Buffer(milestone=M, days=2))
    env2, r2 = _run(st, job2)
    assert env2.result["deadlines"] == {M: 93} and r2.best_plan.cost_usd == 22000
    assert all(v.passed for v in env2.checks)
    assert verify_any(env2.result["optimality"], st, job2).passed
    # the deadlines are re-derived from state + job, never read from the certificate (R-MATH-6)
    assert not verify_any(env2.result["optimality"], st).passed  # day 93 is not the contract day 95


def test_alpha_counterfactuals():
    env, _ = _run(load_project())
    cf = env.result["counterfactuals"][M]
    assert cf["single_gain"]["L-UPS-AIR"] == 0 and cf["single_gain"]["L-SWGR-AIR"] == 9
    assert cf["levers"]["L-UPS-AIR"]["flags"] == ["zero_alone", "zero_impact"]
    cs = cf["levers"]["L-CS-FAST"]
    assert cs["zero_alone"] and not cs["zero_impact"] and "L-SD-FAST" in cs["complementary_with"]
    pair = next(p for p in cf["pairs"] if {p["a"], p["b"]} == {"L-SD-FAST", "L-CS-FAST"})
    assert (pair["gain_a"], pair["gain_b"], pair["gain_ab"], pair["interaction"]) == (3, 0, 4, 1)
    assert cf["leave_one_out"] == {"L-SWGR-CREW": 3, "L-SD-FAST": 4, "L-CS-FAST": 1}
    # L-XFMR-EXPRESS gains nothing alone but is not zero-impact: once the switchgear chain is cut by 7+ days the
    # transformer chain (float +3) binds
    assert cf["levers"]["L-XFMR-EXPRESS"]["zero_alone"] and not cf["levers"]["L-XFMR-EXPRESS"]["zero_impact"]


def test_alpha_price_schedule_and_expiry_by_day():
    st = load_project()
    st.today = 2  # express haul now $25,000; still bookable
    env, r = _run(st)
    assert env.result["prices"]["L-XFMR-EXPRESS"] == 25000.0
    assert next(e for e in r.effects if e.lever_id == "L-XFMR-EXPRESS").cost_usd == 25000.0
    st.today = 11  # air freight and express haul expired
    env, r = _run(st)
    assert set(env.result["excluded_levers"]) == {"L-UPS-AIR", "L-SWGR-AIR", "L-XFMR-EXPRESS"}
    assert r.best_plan.cost_usd == 13000 and verify_any(env.result["optimality"], st).passed


# --------------------------------------------------------------------------- B6 hand cases


def test_non_additive_parallel_branches():
    st = parallel()
    env, r = _run(st)
    gains = {e.lever_id: e.days_gained for e in r.effects}
    assert gains == {"LA": 0, "LB": 0, "LA2": 0}
    assert sorted(r.best_plan.lever_ids) == ["LA", "LB"] and r.best_plan.cost_usd == 2000
    cf = env.result["counterfactuals"]["M"]
    pab = next(p for p in cf["pairs"] if {p["a"], p["b"]} == {"LA", "LB"})
    assert pab["interaction"] == 5 and pab["flag"] == "complementary"
    paa = next(p for p in cf["pairs"] if {p["a"], p["b"]} == {"LA", "LA2"})
    assert paa["interaction"] == 0  # same branch, both zero while B binds
    assert verify_any(env.result["optimality"], st).passed


def test_substitutes():
    st = _st([("A", 10, 0), ("B", 8, 0), ("E", 1, None)], [("A", "E", 0), ("B", "E", 0)], [("M", "E", 9)],
             [_lv("L1", "A", 5, 100), _lv("L2", "A", 5, 100)])
    env, _ = _run(st)
    p = env.result["counterfactuals"]["M"]["pairs"][0]
    assert (p["gain_a"], p["gain_b"], p["gain_ab"], p["interaction"], p["flag"]) == (2, 2, 2, -2, "substitutes")


def test_prerequisite_closure():
    st = parallel()
    st.levers[0].prerequisites = ["LB"]  # LA can only be bought with LB (fine: the plan needs both anyway)
    st.levers[1].prerequisites = ["LX"]  # LB needs a lever that does not exist / is not a candidate
    env, r = _run(st)
    assert r.best_plan is None and env.needs_human
    st = parallel()
    st.levers[1].prerequisites = ["LA2"]  # LB requires LA2 ($1,500): plan must be closed under prerequisites
    env, r = _run(st)
    assert sorted(r.best_plan.lever_ids) == ["LA2", "LB"] and r.best_plan.cost_usd == 2500
    cert = OptimalityCertificate.model_validate(env.result["optimality"])
    assert any(x.reason == "prerequisite" and sorted(x.levers) == ["LA", "LB"] for x in cert.preceding)
    assert verify_optimality(cert, st).passed


def test_exclusions_and_modes():
    st = parallel()
    st.levers[0].excludes = ["LB"]
    env, r = _run(st)
    assert sorted(r.best_plan.lever_ids) == ["LA2", "LB"]
    cert = OptimalityCertificate.model_validate(env.result["optimality"])
    assert any(x.reason == "excludes" for x in cert.preceding) and verify_optimality(cert, st).passed
    st = parallel()
    for lv in st.levers:
        lv.mode_of = "crash"  # alternative modes of one decision: at most one
    env, r = _run(st)
    assert r.best_plan is None and env.needs_human and "No admissible combination" in env.reason


def test_expired_lever_is_not_used():
    st = parallel()
    st.today = 4
    st.levers[1].valid_until_day = 3
    env, r = _run(st)
    assert r.best_plan is None and env.result["excluded_levers"] == {"LB": "expired"}
    assert "[expired: valid until day 3]" in next(e.reason for e in r.effects if e.lever_id == "LB")


def test_budget_infeasible_explains_cheapest():
    st = parallel()
    env, r = _run(st, _job(Deadline(milestone="M", day=6), Budget(max_usd=1500)))
    assert r.best_plan is None and env.needs_human
    assert "within the $1,500 budget" in env.reason and "LA, LB at $2,000, over the $1,500 budget" in env.reason
    assert env.result["cheapest_ignoring_budget"]["cost_usd"] == 2000


def test_tie_break_prefers_slack_then_fewer_levers():
    st = _st([("A", 10, 0)], [], [("M", "A", 8)],
             [_lv("X", "A", 2, 500), _lv("Y", "A", 4, 500), _lv("P", "A", 1, 250), _lv("Q", "A", 1, 250)])
    env, r = _run(st)
    # $500 options: {X} (day 8), {Y} (day 6), {P, Q} (day 8): the most slack wins
    assert r.best_plan.lever_ids == ["Y"]
    cert = OptimalityCertificate.model_validate(env.result["optimality"])
    assert sorted(sorted(x.levers) for x in cert.preceding if x.reason == "tie_break") == [["P", "Q"], ["X"]]
    assert verify_optimality(cert, st).passed
    st.levers[1].effect_days = 2  # now {X}, {Y}, {P, Q} all finish day 8: fewer levers, then ids
    _, r = _run(st)
    assert r.best_plan.lever_ids == ["X"]


def test_multi_milestone_joint_deadlines():
    st = _st([("A", 10, 0), ("B", 10, 0)], [], [("M1", "A", 8), ("M2", "B", 7)],
             [_lv("LA", "A", 2, 100), _lv("LB", "B", 3, 100), _lv("LB2", "B", 2, 50)])
    env, r = _run(st)
    assert env.result["deadlines"] == {"M1": 8, "M2": 7}
    assert sorted(r.best_plan.lever_ids) == ["LA", "LB"] and env.result["plan_finish"] == {"M1": 8, "M2": 7}
    assert verify_any(r.best_plan.certificate, st).passed and verify_any(env.result["optimality"], st).passed
    assert set(env.result["counterfactuals"]) == {"M1", "M2"}


def test_more_than_16_levers_is_unsupported_scale():
    st = _st([("A", 40, 0)], [], [("M", "A", 30)], [_lv(f"L{i}", "A", 1, 100 + i) for i in range(17)])
    env, r = _run(st)
    assert env.needs_human and r.best_plan is None and env.result["status"] == "unsupported_scale"
    assert "unsupported_scale" in env.reason
    assert env.result["counterfactuals"]["M"]["single_gain"]["L0"] == 1


def test_v2_lever_effects_and_unsupported_modes():
    st = parallel()
    st.levers = [_lv("BOTH", "A", 5, 3000, effects=[("B", 5)]), _lv("LA", "A", 5, 1000), _lv("LB", "B", 5, 1000)]
    _, r = _run(st)
    assert sorted(r.best_plan.lever_ids) == ["LA", "LB"]
    st.levers[0].cost_usd = 1500
    env, r = _run(st)
    assert r.best_plan.lever_ids == ["BOTH"] and verify_any(env.result["optimality"], st).passed
    from cpath.schemas import Mode
    st.activities[0].modes = [Mode(id="fast", duration=Duration(nominal_days=5), cost_usd=1)]
    env = RecoverAnalyzer().run(st)
    assert env.needs_human and "modes" in env.reason and "best_plan" not in env.result


# --------------------------------------------------------------------------- vectorised == exact STN


def _random_state(rng: random.Random) -> ProjectState:
    n = rng.randint(2, 9)
    ids = [f"A{i}" for i in range(n)]
    acts = [(a, rng.randint(0, 12), rng.choice([None, 0, rng.randint(-2, 8)])) for a in ids]
    precs = [(ids[i], ids[j], rng.choice([0, 0, 2])) for j in range(n) for i in range(j) if rng.random() < 0.35]
    levers = []
    for k in range(rng.randint(0, 7)):
        a = rng.choice(ids)
        kind = rng.choice(["shorten", "shorten", "advance_release"])
        lv = _lv(f"L{k}", a, rng.randint(1, 8), 100 * rng.randint(1, 30), kind=kind,
                 valid_until_day=rng.choice([None, 2, -1]))
        if rng.random() < 0.3:
            lv.cost_schedule = [(rng.randint(0, 3), 100.0 * rng.randint(1, 30))]
        if rng.random() < 0.2:
            lv.effects = [(rng.choice(ids), rng.randint(1, 4))]
        levers.append(lv)
    if len(levers) >= 2 and rng.random() < 0.4:
        levers[0].excludes = [levers[1].id]
    if len(levers) >= 3 and rng.random() < 0.3:
        levers[2].prerequisites = [levers[0].id]
    if len(levers) >= 4 and rng.random() < 0.3:
        levers[3].mode_of = levers[1].mode_of = "g"
    st = _st(acts, precs, [], levers, today=rng.randint(0, 3))
    ef = stn.compute_schedule(st).ef
    ms = rng.sample(ids, rng.randint(1, min(2, n)))
    st.milestones = [Milestone(id=f"M{i}", name="m", activity=a, required_day=ef[a] - rng.randint(0, 6))
                     for i, a in enumerate(ms)]
    return st


def test_vectorised_matches_stn_and_certificates_verify():
    rng = random.Random(20261206)
    for _ in range(150):
        st = _random_state(rng)
        cands, _ = optimize.candidate_levers(st)
        mids = [m.id for m in st.milestones]
        acts = [st.milestone(m).activity for m in mids]
        masks = np.arange(1 << len(cands), dtype=np.int64)
        vec = optimize._finish_vectorised(st, cands, acts, masks)
        gen = optimize._finish_general(st, cands, acts, masks)
        assert (vec == gen).all()
        env, r = _run(st)
        for v in env.checks:
            assert v.passed, v.detail
        if env.result["status"] == "optimal":
            # brute force in plain Python over every valid subset
            best = None
            for mask in masks:
                ids = [cands[k].id for k in range(len(cands)) if (int(mask) >> k) & 1]
                s = set(ids)
                if any(x in s for i in ids for x in st.lever(i).excludes):
                    continue
                if any(x not in s for i in ids for x in st.lever(i).prerequisites):
                    continue
                if sum(1 for i in ids if st.lever(i).mode_of == "g") > 1:
                    continue
                sch = stn.compute_schedule(stn.apply_levers(st, ids))
                if all(sch.ef[m.activity] <= m.required_day for m in st.milestones):
                    c = sum(optimize.lever_price(st.lever(i), st.today) for i in ids)
                    best = c if best is None else min(best, c)
            assert best == pytest.approx(r.best_plan.cost_usd)


def test_lever_that_breaks_a_max_lag_coupling():
    """Crashing A below 4 days breaks 'A starts within 6 d of P' + 'B starts when A finishes' + 'B >= P + 10'."""
    st = ProjectState(
        project_id="ml", name="max lag (synthetic)", day0_date="2026-12-07",
        activities=[Activity(id="P", name="P", duration=Duration(nominal_days=4), release_day=0),
                    Activity(id="A", name="A", duration=Duration(nominal_days=5)),
                    Activity(id="B", name="B", duration=Duration(nominal_days=2))],
        precedences=[Precedence(before="P", after="A", max_lag_days=6), Precedence(before="P", after="B", lag_days=10),
                     Precedence(before="A", after="B", max_lag_days=0)],
        milestones=[Milestone(id="M", name="M", activity="B", required_day=15)],
        levers=[_lv("L", "A", 2, 100), _lv("L2", "P", 1, 500)])
    sched = stn.compute_schedule(st)
    assert (sched.es["A"], sched.ef["B"]) == (9, 16)
    env, r = _run(st)
    assert r.best_plan.lever_ids == ["L2"] and r.best_plan.new_earliest_day == 15
    assert "L" in env.result["contradictory_levers"] and [e.lever_id for e in r.effects] == ["L2"]
    cert = OptimalityCertificate.model_validate(env.result["optimality"])
    assert {tuple(x.levers): x.reason for x in cert.preceding} == {(): "deadline", ("L",): "contradiction"}
    assert verify_optimality(cert, st).passed and all(v.passed for v in env.checks)


# --------------------------------------------------------------------------- B5 resource sequencing (POS)


def _crane(cap=1, y_outcomes=None):
    from cpath.engine import scheduler
    from cpath.schemas import ResourceCapacity

    acts = [Activity(id="X", name="X", duration=Duration(nominal_days=5), release_day=0, resources={"crane": 1}),
            Activity(id="Y", name="Y", duration=Duration(nominal_days=3, **(y_outcomes or {})), release_day=0,
                     resources={"crane": 1}),
            Activity(id="W", name="W", duration=Duration(nominal_days=4), release_day=0, resources={"crane": 1})]
    st = ProjectState(project_id="c", name="crane (synthetic)", day0_date="2026-12-07", activities=acts,
                      milestones=[Milestone(id="MX", name="MX", activity="X", required_day=9),
                                  Milestone(id="MY", name="MY", activity="Y", required_day=3),
                                  Milestone(id="MW", name="MW", activity="W", required_day=12)])
    return st, scheduler.sequence(st, [ResourceCapacity(resource="crane", capacity=cap)], seed=1)


def test_pos_by_hand():
    from cpath.engine.checker import verify_sequence

    st, seq = _crane()
    # by hand: one crane, 3 + 5 + 4 days; Y (due 3) first, then X (due 9), then W (due 12): nobody late
    assert seq["status"] == "ok" and seq["order"] == ["Y", "X", "W"] and seq["n_orders"] == 6
    assert seq["schedule"] == {"Y": [0, 3], "X": [3, 8], "W": [8, 12]}
    assert sorted(map(tuple, seq["arcs"])) == [("X", "W"), ("Y", "W"), ("Y", "X")]
    assert all(v["p_on_time"] == 1.0 for v in seq["reliability"].values())
    assert verify_sequence(st, seq).passed
    bad = dict(seq, arcs=[a for a in seq["arcs"] if a != ["X", "W"]])
    assert not verify_sequence(st, bad).passed  # X, W unordered but never overlapped
    over = dict(seq, schedule={"Y": [0, 3], "X": [2, 7], "W": [8, 12]})
    assert not verify_sequence(st, over).passed


def test_pos_capacity_two_and_reliability_lower_bound():
    from cpath.engine.checker import verify_sequence

    st, seq = _crane(cap=2)
    assert seq["finish"] == {"MX": 5, "MY": 3, "MW": 7} and verify_sequence(st, seq).passed
    st, seq = _crane(y_outcomes={"outcomes": [3, 6], "probs": [0.6, 0.4]})
    assert seq["durations"]["Y"] == 3  # P50
    assert seq["reliability"]["MY"]["p_on_time"] == pytest.approx(0.6, abs=0.05)
    assert "lower bound" in seq["policy_note"]


def test_pos_fails_closed():
    from cpath.engine import scheduler
    from cpath.schemas import ResourceCapacity

    st, _ = _crane()
    assert scheduler.sequence(st, [ResourceCapacity(resource="crane", capacity=1, windows=[(0, 5)])])["status"] \
        == "unsupported"
    big = st.model_copy(deep=True)
    big.activities = [Activity(id=f"T{i}", name="t", duration=Duration(nominal_days=1), resources={"crane": 1})
                      for i in range(9)]
    big.milestones = []
    assert scheduler.sequence(big, [ResourceCapacity(resource="crane", capacity=1)], optimiser=None)["status"] \
        == "unsupported_scale"
    from cpath.engine.checker import verify_sequence

    seq = scheduler.sequence(big, [ResourceCapacity(resource="crane", capacity=1)], budget_s=5, workers=2)
    assert seq["status"] == "ok" and seq["solver"].startswith("cpsat-rcpsp") and seq["checked"]
    assert verify_sequence(big, seq).passed
