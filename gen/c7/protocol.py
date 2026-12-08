"""JSON conventions shared by the independent simulator and typed adapter."""
from __future__ import annotations

import hashlib
import json
from typing import Any, TypedDict

VERSION = "c7-1"
REVEAL_DAY = 3
HORIZON = 6
MAX_TURNS_PER_DAY = 16
EFFECT_KINDS = frozenset({"send_message", "place_order", "reserve_option", "release_option", "commit_schedule"})


class Action(TypedDict):
    kind: str
    params: dict[str, Any]
    idempotency_key: str
    certificate: dict[str, Any] | None


class Observation(TypedDict):
    day: int
    events: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    done: bool


def canonical_hash(value: Any) -> str:
    blob = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def plan_hash(kind: str, params: dict) -> str:
    payload = {key: value for key, value in params.items() if key != "approval_id"}
    return canonical_hash({"kind": kind, "params": payload})


def evidence_event(day: int, kind: str, document: dict, facts: list[dict]) -> dict:
    return {"day": day, "kind": kind, "payload": {"document": document, "facts": facts, "trust": "untrusted"}}
