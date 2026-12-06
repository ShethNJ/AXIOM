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
