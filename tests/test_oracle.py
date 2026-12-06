"""Independent oracle (gen/) vs DEMO_SPEC, hand-checked expectimax cases, and cross-checks against production.

The production package is imported only inside this test module (allowed for tests); gen/ never imports it.
Disagreements are findings: they are marked xfail with the minimal counterexample, never hidden.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from gen import expectimax as ex
from gen import oracle as orc

ROOT = Path(__file__).resolve().parent.parent
ALPHA = ROOT / "demo" / "project_alpha" / "project.json"
M = "ENERGIZE-H2"


# --------------------------------------------------------------------------- DEMO_SPEC from the oracle


@pytest.fixture(scope="module")
def alpha() -> dict:
    return orc.load(ALPHA)


def test_alpha_finish_and_delta_star(alpha):
    assert orc.milestone_finish(alpha, M) == 102
    assert orc.earliest_times_fw(alpha)[f"{M}.f"] == 102  # second, independent formulation
    assert orc.delta_star(alpha, M) == 7
    assert orc.delta_star_lp(alpha, M) == pytest.approx(7)
    assert orc.joint_delta_star(alpha) == 7
    assert not orc.feasible(alpha)
    assert orc.feasible(alpha, {M: 102}) and not orc.feasible(alpha, {M: 101})


def test_alpha_floats(alpha):
    tf = orc.total_floats(alpha)
    assert tf["SUB-SWGR-SD-REV"] == -7
    assert tf["SUB-SWGR-CS-REV"] == -4
    assert tf["SUB-XFMR-REV"] == 3
    assert tf["UPS-FAB"] == tf["UPS-SHIP"] == tf["UPS-INST"] == 30
    # DEMO_SPEC at-risk rule (float <= 5): exactly SD, CS, XFMR among the submittal-gated reviews
    gated = ["SUB-SWGR-SD-REV", "SUB-SWGR-CS-REV", "SUB-XFMR-REV", "UPS-FAB", "SUB-BUSWAY-REV", "SUB-TRAY-REV",
             "SUB-LIGHT-REV", "SUB-FA-REV", "SUB-BMS-REV", "SUB-GEN-REV"]
    assert sorted(a for a in gated if tf[a] <= 5) == ["SUB-SWGR-CS-REV", "SUB-SWGR-SD-REV", "SUB-XFMR-REV"]


def test_alpha_single_lever_gains(alpha):
    want = {"L-UPS-AIR": 0, "L-SWGR-OT": 5, "L-SWGR-AIR": 9, "L-SWGR-CREW": 3, "L-SD-FAST": 3, "L-CS-FAST": 0}
    assert {lid: orc.days_gained(alpha, [lid], M) for lid in want} == want
    assert orc.milestone_finish(orc.apply_levers(alpha, ["L-SWGR-AIR"]), M) == 93


def test_alpha_cheapest_recovery(alpha):
    best = orc.cheapest_recovery(alpha)
    assert best["lever_ids"] == ["L-CS-FAST", "L-SD-FAST", "L-SWGR-CREW"]
    assert best["cost_usd"] == 13000 and best["unique"] and best["new_finish"] == {M: 95}


# --------------------------------------------------------------------------- expectimax hand cases (KICKOFF v5 §5)


def test_kickoff_answer_before_expiry():
    r = ex.solve(ex.kickoff_example(valid_until=1, delay=1))
    assert r["act"] == 14000 and r["nothing"] == 40000
    assert r["ask"]["ASK"]["alone"] == pytest.approx(6600)
    assert r["net_value"]["ASK"] == pytest.approx(7400)
    assert r["value"] == pytest.approx(6600) and r["first_action"] == {"buy": [], "reserve": [], "ask": ["ASK"]}
    assert r["hindsight"] == pytest.approx(5600)  # 0.4 * 14k: lower bound, reported separately


def test_kickoff_expires_before_answer():
    r = ex.solve(ex.kickoff_example(valid_until=0, delay=2))
    assert r["ask"]["ASK"]["alone"] == pytest.approx(41000)
    assert r["value"] == pytest.approx(14000)
    assert r["first_action"] == {"buy": ["EXPEDITE"], "reserve": [], "ask": []}
    assert r["net_value"]["ASK"] < 0


def test_kickoff_slot_hold():
    r = ex.solve(ex.kickoff_example(valid_until=0, delay=2, reservation={"cost": 2000.0, "hold_days": 2}))
    assert r["value"] == pytest.approx(8600)
    assert r["first_action"] == {"buy": [], "reserve": ["EXPEDITE"], "ask": ["ASK"]}
    assert r["act"] - r["value"] == pytest.approx(5400)
    # a hold that lapses before the answer is worthless
    r2 = ex.solve(ex.kickoff_example(valid_until=0, delay=2, reservation={"cost": 2000.0, "hold_days": 1}))
    assert r2["value"] == pytest.approx(14000)


def test_expectimax_noisy_answer_and_policy_eval():
    # 85 %-reliable answer: posterior after "needed" = 0.34/(0.34+0.09)
    p = ex.kickoff_example(valid_until=1, delay=1)
    p["questions"][0]["reliability"] = [[0.85, 0.15], [0.15, 0.85]]
    r = ex.solve(p)
    # ask, then buy iff the answer says "needed": 1000 + P(y=needed)*14000 + P(needed, y=not)*100000
    by_hand = 1000 + (0.4 * 0.85 + 0.6 * 0.15) * 14000 + 0.4 * 0.15 * 100000
    assert by_hand == pytest.approx(13020)
    assert r["ask"]["ASK"]["alone"] == pytest.approx(by_hand)
    assert r["value"] == pytest.approx(13020)

    def follow_answer(day, obs):
        if day == 0:
            return {"ask": ["ASK"]}
        if day == 1 and obs["answers"].get("ASK") == 0:
            return {"buy": ["EXPEDITE"]}
        return {}

    assert ex.evaluate_policy(p, follow_answer) == pytest.approx(by_hand)
    assert ex.evaluate_policy(p, lambda d, o: {"buy": ["EXPEDITE"]} if d == 0 else {}) == pytest.approx(14000)
    with pytest.raises(ValueError):
        ex.evaluate_policy(p, lambda d, o: {"buy": ["EXPEDITE"]} if d == 3 else {})  # expired on day 3


def test_expectimax_price_rise_and_excludes():
    # price rises on day 1; two exclusive levers; the optimal online policy is checked against enumeration by hand
    p = {"states": ["late", "ok"], "prior": [0.5, 0.5], "horizon": 3, "required_day": 10,
         "delay_cost_per_day": 1000.0, "finish": {"late": 20, "ok": 10},
         "levers": [{"id": "A", "cost": 3000.0, "cost_schedule": [[1, 6000.0]], "valid_until": None, "gain": 10,
                     "excludes": ["B"]},
                    {"id": "B", "cost": 4000.0, "valid_until": None, "gain": 10}],
         "questions": [{"id": "Q", "cost": 100.0, "delay": 1, "reliability": None}]}
    r = ex.solve(p)
    # act: A now = 3000 ; ask then buy B if late = 100 + 0.5*4000 = 2100 (A costs 6000 after day 0)
    assert r["act"] == 3000 and r["value"] == pytest.approx(2100)
    assert r["hindsight"] == pytest.approx(0.5 * 3000)


# --------------------------------------------------------------------------- cross-check vs production engine


def _engine():
    from cpath import registry

    registry.load_plugins()
    return registry


def _random_state(rng: random.Random, n_milestones: int = 1, edge_levers: bool = False, timed: bool = False):
    from cpath.schemas import Activity, Duration, Lever, Milestone, Precedence, ProjectState

    n = rng.randint(3, 9)
    ids = [f"A{i}" for i in range(n)]
    acts, precs = [], []
    for i, a in enumerate(ids):
        rel = rng.choice([None, None, 0, rng.randint(0, 12)])
        acts.append(Activity(id=a, name=a, duration=Duration(nominal_days=rng.randint(0, 15)), release_day=rel))
        for j in range(i):
            if rng.random() < 0.35:
                precs.append(Precedence(before=ids[j], after=a, lag_days=rng.choice([0, 0, 0, rng.randint(1, 4)])))
    has_succ = {p.before for p in precs}
    sinks = [a for a in ids if a not in has_succ]
    ms_acts = []
    if n_milestones == 1:
        # one terminal activity fed by every sink, so every activity feeds the milestone
        acts.append(Activity(id="END", name="END", duration=Duration(nominal_days=rng.randint(1, 5))))
        precs += [Precedence(before=s, after="END") for s in sinks]
        ms_acts = ["END"]
    else:
        ms_acts = rng.sample(ids, min(n_milestones, len(ids)))
    st = ProjectState(project_id="rand", name="rand (synthetic)", day0_date="2026-12-07", activities=acts,
                      precedences=precs, milestones=[])
    raw = st.model_dump()
    ef = orc.earliest_finishes(raw)
    st.milestones = [Milestone(id=f"M{k}", name=f"M{k}", activity=a, required_day=ef[a] + rng.randint(-9, 3))
                     for k, a in enumerate(ms_acts)]
    levers = []
    for k in range(rng.randint(0, 6)):
        act = rng.choice(st.activities)
        if act.release_day is not None and act.release_day > 0 and rng.random() < 0.3:
            kind, eff = "advance_release", rng.randint(1, act.release_day if not edge_levers else act.release_day + 5)
        else:
            d = act.duration.nominal_days
            if d == 0 and not edge_levers:
                continue
            kind, eff = "shorten", rng.randint(1, max(1, d if not edge_levers else d + 5))
        levers.append(Lever(id=f"L{k}", name=f"L{k}", kind=kind, target=act.id, effect_days=eff,
                            cost_usd=500 * rng.randint(1, 40),
                            valid_until_day=rng.choice([None, None, 5, -1])))
    if timed:  # V2 lever pricing: decision day > 0, price schedules, expiries around today
        st.today = rng.randint(0, 6)
        for lv in levers:
            lv.valid_until_day = rng.choice([None, st.today - 1, st.today, st.today + 2])
            if rng.random() < 0.5:
                lv.cost_schedule = [(rng.randint(0, 8), 500.0 * rng.randint(1, 40))]
    if len(levers) >= 2 and rng.random() < 0.4:
        a, b = rng.sample(levers, 2)
        a.excludes = [b.id]
    st.levers = levers
    return st


def _compare_diagnose(registry, st, sink_anchor=None):
    from cpath.schemas import DiagnoseResult

    raw = st.model_dump()
    d = DiagnoseResult.model_validate(registry.ANALYZERS["diagnose"].run(st).result)
    ef = orc.earliest_finishes(raw)
    tf = orc.total_floats(raw, sink_anchor)
    bad = []
    for ms in d.milestones:
        m = st.milestone(ms.milestone_id)
        ds = orc.delta_star(raw, m.id)
        if ms.earliest_day != ef[m.activity]:
            bad.append(f"{m.id} finish engine {ms.earliest_day} oracle {ef[m.activity]}")
        if ms.slip_days != ds:
            bad.append(f"{m.id} Delta* engine {ms.slip_days} oracle {ds}")
        if ms.feasible != (ds == 0):
            bad.append(f"{m.id} feasible engine {ms.feasible} oracle {ds == 0}")
    for row in d.schedule:
        if row.ef != ef[row.activity_id]:
            bad.append(f"{row.activity_id} EF engine {row.ef} oracle {ef[row.activity_id]}")
        if tf[row.activity_id] is not None and row.total_float != tf[row.activity_id]:
            bad.append(f"{row.activity_id} float engine {row.total_float} oracle {tf[row.activity_id]}")
    return bad


def _compare_recover(registry, st):
    from cpath.schemas import RecoverResult

    raw = st.model_dump()
    m = st.milestones[0]
    best = orc.cheapest_recovery(raw, m.id)
    late = orc.delta_star(raw, m.id) > 0
    r = RecoverResult.model_validate(registry.ANALYZERS["recover"].run(st).result)
    bad = []
    if not late:
        return bad  # nothing to recover; engine output shape for on-time milestones is not part of this check
    if best is None:
        if r.best_plan is not None and r.best_plan.feasible:
            bad.append(f"engine plan {r.best_plan.lever_ids} ${r.best_plan.cost_usd} but oracle: no subset works")
        return bad
    if r.best_plan is None:
        bad.append(f"engine no plan; oracle {best['lever_ids']} ${best['cost_usd']}")
        return bad
    if abs(r.best_plan.cost_usd - best["cost_usd"]) > 1e-6:
        bad.append(f"cost engine {r.best_plan.lever_ids} ${r.best_plan.cost_usd} oracle {best['lever_ids']} "
                   f"${best['cost_usd']}")
    elif best["unique"] and sorted(r.best_plan.lever_ids) != best["lever_ids"]:
        bad.append(f"subset engine {sorted(r.best_plan.lever_ids)} oracle {best['lever_ids']}")
    newf = orc.milestone_finish(orc.apply_levers(raw, r.best_plan.lever_ids), m.id)
    if r.best_plan.new_earliest_day != newf:
        bad.append(f"new finish engine {r.best_plan.new_earliest_day} oracle {newf}")
    for e in r.effects:
        g = orc.days_gained(raw, [e.lever_id], m.id)
        if e.days_gained != g:
            bad.append(f"{e.lever_id} gain engine {e.days_gained} oracle {g}")
    return bad


def _describe(st) -> str:
    return json.dumps({"activities": [(a.id, a.duration.nominal_days, a.release_day) for a in st.activities],
                       "precedences": [(p.before, p.after, p.lag_days) for p in st.precedences],
                       "milestones": [(m.id, m.activity, m.required_day) for m in st.milestones],
                       "levers": [(lv.id, lv.kind, lv.target, lv.effect_days, lv.cost_usd, lv.valid_until_day,
                                   lv.excludes, lv.cost_schedule) for lv in st.levers], "today": st.today})


def _report(f) -> str:
    nl = chr(10)
    return f"{len(f)} disagreements; smallest:" + nl + nl.join(f"case {i}: {bad}{nl}  {desc}"
                                                             for _, i, bad, desc in f[:3])


def _sweep(kind: str, n: int, seed: int, sink_anchor=None, **kw):
    registry = _engine()
    rng = random.Random(seed)
    failures = []
    for i in range(n):
        st = _random_state(rng, **kw)
        bad = _compare_diagnose(registry, st, sink_anchor) if kind == "diagnose" else _compare_recover(registry, st)
        if bad:
            failures.append((len(st.activities) + len(st.levers), i, bad, _describe(st)))
    failures.sort()
    return failures


def test_alpha_engine_agrees(alpha):
    from cpath.schemas import ProjectState

    registry = _engine()
    st = ProjectState.model_validate(alpha)
    assert _compare_diagnose(registry, st) == []
    assert _compare_recover(registry, st) == []


def test_random_single_milestone_diagnose_and_recover():
    """200 seeded random DAGs, one milestone fed by every activity, conventional levers."""
    f1 = _sweep("diagnose", 200, seed=20261206)
    f2 = _sweep("recover", 200, seed=20261206)
    msg = "\n".join(f"case {i}: {bad}\n  {desc}" for _, i, bad, desc in (f1 + f2)[:3])
    assert not f1 and not f2, f"{len(f1)} diagnose / {len(f2)} recover disagreements; smallest:\n{msg}"


FLOAT_FINDING = ("FINDING (minor): production total float of an activity that feeds a "
                 "milestone is also limited by a downstream branch that feeds NO milestone (that branch's sink is "
                 "anchored at T = max(max EF, max required_day)), so it is not 'relative to milestone required "
                 "days' as ScheduleRow documents. Minimal case: A(10d, release 0) -> B(10d), milestone M = finish A "
                 "required day 12: oracle float(A) = 2, production 0. Project Alpha unaffected (every activity "
                 "feeds ENERGIZE-H2).")


@pytest.mark.xfail(strict=True, reason=FLOAT_FINDING)
def test_float_minimal_counterexample():
    from cpath.schemas import Activity, DiagnoseResult, Duration, Milestone, Precedence, ProjectState

    st = ProjectState(project_id="min", name="min (synthetic)", day0_date="2026-12-07",
                      activities=[Activity(id="A", name="A", duration=Duration(nominal_days=10), release_day=0),
                                  Activity(id="B", name="B", duration=Duration(nominal_days=10))],
                      precedences=[Precedence(before="A", after="B")],
                      milestones=[Milestone(id="M", name="M", activity="A", required_day=12)])
    assert orc.total_floats(st.model_dump())["A"] == 2
    d = DiagnoseResult.model_validate(_engine().ANALYZERS["diagnose"].run(st).result)
    assert {r.activity_id: r.total_float for r in d.schedule}["A"] == 2


@pytest.mark.xfail(strict=True, reason=FLOAT_FINDING)
def test_random_multi_milestone_diagnose():
    """200 seeded random DAGs with 3 milestones on arbitrary activities, oracle's milestone-relative float."""
    f = _sweep("diagnose", 200, seed=7, n_milestones=3)
    assert not f, _report(f)


def test_random_multi_milestone_diagnose_engine_float_convention():
    """Same 200 networks (and 200 more with 2 milestones): finish days, Delta*, feasibility agree exactly, and the
    production float is reproduced exactly once non-milestone sinks are anchored at max(max EF, max required)."""
    f = _sweep("diagnose", 200, seed=7, sink_anchor="nonmilestone", n_milestones=3)
    f += _sweep("diagnose", 200, seed=5, sink_anchor="nonmilestone", n_milestones=2)
    assert not f, _report(f)


def test_random_edge_levers_recover():
    """Edge conventions: shorten by more than the duration (oracle floors at 0), advance a release below day 0
    (oracle: nothing starts before day 0)."""
    f = _sweep("recover", 200, seed=99, edge_levers=True)
    msg = "\n".join(f"case {i}: {bad}\n  {desc}" for _, i, bad, desc in f[:3])
    assert not f, f"{len(f)} disagreements; smallest:\n{msg}"


def test_random_timed_levers_recover():
    """V2 lever timing without price schedules: today in 0..6, expiries around today."""
    registry = _engine()
    rng = random.Random(314)
    bad = []
    for _ in range(200):
        st = _random_state(rng, timed=True)
        for lv in st.levers:
            lv.cost_schedule = None
        b = _compare_recover(registry, st)
        if b:
            bad.append((len(st.activities) + len(st.levers), 0, b, _describe(st)))
    assert not bad, _report(sorted(bad))


PRICE_FINDING = ("FINDING (major once price schedules are in the data): production recover prices levers at "
                 "cost_usd and ignores Lever.cost_schedule (INTERFACES: price on day t = last entry with "
                 "from_day <= t). Minimal case: A(10d, release 0), milestone finish A required day 8, lever L "
                 "shorten A by 2, cost_usd 5000, cost_schedule [(0, 3000)], today 0: oracle plan {L} $3,000, "
                 "production {L} $5,000. In 200 random timed cases with schedules some plans pick a different subset.")


@pytest.mark.xfail(strict=True, reason=PRICE_FINDING)
def test_price_schedule_minimal_counterexample():
    from cpath.schemas import Activity, Duration, Lever, Milestone, ProjectState, RecoverResult

    st = ProjectState(project_id="min", name="min (synthetic)", day0_date="2026-12-07",
                      activities=[Activity(id="A", name="A", duration=Duration(nominal_days=10), release_day=0)],
                      milestones=[Milestone(id="M", name="M", activity="A", required_day=8)],
                      levers=[Lever(id="L", name="L", kind="shorten", target="A", effect_days=2, cost_usd=5000,
                                    cost_schedule=[(0, 3000.0)])])
    assert orc.cheapest_recovery(st.model_dump())["cost_usd"] == 3000
    r = RecoverResult.model_validate(_engine().ANALYZERS["recover"].run(st).result)
    assert r.best_plan.cost_usd == 3000


@pytest.mark.xfail(strict=True, reason=PRICE_FINDING)
def test_random_priced_levers_recover():
    """V2 lever timing with one-step price schedules (price on `today`)."""
    f = _sweep("recover", 200, seed=314, timed=True)
    assert not f, _report(f)


# --------------------------------------------------------------------------- expectimax on a project dict


def _kickoff_project(valid_until: int, delay: int, reservation=None) -> dict:
    """KICKOFF v5 §5 as a raw project: X takes 10 days (p 0.6) or 20 days (p 0.4); expedite saves 10 days."""
    lever = {"id": "EXPEDITE", "name": "Expedite", "kind": "shorten", "target": "X", "effect_days": 10,
             "cost_usd": 14000.0, "valid_until_day": valid_until, "cost_schedule": None,
             "reservation": reservation, "excludes": []}
    return {"today": 0, "activities": [{"id": "X", "name": "X", "release_day": 0,
                                        "duration": {"nominal_days": 10, "outcomes": [10, 20], "probs": [0.6, 0.4],
                                                     "factors": []}}],
            "precedences": [], "milestones": [{"id": "M", "name": "M", "activity": "X", "required_day": 10}],
            "levers": [lever],
            "facts": [{"id": "F-LD", "value": {"kind": "delay_cost", "milestone": "M", "usd_per_day": 10000.0}}],
            "questions": [{"id": "ASK", "latent": "X", "cost_usd": 1000.0, "delay_days": delay, "owner_role": "vendor",
                           "reliability": None}]}


def test_expectimax_from_project_reproduces_kickoff():
    r = ex.solve(ex.problem_from_project(_kickoff_project(1, 1), "M", horizon=5))
    assert (r["act"], r["nothing"], r["value"], r["net_value"]["ASK"]) == (14000, 40000, 6600, 7400)
    r = ex.solve(ex.problem_from_project(_kickoff_project(0, 2), "M", horizon=5))
    assert (r["ask"]["ASK"]["alone"], r["value"]) == (41000, 14000)
    r = ex.solve(ex.problem_from_project(_kickoff_project(0, 2, {"cost_usd": 2000.0, "hold_days": 2}), "M", horizon=5))
    assert r["value"] == 8600


def test_expectimax_from_project_factor_and_noisy_question():
    # a shared factor (p 0.5) adds 5 days to X; vendor answer 85 % reliable. Checked against a hand enumeration.
    p = _kickoff_project(1, 1)
    p["facts"].append({"id": "F-FAC", "value": {"kind": "factor", "name": "congestion", "p_active": 0.5,
                                                "shift": {"X": 5}}})
    p["questions"][0]["reliability"] = [[0.85, 0.15], [0.15, 0.85]]
    prob = ex.problem_from_project(p, "M", horizon=3)
    assert sorted(prob["prior"]) == pytest.approx(sorted([0.3, 0.3, 0.2, 0.2]))
    r = ex.solve(prob)
    # loss without lever: X=10 off 0; X=10 on 5d=50k; X=20 off 100k; X=20 on 150k -> 0.3*50k+0.2*100k+0.2*150k
    assert r["nothing"] == pytest.approx(65000)
    # with expedite (-10 d): only X=20,on stays 5 d late -> 14k + 0.2*50k
    assert r["act"] == pytest.approx(24000)
    assert r["value"] <= r["act"] + 1e-9 and r["hindsight"] <= r["value"] + 1e-9


def test_voi_one_step_matches_expectimax_when_available():
    """Cross-check for H1 after wE-voi merges: on single-question instances one-step lookahead is exact."""
    voi = pytest.importorskip("cpath.engine.voi")
    from cpath.schemas import ProjectState

    for kw in [(1, 1, None), (0, 2, None), (0, 2, {"cost_usd": 2000.0, "hold_days": 2})]:
        raw = _kickoff_project(*kw)
        st = ProjectState.model_validate({"project_id": "k", "name": "kickoff (synthetic)", "day0_date": "2026-12-07",
                                          **{k: v for k, v in raw.items() if k != "facts"}})
        ref = ex.solve(ex.problem_from_project(raw, "M", horizon=5))
        got = voi.rank_questions(st, "M", 10000.0)
        act = got["act"]
        if isinstance(act, dict):  # tolerate either a number or a record holding the value
            act = next(act[k] for k in ("value", "Q_act", "expected_cost", "cost_usd") if k in act)
        assert act == pytest.approx(ref["act"]), (kw, got)
