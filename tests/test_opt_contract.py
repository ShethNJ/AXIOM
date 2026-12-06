"""OPT wave contract (H1): the shared problem model and the production check behave as documented."""
from cpath.engine.opt import dispatch as D
from cpath.engine.opt.model import Mode, Precedence, Resource, SchedProblem, SchedSolution, Task


def _p(**kw):
    return SchedProblem(tasks=[Task(id="a", modes=[Mode(duration=3, demands={"M": 1})]),
                               Task(id="b", modes=[Mode(duration=2, demands={"M": 1})])],
                        resources=[Resource(id="M", capacity=1)], precedences=[Precedence(before="a", after="b")], **kw)


def test_jobshop_detection_and_check():
    p = _p()
    assert D.is_jobshop(p)
    assert D.check(p, SchedSolution(status="feasible", starts={"a": 0, "b": 3})) == (True, "ok", 5)
    ok, why, _ = D.check(p, SchedSolution(status="feasible", starts={"a": 0, "b": 1}))
    assert not ok and "lag" in why
    q = SchedProblem(tasks=p.tasks, resources=p.resources)  # no precedence: overlap must fail on capacity
    ok, why, _ = D.check(q, SchedSolution(status="feasible", starts={"a": 0, "b": 1}))
    assert not ok and "capacity" in why


def test_unknown_engine_is_unsupported_not_a_guess():
    sol = D.solve(_p(), engine="no-such-solver")
    assert sol.status == "unsupported" and sol.unsupported


def test_horizon_enforced_and_zero_demand_ignored():
    """OPT-1/OPT-2 (wOPT-D): a finish past the stated horizon fails the check; a 0-unit demand on an undeclared
    resource holds nothing."""
    p = _p(horizon=4)
    p.precedences = []
    ok, why, _ = D.check(p, SchedSolution(status="feasible", starts={"a": 0, "b": 4}))
    assert not ok and "horizon" in why
    q = SchedProblem(tasks=[Task(id="a", modes=[Mode(duration=2, demands={"M": 1, "Q": 0})]),
                            Task(id="b", modes=[Mode(duration=2, demands={"M": 1})])],
                     resources=[Resource(id="M", capacity=1)])
    assert D.check(q, SchedSolution(status="feasible", starts={"a": 0, "b": 2}))[0]


def test_solution_carries_solver_effort_fields():
    sol = SchedSolution(status="unknown", deterministic_time=1.5, first_solution_s=0.2, fallback="heuristic-gt")
    assert sol.deterministic_time == 1.5 and sol.fallback == "heuristic-gt"


def test_dispatcher_drops_a_bound_above_the_objective():
    """OPT-3 safety net (wOPT-D): a 'lower bound' above the checked objective is not a bound; it is dropped and any
    optimality claim withdrawn."""
    p = SchedProblem(tasks=[Task(id="a", modes=[Mode(duration=1)], due=5)], objective="max_lateness")
    D.register("_test_bad_bound", lambda prob, b, w, s, ws: SchedSolution(status="optimal", starts={"a": 0},
                                                                          objective=-4, bound=0))
    sol = D.solve(p, engine="_test_bad_bound")
    assert sol.objective == -4 and sol.bound is None and sol.status == "feasible"
    assert any("not a valid lower bound" in n for n in sol.notes)
    D._SOLVERS.pop("_test_bad_bound")
