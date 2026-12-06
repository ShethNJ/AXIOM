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
    assert p.objective == "select_quote"  # v2: buying a package = choosing among its quotations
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


# --------------------------------------------------------------------------- recovery (min_cost on a milestone)


@pytest.mark.parametrize("text,budget", [
    ("Find the cheapest way to get Hall 2 energized on time", None),
    ("Recover Hall 2 energization for under $15,000", 15_000),
    ("What's the cheapest fix to hit the Hall 2 date within budget $20k", 20_000),
    ("How do we get back on schedule for Hall 2?", None),
    ("Find the cheapest way to get Hall 2 energized on time within budget $15,000", 15_000),
])
def test_recovery_with_state(text, budget):
    p = compile(text, _state())
    assert p.objective == "min_cost"
    dl = next(c for c in p.constraints if isinstance(c, Deadline))
    assert (dl.milestone, dl.day) == ("ENERGIZE-H2", 95)
    b = [c.max_usd for c in p.constraints if isinstance(c, Budget)]
    assert b == ([] if budget is None else [budget])
    assert Scope(halls=["Hall 2"]) in p.constraints


def test_recovery_without_state_only_when_hall2_energization_named():
    p = compile("Find the cheapest way to get Hall 2 energized on time")
    dl = next(c for c in p.constraints if isinstance(c, Deadline))
    assert (dl.milestone, dl.day) == ("ENERGIZE-H2", 95)
    with pytest.raises(NeedsHuman, match="milestone"):
        compile("How do we get back on schedule for Hall 2?")


@pytest.mark.parametrize("text,match", [
    ("Find the cheapest way to finish on time", "which milestone"),
    ("Recover Hall 2 energization within budget", "no amount"),
    ("Recover Hall 7 for under $5k", "no project milestone"),
])
def test_recovery_missing_or_ambiguous_needs_human(text, match):
    with pytest.raises(NeedsHuman, match=match):
        compile(text, _state())


def test_recovery_two_matching_milestones_needs_human():
    s = _state()
    s.milestones.append(Milestone(id="ENERGIZE-H2-B", name="Hall 2 energization (phase B)", activity="ENERGIZE-H2",
                                  required_day=120))
    with pytest.raises(NeedsHuman, match="more than one"):
        compile("Recover Hall 2 energization for under $15,000", s)


@pytest.mark.parametrize("text", ["What's driving the Hall 2 delay?", "Which item is making Hall 2 late?",
                                  "Why is Hall 2 behind?"])
def test_more_diagnose_phrasings(text):
    p = compile(text, _state())
    assert p.objective == "diagnose_only" and p.constraints == [Scope(halls=["Hall 2"])]


def test_scope_checker():
    from cpath.checkers.policy_checks import check_scope

    s = _state()
    assert check_scope(Scope(halls=["Hall 2"]), s, {"milestone_id": "ENERGIZE-H2"}).passed
    assert check_scope(Scope(halls=["Hall 2"]), s, {"milestones": [{"milestone_id": "ENERGIZE-H2"}]}).passed
    assert not check_scope(Scope(halls=["Hall 3"]), s, {"milestone_id": "ENERGIZE-H2"}).passed
    assert check_scope(Scope(packages=["480 v switchgear"]), s, {}).passed


def test_stated_deadline_overrides_contract_day():
    """'by day 100' is the job's deadline, not the milestone's contract day (wG finding); two deadlines -> ask."""
    from cpath.ir.compile import compile_or_needs_human
    from cpath.project import load_project

    s = load_project()

    def deadline(text):
        env = compile_or_needs_human(text, s)
        assert not env.needs_human, env.reason
        return [c for c in env.result["constraints"] if c.get("type") == "deadline"][0]["day"]

    contract = deadline("Recover Hall 2 energization at minimum cost")
    assert deadline("Recover Hall 2 energization by day 100 at minimum cost") == 100
    assert deadline("Recover Hall 2 energization by day 90 at minimum cost") == 90
    assert contract != 100
    env = compile_or_needs_human("Recover Hall 2 energization by day 100 and before day 98", s)
    assert env.needs_human and "more than one deadline" in env.reason
