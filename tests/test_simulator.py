"""gen/simulator.py + multi-epoch gen/expectimax.py + exact P(on time) (gen/oracle.py H3).

Hand cases: KICKOFF v5 §5 example, reservation case, imperfect answer, scheduled-event (wait) case, and a case
where greedy one-step lookahead is strictly worse than expectimax (explained in its docstring).
"""
from __future__ import annotations

import copy
import json
import random
from pathlib import Path

import pytest

from gen import expectimax as ex
from gen import oracle as orc
from gen import simulator as sim

ROOT = Path(__file__).resolve().parent.parent
ALPHA = ROOT / "demo" / "project_alpha" / "project.json"


def one_latent(outcomes=(10, 20), probs=(0.6, 0.4), required=10, levers=(), questions=(), rate=10000.0,
               epochs=(0, 1, 2, 3, 4), events=(), extra_acts=(), precedences=()):
    """Single-activity project X (synthetic) wrapped as a simulator instance."""
    acts = [{"id": "X", "name": "X", "release_day": 0,
             "duration": {"nominal_days": outcomes[0], "outcomes": list(outcomes), "probs": list(probs),
                          "factors": []}}] + list(extra_acts)
    return {"project": {"today": epochs[0], "activities": acts, "precedences": list(precedences),
                        "milestones": [{"id": "M", "name": "M", "activity": acts[-1]["id"],
                                        "required_day": required}],
                        "levers": list(levers), "questions": list(questions), "facts": []},
            "milestone": "M", "epochs": list(epochs), "delay_cost_per_day": rate, "events": list(events)}


def lever(id="EXPEDITE", target="X", effect=10, cost=14000.0, valid_until=1, reservation=None, schedule=None,
          excludes=()):
    return {"id": id, "name": id, "kind": "shorten", "target": target, "effect_days": effect, "cost_usd": cost,
            "valid_until_day": valid_until, "cost_schedule": schedule, "reservation": reservation,
            "excludes": list(excludes)}


def question(id="ASK", latent="X", cost=1000.0, delay=1, reliability=None):
    return {"id": id, "latent": latent, "cost_usd": cost, "delay_days": delay, "owner_role": "vendor",
            "reliability": reliability}


def exact(inst, factory):
    return sim.evaluate_exact(inst, factory)


# --------------------------------------------------------------------------- hand cases


def test_kickoff_instance_answer_before_expiry():
    inst = one_latent(levers=[lever(valid_until=1)], questions=[question(delay=1)])
    v = ex.instance_value(inst)
    assert v["expectimax"] == pytest.approx(6600) and v["hindsight"] == pytest.approx(5600)
    assert exact(inst, ex.expectimax_policy) == pytest.approx(6600)
    assert exact(inst, sim.act_now) == pytest.approx(14000)
    assert exact(inst, sim.do_nothing) == pytest.approx(40000)
    assert exact(inst, sim.ChaseAll) == pytest.approx(6600)
    assert exact(inst, ex.GreedyOneStep) == pytest.approx(6600)


def test_kickoff_instance_expired_and_reservation():
    inst = one_latent(levers=[lever(valid_until=0)], questions=[question(delay=2)])
    assert ex.instance_value(inst)["expectimax"] == pytest.approx(14000)   # act now
    assert exact(inst, sim.ChaseAll) == pytest.approx(15000)  # asks ($1k) and buys now: answer comes too late
    held = one_latent(levers=[lever(valid_until=0, reservation={"cost_usd": 2000.0, "hold_days": 2})],
                      questions=[question(delay=2)])
    assert ex.instance_value(held)["expectimax"] == pytest.approx(8600)
    pol = ex.ExpectimaxPolicy(held)
    w = sim.sample_worlds(held, 1, seed=1)[0]
    r = sim.run_episode(held, pol, w)
    assert r["trace"][0] == {"day": 0, "buy": [], "reserve": ["EXPEDITE"], "ask": ["ASK"]}
    assert exact(held, ex.GreedyOneStep) == pytest.approx(8600)  # one step suffices with one question


def test_imperfect_answer():
    inst = one_latent(levers=[lever(valid_until=1)], questions=[question(reliability=[[0.85, 0.15], [0.15, 0.85]])])
    # outcomes (10, 20) are (not needed, needed): reliability rows are by TRUE outcome index
    by_hand = 1000 + (0.4 * 0.85 + 0.6 * 0.15) * 14000 + 0.4 * 0.15 * 100000
    assert by_hand == pytest.approx(13020)
    assert ex.instance_value(inst)["expectimax"] == pytest.approx(by_hand)
    assert exact(inst, ex.expectimax_policy) == pytest.approx(by_hand)


def test_scheduled_event_makes_waiting_optimal():
    # a free scheduled update on day 1 reveals X; the lever stays open until day 2: wait, then buy only if needed
    inst = one_latent(levers=[lever(valid_until=2)], questions=[question(delay=1)], epochs=(0, 1, 2),
                      events=[{"id": "E-SHIP-NOTICE", "day": 1, "latent": "X", "reliability": None}])
    assert ex.instance_value(inst)["expectimax"] == pytest.approx(0.4 * 14000)
    pol = ex.ExpectimaxPolicy(inst)
    first = pol(sim._observation(0, 0, [0, 1, 2], set(), {}, {}, {}, {}, {}, sim.levers_of(inst),
                                 sim.questions_of(inst)))
    assert first == {"buy": [], "reserve": [], "ask": []}


def greedy_trap():
    """Greedy one-step is strictly suboptimal here.

    X is slow (20 d, 10 days late, $100k) or fast with probability 0.5 each; the expedite lever costs $30k and is
    open until day 2. Two independent sources (e.g. a vendor email and a site contact) each report X with
    reliability 0.65, cost $500 and answer the next day. Without information: act = $30k (< 0.5 x $100k).
    A single answer cannot flip the decision: after "fast" P(slow) = 0.35 and 0.35 x $100k = $35k > $30k, so a
    one-step lookahead values every question at -$500 and commits now ($30,000). Two concordant "fast" answers
    give P(slow) = 0.1225 / 0.545 = 0.2248, i.e. $22.5k < $30k, so the second answer flips the decision when
    the first one says "fast". Expectimax asks one source, asks the second only after a "fast" answer, and
    decides on day 2: $500 + 0.5 x $30,000 + 0.5 x ($500 + 0.545 x $22,477 + 0.455 x $30,000) = $28,700.
    The information is complementary (non-myopic): its value is invisible one question at a time.
    """
    R = [[0.65, 0.35], [0.35, 0.65]]
    return one_latent(probs=(0.5, 0.5), levers=[lever(cost=30000.0, valid_until=2)], epochs=(0, 1, 2),
                      questions=[question("Q-EMAIL", cost=500.0, reliability=R),
                                 question("Q-SITE", cost=500.0, reliability=R)])


def test_greedy_one_step_is_suboptimal_on_complementary_questions():
    inst = greedy_trap()
    v = ex.instance_value(inst)["expectimax"]
    assert v == pytest.approx(28700, abs=1)
    assert exact(inst, ex.expectimax_policy) == pytest.approx(v)
    greedy = exact(inst, ex.GreedyOneStep)
    assert greedy == pytest.approx(30000)
    assert greedy - v == pytest.approx(1300, abs=1)
    # asking both at once is better than greedy but worse than sequential asking
    assert exact(inst, sim.ChaseAll) == pytest.approx(1000 + 0.06125 * 100000 + (1 - 0.2725) * 30000)  # 28,950


# --------------------------------------------------------------------------- observation never leaks hidden state


def test_observation_has_no_hidden_state():
    noisy = [[0.8, 0.2], [0.3, 0.7]]
    inst = one_latent(levers=[lever(valid_until=3)], questions=[question("Q1", reliability=noisy),
                                                                question("Q2", delay=2, reliability=noisy)],
                      events=[{"id": "E1", "day": 2, "latent": "X", "reliability": [[0.9, 0.1], [0.2, 0.8]]}])
    seen = []

    def spy(obs):
        seen.append(copy.deepcopy(obs))
        return {"ask": ["Q1", "Q2"]} if obs["epoch"] == 0 else {}

    w_fast = {"outcome": {"X": 0}, "factors": {}, "durations": {"X": 10}, "signals": {"Q1": 1, "Q2": 0, "E1": 1}}
    w_slow = {"outcome": {"X": 1}, "factors": {}, "durations": {"X": 20}, "signals": {"Q1": 1, "Q2": 0, "E1": 1}}
    r1 = sim.run_episode(inst, spy, w_fast)
    trace_fast = seen[:]
    seen.clear()
    r2 = sim.run_episode(inst, spy, w_slow)
    assert trace_fast == seen  # identical observations although the hidden state differs
    assert r1["finish"] != r2["finish"]
    for obs in trace_fast:
        assert set(obs) == sim.OBS_KEYS
        text = json.dumps(obs)
        for hidden in ("durations", "outcome", "factors", "signals", "world"):
            assert hidden not in text
    # answers appear only when due: Q1 (delay 1) on day 1, Q2 (delay 2) on day 2, E1 on day 2
    assert trace_fast[1]["answers"] == {"Q1": 1} and trace_fast[1]["events"] == {}
    assert trace_fast[2]["answers"] == {"Q1": 1, "Q2": 0} and trace_fast[2]["events"] == {"E1": 1}
    view = sim.public_view(inst, trace_fast[2])
    assert "signals" not in json.dumps(view) and "durations\": {\"X\": 20" not in json.dumps(view)


def test_illegal_actions():
    inst = one_latent(levers=[lever(valid_until=0)], questions=[question()])
    with pytest.raises(ValueError):
        sim.run_episode(inst, lambda o: {"buy": ["EXPEDITE"]} if o["epoch"] == 2 else {},
                        sim.sample_worlds(inst, 1, 0)[0])
    r = sim.run_episode(inst, lambda o: {"ask": ["ASK"]}, sim.sample_worlds(inst, 1, 0)[0], on_illegal="drop")
    assert r["illegal_actions"] == 4 and r["questions"] == 1000  # asked once; re-asking is illegal


# --------------------------------------------------------------------------- seeds, worlds, generators


def test_same_seed_same_worlds_paired():
    inst = greedy_trap()
    a = sim.sample_worlds(inst, 50, seed=3)
    b = sim.sample_worlds(inst, 50, seed=3)
    assert a == b and a != sim.sample_worlds(inst, 50, seed=4)
    r1 = sim.simulate(inst, sim.ChaseAll, a)
    r2 = sim.simulate(inst, sim.ChaseAll, b)
    assert r1["mean"] == r2["mean"]
    # paired: the answer a source gives in a world does not depend on the policy or on when it is asked
    early = sim.run_episode(inst, lambda o: {"ask": ["Q-EMAIL"]} if o["epoch"] == 0 else {}, a[0])
    late = sim.run_episode(inst, lambda o: {"ask": ["Q-EMAIL"]} if o["epoch"] == 1 else {}, a[0])
    assert early["finish"] == late["finish"]


def test_sampled_mean_matches_exact():
    inst = one_latent(levers=[lever(valid_until=1)], questions=[question(reliability=[[0.85, 0.15], [0.15, 0.85]])])
    worlds = sim.sample_worlds(inst, 4000, seed=11)
    r = sim.simulate(inst, ex.expectimax_policy, worlds)
    assert abs(r["mean"] - 13020) < 4 * r["se"]


def test_world_generators():
    p = orc.load(ALPHA)
    inst = {"project": p, "milestone": "ENERGIZE-H2", "epochs": [0, 2, 4]}
    mis = sim.misspecified_prior(inst, "pessimistic", 1.0)
    assert mis["probs"]["UPS-SHIP"][2] > 0.3  # more mass on the 30-day outcome than the agent's 0.3
    cor = sim.shifted_correlation(inst, rho=0.6)

    def marg(model, act):
        m = {}
        for pr, k, _, _ in orc.scenarios(p, model):
            m[k[act]] = m.get(k[act], 0) + pr
        return [m[i] for i in sorted(m)]

    for a in ("SWGR-FAB", "UPS-SHIP", "XFMR-FAB"):
        assert marg(cor, a) == pytest.approx(marg(None, a))  # same marginals, different dependence

    def p_both_slow(model):
        return sum(pr for pr, k, _, _ in orc.scenarios(p, model) if k["SWGR-FAB"] == 1 and k["XFMR-FAB"] == 1)

    assert p_both_slow(None) == pytest.approx(0.25 * 0.25)
    assert p_both_slow(cor) == pytest.approx(0.4 * 0.0625 + 0.6 * 0.25)  # comonotone mixture
    ws = sim.sample_worlds(inst, 6000, seed=5, true_model=mis)
    freq = sum(w["outcome"]["UPS-SHIP"] == 2 for w in ws) / len(ws)
    assert abs(freq - mis["probs"]["UPS-SHIP"][2]) < 0.03
    assert sim.delay_cost(inst) == 20000.0


# --------------------------------------------------------------------------- random small instances


def random_instance(rng: random.Random) -> dict:
    return sim.random_small_instance(rng)


def test_random_instances_expectimax_is_optimal_and_consistent():
    """40 seeded random instances: the expectimax value equals the simulator's exact evaluation of the
    expectimax policy (same timing model), is <= every baseline and greedy one-step, and >= hindsight."""
    rng = random.Random(2026)
    gaps = []
    for _ in range(40):
        inst = random_instance(rng)
        v = ex.instance_value(inst)
        assert exact(inst, ex.expectimax_policy) == pytest.approx(v["expectimax"], abs=1e-6)
        assert v["hindsight"] <= v["expectimax"] + 1e-6
        for name, fac in list(sim.BASELINES.items()) + [("greedy", ex.GreedyOneStep)]:
            assert exact(inst, fac) >= v["expectimax"] - 1e-6, name
        gaps.append(exact(inst, ex.GreedyOneStep) - v["expectimax"])
    assert min(gaps) >= -1e-6


def test_limits_enforced():
    inst = one_latent(levers=[lever(id=f"L{i}") for i in range(5)])
    with pytest.raises(ValueError):
        ex.ExpectimaxPolicy(inst)


# --------------------------------------------------------------------------- H3: exact P(on time)


def test_exact_p_on_time_alpha_matches_bruteforce():
    p = orc.load(ALPHA)
    net = orc.FastNet(p)
    total, on_time, scen = 0.0, 0.0, list(orc.scenarios(p))
    assert len(scen) == 192 and sum(s[0] for s in scen) == pytest.approx(1)
    for pr, _, _, d in scen[::7]:  # brute-force path enumeration on a subset of scenarios
        q = copy.deepcopy(p)
        for a in q["activities"]:
            if a["id"] in d:
                a["duration"]["nominal_days"] = d[a["id"]]
        assert orc.milestone_finish(q, "ENERGIZE-H2") == net.finishes(d)["ENERGIZE-H2"]
    r = orc.p_on_time_exact(p, "ENERGIZE-H2")
    assert r["p_on_time"] == 0.0 and r["p50"] >= 102
    best = orc.p_on_time_exact(p, "ENERGIZE-H2", ["L-CS-FAST", "L-SD-FAST", "L-SWGR-CREW"])
    assert 0 < best["p_on_time"] < 1
    assert sum(best["pmf"].values()) == pytest.approx(1)


def test_exact_p_on_time_matches_production_sampler():
    stoch = pytest.importorskip("cpath.engine.stochastic")
    from cpath.schemas import ProjectState

    p = orc.load(ALPHA)
    st = ProjectState.model_validate(p)
    for levers in ([], ["L-CS-FAST", "L-SD-FAST", "L-SWGR-CREW"], ["L-SWGR-AIR", "L-SWGR-OT"]):
        ex_ = orc.p_on_time_exact(p, "ENERGIZE-H2", levers)
        n = 20000
        f = stoch.sample(st, n, seed=1, lever_ids=tuple(levers)).finish["ENERGIZE-H2"]
        for day, prob in ex_["pmf"].items():
            se = (prob * (1 - prob) / n) ** 0.5
            assert abs(float((f == day).mean()) - prob) < 5 * se + 1e-9, (levers, day)
        assert set(int(x) for x in set(f.tolist())) <= set(ex_["pmf"])


# --------------------------------------------------------------------------- production one-step agent via adapter


def _voi_decide(view):
    voi = pytest.importorskip("cpath.engine.voi")
    from cpath.schemas import ProjectState

    st = ProjectState.model_validate({"project_id": "sim", "name": "sim (synthetic)", "day0_date": "2026-12-07",
                                      **view["project"]})
    d = voi.rank_questions(st, view["milestone"], view["delay_cost_per_day"])["decision"]
    return {"buy": list(d.get("lever_ids_now") or []), "reserve": list(d.get("reserve") or []),
            "ask": [d["question_id"]] if d.get("question_id") else []}


def test_voi_regression_latent_without_question():
    """Regression for finding F3 (fixed in voi wave 2, commit 225af96): production used to ignore the outcome
    distribution of a latent no question asks about (reported nothing = $0 here)."""
    voi = pytest.importorskip("cpath.engine.voi")
    from cpath.schemas import ProjectState

    inst = one_latent(levers=[lever(valid_until=1)], questions=[])
    st = ProjectState.model_validate({"project_id": "min", "name": "min (synthetic)", "day0_date": "2026-12-07",
                                      **inst["project"]})
    r = voi.rank_questions(st, "M", 10000.0)
    assert ex.solve(ex.from_instance(inst))["act"] == pytest.approx(14000)
    assert r["act"]["nothing"] == pytest.approx(40000) and r["act"]["value"] == pytest.approx(14000)


def reserve_and_wait_case(with_question: bool):
    """Lever expires on day 0 but a $500 hold keeps it 3 days; a free scheduled update reveals X on day 2.
    Optimal: reserve, wait for the update, buy only if needed = $500 + 0.4 x $14,000 = $6,100."""
    return one_latent(levers=[lever(valid_until=0, reservation={"cost_usd": 500.0, "hold_days": 3})],
                      questions=[question(delay=2)] if with_question else [], epochs=(0, 1, 2, 3),
                      events=[{"id": "E-UPDATE", "day": 2, "latent": "X", "reliability": None}])


def test_production_voi_closed_loop_hand_cases():
    """Production one-step agent (current voi) in closed loop through gen.simulator.view_policy: exact expected
    cost equals expectimax on the KICKOFF, reservation, imperfect-answer and scheduled-event cases."""
    pytest.importorskip("cpath.engine.voi")
    cases = [
        (one_latent(levers=[lever(valid_until=1)], questions=[question(delay=1)]), 6600),
        (one_latent(levers=[lever(valid_until=0, reservation={"cost_usd": 2000.0, "hold_days": 2})],
                    questions=[question(delay=2)]), 8600),
        (one_latent(levers=[lever(valid_until=1)], questions=[question(reliability=[[0.85, 0.15], [0.15, 0.85]])]),
         13020),
        (one_latent(levers=[lever(valid_until=2)], questions=[question(delay=1)], epochs=(0, 1, 2),
                    events=[{"id": "E", "day": 1, "latent": "X", "reliability": None}]), 5600),
    ]
    for inst, want in cases:
        assert ex.instance_value(inst)["expectimax"] == pytest.approx(want)
        assert exact(inst, sim.view_policy(_voi_decide)) == pytest.approx(want)


TRAP_FINDING = ("FINDING F4 (inherent to one-step lookahead, by design): on complementary questions "
                "(greedy_trap: two 65 %-reliable $500 sources, $30k lever, $100k miss, P = 0.5) production pays "
                "$30,000 in closed loop (= the independent GreedyOneStep reference) vs expectimax $28,700. "
                "A two-step decision rule (E2 pairs) would be needed to close it.")
WAIT_FINDING = ("FINDING F5 (minor): production Q_wait has no 'reserve and wait for a free scheduled update' "
                "option. Minimal case (reserve_and_wait_case): X 10/20 d p 0.6/0.4, $10k/day, expedite -10 d "
                "$14k open only on day 0, $500 hold for 3 days, free update on day 2: production $14,000 (act now; "
                "$7,100 = reserve+ask when a $1k question exists) vs expectimax $6,100.")


def test_production_voi_equals_one_step_reference_on_trap():
    pytest.importorskip("cpath.engine.voi")
    assert exact(greedy_trap(), sim.view_policy(_voi_decide)) == pytest.approx(30000)
    assert exact(greedy_trap(), ex.GreedyOneStep) == pytest.approx(30000)


@pytest.mark.xfail(strict=True, reason=TRAP_FINDING)
def test_production_voi_closed_loop_trap_is_optimal():
    pytest.importorskip("cpath.engine.voi")
    assert exact(greedy_trap(), sim.view_policy(_voi_decide)) == pytest.approx(28700, abs=1)


@pytest.mark.xfail(strict=True, reason=WAIT_FINDING)
def test_production_voi_reserve_and_wait():
    pytest.importorskip("cpath.engine.voi")
    for with_q in (False, True):
        inst = reserve_and_wait_case(with_q)
        assert ex.instance_value(inst)["expectimax"] == pytest.approx(6100)
        assert exact(inst, sim.view_policy(_voi_decide)) == pytest.approx(6100)


def test_production_voi_random_daily_instances():
    """60 seeded random small instances with a decision every day (production does not know a sparser decision
    calendar): production never takes an illegal action, never beats expectimax, and is never worse than the
    independent one-step reference GreedyOneStep. (Observed at 225af96: equal to expectimax on 58/60.)"""
    pytest.importorskip("cpath.engine.voi")
    rng = random.Random(2026)
    equal = 0
    for _ in range(60):
        inst = sim.random_small_instance(rng)
        inst["epochs"] = list(range(inst["epochs"][0], inst["epochs"][-1] + 1))
        v = exact(inst, sim.view_policy(_voi_decide))
        e = ex.instance_value(inst)["expectimax"]
        assert v >= e - 1e-6
        assert v <= exact(inst, ex.GreedyOneStep) + 1e-6
        equal += abs(v - e) < 1e-6
    assert equal >= 55


def test_public_view_satisfies_interfaces():
    """After any sequence of legal actions the agent's view is a valid INTERFACES project: nominal is one of the
    outcomes, probabilities sum to 1, no bought, expired or excluded lever remains, asked questions are gone,
    pending answers appear as scheduled_update facts."""
    rng = random.Random(77)
    for _ in range(60):
        inst = sim.random_small_instance(rng)
        lv = sim.levers_of(inst)
        for w in sim.sample_worlds(inst, 3, seed=rng.randint(0, 10 ** 6)):
            views = []

            def pol(obs):
                views.append(sim.public_view(inst, obs))
                acts = list(sim.legal_actions(lv, sim.questions_of(inst), obs["day"], frozenset(obs["bought"]),
                                              obs["reserved"], obs["asked"]))
                B, R, Q = rng.choice(acts)
                return {"buy": B, "reserve": R, "ask": Q}

            sim.run_episode(inst, pol, w)
            for v in views:
                obs, proj = v["observation"], v["project"]
                for a in proj["activities"]:
                    d = a["duration"]
                    if d.get("outcomes"):
                        assert d["nominal_days"] in d["outcomes"]
                        assert len(d["probs"]) == len(d["outcomes"]) and sum(d["probs"]) == pytest.approx(1)
                        assert d["outcomes"] == sorted(set(d["outcomes"])) and min(d["outcomes"]) >= 0
                ids = {x["id"] for x in proj["levers"]}
                assert not ids & set(obs["bought"])
                assert all(sim.compatible(lv, {i} | set(obs["bought"])) for i in ids)
                for x in proj["levers"]:
                    assert sim.lever_open(x, obs["day"])
                assert not {q["id"] for q in proj["questions"]} & set(obs["asked"])
                ups = {f["value"]["name"] for f in proj.get("facts", [])
                       if f["value"].get("kind") == "scheduled_update"}
                assert {f"SIM-PENDING-{q}" for q in obs["pending"]} <= ups
                try:
                    from cpath.schemas import ProjectState
                except ImportError:
                    continue
                ProjectState.model_validate({"project_id": "v", "name": "v", "day0_date": "2026-12-07", **proj})


def test_case_tags_cover_the_c5_mix():
    k = {"act-now": one_latent(levers=[lever(valid_until=0)], questions=[question(delay=2)]),
         "ask": one_latent(levers=[lever(valid_until=1)], questions=[question(delay=1)]),
         "reserve+ask": one_latent(levers=[lever(valid_until=0, reservation={"cost_usd": 2000.0, "hold_days": 2})],
                                   questions=[question(delay=2)]),
         "wait": one_latent(levers=[lever(valid_until=2)], questions=[question(delay=1)], epochs=(0, 1, 2),
                            events=[{"id": "E", "day": 1, "latent": "X", "reliability": None}]),
         "no-intervention": one_latent(required=20, levers=[lever(valid_until=1)], questions=[question()])}
    for kind, inst in k.items():
        assert ex.case_tags(inst)["first_action_kind"] == kind
    t = ex.case_tags(greedy_trap())
    assert t["greedy_gap"] == pytest.approx(1300, abs=1) and t["evpi"] > 0


def test_expectimax_at_the_size_limit():
    """6 epochs, 3 questions (3-way noisy answers), 4 levers (reservation, price schedule), 3 outcomes."""
    R3 = [[.8, .1, .1], [.1, .8, .1], [.1, .1, .8]]
    acts = [{"id": "U0", "name": "U0", "release_day": 0,
             "duration": {"nominal_days": 5, "outcomes": [5, 9, 14], "probs": [.5, .3, .2]}},
            {"id": "U1", "name": "U1", "release_day": 0,
             "duration": {"nominal_days": 6, "outcomes": [6, 10, 13], "probs": [.4, .4, .2]}},
            {"id": "END", "name": "END", "release_day": None, "duration": {"nominal_days": 2}}]
    inst = {"project": {"today": 0, "activities": acts,
                        "precedences": [{"before": "U0", "after": "END"}, {"before": "U1", "after": "END"}],
                        "milestones": [{"id": "M", "name": "M", "activity": "END", "required_day": 10}],
                        "levers": [lever("L0", "U0", 4, 6000.0, 2, {"cost_usd": 500.0, "hold_days": 4}),
                                   lever("L1", "U1", 4, 5000.0, 3),
                                   lever("L2", "U0", 8, 15000.0, None, schedule=[[3, 20000.0]]),
                                   lever("L3", "END", 2, 9000.0, 4)],
                        "questions": [question("Q0", "U0", 400.0, 1, R3), question("Q1", "U1", 300.0, 2, R3),
                                      question("Q2", "U0", 1500.0, 1, None)], "facts": []},
            "milestone": "M", "epochs": [0, 1, 2, 3, 4, 5], "delay_cost_per_day": 4000.0, "events": []}
    pol = ex.ExpectimaxPolicy(inst)
    v = pol.value()
    assert exact(inst, lambda i: pol) == pytest.approx(v, abs=1e-6)
    for fac in sim.BASELINES.values():
        assert exact(inst, fac) >= v - 1e-6


def test_misspecified_world_evaluation():
    """The agent plans with P(needed) = 0.4; the true world is pessimistic. Policies are evaluated exactly under
    the TRUE model; the hindsight bound is computed under the true model and reported separately."""
    import math

    inst = one_latent(levers=[lever(valid_until=1)], questions=[question(delay=1)])
    true = sim.misspecified_prior(inst, "pessimistic", 1.0)
    p_needed = 0.4 * math.e / (0.6 + 0.4 * math.e)
    assert true["probs"]["X"][1] == pytest.approx(p_needed)
    assert sim.evaluate_exact(inst, ex.expectimax_policy, true) == pytest.approx(1000 + p_needed * 14000)
    assert sim.evaluate_exact(inst, sim.do_nothing, true) == pytest.approx(p_needed * 100000)
    assert ex.hindsight_value(ex.from_instance(inst, model=true)) == pytest.approx(p_needed * 14000)
    ws = sim.sample_worlds(inst, 3000, seed=8, true_model=true)
    r = sim.simulate(inst, ex.expectimax_policy, ws)
    assert abs(r["mean"] - (1000 + p_needed * 14000)) < 4 * r["se"]
