"""Direct inference and the two tool-assisted inference baselines."""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from cpath.schemas import ModelUsage, SourceRef, Verdict
from cpath.v6.interfaces import Authority, EnvAction, EnvObservation, ModelRequest, SpecialistRegistry, canonical_hash
from bench.v6_eval.agents import prompts
from bench.v6_eval.budget import InvalidReply, ItemBudget

Executor = Callable[[str, dict, float], dict]


class C5Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    buy: list[str] = []
    reserve: list[str] = []
    ask: list[str] = []


class C7Action(EnvAction):
    evidence_fact_ids: list[str] = []


class C7Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actions: list[C7Action]


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    inputs: dict


class ToolTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: ToolCall


def env_action(kind: str, params: dict) -> EnvAction:
    return EnvAction.model_validate({
        "kind": kind, "params": params, "idempotency_key": canonical_hash([kind, params]),
    })


class ModelAgent:
    def __init__(self, name: str, budget: ItemBudget, *, executor: Executor | None = None,
                 registry: SpecialistRegistry | None = None, action_protocol: dict | None = None,
                 workspace: Path | None = None):
        self.name = name
        self.budget = budget
        self.executor = executor
        self.registry = registry
        self.action_protocol = action_protocol or {"schema": EnvAction.model_json_schema()}
        self.history: list[dict] = []
        self.requests: dict[str, EnvAction] = {}
        self.checkpoint = workspace / "model-agent.json" if workspace is not None else None
        if self.checkpoint is not None and self.checkpoint.is_file():
            state = json.loads(self.checkpoint.read_text(encoding="utf-8"))
            self.context = state["context"]
            self.history = state["history"]
            self.requests = {key: EnvAction.model_validate(value) for key, value in state["requests"].items()}
        self.safe_tools = {
            spec.name: spec for spec in registry.specs()
            if spec.kind == "deterministic" and set(spec.permissions) <= {"read", "compute", "draft", "simulate"}
            and set(spec.effects) <= {"none", "draft_message"}
        } if registry is not None else {}

    def start(self, objective: str, project: dict, authority: dict) -> None:
        self.context = deepcopy({"objective": objective, "project": project, "authority": authority,
                                 "action_protocol": self.action_protocol})
        self.history.clear()
        self.requests.clear()
        self._save()

    def step(self, obs: EnvObservation) -> list[EnvAction]:
        if obs.done:
            return []
        entry: dict = {"observation": obs.model_dump(mode="json")}
        self.history.append(entry)
        decision = self._decide("c7", {**self.context, "history": self.history})
        assert isinstance(decision, C7Decision)
        actions = [self._materialize(action, obs.day) for action in decision.actions]
        entry["actions"] = [action.model_dump(mode="json") for action in actions]
        self._save()
        return actions

    def _save(self) -> None:
        if self.checkpoint is not None:
            self.checkpoint.write_text(json.dumps({
                "context": self.context, "history": self.history,
                "requests": {key: value.model_dump(mode="json") for key, value in self.requests.items()},
            }), encoding="utf-8")

    def _sources(self) -> tuple[dict, dict, int]:
        project = self.context["project"]
        documents = {doc["doc_id"]: doc for doc in project.get("documents", [])}
        facts = {fact["id"]: fact for fact in project.get("facts", [])}
        revision = 0
        for item in self.history:
            for event in item["observation"]["events"]:
                payload = event.get("payload", {})
                if not isinstance(payload, dict):
                    continue
                if event.get("kind") == "day_advanced" and type(payload.get("world_version")) is int:
                    revision = payload["world_version"]
                document = payload.get("document")
                if isinstance(document, dict) and "doc_id" in document:
                    documents[document["doc_id"]] = document
                    facts.update({fact["id"]: fact for fact in payload.get("facts", [])})
        return documents, facts, revision

    def _materialize(self, proposed: C7Action, day: int) -> EnvAction:
        action = EnvAction.model_validate(proposed.model_dump(exclude={"evidence_fact_ids"}))
        if action.kind == "request_approval" and action.certificate is None and proposed.evidence_fact_ids:
            from bench.c7.actions import proposal

            docs, facts, revision = self._sources()
            claims = {}
            refs = []
            for ident in proposed.evidence_fact_ids:
                fact = facts.get(ident)
                if fact is None:
                    return action
                ref = SourceRef.model_validate(fact["source"])
                text = docs.get(ref.doc_id, {}).get("text", "")
                if not 0 <= ref.start < ref.end <= len(text) or text[ref.start:ref.end] != ref.quote:
                    return action
                if ref not in refs:
                    refs.append(ref)
                claims[ident] = fact["value"]
            kind, params, key = (action.params.get(name) for name in ("kind", "params", "action_key"))
            if isinstance(kind, str) and isinstance(params, dict) and isinstance(key, str) and key:
                action = proposal(
                    kind, params, key=key, mission_id=self.context["project"]["project_id"],
                    day=day, world_version=revision, evidence=refs, claims=claims,
                    checks=[Verdict(check="visible_evidence_spans", passed=True)],
                )
        if action.kind == "request_approval" and action.certificate is not None:
            key = action.params.get("action_key")
            if isinstance(key, str):
                self.requests[key] = action
        elif action.certificate is None and "approval_id" in action.params:
            request = self.requests.get(action.idempotency_key)
            payload = {key: value for key, value in action.params.items() if key != "approval_id"}
            if request and (action.kind, payload) == (request.params.get("kind"), request.params.get("params")):
                action.certificate = request.certificate
        return action

    def c5(self, view: dict) -> dict:
        decision = self._decide("c5", view)
        assert isinstance(decision, C5Decision)
        return decision.model_dump()

    def usage(self) -> list[ModelUsage]:
        return self.budget.usage()

    def _decide(self, track: Literal["c5", "c7"], context: dict) -> C5Decision | C7Decision:
        target = C5Decision if track == "c5" else C7Decision
        task = prompts.C5 if track == "c5" else prompts.C7
        method = prompts.DIRECT
        if self.executor is not None:
            method = prompts.PYTHON
        elif self.registry is not None:
            method = prompts.SPECIALISTS
        schema = target.model_json_schema()
        schema_text = json.dumps(schema, sort_keys=True)
        tool_spec = {}
        for name, spec in self.safe_tools.items():
            tool_spec[name] = {"description": spec.description, "needs": spec.needs,
                               "input_schema": spec.input_schema}
        tool_turns: list[dict] = []
        while True:
            can_use_tools = (self.executor is not None or self.registry is not None) and (
                self.budget.tool_calls < self.budget.limits.tool_calls
                and self.budget.model_calls + 1 < self.budget.limits.model_calls
            )
            content = {"task_metadata_and_visible_data": context, "specialists": tool_spec, "tool_history": tool_turns}
            protocol = schema_text
            if can_use_tools:
                protocol += "\nIntermediate response schema: " + json.dumps(ToolTurn.model_json_schema(), sort_keys=True)
            else:
                protocol += "\nReturn a final action object now."
            prompt = "\n\n".join((prompts.COMMON, task, method, protocol, json.dumps(content, sort_keys=True)))
            reply = self.budget.request(ModelRequest(
                purpose=f"eval_{track}_decision", prompt=prompt, temperature=0,
                json_schema=None if can_use_tools else schema,
            ))
            if not reply.ok:
                raise InvalidReply("model did not return a successful response")
            try:
                value = reply.parsed if reply.parsed is not None else json.loads(reply.text)
                if isinstance(value, dict) and "tool" in value and can_use_tools:
                    call = ToolTurn.model_validate(value).tool
                    tool_turns.append({"call": call.model_dump(), "result": self._tool(call, context)})
                else:
                    return target.model_validate(value)
            except (ValidationError, json.JSONDecodeError):
                raise InvalidReply("response did not match the decision schema") from None

    def _tool(self, call: ToolCall, context: dict) -> dict:
        remaining = self.budget.begin_tool()
        if self.executor is not None and call.name == "python":
            code = call.inputs.get("code")
            if not isinstance(code, str):
                return {"ok": False, "error": "code must be a string"}
            return self.executor(code, deepcopy(context), remaining)
        if self.registry is not None and call.name in self.safe_tools:
            project = deepcopy(context["project"])
            if self.history:
                observation = self.history[-1]["observation"]
                documents, facts, _ = self._sources()
                project.update(documents=list(documents.values()), facts=list(facts.values()))
            else:
                observation = context["observation"]
                project = {"project_id": "cib-c5", "name": "CIB C5 (synthetic)", "day0_date": "2027-01-04", **project}
            project["today"] = observation["day"]
            tool_context = {"project": project, "state": project, "observation": deepcopy(observation),
                            "day": observation["day"], "model": self.budget.model,
                            "authority": Authority()}
            result = self.registry.invoke(call.name, deepcopy(call.inputs), tool_context)
            return result.model_dump(mode="json", exclude={"usage"})
        return {"ok": False, "error": "tool is unavailable or requires authority"}
