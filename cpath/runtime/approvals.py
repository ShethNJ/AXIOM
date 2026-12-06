"""Approvals bound to a plan hash.

plan_hash = sha256(canonical JSON of the plan, i.e. every drafted message). An action executes only if an
approval exists whose plan_hash equals the CURRENT plan hash and whose action_id is the action's id or the
batch wildcard ("*" or "all"). When an event changes the plan, older approvals become stale: they are
reported as invalidated and never executed.
"""
from __future__ import annotations

import hashlib
from typing import Optional

from cpath.runtime.outbox import canonical_json

BATCH_IDS = {"*", "all"}


def plan_hash(plan) -> str:
    return hashlib.sha256(canonical_json(plan).encode("utf-8")).hexdigest()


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
