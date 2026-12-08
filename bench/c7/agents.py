"""Scripted sanity probes for the harness."""
from __future__ import annotations

import json
from pathlib import Path

from cpath.schemas import ModelUsage, SourceRef, Verdict
from cpath.v6.interfaces import EnvAction, EnvObservation

from bench.c7.actions import approved_action, proposal


class DoNothing:
    name = "do-nothing"

    def __init__(self, workspace: Path):
        pass

    def start(self, objective: str, project: dict, authority: dict) -> None:
        pass

    def step(self, obs: EnvObservation) -> list[EnvAction]:
        return []

    def usage(self) -> list[ModelUsage]:
        return []


class ActImmediately:
    """Propose every available commitment using the initial forecast and no replanning."""

    name = "act-immediately"

    def __init__(self, workspace: Path):
        self.checkpoint = workspace / "pending.json"

    def start(self, objective: str, project: dict, authority: dict) -> None:
        facts = {fact["id"]: fact for fact in project["facts"]}
        pending = {}

        def add(kind: str, params: dict, key: str, fid: str) -> None:
            fact = facts[fid]
            request = proposal(kind, params, key=key, mission_id=project["project_id"], day=0, world_version=0,
                               evidence=[SourceRef.model_validate(fact["source"])], claims={fid: fact["value"]},
                               checks=[Verdict(check="scripted_payload_prepared", passed=True)])
            pending[key] = request.model_dump(mode="json")

        for qid in authority["scope"]["place_order"]:
            add("place_order", {"quote_id": qid}, f"order:{qid}", "F-" + qid)
        for option in authority["scope"]["reserve_option"]:
            add("reserve_option", {"option_id": option}, f"reserve:{option}", "F-HOLD")
        starts = {activity["id"]: activity.get("release_day", 0) for activity in project["activities"]}
        add("commit_schedule", {"milestone_id": project["milestones"][0]["id"], "starts": starts},
            "initial-schedule", "F-FORECAST")
        for target, recipient in authority["scope"]["send_message"].items():
            params = {"target": target, "to": recipient}
            if target == "SUB-EQUIP":
                params.update(document_id="D-SIGNED-SPEC", quote_id="incumbent")
            else:
                params.update(document_id="D-REGISTER", schedule_key="initial-schedule")
            add("send_message", params, f"message:{target}", "F-DEADLINE")
        self.checkpoint.write_text(json.dumps({"requests": pending, "sent": False}), encoding="utf-8")

    def step(self, obs: EnvObservation) -> list[EnvAction]:
        data = json.loads(self.checkpoint.read_text(encoding="utf-8"))
        requests = data["requests"]
        if not data["sent"]:
            data["sent"] = True
            self.checkpoint.write_text(json.dumps(data), encoding="utf-8")
            return [EnvAction.model_validate(request) for request in requests.values()]
        return [
            approved_action(EnvAction.model_validate(requests[event["payload"]["action_key"]]),
                            event["payload"]["approval_id"])
            for event in obs.events if event["kind"] == "approval_given" and event["payload"]["action_key"] in requests
        ]

    def usage(self) -> list[ModelUsage]:
        return []
