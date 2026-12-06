import tempfile

from cpath.dispatch import do_job
from cpath.project import load_project


def _state():
    return load_project()


def test_kaya_chase_job_waits_for_approval_and_checks_policy():
    with tempfile.TemporaryDirectory() as d:
        env = do_job("Chase every submittal more than a week late", _state(), store_dir=d)
    assert env.analyzer == "job:chase"
    assert env.result["program"]["objective"] == "chase"
    assert env.result["at_risk_count"] == 3
    assert any(v.check.startswith("contact_policy") or "contact" in v.check for v in env.checks)
    assert env.result["contacts_made"] == 0  # nothing sent before approval


def test_diagnose_job_routes_to_engine():
    env = do_job("Why is Hall 2 late?", _state())
    assert env.analyzer == "diagnose"
    assert env.result["milestones"][0]["slip_days"] == 7


def test_unknown_job_needs_human_not_guess():
    env = do_job("Book the crane for Tuesday and buy lunch for the crew", _state())
    assert env.needs_human is True and env.reason


def test_kaya_literal_budget_x_needs_human():
    env = do_job("Get the 480 V switchgear package for Project Alpha ordered by 2027-03-15 within budget X", _state())
    assert env.needs_human is True


def test_unknown_milestone_needs_human_not_crash():
    """Kaya 1.2 on Alpha: the SWGR-ORDER pseudo-milestone is typechecked and routed to procurement since wF; Alpha
    has no quotations, so the job is handed to a human with that reason (never a crash, never a guessed order)."""
    env = do_job("Get the 480 V switchgear package for Project Alpha ordered by 2027-03-15 within budget $50k", _state())
    assert env.needs_human is True and ("milestone" in env.reason or "no quotations" in env.reason)
