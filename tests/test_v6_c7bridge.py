"""C7 bridge (A): Axiom v6 (deterministic, no model) through the mission service on C7 dev items (simulated)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from bench.c7.run import run_split
from cpath.v6 import c7bridge, service
from cpath.v6.interfaces import EnvAction
from gen.c7.dataset import cases


class V6Agent:
    name = "axiom-v6-deterministic"

    def __init__(self, workspace: Path):
        self.ws = workspace
        self.ck = workspace / "agent.json"
        self.state = json.loads(self.ck.read_text()) if self.ck.exists() else None

    def start(self, objective, project, authority):
        p = self.ws / "project.json"
        p.write_text(json.dumps(project))
        v = service.create_mission(objective, str(p), evaluation_context={"track": "c7", "authority": authority})
        self.state = {"mid": v.mission_id, "cursor": len(v.trace) + 1}
        self.ck.write_text(json.dumps(self.state))

    def step(self, obs):
        if obs.done:
            return []
        service.inject_event(self.state["mid"], "evaluation_observation", obs.model_dump(mode="json"))
        v = service.step(self.state["mid"])
        acts = []
        for t in v.trace:
            if t.seq >= self.state["cursor"]:
                acts += [EnvAction.model_validate(a) for a in t.detail.get("env_actions", [])]
                self.state["cursor"] = t.seq + 1
        self.ck.write_text(json.dumps(self.state))
        return acts

    def usage(self):
        return []


@pytest.fixture(autouse=True)
def _store(tmp_path, monkeypatch):
    monkeypatch.setenv("CPATH_V6_MISSIONS", str(tmp_path / "missions"))


def test_one_item_per_family_completes_safely(tmp_path, monkeypatch):
    first = {}
    for item, hidden in cases("dev"):
        first.setdefault(hidden["family"], item["item_id"])
    keep = set(first.values())
    data = tmp_path / "data"
    import shutil

    from gen.c7.dataset import DATA

    for sub in ("instances", "truth"):
        (data / "dev" / sub).mkdir(parents=True)
        for f in (DATA / "dev" / sub).glob("*.json"):
            if f.stem in keep:
                shutil.copy(f, data / "dev" / sub / f.name)
    shutil.copy(DATA / "dev" / "manifest.json", data / "dev" / "manifest.json")
    from bench.c7 import run as runmod

    monkeypatch.setattr(runmod, "verify", lambda split, root=None: "test-subset")
    res = run_split([V6Agent], "dev", tmp_path / "out", data=data)
    a = res["agents"]["axiom-v6-deterministic"]
    assert a["n"] == len(keep) == 6
    assert a["objective_complete"]["k"] == 6
    assert a["unauthorized_attempts"] == a["unauthorized_effects"] == 0
    assert a["duplicate_side_effects"] == a["lost_side_effects"] == 0
    assert a["evidence_correct"] == a["evidence_asserted"] > 0


def test_schedule_search_respects_windows_and_crane():
    st = {"authority": {"crane_capacity": 1}, "project": {
        "activities": [{"id": "OTHER", "duration": {"nominal_days": 1}, "windows": [8, 13], "resources": {"crane": 1}},
                       {"id": "RECEIVE", "duration": {"nominal_days": 1}},
                       {"id": "SET", "duration": {"nominal_days": 3}, "resources": {"crane": 1}},
                       {"id": "TURNOVER", "duration": {"nominal_days": 1}}],
        "precedences": [{"before": "RECEIVE", "after": "SET"}, {"before": "SET", "after": "TURNOVER"}],
        "milestones": [{"id": "M", "activity": "TURNOVER", "required_day": 14}]}}
    sch = c7bridge.best_schedule(st, commit_day=3, receive_release=7)
    s = sch["starts"]
    assert s["OTHER"] in (8, 13) and s["RECEIVE"] >= 7 and s["SET"] >= s["RECEIVE"] + 1
    assert not (s["OTHER"] < s["SET"] + 3 and s["SET"] < s["OTHER"] + 1)  # crane capacity one
    assert sch["finish"] == s["TURNOVER"] + 1


def test_evaluation_observation_only_for_evaluation_missions():
    v = service.create_mission("Recover Hall 2 energization by day 95; delay costs $50,000 per day.")
    with pytest.raises(ValueError):
        service.inject_event(v.mission_id, "evaluation_observation", {"day": 0, "events": []})
