"""wOPT-A: CP-SAT job-shop solver (cpath.engine.opt.jobshop) and constructive heuristics (heuristics.py).

Oracles are hand-computed optima and one literature optimum (ft06 = 55), used only to assert results; nothing
here is passed to a solver except the problem itself.
"""
import random

import pytest

from cpath.engine.opt import dispatch as D
from cpath.engine.opt import heuristics as H
from cpath.engine.opt import jobshop as J
from cpath.engine.opt.model import Mode, Precedence, Resource, SchedProblem, Task

# Fisher & Thompson (1963) 6x6 instance "ft06", as distributed in the OR-Library job-shop file
# (J.E. Beasley, http://people.brunel.ac.uk/~mastjjb/jeb/orlib/files/jobshop1.txt). Each job is a list of
# (machine, duration). Optimal makespan 55 (literature value; used as a test oracle only).
FT06 = [
    [(2, 1), (0, 3), (1, 6), (3, 7), (5, 3), (4, 6)],
    [(1, 8), (2, 5), (4, 10), (5, 10), (0, 10), (3, 4)],
    [(2, 5), (3, 4), (5, 8), (0, 9), (1, 1), (4, 7)],
    [(1, 5), (0, 5), (2, 5), (3, 3), (4, 8), (5, 9)],
    [(2, 9), (1, 3), (4, 5), (5, 4), (0, 3), (3, 1)],
    [(1, 3), (3, 3), (5, 9), (0, 10), (4, 4), (2, 1)],
]
FT06_OPT = 55


def jsp(jobs, **kw) -> SchedProblem:
    tasks, prec, machines = [], [], set()
    for j, seq in enumerate(jobs):
        for k, (m, d) in enumerate(seq):
            tasks.append(Task(id=f"j{j}s{k}", modes=[Mode(duration=d, demands={f"m{m}": 1})]))
            machines.add(m)
            if k:
                prec.append(Precedence(before=f"j{j}s{k - 1}", after=f"j{j}s{k}"))
    return SchedProblem(kind="jobshop", tasks=tasks, precedences=prec,
                        resources=[Resource(id=f"m{m}", capacity=1) for m in sorted(machines)], **kw)


def random_jsp(n_jobs, n_machines, seed, dmax=99):
    rng = random.Random(seed)
    jobs = []
    for _ in range(n_jobs):
        ms = list(range(n_machines))
        rng.shuffle(ms)
        jobs.append([(m, rng.randint(1, dmax)) for m in ms])
    return jsp(jobs)


def one_machine(specs, objective):
    """specs: [(id, duration, extra Task kwargs)] all on a single capacity-1 machine M."""
    return SchedProblem(tasks=[Task(id=i, modes=[Mode(duration=d, demands={"M": 1})], **kw) for i, d, kw in specs],
                        resources=[Resource(id="M", capacity=1)], objective=objective)


def assert_valid(p, sol):
    """Every returned schedule passes the production check, and status/bound semantics hold."""
    if sol.status in ("optimal", "feasible"):
        ok, detail, obj = D.check(p, sol)
        assert ok, detail
        assert sol.checked is True and sol.objective == obj
        if sol.bound is not None:
            assert sol.bound <= sol.objective
        if sol.status == "optimal":
            assert sol.bound == sol.objective
    else:
        assert not sol.starts


# ---------------------------------------------------------------- hand-computed tiny instances


def test_two_by_two_proved_optimum():
    # J0: M0(3) -> M1(2); J1: M1(2) -> M0(4). M0 carries 3 + 4 = 7 units, so makespan >= 7; the schedule
    # J0s0 [0,3), J1s0 [0,2), J1s1 [3,7), J0s1 [3,5) reaches 7.
    p = jsp([[(0, 3), (1, 2)], [(1, 2), (0, 4)]])
    sol = D.solve(p, budget_s=5, engine="cpsat-jobshop", workers=1)
    assert_valid(p, sol)
    assert (sol.status, sol.objective, sol.bound) == ("optimal", 7, 7)
    assert sol.gap_proven == 0.0
    assert sol.solver.startswith("cpsat-jobshop/9.")


def test_sum_finish_single_machine_matches_wspt():
    # WSPT (Smith's rule) is optimal on one machine: b(1, w2), c(2, w1), a(3, w1) -> 2*1 + 1*3 + 1*6 = 11.
    p = one_machine([("a", 3, {"weight": 1}), ("b", 1, {"weight": 2}), ("c", 2, {"weight": 1})], "sum_finish")
    sol = D.solve(p, budget_s=5, engine="cpsat-jobshop", workers=1)
    assert_valid(p, sol)
    assert (sol.status, sol.objective) == ("optimal", 11)
    assert sol.starts == {"b": 0, "c": 1, "a": 3}


def test_max_lateness_single_machine_matches_edd():
    # EDD (Jackson's rule) is optimal on one machine: b [0,2) due 2, a [2,5) due 4, c [5,6) due 7 -> Lmax = 1.
    p = one_machine([("a", 3, {"due": 4}), ("b", 2, {"due": 2}), ("c", 1, {"due": 7})], "max_lateness")
    sol = D.solve(p, budget_s=5, engine="cpsat-jobshop", workers=1)
    assert_valid(p, sol)
    assert (sol.status, sol.objective) == ("optimal", 1)
    h = D.solve(p, engine="heuristic")
    assert_valid(p, h)
    assert h.objective == 1  # the EDD rule is in the portfolio for max_lateness


def test_release_and_deadline_are_enforced():
    # a released at 5; b (deadline 4) must therefore go first: b [0,4), a [5,7) -> makespan 7.
    p = one_machine([("a", 2, {"release": 5}), ("b", 4, {"deadline": 4})], "makespan")
    sol = D.solve(p, budget_s=5, engine="cpsat-jobshop", workers=1)
    assert_valid(p, sol)
    assert (sol.status, sol.objective, sol.starts) == ("optimal", 7, {"b": 0, "a": 5})


def test_infeasible_deadlines_are_proved_not_guessed():
    # Two 3-unit tasks on one machine cannot both finish by 5.
    p = one_machine([("a", 3, {"deadline": 5}), ("b", 3, {"deadline": 5})], "makespan")
    sol = D.solve(p, budget_s=5, engine="cpsat-jobshop", workers=1)
    assert sol.status == "infeasible" and not sol.starts
    h = D.solve(p, engine="heuristic")
    assert h.status == "unknown" and not h.starts  # a heuristic cannot prove infeasibility


def test_problem_horizon_is_a_hard_limit():
    p = jsp([[(0, 3), (1, 2)], [(1, 2), (0, 4)]], horizon=6)  # optimum is 7 > 6
    sol = D.solve(p, budget_s=5, engine="cpsat-jobshop", workers=1)
    assert sol.status == "infeasible" and sol.horizon_used == 6


# ---------------------------------------------------------------- ft06 (literature optimum as oracle)


def test_ft06_optimum_55_proved():
    p = jsp(FT06)
    assert D.is_jobshop(p)
    sol = D.solve(p, budget_s=30, engine="auto", workers=4, seed=0)
    assert_valid(p, sol)
    assert sol.solver.startswith("cpsat-jobshop/")
    assert (sol.status, sol.objective, sol.bound) == ("optimal", FT06_OPT, FT06_OPT)
    assert sol.warm_start and sol.warm_start.startswith("heuristic-gt-")
    assert sol.horizon_used is not None and sol.horizon_used >= FT06_OPT


def test_ft06_heuristics_feasible_and_best_of_rules_is_best():
    p = jsp(FT06)
    objs = {}
    for rule in H.GT_RULES:
        s = H.solve_gt(p, rule=rule)
        s2 = D.solve(p, engine="heuristic-gt") if rule == "mwkr" else None
        ok, detail, obj = D.check(p, s)
        assert ok, (rule, detail)
        assert obj >= FT06_OPT and s.bound is not None and s.bound <= FT06_OPT
        objs[rule] = obj
        if s2 is not None:
            assert_valid(p, s2)
            assert s2.objective == obj
    best = D.solve(p, engine="heuristic")
    assert_valid(p, best)
    assert best.objective == min(objs.values())


def test_warm_start_flag():
    p = jsp(FT06)
    off = D.solve(p, budget_s=30, engine="cpsat-jobshop", workers=1, warm_start=False)
    assert_valid(p, off)
    assert off.warm_start is None and off.objective == FT06_OPT


# ---------------------------------------------------------------- timeout, determinism


def test_tiny_budget_on_large_instance_returns_checked_incumbent_with_bound():
    p = random_jsp(50, 20, seed=1)
    sol = D.solve(p, budget_s=0.05, engine="cpsat-jobshop", workers=1, seed=0)
    assert sol.status == "feasible", sol.notes
    assert_valid(p, sol)
    assert sol.bound is not None and 0 < sol.bound <= sol.objective
    assert sol.gap_proven is not None and 0 <= sol.gap_proven < 1


def test_deterministic_with_fixed_seed_and_one_worker():
    p = jsp(FT06)
    a = D.solve(p, budget_s=30, engine="cpsat-jobshop", workers=1, seed=7)
    b = D.solve(p, budget_s=30, engine="cpsat-jobshop", workers=1, seed=7)
    assert a.status == b.status == "optimal"
    assert a.starts == b.starts and a.objective == b.objective
    h1, h2 = D.solve(random_jsp(10, 5, 3), engine="heuristic"), D.solve(random_jsp(10, 5, 3), engine="heuristic")
    assert h1.starts == h2.starts


@pytest.mark.parametrize("seed", range(4))
def test_random_small_instances_optimal_and_never_beat_heuristic_bound(seed):
    p = random_jsp(4, 3, seed, dmax=9)
    sol = D.solve(p, budget_s=10, engine="cpsat-jobshop", workers=2, seed=seed)
    assert_valid(p, sol)
    assert sol.status == "optimal"
    h = D.solve(p, engine="heuristic")
    assert_valid(p, h)
    assert h.bound <= sol.objective <= h.objective


# ---------------------------------------------------------------- unsupported inputs, generic heuristic


def _rcpsp(seed, n=12, cap=3, max_lag=None):
    rng = random.Random(seed)
    tasks = [Task(id=f"t{i}", modes=[Mode(duration=rng.randint(0, 6),
                                          demands={"R1": rng.randint(0, cap), "R2": rng.randint(0, 1)})],
                  release=rng.choice([0, 0, 0, 3])) for i in range(n)]
    prec = [Precedence(before=f"t{i}", after=f"t{j}", min_lag=rng.choice([0, 0, 1, -1]))
            for i in range(n) for j in range(i + 1, n) if rng.random() < 0.15]
    if max_lag is not None:
        prec.append(Precedence(before="t0", after="t1", max_lag=max_lag))
    return SchedProblem(kind="rcpsp", tasks=tasks, precedences=prec,
                        resources=[Resource(id="R1", capacity=cap), Resource(id="R2", capacity=1)])


def test_cpsat_jobshop_refuses_non_jobshop_inputs():
    cases = {
        "capacity": _rcpsp(0),
        "multi-mode": SchedProblem(tasks=[Task(id="a", modes=[Mode(duration=1, demands={"M": 1}),
                                                              Mode(duration=2, demands={"M": 1})])],
                                   resources=[Resource(id="M", capacity=1)]),
        "lag": SchedProblem(tasks=[Task(id=x, modes=[Mode(duration=1, demands={"M": 1})]) for x in "ab"],
                            precedences=[Precedence(before="a", after="b", min_lag=2)],
                            resources=[Resource(id="M", capacity=1)]),
        "undeclared": SchedProblem(tasks=[Task(id="a", modes=[Mode(duration=1, demands={"X": 1})])]),
    }
    for why, p in cases.items():
        assert not D.is_jobshop(p)
        sol = D.solve(p, engine="cpsat-jobshop")
        assert sol.status == "unsupported" and sol.unsupported and not sol.starts, why


def test_kind_hint_is_not_trusted():
    p = _rcpsp(1)
    p.kind = "jobshop"
    assert D.solve(p, engine="cpsat-jobshop").status == "unsupported"


@pytest.mark.parametrize("seed", range(8))
def test_heuristic_serial_sgs_feasible_on_general_rcpsp(seed):
    p = _rcpsp(seed)
    sol = D.solve(p, engine="heuristic")
    assert sol.status in ("feasible", "optimal"), sol.notes
    assert_valid(p, sol)
    assert sol.solver.startswith("heuristic-sgs-")
    assert D.solve(p, engine="heuristic-gt").status == "unsupported"


def test_heuristic_multimode_fixes_a_valid_mode():
    p = SchedProblem(tasks=[Task(id="a", modes=[Mode(duration=1, demands={"R": 5}), Mode(duration=4, demands={"R": 1})]),
                            Task(id="b", modes=[Mode(duration=2, demands={"R": 1})])],
                     resources=[Resource(id="R", capacity=2)])
    sol = D.solve(p, engine="heuristic")
    assert_valid(p, sol)
    assert sol.modes == {"a": 1} and sol.bound is None  # mode 0 exceeds capacity; no bound claimed for MM


def test_heuristic_refuses_max_lags():
    sol = D.solve(_rcpsp(0, max_lag=3), engine="heuristic")
    assert sol.status == "unsupported" and any("max_lag" in r for r in sol.unsupported)


def test_jobshop_reasons_empty_iff_is_jobshop():
    for p in (jsp(FT06), _rcpsp(2), random_jsp(3, 3, 0)):
        assert (not J.jobshop_reasons(p)) == D.is_jobshop(p)


def test_lower_bound_never_exceeds_proved_optimum():
    p = jsp(FT06)
    assert H.lower_bound(H.prepare(p)) <= FT06_OPT


# ---------------------------------------------------------------- hybrid (CP-SAT + tabu), cold engine, telemetry


def test_cold_engine_uses_no_heuristic():
    p = jsp(FT06)
    sol = D.solve(p, budget_s=30, engine="cpsat-jobshop-cold", workers=2, seed=0)
    assert_valid(p, sol)
    assert sol.solver.startswith("cpsat-jobshop-cold/")
    assert (sol.status, sol.objective) == ("optimal", FT06_OPT)
    assert sol.warm_start is None and sol.fallback is None
    assert sol.horizon_used == sum(d for job in FT06 for _, d in job)  # safe bound, not a heuristic makespan
    assert not any("heuristic" in x or "tabu" in x for x in sol.notes)
    assert sol.deterministic_time is not None and sol.deterministic_time >= 0
    assert sol.first_solution_s is not None and sol.first_solution_s <= sol.time_s + 1e-6


def test_cold_engine_without_solution_is_unknown_not_a_heuristic():
    p = random_jsp(50, 20, seed=2)
    sol = D.solve(p, budget_s=0.01, engine="cpsat-jobshop-cold", workers=1, seed=0)
    assert sol.fallback is None
    assert sol.status in ("unknown", "feasible")
    assert_valid(p, sol)


def test_telemetry_fields_filled():
    p = jsp(FT06)
    sol = D.solve(p, budget_s=30, engine="cpsat-jobshop", workers=2, seed=0)
    assert sol.deterministic_time is not None and sol.deterministic_time >= 0
    assert sol.first_solution_s is not None
    assert sol.fallback is None


def test_fallback_named_when_cpsat_has_no_schedule():
    p = random_jsp(50, 20, seed=1)
    sol = D.solve(p, budget_s=0.0, engine="cpsat-jobshop", workers=1, seed=0)
    assert sol.status == "feasible"
    assert_valid(p, sol)
    assert sol.fallback is not None and sol.fallback.startswith(("heuristic-gt-", "tabu-search"))


def test_hybrid_medium_instance_short_budget_feasible_and_improves_on_rules():
    p = random_jsp(15, 10, seed=4)
    rules = D.solve(p, engine="heuristic")
    sol = D.solve(p, budget_s=2.0, engine="cpsat-jobshop", workers=2, seed=0)
    assert_valid(p, sol)
    assert sol.objective <= rules.objective
    assert sol.bound is not None and sol.bound <= sol.objective


@pytest.mark.parametrize("seed", range(5))
def test_tabu_search_keeps_feasibility_and_never_worsens(seed):
    p = random_jsp(8, 6, seed)
    ins = H.prepare(p)
    start = H.run_rules(ins)[0]
    st, c, it = H.tabu_search(ins, start.starts, time_limit=5.0, seed=seed, max_iter=300)
    assert it <= 300 and c <= start.objective
    sol = H.to_solution(p, ins, H.Cand("ts", st, c, True), "ts", [])
    ok, detail, obj = D.check(p, sol)
    assert ok, detail
    assert obj == c


def test_tabu_search_deterministic_for_fixed_iterations():
    p = random_jsp(10, 5, 9)
    ins = H.prepare(p)
    s0 = H.run_rules(ins)[0].starts
    assert H.tabu_search(ins, s0, 30.0, seed=3, max_iter=200) == H.tabu_search(ins, s0, 30.0, seed=3, max_iter=200)


def test_heuristic_ts_engine():
    p = jsp(FT06)
    sol = D.solve(p, budget_s=1.0, engine="heuristic-ts")
    assert_valid(p, sol)
    assert FT06_OPT <= sol.objective <= D.solve(p, engine="heuristic").objective
    q = _rcpsp(0)  # not a job shop: rules only, still feasible
    s2 = D.solve(q, budget_s=0.5, engine="heuristic-ts")
    assert_valid(q, s2)


def test_tabu_not_applied_with_deadlines_or_other_objectives():
    p = jsp(FT06)
    assert H.tabu_applicable(H.prepare(p))
    p2 = jsp(FT06, objective="sum_finish")
    assert not H.tabu_applicable(H.prepare(p2))
    p3 = jsp(FT06, horizon=100)
    assert not H.tabu_applicable(H.prepare(p3))


# ---------------------------------------------------------------- regressions (wOPT-D findings OPT-4/5/6)


ALL_ENGINES = ("heuristic", "heuristic-gt", "heuristic-ts", "cpsat-jobshop", "cpsat-jobshop-cold", "auto")


def test_opt4_zero_duration_task_holds_nothing_not_infeasible():
    p = SchedProblem(tasks=[Task(id="z", modes=[Mode(duration=0, demands={"M": 5})])],
                     resources=[Resource(id="M", capacity=1)])
    for e in ("heuristic", "heuristic-gt", "heuristic-ts"):
        sol = D.solve(p, budget_s=1, engine=e, workers=1)
        assert_valid(p, sol)
        assert (sol.status, sol.objective) == ("optimal", 0), e
    assert D.solve(p, engine="cpsat-jobshop").status == "unsupported"  # demand 5 is not job-shop structure


def test_heuristic_infeasible_only_with_a_sound_proof():
    # positive duration and demand above capacity in every mode: a real proof
    p = SchedProblem(tasks=[Task(id="a", modes=[Mode(duration=2, demands={"M": 2}), Mode(duration=1, demands={"M": 3})])],
                     resources=[Resource(id="M", capacity=1)])
    assert D.solve(p, engine="heuristic").status == "infeasible"
    q = SchedProblem(tasks=[Task(id="a", modes=[Mode(duration=2, demands={"M": 2}), Mode(duration=0, demands={"M": 3})])],
                     resources=[Resource(id="M", capacity=1)])
    sol = D.solve(q, engine="heuristic")
    assert_valid(q, sol)
    assert sol.status in ("optimal", "feasible") and sol.modes == {"a": 1}


def test_opt5_zero_duration_predecessor_on_same_machine():
    p = SchedProblem(tasks=[Task(id="t1", modes=[Mode(duration=1, demands={"M0": 1})]),
                            Task(id="t2", modes=[Mode(duration=0, demands={"M0": 1})])],
                     precedences=[Precedence(before="t2", after="t1")], resources=[Resource(id="M0", capacity=1)])
    for e in ALL_ENGINES:
        sol = D.solve(p, budget_s=1, engine=e, workers=1)
        assert_valid(p, sol)
        assert (sol.status, sol.objective) == ("optimal", 1), (e, sol.notes)


def test_opt6_multimode_chain_on_one_resource():
    p = SchedProblem(tasks=[Task(id="t0", modes=[Mode(duration=1, demands={"R0": 1})]),
                            Task(id="t3", modes=[Mode(duration=1, demands={"R0": 1}), Mode(duration=3, demands={"R0": 0})])],
                     precedences=[Precedence(before="t0", after="t3")], resources=[Resource(id="R0", capacity=1)])
    for e in ("heuristic", "heuristic-gt", "heuristic-ts", "auto"):
        sol = D.solve(p, budget_s=1, engine=e, workers=1)
        assert_valid(p, sol)
        assert sol.status in ("optimal", "feasible") and sol.objective == 2, (e, sol.notes)


def test_tabu_never_closes_a_cycle_when_a_job_revisits_a_machine():
    # job 0 visits m0 twice in a row; job 1 has zero-duration operations: swaps of adjacent critical
    # operations can close a cycle here, and must be rejected.
    jobs = [[(0, 3), (0, 2), (1, 1)], [(1, 0), (0, 0), (1, 4)], [(0, 2), (1, 2)]]
    p = jsp(jobs)
    ins = H.prepare(p)
    st, c, _ = H.tabu_search(ins, H.run_rules(ins)[0].starts, 5.0, seed=0, max_iter=500)
    ok, detail, obj = D.check(p, H.to_solution(p, ins, H.Cand("ts", st, c, True), "ts", []))
    assert ok and obj == c, detail
    for e in ALL_ENGINES:
        sol = D.solve(p, budget_s=1, engine=e, workers=1)
        assert_valid(p, sol)
        assert sol.status in ("optimal", "feasible"), (e, sol.notes)


@pytest.mark.parametrize("seed", range(40))
def test_fuzz_small_jobshops_with_zero_durations_agree_with_cold_cpsat(seed):
    rng = random.Random(1000 + seed)
    nm = rng.randint(1, 3)
    jobs = [[(rng.randrange(nm), rng.choice([0, 0, 1, 2, 5])) for _ in range(rng.randint(1, 4))]
            for _ in range(rng.randint(1, 4))]
    p = jsp(jobs)
    cold = D.solve(p, budget_s=10, engine="cpsat-jobshop-cold", workers=1, seed=seed)
    assert_valid(p, cold)
    assert cold.status == "optimal"
    for e in ("heuristic", "heuristic-gt", "heuristic-ts", "cpsat-jobshop"):
        sol = D.solve(p, budget_s=0.3 if e == "heuristic-ts" else 10, engine=e, workers=1, seed=seed)
        assert_valid(p, sol)
        assert sol.objective >= cold.objective and (sol.bound is None or sol.bound <= cold.objective), e
        if sol.status == "optimal":
            assert sol.objective == cold.objective, e


def test_opt7_derived_horizon_meets_contract_and_negative_max_lag_is_refused():
    # Contract (model.py, OPT-7): a derived horizon >= R + sum(max mode duration) + sum(max(0, min_lag))
    # + sum(max(0, -max_lag)).
    tasks = [Task(id="a", modes=[Mode(duration=3, demands={"M": 1})], release=2),
             Task(id="b", modes=[Mode(duration=2, demands={"M": 1}), Mode(duration=5, demands={"M": 1})]),
             Task(id="c", modes=[Mode(duration=4, demands={"M": 1})])]
    prec = [Precedence(before="a", after="b", min_lag=1), Precedence(before="b", after="c", max_lag=-3),
            Precedence(before="a", after="c", min_lag=-2, max_lag=7)]
    p = SchedProblem(tasks=tasks, precedences=prec, resources=[Resource(id="M", capacity=1)])
    formula = 2 + (3 + 5 + 4) + 1 + 3
    assert J._safe_horizon(p) >= formula
    # negative max lags (and lags in general) are outside job-shop structure: refused, never coerced
    for e in ("cpsat-jobshop", "cpsat-jobshop-cold"):
        sol = D.solve(p, budget_s=1, engine=e, workers=1)
        assert sol.status == "unsupported" and any("lag" in r for r in sol.unsupported), e
    for e in ("heuristic", "heuristic-gt", "heuristic-ts"):
        sol = D.solve(p, budget_s=1, engine=e, workers=1)
        assert sol.status == "unsupported" and any("max_lag" in r for r in sol.unsupported), e


def test_cold_horizon_is_the_contract_bound_for_jobshops():
    p = jsp([[(0, 3), (1, 2)], [(1, 2), (0, 4)]])
    for t in p.tasks[:1]:
        t.release = 4
    sol = D.solve(p, budget_s=5, engine="cpsat-jobshop-cold", workers=1)
    assert sol.horizon_used == 4 + 11 and sol.status == "optimal"
