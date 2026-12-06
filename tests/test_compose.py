"""Composable job language: unseen combinations of primitives compile to typed programs, every primitive
gets an independent checker, and anything the engines cannot honour is handed to a human."""
from cpath import registry
from cpath.dispatch import do_job
from cpath.ir.compile import NeedsHuman, compile as ir_compile
from cpath.project import load_project
from cpath.schemas import Buffer, Budget, Deadline, DelayCost, Probability, Scope

S = load_project()


def _types(p):
    return {c.type: c for c in p.constraints}


def test_probability_budget_scope_compose():
    p = ir_compile("Get Hall 2 energized on time with 90% confidence for under $30k", S)
    c = _types(p)
    assert p.objective == "max_p_on_time"
    assert isinstance(c["probability"], Probability) and c["probability"].minimum == 0.9
    assert isinstance(c["budget"], Budget) and c["budget"].max_usd == 30000  # 90% is not read as a budget
    assert isinstance(c["deadline"], Deadline) and c["deadline"].milestone == "ENERGIZE-H2"


def test_delay_cost_is_not_read_as_budget():
    p = ir_compile("Recover Hall 2 energization; delays cost $20k per day; spend at most $15,000", S)
    c = _types(p)
    assert p.objective == "min_expected_loss"
    assert c["delay_cost"].usd_per_day == 20000
    assert c["budget"].max_usd == 15000


def test_buffer_tightens_the_deadline():
    p = ir_compile("Find the cheapest way to energize Hall 2 with a 2-day buffer", S)
    c = _types(p)
    assert isinstance(c["buffer"], Buffer) and c["buffer"].days == 2
    assert c["deadline"].day == 95 - 2


def test_ask_job():
    p = ir_compile("What should I ask before spending on Hall 2 energization? Delays cost $25k per day", S)
    assert p.objective == "rank_risks"
    assert _types(p)["delay_cost"].usd_per_day == 25000


def test_buffer_job_end_to_end_is_checked():
    env = do_job("Find the cheapest way to energize Hall 2 with a 2-day buffer", S)
    names = {v.check for v in env.checks}
    assert "buffer" in names and "deadline" in names
    buf = next(v for v in env.checks if v.check == "buffer")
    # whatever the engine returns, the buffer verdict and needs_human must agree
    assert env.needs_human or buf.passed


def test_every_primitive_type_has_a_checker():
    registry.load_plugins()
    for t in ("deadline", "budget", "contact_policy", "approval_required", "scope", "buffer", "delay_cost"):
        assert t in registry.CHECKERS, t


def test_still_hands_off_unknown():
    try:
        ir_compile("Book the crane for Tuesday", S)
        assert False
    except NeedsHuman:
        pass
