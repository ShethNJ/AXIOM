"""cpath.engine.scheduler CP-SAT path (OPT wave, worker B): used only where the exhaustive enumeration refuses
(scale, modes, max lags); small cases stay bit-identical; every result is checked by the independent
sequence checker (cpath.engine.checker.verify_sequence) and the production check."""
from __future__ import annotations

import itertools
import random

import pytest

pytest.importorskip("ortools")

from cpath import registry  # noqa: E402
from cpath.engine import scheduler  # noqa: E402
from cpath.engine.checker import verify_sequence  # noqa: E402
from cpath.engine.opt import construction as C  # noqa: E402
from cpath.engine.opt import dispatch as D  # noqa: E402
from cpath.project import load_project  # noqa: E402
from cpath.schemas import (Activity, Duration, JobProgram, Milestone, Mode, Precedence, ProjectState,  # noqa: E402
                           ResourceCapacity, Window)
from cpath.specialists.common import with_logistics  # noqa: E402

KW = dict(budget_s=10.0, workers=2)
CRANE = [ResourceCapacity(resource="crane", capacity=1), ResourceCapacity(resource="crew", capacity=2)]


def _site(n=14, seed=5, windows=False, outcomes=True) -> ProjectState:
    """A synthetic site: n activities on one crane and/or a crew of two, a few precedences and milestones."""
    rng = random.Random(seed)
    acts = []
    for i in range(n):
        d = rng.randint(1, 6)
        dur = Duration(nominal_days=d, **({"outcomes": [d, d + 2], "probs": [0.7, 0.3]} if outcomes and i % 3 == 0
                                          else {}))
        res = {"crane": 1} if i % 2 == 0 else {"crew": rng.randint(1, 2)}
        if i % 5 == 0:
            res["crew"] = 1
        acts.append(Activity(id=f"A{i:02d}", name=f"activity {i}", duration=dur, release_day=rng.randint(0, 6),
                             resources=res, windows=(list(range(0, 80, 3)) if windows and i % 4 == 1 else [])))
    precs = [Precedence(before=f"A{i:02d}", after=f"A{i + 3:02d}", lag_days=rng.randint(0, 1)) for i in range(0, n - 3, 2)]
    ms = [Milestone(id=f"M{k}", name=f"M{k}", activity=f"A{i:02d}", required_day=req)
          for k, (i, req) in enumerate([(n - 1, 30), (n - 2, 25), (5, 12)])]
    return ProjectState(project_id="site", name="site (synthetic)", day0_date="2026-12-07", activities=acts,
                        precedences=precs, milestones=ms)


def _key(seq, state, latest=None):
    over = sum(max(0, seq["schedule"][a][0] - d) for a, d in (latest or {}).items())
    req = {m.id: m.required_day for m in state.milestones}
    return over, max([seq["finish"][m] - req[m] for m in seq["finish"]] + [-10**9]), sum(seq["finish"].values())


# --------------------------------------------------------------------------- scale: >= 12 contending


@pytest.mark.parametrize("windows", [False, True])
def test_twelve_plus_contending_solved_by_cpsat_and_checked(windows):
    st = _site(windows=windows)
    seq = scheduler.sequence(st, CRANE, seed=1, reliability_samples=200, **KW)
    assert len(seq["contending"]) >= 12 and seq["via"] == "cpsat" and "> 8" in seq["trigger"]
    assert seq["status"] == "ok" and seq["solver"].startswith("cpsat-rcpsp/") and seq["checked"]
    assert seq["solver_status"] in ("optimal", "feasible")
    assert "exact over" not in seq["optimality_scope"] and seq["solver"] in seq["optimality_scope"]
    if seq["solver_status"] == "optimal":
        assert seq["bound"] == seq["objective"] and "proved optimal" in seq["optimality_scope"]
    else:
        assert "NOT proved optimal" in seq["optimality_scope"] and seq["bound"] <= seq["objective"]
    v = verify_sequence(st, seq)
    assert v.passed, v.detail
    # the crane is capacity 1: the arcs order every pair of crane activities
    crane = [a.id for a in st.activities if a.resources.get("crane")]
    order = {tuple(x) for x in seq["arcs"]} | {(p.before, p.after) for p in st.precedences}
    for i, j in itertools.combinations(crane, 2):
        assert (i, j) in order or (j, i) in order or _reach(order, i, j) or _reach(order, j, i)
    if windows:
        assert seq["reliability"] is None  # the sampler does not snap to booking windows
        for a in st.activities:
            if a.windows:
                assert seq["schedule"][a.id][0] in a.windows
    else:
        assert set(seq["reliability"]) == {"M0", "M1", "M2"} and "lower bound" in seq["reliability_note"]
    # tampering is caught by the independent checker: two crane activities on the same days
    a, b = crane[0], crane[1]
    sa = seq["schedule"][a][0]
    bad = dict(seq, schedule={**seq["schedule"], b: [sa, sa + seq["durations"][b]]})
    assert not verify_sequence(st, bad).passed


def _reach(edges, a, b):
    succ: dict = {}
    for i, j in edges:
        succ.setdefault(i, set()).add(j)
    seen, stack = set(), [a]
    while stack:
        for y in succ.get(stack.pop(), ()):
            if y == b:
                return True
            if y not in seen:
                seen.add(y)
                stack.append(y)
    return False


def test_cpsat_never_worse_than_the_enumeration_on_small_cases():
    """Force the CP-SAT path (max_contending=0) on cases the enumeration solves: CP-SAT optimises over all start
    days, so its lexicographic key can only be <= the enumeration's (which ranks priority orders)."""
    for seed in range(6):
        st = _site(n=6, seed=seed, windows=seed % 2 == 1)
        latest = {"A01": 3} if seed % 3 == 0 else None
        ex = scheduler.sequence(st, CRANE, scenario="nominal", latest_start=latest, optimiser=None)
        cp = scheduler.sequence(st, CRANE, scenario="nominal", latest_start=latest, max_contending=0, **KW)
        assert ex["status"] == cp["status"] == "ok", (ex.get("reason"), cp.get("reason"))
        assert cp["solver_status"] == "optimal"
        assert verify_sequence(st, cp).passed and verify_sequence(st, ex).passed
        assert _key(cp, st, latest) <= _key(ex, st, latest)


def test_small_cases_bit_identical():
    from tests.test_optimize import _crane

    st, seq = _crane()
    for kw in ({}, {"scenario": "nominal"}, {"latest_start": {"W": 0}}):
        assert scheduler.sequence(st, [ResourceCapacity(resource="crane", capacity=1)], seed=1, **kw) == \
            scheduler.sequence(st, [ResourceCapacity(resource="crane", capacity=1)], seed=1, optimiser=None, **kw)
    small = _site(n=7)
    assert scheduler.sequence(small, CRANE, seed=0) == scheduler.sequence(small, CRANE, seed=0, optimiser=None)
    assert "via" not in scheduler.sequence(small, CRANE, seed=0)


# --------------------------------------------------------------------------- modes, max lags, windows


def _with_modes():
    st = _site(n=6, outcomes=False)
    a = next(x for x in st.activities if x.id == "A05")  # on M2 (required day 12)
    a.duration = Duration(nominal_days=9)
    a.modes = [Mode(id="fast", duration=Duration(nominal_days=3), cost_usd=4000.0)]
    return st


def test_modes_routed_to_cpsat_with_cost_and_human_choice():
    st = _with_modes()
    assert scheduler.sequence(st, CRANE, optimiser=None)["status"] == "unsupported"
    seq = scheduler.sequence(st, CRANE, scenario="nominal", **KW)
    assert seq["status"] == "ok" and seq["via"] == "cpsat" and "alternative modes" in seq["trigger"]
    assert seq["modes"] == {"A05": "fast"} and seq["mode_cost_usd"] == {"A05": 4000.0}
    assert seq["mode_choice_needs_human"] is True and seq["durations"]["A05"] == 3
    resolved = scheduler.apply_modes(st, seq["modes"])
    assert verify_sequence(resolved, seq).passed
    assert not verify_sequence(st, seq).passed  # the unresolved project does not match the chosen mode
    # the fast mode inherits the activity's resources (empty Mode.resources): still on the crane / crew
    assert resolved.activities[5].resources == st.activities[5].resources
    # with the base mode already on time nothing is bought
    st.activities[5].duration = Duration(nominal_days=2)
    seq = scheduler.sequence(st, CRANE, scenario="nominal", **KW)
    assert seq["modes"] == {"A05": "base"} and seq["mode_choice_needs_human"] is False


def test_max_lags_routed_to_cpsat_and_respected():
    st = _site(n=6, outcomes=False)
    st.precedences.append(Precedence(before="A00", after="A02", lag_days=0, max_lag_days=1))
    assert scheduler.sequence(st, CRANE, optimiser=None)["status"] == "unsupported"
    seq = scheduler.sequence(st, CRANE, scenario="nominal", **KW)
    assert seq["status"] == "ok" and seq["checked"] and "max lags" in seq["trigger"]
    s = seq["schedule"]
    assert 0 <= s["A02"][0] - s["A00"][1] <= 1
    assert verify_sequence(st, seq).passed


def test_infeasible_and_unsupported_on_the_cpsat_path():
    st = _site(n=12, outcomes=False)
    st.milestones = []
    st.precedences.append(Precedence(before="A00", after="A02", lag_days=5, max_lag_days=2))  # empty lag range
    seq = scheduler.sequence(st, CRANE, scenario="nominal", **KW)
    assert seq["status"] == "infeasible" and "CP-SAT" in seq["reason"]
    # capacity windows: still refused, whatever the scale
    caps = [ResourceCapacity(resource="crane", capacity=1, windows=[(0, 5)])]
    assert scheduler.sequence(_site(), caps, **KW)["status"] == "unsupported"


def test_no_ortools_fails_closed(monkeypatch):
    monkeypatch.setattr(scheduler, "_cpsat_available", lambda: False)
    seq = scheduler.sequence(_site(), CRANE, **KW)
    assert seq["status"] == "unsupported_scale" and "unavailable" in seq["note"] and "solver" not in seq
    seq = scheduler.sequence(_with_modes(), CRANE, **KW)
    assert seq["status"] == "unsupported" and "unavailable" in seq["note"]


def test_latest_start_hard_then_soft():
    st = _site(n=12, outcomes=False)
    rel = st.activities[4].release_day
    seq = scheduler.sequence(st, CRANE, scenario="nominal", latest_start={"A04": rel}, **KW)
    assert seq["status"] == "ok" and not seq["windows_unmet"] and seq["schedule"]["A04"][0] == rel
    assert seq["phases"][0]["criterion"].endswith("(start windows hard)")
    # impossible: A04 released at day 9 but must start by day 1 -> minimise the overrun (8 days at least)
    st.activities[4].release_day = 9
    seq = scheduler.sequence(st, CRANE, scenario="nominal", latest_start={"A04": 1}, **KW)
    assert seq["status"] == "ok" and seq["windows_unmet"] and seq["phases"][0]["status"] == "infeasible"
    assert seq["objective"] == seq["schedule"]["A04"][0] - 1 == 8 and verify_sequence(st, seq).passed


def test_logistics_uses_cpsat_beyond_eight_crane_activities():
    """The logistics specialist (unchanged) gets a CP-SAT partial-order schedule above the enumeration's limit."""
    registry.load_plugins()
    sl = with_logistics(load_project("demo/project_alpha/project.json"))
    for i in range(10):
        sl.activities.append(Activity(id=f"LIFT{i}", name=f"crane lift {i} (synthetic)",
                                      duration=Duration(nominal_days=1 + i % 3), release_day=60, resources={"crane": 1}))
    job = JobProgram(job_id="j", raw_text="t", objective="coordinate_windows",
                     constraints=[ResourceCapacity(resource="crane", capacity=1), Window(activity="LIFT3", latest=70)])
    env = registry.ANALYZERS["logistics"].run(sl, job)
    r = env.result
    assert r["via"] == "cpsat" and r["solver"].startswith("cpsat-rcpsp") and len(r["contending"]) > 8
    assert all(c.passed for c in env.checks), [c.detail for c in env.checks]
    assert r["schedule"]["LIFT3"][0] <= 70 and "exact over" not in env.optimality_scope


# --------------------------------------------------------------------------- construction mapping


def test_booking_windows_are_exact():
    """start(A) = the first allowed day >= its release, for every release day (the enumeration's snap rule)."""
    wins = [2, 5, 6, 9]
    for rel in range(0, 11):
        st = ProjectState(project_id="w", name="w", day0_date="2026-12-07", activities=[
            Activity(id="A", name="A", duration=Duration(nominal_days=2), release_day=rel, windows=wins,
                     resources={"crane": 1})])
        p = C.from_project(st, [ResourceCapacity(resource="crane", capacity=1)], objective="makespan")
        sol = D.solve(p, budget_s=5, engine="cpsat-rcpsp", workers=2)
        nxt = [w for w in wins if w >= rel]
        if nxt:
            assert sol.status == "optimal" and sol.starts["A"] == nxt[0] and sol.objective == nxt[0] + 2, rel
        else:
            assert sol.status == "infeasible", rel


def test_from_project_mapping_and_refusals():
    st = _with_modes()
    st.precedences.append(Precedence(before="A00", after="A01", lag_days=2, max_lag_days=4))
    p = C.from_project(st, CRANE + [ResourceCapacity(resource="crane", capacity=3)], scenario="nominal",
                       deadlines={"M2": 40})
    assert p.kind == "construction" and p.objective == "max_lateness"
    t = {x.id: x for x in p.tasks}
    assert len(t["A05"].modes) == 2 and t["A05"].modes[1].duration == 3 and t["A05"].deadline == 40
    assert {r.id: r.capacity for r in p.resources} == {"crane": 1, "crew": 2}  # smallest of duplicate entries
    assert any(x.min_lag == 2 and x.max_lag == 4 for x in p.precedences)
    assert t["A05"].due == 12 and p.source["mode_ids"]["A05"] == ["base", "fast"]
    with pytest.raises(C.UnsupportedProject) as e:
        C.from_project(st, [ResourceCapacity(resource="crane", capacity=1, windows=[(0, 3)])])
    assert "capacity windows" in str(e.value)
    with pytest.raises(C.UnsupportedProject):
        C.from_project(st, CRANE, milestone_ids=["nope"])
    # p50 durations match the scheduler's
    st = _site(n=6)
    p = C.from_project(st, CRANE, scenario="p50")
    assert {x.id: x.modes[0].duration for x in p.tasks} == scheduler.p50_durations(st)
