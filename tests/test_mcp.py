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
