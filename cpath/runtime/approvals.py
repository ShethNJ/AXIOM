"""Approvals bound to a plan hash.

plan_hash (PLAN §3) = sha256(canonical JSON of plan_contents(...)): the job program, the lever set, every
action's parameters (for a chase job: each drafted message), the lever prices on the decision day, the ids +
values + document versions of the facts the plan depends on, and the project's belief_version (plus the
monitor triggers that have fired). An action executes only if an approval exists whose plan_hash equals the
CURRENT plan hash and whose action_id is the action's id or the batch wildcard ("*" or "all"). The runtime
recomputes the hash from the current state immediately before every dispatch (jobs.py); any difference means
the plan changed, older approvals become stale: they are reported as invalidated and never executed.
"""
from __future__ import annotations

import hashlib
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from cpath.runtime.outbox import canonical_json

BATCH_IDS = {"*", "all"}


def plan_hash(plan) -> str:
    return hashlib.sha256(canonical_json(plan).encode("utf-8")).hexdigest()


def price_on_day(lever, day: int) -> float:
    """INTERFACES.md: the cost of the last cost_schedule entry with from_day <= day, else cost_usd."""
    price = float(lever.cost_usd)
    for from_day, cost in sorted(getattr(lever, "cost_schedule", None) or []):
        if from_day <= day:
            price = float(cost)
    return price


def fact_snapshot(state, fact_ids) -> list[dict]:
    """id + value + source document (+ version) of each fact the plan depends on. Missing facts are listed as
    missing (so adding the fact later changes the hash) rather than silently skipped."""
    out = []
    for fid in sorted(set(fact_ids)):
        f = next((x for x in state.facts if x.id == fid), None)
        if f is None:
            out.append({"id": fid, "missing": True})
            continue
        doc_id = f.source.doc_id
        doc = next((d for d in state.documents if d.doc_id == doc_id), None)
        out.append({"id": fid, "value": f.value, "doc_id": doc_id,
                    "doc_version": getattr(f, "doc_version", None) or getattr(doc, "version", None) or 1})
    return out


def plan_contents(state, program, actions: list[dict], lever_ids=(), fact_ids=(), day: int | None = None,
                  extra: dict | None = None) -> dict:
    """Everything an approval of this plan is an approval OF (PLAN §3). Schema-v2 fields are read with
    defaults (Fact.doc_version, Document.version, ProjectState.belief_version) until they exist."""
    day = state.today if day is None else day
    levers = sorted(set(lever_ids))
    prices = {}
    for lid in levers:
        lv = next((x for x in state.levers if x.id == lid), None)
        prices[lid] = None if lv is None else price_on_day(lv, day)
    body = {"program": program.model_dump(mode="json"), "levers": levers, "actions": actions,
            "prices_on_decision_day": {"day": day, "usd": prices}, "facts": fact_snapshot(state, fact_ids),
            "belief_version": getattr(state, "belief_version", 0)}
    if extra:
        body["extra"] = extra
    return body


class ApprovalBook:
    """Approvals stored as dicts (schemas.Approval fields + status) in a list persisted by the caller."""

    def __init__(self, records: list[dict]):
        self.records = records

    def add(self, action_id: str, hash_: str, approved_by: str, day: int, current_hash: str) -> dict:
        rec = {"action_id": action_id, "plan_hash": hash_, "approved_by": approved_by, "day": day,
               "status": "active"}
        if hash_ != current_hash:
            rec["status"] = "invalidated"
            rec["reason"] = "approval was given for a different plan (plan_hash mismatch at arrival)"
        self.records.append(rec)
        return rec

    def revoke(self, action_id: str) -> int:
        n = 0
        for r in self.records:
            if r["status"] == "active" and r["action_id"] == action_id:
                r["status"] = "revoked"
                n += 1
        return n

    def on_replan(self, new_hash: str, why: str) -> list[dict]:
        """The plan changed: every active approval for another hash becomes stale."""
        stale = []
        for r in self.records:
            if r["status"] == "active" and r["plan_hash"] != new_hash:
                r["status"] = "invalidated"
                r["reason"] = f"plan changed: {why}"
                stale.append(r)
        return stale

    def find(self, action_id: str, current_hash: str) -> Optional[dict]:
        for r in self.records:
            if r["status"] == "active" and r["plan_hash"] == current_hash and (
                r["action_id"] == action_id or r["action_id"] in BATCH_IDS
            ):
                return r
        return None

    def invalidated(self) -> list[dict]:
        return [r for r in self.records if r["status"] == "invalidated"]


class ApprovalBinding(BaseModel):
    """The exact v6 dispatch authorization scope. The expiry day is inclusive."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    mission_id: str = Field(min_length=1)
    action_id: str = Field(min_length=1)
    action_payload_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    plan_version: int = Field(ge=0)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    contract_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_day: int


class BoundApproval(BaseModel):
    """Private approval record. Only a human channel can produce its signature."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    id: str = Field(min_length=1)
    binding: ApprovalBinding
    approved_by: str = Field(min_length=1)
    role: Literal["human"] = "human"
    channel: Literal["api", "web", "cli"]
    day: int
    signature: str = Field(pattern=r"^[0-9a-f]{64}$", repr=False)
    status: Literal["granted", "invalidated", "expired", "used", "revoked"] = "granted"
    reason: str = ""


def bound_approval_failure(approval: BoundApproval, current: ApprovalBinding, day: int) -> str | None:
    """Return the refusal reason, or None if the private record currently authorizes dispatch."""
    from cpath.runtime.human import verify_bound_signature

    if approval.status != "granted":
        return f"approval is {approval.status}" + (f" ({approval.reason})" if approval.reason else "")
    if approval.role != "human" or not verify_bound_signature(approval):
        return "approval lacks a valid human signature"
    if day < approval.day:
        return "approval was granted on a future project day"
    if day > approval.binding.expires_day:
        return f"approval expired after project day {approval.binding.expires_day}"
    changed = [name for name in ApprovalBinding.model_fields
               if getattr(approval.binding, name) != getattr(current, name)]
    if changed:
        return "approval binding changed: " + ", ".join(changed)
    return None


def refresh_bound_approval(approval: BoundApproval, current: ApprovalBinding, day: int) -> BoundApproval:
    """Advance a private record to a terminal state if its binding is stale or it has expired."""
    if approval.status != "granted":
        return approval
    reason = bound_approval_failure(approval, current, day)
    if reason is None:
        return approval
    state = "expired" if reason.startswith("approval expired") else "invalidated"
    return approval.model_copy(update={"status": state, "reason": reason})


def consume_bound_approval(approval: BoundApproval, current: ApprovalBinding, day: int) -> BoundApproval:
    """Revalidate, then mark used. Commit the returned record and dispatch intent in one CAS transaction."""
    reason = bound_approval_failure(approval, current, day)
    if reason is not None:
        raise ValueError(reason)
    return approval.model_copy(update={"status": "used"})


def plan_diff(old: Optional[dict], new: dict) -> dict:
    """What changed between two plans (what a human approving `new` should look at).

    Returns {"from_hash", "to_hash", "added": [action_id], "removed": [action_id],
             "changed": [{"action_id", "fields": [...], "body_diff": [unified diff lines]}]}.
    With no previous plan every action is "added"."""
    import difflib

    new_actions = {c["action_id"]: c for c in new.get("chases", [])}
    old_actions = {c["action_id"]: c for c in (old or {}).get("chases", [])}
    changed = []
    for aid in sorted(set(new_actions) & set(old_actions)):
        a, b = old_actions[aid], new_actions[aid]
        fields = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k) and k != "key")
        if fields:
            body = list(difflib.unified_diff((a.get("body") or "").splitlines(), (b.get("body") or "").splitlines(),
                                             fromfile=f"{aid} (old)", tofile=f"{aid} (new)", lineterm="", n=0))
            changed.append({"action_id": aid, "fields": fields, "body_diff": body})
    return {"from_hash": (old or {}).get("hash"), "to_hash": new.get("hash"),
            "added": sorted(set(new_actions) - set(old_actions)),
            "removed": sorted(set(old_actions) - set(new_actions)),
            "changed": changed}
