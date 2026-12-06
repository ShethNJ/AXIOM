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
