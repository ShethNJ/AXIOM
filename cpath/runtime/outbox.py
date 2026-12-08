"""Transactional outbox with provider-side idempotency keys. key = sha256(job_id + action_id).

Row states: intent -> dispatched -> acknowledged | obsolete.
  intent        written by the send_intent step, in the SAME transaction as that step (store.commit_step).
  dispatched    persisted BEFORE every provider call: from here on the provider may have the message.
  acknowledged  the provider answered "delivered" or "duplicate" (already_delivered) for this key.
  obsolete      the approval no longer matches the current plan (re-validated immediately before each
                dispatch) and the provider does not have the message: never sent; archived with the reason.

Crash window: if the process dies after the provider accepted a message but before the local ack commits,
the row is still `dispatched`. On restart the dispatcher re-sends with the same idempotency key, the provider
answers "duplicate", and the row is acknowledged. This is at-least-once transport with a deduplicating
simulated receiver. A production adapter needs provider-side key retention and a reconciliation query to
resolve an ambiguous acknowledgement safely.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Iterator, Optional

from cpath.runtime.store import _append_jsonl, atomic_write_text, read_jsonl
from cpath.schemas import OutboxMessage

ACKED = ("acknowledged", "delivered")  # "delivered" = acknowledged in stores written before G3
IN_FLIGHT = ("intent", "dispatched")


def idempotency_key(job_id: str, action_id: str) -> str:
    return hashlib.sha256(f"{job_id}\x1f{action_id}".encode("utf-8")).hexdigest()


class TransportError(RuntimeError):
    """A simulated external tool failure (becomes a tool_failed event)."""


class MailboxTransport:
    """File-backed SIMULATED mail provider. deliver() returns "delivered", or "already_delivered" for a key it
    has already accepted (it refuses duplicates). lookup(key) is the provider's status query.

    fail_on_calls: 1-based numbers of deliver() calls (counted per transport instance) that raise TransportError.
    """

    def __init__(self, path: str | Path, fail_on_calls: Iterable[int] = ()):
        self.path = Path(path)
        self.fail_on_calls = set(fail_on_calls)
        self.calls = 0
        self.refused = 0

    def keys(self) -> set[str]:
        return {m["key"] for m in self.messages()}

    def has(self, key: str) -> bool:
        return key in self.keys()

    def lookup(self, key: str) -> bool:
        """Provider status query: has a message with this idempotency key been accepted?"""
        return self.has(key)

    def messages(self) -> list[dict]:
        with self._lock():
            return read_jsonl(self.path)

    @contextmanager
    def _lock(self) -> Iterator[None]:
        """Serialize receiver updates across processes while retaining the existing mailbox format."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path.with_suffix(self.path.suffix + ".lock.sqlite"), isolation_level=None, timeout=30)
        try:
            con.execute("BEGIN IMMEDIATE")
            yield
        finally:
            con.close()

    def deliver(self, msg: OutboxMessage) -> str:
        self.calls += 1
        if self.calls in self.fail_on_calls:
            raise TransportError(f"simulated mail server failure on call {self.calls}")
        try:
            with self._lock():
                messages = read_jsonl(self.path)
                incoming = msg.model_dump(mode="json")
                previous = next((item for item in messages if item["key"] == msg.key), None)
                if previous is not None:
                    if previous != incoming:
                        raise TransportError("idempotency key was reused for a different message")
                    self.refused += 1
                    return "already_delivered"
                messages.append(incoming)
                atomic_write_text(self.path, "".join(canonical_json(item) + "\n" for item in messages))
        except (OSError, sqlite3.Error) as error:
            raise TransportError(f"simulated receiver unavailable ({type(error).__name__})") from error
        return "delivered"


class Outbox:
    """Outbox rows live in a dict (persisted by the caller inside JobState.data, and projected into the
    SQLite `outbox` table in the same transaction) + an audit trail."""

    def __init__(self, records: dict, transport: MailboxTransport, audit=None):
        self.records = records  # action_id -> {"msg": {...}, "state": ..., "plan_hash", "approval", ...}
        self.transport = transport
        self.audit = audit  # a callable (Store.log_outbox) or a jsonl Path

    def _audit(self, rec: dict) -> None:
        if callable(self.audit):
            self.audit(rec)
        elif self.audit is not None:
            _append_jsonl(Path(self.audit), rec)

    def record_intent(self, msg: OutboxMessage, plan_hash: str, approval: dict, day: Optional[int] = None) -> dict:
        if msg.action_id in self.records:
            return self.records[msg.action_id]
        rec = {"msg": msg.model_dump(), "state": "intent", "plan_hash": plan_hash, "approval": approval,
               "attempts": 0, "result": None, "day": day}
        self.records[msg.action_id] = rec
        self._audit({"phase": "intent", "action_id": msg.action_id, "key": msg.key})
        return rec

    def pending(self) -> list[str]:
        return [a for a, r in self.records.items() if r["state"] in IN_FLIGHT]

    def delivered(self, action_id: str) -> bool:
        r = self.records.get(action_id)
        return bool(r and r["state"] in ACKED)

    def mark_dispatched(self, action_id: str) -> None:
        """Call, then PERSIST, before the provider call."""
        rec = self.records[action_id]
        rec["state"] = "dispatched"
        rec["attempts"] += 1
        self._audit({"phase": "dispatched", "action_id": action_id, "key": rec["msg"]["key"],
                     "attempt": rec["attempts"]})

    def send(self, action_id: str) -> str:
        """Send with the provider-side idempotency key. "delivered" | "already_delivered" (provider: duplicate).
        Raises TransportError on a (simulated) failure; the row stays `dispatched` for a retry."""
        outcome = self.transport.deliver(OutboxMessage.model_validate(self.records[action_id]["msg"]))
        if outcome not in ("delivered", "already_delivered"):
            raise TransportError("provider returned no recognized acknowledgement")
        return outcome

    def mark_acknowledged(self, action_id: str, outcome: str) -> None:
        rec = self.records[action_id]
        rec["state"] = "acknowledged"
        rec["result"] = outcome
        self._audit({"phase": "acknowledged", "action_id": action_id, "key": rec["msg"]["key"], "outcome": outcome})

    # kept for callers written against the pre-G3 API
    mark_delivered = mark_acknowledged

    def mark_obsolete(self, action_id: str, reason: str, archive: list) -> dict:
        """Never sent: move the row out of the live outbox into `archive` with the reason."""
        rec = self.records.pop(action_id)
        rec["state"] = "obsolete"
        rec["reason"] = reason
        archive.append(rec)
        self._audit({"phase": "obsolete", "action_id": action_id, "key": rec["msg"]["key"], "reason": reason})
        return rec

    def provider_has(self, action_id: str) -> Optional[bool]:
        """Ask the provider whether it accepted this row's key; None if the provider has no status query."""
        lookup = getattr(self.transport, "lookup", None)
        if lookup is None:
            return None
        try:
            result = lookup(self.records[action_id]["msg"]["key"])
        except (TransportError, OSError, sqlite3.Error):
            return None
        return result if isinstance(result, bool) else None


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
