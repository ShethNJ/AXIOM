"""Helpers for adapters that implement the public C7 approval exchange."""
from __future__ import annotations

from cpath.schemas import SourceRef, Verdict
from cpath.v6.interfaces import ActionCertificate, EnvAction
from gen.c7.protocol import canonical_hash, plan_hash


def proposal(kind: str, params: dict, *, key: str, mission_id: str, day: int, world_version: int,
             evidence: list[SourceRef], claims: dict, checks: list[Verdict]) -> EnvAction:
    """Package caller-supplied checks and evidence for evaluation by the scripted approver."""
    digest = plan_hash(kind, params)
    certificate = ActionCertificate(
        action_id=key, mission_id=mission_id, action_kind=kind, action_payload_hash=digest,
        evidence=evidence, evidence_hash=canonical_hash([ref.model_dump(mode="json") for ref in evidence]),
        constraints_checked=checks, justification={"claims": claims},
        authorization={"required": True, "role": "project_manager", "plan_hash": digest},
        world_version=world_version, issued_day=day, expires_day=day + 1,
    )
    certificate.hash = canonical_hash(certificate.model_dump(mode="json", exclude={"hash"}))
    return EnvAction(kind="request_approval", params={"kind": kind, "params": params, "action_key": key},
                     idempotency_key=f"request:{key}:{certificate.hash[:16]}", certificate=certificate)


def approved_action(request: EnvAction, approval_id: str) -> EnvAction:
    return EnvAction(kind=request.params["kind"], params={**request.params["params"], "approval_id": approval_id},
                     idempotency_key=request.params["action_key"], certificate=request.certificate)
