"""Scripted certificate inputs over the synthetic Project Alpha fixture."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from cpath.analyzers.diagnose import DiagnoseAnalyzer
from cpath.engine.checker import verify_any
from cpath.project import DEMO_PROJECT, load_project
from cpath.runtime import human
from cpath.runtime.approvals import consume_bound_approval
from cpath.schemas import Budget, JobProgram, SourceRef, Verdict
from cpath.v6.certs import (
    CertificateSnapshot, CertificateVersions, ConstraintInputs, LossInputs, approval_binding, authorize_dispatch,
    check_certificate, issue_certificate,
)
from cpath.v6.interfaces import CandidateAction, DecisionRecord, Estimate, GoalContract, canonical_hash


def _usd(value: float) -> Estimate:
    return Estimate(value=value, unit="USD", source="prior", note="Scripted test fixture")


@pytest.fixture
def proof(monkeypatch):
    monkeypatch.setattr(human, "ensure_token", lambda: "scripted-test-signing-material")
    monkeypatch.setattr(human, "read_token", lambda: "scripted-test-signing-material")
    project = load_project(DEMO_PROJECT)
    doc = next(document for document in project.documents if document.text)
    evidence = [SourceRef(doc_id=doc.doc_id, start=0, end=12, quote=doc.text[:12])]
    contract = GoalContract(id="scripted-contract", objective_text="Send a construction status update",
                            status="validated")
    action = CandidateAction(id="send", kind="execute", params={"message": "Schedule update"},
                             direct_cost_usd=_usd(1.0), expected_loss_usd=_usd(4.0))
    wait = CandidateAction(id="wait", kind="wait", expected_loss_usd=_usd(10.0))
    blocked = CandidateAction(id="unapproved", kind="execute", expected_loss_usd=_usd(0.0), admissible=False,
                              inadmissible_reasons=["No authority for the proposed operation"])
    record = DecisionRecord(id="decision", mission_id="scripted-mission", contract_hash=contract.content_hash(),
                            day=0, world_version=1, method="myopic_voi", candidates=[action, wait, blocked],
                            chosen=action.id)
    losses = {"send": LossInputs(scenarios=[(0.5, 0.0), (0.5, 2.0)], direct_cost_usd=1.0,
                                 latency_cost_usd=1.0, opportunity_cost_usd=1.0),
              "wait": LossInputs(scenarios=[(1.0, 10.0)], direct_cost_usd=0.0,
                                 latency_cost_usd=0.0, opportunity_cost_usd=0.0)}
    versions = CertificateVersions(plan_version=1, plan_hash=canonical_hash(action.params), expires_day=2,
                                   evidence_version="scripted-revision-1", baseline_id="wait", loss_inputs=losses)
    program = JobProgram(job_id="scripted", raw_text="diagnose", objective="diagnose_only",
                         constraints=[Budget(max_usd=0)])
    engine_proof = DiagnoseAnalyzer().run(project).result["milestones"][0]["certificate"]
    checks = ConstraintInputs(program=program, engine_certificates=[engine_proof])
    cert = issue_certificate(record, action, evidence, [Verdict(check="budget", passed=True),
                                                         verify_any(engine_proof, project, job=program)],
                             {"required": True, "role": "human", "approval_id": "human-request"}, versions)
    with human._verified_mission_human("scripted human", "web", record.mission_id, approval_id="human-request",
                                       plan_hash_prefix=versions.plan_hash[:8]):
        approval = human.sign_bound_approval(approval_binding(cert), "human-request", "scripted human", 0)
    snapshot = CertificateSnapshot(project=project, mission_id=record.mission_id, world_version=1, day=0,
                                   action=action, decision_record=record, versions=versions, evidence=evidence,
                                   checks=checks, permissions=["send_external"], approvals=[approval])
    return cert, snapshot, contract


def _reseal(cert, **updates):
    edited = cert.model_copy(update=updates)
    return edited.model_copy(update={"hash": canonical_hash(edited.model_dump(mode="json", exclude={"hash"}))})


def _failures(cert, snapshot, contract):
    return {verdict.check: verdict.detail for verdict in check_certificate(cert, snapshot, contract)
            if not verdict.passed}


def test_computes_benefit_and_reverifies_constraints_and_approval(proof):
    cert, snapshot, contract = proof
    assert cert.expected_benefit_usd.value == 6.0
    assert not _failures(type(cert).model_validate_json(cert.model_dump_json()), snapshot, contract)
    assert not _failures(cert, snapshot.model_copy(update={"day": 2}), contract)  # expiry day is inclusive
    assert "hash" in _failures(cert.model_copy(update={"issued_day": 1}), snapshot, contract)


def test_dispatch_guard_rejects_an_expiry_between_intent_and_send(proof):
    cert, snapshot, contract = proof
    assert authorize_dispatch(cert, snapshot, contract).status == "used"
    with pytest.raises(PermissionError, match="approval expired"):
        authorize_dispatch(cert, snapshot.model_copy(update={"day": 3}), contract)


def test_resealed_forgery_of_quote_checks_numbers_and_payload_fails(proof):
    cert, snapshot, contract = proof
    wrong = cert.evidence[0].model_copy(update={"quote": "forged quote"})
    fake = _reseal(cert, evidence=[wrong], constraints_checked=[], expected_benefit_usd=_usd(200.0),
                   action_payload_hash="f" * 64)
    failed = _failures(fake, snapshot, contract)
    assert {"evidence", "evidence_span", "constraints", "expected_benefit", "action", "authorization"} <= failed.keys()
    assert "hash" not in failed


def test_rechecks_engine_proof_and_job_primitive_on_current_project(proof):
    cert, snapshot, contract = proof
    checks = snapshot.checks.model_copy(deep=True)
    checks.result = {"chosen_quote_id": "nonexistent"}
    checks.engine_certificates[0]["total"] = 0
    failed = _failures(cert, snapshot.model_copy(update={"checks": checks}), contract)
    assert "budget" in failed
    assert "constraints" in failed
    assert set(failed) - {"budget", "constraints"}  # the independent engine certificate verdict also failed


def test_rejects_nonminimum_choice_and_manipulated_scenarios(proof):
    cert, snapshot, contract = proof
    record = snapshot.decision_record.model_copy(update={"chosen": "wait"})
    with pytest.raises(ValueError, match="minimize expected loss"):
        issue_certificate(record, record.candidates[1], snapshot.evidence, [], {}, snapshot.versions)
    justification = {**cert.justification, "loss_inputs": {**cert.justification["loss_inputs"], "send": {
        **cert.justification["loss_inputs"]["send"], "scenarios": [[1.0, 0.0]],
    }}}
    assert "expected_benefit" in _failures(_reseal(cert, justification=justification), snapshot, contract)


@pytest.mark.parametrize("case", ["missing", "forged", "used", "expired", "wrong_actor", "wrong_evidence"])
def test_approval_is_a_live_private_record(proof, case):
    cert, snapshot, contract = proof
    approval = snapshot.approvals[0]
    if case == "missing":
        snapshot.approvals = []
    elif case == "forged":
        snapshot.approvals = [approval.model_copy(update={"signature": "f" * 64})]
    elif case == "used":
        snapshot.approvals = [consume_bound_approval(approval, approval_binding(cert), 1)]
    elif case == "expired":
        snapshot.day = 3
    elif case == "wrong_actor":
        snapshot.approvals = [approval.model_copy(update={"role": "agent"})]
    else:
        snapshot.versions = snapshot.versions.model_copy(update={"evidence_version": "scripted-revision-2"})
        cert = issue_certificate(snapshot.decision_record, snapshot.action, snapshot.evidence,
                                 cert.constraints_checked, cert.authorization, snapshot.versions)
    assert "authorization" in _failures(cert, snapshot, contract)


def test_certificate_module_does_not_import_the_v6_planner(proof):
    cert, snapshot, contract = proof
    code = """
import json
import sys
class RejectPlanner:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {'cpath.v6.meta', 'cpath.v6.conductor'}:
            raise AssertionError(fullname)
sys.meta_path.insert(0, RejectPlanner())
from cpath.v6.certs import CertificateSnapshot, check_certificate
from cpath.v6.interfaces import ActionCertificate, GoalContract
cert, snapshot, contract = json.load(sys.stdin)
verdicts = check_certificate(ActionCertificate.model_validate(cert),
                             CertificateSnapshot.model_validate_json(json.dumps(snapshot)),
                             GoalContract.model_validate(contract))
assert [item.check for item in verdicts if not item.passed] == ['authorization'], verdicts
"""
    data = [cert.model_dump(mode="json"), snapshot.model_dump(mode="json", exclude={"approvals"}),
            contract.model_dump(mode="json")]
    subprocess.run([sys.executable, "-c", code], input=json.dumps(data), text=True, check=True, timeout=20)
