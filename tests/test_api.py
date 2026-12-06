"""Local API (cpath/api.py): read endpoints + the token-guarded human approval endpoint."""
from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cpath import api
from cpath.runtime import human, mcp_tools, service


@pytest.fixture
def env(monkeypatch):
    tdir = Path(tempfile.mkdtemp(prefix="cpath-api-"))
    monkeypatch.setenv("CPATH_HUMAN_TOKEN_FILE", str(tdir / "human_token"))
    name = f"test-api-{uuid.uuid4().hex[:10]}"
    token = human.ensure_token()
    yield name, token, TestClient(api.create_app())
    shutil.rmtree(service.store_dir(name), ignore_errors=True)
    shutil.rmtree(tdir, ignore_errors=True)


def test_approval_endpoint_requires_the_human_token(env):
    name, token, client = env
    h = mcp_tools.run_chase_job(job_store=name)["result"]["plan_hash"]
    body = {"plan_hash": h, "approved_by": "pm"}
    r = client.post(f"/jobs/{name}/approve", json=body)
    assert r.status_code == 401
    r = client.post(f"/jobs/{name}/approve", json=body, headers={"X-Human-Token": "0" * 64})
    assert r.status_code == 403
    assert mcp_tools.job_log(job_store=name)["mailbox"] == []
    r = client.post(f"/jobs/{name}/approve", json=body, headers={"X-Human-Token": token})
    assert r.status_code == 200, r.text
    assert r.json()["approved"] is True and r.json()["channel"] == "api"
    assert len(mcp_tools.job_log(job_store=name)["mailbox"]) == 7


def test_stale_hash_is_refused_with_409(env):
    name, token, client = env
    mcp_tools.run_chase_job(job_store=name)
    r = client.post(f"/jobs/{name}/approve", json={"plan_hash": "f" * 64, "approved_by": "pm"},
                    headers={"X-Human-Token": token})
    assert r.status_code == 409


def test_read_endpoints_never_return_the_token(env):
    name, token, client = env
    mcp_tools.run_chase_job(job_store=name)
    for path in (f"/jobs/{name}", f"/jobs/{name}/pending"):
        r = client.get(path)
        assert r.status_code == 200 and token not in r.text
    assert client.get("/jobs/no-such-job").status_code == 404


def test_token_file_created_private(env):
    p = human.token_path()
    assert p.exists() and len(p.read_text().strip()) == 64
    if __import__("os").name != "nt":
        assert (p.stat().st_mode & 0o077) == 0


# --------------------------------------------------------------------------- G8 read endpoints + judge mode
def test_project_analyzers_and_envelopes(env):
    _name, token, client = env
    p = client.get("/project").json()
    assert p["project_id"] and p["milestones"][0]["id"] == "ENERGIZE-H2" and token not in str(p)
    names = {a["name"] for a in client.get("/analyzers").json()["analyzers"]}
    assert {"diagnose", "recover"} <= names
    d = client.get("/envelopes/diagnose").json()
    assert d["analyzer"] == "diagnose" and d["result"]["milestones"][0]["slip_days"] == 7
    assert client.get("/envelopes/nope").status_code == 404
    assert client.get("/project", params={"project_path": "../../x.json"}).status_code == 400


def test_job_actions_and_outbox_endpoints(env):
    name, token, client = env
    h = mcp_tools.run_chase_job(job_store=name)["result"]["plan_hash"]
    client.post(f"/jobs/{name}/approve", json={"plan_hash": h, "approved_by": "pm"}, headers={"X-Human-Token": token})
    acts = client.get(f"/jobs/{name}/actions").json()["actions"]
    assert sum(a["kind"] == "send_delivered" for a in acts) == 7
    ob = client.get(f"/jobs/{name}/outbox").json()
    assert {r["state"] for r in ob["rows"]} == {"acknowledged"} and len(ob["mailbox"]) == 7
    assert "real email providers differ" in ob["note"]
    for path in (f"/jobs/{name}/actions", f"/jobs/{name}/outbox"):
        assert token not in client.get(path).text


def test_recompute_judge_mode_on_a_copy(env):
    import hashlib

    from cpath.project import DEMO_PROJECT

    _name, _token, client = env
    before = hashlib.sha256(DEMO_PROJECT.read_bytes()).hexdigest()
    base = client.post("/recompute", json={"analyzers": ["recover"]}).json()
    assert base["envelopes"]["recover"]["result"]["best_plan"]["cost_usd"] == 13000
    # a later deadline needs fewer levers; a price override changes the bill; switching a lever off removes it
    later = client.post("/recompute", json={"analyzers": ["diagnose", "recover"],
                                            "overrides": {"deadline_day": 102}}).json()
    assert later["envelopes"]["diagnose"]["result"]["milestones"][0]["slip_days"] == 0
    assert later["job"]["constraints"][0] == {"type": "deadline", "milestone": "ENERGIZE-H2", "day": 102}
    cheap = client.post("/recompute", json={"analyzers": ["recover"], "overrides": {
        "price_overrides": {"L-SWGR-CREW": 1000.0}}}).json()
    assert cheap["envelopes"]["recover"]["result"]["best_plan"]["cost_usd"] < 13000
    off = client.post("/recompute", json={"analyzers": ["recover"], "overrides": {"levers_off": ["L-CS-FAST"]}}).json()
    assert "L-CS-FAST" not in {e["lever_id"] for e in off["envelopes"]["recover"]["result"]["effects"]}
    assert client.post("/recompute", json={"overrides": {"levers_off": ["NOPE"]}}).status_code == 422
    assert client.post("/recompute", json={"overrides": {"reliability_target": 1.5}}).status_code == 422
    # nothing on disk changed and the next plain read is the original project
    assert hashlib.sha256(DEMO_PROJECT.read_bytes()).hexdigest() == before
    assert client.get("/envelopes/recover").json()["result"]["best_plan"]["cost_usd"] == 13000


def test_recompute_reliability_target_reaches_the_risk_engine(env):
    _name, _token, client = env
    out = client.post("/recompute", json={"analyzers": ["risk"], "overrides": {
        "reliability_target": 0.9, "delay_cost_usd_per_day": 5000}}).json()
    assert out["job"]["objective"] == "min_expected_loss"
    assert out["envelopes"]["risk"]["result"].get("minimum") == 0.9
    assert "judge" in out


def test_server_binds_localhost_only():
    import inspect

    assert api.HOST == "127.0.0.1"
    assert "0.0.0.0" not in inspect.getsource(api).replace("never 0.0.0.0", "")


def test_cli_run_status_replay_ingest(env, capsys, tmp_path_factory=None):
    import json as _json

    from cpath import cli

    name, _token, _client = env
    assert cli.main(["run", "Chase every submittal more than a week late", "--store", name]) == 0
    assert cli.main(["status", name]) == 0
    assert '"status": "waiting_approval"' in capsys.readouterr().out
    d = Path(tempfile.mkdtemp(prefix="cpath-doc-"))
    try:
        doc = d / "doc.json"
        doc.write_text(_json.dumps({"doc_id": "E-TRAY-1", "kind": "email", "sender": "docs@linfield-tray.example",
                                    "sent_day": 0, "subject": "SUB-TRAY", "text": "SUB-TRAY next week."}))
        assert cli.main(["ingest", str(doc), "--store", name]) == 0
        assert "concerns ['SUB-TRAY']" in capsys.readouterr().out
        assert cli.main(["ingest", str(d / "missing.json"), "--store", name]) == 2
    finally:
        shutil.rmtree(d, ignore_errors=True)
    h = service.job_status(name)["plan_hash"]
    assert cli.main(["approve", name, h, "--yes"]) == 0
    capsys.readouterr()
    assert cli.main(["replay", name]) == 0
    out = capsys.readouterr().out
    assert '"faithful": true' in out
    assert cli.main(["status", "no-such-job-xyz"]) == 2
