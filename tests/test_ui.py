"""Decision Card rendering with stub envelopes (no engine/runtime needed)."""
from __future__ import annotations

from cpath.schemas import (Activity, Certificate, Constraint, DiagnoseResult, Document, Duration, Envelope, Lever,
                           LeverEffect, Milestone, MilestoneStatus, ModelUsage, ProjectState, RecoverResult,
                           RecoveryPlan, ScheduleRow, SourceRef, Submittal, Verdict)
from cpath.ui.render import TITLE, extract_displayed_numbers, render_page

TEXT = "Switchgear fabrication takes 8 weeks after approved drawings. <script>alert(1)</script>"


def _state() -> ProjectState:
    acts = [Activity(id=i, name=n, duration=Duration(nominal_days=d)) for i, n, d in [
        ("SUB-SWGR-SD-REV", "Review shop drawings", 10), ("SWGR-FAB", "Fabrication <b>", 56),
        ("ENERGIZE-H2", "Hall 2 energization", 7), ("UPS-FAB", "UPS manufacturing", 30)]]
    return ProjectState(
        project_id="alpha", name="Project Alpha (synthetic)", day0_date="2026-12-07",
        documents=[Document(doc_id="D-SWGR-01", kind="email", sender="v@x", sent_day=-5, text=TEXT)],
        activities=acts,
        milestones=[Milestone(id="ENERGIZE-H2", name="Hall 2 energization", activity="ENERGIZE-H2", required_day=95)],
        levers=[Lever(id="L-UPS-AIR", name="Air-freight the UPS", kind="shorten", target="UPS-FAB", effect_days=12,
                      cost_usd=40000, valid_until_day=10),
                Lever(id="L-SD-FAST", name="Expedited review", kind="shorten", target="SUB-SWGR-SD-REV",
                      effect_days=4, cost_usd=2500)],
        submittals=[Submittal(id="SUB-SWGR-SD", title="Shop drawings", package="swgr", vendor="Northbridge",
                              vendor_email="n@x", due_day=-12, status="open", gates_activity="SUB-SWGR-SD-REV"),
                    Submittal(id="SUB-UPS", title="UPS", package="ups", vendor="Halden", vendor_email="h@x",
                              due_day=-30, status="approved", gates_activity="UPS-FAB")],
    )


def _envelopes() -> dict[str, Envelope]:
    src = SourceRef(doc_id="D-SWGR-01", start=0, end=len(TEXT), quote=TEXT)
    chain = [Constraint(kind="duration", frm="SWGR-FAB.s", to="SWGR-FAB.f", weight=56,
                        description="SWGR-FAB lasts 56 days", sources=[src]),
             Constraint(kind="precedence", frm="SWGR-FAB.f", to="ENERGIZE-H2.s", weight=0,
                        description="energization after fabrication <&>")]
    cert = Certificate(kind="infeasible", claim="cycle sums to -7", constraints=chain, total=-7)
    diag = DiagnoseResult(
        milestones=[MilestoneStatus(milestone_id="ENERGIZE-H2", required_day=95, earliest_day=102, slip_days=7,
                                    feasible=False, binding_chain=chain, certificate=cert)],
        schedule=[ScheduleRow(activity_id="SUB-SWGR-SD-REV", name="Review", es=0, ef=10, ls=-7, lf=3, total_float=-7),
                  ScheduleRow(activity_id="UPS-FAB", name="UPS", es=0, ef=30, ls=30, lf=60, total_float=30)])
    rec = RecoverResult(
        milestone_id="ENERGIZE-H2", slip_days=7,
        effects=[LeverEffect(lever_id="L-UPS-AIR", name="Air-freight the UPS", cost_usd=40000, days_gained=0,
                             zero_impact=True, reason="UPS chain has +30 days float"),
                 LeverEffect(lever_id="L-SD-FAST", name="Expedited review", cost_usd=2500, days_gained=3,
                             zero_impact=False, reason="coordination study becomes binding")],
        best_plan=RecoveryPlan(lever_ids=["L-SD-FAST"], cost_usd=13000, new_earliest_day=95, feasible=True,
                               certificate=Certificate(kind="feasible", claim="schedule meets day 95")))
    chase = {"chased": [{"submittal_id": "SUB-SWGR-SD", "vendor": "Northbridge", "days_late": 12, "at_risk": True,
                         "float": -7, "state": "awaiting_approval"}],
             "skipped": [{"submittal_id": "SUB-UPS", "reason": "approved"}],
             "at_risk_count": 1, "contacts_made": 0, "invalidated_approvals": [],
             "recommendation": "Approve the chase <now>"}
    return {
        "diagnose": Envelope(run_id="r-diag", analyzer="diagnose", result=diag.model_dump(), sources=[src],
                             checks=[Verdict(check="certificate_checker", passed=True)]),
        "recover": Envelope(run_id="r-rec", analyzer="recover", result=rec.model_dump(),
                            usage=[ModelUsage(model="stub-model", tokens_in=10, tokens_out=5, latency_ms=12)]),
        "job:chase": Envelope(run_id="r-job", analyzer="job:chase", result=chase, needs_human=True,
                              reason="waiting for approval"),
    }


def test_all_panels_render_and_escape():
    page = render_page(_envelopes(), _state(), None)
    assert f"<title>{TITLE}</title>" in page
    for pid in ("panel-status", "panel-why", "panel-spend", "panel-act"):
        assert f'id="{pid}"' in page
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "quote not found in source" not in page
    assert "<&>" not in page and "Approve the chase &lt;now&gt;" in page
    assert "ZERO-IMPACT" in page and "synthetic data" in page
    assert "Needs a human" in page
    assert "stub-model" in page
    assert 'id="displayed-numbers"' in page


def test_displayed_numbers_block():
    nums = extract_displayed_numbers(render_page(_envelopes(), _state()))
    assert nums["status.earliest_day"] == 102
    assert nums["status.slip_days"] == 7
    assert nums["status.feasible"] is False
    assert nums["status.required_date"] == "12 March 2027"
    assert nums["float.SUB-SWGR-SD-REV"] == -7 and nums["float.UPS-FAB"] == 30
    assert nums["why.certificate_total"] == -7 and nums["why.verified"] is True
    assert nums["spend.L-UPS-AIR.days_gained"] == 0 and nums["spend.L-UPS-AIR.zero_impact"] is True
    assert nums["spend.best_plan.cost_usd"] == 13000
    assert nums["act.chased_count"] == 1 and nums["act.at_risk"] == ["SUB-SWGR-SD"]
    assert nums["act.skipped"] == ["SUB-UPS"]


def test_missing_analyzer_panel_omitted():
    envs = _envelopes()
    del envs["job:chase"]
    page = render_page(envs, _state(), {"unavailable": {"chase job": "cpath.runtime.jobs not found"}})
    assert 'id="panel-act"' not in page
    assert 'id="panel-status"' in page
    assert "cpath.runtime.jobs not found" in page
    nums = extract_displayed_numbers(page)
    assert not any(k.startswith("act.") for k in nums)


def test_no_model_calls_footer():
    envs = _envelopes()
    envs["recover"].usage = []
    assert "no model calls in this run" in render_page(envs, _state())


def test_act1_shown_only_when_real(monkeypatch):
    import json
    import tempfile
    from pathlib import Path

    from cpath.ui.panels import spend

    f = Path(tempfile.mkdtemp(prefix="cpath-ui-")) / "act1.json"  # (pytest tmp_path is not writable on some Windows setups)
    monkeypatch.setattr(spend, "ACT1_PATH", f)
    f.write_text(json.dumps({"status": "PENDING: paste a real answer", "answer": None}), encoding="utf-8")
    assert "Recorded general-model answer" not in render_page(_envelopes(), _state())
    f.write_text(json.dumps({"status": "captured", "answer": "Air-freight the UPS <now>", "model": "m-1",
                             "date": "2026-12-06"}), encoding="utf-8")
    page = render_page(_envelopes(), _state())
    assert "Recorded general-model answer" in page and "Air-freight the UPS &lt;now&gt;" in page and "m-1" in page


def test_zero_impact_lever_in_best_plan_is_amber_not_red():
    envs = _envelopes()
    envs["recover"].result["best_plan"]["lever_ids"] = ["L-UPS-AIR", "L-SD-FAST"]
    page = render_page(envs, _state())
    assert "0 days alone · pays off in combination" in page
    assert "ZERO-IMPACT" not in page  # the only zero-impact lever is in the plan
    assert "UPS chain has +30 days float" in page  # reason text kept
    page = render_page(_envelopes(), _state())
    assert "ZERO-IMPACT" in page and "pays off in combination" not in page


def test_act1_agreement_is_computed_not_asserted():
    from cpath.ui.panels.spend import act1_agreement

    d = {"recommended_options": [4, 5, 6],
         "option_levers": {"1": "L-UPS-AIR", "4": "L-SWGR-CREW", "5": "L-SD-FAST", "6": "L-CS-FAST"}}
    assert act1_agreement(d, {"L-SWGR-CREW", "L-SD-FAST", "L-CS-FAST"}) is True
    assert act1_agreement({**d, "recommended_options": [1]}, {"L-SWGR-CREW", "L-SD-FAST", "L-CS-FAST"}) is False
    assert act1_agreement({}, {"L-SD-FAST"}) is None


def test_recorded_act1_matches_engine_plan():
    """The committed recording (demo/act1_cached.json) vs the engine's certified plan, recomputed now."""
    from cpath import registry
    from cpath.ui.panels.spend import act1_agreement, load_act1

    d = load_act1()
    assert d is not None and d["status"] == "RECORDED"
    from cpath.project import load_project

    registry.load_plugins()
    best = registry.ANALYZERS["recover"].run(load_project()).result["best_plan"]
    assert act1_agreement(d, set(best["lever_ids"])) is True
