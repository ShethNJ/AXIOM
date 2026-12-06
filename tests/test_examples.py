"""The MCP server is callable by another agent: spawn it over stdio with the official mcp client SDK.

Skips (with the reason) only if this machine cannot spawn a stdio subprocess at all.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
EXAMPLES = REPO / "examples"


def _load_client():
    spec = importlib.util.spec_from_file_location("cpath_example_mcp_client", EXAMPLES / "mcp_client.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _require_spawn() -> None:
    try:
        subprocess.run([sys.executable, "-c", "pass"], check=True, timeout=60,
                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except (OSError, subprocess.SubprocessError) as e:
        pytest.skip(f"cannot spawn a stdio subprocess on this machine: {type(e).__name__}: {e}")


def test_external_agent_calls_criticalpath_over_stdio():
    _require_spawn()
    client = _load_client()
    out = asyncio.run(client.run(echo=False))
    assert out["ok"], out["problems"]
    assert {"diagnose", "recover", "do_job", "verify_certificate", "compile_job"} <= set(out["tools"])

    diag = out["calls"]["diagnose"]
    assert set(client.ENVELOPE_KEYS) <= set(diag)
    m = diag["result"]["milestones"][0]
    assert (m["earliest_day"], m["slip_days"], m["certificate"]["total"]) == (102, 7, -7)  # DEMO_SPEC

    rec = out["calls"]["recover"]["result"]
    effects = {e["lever_id"]: e for e in rec["effects"]}
    assert effects["L-UPS-AIR"]["zero_impact"] and effects["L-UPS-AIR"]["days_gained"] == 0
    assert sorted(rec["best_plan"]["lever_ids"]) == ["L-CS-FAST", "L-SD-FAST", "L-SWGR-CREW"]
    assert rec["best_plan"]["cost_usd"] == 13000.0

    job = out["calls"]["do_job"]
    assert job["needs_human"] is False
    assert job["result"]["program"]["objective"] == "diagnose_only"
    assert out["calls"]["verify_certificate"]["passed"] is True
    assert out["calls"]["verify_certificate:forged"]["passed"] is False
    assert out["calls"]["verify_certificate:recovery_plan"]["passed"] is True


def test_config_entry_spawns_the_server():
    """examples/mcp_config.json is the entry a host would run; spawn it with REPO_PATH and the interpreter filled in."""
    _require_spawn()
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    cfg = json.loads((EXAMPLES / "mcp_config.json").read_text(encoding="utf-8"))
    entry = cfg["mcpServers"]["criticalpath"]
    fill = lambda s: s.replace("REPO_PATH", REPO.as_posix())  # noqa: E731
    params = StdioServerParameters(command=sys.executable,  # the venv in the config may not exist in CI
                                   args=entry["args"], cwd=fill(entry["cwd"]),
                                   env={k: fill(v) for k, v in entry["env"].items()})
    assert fill(entry["command"]).startswith(REPO.as_posix())

    async def go():
        async with Client(params, read_timeout_seconds=120) as c:
            return sorted(t.name for t in (await c.list_tools()).tools)

    assert "do_job" in asyncio.run(go())
