from __future__ import annotations

import pytest

from cpath.ir.compile import NeedsHuman, compile, compile_or_needs_human, typecheck
from cpath.schemas import (
    Activity, ApprovalRequired, Budget, ContactPolicy, Deadline, Duration, Milestone, ProjectState, Scope, Submittal,
)


def _state():
    acts = [Activity(id=i, name=n, package=p, duration=Duration(nominal_days=5)) for i, n, p in [
        ("SUB-SWGR-SD-REV", "Engineer review: 480 V switchgear shop drawings", "switchgear"),
        ("SWGR-FAB", "480 V switchgear fabrication", "switchgear"),
        ("ENERGIZE-H2", "Hall 2 energization and commissioning", "electrical"),
    ]]
    return ProjectState(project_id="alpha", name="Project Alpha", day0_date="2026-12-07", activities=acts,
                        milestones=[Milestone(id="ENERGIZE-H2", name="Hall 2 energization", activity="ENERGIZE-H2",
                                              required_day=95)],
                        submittals=[Submittal(id="SUB-SWGR-SD", title="480 V switchgear shop drawings",
                                              package="switchgear", vendor="N", vendor_email="n@x.test",
                                              due_day=-12, status="open", gates_activity="SUB-SWGR-SD-REV")])


@pytest.mark.parametrize("text,days", [
    ("Chase every submittal more than a week late", 7),
    ("chase all submittals that are more than 1 week late", 7),
    ("Follow up on every submittal over 10 days late", 10),
    ("Chase submittals more than two weeks overdue", 14),
])
def test_chase(text, days):
    p = compile(text)
    assert p.objective == "chase" and p.compiler == "rules"
    pol = next(c for c in p.constraints if isinstance(c, ContactPolicy))
    assert pol.rule == "all_overdue" and pol.overdue_days == days
    assert any(isinstance(c, ApprovalRequired) and c.action_kind == "send_email" for c in p.constraints)


def test_chase_job_id_is_stable():
    assert compile("Chase every submittal more than a week late").job_id == \
        compile("chase every  submittal more than a week late").job_id


def test_order_job():
    p = compile("Get the 480 V switchgear package for Project Alpha ordered by 2027-03-15 within budget $50k")
    assert p.objective == "min_cost"
    dl = next(c for c in p.constraints if isinstance(c, Deadline))
    assert dl.milestone == "SWGR-ORDER" and dl.day == 98  # 2027-03-15 - 2026-12-07
    assert next(c for c in p.constraints if isinstance(c, Budget)).max_usd == 50_000
    assert next(c for c in p.constraints if isinstance(c, Scope)).packages == ["480 v switchgear"]
    assert any(isinstance(c, ApprovalRequired) and c.action_kind == "place_order" for c in p.constraints)


def test_order_job_paraphrase_dates_and_money():
    p = compile("Order the switchgear by 15 March 2027, max $50,000")
    assert next(c for c in p.constraints if isinstance(c, Deadline)).day == 98
    assert next(c for c in p.constraints if isinstance(c, Budget)).max_usd == 50_000
    p = compile("Procure the transformer by March 1, 2027 with a budget of USD 1.2M")
    assert next(c for c in p.constraints if isinstance(c, Deadline)).milestone == "XFMR-ORDER"
    assert next(c for c in p.constraints if isinstance(c, Budget)).max_usd == 1_200_000


def test_order_job_with_placeholder_budget_needs_human():
    with pytest.raises(NeedsHuman, match="budget"):
        compile("Get the 480 V switchgear package for Project Alpha ordered by 2027-03-15 within budget X")


@pytest.mark.parametrize("text", ["What is late?", "Why is Hall 2 late?", "diagnose the schedule",
                                  "What's driving the Hall 2 energization slip?"])
def test_diagnose(text):
    assert compile(text).objective == "diagnose_only"


def test_diagnose_scope_hall():
    p = compile("Why is Hall 2 late?")
    assert p.constraints == [Scope(halls=["Hall 2"])]


@pytest.mark.parametrize("text", ["", "Write me a poem about concrete", "Order lunch for the team by Friday",
                                  "Chase the submittals"])
def test_not_understood_needs_human(text):
    env = compile_or_needs_human(text)
    assert env.needs_human and env.reason and env.analyzer == "ir:compile"


def test_envelope_ok():
    env = compile_or_needs_human("Chase every submittal more than a week late")
    assert not env.needs_human and env.result["objective"] == "chase"


def test_typecheck_against_state():
    s = _state()
    assert typecheck(compile("Get the 480 V switchgear ordered by 2027-03-15 within budget $50k"), s) == []
    assert typecheck(compile("Why is Hall 2 late?"), s) == []
    env = compile_or_needs_human("Why is Hall 7 late?", s)
    assert env.needs_human and "Hall 7" in env.reason
    env = compile_or_needs_human("Order the generator by 2027-02-01 under $10k", s)
    assert env.needs_human and "GEN-ORDER" in env.reason
