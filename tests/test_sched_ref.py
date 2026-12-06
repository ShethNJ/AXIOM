"""wOPT-D: the independent scheduling reference (gen/sched_ref.py) on hand-computed cases, and its three exact
formulations (grid search, SGS enumeration, literal brute force) against each other on random instances."""
import copy

import pytest

from gen import sched_ref as R


def T(tid, d, dem=None, **kw):
    return dict({"id": tid, "modes": [{"duration": d, "demands": dem or {}}]}, **kw)


def MT(tid, modes, **kw):
    return dict({"id": tid, "modes": [{"duration": d, "demands": dm} for d, dm in modes]}, **kw)


def P(tasks, precs=(), res=(), objective="makespan", horizon=None):
    return {"tasks": list(tasks), "precedences": [dict(q) for q in precs],
            "resources": [{"id": r, "capacity": c} for r, c in res], "objective": objective, "horizon": horizon}


def prec(b, a, lo=0, hi=None):
    return {"before": b, "after": a, "min_lag": lo, "max_lag": hi}


def opt(p):
    r = R.exhaustive(p)
    return r["objective"] if r["status"] == "optimal" else R.INFEASIBLE


TWO = P([T("a", 3, {"M": 1}), T("b", 2, {"M": 1})], [prec("a", "b")], [("M", 1)])


# ------------------------------------------------------------------------------------------------ verify
def test_verify_accepts_a_correct_schedule_and_recomputes_the_objective():
    ok, v, obj = R.verify(TWO, {"status": "feasible", "starts": {"a": 0, "b": 3}, "objective": 5})
    assert ok and v == [] and obj == 5
    ok, v, obj = R.verify(TWO, {"status": "feasible", "starts": {"a": 1, "b": 6}})  # idle is legal
    assert ok and obj == 8


@pytest.mark.parametrize("sol,needle", [
    ({"starts": {"a": 0, "b": 2}}, "min_lag"),                       # b starts before a finishes
    ({"starts": {"a": 0}}, "without a start"),                       # b missing
    ({"starts": {"a": 0, "b": 3, "c": 1}}, "unknown task"),          # extra task
    ({"starts": {"a": 0, "b": 3}, "modes": {"a": 1}}, "does not exist"),
    ({"starts": {"a": -1, "b": 3}}, "< 0"),
    ({"starts": {"a": 0, "b": 3}, "objective": 4}, "reported objective"),
    ({"starts": {"a": 0, "b": 3}, "bound": 6}, "bound 6 > objective 5"),
])
def test_verify_rejects(sol, needle):
    ok, v, _ = R.verify(TWO, dict({"status": "feasible"}, **sol))
    assert not ok and any(needle in x for x in v), v


def test_verify_capacity_uses_half_open_intervals_and_the_profile():
    q = P([T("a", 3, {"M": 1}), T("b", 2, {"M": 1})], res=[("M", 1)])
    assert R.verify(q, {"status": "feasible", "starts": {"a": 0, "b": 3}})[0]  # touching is fine
    ok, v, _ = R.verify(q, {"status": "feasible", "starts": {"a": 0, "b": 2}})
    assert not ok and "during [2, 3)" in v[0]
    # demand equal to capacity is fine, one more unit is not
    c = P([T("a", 2, {"R": 2}), T("b", 2, {"R": 1}), T("c", 2, {"R": 1})], res=[("R", 3)])
    assert not R.verify(c, {"status": "feasible", "starts": {"a": 0, "b": 0, "c": 0}})[0]
    assert R.verify(c, {"status": "feasible", "starts": {"a": 0, "b": 0, "c": 2}})[0]


def test_zero_duration_task_holds_nothing():
    z = P([T("z", 0, {"M": 5}), T("a", 2, {"M": 1})], res=[("M", 1)])
    assert R.verify(z, {"status": "feasible", "starts": {"z": 1, "a": 0}})[0]
    assert opt(z) == 2


def test_verify_release_deadline_maxlag_horizon():
    p = P([T("a", 2, release=3, deadline=6), T("b", 1)], [prec("a", "b", 0, 1)], horizon=7)
    assert R.verify(p, {"status": "feasible", "starts": {"a": 3, "b": 6}})[0]
    for starts, needle in [({"a": 2, "b": 5}, "release"), ({"a": 5, "b": 7}, "deadline"),
                           ({"a": 3, "b": 7}, "max_lag"), ({"a": 4, "b": 7}, "horizon")]:
        ok, v, _ = R.verify(p, {"status": "feasible", "starts": starts})
        assert not ok and any(needle in x for x in v), (starts, v)


def test_verify_against_a_known_optimum():
    good = {"status": "optimal", "starts": {"a": 0, "b": 3}, "bound": 5}
    assert R.verify(TWO, good, optimum=5)[0]
    late = {"status": "optimal", "starts": {"a": 1, "b": 4}}
    ok, v, _ = R.verify(TWO, late, optimum=5)
    assert not ok and "status optimal" in v[0]
    assert R.verify(TWO, dict(late, status="feasible", bound=5), optimum=5)[0]
    ok, v, _ = R.verify(TWO, {"status": "unknown", "bound": 6}, optimum=5)
    assert not ok and "bound 6 > exact optimum 5" in v[0]
    ok, v, _ = R.verify(TWO, {"status": "infeasible"}, optimum=5)
    assert not ok and "status infeasible" in v[0]
    assert R.verify(TWO, {"status": "infeasible"}, optimum=R.INFEASIBLE)[0]
    ok, v, _ = R.verify(TWO, good, optimum=R.INFEASIBLE)
    assert not ok


def test_objectives_recomputed():
    p = P([T("a", 2, due=1, weight=2), T("b", 3, due=10, weight=0), T("c", 1, weight=1)])
    s = {"a": 0, "b": 0, "c": 4}
    assert R.violations(dict(p, objective="makespan"), s)[1] == 5
    assert R.violations(dict(p, objective="max_lateness"), s)[1] == 1  # max(2-1, 3-10); c has no due
    assert R.violations(dict(p, objective="sum_finish"), s)[1] == 2 * 2 + 5  # b has weight 0
    assert R.violations(P([T("a", 2)], objective="max_lateness"), {"a": 0})[1] == 0  # no due dates -> 0


# ----------------------------------------------------------------------------------- exact, hand-computed
def test_single_machine_objectives():
    mach = [("M", 1)]
    assert opt(P([T("a", 2, {"M": 1}), T("b", 3, {"M": 1}), T("c", 1, {"M": 1})], res=mach)) == 6
    # weighted shortest processing time order: b (1/3), c (2/1), a (3/1): finishes 1, 3, 6 -> 3*1 + 1*3 + 1*6
    w = P([T("a", 3, {"M": 1}, weight=1), T("b", 1, {"M": 1}, weight=3), T("c", 2, {"M": 1}, weight=1)],
          res=mach, objective="sum_finish")
    assert opt(w) == 12
    # earliest due date: b (1), a (2), c (7): finishes 1, 3, 6 -> lateness 0, 1, -1
    e = P([T("a", 2, {"M": 1}, due=2), T("b", 1, {"M": 1}, due=1), T("c", 3, {"M": 1}, due=7)],
          res=mach, objective="max_lateness")
    assert opt(e) == 1
    # negative optimum: everything early
    assert opt(P([T("a", 1, due=5)], objective="max_lateness")) == -4


def test_max_lag_trap_where_earliest_start_greedy_fails():
    # a (N) must be followed IMMEDIATELY by b (M); c occupies M on [0, 2) if started greedily at 0.
    p = P([T("a", 1, {"N": 1}), T("b", 1, {"M": 1}), T("c", 2, {"M": 1})], [prec("a", "b", 0, 0)],
          [("M", 1), ("N", 1)])
    r = R.exhaustive(p)
    assert r["objective"] == 3 and r["starts"]["b"] == r["starts"]["a"] + 1
    assert R.sgs_exhaustive(p) is None  # the SGS lemma does not cover max lags


def test_mode_tradeoff_trap():
    # fast mode (2 days, 2 units) vs slow mode (3 days, 1 unit), capacity 2: both slow in parallel = 3,
    # both fast in series = 4, mixed = 5.
    modes = [(2, {"R": 2}), (3, {"R": 1})]
    p = P([MT("x", modes), MT("y", modes)], res=[("R", 2)])
    r = R.exhaustive(p)
    assert r["objective"] == 3 and r["modes"] == {"x": 1, "y": 1}
    assert R.sgs_exhaustive(p)["objective"] == 3


def test_infeasibility_proofs():
    assert opt(P([T("a", 3), T("b", 2, deadline=4)], [prec("a", "b")])) == R.INFEASIBLE
    assert opt(P([T("a", 1), T("b", 1)], [prec("a", "b"), prec("b", "a")])) == R.INFEASIBLE
    assert opt(P([T("a", 1, {"M": 2})], res=[("M", 1)])) == R.INFEASIBLE
    assert opt(P([T("a", 2, {"M": 1}), T("b", 2, {"M": 1})], res=[("M", 1)], horizon=3)) == R.INFEASIBLE
    assert opt(P([T("a", 2, {"M": 1}), T("b", 2, {"M": 1})], res=[("M", 1)], horizon=4)) == 4
    # negative max lag forces b to start while a runs; on one machine that is impossible
    nm = [T("a", 3, {"M": 1}), T("b", 1, {"M": 1})]
    assert opt(P(nm, [prec("a", "b", -3, -1)], [("M", 1)])) == R.INFEASIBLE
    assert opt(P(nm, [prec("a", "b", -3, -1)], [("M", 2)])) == 3
    assert opt(P([T("a", 2, release=4, deadline=5)])) == R.INFEASIBLE


def test_zero_duration_cycle_is_feasible():
    p = P([T("a", 0), T("b", 0), T("c", 2)], [prec("a", "b"), prec("b", "a"), prec("b", "c")])
    r = R.exhaustive(p)
    assert r["objective"] == 2 and r["starts"]["a"] == r["starts"]["b"]
    assert R.sgs_exhaustive(p) is None  # cyclic: outside the SGS lemma


def test_min_lag_needs_idle_time_and_releases():
    assert opt(P([T("a", 1), T("b", 1)], [prec("a", "b", 5)])) == 7
    assert opt(P([T("a", 2, release=3)])) == 5
    assert opt(P([])) == 0


def test_ref_horizon_formula():
    p = P([T("a", 2, release=3), MT("b", [(1, {}), (4, {})])], [prec("a", "b", 2, None), prec("b", "a", -5, -1)])
    assert R.ref_horizon(p) == 3 + (2 + 4) + 2 + 1
    assert R.ref_horizon(dict(p, horizon=5)) == 5


@pytest.mark.parametrize("bad,needle", [
    (P([T("a", 1), T("a", 2)]), "duplicate task"),
    (P([T("a", 1)], [prec("a", "zz")]), "unknown task"),
    (P([T("a", 1, {"M": -1})], res=[("M", 1)]), "negative demand"),
    (P([T("a", 1, {"Q": 1})]), "undeclared resource"),
    (P([T("a", 1)], objective="tardiness"), "objective"),
])
def test_outside_model_is_refused_not_guessed(bad, needle):
    assert any(needle in x for x in R.model_issues(bad))
    with pytest.raises(R.OutsideModel):
        R.exhaustive(bad)
    ok, v, _ = R.verify(bad, {"status": "feasible", "starts": {t["id"]: 0 for t in bad["tasks"]}})
    assert not ok and any("outside the model" in x for x in v)


def test_limit_is_reported_not_guessed():
    with pytest.raises(R.LimitExceeded):
        R.exhaustive(R.gen_rcpsp(5), limit=1)


# ---------------------------------------------------------------- three exact formulations agree
SEEDS = range(150)


@pytest.mark.parametrize("seed", SEEDS)
def test_grid_search_agrees_with_sgs_enumeration(seed):
    fam, p = R.gen_any(seed)
    g = R.exhaustive(p)
    s = R.sgs_exhaustive(p, limit=60_000) if len(p["tasks"]) <= 6 else None
    if s is None:
        pytest.skip(f"{fam}: SGS lemma not applicable or instance too large for list enumeration")
    assert (s["status"], s["objective"]) == (g["status"], g["objective"]), (fam, seed)
    if g["status"] == "optimal":
        assert R.verify(p, dict(g, status="optimal"), optimum=g["objective"])[0]
        assert R.verify(p, dict(s, status="optimal"), optimum=g["objective"])[0]


def _shrink(p, n):
    """First n tasks of p, with the precedences among them."""
    q = copy.deepcopy(p)
    q["tasks"] = q["tasks"][:n]
    keep = {t["id"] for t in q["tasks"]}
    q["precedences"] = [x for x in q["precedences"] if x["before"] in keep and x["after"] in keep]
    return q


@pytest.mark.parametrize("seed", range(80))
def test_grid_search_agrees_with_literal_brute_force(seed):
    fam, p = R.gen_any(seed)
    q = _shrink(p, 3)
    b = R.brute_force(q, max_candidates=120_000)
    if b is None:
        pytest.skip("candidate space too large")
    g = R.exhaustive(q)
    assert (b["status"], b["objective"]) == (g["status"], g["objective"]), (fam, seed, q)


@pytest.mark.parametrize("seed", range(40))
def test_compression_lemma_empirically(seed):
    """Brute force on a grid 3 units LONGER than the lemma's H finds nothing better (and no schedule when the
    lemma's grid has none)."""
    fam, p = R.gen_any(seed)
    q = _shrink(p, 3)
    b = R.brute_force(q, max_candidates=60_000, extra=3)
    if b is None:
        pytest.skip("candidate space too large")
    g = R.exhaustive(q)
    assert (b["status"], b["objective"]) == (g["status"], g["objective"]), (fam, seed, q)


def test_generators_are_deterministic_small_and_inside_the_model():
    fams = {}
    for seed in range(300):
        fam, p = R.gen_any(seed)
        assert p == R.gen_any(seed)[1]
        assert R.model_issues(p) == []
        assert 1 <= len(p["tasks"]) <= 7
        fams.setdefault(fam, []).append(p)
    assert set(fams) == set(R.GENERATORS)
    lag = fams["lags"]
    assert any(q.get("max_lag") is not None for p in lag for q in p["precedences"])
    assert any(q["min_lag"] < 0 for p in lag for q in p["precedences"])
    assert any("deadline" in t for p in lag for t in p["tasks"])
    assert any(m["duration"] == 0 for p in lag for t in p["tasks"] for m in t["modes"])
    assert any(len(t["modes"]) > 1 for p in fams["mrcpsp"] for t in p["tasks"])
    statuses = {R.exhaustive(p)["status"] for p in lag}
    assert statuses == {"optimal", "infeasible"}  # the lag family exercises both outcomes
