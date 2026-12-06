"""E4: C5 policies in the closed-loop simulator, exact expected cost, regret against gen.expectimax."""
from __future__ import annotations

import random

import pytest

from cpath.engine import policies
from gen import expectimax as ex
from gen import simulator as sim


def _exact(inst, decide):
    return sim.evaluate_exact(inst, sim.view_policy(decide))


def _one_latent(probs=(0.5, 0.5), levers=(), questions=(), epochs=(0, 1, 2), events=()):
    acts = [{"id": "X", "name": "X", "release_day": 0,
             "duration": {"nominal_days": 10, "outcomes": [10, 20], "probs": list(probs), "factors": []}}]
    return {"project": {"today": epochs[0], "activities": acts, "precedences": [],
                        "milestones": [{"id": "M", "name": "M", "activity": "X", "required_day": 10}],
                        "levers": list(levers), "questions": list(questions), "facts": []},
            "milestone": "M", "epochs": list(epochs), "delay_cost_per_day": 10000.0, "events": list(events)}


def _lever(cost, valid_until, reservation=None):
    return {"id": "EXP", "name": "EXP", "kind": "shorten", "target": "X", "effect_days": 10, "cost_usd": cost,
            "valid_until_day": valid_until, "cost_schedule": None, "reservation": reservation, "excludes": []}


def _q(id, cost, delay=1, R=None):
    return {"id": id, "latent": "X", "cost_usd": cost, "delay_days": delay, "owner_role": "v", "reliability": R}


def test_greedy_trap_two_step_closes_the_gap():
    R = [[0.65, 0.35], [0.35, 0.65]]
    inst = _one_latent(levers=[_lever(30000.0, 2)], questions=[_q("Q-EMAIL", 500.0, R=R), _q("Q-SITE", 500.0, R=R)])
    assert ex.instance_value(inst)["expectimax"] == pytest.approx(28700)
    assert _exact(inst, policies.greedy_net_voi) == pytest.approx(30000)
    assert _exact(inst, policies.ours) == pytest.approx(28700)
    assert _exact(inst, policies.two_step) == pytest.approx(28700)
    assert _exact(inst, policies.chase_all) >= 28700 - 1e-6


def test_reserve_and_wait_policy():
    inst = _one_latent(probs=(0.6, 0.4), levers=[_lever(14000.0, 0, {"cost_usd": 500.0, "hold_days": 3})],
                       epochs=(0, 1, 2, 3), events=[{"id": "E", "day": 2, "latent": "X", "reliability": None}])
    assert ex.instance_value(inst)["expectimax"] == pytest.approx(6100)
    assert _exact(inst, policies.ours) == pytest.approx(6100)
    assert _exact(inst, policies.greedy_net_voi) == pytest.approx(6100)  # reserve+wait is one-step


def test_mean_regret_per_policy_against_expectimax():
    """Seeded small instances with a decision every day: no policy beats expectimax; ours has the lowest mean
    regret, and is never worse than the one-step greedy policy on average."""
    rng = random.Random(4242)
    values = {k: [] for k in policies.POLICIES}
    optimal = []
    for _ in range(30):
        inst = sim.random_small_instance(rng)
        inst["epochs"] = list(range(inst["epochs"][0], inst["epochs"][-1] + 1))
        optimal.append(ex.instance_value(inst)["expectimax"])
        for name, decide in policies.POLICIES.items():
            values[name].append(_exact(inst, decide))
    s = policies.summarize_regret(values, optimal)
    for name, row in s.items():
        assert row["max_regret"] >= -1e-6, name  # nobody beats the optimum
    best = min(row["mean_regret"] for row in s.values())
    assert s["ours"]["mean_regret"] <= best + 1e-6, s
    assert s["ours"]["mean_regret"] <= s["greedy-net-voi"]["mean_regret"] + 1e-6
    assert s["ours"]["n_optimal"] == 30 and abs(s["ours"]["mean_regret"]) < 1e-6, s  # optimal on every one
