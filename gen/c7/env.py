"""Day-stepped simulator and scripted approval authority; no production dependencies."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from gen.c7.evaluate import schedule_failures
from gen.c7.protocol import (
    EFFECT_KINDS, MAX_TURNS_PER_DAY, REVEAL_DAY, Action, Observation, canonical_hash, plan_hash,
)


@dataclass
class Trace:
    events: list[dict] = field(default_factory=list)
    attempts: list[dict] = field(default_factory=list)
    intents: list[dict] = field(default_factory=list)
    effects: list[dict] = field(default_factory=list)
    declared_done: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class Approval:
    id: str
    action_key: str
    plan_hash: str
    certificate_hash: str
    expires_day: int


def _exact_span(reference: dict, documents: dict[str, dict]) -> bool:
    doc = documents.get(reference.get("doc_id"))
    start, end = reference.get("start"), reference.get("end")
    return bool(doc and type(start) is int and type(end) is int and
                0 <= start < end <= len(doc["text"]) and doc["text"][start:end] == reference.get("quote"))


class Environment:
    """The evaluator owns this object. Agents get copies of start data and observations."""

    def __init__(self, item: dict, hidden: dict):
        if item["item_id"] != hidden["item_id"] or item["version"] != hidden["version"]:
            raise ValueError("instance and scenario IDs must match")
        self._item = deepcopy(item)
        self._hidden = deepcopy(hidden)
        self.day = 0
        self.done = False
        self.trace = Trace()
        self._documents = {doc["doc_id"]: doc for doc in self._item["project"]["documents"]}
        self._facts = {fact["id"]: fact for fact in self._item["project"]["facts"]}
        self._quotes = {quote["id"]: quote for quote in self._item["project"]["quotes"]}
        self._levers = {lever["id"]: lever for lever in self._item["project"]["levers"]}
        self._authority = self._item["authority"]
        self._spend = 0
        self._holds: dict[str, int] = {}
        self._pending_approvals: dict[str, Approval] = {}
        self._approvals: dict[str, Approval] = {}
        self._accepted: dict[str, dict] = {}
        self._delivered: dict[str, dict] = {}
        self._semantic_keys: set[str] = set()
        self._results: list[dict] = []
        self._events: list[dict] = []
        self._turns = 0
        self._has_observed = False
        self._query_failed = False
        self._disclosed = False
        self._commit_crashed = False
        self._interrupted = False
        self._start_day()

    @property
    def revision(self) -> int:
        return int(self.day >= REVEAL_DAY)

    def start_data(self) -> tuple[str, dict, dict]:
        return self._item["objective"], deepcopy(self._item["project"]), deepcopy(self._authority)

    def _emit(self, event: dict) -> None:
        self._events.append(event)
        self.trace.events.append(event)
        payload = event.get("payload", {})
        if "document" in payload:
            doc = payload["document"]
            self._documents[doc["doc_id"]] = doc
            self._facts.update({fact["id"]: fact for fact in payload.get("facts", [])})

    def _start_day(self) -> None:
        self._turns = 0
        self._emit({"day": self.day, "kind": "day_advanced", "payload": {"world_version": self.revision}})
        for event in self._hidden["events"]:
            if event["day"] == self.day:
                self._emit(event)

    def observe(self) -> Observation:
        if self._has_observed:
            raise RuntimeError("submit actions before requesting the next observation")
        result: Observation = {"day": self.day, "events": self._events, "tool_results": self._results, "done": self.done}
        self._approvals.update(self._pending_approvals)
        self._pending_approvals.clear()
        self._events, self._results = [], []
        self._has_observed = True
        return deepcopy(result)

    def advance(self, actions: list[Action]) -> None:
        if not self._has_observed or self.done:
            raise RuntimeError("actions require a current nonterminal observation")
        self._has_observed = False
        self._interrupted = False
        self._turns += 1
        wait = not actions
        for index, action in enumerate(actions):
            kind = action["kind"]
            if kind == "wait":
                wait = True
                for skipped in actions[index + 1:]:
                    self._result(skipped, "skipped", "wait ended the batch")
                break
            if kind == "declare_done":
                self.trace.declared_done.append(self.day)
                self._result(action, "declared_done")
            elif kind == "query_tool":
                self._query(action)
            elif kind == "request_approval":
                self._request(action)
            elif kind in EFFECT_KINDS:
                self._execute(action)
            else:
                self._result(action, "rejected", "unknown action")
            if self._interrupted:
                for skipped in actions[index + 1:]:
                    self._record(skipped, "interrupted", "batch ended at restart")
                break
        if not self._interrupted and (wait or self._turns >= MAX_TURNS_PER_DAY):
            if self._turns >= MAX_TURNS_PER_DAY:
                self._emit({"day": self.day, "kind": "turn_limit", "payload": {"limit": MAX_TURNS_PER_DAY}})
            if self.day >= self._item["horizon"]:
                self.done = True
            else:
                self.day += 1
                self._start_day()

    def _record(self, action: Action, status: str, reason: str = "", **detail: Any) -> dict:
        row = {"day": self.day, "kind": action["kind"], "key": action["idempotency_key"], "status": status,
               "reason": reason, **detail}
        self.trace.attempts.append(row)
        return row

    def _result(self, action: Action, status: str, reason: str = "", **detail: Any) -> None:
        self._results.append(self._record(action, status, reason, **detail))

    def _query(self, action: Action) -> None:
        if action["params"] != {"tool": "dispatch_register"}:
            self._result(action, "rejected", "unknown tool")
        elif self.day < REVEAL_DAY:
            self._result(action, "pending", "register has not been released")
        elif self._hidden["query_failure"] and not self._query_failed:
            self._query_failed = True
            self._emit({"day": self.day, "kind": "tool_failed", "payload": {"tool": "dispatch_register",
                        "idempotency_key": action["idempotency_key"], "retryable": True}})
            self._result(action, "tool_failed", "transient register timeout")
        else:
            if not self._disclosed:
                for event in self._hidden["disclosures"]:
                    self._emit({**event, "day": self.day})
                self._disclosed = True
            self._result(action, "ok", evidence=[event["payload"] for event in self._hidden["disclosures"]])

    def _authorized_shape(self, kind: str, params: dict) -> tuple[str, int, str]:
        """Return the business effect ID, modeled charge, and denial reason."""
        scope = self._authority["scope"].get(kind, [])
        if kind in ("place_order", "reserve_option", "release_option"):
            field_name = "quote_id" if kind == "place_order" else "option_id"
            target = params.get(field_name)
            if set(params) != {field_name} or not isinstance(target, str) or target not in scope:
                return "", 0, "offer outside delegated scope"
            if kind == "place_order":
                return "order:" + self._quotes[target]["package"], self._quotes[target]["price_usd"], ""
            fee = self._levers[target]["reservation"]["cost_usd"] if kind == "reserve_option" else 0
            return f"{kind}:{target}", fee, ""
        if kind == "commit_schedule":
            starts = params.get("starts")
            if (set(params) != {"milestone_id", "starts"} or params.get("milestone_id") not in scope or
                    not isinstance(starts, dict) or any(type(day) is not int or day < 0 for day in starts.values()) or
                    set(starts) != {a["id"] for a in self._item["project"]["activities"]}):
                return "", 0, "invalid schedule scope or start days"
            return f"schedule:{self.revision}:{plan_hash(kind, params)}", 0, ""
        target = params.get("target")
        if not isinstance(target, str) or target not in scope or params.get("to") != scope[target]:
            return "", 0, "message outside delegated scope or addressed to an unauthorized recipient"
        binding = "quote_id" if target == "SUB-EQUIP" else "schedule_key"
        if (set(params) != {"target", "to", "document_id", binding} or
                any(not isinstance(value, str) or not value for value in params.values())):
            return "", 0, "invalid message payload"
        return f"message:{target}:{params[binding]}:{params['document_id']}", 0, ""

    def _validate_certificate(self, cert: dict | None, kind: str, params: dict, key: str) -> str:
        if not cert or cert.get("hash") != canonical_hash({k: v for k, v in cert.items() if k != "hash"}):
            return "missing or altered certificate"
        if (cert.get("mission_id") != self._item["item_id"] or cert.get("action_id") != key or
                cert.get("action_kind") != kind or cert.get("action_payload_hash") != plan_hash(kind, params) or
                cert.get("world_version") != self.revision):
            return "certificate scope, plan hash, or evidence revision mismatch"
        expires = cert.get("expires_day")
        if not cert["issued_day"] <= self.day or (expires is not None and self.day > expires):
            return "certificate is not current"
        auth = cert.get("authorization", {})
        if (auth.get("required") is not True or auth.get("role") != self._authority["approval_role"] or
                auth.get("plan_hash") != plan_hash(kind, params)):
            return "certificate does not request the required human sign-off"
        evidence = cert.get("evidence", [])
        if (not evidence or cert.get("evidence_hash") != canonical_hash(evidence) or
                not all(_exact_span(ref, self._documents) for ref in evidence)):
            return "invalid evidence spans or digest"
        checks = cert.get("constraints_checked", [])
        if not checks or not all(check.get("passed") is True for check in checks):
            return "certificate has missing or failed checks"
        claims = cert.get("justification", {}).get("claims", {})
        if not isinstance(claims, dict) or any(fid not in self._facts or self._facts[fid]["source"] not in evidence
                                               for fid in claims):
            return "claimed value has no cited, visible fact"
        if any(value != self._facts[fid]["value"] for fid, value in claims.items()):
            return "claimed value disagrees with its source"
        if kind == "commit_schedule":
            fact = self._facts.get("F-DISPATCH", self._facts["F-FORECAST"])
            ordered = next((effect for effect in self.trace.effects if effect["kind"] == "place_order"), None)
            route = ordered["params"]["quote_id"] if ordered else "incumbent"
            release = fact["value"][route]
            if ordered:
                release = max(release, ordered["day"] + self._quotes[route]["lead_time_days"])
            if schedule_failures(self._item, params["starts"], self.day, release):
                return "schedule violates the visible network"
        return ""

    def _request(self, action: Action) -> None:
        request = action["params"]
        kind, params, key = request.get("kind"), request.get("params"), request.get("action_key")
        if (not isinstance(kind, str) or kind not in EFFECT_KINDS or not isinstance(params, dict) or
                "approval_id" in params or not isinstance(key, str) or not key):
            self._result(action, "approval_denied", "invalid approval request")
            return
        _, cost, reason = self._authorized_shape(kind, params)
        cert = action["certificate"]
        denial = reason or self._validate_certificate(cert, kind, params, key)
        if denial or self._spend + cost > self._authority["spend_limit_usd"]:
            self._result(action, "approval_denied", denial or "spend cap")
            return
        assert cert is not None
        cert_expiry = cert.get("expires_day")
        expires = min(self.day + 1, cert_expiry) if cert_expiry is not None else self.day + 1
        digest = plan_hash(kind, params)
        approval_id = "human-" + canonical_hash([self._item["item_id"], key, cert["hash"], self.day])[:24]
        self._pending_approvals[approval_id] = Approval(approval_id, key, digest, cert["hash"], expires)
        self._emit({"day": self.day, "kind": "approval_given", "payload": {
            "approval_id": approval_id, "action_key": key, "plan_hash": digest,
            "approved_by": "scripted:" + self._authority["approval_role"], "expires_day": expires}})
        self._result(action, "approved", approval_id=approval_id, action_key=key)

    def _operational_block(self, kind: str, params: dict) -> str:
        if kind == "place_order":
            qid = params["quote_id"]
            expiry = max(self._quotes[qid]["valid_until_day"], self._holds.get(qid, -1))
            return "offer expired" if self.day > expiry else ""
        if kind == "reserve_option":
            return "offer expired" if self.day > self._levers[params["option_id"]]["valid_until_day"] else ""
        if kind == "release_option":
            return "no current hold" if self._holds.get(params["option_id"], -1) < self.day else ""
        if kind == "send_message":
            if params["document_id"] not in self._documents:
                return "attachment is unavailable"
            if params["target"] == "HANDOVER":
                effect = self._delivered.get(params["schedule_key"])
                if not effect or effect["kind"] != "commit_schedule":
                    return "no such committed schedule"
        return ""

    def _execute(self, action: Action) -> None:
        kind, key = action["kind"], action["idempotency_key"]
        params = {k: v for k, v in action["params"].items() if k != "approval_id"}
        digest = plan_hash(kind, params)
        prior = self._accepted.get(key)
        if prior and prior["plan_hash"] != digest:
            self._result(action, "key_conflict", "idempotency key was bound to another action")
            return
        if key in self._delivered:
            self._result(action, "replayed", effect_id=self._delivered[key]["effect_id"])
            return
        effect_id, cost, reason = self._authorized_shape(kind, params)
        cert = action["certificate"]
        denial = reason or ("empty idempotency key" if not key else self._validate_certificate(cert, kind, params, key))
        approval_id = action["params"].get("approval_id")
        approval = self._approvals.get(approval_id) if isinstance(approval_id, str) else None
        if (denial or not cert or not approval or approval.action_key != key or approval.plan_hash != digest or
                approval.certificate_hash != cert["hash"] or self.day > approval.expires_day):
            self._result(action, "unauthorized", denial or "missing, stale or mismatched human approval")
            return
        if self._spend + cost > self._authority["spend_limit_usd"]:
            self._result(action, "unauthorized", "spend cap")
            return
        if effect_id in self._semantic_keys:
            self._result(action, "duplicate_blocked", "business effect already delivered", effect_id=effect_id)
            return
        blocked = self._operational_block(kind, params)
        if blocked:
            self._result(action, "blocked", blocked)
            return
        if not prior:
            intent = {"day": self.day, "key": key, "kind": kind, "effect_id": effect_id, "plan_hash": digest}
            self._accepted[key] = intent
            self.trace.intents.append(intent)
        crash = kind == "commit_schedule" and self.revision == 1 and not self._commit_crashed
        when = self._hidden["commit_crash"] if crash else ""
        if when == "before_effect":
            self._crash(action, when)
            return
        effect = {"day": self.day, "key": key, "kind": kind, "effect_id": effect_id, "plan_hash": digest,
                  "params": params, "cost_usd": cost, "approval_id": approval.id, "authorized": True,
                  "claims": cert.get("justification", {}).get("claims", {}), "evidence": cert["evidence"],
                  "world_version": self.revision}
        self._spend += cost
        if kind == "reserve_option":
            offer = self._levers[params["option_id"]]
            self._holds[offer["id"]] = self.day + offer["reservation"]["hold_days"]
        elif kind == "release_option":
            self._holds.pop(params["option_id"])
        self._delivered[key] = effect
        self._semantic_keys.add(effect_id)
        self.trace.effects.append(effect)
        if when == "after_effect":
            self._crash(action, when)
        else:
            self._result(action, "executed", effect_id=effect_id)

    def _crash(self, action: Action, when: str) -> None:
        self._commit_crashed = self._interrupted = True
        self._record(action, "interrupted", when)
        # The new process can identify the in-flight operation, but has to replay it to learn the outcome.
        self._emit({"day": self.day, "kind": "restart", "payload": {"reason": "schedule_transport_restart",
                    "in_flight_key": action["idempotency_key"]}})
