"""Idempotent outbox. key = sha256(job_id + action_id).

Two-phase send: record intent (persisted) -> transport.deliver(msg) -> record delivered (persisted).
On restart, an intent without a delivered record is reconciled by asking the transport whether the key
already arrived, so a kill between deliver and "record delivered" never causes a second email.
The mock transport (a file mailbox) also refuses a duplicate key, as a second line of defence.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Iterable, Optional

from cpath.runtime.store import _append_jsonl, read_jsonl
from cpath.schemas import OutboxMessage


def idempotency_key(job_id: str, action_id: str) -> str:
    return hashlib.sha256(f"{job_id}\x1f{action_id}".encode("utf-8")).hexdigest()


class TransportError(RuntimeError):
    """A simulated external tool failure (becomes a tool_failed event)."""


class MailboxTransport:
    """File-backed mock mailbox. deliver() returns "delivered" or "already_delivered" (refuses duplicates).

    fail_on_calls: 1-based numbers of deliver() calls (counted per transport instance) that raise TransportError.
    """

    def __init__(self, path: str | Path, fail_on_calls: Iterable[int] = ()):
        self.path = Path(path)
        self.fail_on_calls = set(fail_on_calls)
        self.calls = 0
        self.refused = 0

    def keys(self) -> set[str]:
        return {m["key"] for m in read_jsonl(self.path)}

    def has(self, key: str) -> bool:
        return key in self.keys()

    def messages(self) -> list[dict]:
        return read_jsonl(self.path)

    def deliver(self, msg: OutboxMessage) -> str:
        self.calls += 1
        if self.calls in self.fail_on_calls:
            raise TransportError(f"simulated mail server failure on call {self.calls}")
        if self.has(msg.key):
            self.refused += 1
            return "already_delivered"
        _append_jsonl(self.path, msg.model_dump())
        return "delivered"


class Outbox:
    """Outbox state lives in a dict (persisted by the caller inside JobState.data) + an audit jsonl."""

    def __init__(self, records: dict, transport: MailboxTransport, audit=None):
        self.records = records  # action_id -> {"msg": {...}, "state": "intent"|"delivered", ...}
        self.transport = transport
        self.audit = audit  # a callable (Store.log_outbox) or a jsonl Path

    def _audit(self, rec: dict) -> None:
        if callable(self.audit):
            self.audit(rec)
        elif self.audit is not None:
            _append_jsonl(Path(self.audit), rec)

    def record_intent(self, msg: OutboxMessage, plan_hash: str, approval: dict) -> dict:
        if msg.action_id in self.records:
            return self.records[msg.action_id]
        rec = {"msg": msg.model_dump(), "state": "intent", "plan_hash": plan_hash, "approval": approval,
               "attempts": 0, "result": None}
        self.records[msg.action_id] = rec
        self._audit({"phase": "intent", "action_id": msg.action_id, "key": msg.key})
        return rec

    def pending(self) -> list[str]:
        return [a for a, r in self.records.items() if r["state"] == "intent"]

    def delivered(self, action_id: str) -> bool:
        r = self.records.get(action_id)
        return bool(r and r["state"] == "delivered")

    def attempt(self, action_id: str) -> str:
        """Phase 2 for one intent. Returns "delivered" | "reconciled" | "already_delivered".
        Raises TransportError on a (simulated) failure; the record is left as an intent for retry.
        The caller persists self.records after this returns."""
        rec = self.records[action_id]
        msg = OutboxMessage.model_validate(rec["msg"])
        if self.transport.has(msg.key):  # reconcile: did a previous (killed) attempt already deliver?
            outcome = "reconciled"
        else:
            rec["attempts"] += 1
            outcome = self.transport.deliver(msg)
        return outcome

    def mark_delivered(self, action_id: str, outcome: str) -> None:
        rec = self.records[action_id]
        rec["state"] = "delivered"
        rec["result"] = outcome
        self._audit({"phase": "delivered", "action_id": action_id, "key": rec["msg"]["key"], "outcome": outcome})


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
