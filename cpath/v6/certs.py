"""Independent checks for v6 action certificates at the dispatch boundary."""
from __future__ import annotations

import json
import pkgutil
from collections import Counter
from importlib import import_module
from math import fsum, isclose, isfinite
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from cpath import checkers, dispatch
from cpath.engine.checker import verify_any
from cpath.project import quote_ok
from cpath.runtime.approvals import ApprovalBinding, BoundApproval, bound_approval_failure, consume_bound_approval
from cpath.schemas import JobProgram, ProjectState, SourceRef, Verdict
from cpath.v6.interfaces import (
    V6_SCHEMA_VERSION, ActionCertificate, CandidateAction, DecisionRecord, Estimate, GoalContract, Permission,
    canonical_hash,
)

_Nonnegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class LossInputs(BaseModel):
    """Modeled scenario costs and overhead for one alternative, all in USD except probabilities."""

    model_config = ConfigDict(extra="forbid", strict=True)

    scenarios: list[tuple[Annotated[float, Field(ge=0, le=1)], _Nonnegative]] = Field(min_length=1)
    direct_cost_usd: _Nonnegative
    latency_cost_usd: _Nonnegative
    opportunity_cost_usd: _Nonnegative


class CertificateVersions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    plan_version: int = Field(ge=0)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_day: int | None = None
    evidence_version: str = ""  # fingerprint of supporting revisions/beliefs when available
    baseline_id: str
    loss_inputs: dict[str, LossInputs]


class ConstraintInputs(BaseModel):
    """The dispatcher's current typed check inputs, independent of certificate claims."""

    program: JobProgram | None = None
    result: dict = Field(default_factory=dict)
    engine_certificates: list[dict] = Field(default_factory=list)


class CertificateSnapshot(BaseModel):
    """Private execution-time inputs. Construct these from persisted mission state, never the request."""

    project: ProjectState
    mission_id: str
    world_version: int
    day: int
    action: CandidateAction
    decision_record: DecisionRecord
    versions: CertificateVersions
    evidence: list[SourceRef]
    checks: ConstraintInputs
    permissions: list[Permission]  # from the executor's operation metadata, not the proposed payload
    approvals: list[BoundApproval] = Field(default_factory=list)


def action_payload_hash(action: CandidateAction) -> str:
    return canonical_hash(action.model_dump(mode="json", include={"id", "kind", "target", "params"}))


def evidence_hash(evidence: list[SourceRef], evidence_version: str = "") -> str:
    refs = sorted((ref.model_dump(mode="json") for ref in evidence), key=canonical_hash)
    return canonical_hash({"sources": refs, "version": evidence_version})


def approval_binding(cert: ActionCertificate) -> ApprovalBinding:
    """Extract the binding from a certificate for a plan already checked against private state."""
    return ApprovalBinding(mission_id=cert.mission_id, action_id=cert.action_id,
                           action_payload_hash=cert.action_payload_hash, plan_version=cert.plan_version,
                           plan_hash=cert.authorization.get("plan_hash"), evidence_hash=cert.evidence_hash,
                           contract_hash=cert.contract_hash, expires_day=cert.expires_day)


def _alternatives(record: DecisionRecord) -> list[dict]:
    return [candidate.model_dump(mode="json", include={"id", "kind", "expected_loss_usd", "direct_cost_usd",
                                                       "admissible", "inadmissible_reasons"})
            for candidate in record.candidates]


def _loss(inputs: LossInputs) -> float:
    if not isclose(fsum(p for p, _ in inputs.scenarios), 1.0, rel_tol=0.0, abs_tol=1e-9):
        raise ValueError("scenario probabilities must sum to one")
    return fsum([*(p * loss for p, loss in inputs.scenarios), inputs.direct_cost_usd,
                 inputs.latency_cost_usd, inputs.opportunity_cost_usd])


def _same_amount(a: float, b: float) -> bool:
    return isclose(a, b, rel_tol=0.0, abs_tol=1e-9)


def _expected_benefit(record: DecisionRecord, versions: CertificateVersions) -> float:
    candidates = {candidate.id: candidate for candidate in record.candidates}
    if len(candidates) != len(record.candidates) or record.chosen not in candidates:
        raise ValueError("alternative IDs must be unique and contain the chosen action")
    admissible = {key for key, candidate in candidates.items()
                  if candidate.admissible and not candidate.inadmissible_reasons}
    if record.chosen not in admissible or versions.baseline_id not in candidates:
        raise ValueError("the chosen action must be admissible and the baseline must be listed")
    if not (admissible | {versions.baseline_id}) <= versions.loss_inputs.keys() <= candidates.keys():
        raise ValueError("loss inputs must cover each admissible alternative and the comparison baseline")

    totals = {}
    for key, inputs in versions.loss_inputs.items():
        candidate = candidates[key]
        loss = _loss(inputs)
        for estimate, amount in ((candidate.expected_loss_usd, loss), (candidate.direct_cost_usd,
                                                                         inputs.direct_cost_usd)):
            if (estimate is None or estimate.value is None or estimate.source == "unknown"
                    or estimate.unit != "USD" or not isfinite(amount) or not _same_amount(estimate.value, amount)):
                raise ValueError(f"reported loss or direct cost for {key} differs from its modeled inputs")
        totals[key] = loss
    chosen_loss = totals[record.chosen]
    if not _same_amount(chosen_loss, min(totals[key] for key in admissible)):
        raise ValueError("the chosen action does not minimize expected loss among the listed admissible actions")
    return totals[versions.baseline_id] - chosen_loss


def issue_certificate(decision_record: DecisionRecord, action: CandidateAction, evidence: list[SourceRef],
                      checks: list[Verdict], authorization: dict,
                      versions: CertificateVersions | dict) -> ActionCertificate:
    """Serialize the planner's claim. Checking and approving it are independent operations."""
    if isinstance(versions, dict):
        versions = CertificateVersions.model_validate_json(json.dumps(versions))
    chosen = next((candidate for candidate in decision_record.candidates if candidate.id == decision_record.chosen),
                  None)
    if chosen is None or action_payload_hash(chosen) != action_payload_hash(action):
        raise ValueError("action payload does not match the chosen candidate")
    benefit = _expected_benefit(decision_record, versions)
    comparison_ids = {decision_record.chosen, versions.baseline_id}
    comparison = [item.expected_loss_usd for item in decision_record.candidates if item.id in comparison_ids]
    sources = {estimate.source for estimate in comparison if estimate is not None}
    source = "conservative" if "conservative" in sources else "prior" if "prior" in sources else "measured"
    cert = ActionCertificate(
        action_id=action.id, mission_id=decision_record.mission_id, action_kind=action.kind,
        action_payload_hash=action_payload_hash(action), evidence=evidence,
        evidence_hash=evidence_hash(evidence, versions.evidence_version), constraints_checked=checks,
        assumptions=decision_record.assumptions, alternatives=_alternatives(decision_record),
        expected_benefit_usd=Estimate(value=benefit, source=source, unit="USD", note="Modeled difference"),
        justification={"method": decision_record.method, "decision_id": decision_record.id,
                       "baseline_id": versions.baseline_id,
                       "loss_inputs": {key: value.model_dump(mode="json")
                                       for key, value in versions.loss_inputs.items()}},
        authorization={**{key: authorization[key] for key in ("required", "role", "approval_id")
                          if key in authorization}, "plan_hash": versions.plan_hash}, plan_version=versions.plan_version,
        world_version=decision_record.world_version, contract_hash=decision_record.contract_hash,
        issued_day=decision_record.day, expires_day=versions.expires_day,
    )
    return cert.model_copy(deep=True, update={"hash": _certificate_hash(cert)})


def _certificate_hash(cert: ActionCertificate) -> str:
    return canonical_hash(cert.model_dump(mode="json", exclude={"hash"}))


def _verdict(check: str, reason: str = "") -> Verdict:
    return Verdict(check=check, passed=not reason, detail=reason)


def _check_constraints(cert: ActionCertificate, snapshot: CertificateSnapshot) -> list[Verdict]:
    checks = snapshot.checks
    actual = []
    try:
        if checks.program is not None:
            for module in pkgutil.iter_modules(checkers.__path__, prefix="cpath.checkers."):
                import_module(module.name)
            actual.extend(dispatch.check_all(checks.program, snapshot.project, checks.result))
        actual.extend(verify_any(proof, snapshot.project, job=checks.program) for proof in checks.engine_certificates)
    except (ValueError, TypeError, AttributeError, LookupError, ArithmeticError) as error:
        return [_verdict("constraints", f"could not independently check constraints ({type(error).__name__})")]
    reported = Counter((verdict.check, verdict.passed) for verdict in cert.constraints_checked)
    matched = reported == Counter((verdict.check, verdict.passed) for verdict in actual)
    return [*actual, _verdict("constraints", "reported checks differ from independent results" if not matched else "")]


def _check_economics(cert: ActionCertificate, snapshot: CertificateSnapshot) -> Verdict:
    record = snapshot.decision_record
    versions = snapshot.versions
    try:
        # Replay the exact serialized arithmetic inputs. Tuples in JSON are arrays.
        inputs = CertificateVersions.model_validate_json(json.dumps({
            **versions.model_dump(mode="json"), "baseline_id": cert.justification.get("baseline_id"),
            "loss_inputs": cert.justification.get("loss_inputs"),
        }))
        if inputs != versions or cert.alternatives != _alternatives(record):
            raise ValueError("loss inputs or alternatives differ from the recorded decision")
        if (cert.justification.get("decision_id") != record.id
                or cert.justification.get("method") != record.method or cert.action_id != record.chosen):
            raise ValueError("the decision or chosen action does not match")
        benefit = _expected_benefit(record, inputs)
        reported = cert.expected_benefit_usd
        if (reported is None or reported.value is None or reported.source == "unknown" or reported.unit != "USD"
                or not _same_amount(reported.value, benefit)):
            raise ValueError("reported benefit differs from baseline loss minus chosen loss")
    except (ValueError, TypeError, OverflowError) as error:
        return _verdict("expected_benefit", str(error))
    return _verdict("expected_benefit")


def _check_authorization(cert: ActionCertificate, snapshot: CertificateSnapshot, contract: GoalContract) -> Verdict:
    mandatory = {"send_external", "spend", "reserve", "commit_schedule", "contract"}
    permissions = set(snapshot.permissions)
    required = (snapshot.action.requires_approval or snapshot.action.kind in {"execute", "reserve"}
                or bool(permissions & (mandatory | set(contract.authority.needs_approval))))
    allowed = permissions <= mandatory | set(contract.authority.needs_approval) | set(contract.authority.autonomous)
    if not allowed:
        return _verdict("authorization", "executor needs a permission outside the contract's authority")
    if cert.authorization.get("required") is not required:
        return _verdict("authorization", "certificate authorization requirement differs from execution policy")
    if not required:
        return _verdict("authorization")
    approval_id = cert.authorization.get("approval_id")
    records = [approval for approval in snapshot.approvals if approval.id == approval_id]
    if len(records) != 1 or cert.authorization.get("role") != "human":
        return _verdict("authorization", "one stored approval from a human channel is required")
    try:
        binding = approval_binding(cert)
    except ValueError:
        return _verdict("authorization", "authorization binding is incomplete")
    return _verdict("authorization", bound_approval_failure(records[0], binding, snapshot.day) or "")


def check_certificate(cert: ActionCertificate, world_snapshot: CertificateSnapshot, contract: GoalContract
                      ) -> list[Verdict]:
    """Recheck against the current private snapshot, without the planner or meta-controller."""
    snapshot = world_snapshot
    versions = snapshot.versions
    record = snapshot.decision_record
    version_ok = (cert.schema_version == V6_SCHEMA_VERSION and cert.mission_id == snapshot.mission_id == record.mission_id
                  and cert.world_version == snapshot.world_version == record.world_version
                  and cert.contract_hash == contract.content_hash() == record.contract_hash
                  and cert.plan_version == versions.plan_version and cert.authorization.get("plan_hash") == versions.plan_hash
                  and cert.expires_day == versions.expires_day and cert.issued_day == record.day <= snapshot.day
                  and (cert.expires_day is None or snapshot.day <= cert.expires_day))
    action_ok = (cert.action_id == snapshot.action.id and cert.action_kind == snapshot.action.kind
                 and cert.action_payload_hash == action_payload_hash(snapshot.action)
                 and any(candidate.id == record.chosen and action_payload_hash(candidate) == cert.action_payload_hash
                         for candidate in record.candidates))
    contract_ok = (contract.status == "validated" and not any(issue.severity == "error" for issue in contract.validation)
                   and all(not item.consequential or item.resolution for item in contract.ambiguities))
    refs_ok = cert.evidence_hash == evidence_hash(cert.evidence, versions.evidence_version) == evidence_hash(
        snapshot.evidence, versions.evidence_version)
    verdicts = [
        _verdict("hash", "certificate hash differs from its content" if cert.hash != _certificate_hash(cert) else ""),
        _verdict("versions", "mission, plan, world, contract, or day binding is stale" if not version_ok else ""),
        _verdict("contract", "contract is not currently validated for execution" if not contract_ok else ""),
        _verdict("action", "dispatch payload differs from the certified action" if not action_ok else ""),
        _verdict("evidence", "evidence set differs from current support" if not refs_ok else ""),
    ]
    for ref in cert.evidence:
        valid = quote_ok(snapshot.project, ref)
        if valid:
            valid = 0 <= ref.start < ref.end <= len(snapshot.project.doc(ref.doc_id).text)
        verdicts.append(_verdict("evidence_span", "invalid quote or span" if not valid else ""))
    return [*verdicts, *_check_constraints(cert, snapshot), _check_economics(cert, snapshot),
            _check_authorization(cert, snapshot, contract)]


def authorize_dispatch(cert: ActionCertificate, snapshot: CertificateSnapshot,
                       contract: GoalContract) -> BoundApproval | None:
    """Check the current execution boundary and return the consumed approval, if required.

    Atomically commit that record and the idempotent dispatch intent against the revision used for `snapshot`.
    A losing runner must rebuild and recheck its snapshot before it can dispatch.
    """
    failures = [verdict for verdict in check_certificate(cert, snapshot, contract) if not verdict.passed]
    if failures:
        raise PermissionError(", ".join(f"{verdict.check}: {verdict.detail}" for verdict in failures))
    if cert.authorization["required"]:
        approval = next(item for item in snapshot.approvals if item.id == cert.authorization["approval_id"])
        return consume_bound_approval(approval, approval_binding(cert), snapshot.day)
    return None
