"""Backend APIs for the new frontend: lifecycle (cancel), execution events (JSON + SSE), workflows, specialist
invocation, runtime status, interactive mathematics, flagship scenario sessions, research and architecture.
Simulated execution; no model is called; no key values are ever returned."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from cpath import api

LOGIN = "backend-login-fixture"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CPATH_V6_MISSIONS", str(tmp_path / "missions"))
    for k in ("ANTHROPIC_API_KEY", "CLINE_API_KEY", "CPATH_RUNTIME_PROVIDER", "CPATH_RUNTIME_MODEL"):
        monkeypatch.delenv(k, raising=False)
    from cpath.v6 import conductor

    conductor._WORLDS.clear()
    return TestClient(api.create_app(login_token=LOGIN, serve_ui=False))


def test_runtime_status_reports_default_model_without_secrets(client, monkeypatch):
    r = client.get("/api/v6/runtime").json()
    assert r["runtime_model"] == "cline:deepseek/deepseek-v4.1-flash" and r["requested_effort"] == "medium"
    assert r["mode"] == "deterministic" and r["keys_present"] == {"anthropic": False, "cline": False}
    monkeypatch.setenv("CLINE_API_KEY", "sk-test-not-a-real-key")
    monkeypatch.setenv("CPATH_RUNTIME_PROVIDER", "cline")
    r = client.get("/api/v6/runtime")
    assert "sk-test-not-a-real-key" not in r.text
    body = r.json()
    assert body["selected_provider"] == "cline" and body["effort_supported"] is False
    assert "effort" in body["reason"].lower()


def test_mission_defaults_to_deterministic_without_keys_and_cancel_needs_human(client):
    v = client.post("/api/v6/missions", json={"objective": "Chase every overdue submittal."}).json()
    mid = v["mission_id"]
    assert v["mode"] == "deterministic" and v["spend"]["model_budget_usd"] == 0
    v = client.post(f"/api/v6/missions/{mid}/run", json={}).json()
    assert v["state"] == "awaiting_approval" and v["goals"][0]["state"] == "awaiting_approval"
    assert client.post(f"/api/v6/missions/{mid}/cancel", json={}).status_code == 401
    csrf = client.post("/api/session", json={"token": LOGIN}).json()["csrf"]
    v = client.post(f"/api/v6/missions/{mid}/cancel", json={"reason": "test"}, headers={"X-CSRF": csrf}).json()
    assert v["state"] == "cancelled" and not v["pending_approvals"]


def test_events_json_and_sse_stream(client):
    mid = client.post("/api/v6/missions", json={"objective": "What's late on Hall 2?"}).json()["mission_id"]
    client.post(f"/api/v6/missions/{mid}/run", json={})
    evs = client.get(f"/api/v6/missions/{mid}/events").json()["events"]
    assert evs and all(e["ts"].endswith("Z") and e["mission_id"] == mid for e in evs)
    goal = next(e for e in evs if e["goal"] == "G1")
    assert {c["specialist"] for c in goal["capabilities"]} == {"evidence", "diagnose"}
    assert all(c["status"] == "ok" for c in goal["capabilities"])
    assert evs[-1]["mission_state"] == "completed"
    after = evs[1]["seq"]
    with client.stream("GET", f"/api/v6/missions/{mid}/events/stream?after={after}&timeout_s=5") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        text = "".join(r.iter_text())
    blocks = [b for b in text.split("\n\n") if b.startswith("id:")]
    assert len(blocks) == len(evs) - 2
    first = json.loads(blocks[0].split("data: ", 1)[1])
    assert first["seq"] == after + 1
    assert "event: end" in text and '"status": "done"' in text
    for secret_word in ("api_key", "ANTHROPIC_API_KEY", "human_token"):
        assert secret_word not in text


def test_workflows_and_specialist_invocation(client):
    wf = client.get("/api/v6/workflows").json()["workflows"]
    assert set(wf) == {"chase", "coordinate_windows", "diagnose_only", "monitor", "select_quote"}
    diag = {c["id"]: c for c in wf["diagnose_only"]}
    assert diag["diagnose"]["input_schema"] and diag["diagnose"]["permissions"] == ["read", "compute"]
    assert wf["chase"][-1]["permissions"] == ["read", "send_external"] and not wf["chase"][-1]["read_only"]
    r = client.post("/api/v6/specialists/stn.diagnose/invoke", json={"inputs": {"milestone_id": "ENERGIZE-H2"}})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["output"]["delta"] == 7
    assert client.post("/api/v6/specialists/draft_message/invoke", json={}).status_code == 403
    assert client.post("/api/v6/specialists/nope/invoke", json={}).status_code == 404
    bad = client.post("/api/v6/specialists/stn.diagnose/invoke", json={"inputs": {"surprise": 1}}).json()
    assert not bad["ok"] and "input validation failed" in bad["error"]


def test_math_endpoints_label_units_and_result_class(client):
    s = client.get("/api/v6/math/schedule?levers=L-SWGR-CREW,L-SD-FAST").json()
    assert s["label"] == "modeled" and s["result_class"] == "proven_optimal" and s["units"]["time"]
    assert s["milestones_after"]["ENERGIZE-H2"]["earliest_day"] < s["milestones_before"]["ENERGIZE-H2"]["earliest_day"]
    g = client.get("/api/v6/math/graph").json()
    assert g["critical_path"][-1] == "ENERGIZE-H2" and any(e["critical"] for e in g["edges"])
    p = client.get("/api/v6/math/propagate?activity=XFMR-FAB&delay_days=10").json()
    assert p["absorbed_by_float_days"] + (p["milestone_after"]["earliest_day"] -
                                          p["milestone_before"]["earliest_day"]) == 10
    rec = client.get("/api/v6/math/recovery?budget_usd=80000").json()
    assert rec["result"]["status"] == "optimal" and rec["result"]["cost_usd"] == 13000
    f = client.get("/api/v6/math/frontier").json()
    costs = [x["cost_usd"] for x in f["points"]]
    ps = [x["p_on_time"] for x in f["points"]]
    assert costs == sorted(costs) and ps == sorted(ps) and f["result_class"] == "estimated"
    d = client.get("/api/v6/math/distribution?levers=L-SWGR-CREW").json()
    assert abs(sum(h["p"] for h in d["histogram"]) - 1) < 1e-6
    dec = client.get("/api/v6/math/decision?delay_cost_usd_per_day=50000").json()
    assert dec["choice"] and dec["options"][0]["expected_loss_usd"] <= dec["options"][-1]["expected_loss_usd"]
    v = client.get("/api/v6/math/voi?delay_cost_usd_per_day=50000").json()
    assert v["ranking"][0]["question_id"] == "Q-XFMR-WITNESS" and v["ranking"][0]["worth_asking"]
    assert client.get("/api/v6/math/verification?budget_usd=5000").json()["result_class"] == "heuristic"
    assert client.get("/api/v6/math/counterfactuals").json()["result"]
    inf = client.get("/api/v6/math/infeasibility?required_day=90").json()
    assert inf["deterministic"]["delta"] == 12
    sw = client.get("/api/v6/math/sweep?parameter=deadline&values=90,95,100").json()
    assert [r["cost_usd"] for r in sw["rows"]] == [50500, 13000, 2500]
    assert client.get("/api/v6/math/sweep?parameter=nope&values=1,2").status_code == 422
    assert client.get("/api/v6/math/propagate?activity=NOPE&delay_days=3").status_code == 422
    assert "chance_cache" in client.get("/api/v6/math/solver_stats").json()


def test_scenario_sessions_are_isolated_and_resettable(client):
    info = client.get("/api/v6/scenario").json()
    assert info["milestones"][0]["id"] == "ENERGIZE-H2" and "synthetic" in info["label"]
    a = client.post("/api/v6/scenario/sessions").json()["session_id"]
    b = client.post("/api/v6/scenario/sessions").json()["session_id"]
    r = client.post(f"/api/v6/scenario/sessions/{a}/modify",
                    json={"modifications": [{"kind": "required_day", "milestone": "ENERGIZE-H2", "day": 100}]})
    assert r.status_code == 200 and r.json()["modifications"]
    ra = client.get(f"/api/v6/math/recovery?session={a}").json()["result"]
    rb = client.get(f"/api/v6/math/recovery?session={b}").json()["result"]
    assert ra["cost_usd"] == 2500 and rb["cost_usd"] == 13000  # b (and Project Alpha) untouched
    assert client.post(f"/api/v6/scenario/sessions/{a}/modify",
                       json={"modifications": [{"kind": "lever_cost", "lever": "NOPE", "usd": 1}]}).status_code == 422
    client.post(f"/api/v6/scenario/sessions/{a}/reset")
    assert client.get(f"/api/v6/math/recovery?session={a}").json()["result"]["cost_usd"] == 13000
    assert client.get("/api/v6/math/recovery?session=S-000000000000").status_code == 404


def test_research_and_architecture(client):
    r = client.get("/api/v6/research").json()
    held = r["heldout_c7"]["arms"]["axiom-v6-deterministic"]
    assert held["objective_complete"]["k"] == 60 and "new system" in r["heldout_c7"]["note"]
    labels = {x["run_id"]: x["split"] for x in r["runs"]}
    assert labels["c7-dev-v5-v6d"].startswith("dev") and labels["c7-heldout-frozen-v1"].startswith("held-out")
    assert {a["id"] for a in r["arms"] if a["status"].startswith("pending")} == {1, 2, 3, 5}
    a = client.get("/api/v6/architecture").json()
    assert "replan" in a["loop"] and "awaiting_approval" in a["mission_states"]
    assert a["runtime_model"]["runtime_model"] == "cline:deepseek/deepseek-v4.1-flash"
    assert any(s["name"] == "chance.min_cost_for_reliability" for s in a["specialists"])
