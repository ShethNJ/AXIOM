"""`C7Agent` adapter for Axiom v6 through the mission service (deterministic configuration: rules interpreter,
model budget 0). Missions persist under $CPATH_V6_MISSIONS; the adapter's own checkpoint lives in the item
workspace, so a harness restart (fresh object, same directory) resumes the same mission."""
from __future__ import annotations

import json
from pathlib import Path

from cpath.schemas import ModelUsage
from cpath.v6 import service
from cpath.v6.interfaces import EnvAction, EnvObservation


class V6Agent:
    name = "axiom-v6-deterministic"

    def __init__(self, workspace: Path):
        self.ws = Path(workspace)
        self.ck = self.ws / "agent.json"
        self.state = json.loads(self.ck.read_text(encoding="utf-8")) if self.ck.exists() else None

    def start(self, objective: str, project: dict, authority: dict) -> None:
        p = self.ws / "project.json"
        p.write_text(json.dumps(project), encoding="utf-8")
        v = service.create_mission(objective, str(p), evaluation_context={"track": "c7", "authority": authority})
        self.state = {"mid": v.mission_id, "cursor": len(v.trace) + 1}
        self.ck.write_text(json.dumps(self.state), encoding="utf-8")

    def step(self, obs: EnvObservation) -> list[EnvAction]:
        if obs.done:
            return []
        service.inject_event(self.state["mid"], "evaluation_observation", obs.model_dump(mode="json"))
        v = service.step(self.state["mid"])
        acts: list[EnvAction] = []
        for t in v.trace:
            if t.seq >= self.state["cursor"]:
                acts += [EnvAction.model_validate(a) for a in t.detail.get("env_actions", [])]
                self.state["cursor"] = t.seq + 1
        self.ck.write_text(json.dumps(self.state), encoding="utf-8")
        return acts

    def usage(self) -> list[ModelUsage]:
        return []  # no model calls in this configuration
