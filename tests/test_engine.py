"""Engine tests: DEMO_SPEC network built inline (no dependency on demo/ files)."""
from __future__ import annotations

from cpath.analyzers.diagnose import DiagnoseAnalyzer
from cpath.analyzers.recover import RecoverAnalyzer
from cpath.checkers.schedule_checks import check_budget, check_deadline
from cpath.engine import stn
from cpath.engine.checker import total_float as checker_float
from cpath.engine.checker import verify_certificate
from cpath.schemas import (Activity, Budget, Deadline, DiagnoseResult, Duration, JobProgram, Lever, Milestone,
                           Precedence, ProjectState, RecoverResult)

NET = [  # id, duration, release, predecessors
    ("SUB-SWGR-SD-REV", 10, 0, []),
    ("SUB-SWGR-CS-REV", 7, 0, []),
    ("SWGR-FAB", 56, None, ["SUB-SWGR-SD-REV", "SUB-SWGR-CS-REV"]),
    ("SWGR-FAT", 5, None, ["SWGR-FAB"]),
    ("SWGR-SHIP", 14, None, ["SWGR-FAT"]),
    ("SWGR-INST", 10, None, ["SWGR-SHIP"]),
    ("SUB-XFMR-REV", 7, 0, []),
    ("XFMR-FAB", 60, None, ["SUB-XFMR-REV"]),
    ("XFMR-SHIP", 12, None, ["XFMR-FAB"]),
    ("XFMR-INST", 6, None, ["XFMR-SHIP"]),
    ("UPS-FAB", 30, 0, []),
    ("UPS-SHIP", 20, None, ["UPS-FAB"]),
    ("UPS-INST", 8, None, ["UPS-SHIP"]),
    ("SUB-BUSWAY-REV", 5, 0, []),
    ("BUSWAY-FAB", 25, None, ["SUB-BUSWAY-REV"]),
    ("BUSWAY-INST", 6, None, ["BUSWAY-FAB"]),
    ("SUB-TRAY-REV", 5, 0, []),
    ("TRAY-INST", 15, None, ["SUB-TRAY-REV"]),
    ("SUB-LIGHT-REV", 5, 0, []),
    ("LIGHT-INST", 10, None, ["SUB-LIGHT-REV"]),
    ("SUB-FA-REV", 5, 0, []),
    ("FA-INST", 12, None, ["SUB-FA-REV"]),
    ("SUB-BMS-REV", 5, 0, []),
    ("BMS-INT", 10, None, ["SUB-BMS-REV"]),
    ("SUB-GEN-REV", 7, 0, []),
    ("GEN-FAB", 40, None, ["SUB-GEN-REV"]),
    ("GEN-INST", 5, None, ["GEN-FAB"]),
    ("ENERGIZE-H2", 7, None, ["SWGR-INST", "XFMR-INST", "UPS-INST", "BUSWAY-INST", "TRAY-INST", "LIGHT-INST",
                              "FA-INST", "BMS-INT", "GEN-INST"]),
]
LEVERS = [  # id, target, effect, cost, valid_until
    ("L-UPS-AIR", "UPS-SHIP", 12, 40000, 10),
    ("L-SWGR-OT", "SWGR-FAB", 5, 18000, None),
    ("L-SWGR-AIR", "SWGR-SHIP", 9, 26000, 10),
    ("L-SWGR-CREW", "SWGR-INST", 3, 9000, None),
    ("L-SD-FAST", "SUB-SWGR-SD-REV", 4, 2500, None),
    ("L-CS-FAST", "SUB-SWGR-CS-REV", 3, 1500, None),
]


def alpha() -> ProjectState:
    return ProjectState(
        project_id="alpha", name="Project Alpha (synthetic)", day0_date="2026-12-07",
        activities=[Activity(id=i, name=i, duration=Duration(nominal_days=d), release_day=r) for i, d, r, _ in NET],
        precedences=[Precedence(before=p, after=i) for i, _, _, ps in NET for p in ps],
        milestones=[Milestone(id="ENERGIZE-H2", name="Hall 2 energized", activity="ENERGIZE-H2", required_day=95)],
        levers=[Lever(id=i, name=i, kind="shorten", target=t, effect_days=e, cost_usd=c, valid_until_day=v)
                for i, t, e, c, v in LEVERS],
    )


def test_earliest_finish_and_floats():
    st = alpha()
    sched = stn.compute_schedule(st)
    assert sched.ef["ENERGIZE-H2"] == 102
    tf = sched.total_float
    assert tf["SUB-SWGR-SD-REV"] == -7
    assert tf["SUB-SWGR-CS-REV"] == -4
    assert tf["SUB-XFMR-REV"] == 3
    for a in ("UPS-FAB", "UPS-SHIP", "UPS-INST"):
        assert tf[a] == 30
    assert checker_float(st) == tf  # independent float computation agrees
    assert stn.chain_activities(sched, "ENERGIZE-H2") == [
        "SUB-SWGR-SD-REV", "SWGR-FAB", "SWGR-FAT", "SWGR-SHIP", "SWGR-INST", "ENERGIZE-H2"]


def test_bellman_ford_finds_negative_cycle_and_checker_accepts():
    st = alpha()
    neg = stn.find_negative_cycle(stn.network_constraints(st))
    assert neg is not None
    cycle, total = neg
    assert total < 0
    from cpath.schemas import Certificate
    v = verify_certificate(Certificate(kind="infeasible", claim="bf", constraints=cycle, total=total), st)
    assert v.passed, v.detail
    # without deadlines the network is consistent
    dist, none = stn.bellman_ford(stn.network_constraints(st, include_deadlines=False))
    assert none is None


def test_diagnose():
    st = alpha()
    env = DiagnoseAnalyzer().run(st)
    res = DiagnoseResult.model_validate(env.result)
    ms = res.milestones[0]
    assert ms.earliest_day == 102 and ms.slip_days == 7 and not ms.feasible
    assert ms.certificate.kind == "infeasible" and ms.certificate.total == -7
    assert all(v.passed for v in env.checks) and not env.needs_human
    assert env.confidence == 1.0
    kinds = [c.kind for c in ms.binding_chain]
    assert kinds[0] == "release" and kinds[-1] == "duration"
    assert sum(-c.weight for c in ms.binding_chain) == 102
    rows = {r.activity_id: r for r in res.schedule}
    assert len(rows) == 28 and rows["SUB-SWGR-CS-REV"].total_float == -4


def test_tampered_certificate_rejected():
    st = alpha()
    env = DiagnoseAnalyzer().run(st)
    cert = DiagnoseResult.model_validate(env.result).milestones[0].certificate
    bad = cert.model_copy(deep=True)
    bad.constraints[0].weight = 90  # deadline 95 -> 90
    bad.total = cert.total - 5
    assert not verify_certificate(bad, st).passed
    bad2 = cert.model_copy(deep=True)
    for c in bad2.constraints:
        if c.kind == "duration":
            c.weight -= 3  # claim a duration longer than the data says
            break
    bad2.total = sum(c.weight for c in bad2.constraints)
    assert not verify_certificate(bad2, st).passed
    bad3 = cert.model_copy(deep=True)
    bad3.total = -8  # wrong total
    assert not verify_certificate(bad3, st).passed
    bad4 = cert.model_copy(deep=True)
    del bad4.constraints[3]  # broken chain
    assert not verify_certificate(bad4, st).passed


def test_recover():
    st = alpha()
    env = RecoverAnalyzer().run(st)
    res = RecoverResult.model_validate(env.result)
    assert res.milestone_id == "ENERGIZE-H2" and res.slip_days == 7
    gains = {e.lever_id: e.days_gained for e in res.effects}
    assert gains == {"L-UPS-AIR": 0, "L-SWGR-OT": 5, "L-SWGR-AIR": 9, "L-SWGR-CREW": 3, "L-SD-FAST": 3,
                     "L-CS-FAST": 0}
    eff = {e.lever_id: e for e in res.effects}
    assert eff["L-UPS-AIR"].zero_impact and eff["L-UPS-AIR"].certificate.kind == "zero_impact"
    assert "+30 days float" in eff["L-UPS-AIR"].reason
    assert eff["L-CS-FAST"].zero_impact and not eff["L-SD-FAST"].zero_impact
    cs = eff["L-CS-FAST"].reason
    assert "float; shortening" not in cs  # negative float must not read as "has float, cannot move"
    assert "SUB-SWGR-SD-REV (10 d) still finishes after SUB-SWGR-CS-REV" in cs and "SWGR-FAB" in cs
    assert "Combined with L-SD-FAST it gains 4 days instead of 3" in cs
    assert "{synergy_with: L-SD-FAST}" in eff["L-CS-FAST"].certificate.claim
    assert "synergy" not in eff["L-UPS-AIR"].certificate.claim and "Combined" not in eff["L-UPS-AIR"].reason
    assert verify_certificate(eff["L-CS-FAST"].certificate, st).passed
    p = res.best_plan
    assert p is not None and sorted(p.lever_ids) == ["L-CS-FAST", "L-SD-FAST", "L-SWGR-CREW"]
    assert p.cost_usd == 13000 and p.new_earliest_day == 95 and p.feasible
    assert verify_certificate(p.certificate, st).passed
    assert all(v.passed for v in env.checks) and not env.needs_human
    # feasible certificate does NOT hold for the network without the levers
    assert not verify_certificate(p.certificate, st, lever_ids=[]).passed
    # zero-impact claim for a lever that does move the date is rejected
    bogus = eff["L-UPS-AIR"].certificate.model_copy(deep=True)
    assert not verify_certificate(bogus, st, lever_ids=["L-SWGR-OT"]).passed
    # primitive checkers
    assert check_deadline(Deadline(milestone="ENERGIZE-H2", day=95), st, env.result).passed
    assert check_budget(Budget(max_usd=13000), st, env.result).passed
    assert not check_budget(Budget(max_usd=12000), st, env.result).passed


def test_recover_budget_and_expiry():
    st = alpha()
    job = JobProgram(job_id="j", raw_text="", objective="min_cost",
                     constraints=[Deadline(milestone="ENERGIZE-H2", day=95), Budget(max_usd=5000)])
    res = RecoverResult.model_validate(RecoverAnalyzer().run(st, job).result)
    assert res.best_plan is None and "day 98" in res.infeasible_reason  # SD+CS fast: 102-4 = 98
    st2 = alpha()
    st2.today = 11  # air-freight offers expired
    res2 = RecoverResult.model_validate(RecoverAnalyzer().run(st2).result)
    assert res2.best_plan.cost_usd == 13000


def test_apply_levers_does_not_mutate():
    st = alpha()
    new = stn.apply_levers(st, ["L-SD-FAST"])
    assert st.activity("SUB-SWGR-SD-REV").duration.nominal_days == 10
    assert new.activity("SUB-SWGR-SD-REV").duration.nominal_days == 6


def test_tiny_feasible_network():
    st = ProjectState(
        project_id="t", name="tiny", day0_date="2026-12-07",
        activities=[Activity(id="A", name="A", duration=Duration(nominal_days=3), release_day=2),
                    Activity(id="B", name="B", duration=Duration(nominal_days=4))],
        precedences=[Precedence(before="A", after="B", lag_days=1)],
        milestones=[Milestone(id="M", name="M", activity="B", required_day=12)],
    )
    env = DiagnoseAnalyzer().run(st)
    ms = DiagnoseResult.model_validate(env.result).milestones[0]
    assert ms.earliest_day == 10 and ms.feasible and ms.slip_days == 0
    assert ms.certificate.kind == "feasible" and ms.certificate.schedule["B.s"] == 6
    assert verify_certificate(ms.certificate, st).passed
    assert stn.find_negative_cycle(stn.network_constraints(st)) is None
    bad = ms.certificate.model_copy(deep=True)
    bad.schedule["B.s"] = 5  # violates lag
    assert not verify_certificate(bad, st).passed
    rows = {r.activity_id: r.total_float for r in DiagnoseResult.model_validate(env.result).schedule}
    assert rows == {"A": 2, "B": 2}


# --------------------------------------------------------------------------- A1-A6: hand-computed cases

from cpath.engine import certs  # noqa: E402
from cpath.engine.checker import (RelaxationCertificate, unconstrained_activities,  # noqa: E402
                                  verify_any, verify_relaxation)


def _net(acts, precs, milestones, levers=()):
    """acts: (id, dur, release); precs: (before, after, lag[, max_lag]); milestones: (id, activity, day)."""
    return ProjectState(
        project_id="h", name="hand (synthetic)", day0_date="2026-12-07",
        activities=[Activity(id=i, name=i, duration=Duration(nominal_days=d), release_day=r) for i, d, r in acts],
        precedences=[Precedence(before=p[0], after=p[1], lag_days=p[2],
                                max_lag_days=(p[3] if len(p) > 3 else None)) for p in precs],
        milestones=[Milestone(id=m, name=m, activity=a, required_day=d) for m, a, d in milestones],
        levers=list(levers))


def test_three_node_chain_delta_star_is_tight():
    st = _net([("A", 3, 0), ("B", 4, None), ("C", 2, None)], [("A", "B", 0), ("B", "C", 0)], [("M", "C", 7)])
    r = stn.minimum_relaxation(st, "M")
    assert r["delta"] == 2 and r["per_milestone"]["M"]["cycle_total"] == -2
    assert not stn.is_consistent(st, {"M": 8}) and stn.is_consistent(st, {"M": 9})
    rc = certs.relaxation(st, "M")
    assert rc.delta == 2 and verify_relaxation(rc, st).passed
    # tampering: claimed delta one too small / too large, loose (non-tight) cycle, schedule that misses R + delta
    for bad in (rc.model_copy(update={"delta": 1}), rc.model_copy(update={"delta": 3})):
        assert not verify_relaxation(bad, st).passed
    loose = rc.model_copy(deep=True)
    loose.cycle[0].weight = 8  # deadline edge no longer at the stated required day
    assert not verify_relaxation(loose, st).passed
    late = rc.model_copy(deep=True)
    late.schedule = {k: v + 1 for k, v in late.schedule.items() if k != "Z"} | {"Z": 0}
    assert not verify_relaxation(late, st).passed


def test_release_and_lag():
    st = _net([("A", 3, 5), ("B", 4, None)], [("A", "B", 2)], [("M", "B", 14)])
    sched = stn.compute_schedule(st)
    assert (sched.es["A"], sched.ef["A"], sched.es["B"], sched.ef["B"]) == (5, 8, 10, 14)
    assert sched.total_float == {"A": 0, "B": 0}
    assert [c.kind for c in stn.binding_chain(st, sched, "B")] == ["release", "duration", "precedence", "duration"]
    assert stn.compute_schedule(st, "bf").es == sched.es


def test_max_lag_pushes_a_predecessor_later():
    # C (10 d) gates B; A -> B with a max lag of 2: A must finish >= day 8, so A starts on day 3, not 0
    st = _net([("A", 5, 0), ("B", 3, None), ("C", 10, 0)], [("A", "B", 0, 2), ("C", "B", 0)], [("M", "B", 13)])
    sched = stn.compute_schedule(st)
    assert sched.method == "bf" and sched.es == {"A": 3, "B": 10, "C": 0}
    chain = stn.binding_chain(st, sched, "A")
    assert any(stn.is_max_lag_edge(c) for c in chain) and -sum(c.weight for c in chain) == sched.ef["A"] == 8
    assert sched.total_float == {"A": 2, "B": 0, "C": 0}
    assert checker_float(st) == sched.total_float
    env = DiagnoseAnalyzer().run(st)
    assert not env.needs_human and all(v.passed for v in env.checks)


def test_max_lag_contradiction_has_no_delta_star():
    st = _net([("A", 5, 0), ("B", 3, None)], [("A", "B", 5, 3)], [("M", "B", 100)])
    r = stn.minimum_relaxation(st)
    assert r["inherent_contradiction"] and r["delta"] is None
    assert certs.relaxation(st) is None
    env = DiagnoseAnalyzer().run(st)
    assert env.needs_human and "inherent contradiction" in env.reason
    cert = env.result["inherent_contradiction"]
    assert cert["total"] == -2 and "{inherent}" in cert["claim"]
    assert all(c["kind"] != "deadline" for c in cert["constraints"])
    assert all(v.passed for v in env.checks)
    assert RecoverAnalyzer().run(st).needs_human


def test_two_disconnected_contradictions_are_both_reported():
    st = _net([("A", 5, 0), ("B", 3, None), ("C", 4, 0), ("D", 2, None)],
              [("A", "B", 5, 3), ("C", "D", 4, 1)], [("M", "B", 100)])
    found = stn.find_conflicts(stn.network_constraints(st, include_deadlines=False))
    assert sorted(t for _, t in found) == [-3, -2]
    keys = [{stn.edge_key(c) for c in cyc} for cyc, _ in found]
    assert not (keys[0] & keys[1])  # edge-disjoint
    env = DiagnoseAnalyzer().run(st)
    assert len(env.result["conflicts"]) == 2 and all(v.passed for v in env.checks)


def test_two_milestones_per_milestone_and_joint_relaxation():
    st = _net([("A", 10, 0), ("B", 10, 0), ("C", 1, None)], [("A", "C", 0)],
              [("M1", "A", 7), ("M2", "B", 5), ("M3", "C", 20)])
    r = stn.minimum_relaxation(st)
    assert {k: v["delta"] for k, v in r["per_milestone"].items()} == {"M1": 3, "M2": 5, "M3": 0}
    assert r["delta"] == r["search_delta"] == 5 and r["binding"] == ["M2"]
    env = DiagnoseAnalyzer().run(st)
    res = DiagnoseResult.model_validate(env.result)
    assert [m.slip_days for m in res.milestones] == [3, 5, 0]
    assert env.result["joint_relaxation"]["delta"] == 5
    assert {k: v["delta"] for k, v in env.result["relaxation"].items()} == {"M1": 3, "M2": 5, "M3": 0}
    assert len(env.result["conflicts"]) == 2  # A-chain vs M1 and B vs M2 share no edge
    assert all(v.passed for v in env.checks)
    # a certificate for the joint claim that cites a non-tight cycle (M1's, weight -3) is rejected
    joint = RelaxationCertificate.model_validate(env.result["joint_relaxation"])
    other = RelaxationCertificate.model_validate(env.result["relaxation"]["M1"]).cycle
    assert not verify_any(joint.model_copy(update={"cycle": other}), st).passed


def test_float_is_relative_to_milestones_only():
    """Oracle finding F2: a branch that feeds no milestone must not limit the float of its predecessors."""
    st = _net([("A", 10, 0), ("B", 10, None)], [("A", "B", 0)], [("M", "A", 12)])
    sched = stn.compute_schedule(st)
    assert sched.total_float["A"] == 2 and sched.unconstrained == {"B"}
    assert unconstrained_activities(st) == {"B"} and checker_float(st) == sched.total_float
    env = DiagnoseAnalyzer().run(st)
    rows = {r["activity_id"]: r for r in env.result["schedule"]}
    assert rows["A"]["total_float"] == 2 and not rows["A"]["unconstrained"] and rows["B"]["unconstrained"]
    assert env.result["unconstrained"] == ["B"]
    assert stn.compute_schedule(st, "bf").total_float == sched.total_float


def test_bellman_ford_witness_is_not_used_as_delta_star():
    """Two late chains into one milestone: a BF cycle may close through either; the certificate is the tight one."""
    st = _net([("A", 10, 0), ("B", 4, 0), ("E", 1, None)], [("A", "E", 0), ("B", "E", 0)], [("M", "E", 6)])
    env = DiagnoseAnalyzer().run(st)
    ms = DiagnoseResult.model_validate(env.result).milestones[0]
    assert ms.slip_days == 5 and ms.certificate.total == -5
    assert stn.find_negative_cycle(stn.network_constraints(st))[1] < 0


def test_alpha_relaxation_and_certificate_sources():
    st = alpha()
    rc = certs.relaxation(st, "ENERGIZE-H2")
    assert rc.delta == 7 and sum(c.weight for c in rc.cycle) == -7 and verify_any(rc, st).passed


def test_zero_impact_chain_proof_and_tamper():
    st = alpha()
    res = RecoverResult.model_validate(RecoverAnalyzer().run(st).result)
    cert = next(e for e in res.effects if e.lever_id == "L-UPS-AIR").certificate
    assert cert.constraints and -sum(c.weight for c in cert.constraints) == 102
    assert verify_certificate(cert, st).passed
    bad = cert.model_copy(deep=True)
    bad.constraints = bad.constraints[1:]  # chain no longer starts at Z
    assert not verify_certificate(bad, st).passed
    bad2 = cert.model_copy(deep=True)
    bad2.claim = bad2.claim.replace("{levers: L-UPS-AIR}", "{levers: L-SD-FAST}")
    assert not verify_certificate(bad2, st).passed  # SD-FAST moves the date


def test_source_provenance_is_checked():
    from cpath.project import load_project

    st = load_project()
    env = DiagnoseAnalyzer().run(st)
    cert = DiagnoseResult.model_validate(env.result).milestones[0].certificate
    assert verify_certificate(cert, st).passed
    srcs = [c for c in cert.constraints if c.sources]
    assert srcs
    bad = cert.model_copy(deep=True)
    other = next(c for c in bad.constraints if c.sources and c.kind == "duration")
    donor = next(f.source for f in st.facts if f.source not in other.sources)
    other.sources = [donor]  # a real quote, but not a fact of this activity
    v = verify_certificate(bad, st)
    assert not v.passed and "is not a fact of" in v.detail
