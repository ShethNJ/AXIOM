"""cpsat-rcpsp (OPT wave, worker B): hand instances with optima proved by hand, multi-mode trade-offs, max lags,
capacity traps, timeout incumbents, unsupported inputs. Every returned schedule passes dispatch.check."""
import random

import pytest

pytest.importorskip("ortools")

from cpath.engine.opt import dispatch as D  # noqa: E402
from cpath.engine.opt import rcpsp  # noqa: E402
from cpath.engine.opt.model import Mode, Precedence, Resource, SchedProblem, Task  # noqa: E402

W = 2  # CP-SAT workers in tests (the machine is shared)


def _t(tid, *modes, **kw):
    return Task(id=tid, modes=[Mode(duration=d, demands=dem) for d, dem in modes], **kw)


def _solve(p, budget=10.0, **kw):
    sol = D.solve(p, budget_s=budget, engine="cpsat-rcpsp", workers=W, **kw)
    if sol.status in ("optimal", "feasible"):
        assert sol.checked is True and D.check(p, sol)[0], sol.check_detail
        assert sol.solver.startswith("cpsat-rcpsp/")
    return sol


def test_registered_and_auto_dispatch():
    assert "cpsat-rcpsp" in D.solvers()
    p = SchedProblem(tasks=[_t("a", (3, {"R": 2})), _t("b", (2, {"R": 1}))], resources=[Resource(id="R", capacity=2)])
    sol = D.solve(p, budget_s=5, workers=W)  # not a job shop (capacity 2): auto picks cpsat-rcpsp
    assert sol.solver.startswith("cpsat-rcpsp") and sol.status == "optimal" and sol.objective == 5


def test_hand_makespan_optimum():
    # R cap 2: A(3, 2 units) -> D(4, 1 unit); B(2, 1), C(2, 1). Chain A-D = 7 = energy (6+2+2+4)/2 = 7, and
    # A, D, B || D, C || D meets it: optimum 7.
    p = SchedProblem(tasks=[_t("A", (3, {"R": 2})), _t("B", (2, {"R": 1})), _t("C", (2, {"R": 1})),
                            _t("D", (4, {"R": 1}))],
                     precedences=[Precedence(before="A", after="D")], resources=[Resource(id="R", capacity=2)])
    sol = _solve(p)
    assert (sol.status, sol.objective, sol.bound, sol.gap_proven) == ("optimal", 7, 7, 0.0)
    assert sol.warm_start == "sgs-lft"
    assert sol.notes[0].startswith("horizon 11 (derived")  # 0 release + 3 + 2 + 2 + 4, no lags
    # the checked warm start (LFT order: A, D, B, C -> 9) tightens the makespan horizon
    assert sol.horizon_used == 9 and any("tightened to 9" in n for n in sol.notes)
    assert _solve(p, warm_start=False).horizon_used == 11
    assert rcpsp.makespan_lower_bound(p) == 7


def test_hand_sum_finish_and_max_lateness():
    m = [Resource(id="M", capacity=1)]
    # one machine, weights 1: shortest processing time first -> finishes 1, 3, 6 = 10
    p = SchedProblem(tasks=[_t(i, (d, {"M": 1}), weight=1) for i, d in (("x", 3), ("y", 1), ("z", 2))],
                     resources=m, objective="sum_finish")
    sol = _solve(p)
    assert (sol.status, sol.objective) == ("optimal", 10) and sol.starts == {"y": 0, "z": 1, "x": 3}
    # weighted: w(x) = 10 puts x first: 3*10 + 4 + 6 = 40
    p.tasks[0].weight = 10
    assert _solve(p).objective == 40
    # earliest due date: X(2, due 2), Y(3, due 4) -> X then Y, lateness max(0, 1) = 1; a task without a due is free
    p = SchedProblem(tasks=[_t("X", (2, {"M": 1}), due=2), _t("Y", (3, {"M": 1}), due=4), _t("Z", (5, {"M": 1}))],
                     resources=m, objective="max_lateness")
    sol = _solve(p)
    assert (sol.status, sol.objective) == ("optimal", 1) and sol.starts["X"] == 0 and sol.starts["Y"] == 2
    # max_lateness with no due anywhere is 0 (production check's definition)
    p = SchedProblem(tasks=[_t("a", (2, {}))], objective="max_lateness")
    assert _solve(p).objective == 0


def test_release_deadline_and_zero_duration():
    p = SchedProblem(tasks=[_t("s", (0, {})), _t("a", (3, {"M": 1}), release=5, deadline=8),
                            _t("b", (4, {"M": 1})), _t("f", (0, {"M": 9}))],  # zero duration holds nothing
                     precedences=[Precedence(before="s", after="a"), Precedence(before="s", after="b"),
                                  Precedence(before="a", after="f"), Precedence(before="b", after="f")],
                     resources=[Resource(id="M", capacity=1)])
    sol = _solve(p)
    # a is pinned to [5, 8) by release + deadline; b fits in [0, 4) or [8, 12): optimum 8
    assert (sol.status, sol.objective) == ("optimal", 8) and sol.starts["a"] == 5 and sol.starts["b"] <= 1
    p.tasks[1].deadline = 7  # release 5 + 3 > 7
    sol = _solve(p)
    assert sol.status == "infeasible" and "deadline" in " ".join(sol.notes)


def test_multimode_tradeoff():
    # T1: fast and wide (2 days, 2 units) or slow and narrow (4 days, 1 unit); T2: 4 days, 1 unit; cap 2.
    # fast: T1 [0,2) then T2 [2,6) -> 6;   slow: both in parallel [0,4) -> 4 (optimal, mode 1)
    p = SchedProblem(tasks=[_t("T1", (2, {"R": 2}), (4, {"R": 1})), _t("T2", (4, {"R": 1}))],
                     resources=[Resource(id="R", capacity=2)])
    sol = _solve(p)
    assert (sol.status, sol.objective, sol.modes["T1"]) == ("optimal", 4, 1)
    # make T2 short: now the fast mode wins: T1 fast [0,2) then T2 [2,3) = 3 < slow 4
    p.tasks[1].modes[0].duration = 1
    sol = _solve(p)
    assert (sol.objective, sol.modes["T1"]) == (3, 0)
    # a mode demanding more than the capacity is never used, even when it is the shortest
    p = SchedProblem(tasks=[_t("T", (1, {"R": 3}), (5, {"R": 2}))], resources=[Resource(id="R", capacity=2)])
    sol = _solve(p)
    assert (sol.status, sol.objective, sol.modes["T"]) == ("optimal", 5, 1)


def test_multimode_brute_force_agreement():
    rng, seen = random.Random(3), set()
    for _ in range(12):
        tasks = [_t(f"t{i}", *[(rng.randint(1, 4), {"R": rng.randint(1, 4)}) for _ in range(rng.randint(1, 2))])
                 for i in range(5)]
        p = SchedProblem(tasks=tasks, resources=[Resource(id="R", capacity=3)],
                         precedences=[Precedence(before="t0", after="t3")])
        sol, best = _solve(p), _brute_makespan(p)
        seen.add(best is None)
        if best is None:  # some task has every mode wider than the capacity
            assert sol.status == "infeasible" and not sol.starts
        else:
            assert (sol.status, sol.objective) == ("optimal", best)
    assert seen == {True, False}


def _brute_makespan(p):
    """Exact for makespan on a tiny instance, independent of the solver: every mode assignment x every
    precedence-feasible priority list, each decoded by a serial schedule (the active schedules - which contain
    an optimum - are exactly the serial decodings of some list)."""
    import itertools

    cap = {r.id: r.capacity for r in p.resources}
    before = {(pr.before, pr.after) for pr in p.precedences}
    best = None
    for modes in itertools.product(*[t.modes for t in p.tasks]):
        if any(u > cap[r] for m in modes for r, u in m.demands.items()):
            continue
        md = {t.id: m for t, m in zip(p.tasks, modes)}
        for perm in itertools.permutations(md):
            pos = {x: k for k, x in enumerate(perm)}
            if any(pos[a] > pos[b] for a, b in before):
                continue
            use, fin = {}, {}
            for x in perm:
                t = max([0] + [fin[a] for a, b in before if b == x])
                d, dem = md[x].duration, md[x].demands
                while any(use.get((r, k), 0) + u > cap[r] for k in range(t, t + d) for r, u in dem.items()):
                    t += 1
                for k in range(t, t + d):
                    for r, u in dem.items():
                        use[(r, k)] = use.get((r, k), 0) + u
                fin[x] = t + d
            ms = max(fin.values())
            best = ms if best is None else min(best, ms)
    return best


def test_max_lag_binding_and_infeasible():
    # A(2) -> B(2) with lag in [0, 1]; C(3, released 2) on the same machine as B.
    # B at 2: [2,4), C [4,7) -> 7.  Putting C first [2,5) forces B >= 5 > A.finish + 1 unless A moves to [3,5)
    # (machine-free), then B [5,7)? No: B must start in [5, 6] after A [3,5) and C holds [2,5): B [5,7) -> 7 too.
    m = [Resource(id="M", capacity=1)]
    p = SchedProblem(tasks=[_t("A", (2, {})), _t("B", (2, {"M": 1})), _t("C", (3, {"M": 1}), release=2)],
                     precedences=[Precedence(before="A", after="B", max_lag=1)], resources=m)
    sol = _solve(p)
    assert (sol.status, sol.objective) == ("optimal", 7)
    gap = sol.starts["B"] - (sol.starts["A"] + 2)
    assert 0 <= gap <= 1
    # min_lag = max_lag pins the gap exactly
    p.precedences[0].min_lag = p.precedences[0].max_lag = 3
    sol = _solve(p)
    assert sol.starts["B"] - (sol.starts["A"] + 2) == 3
    # infeasible: A must finish exactly at 2 (release 1, deadline 2, duration 1), B must start at once
    # (max lag 0) but C occupies the machine over [2, 5) (release 2, deadline 5)
    p = SchedProblem(tasks=[_t("A", (1, {}), release=1, deadline=2), _t("B", (1, {"M": 1})),
                            _t("C", (3, {"M": 1}), release=2, deadline=5)],
                     precedences=[Precedence(before="A", after="B", max_lag=0)], resources=m)
    sol = _solve(p)
    assert sol.status == "infeasible" and not sol.starts
    assert "within the derived horizon" in " ".join(sol.notes)  # honest scope with max lags


def test_capacity_violation_trap():
    p = SchedProblem(tasks=[_t("big", (2, {"R": 3})), _t("ok", (1, {"R": 1}))], resources=[Resource(id="R", capacity=2)])
    sol = _solve(p)
    assert sol.status == "infeasible" and not sol.starts
    assert "big" in " ".join(sol.notes) and "capacity 2" in " ".join(sol.notes)
    p = SchedProblem(tasks=[_t("m", (2, {"R": 3}), (4, {"R": 5}))], resources=[Resource(id="R", capacity=2)])
    sol = _solve(p)
    assert sol.status == "infeasible" and "every mode" in " ".join(sol.notes)
    # a resource of capacity 0 is fine for tasks that do not use it
    p = SchedProblem(tasks=[_t("a", (2, {"R": 0}))], resources=[Resource(id="R", capacity=0)])
    assert _solve(p).status == "optimal"


def _random_rcpsp(n=120, seed=7, nres=4, cap=6):
    rng = random.Random(seed)
    tasks = [_t(f"t{i}", (rng.randint(1, 10), {f"r{k}": rng.randint(0, 4) for k in range(nres)})) for i in range(n)]
    prec = [Precedence(before=f"t{j}", after=f"t{i}") for i in range(1, n)
            for j in rng.sample(range(i), min(i, rng.randint(0, 2)))]
    return SchedProblem(tasks=tasks, precedences=prec, resources=[Resource(id=f"r{k}", capacity=cap) for k in range(nres)])


def test_timeout_returns_checked_incumbent_with_bound():
    p = _random_rcpsp()
    sol = _solve(p, budget=0.0)  # no search time: the (checked) warm start or a CP-SAT incumbent
    assert sol.status == "feasible" and sol.checked
    assert sol.bound is not None and sol.bound <= sol.objective and sol.bound >= rcpsp.makespan_lower_bound(p)
    assert sol.gap_proven == round((sol.objective - sol.bound) / sol.objective, 6)
    assert any("optimality not proved" in n for n in sol.notes)
    if sol.fallback is not None:  # CP-SAT had nothing yet: the SGS incumbent is labelled as such
        assert sol.fallback == "sgs-lft" and any("warm-start schedule" in n for n in sol.notes)
    assert sol.first_solution_s is not None and sol.deterministic_time is not None
    sol2 = _solve(p, budget=1.0)
    assert sol2.status in ("feasible", "optimal") and sol2.objective <= sol.objective


def test_cold_variant_uses_no_heuristic():
    p = _random_rcpsp(n=40, seed=2)
    cold = D.solve(p, budget_s=5, engine="cpsat-rcpsp-cold", workers=W)
    assert cold.solver.startswith("cpsat-rcpsp-cold/") and cold.warm_start is None and cold.fallback is None
    assert cold.horizon_used == rcpsp.derive_horizon(p) and cold.checked
    assert not any("tightened" in n for n in cold.notes)
    assert cold.first_solution_s is not None and cold.deterministic_time is not None
    warm = _solve(p, budget=5)
    assert warm.warm_start == "sgs-lft" and warm.horizon_used <= cold.horizon_used
    # no budget and no heuristic: nothing to return, and nothing is pretended
    big = _random_rcpsp()
    sol = D.solve(big, budget_s=0.0, engine="cpsat-rcpsp-cold", workers=W)
    assert sol.status in ("unknown", "feasible") and sol.fallback is None
    if sol.status == "unknown":
        assert not sol.starts


def test_sgs_is_feasible_on_its_own():
    p = _random_rcpsp(n=60, seed=1)
    starts, modes = rcpsp.serial_sgs(p)
    from cpath.engine.opt.model import SchedSolution

    ok, why, obj = D.check(p, SchedSolution(status="feasible", starts=starts, modes=modes))
    assert ok, why
    assert obj >= rcpsp.makespan_lower_bound(p)


@pytest.mark.parametrize("bad, why", [
    (dict(tasks=[_t("a", (1, {"X": 1}))]), "undeclared resource X"),
    (dict(tasks=[_t("a", (1, {}))], precedences=[Precedence(before="a", after="zz")]), "unknown task"),
    (dict(tasks=[_t("a", (1, {})), _t("a", (2, {}))]), "duplicate task ids"),
    (dict(tasks=[_t("a", (1, {"R": -1}))], resources=[Resource(id="R", capacity=1)]), "negative demand"),
    (dict(tasks=[_t("a", (1, {}))], resources=[Resource(id="R", capacity=1), Resource(id="R", capacity=2)]),
     "duplicate resource ids"),
])
def test_unsupported_inputs_are_refused_not_guessed(bad, why):
    sol = _solve(SchedProblem(**bad))
    assert sol.status == "unsupported" and not sol.starts and any(why in u for u in sol.unsupported)


def test_given_horizon_is_respected():
    p = SchedProblem(tasks=[_t("a", (3, {"M": 1})), _t("b", (3, {"M": 1}))], resources=[Resource(id="M", capacity=1)],
                     horizon=5)
    sol = _solve(p)
    assert sol.status == "infeasible" and sol.horizon_used == 5 and "given horizon" in " ".join(sol.notes)
    p.horizon = 6
    assert _solve(p).objective == 6


def test_empty_problem():
    sol = _solve(SchedProblem(tasks=[]))
    assert sol.status == "optimal" and sol.objective == 0


@pytest.mark.parametrize("engine", ["cpsat-rcpsp", "cpsat-rcpsp-cold"])
@pytest.mark.parametrize("budget", [0.0, 0.001])
def test_bound_is_never_a_default_zero(engine, budget):
    """OPT-3 (wOPT-D): with no proof, the bound is CP-SAT's proved bound or a sound derived one - never 0 by
    default (lateness can be negative)."""
    p = SchedProblem(tasks=[_t("a", (1, {}), due=5)], objective="max_lateness")
    sol = D.solve(p, budget_s=budget, engine=engine, workers=W)
    assert sol.bound is None or sol.bound <= -4
    if sol.objective is not None:
        assert sol.objective == -4 and sol.bound <= sol.objective
    assert rcpsp.lower_bound(p) == -4
    # every objective, on an instance CP-SAT cannot finish in that budget
    for obj in ("makespan", "max_lateness", "sum_finish"):
        q = _random_rcpsp(n=80, seed=11).model_copy(deep=True)
        q.objective = obj
        for k, t in enumerate(q.tasks):
            t.due, t.weight = 40 + 3 * k, 1 + k % 3
        sol = D.solve(q, budget_s=budget, engine=engine, workers=W)
        lb = rcpsp.lower_bound(q)
        if sol.status == "optimal":
            assert sol.bound == sol.objective
        elif sol.bound is not None:
            assert lb <= sol.bound and (sol.objective is None or sol.bound <= sol.objective), (obj, sol)
        if sol.status in ("feasible", "unknown"):
            assert sol.bound is not None and sol.bound >= lb  # the sound derived bound is always available here


def test_lower_bound_per_objective_by_hand():
    # a(2) -> b(3), b released at 4: earliest finishes a 2, b 7
    p = SchedProblem(tasks=[_t("a", (2, {}), due=1, weight=2), _t("b", (3, {}), release=4, due=10, weight=1)],
                     precedences=[Precedence(before="a", after="b")])
    assert rcpsp.lower_bound(p) == 7
    p.objective = "max_lateness"
    assert rcpsp.lower_bound(p) == max(2 - 1, 7 - 10) == 1  # max, not min
    p.objective = "sum_finish"
    assert rcpsp.lower_bound(p) == 2 * 2 + 7


# --------------------------------------------------------------------------- OPT-7: negative max lags


@pytest.mark.parametrize("engine", ["cpsat-rcpsp", "cpsat-rcpsp-cold", "auto"])
@pytest.mark.parametrize("objective", ["makespan", "sum_finish", "max_lateness"])
def test_negative_max_lag_minimal(engine, objective):
    """OPT-7 (wOPT-D): t1 -> t0 with lag in [-6, -2] forces t1 to finish >= 2 after t0 starts: optimum 2, not
    "infeasible" (the derived horizon must count the idle time a negative max lag forces)."""
    p = SchedProblem(tasks=[_t("t0", (0, {}), weight=1, due=0), _t("t1", (0, {}), weight=1, due=0)],
                     precedences=[Precedence(before="t1", after="t0", min_lag=-6, max_lag=-2)], objective=objective)
    sol = D.solve(p, budget_s=5, engine=engine, workers=W)
    assert sol.status == "optimal" and sol.starts == {"t0": 0, "t1": 2} and sol.checked
    assert sol.objective == 2 and sol.horizon_used >= 2
    assert rcpsp.derive_horizon(p) == 2


def _grid_optima(p, grid):
    """Exact by enumeration (independent of the solver): every mode choice x every integer start in [0, grid),
    feasibility by the production check; returns {objective: optimum} or None if nothing is feasible."""
    import itertools

    from cpath.engine.opt.model import SchedSolution

    best: dict = {}
    ids = [t.id for t in p.tasks]
    for modes in itertools.product(*[range(len(t.modes)) for t in p.tasks]):
        md = dict(zip(ids, modes))
        for starts in itertools.product(range(grid), repeat=len(ids)):
            st = dict(zip(ids, starts))
            if not D.check(p, SchedSolution(status="feasible", starts=st, modes=md))[0]:
                continue
            fin = {t.id: st[t.id] + t.modes[md[t.id]].duration for t in p.tasks}
            vals = {"makespan": max(fin.values()),
                    "sum_finish": sum(t.weight * fin[t.id] for t in p.tasks if t.weight > 0),
                    "max_lateness": max(fin[t.id] - t.due for t in p.tasks if t.due is not None)}
            for k, v in vals.items():
                best[k] = v if k not in best else min(best[k], v)
    return best or None


def test_negative_max_lags_random_sweep_against_enumeration():
    """OPT-7 sweep: generalised precedences with negative max lags, releases and hard deadlines; both engines
    (the warm one also tightens the makespan horizon to its checked SGS makespan) must match the enumeration."""
    rng, grid, seen = random.Random(70), 18, {"feasible": 0, "infeasible": 0, "negative": 0}
    for _ in range(40):
        n = 3
        tight = rng.random() < .5  # short tasks, no releases, strongly negative lags: little slack in the horizon
        tasks = [_t(f"t{i}", *[(rng.randint(0, 1 if tight else 3), {"M": rng.randint(0, 1)})
                               for _ in range(1 + (i == 0 and rng.random() < .4))],
                    release=0 if tight else rng.randint(0, 2), weight=rng.randint(0, 2), due=rng.randint(0, 6),
                    deadline=rng.choice([None, None, rng.randint(2, 12)]))
                 for i in range(n)]
        precs = []
        for _ in range(rng.randint(1, 3)):
            a, b = rng.sample(range(n), 2)
            lo = rng.randint(-7, -2) if tight else rng.randint(-4, 2)
            precs.append(Precedence(before=f"t{a}", after=f"t{b}", min_lag=lo,
                                    max_lag=None if rng.random() < .2 else lo + rng.randint(0, 3)))
        p = SchedProblem(tasks=tasks, precedences=precs, resources=[Resource(id="M", capacity=1)])
        need = (max(t.release for t in tasks) + sum(max(m.duration for m in t.modes) for t in tasks)
                + sum(max(0, x.min_lag) for x in precs) + sum(max(0, -x.max_lag) for x in precs if x.max_lag is not None))
        if need >= grid:  # the enumeration grid must cover the proven horizon bound (model.py)
            continue
        assert rcpsp.derive_horizon(p) >= need
        seen["negative"] += any(x.max_lag is not None and x.max_lag < 0 for x in precs)
        opt = _grid_optima(p, grid)
        for obj in ("makespan", "sum_finish", "max_lateness"):
            q = p.model_copy(update={"objective": obj})
            for engine in ("cpsat-rcpsp", "cpsat-rcpsp-cold"):
                sol = D.solve(q, budget_s=5, engine=engine, workers=W)
                if opt is None:
                    assert sol.status == "infeasible", (engine, obj, q)
                else:
                    assert (sol.status, sol.objective) == ("optimal", opt[obj]), (engine, obj, q, sol)
                    assert sol.checked
        seen["infeasible" if opt is None else "feasible"] += 1
    assert seen["feasible"] >= 10 and seen["infeasible"] >= 3 and seen["negative"] >= 10, seen
