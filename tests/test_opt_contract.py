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
