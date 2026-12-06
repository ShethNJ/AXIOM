"""Prove CriticalPath is callable by another agent over MCP (stdio), with the official `mcp` client SDK.

    python examples/mcp_client.py            # compact JSON, one line per call
    python examples/mcp_client.py --full     # full envelopes

What it does (exactly what an external agent such as Amber would do):
  1. spawn `python -m cpath.mcp_server` as a subprocess and talk MCP over its stdin/stdout;
  2. list the tools the server advertises;
  3. call `diagnose`, `recover`, `do_job("Why is Hall 2 late?")`;
  4. hand the certificate returned by do_job back to `verify_certificate` (the independent checker).
Exit code 0 only if every call returned a well-formed envelope and the certificate verified.
Project Alpha is synthetic demo data. No model is called anywhere on this path.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from mcp import Client
from mcp.client.stdio import StdioServerParameters

REPO = Path(__file__).resolve().parents[1]
JOB = "Why is Hall 2 late?"
ENVELOPE_KEYS = {"run_id", "analyzer", "result", "sources", "confidence", "needs_human", "reason", "checks", "usage"}


def server_params(python: str = sys.executable, repo: Path = REPO) -> StdioServerParameters:
    """The same command an MCP host config would run (see examples/mcp_config.json)."""
    return StdioServerParameters(command=python, args=["-m", "cpath.mcp_server"], cwd=str(repo),
                                 env={"PYTHONPATH": str(repo), "PYTHONIOENCODING": "utf-8"})


def payload(res: Any) -> dict:
    """The tool's JSON return value: structured content if the server sent it, else the text content."""
    if getattr(res, "is_error", False):
        texts = [getattr(c, "text", "") for c in (res.content or [])]
        raise RuntimeError("tool error: " + " ".join(texts))
    sc = getattr(res, "structured_content", None)
    if isinstance(sc, dict):
        # FastMCP-style servers wrap non-object returns as {"result": ...}; our tools return objects.
        if set(sc) == {"result"} and isinstance(sc["result"], dict):
            return sc["result"]
        return sc
    for c in res.content or []:
        text = getattr(c, "text", None)
        if text:
            return json.loads(text)
    raise RuntimeError("tool returned no JSON content")


def first_certificate(env: dict) -> dict | None:
    r = env.get("result") or {}
    for m in r.get("milestones") or []:
        if m.get("certificate"):
            return m["certificate"]
    plan = r.get("best_plan") or {}
    return plan.get("certificate")


def _milestone_summary(env: dict) -> list[dict]:
    out = []
    for m in (env.get("result") or {}).get("milestones") or []:
        cert = m.get("certificate") or {}
        out.append({"milestone": m.get("milestone_id"), "required_day": m.get("required_day"),
                    "earliest_day": m.get("earliest_day"), "slip_days": m.get("slip_days"),
                    "certificate": {"kind": cert.get("kind"), "total": cert.get("total"),
                                    "constraints": len(cert.get("constraints") or [])}})
    return out


def summarize(tool: str, env: dict) -> dict:
    """Compact view of an envelope: the fields an agent would act on."""
    if tool == "verify_certificate":
        return {"tool": tool, "passed": env.get("passed"), "detail": env.get("detail")}
    s: dict[str, Any] = {"tool": tool, "analyzer": env.get("analyzer"), "needs_human": env.get("needs_human"),
                         "reason": env.get("reason"), "confidence": env.get("confidence"),
                         "sources": len(env.get("sources") or []),
                         "checks": [[c.get("check"), c.get("passed")] for c in env.get("checks") or []],
                         "models_used": len(env.get("usage") or [])}
    r = env.get("result") or {}
    if r.get("milestones"):
        s["milestones"] = _milestone_summary(env)
    if "effects" in r:
        s["levers"] = [{"id": e.get("lever_id"), "cost_usd": e.get("cost_usd"), "days_gained": e.get("days_gained"),
                        "zero_impact": e.get("zero_impact")} for e in r.get("effects") or []]
        bp = r.get("best_plan") or {}
        s["best_plan"] = {"levers": bp.get("lever_ids"), "cost_usd": bp.get("cost_usd"),
                          "new_earliest_day": bp.get("new_earliest_day")} if bp else None
    if isinstance(r.get("program"), dict):
        s["program"] = {"objective": r["program"].get("objective"), "compiler": r["program"].get("compiler"),
                        "constraints": [c.get("type") for c in r["program"].get("constraints") or []]}
    return s


async def run(full: bool = False, python: str = sys.executable, repo: Path = REPO, echo: bool = True) -> dict:
    """Run the whole client session. Returns {"tools": [...], "calls": {name: envelope}, "ok": bool, "problems": []}."""
    out: dict[str, Any] = {"tools": [], "calls": {}, "problems": []}

    def show(obj: dict) -> None:
        if echo:
            print(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))

    async with Client(server_params(python, repo), read_timeout_seconds=120) as client:
        tools = await client.list_tools()
        out["tools"] = sorted(t.name for t in tools.tools)
        show({"step": "list_tools", "server": getattr(client.server_info, "name", None), "tools": out["tools"]})

        async def call(name: str, args: dict, label: str | None = None) -> dict:
            env = payload(await client.call_tool(name, args))
            out["calls"][label or name] = env
            show(env if full else {**summarize(name, env), "tool": label or name})
            if name != "verify_certificate" and not ENVELOPE_KEYS <= set(env):
                out["problems"].append(f"{name}: not an Envelope (keys {sorted(env)})")
            return env

        await call("diagnose", {})
        await call("recover", {})
        job_env = await call("do_job", {"job_text": JOB})
        cert = first_certificate(job_env) or first_certificate(out["calls"]["diagnose"])
        if cert is None:
            out["problems"].append("no certificate returned by do_job or diagnose")
        else:
            v = await call("verify_certificate", {"certificate_json": json.dumps(cert)})
            if not v.get("passed"):
                out["problems"].append(f"certificate did not verify: {v.get('detail')}")
            # A forged certificate must be rejected: shorten one edge so the cycle looks worse than the data says.
            forged = json.loads(json.dumps(cert))
            if forged.get("constraints"):
                forged["constraints"][0]["weight"] -= 1
                if forged.get("total") is not None:
                    forged["total"] -= 1
                vf = await call("verify_certificate", {"certificate_json": json.dumps(forged)},
                                label="verify_certificate:forged")
                if vf.get("passed"):
                    out["problems"].append("a forged certificate (one edge weight changed) was accepted")
            plan_cert = first_certificate(out["calls"]["recover"])
            if plan_cert is not None and plan_cert is not cert:
                v2 = await call("verify_certificate", {"certificate_json": json.dumps(plan_cert)},
                                label="verify_certificate:recovery_plan")
                if not v2.get("passed"):
                    out["problems"].append(f"recovery-plan certificate did not verify: {v2.get('detail')}")
    out["ok"] = not out["problems"]
    show({"step": "done", "ok": out["ok"], "problems": out["problems"]})
    return out


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--full", action="store_true", help="print full envelopes instead of compact summaries")
    args = ap.parse_args(argv)
    res = asyncio.run(run(full=args.full))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
