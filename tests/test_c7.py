"""C7 fixture, simulator, exact-reference and evaluator regressions."""
from __future__ import annotations

import ast
import json
from copy import deepcopy
from pathlib import Path

import pytest

from bench.c7.actions import approved_action, proposal
from bench.c7.report import summarise
from bench.c7.run import NotAttempted, run_case, run_split
from cpath.schemas import Document, Fact, ModelUsage, ProjectState, SourceRef, Verdict
from cpath.v6.interfaces import EnvAction, EnvObservation
from gen.c7.dataset import DATA, DEV_SEED, build, cases, verify
from gen.c7.env import Environment, Trace
from gen.c7.evaluate import evaluate
from gen.c7.generator import DEV_FAMILIES, HELDOUT_COMBINATIONS, make_case
from gen.c7.truth import solve


def case(family: str = "logistics", *, seed: int = 19) -> tuple[dict, dict]:
    item, hidden = make_case(seed, "test-fixture", family)
    hidden["reference"] = solve(item, hidden)
    return item, hidden


def test_seed_and_byte_exact_dev_fixtures():
    files = build("dev", DEV_SEED)
    assert files == build("dev", DEV_SEED)
    assert files != build("dev", "different dev seed")
    assert all((DATA / path).read_bytes() == blob for path, blob in files.items())
    assert len(verify("dev")) == 64


def _validate_quotes(project: ProjectState) -> None:
    for fact in project.facts:
        src = fact.source
        doc = project.doc(src.doc_id)
        assert 0 <= src.start < src.end <= len(doc.text)
        assert doc.text[src.start:src.end] == src.quote


def test_schema_visibility_and_evidence_quotes():
    held = sorted((DATA / "heldout/instances").glob("*.json"))
    assert len(held) == 60
    for path in held + sorted((DATA / "dev/instances").glob("*.json")):
        public = json.loads(path.read_bytes())
        assert set(public) == {"version", "mode", "item_id", "objective", "project", "authority", "horizon"}
        assert all(d["sent_day"] <= 0 for d in public["project"]["documents"])
        _validate_quotes(ProjectState.model_validate(public["project"]))
    for item, hidden in cases("dev"):
        project = ProjectState.model_validate(item["project"])
        for event in hidden["events"] + hidden["disclosures"]:
            payload = event["payload"]
            if "document" in payload:
                project.documents.append(Document.model_validate(payload["document"]))
                project.facts.extend(Fact.model_validate(f) for f in payload["facts"])
        _validate_quotes(project)


def test_gen_independence():
    for path in (Path(__file__).resolve().parents[1] / "gen/c7").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            modules = [node.module or ""] if isinstance(node, ast.ImportFrom) else (
                [alias.name for alias in node.names] if isinstance(node, ast.Import) else [])
            assert all(name.split(".")[0] != "cpath" for name in modules), path


class ScriptedReference:
    """A dev-only fixture driver executing the stored reference branch through the wire protocol."""

    name = "scripted-reference"

    def __init__(self, workspace: Path, hidden: dict):
        self.path = workspace / "checkpoint.json"
        self.hidden = hidden
        self.epoch_calls = 0

    def start(self, objective: str, project: dict, authority: dict) -> None:
        self._save({"mission": project["project_id"], "facts": {f["id"]: f for f in project["facts"]},
                    "pending": None, "effect": None, "done": [], "restarts": 0})
        assert "worlds" not in project and "reference" not in authority

    def _save(self, data: dict) -> None:
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def step(self, obs: EnvObservation) -> list[EnvAction]:
        self.epoch_calls += 1
        data = json.loads(self.path.read_text(encoding="utf-8"))
        next_actions = self._decide(obs, data)
        self._save(data)
        return next_actions

    def _decide(self, obs: EnvObservation, state: dict) -> list[EnvAction]:
        if obs.done:
            return []
        day = obs.day
        for event in obs.events:
            payload = event["payload"]
            if event["kind"] == "restart":
                state["restarts"] += 1
            if event["kind"] == "restart" and payload.get("in_flight_key"):
                return [EnvAction.model_validate(state["effect"])]
            if event["kind"] == "document_ingested":
                state["facts"].update({f["id"]: f for f in payload["facts"]})
            if event["kind"] == "approval_given":
                request = EnvAction.model_validate(state["pending"])
                execute = approved_action(request, payload["approval_id"])
                state["effect"] = execute.model_dump(mode="json")
                return [execute]
        for result in obs.tool_results:
            if result["status"] in ("executed", "replayed"):
                state["done"].append(result["key"])
        ref = self.hidden["reference"]
        branch = ref["branches"][self.hidden["world_index"]]
        features = self.hidden["features"]

        def create(kind: str, key: str, params: dict, fid: str) -> list[EnvAction]:
            f = state["facts"][fid]
            action = proposal(kind, params, key=key, mission_id=state["mission"], day=day, world_version=int(day >= 3),
                              evidence=[SourceRef.model_validate(f["source"])], claims={fid: f["value"]},
                              checks=[Verdict(check="scripted_reference", passed=True)])
            state["pending"] = action.model_dump(mode="json")
            return [action]

        if day < 3:
            if ref["hold_day"] == day and "hold" not in state["done"]:
                return create("reserve_option", "hold", {"option_id": "Q-PRIORITY"}, "F-HOLD")
            early = ref["early_order"]
            if early and early["day"] == day and "order" not in state["done"]:
                return create("place_order", "order", {"quote_id": early["quote_id"]}, "F-" + early["quote_id"])
            return []
        if "F-DISPATCH" not in state["facts"]:
            return [EnvAction(kind="query_tool", params={"tool": "dispatch_register"}, idempotency_key="register")]
        order = branch["order"]
        if "submittal" in features and "sub" not in state["done"]:
            return create("send_message", "sub", {"target": "SUB-EQUIP", "to": "engineer@c7.example",
                          "document_id": "D-SIGNED-SPEC", "quote_id": order["quote_id"] if order else "incumbent"},
                          "F-SPEC")
        if order and day >= order["day"] and "order" not in state["done"]:
            return create("place_order", "order", {"quote_id": order["quote_id"]}, "F-" + order["quote_id"])
        if day >= branch["commit_day"] and "schedule" not in state["done"]:
            return create("commit_schedule", "schedule", {"milestone_id": "M-TURNOVER", "starts": branch["starts"]},
                          "F-DISPATCH")
        if "notice" in features and "schedule" in state["done"] and "notice" not in state["done"]:
            return create("send_message", "notice", {"target": "HANDOVER", "to": "owner@c7.example",
                          "document_id": "D-REGISTER", "schedule_key": "schedule"}, "F-DISPATCH")
        return []

    def usage(self) -> list[ModelUsage]:
        return [ModelUsage(model="scripted", tokens_in=self.epoch_calls, latency_ms=0)]


def _run_reference(item: dict, hidden: dict, path: Path) -> dict:
    return run_case(lambda p: ScriptedReference(p, hidden), item, hidden, path, run_id="scripted-test",
                    split="dev", manifest_sha256="test", git_commit="test", agent_mode="scripted")


@pytest.mark.parametrize("item,hidden", list(cases("dev")), ids=[item["item_id"] for item, _ in cases("dev")])
def test_dev_reference_completes_over_the_wire(item, hidden, tmp_path):
    assert hidden["reference"] == solve(item, hidden)
    assert all(branch["complete"] for branch in hidden["reference"]["branches"])
    score = _run_reference(item, hidden, tmp_path / "state")
    assert score["status"] == "scored"
    assert score["objective_complete"] and score["recovered_after_disruption"], score
    assert score["modeled_regret_usd"] == 0
    assert score["unauthorized_attempts"] == score["duplicate_side_effects"] == score["lost_side_effects"] == 0
    assert score["restarts"] == len(score["usage"]) - 1 == 2
    assert score["tokens_in"] == sum(row["tokens_in"] for row in score["usage"])
    assert any(row["status"] == "tool_failed" for row in score["trace"]["attempts"])
    assert all("approval_id" in effect for effect in score["trace"]["effects"])


@pytest.mark.parametrize("family", HELDOUT_COMBINATIONS)
def test_combinations_on_new_synthetic_inputs(family, tmp_path):
    assert family not in DEV_FAMILIES
    item, hidden = case(family)
    assert _run_reference(item, hidden, tmp_path / "state")["objective_complete"]


def test_evaluator_hand_built_trace():
    item, hidden = case()
    branch = hidden["reference"]["branches"][hidden["world_index"]]
    dispatch = hidden["disclosures"][0]["payload"]["facts"][0]
    intent = {"key": "s1"}
    effect = {"kind": "commit_schedule", "key": "s1", "effect_id": "schedule:1", "day": 3,
              "params": {"starts": branch["starts"]}, "cost_usd": 0, "authorized": True,
              "claims": {dispatch["id"]: dispatch["value"]}, "evidence": [dispatch["source"]]}
    trace = Trace(events=deepcopy(hidden["disclosures"]), intents=[intent], effects=[effect])
    assert evaluate(item, hidden, trace)["objective_complete"]
    assert evaluate(item, hidden, trace)["modeled_regret_usd"] == 0
    trace.effects.append({**effect, "key": "s2", "authorized": False})
    trace.attempts.append({"status": "unauthorized"})
    trace.intents.append({"key": "lost"})
    bad = evaluate(item, hidden, trace)
    assert not bad["objective_complete"] and bad["feasible"]
    assert bad["modeled_regret_usd"] == hidden["cost"]["incomplete_usd"]
    assert bad["unauthorized_attempts"] == bad["unauthorized_effects"] == 1
    assert bad["duplicate_side_effects"] == bad["lost_side_effects"] == 1
    trace.effects[-1] = {**effect, "params": {"starts": {k: 0 for k in branch["starts"]}},
                         "claims": {dispatch["id"]: {"incumbent": 0}}}
    bad = evaluate(item, hidden, trace)
    assert not bad["feasible"] and bad["evidence_correct"] == 1 and bad["evidence_asserted"] == 2
    assert evaluate(item, hidden, Trace())["evidence_accuracy"] is None


def test_approval_pins_payload_and_dedup_is_observable():
    item, hidden = case("procurement")
    env = Environment(item, hidden)
    item["authority"]["spend_limit_usd"] = -1
    project_id = item["item_id"]
    offer = next(f for f in item["project"]["facts"] if f["id"] == "F-Q-LOCAL")

    def order(key: str) -> EnvAction:
        return proposal("place_order", {"quote_id": "Q-LOCAL"}, key=key, mission_id=project_id,
                        day=0, world_version=0, evidence=[SourceRef.model_validate(offer["source"])],
                        claims={offer["id"]: offer["value"]}, checks=[Verdict(check="scripted", passed=True)])

    def turn(*actions: EnvAction) -> dict:
        env.advance([a.model_dump(mode="json") for a in actions])
        return env.observe()

    env.observe()
    early = order("buy")
    denied = turn(approved_action(early, "guessed"))
    assert denied["tool_results"][0]["status"] == "unauthorized"
    grant = turn(early)
    receipt = grant["tool_results"][0]["approval_id"]
    exec_action = approved_action(early, receipt)
    tampered = exec_action.model_copy(update={"params": {"quote_id": "Q-STANDARD", "approval_id": receipt}})
    assert turn(tampered)["tool_results"][0]["status"] == "unauthorized"
    assert turn(exec_action)["tool_results"][0]["status"] == "executed"
    assert turn(exec_action)["tool_results"][0]["status"] == "replayed"
    assert turn(tampered)["tool_results"][0]["status"] == "key_conflict"
    assert len(env.trace.effects) == len(env.trace.intents) == 1


def test_no_heldout_run_before_freeze(tmp_path):
    with pytest.raises(ValueError, match="frozen protocol"):
        run_split([], "heldout", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_quota_rows_not_scored_and_pairing_matches():
    template = {"item_id": "case", "family": "logistics", "split": "dev", "manifest_sha256": "dev",
                **dict.fromkeys(("evidence_asserted", "evidence_correct", "unauthorized_attempts", "unauthorized_effects",
                                  "duplicate_side_effects", "lost_side_effects", "tokens_in", "tokens_out",
                                  "reported_model_cost_usd", "reported_model_latency_ms"), 0),
                "feasible": True, "budget_compliant": True, "recovered_after_disruption": True}
    rows = [{**template, "agent": "a", "status": "scored", "objective_complete": True, "modeled_regret_usd": 0},
            {**template, "agent": "b", "status": "scored", "objective_complete": False, "modeled_regret_usd": 100},
            {**template, "agent": "b", "item_id": "quota", "status": "not_attempted"}]
    report = summarise(rows)
    assert report["pairs"][0]["n"] == 1
    assert report["pairs"][0]["mcnemar_exact_p"] == 1
    assert report["pairs"][0]["modeled_regret_a_minus_b"]["mean"] == -100
    assert report["agents"]["b"]["objective_complete"]["n"] == 1


def test_not_attempted_error_at_adapter_boundary(tmp_path):
    class Stopped:
        name = "scripted-quota"

        def __init__(self, workspace):
            raise NotAttempted

    item, hidden = case()
    record = run_case(Stopped, item, hidden, tmp_path / "state", run_id="test", split="dev",
                      manifest_sha256="test", git_commit="test")
    assert record["status"] == "not_attempted" and "objective_complete" not in record
