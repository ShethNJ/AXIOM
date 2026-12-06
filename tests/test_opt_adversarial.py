"""wOPT-D: adversarial properties of the OPT solvers, checked against the INDEPENDENT reference gen/sched_ref.py.

System under test: `cpath.engine.opt.dispatch.solve` (black box) for every registered engine, plus the
dispatcher's own check pipeline (driven through `solve` with a test-only engine that returns a given schedule).
Nothing here imports a production solver module, a production checker, or a benchmark solver: the oracles are
gen.sched_ref.verify / exhaustive (and two published optima, cited inline).

Properties, for every engine and every instance:
- status "error" never happens on an in-model instance (it means a crash or a schedule that failed the
  production check);
- every "feasible"/"optimal" schedule passes the reference verifier (all constraints, recomputed objective);
- "optimal" equals the exhaustive optimum; a reported bound is <= the optimum;
- "infeasible" only when the exhaustive search proves infeasibility;
- "auto" never answers "unsupported" for an instance inside the model (it must route to a solver that can);
- a reported horizon_used is >= every finish of the returned schedule and <= a horizon the problem gives;
- tiny budgets give "feasible"/"unknown" (or a correct "optimal"), never a false "optimal";
- features outside the model give "unsupported" (never a silently dropped constraint, never a crash).
Engines not on this branch are skipped with "solver not on this branch".
"""
from __future__ import annotations

import functools
import json
from collections import defaultdict
from pathlib import Path

import pytest

from cpath.engine.opt import dispatch as D
from cpath.engine.opt.model import SchedProblem, SchedSolution
from gen import sched_ref as R

KNOWN_ENGINES = ["cpsat-jobshop", "cpsat-rcpsp", "heuristic"]
REGISTERED = D.solvers()
ENGINES = ["auto"] + sorted(set(KNOWN_ENGINES) | set(REGISTERED))
N_SEEDS = 250  # 50 per generator family
BUDGET = 2.0
STATS: dict = defaultdict(lambda: defaultdict(int))


def need(engine: str) -> None:
    if engine == "auto":
        if not REGISTERED:
            pytest.skip("solver not on this branch (no engine registered; auto has nothing to route to)")
    elif engine not in REGISTERED:
        pytest.skip(f"solver not on this branch: {engine}")


@pytest.fixture(scope="module", autouse=True)
def _write_stats():
    yield
    if STATS:
        out = Path(__file__).resolve().parents[1] / "var" / "opt_adversarial_stats.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({e: dict(v) for e, v in STATS.items()}, indent=1, sort_keys=True))


@functools.lru_cache(maxsize=None)
def ref(seed: int):
    fam, p = R.gen_any(seed)
    return fam, p, R.exhaustive(p)


def optimum_of(r: dict):
    return r["objective"] if r["status"] == "optimal" else R.INFEASIBLE


def run(p: dict, engine: str, budget: float = BUDGET, **kw):
    sol = D.solve(SchedProblem(**p), budget_s=budget, engine=engine, **kw)
    return sol, sol.model_dump()


def assert_sound(engine: str, p: dict, s: dict, optimum, tag: str = "") -> None:
    STATS[engine][s["status"]] += 1
    STATS[engine]["checked"] += 1
    ctx = f"[{engine}] {tag} status={s['status']} obj={s.get('objective')} bound={s.get('bound')} " \
          f"optimum={optimum} notes={s.get('notes')} unsupported={s.get('unsupported')}"
    assert s["status"] != "error", "error status on an in-model instance: " + ctx
    if engine == "auto":
        assert s["status"] != "unsupported", "auto refused an instance inside the model: " + ctx
    if s["status"] == "unsupported":
        assert s.get("unsupported"), "unsupported without reasons: " + ctx
    ok, viol, obj = R.verify(p, s, optimum=optimum)
    assert ok, f"{viol} " + ctx
    hu = s.get("horizon_used")
    if hu is not None:
        if s["status"] in ("optimal", "feasible"):
            fin = max((s["starts"][t["id"]] + t["modes"][s["modes"].get(t["id"], 0)]["duration"]
                       for t in p["tasks"]), default=0)
            assert hu >= fin, f"horizon_used {hu} < a finish {fin}: " + ctx
        if p.get("horizon") is not None:
            assert hu <= p["horizon"], f"horizon_used {hu} > the problem's horizon {p['horizon']}: " + ctx


# ------------------------------------------------------------------------------------ known defects
# Real defects found by this suite stay as xfails (strict where the failure is deterministic) until fixed.
OPT3 = ("OPT-3 (wOPT-B 9b09ff9): with no CP-SAT proof the rcpsp engines report bound 0 for max_lateness, but "
        "lateness can be negative, so the bound exceeds the optimum")


def known_defects(request, p: dict, s: dict, optimum, budget: float) -> None:
    """Mark a run that hits a KNOWN defect, predicted from the instance, the budget and the solver that ran
    (never from the outcome). Budget 0.0 reproduces OPT-3 every time (strict); 0.001 only sometimes."""
    ran = (s.get("solver") or "").split("/")[0]
    if (ran in ("cpsat-rcpsp", "cpsat-rcpsp-cold") and p.get("objective") == "max_lateness"
            and isinstance(optimum, int) and optimum < 0 and budget < 0.005):
        request.applymarker(pytest.mark.xfail(strict=budget == 0.0, reason=OPT3))


# ------------------------------------------------------------------------------- random, every engine
@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("seed", range(N_SEEDS))
def test_random_instance_against_exhaustive(engine, seed):
    need(engine)
    fam, p, r = ref(seed)
    sol, s = run(p, engine, workers=(1, 2, 4, 8)[seed % 4], seed=seed, warm_start=bool(seed % 3))
    assert_sound(engine, p, s, optimum_of(r), f"{fam} seed={seed}")


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("budget", [0.0, 0.001, 0.01])
@pytest.mark.parametrize("seed", range(0, N_SEEDS, 7))
def test_tiny_budget_never_claims_a_false_optimum(request, engine, budget, seed):
    need(engine)
    fam, p, r = ref(seed)
    sol, s = run(p, engine, budget=budget, workers=8, seed=seed)
    known_defects(request, p, s, optimum_of(r), budget)
    assert_sound(engine, p, s, optimum_of(r), f"{fam} seed={seed} budget={budget}")
    assert s["time_s"] <= budget + 5.0, f"[{engine}] took {s['time_s']} s on a {budget} s budget"


# ------------------------------------------------------------------------------------- hand-built traps
def T(tid, d, dem=None, **kw):
    return dict({"id": tid, "modes": [{"duration": d, "demands": dem or {}}]}, **kw)


def MT(tid, modes, **kw):
    return dict({"id": tid, "modes": [{"duration": d, "demands": dm} for d, dm in modes]}, **kw)


def P(tasks, precs=(), res=(), objective="makespan", horizon=None, kind="generic"):
    return {"kind": kind, "tasks": list(tasks), "precedences": [dict(q) for q in precs],
            "resources": [{"id": r, "capacity": c} for r, c in res], "objective": objective, "horizon": horizon}


def prec(b, a, lo=0, hi=None):
    return {"before": b, "after": a, "min_lag": lo, "max_lag": hi}


M1 = [("M", 1)]
TRAPS = {
    # capacity: demands equal to capacity, simultaneous starts that exactly fill it, one unit too many
    "cap_exact_fill": P([T("a", 2, {"R": 1}), T("b", 2, {"R": 1}), T("c", 2, {"R": 1})], res=[("R", 3)]),
    "cap_one_too_many": P([T("a", 2, {"R": 1}), T("b", 2, {"R": 1}), T("c", 2, {"R": 1}), T("d", 1, {"R": 1})],
                          res=[("R", 3)]),
    "cap_full_blocks": P([T("a", 2, {"R": 3}), T("b", 2, {"R": 1}), T("c", 2, {"R": 2}), T("d", 2, {"R": 2}),
                          T("e", 1, {"R": 3})], res=[("R", 3)]),
    "cap_two_resources": P([T("a", 2, {"R": 2, "S": 1}), T("b", 3, {"R": 1, "S": 1}), T("c", 1, {"R": 1, "S": 0})],
                           res=[("R", 2), ("S", 1)]),
    # zero duration: holds nothing, even above capacity; zero-length cycles are feasible
    "zero_dur_over_cap": P([T("z", 0, {"M": 5}), T("a", 2, {"M": 1})], [prec("a", "z")], res=M1),
    "zero_dur_cycle": P([T("a", 0), T("b", 0), T("c", 2)], [prec("a", "b"), prec("b", "a"), prec("b", "c")]),
    "zero_dur_jobshop": P([T("a", 0, {"M": 1}), T("b", 2, {"M": 1}), T("c", 0, {"M": 1})],
                          [prec("a", "b"), prec("b", "c")], M1, kind="jobshop"),
    # max lags where earliest-start greedy fails
    "maxlag_greedy_fails": P([T("a", 1, {"N": 1}), T("b", 1, {"M": 1}), T("c", 2, {"M": 1})],
                             [prec("a", "b", 0, 0)], [("M", 1), ("N", 1)]),
    "maxlag_chain": P([T("a", 2, {"M": 1}), T("b", 1, {"N": 1}), T("c", 2, {"M": 1}), T("d", 3, {"N": 1})],
                      [prec("a", "b", 0, 0), prec("b", "c", 1, 1)], [("M", 1), ("N", 1)]),
    "neg_maxlag_overlap_ok": P([T("a", 3, {"M": 1}), T("b", 1, {"M": 1})], [prec("a", "b", -3, -1)], [("M", 2)]),
    "neg_min_lag": P([T("a", 4), T("b", 2)], [prec("a", "b", -3)]),
    "start_start_coupling": P([T("a", 3, {"M": 1}), T("b", 2, {"M": 1}), T("c", 2, {"N": 1})],
                              [prec("c", "a", -2, -2)], [("M", 1), ("N", 1)]),
    # mode trade-offs
    "modes_slow_parallel": P([MT("x", [(2, {"R": 2}), (3, {"R": 1})]), MT("y", [(2, {"R": 2}), (3, {"R": 1})])],
                             res=[("R", 2)], kind="jobshop"),  # lying kind hint: never trusted
    "modes_mixed": P([MT("x", [(1, {"R": 2}), (4, {"R": 1})]), MT("y", [(2, {"R": 1}), (1, {"R": 2})]),
                      MT("z", [(3, {"R": 1, "S": 1}), (5, {"R": 0, "S": 1})])],
                     [prec("x", "z")], [("R", 2), ("S", 1)]),
    "mode_zero_dur_option": P([MT("x", [(3, {"R": 1}), (0, {"R": 9})]), T("y", 3, {"R": 1})], res=[("R", 1)]),
    # releases, idle time, objectives on job-shop structure (the auto router sends these to the job-shop engine)
    "js_release": P([T("a", 2, {"M": 1}, release=5), T("b", 3, {"M": 1})], res=M1, kind="jobshop"),
    "js_big_release": P([T("a", 2, {"M": 1}, release=1000), T("b", 3, {"M": 1})], res=M1, kind="jobshop"),
    "js_max_lateness": P([T("a", 2, {"M": 1}, due=2), T("b", 1, {"M": 1}, due=1), T("c", 3, {"M": 1}, due=7)],
                         res=M1, objective="max_lateness", kind="jobshop"),
    "js_sum_finish": P([T("a", 3, {"M": 1}, weight=1), T("b", 1, {"M": 1}, weight=3), T("c", 2, {"M": 1}, weight=1)],
                       res=M1, objective="sum_finish", kind="jobshop"),
    "js_dag_not_chains": P([T("a", 1, {"M": 1}), T("b", 2, {"N": 1}), T("c", 2, {"M": 1}), T("d", 1, {"N": 1})],
                           [prec("a", "c"), prec("b", "c"), prec("a", "d")], [("M", 1), ("N", 1)], kind="jobshop"),
    "js_deadline_forces_order": P([T("a", 3, {"M": 1}), T("b", 1, {"M": 1}, deadline=1)], res=M1, kind="jobshop"),
    "min_lag_idle": P([T("a", 1), T("b", 1)], [prec("a", "b", 5)]),
    "no_due_dates": P([T("a", 2)], objective="max_lateness"),
    "max_lateness_negative": P([T("a", 1, due=5)], objective="max_lateness"),
    "max_lateness_negative_shared": P([T("a", 2, {"M": 1}, due=9), T("b", 1, {"M": 1}, due=4), T("c", 0, due=3)],
                                      res=M1, objective="max_lateness"),
    "no_weights": P([T("a", 2), T("b", 3)], objective="sum_finish"),
    "empty": P([]),
    "horizon_exact": P([T("a", 2, {"M": 1}), T("b", 2, {"M": 1})], res=M1, horizon=4),
    # infeasible on purpose
    "inf_deadline_chain": P([T("a", 3), T("b", 2, deadline=4)], [prec("a", "b")]),
    "inf_js_deadlines": P([T("a", 3, {"M": 1}, deadline=4), T("b", 2, {"M": 1}, deadline=4)], res=M1, kind="jobshop"),
    "inf_positive_cycle": P([T("a", 1), T("b", 1)], [prec("a", "b"), prec("b", "a")]),
    "inf_demand_above_cap": P([T("a", 1, {"M": 2})], res=M1),
    "inf_neg_maxlag_one_machine": P([T("a", 3, {"M": 1}), T("b", 1, {"M": 1})], [prec("a", "b", -3, -1)], M1),
    "inf_release_deadline": P([T("a", 2, release=4, deadline=5)]),
    "inf_maxlag_vs_capacity": P([T("a", 2, {"M": 1}), T("b", 2, {"M": 1}), T("c", 2, {"M": 1})],
                                [prec("a", "c", 0, 0), prec("b", "c", 0, 0)], M1),
    "inf_horizon_too_small": P([T("a", 2, {"M": 1}), T("b", 2, {"M": 1})], res=M1, horizon=3),
}


@functools.lru_cache(maxsize=None)
def trap_ref(name: str):
    return R.exhaustive(TRAPS[name])


def test_traps_reference_values():
    """The traps mean what their names say (hand-computed optima)."""
    expect = {"cap_exact_fill": 2, "cap_one_too_many": 3, "zero_dur_over_cap": 2, "zero_dur_cycle": 2,
              "maxlag_greedy_fails": 3, "modes_slow_parallel": 3, "neg_maxlag_overlap_ok": 3,
              "js_release": 7, "js_big_release": 1002, "js_max_lateness": 1, "js_sum_finish": 12,
              "js_deadline_forces_order": 4, "min_lag_idle": 7, "no_due_dates": 0, "no_weights": 0, "empty": 0,
              "horizon_exact": 4, "mode_zero_dur_option": 3, "neg_min_lag": 4, "max_lateness_negative": -4,
              "max_lateness_negative_shared": -3}
    for name, val in expect.items():
        assert trap_ref(name)["objective"] == val, name
    for name in TRAPS:
        if name.startswith("inf_"):
            assert trap_ref(name)["status"] == "infeasible", name
        else:
            assert trap_ref(name)["status"] == "optimal", name


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("budget", [BUDGET, 0.0])
@pytest.mark.parametrize("name", sorted(TRAPS))
def test_trap(request, engine, budget, name):
    need(engine)
    p = TRAPS[name]
    r = trap_ref(name)
    sol, s = run(p, engine, budget=budget, workers=4)
    known_defects(request, p, s, optimum_of(r), budget)
    assert_sound(engine, p, s, optimum_of(r), f"{name} budget={budget}")


@pytest.mark.parametrize("engine", ENGINES)
def test_reference_data_is_never_an_input(engine):
    """`source` is provenance only: a bogus 'best known' there must not change the answer."""
    need(engine)
    p = TRAPS["modes_mixed"]
    lie = dict(p, source={"optimum": 1, "best_known": 1, "starts": {"x": 0, "y": 0, "z": 0}})
    a, sa = run(p, engine, seed=1, workers=1)
    b, sb = run(lie, engine, seed=1, workers=1)
    assert_sound(engine, lie, sb, optimum_of(trap_ref("modes_mixed")), "bogus source")
    assert (sa["status"], sa["objective"]) == (sb["status"], sb["objective"])


# --------------------------------------------------------------------------------- outside the model
OUTSIDE = {
    "dangling_precedence": P([T("a", 1)], [prec("a", "ghost")]),
    "negative_demand": P([T("a", 2, {"M": -1}), T("b", 2, {"M": 1})], res=M1),
    "duplicate_task_ids": P([T("a", 1, {"M": 1}), T("a", 2, {"M": 1})], res=M1),
    "undeclared_resource": P([T("a", 2, {"Q": 1}), T("b", 1)]),
}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", sorted(OUTSIDE))
def test_outside_the_model_is_unsupported_not_dropped(engine, name):
    need(engine)
    p = OUTSIDE[name]
    assert R.model_issues(p), name  # the reference agrees it is outside the model
    sol, s = run(p, engine, workers=2)  # must not raise
    STATS[engine]["outside:" + s["status"]] += 1
    allowed = {"unsupported"} | ({"infeasible"} if name == "undeclared_resource" else set())
    assert s["status"] in allowed, f"[{engine}] {name}: {s['status']} notes={s['notes']}"
    if s["status"] == "unsupported":
        assert s["unsupported"], "unsupported needs reasons"


# --------------------------------------------------------------------------- literature cross-check
# Fisher & Thompson (1963) 6x6 "ft06" (= mt06), OR-Library jobshop1.txt; optimum makespan 55.
FT06 = """2 1 0 3 1 6 3 7 5 3 4 6
1 8 2 5 4 10 5 10 0 10 3 4
2 5 3 4 5 8 0 9 1 1 4 7
1 5 0 5 2 5 3 3 4 8 5 9
2 9 1 3 4 5 5 4 0 3 3 1
1 3 3 3 5 9 0 10 4 4 2 1"""
# Lawrence (1984) 10x5 "la01", OR-Library jobshop1.txt; optimum makespan 666.
LA01 = """1 21 0 53 4 95 3 55 2 34
0 21 3 52 4 16 2 26 1 71
3 39 4 98 1 42 2 31 0 12
1 77 0 55 4 79 2 66 3 77
0 83 3 34 2 64 1 19 4 37
1 54 2 43 4 79 0 92 3 62
3 69 4 77 1 87 2 87 0 93
2 38 0 60 1 41 3 24 4 83
3 17 1 49 4 25 0 44 2 98
4 77 3 79 2 43 1 75 0 96"""
LITERATURE = {"ft06": (FT06, 55), "la01": (LA01, 666)}  # published optima: test ORACLES, never solver inputs


def jsp(text: str, name: str) -> dict:
    tasks, precs, machines = [], [], set()
    for j, line in enumerate(text.splitlines()):
        a = [int(x) for x in line.split()]
        prev = None
        for k in range(0, len(a), 2):
            m, d = a[k], a[k + 1]
            tid = f"j{j}o{k // 2}"
            machines.add(m)
            tasks.append(T(tid, d, {f"m{m}": 1}))
            if prev:
                precs.append(prec(prev, tid))
            prev = tid
    return dict(P(tasks, precs, [(f"m{m}", 1) for m in sorted(machines)], kind="jobshop"), name=name)


def test_literature_transcription_sanity():
    """Structure of the inline data (every job visits every machine once) and trivial lower bounds."""
    for name, (text, best) in LITERATURE.items():
        p = jsp(text, name)
        rows = [line.split() for line in text.splitlines()]
        n_m = len(rows[0]) // 2
        assert all(sorted(int(x) for x in r[0::2]) == list(range(n_m)) for r in rows)
        job_len = max(sum(int(x) for x in r[1::2]) for r in rows)
        mach = defaultdict(int)
        for r in rows:
            for k in range(0, len(r), 2):
                mach[int(r[k])] += int(r[k + 1])
        assert max(job_len, max(mach.values())) <= best
        assert not R.model_issues(p)


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", sorted(LITERATURE))
def test_literature_optimum(engine, name):
    need(engine)
    text, best = LITERATURE[name]
    p = jsp(text, name)
    sol, s = run(p, engine, budget=10.0, workers=8)
    # optimum known from the literature: optimal must hit it, feasible must not beat it, bound must not exceed it
    assert_sound(engine, p, s, best, name)
    if engine in ("auto", "cpsat-jobshop", "cpsat-rcpsp") and s["status"] not in ("unsupported",):
        assert s["status"] in ("optimal", "feasible"), f"[{engine}] no schedule for {name} in 10 s"


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("budget", [0.0, 0.01])
def test_literature_tiny_budget(engine, budget):
    need(engine)
    text, best = LITERATURE["la01"]
    p = jsp(text, "la01")
    sol, s = run(p, engine, budget=budget, workers=8)
    assert_sound(engine, p, s, best, f"la01 budget={budget}")


# ------------------------------------------------------- dispatcher check pipeline (test-only engine)
FAKE = "wopt-d-replay"


def _perturb(seed: int, p: dict, r: dict, k: int):
    """Optimal witness, then a deterministic perturbation: shift one task, or switch one mode."""
    import random
    rng = random.Random(f"perturb-{seed}-{k}")
    starts, modes = dict(r["starts"]), dict(r["modes"])
    if k == 0 or not starts:
        return starts, modes
    tid = rng.choice(sorted(starts))
    task = next(t for t in p["tasks"] if t["id"] == tid)
    if k == 3 and len(task["modes"]) > 1:
        modes[tid] = (modes.get(tid, 0) + 1) % len(task["modes"])
    else:
        starts[tid] = max(0, starts[tid] + rng.choice([-2, -1, 1, 2]))
    return starts, modes


@pytest.mark.parametrize("seed", range(0, N_SEEDS, 2))
def test_dispatcher_check_agrees_with_reference_verifier(monkeypatch, seed):
    """Replay valid and perturbed schedules through solve(): the dispatcher keeps exactly the schedules the
    reference accepts (status feasible) and turns exactly the others into status error."""
    fam, p, r = ref(seed)
    if r["status"] != "optimal":
        pytest.skip("infeasible instance: no witness to perturb")
    for k in range(4):
        starts, modes = _perturb(seed, p, r, k)
        _replay(monkeypatch, starts, modes)
        sol = D.solve(SchedProblem(**p), engine=FAKE)
        viol, obj = R.violations(p, starts, modes)
        if viol:
            assert sol.status == "error", f"production check accepted {viol} ({fam} seed={seed} k={k})"
            STATS["dispatcher-check"]["invalid"] += 1
        else:
            assert sol.status == "feasible" and sol.objective == obj, (sol.status, sol.objective, obj, sol.notes)
            STATS["dispatcher-check"]["valid"] += 1


def _replay(monkeypatch, starts, modes=None):
    """Register (for this test only) an engine that returns exactly this schedule."""
    monkeypatch.setitem(D._SOLVERS, FAKE, lambda *a: SchedSolution(status="feasible", starts=starts,
                                                                    modes=modes or {}, solver=FAKE))


def test_dispatcher_rejects_a_schedule_beyond_the_given_horizon(monkeypatch):
    """OPT-1 (fixed in 162331c). Contract: horizon is 'an upper bound on every finish the solver may use'."""
    p = P([T("a", 2, {"M": 1}), T("b", 2, {"M": 1})], res=M1, horizon=4)
    _replay(monkeypatch, {"a": 0, "b": 4})  # b finishes at 6 > horizon 4; otherwise valid
    assert R.violations(p, {"a": 0, "b": 4})[0]
    assert D.solve(SchedProblem(**p), engine=FAKE).status == "error"


def test_dispatcher_accepts_zero_units_of_an_undeclared_resource(monkeypatch):
    """OPT-2 (fixed in 162331c). Holding 0 units of anything holds nothing: a correct schedule must not be turned into an error."""
    p = P([T("a", 2, {"M": 1, "Q": 0}), T("b", 2, {"M": 1})], res=M1)
    assert not R.model_issues(p) and not R.violations(p, {"a": 0, "b": 2})[0]
    _replay(monkeypatch, {"a": 0, "b": 2})
    assert D.solve(SchedProblem(**p), engine=FAKE).status == "feasible"
