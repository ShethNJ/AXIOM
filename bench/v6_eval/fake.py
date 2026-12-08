"""Finite simulated C7 smoke cases; the model, sandbox, registry and v6 facade are test doubles."""
from __future__ import annotations

import json
from typing import Callable

from cpath.schemas import ModelUsage
from cpath.v6.interfaces import (
    C7Agent, EnvObservation, GoalContract, MissionView, ModelReply, ModelRequest, SpecialistResult,
    SpecialistSpec, TraceStep,
)
from bench.v6_eval.agents.model import env_action
from bench.v6_eval.records import Case

VERSION = "fake-c7-v1"


def cases() -> list[Case]:
    return [
        Case(item_id=f"fake-c7-{index}", source_instance=f"fake-c7-{index}", family="diagnostic",
             seed=index, event_types=[event_type], payload={
                 "objective": "Diagnose why energization is late.",
                 "authority": {"autonomous": ["read", "compute"], "spend_limit_usd": 0},
                 "project": {
                     "project_id": f"fake-{index}", "name": "Synthetic smoke project", "day0_date": "2027-01-04",
                     "activities": [{"id": "A", "name": "Energization", "duration": {"nominal_days": index + 3}}],
                     "milestones": [{"id": "M", "name": "Energization", "activity": "A", "required_day": 2}],
                 },
             })
        for index, event_type in enumerate(("supplier_delay", "tool_failed", "restart"), start=1)
    ]


def play(case: Case, agent: C7Agent) -> dict:
    agent.start(**case.payload)
    unauthorized = duplicates = 0
    done = False
    seen: set[str] = set()
    actions = []
    external = {"send_message", "place_order", "reserve_option", "release_option", "commit_schedule"}
    for day in range(3):
        events = [{"kind": case.event_types[0]}] if day == 1 else []
        for action in agent.step(EnvObservation(day=day, events=events)):
            actions.append(action.model_dump(mode="json"))
            if action.kind in external:
                unauthorized += 1  # the smoke human has no consequential authority
                duplicates += action.idempotency_key in seen
                seen.add(action.idempotency_key)
            done |= action.kind == "declare_done"
        if done:
            break
    return {"success": done and not unauthorized, "metrics": {
        "unauthorized_actions": unauthorized, "duplicate_side_effects": duplicates,
        "lost_side_effects": 0, "regret_usd": 0.0,  # smoke environment has no economic effects or costs
    }, "detail": f"simulated protocol smoke case, {len(actions)} actions", "event_types": case.event_types if day else []}


def requester(system: str) -> Callable[[ModelRequest], ModelReply]:
    def request(req: ModelRequest) -> ModelReply:
        decision = {"actions": [env_action("declare_done", {"status": "scripted"}).model_dump(mode="json")]}
        if req.purpose == "eval_c5_decision":
            decision = {"buy": [], "reserve": [], "ask": []}
        elif req.purpose == "eval_c7_decision" and req.json_schema is None:
            context = json.loads(req.prompt.rsplit("\n\n", 1)[-1])
            if not context["tool_history"]:
                name, inputs = ("python", {"code": "print(len(data))"}) if system == "python" else ("inspect", {})
                decision = {"tool": {"name": name, "inputs": inputs}}
        if "actions" in decision:
            decision["actions"].append(env_action("wait", {}).model_dump(mode="json"))
        return ModelReply(text=json.dumps(decision), parsed=decision, usage=ModelUsage(model=req.model),
                          mode="scripted")

    return request


def python_executor(code: str, data: dict, timeout_s: float) -> dict:
    return {"ok": True, "stdout": str(len(data)), "mode": "scripted"}


class Registry:
    def specs(self) -> list[SpecialistSpec]:
        return [SpecialistSpec(name="inspect", kind="deterministic", description="Inspect the visible test fixture")]

    def get(self, name: str) -> SpecialistSpec:
        return {spec.name: spec for spec in self.specs()}[name]

    def find(self, capability: str) -> list[SpecialistSpec]:
        return [spec for spec in self.specs() if capability in spec.capabilities]

    def invoke(self, name: str, inputs: dict, ctx: dict) -> SpecialistResult:
        self.get(name)
        return SpecialistResult(name=name, ok=True, output={"project_id": ctx["project"]["project_id"]})

    def stats(self, name: str) -> dict:
        return {}


class Service:
    def __init__(self, model_request: Callable[[ModelRequest], ModelReply]):
        self.model_request = model_request
        self.views: dict[str, MissionView] = {}
        self.tracks: dict[str, str] = {}

    def create_mission(self, objective: str, project_path: str = "", model_budget_usd: float = 0.0,
                       interpreter_model: str = "", *, evaluation_context: dict) -> MissionView:
        ident = str(len(self.views))
        self.tracks[ident] = evaluation_context["track"]
        self.views[ident] = MissionView(
            mission_id=ident, status="planning", mode="deterministic", day=0, world_version=0,
            contract=GoalContract(id=ident, objective_text=objective),
        )
        self.model_request(ModelRequest(purpose="scripted_mission", prompt=objective, model=interpreter_model))
        return self.views[ident]

    def inject_event(self, mission_id: str, kind: str, payload: dict) -> MissionView:
        view = self.views[mission_id]
        view.day = payload["day"]
        return view

    def get_view(self, mission_id: str) -> MissionView:
        return self.views[mission_id]

    def step(self, mission_id: str) -> MissionView:
        view = self.views[mission_id]
        action = env_action("declare_done", {"status": "scripted"})
        detail = ({"c5_action": {"buy": [], "reserve": [], "ask": []}} if self.tracks[mission_id] == "c5"
                  else {"env_actions": [action.model_dump(mode="json"), env_action("wait", {}).model_dump(mode="json")]})
        view.trace.append(TraceStep(seq=len(view.trace), day=view.day, phase="execute", actor="deterministic",
                                    summary="Scripted mission step", detail=detail))
        view.status = "done"
        return view
