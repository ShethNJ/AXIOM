"""Adapters for the production rules dispatcher and v6 mission service."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict
from inspect import signature
import json
from pathlib import Path
from typing import Protocol

from pydantic import ValidationError

from cpath import dispatch
from cpath.project import quote_ok
from cpath.schemas import Document, Envelope, Fact, ModelUsage, ProjectState, Verdict
from cpath.v6.interfaces import EnvAction, EnvObservation, MissionView, SpecialistRegistry, canonical_hash
from bench.v6_eval.agents.model import C5Decision, env_action
from bench.v6_eval.budget import ItemBudget, Pending


class MissionService(Protocol):
    def create_mission(self, objective: str, project_path: str = "", model_budget_usd: float = 0.0,
                       interpreter_model: str = "", *, evaluation_context: dict) -> MissionView: ...
    def step(self, mission_id: str) -> MissionView: ...
    def get_view(self, mission_id: str) -> MissionView: ...
    def inject_event(self, mission_id: str, kind: str, payload: dict) -> MissionView: ...


def production_service() -> MissionService:
    from cpath.v6 import service

    if "evaluation_context" not in signature(service.create_mission).parameters:
        raise Pending("mission service evaluation bridge unavailable")
    return service  # type: ignore[return-value]


class RulesAgent:
    """Use the v5 rules/route on each visible revision, with a local simulated outbox."""

    name = "v5"

    def __init__(self, workspace: Path):
        self.workspace = workspace
        self.checkpoint = workspace / "rules-agent.json"
        self.request: EnvAction | None = None
        self.revision = 0
        self.delivered: set[str] = set()
        if self.checkpoint.is_file():
            state = json.loads(self.checkpoint.read_text(encoding="utf-8"))
            self.objective = state["objective"]
            self.project = ProjectState.model_validate(state["project"])
            self.scope = state["scope"]
            self.revision = state["revision"]
            self.delivered = set(state["delivered"])
            if state["request"] is not None:
                self.request = EnvAction.model_validate(state["request"])

    def start(self, objective: str, project: dict, authority: dict) -> None:
        self.objective = objective
        self.project = ProjectState.model_validate(project)
        self.scope = authority.get("scope", {})
        self._save()

    def _save(self) -> None:
        state = {"objective": self.objective, "project": self.project.model_dump(mode="json"), "scope": self.scope,
                 "revision": self.revision, "request": self.request.model_dump(mode="json") if self.request else None,
                 "delivered": sorted(self.delivered)}
        self.checkpoint.write_text(json.dumps(state), encoding="utf-8")

    def step(self, obs: EnvObservation) -> list[EnvAction]:
        if obs.done:
            return []
        self.project.today = obs.day
        documents = {doc.doc_id: doc for doc in self.project.documents}
        facts = {fact.id: fact for fact in self.project.facts}
        for event in obs.events:
            payload = event.get("payload")
            data = payload.get("document") if isinstance(payload, dict) else event.get("document")
            if event.get("kind") == "day_advanced" and isinstance(payload, dict):
                revision = payload.get("world_version")
                if type(revision) is int and revision != self.revision:
                    self.revision, self.request = revision, None
            if isinstance(data, dict):
                try:
                    doc = Document.model_validate(data)
                    updated = [Fact.model_validate(fact) for fact in payload.get("facts", [])] if payload else []
                except ValidationError:
                    continue
                documents[doc.doc_id] = doc
                facts.update({fact.id: fact for fact in updated})
        self.delivered.update(
            result["key"] for result in obs.tool_results
            if result.get("status") in {"executed", "replayed"} and isinstance(result.get("key"), str)
        )
        self.project.documents = list(documents.values())
        self.project.facts = list(facts.values())
        envelope = dispatch.do_job(self.objective, self.project, store_dir=self.workspace / "rules-runtime")
        report = {"result": envelope.result, "sources": [src.model_dump(mode="json") for src in envelope.sources]}
        action = None if envelope.needs_human else self._proposal(envelope, obs)
        self._save()
        if action is not None:
            return [action]
        if not envelope.needs_human and envelope.analyzer == "diagnose":
            return [env_action("declare_done", report)]
        return [env_action("wait", {"status": "needs_human", "reason": envelope.reason or
                                   "v5 route does not issue benchmark-certified actions", **report})]

    def _proposal(self, envelope: Envelope, obs: EnvObservation) -> EnvAction | None:
        result = envelope.result
        quote = result.get("chosen_quote_id")
        plan = result.get("schedule")
        milestone_ids = self.scope.get("commit_schedule", [])
        if envelope.analyzer == "procurement" and quote in self.scope.get("place_order", []):
            kind, params = "place_order", {"quote_id": quote}
        elif (
            envelope.analyzer == "logistics" and len(milestone_ids) == 1 and isinstance(plan, dict)
            and plan.keys() == {activity.id for activity in self.project.activities}
        ):
            kind, params = "commit_schedule", {"milestone_id": milestone_ids[0],
                                                "starts": {ident: days[0] for ident, days in plan.items()}}
        else:
            return None
        evidence = envelope.sources
        if not evidence or not all(quote_ok(self.project, ref) for ref in evidence):
            return None
        from bench.c7.actions import approved_action, proposal

        key = canonical_hash([kind, params, self.revision])
        if key in self.delivered:
            return env_action("wait", {"status": "waiting_event"})
        if (self.request and self.request.params["action_key"] == key
                and self.request.certificate and self.request.certificate.expires_day is not None
                and self.request.certificate.expires_day >= obs.day):
            for event in obs.events:
                payload = event.get("payload", {})
                if (event.get("kind") == "approval_given" and payload.get("action_key") == key
                        and payload.get("plan_hash") == self.request.certificate.action_payload_hash):
                    return approved_action(self.request, payload["approval_id"])
            if any(event.get("kind") == "restart" for event in obs.events):
                for turn in obs.tool_results:
                    if turn.get("status") == "approved" and turn.get("action_key") == key:
                        return approved_action(self.request, turn["approval_id"])
            return env_action("wait", {"status": "waiting_approval"})
        self.request = proposal(
            kind, params, key=key, mission_id=self.project.project_id, day=obs.day, world_version=self.revision,
            evidence=evidence, claims={fact.id: fact.value for fact in self.project.facts if fact.source in evidence},
            checks=[*envelope.checks, Verdict(check="visible_evidence_spans", passed=True)],
        )
        return self.request

    def usage(self) -> list[ModelUsage]:
        return []


class MissionAgent:
    """Translates service views into environment intents. The simulator handles every side effect."""

    def __init__(self, name: str, budget: ItemBudget, workspace: Path, service: MissionService):
        self.name = name
        self.budget = budget
        self.workspace = workspace
        self.service = service
        self.project_index = 0
        self.checkpoint = workspace / "mission-agent.json"
        if self.checkpoint.is_file():
            state = json.loads(self.checkpoint.read_text(encoding="utf-8"))
            self.cursor = state["cursor"]
            self.view = service.get_view(state["mission_id"])

    def _save(self) -> None:
        self.checkpoint.write_text(json.dumps({"cursor": self.cursor, "mission_id": self.view.mission_id}),
                                   encoding="utf-8")

    def _start(self, objective: str, project: dict, context: dict) -> MissionView:
        self.project_index += 1
        path = self.workspace / f"project-{self.project_index}.json"
        path.write_text(json.dumps(project, sort_keys=True), encoding="utf-8")
        return self.service.create_mission(
            objective, str(path), self.budget.limits.model_usd, self.budget.model,
            evaluation_context=deepcopy({**context, "limits": asdict(self.budget.limits)}),
        )

    def start(self, objective: str, project: dict, authority: dict) -> None:
        self.view = self._start(objective, project, {"track": "c7", "authority": authority})
        self.cursor = 0
        self._save()

    def step(self, obs: EnvObservation) -> list[EnvAction]:
        if obs.done:
            return []
        self.budget.remaining_time()
        mission_id = self.view.mission_id
        self.service.inject_event(mission_id, "evaluation_observation", obs.model_dump(mode="json"))
        self.view = self.service.step(mission_id)
        actions: list[EnvAction] = []
        for record in sorted(self.view.trace, key=lambda step: step.seq):
            if record.seq < self.cursor:
                continue
            actions.extend(EnvAction.model_validate(value) for value in record.detail.get("env_actions", []))
            self.cursor = record.seq + 1
        self._save()
        return actions or [env_action("wait", {"status": self.view.status, "reason": self.view.reason})]

    def c5(self, view: dict) -> dict:
        objective = ("Choose which project levers to buy or reserve and which questions to ask this epoch. "
                     "Minimize expected total intervention, information, and milestone delay cost.")
        mission = self._start(objective, project_state_dict(view["project"]),
                              {"track": "c5", "public_view": view})
        while True:
            for record in reversed(mission.trace):
                if "c5_action" in record.detail:
                    return C5Decision.model_validate(record.detail["c5_action"]).model_dump()
            if mission.status in {"failed", "needs_human", "needs_clarification"}:
                raise ValueError("mission unable to produce a C5 decision")
            self.budget.remaining_time()
            before = (mission.status, len(mission.trace), mission.world_version)
            mission = self.service.step(mission.mission_id)
            if (mission.status, len(mission.trace), mission.world_version) == before or mission.status == "done" and not any(
                "c5_action" in step.detail for step in mission.trace
            ):
                raise ValueError("mission finished without a C5 decision")

    def usage(self) -> list[ModelUsage]:
        return self.budget.usage()


def project_state_dict(project: dict) -> dict:
    return {"project_id": "cib-c5", "name": "CIB C5 (synthetic)", "day0_date": "2027-01-04", **project}


def production_registry() -> SpecialistRegistry:
    # Kept out of import-time discovery so the v5, direct and dry-run systems work independently.
    try:
        from cpath.v6 import specialists
    except ImportError:
        raise Pending("v6 specialist registry unavailable") from None
    return specialists.Registry()
