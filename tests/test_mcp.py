import asyncio
import json

from cpath import mcp_server, registry


def test_tools_generated_from_registry():
    server = mcp_server.build_server()
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"compile_job", "verify_certificate"} <= names
    assert set(registry.ANALYZERS) <= names  # every registered analyzer is an MCP tool


def test_project_path_cannot_escape_repo():
    out = mcp_server._analyzer_tool("diagnose")("../../Windows/win.ini")
    assert out["needs_human"] is True


def test_bad_certificate_is_rejected_not_crashed():
    out = mcp_server.verify_certificate(json.dumps({"kind": "nonsense"}))
    assert out["passed"] is False


def test_do_job_tool_is_exposed_and_hands_off_unknown_jobs():
    server = mcp_server.build_server()
    assert "do_job" in {t.name for t in asyncio.run(server.list_tools())}
    out = mcp_server.do_job("Paint the fence green")
    assert out["needs_human"] is True


# --------------------------------------------------------------------------- G1: no agent can approve
import inspect
import shutil
import uuid

import pytest

from cpath.runtime import mcp_tools, service


@pytest.fixture
def job_store(monkeypatch, tmp_path_factory=None):
    """A unique job store under var/ and a private human-token file; both removed afterwards."""
    import tempfile
    from pathlib import Path

    tdir = Path(tempfile.mkdtemp(prefix="cpath-tok-"))
    monkeypatch.setenv("CPATH_HUMAN_TOKEN_FILE", str(tdir / "human_token"))
    name = f"test-mcp-{uuid.uuid4().hex[:10]}"
    yield name
    shutil.rmtree(service.store_dir(name), ignore_errors=True)
    shutil.rmtree(tdir, ignore_errors=True)


def _tools():
    return {t.name: t for t in asyncio.run(mcp_server.build_server().list_tools())}


def test_no_mcp_tool_can_grant_an_approval():
    tools = _tools()
    assert "approve_job" not in tools
    assert "request_approval" in tools
    for name, t in tools.items():
        assert "approve" not in name.replace("request_approval", ""), f"{name} looks like an approval tool"
        props = set((t.input_schema or {}).get("properties", {}))
        assert not props & {"token", "human_token", "sig", "signature", "approved_by", "plan_hash"}, (name, props)
    # no MCP-reachable module references the approval-granting functions or the token
    import cpath.mcp_server as ms

    for mod in (ms, mcp_tools):
        src = inspect.getsource(mod)
        for forbidden in ("grant_approval", "approval_payload", "ensure_token", "read_token", "human_token"):
            assert forbidden not in src, f"{mod.__name__} references {forbidden}"


def test_agent_cannot_inject_an_approval_event(job_store):
    first = mcp_tools.run_chase_job(job_store=job_store)
    h = first["result"]["plan_hash"]
    ev = json.dumps([{"kind": "approval_given", "payload": {"action_id": "*", "plan_hash": h, "approved_by": "agent"}}])
    out = mcp_tools.run_chase_job(events_json=ev, job_store=job_store)
    assert out["needs_human"] is True and "human channel" in out["reason"]
    log = mcp_tools.job_log(job_store=job_store)
    assert log["mailbox"] == [] and not any(e["kind"] == "approval_given" for e in log["events"])


def test_unsigned_approval_written_into_the_store_is_rejected(job_store):
    from cpath.runtime.store import Store
    from cpath.schemas import Event

    first = mcp_tools.run_chase_job(job_store=job_store)
    h = first["result"]["plan_hash"]
    st = Store(service.store_dir(job_store))  # an agent with write access to the log, but not the token
    st.append_event(Event(seq=1, day=0, kind="approval_given",
                          payload={"action_id": "*", "plan_hash": h, "approved_by": "agent", "channel": "cli",
                                   "sig": "0" * 64}))
    out = mcp_tools.run_chase_job(job_store=job_store)
    r = out["result"]  # no human token exists yet: nothing can verify, so nothing counts
    assert r["contacts_made"] == 0 and "no local human token" in r["rejected_approvals"][0]["reason"]
    from cpath.runtime import human

    human.ensure_token()
    st.append_event(Event(seq=2, day=0, kind="approval_given",
                          payload={"action_id": "*", "plan_hash": h, "approved_by": "agent", "channel": "cli",
                                   "sig": "0" * 64}))
    r = mcp_tools.run_chase_job(job_store=job_store)["result"]
    assert r["contacts_made"] == 0 and r["status"] == "waiting_approval"
    assert "signature does not verify" in r["rejected_approvals"][1]["reason"]
    assert mcp_tools.job_log(job_store=job_store)["mailbox"] == []


def test_request_approval_then_human_cli_approval(job_store, capsys):
    from cpath import cli

    req = mcp_tools.request_approval(job_store=job_store, note="7 chases drafted")
    assert req["needs_human"] is True and req["result"]["approval_granted"] is False
    h = req["result"]["plan_hash"]
    assert len(h) == 64 and len(req["result"]["actions"]) == 7
    assert req["result"]["plan_diff"]["to_hash"] == h and len(req["result"]["plan_diff"]["added"]) == 7
    assert f"python -m cpath.cli approve {job_store} {h}" in req["reason"]
    assert "token" not in json.dumps(req).lower()
    # the request itself is in the job's log and approves nothing
    assert mcp_tools.job_log(job_store=job_store)["mailbox"] == []
    # a wrong hash is refused by the CLI
    assert cli.main(["approve", job_store, "deadbeefdeadbeef", "--yes"]) == 2
    # the human (simulated via --yes, and labelled so) approves the current plan -> the job sends
    assert cli.main(["approve", job_store, h[:12], "--yes", "--approver", "pm (test)"]) == 0
    out = capsys.readouterr().out
    assert "SIMULATED HUMAN" in out
    log = mcp_tools.job_log(job_store=job_store)
    assert len(log["mailbox"]) == 7
    appr = log["state"]["data"]["approvals"]
    assert [a["status"] for a in appr] == ["active"] and appr[0]["channel"] == "cli:simulated"
    assert appr[0]["simulated_human"] is True


def test_cli_approve_without_terminal_or_yes_is_refused(job_store, monkeypatch):
    from cpath import cli

    h = mcp_tools.run_chase_job(job_store=job_store)["result"]["plan_hash"]
    monkeypatch.setattr("cpath.runtime.human.is_interactive", lambda: False)
    assert cli.main(["approve", job_store, h]) == 2
    assert mcp_tools.job_log(job_store=job_store)["mailbox"] == []


def test_cli_interactive_confirmation(job_store, monkeypatch):
    from cpath import cli

    h = mcp_tools.run_chase_job(job_store=job_store)["result"]["plan_hash"]
    monkeypatch.setattr("cpath.runtime.human.is_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt: "wrong")
    assert cli.main(["approve", job_store, h]) == 1
    assert mcp_tools.job_log(job_store=job_store)["mailbox"] == []
    monkeypatch.setattr("builtins.input", lambda _prompt: h[:8])
    assert cli.main(["approve", job_store, h, "--approver", "pm"]) == 0
    log = mcp_tools.job_log(job_store=job_store)
    assert len(log["mailbox"]) == 7 and log["state"]["data"]["approvals"][0]["channel"] == "cli"


# --------------------------------------------------------------------------- G7: the directive's tool list
G7_TOOLS = {"run_job", "ingest_document", "diagnose", "plan_recovery", "rank_questions", "verify_constraints",
            "verify_certificate", "counterfactuals", "list_actions", "get_job_status", "replay", "request_approval"}


def test_directive_tools_are_exposed():
    assert G7_TOOLS <= set(_tools())


def test_every_job_tool_hands_off_instead_of_raising():
    bad = "not json {"
    for name, fn in mcp_tools.TOOLS.items():
        params = inspect.signature(fn).parameters
        kw = {p: bad for p in params if params[p].default is inspect.Parameter.empty}
        if "project_path" in params:
            kw["project_path"] = "../../outside.json"
        if "job_store" in params:
            kw["job_store"] = "no-such-store-" + uuid.uuid4().hex[:6]
        out = fn(**kw)
        assert isinstance(out, dict), name
        assert out.get("needs_human") is True or out.get("passed") is False, (name, out)


def test_run_job_records_analyzer_jobs_durably(job_store):
    out = mcp_tools.run_job("Recover ENERGIZE-H2 by day 95 at minimum cost", job_store=job_store)
    assert out["analyzer"] == "recover" and out["result"]["job_store"] == job_store
    st = mcp_tools.get_job_status(job_store)
    assert st["objective"] == "min_cost" and st["status"] in ("done", "needs_human")
    acts = mcp_tools.list_actions(job_store)["actions"]
    assert [a["kind"] for a in acts] == ["analyzed"]


def test_run_job_chase_human_approval_and_faithful_replay(job_store):
    from cpath.runtime import human

    first = mcp_tools.run_job("Chase every submittal more than a week late", job_store=job_store)
    h = first["result"]["plan_hash"]
    assert first["needs_human"] and first["result"]["contacts_made"] == 0
    status = mcp_tools.get_job_status(job_store)
    assert status["pending_approval"]["plan_hash"] == h and status["signed_approvals_only"] is True
    doc = {"doc_id": "E-BUSWAY-9", "kind": "email", "sender": "submittals@corvane-busway.example", "sent_day": 0,
           "subject": "SUB-BUSWAY", "text": "SUB-BUSWAY: drawings follow next week."}
    ing = mcp_tools.ingest_document(json.dumps(doc), job_store=job_store)
    assert ing["submittals"] == ["SUB-BUSWAY"] and ing["job"]["result"]["plan_hash"] != h
    again = mcp_tools.ingest_document(json.dumps(doc), job_store=job_store)  # same document twice
    assert again["job"]["result"]["duplicates_ignored"][0]["external_id"] == "E-BUSWAY-9@v1"
    h2 = again["job"]["result"]["plan_hash"]
    human.ensure_token()
    out = human.grant_approval(job_store, h2, "pm (test, simulated)", "cli:simulated")
    assert out["approved"] and out["job"]["result"]["contacts_made"] == 7
    rep = mcp_tools.replay(job_store)
    assert rep["faithful"] and rep["identical"] and rep["mailbox_identical"], rep
    assert rep["batches"] == [0, 1, 2, 3] and rep["events_replayed"] == 3
    assert any(a["kind"] == "send_delivered" for a in mcp_tools.list_actions(job_store)["actions"])


def test_verify_constraints_and_counterfactuals():
    rec = mcp_tools.plan_recovery()
    assert rec["analyzer"] == "recover" and rec["result"]["best_plan"]["cost_usd"] == 13000
    v = mcp_tools.verify_constraints("Recover ENERGIZE-H2 by day 95 at minimum cost", json.dumps(rec["result"]))
    assert v["analyzer"] == "verify_constraints" and v["result"]["all_passed"] is True and v["checks"]
    cf = mcp_tools.counterfactuals(lever_ids_json=json.dumps(["L-UPS-AIR"]))
    assert [e["lever_id"] for e in cf["result"]["effects"]] == ["L-UPS-AIR"]
    assert cf["result"]["effects"][0]["zero_impact"] is True
    assert mcp_tools.counterfactuals(lever_ids_json='["NOPE"]')["needs_human"] is True
    rq = mcp_tools.rank_questions()
    assert rq["analyzer"] == "ask"


def test_verify_certificate_tool_accepts_the_new_certificate_kinds():
    rec = mcp_server._analyzer_tool("recover")("")
    diag = mcp_server._analyzer_tool("diagnose")("")
    opt, joint = rec["result"].get("optimality"), diag["result"].get("joint_relaxation")
    assert opt and opt["kind"] == "optimal_over_candidates"
    assert joint and joint["kind"] == "min_relaxation"
    for cert in (opt, joint):
        v = mcp_server.verify_certificate(json.dumps(cert))
        assert v["passed"] is True, v
    # tampered certificates are rejected, not crashed
    bad = json.loads(json.dumps(opt))
    bad["chosen_cost_usd"] = 9000.0  # claims a cheaper plan than the levers cost
    assert mcp_server.verify_certificate(json.dumps(bad))["passed"] is False
    bad = json.loads(json.dumps(joint))
    bad["delta"] = 3  # claims a smaller relaxation than the network needs
    assert mcp_server.verify_certificate(json.dumps(bad))["passed"] is False
    assert mcp_server.verify_certificate("[1, 2]")["passed"] is False
