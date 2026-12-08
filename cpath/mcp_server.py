"""CriticalPath as an MCP server, so Amber (or any agent) can call it directly.

Tools are GENERATED from the analyzer registry: when a new analyzer registers itself
(e.g. `risk`, `ask`, `verify` in Phase B), it becomes an MCP tool with no change here.
Every tool returns the shared JSON Envelope (result, sources, confidence, needs_human, checks, usage).

Run:  python -m cpath.mcp_server          (stdio transport)
"""
from __future__ import annotations

import json
from importlib.util import find_spec
from pathlib import Path
from typing import Any, Callable

from mcp.server.mcpserver import MCPServer

from cpath import registry
from cpath.project import DEMO_PROJECT, ROOT, load_project, new_run_id
from cpath.runtime import mission_input
from cpath.schemas import Envelope
from cpath.v6 import service as missions
from cpath.v6.interfaces import MissionView

INSTRUCTIONS = (
    "CriticalPath diagnoses why a construction milestone is late, proves it with a checkable certificate, "
    "finds the cheapest certified recovery, and runs procurement jobs (e.g. chasing late submittals) with "
    "human approval. All outputs are JSON envelopes with sources (exact quotes), confidence and needs_human. "
    "No tool here can approve a consequential action: request_approval asks a human, who approves with "
    "`python -m cpath.cli approve <job_store> <plan_hash>` or the local web UI."
)


def _resolve_project(project_path: str) -> Path:
    """Projects must live inside the repo (no arbitrary file reads)."""
    if not project_path:
        return DEMO_PROJECT
    p = (ROOT / project_path).resolve()
    if ROOT not in p.parents or p.suffix != ".json":
        raise ValueError("project_path must be a .json file inside the CriticalPath repo")
    return p


def _needs_human(analyzer: str, reason: str) -> dict[str, Any]:
    return Envelope(run_id=new_run_id(), analyzer=analyzer, result={}, confidence=0.0,
                    needs_human=True, reason=reason).model_dump()


def _analyzer_tool(name: str) -> Callable[[str], dict[str, Any]]:
    def tool(project_path: str = "") -> dict[str, Any]:
        try:
            registry.load_plugins()
            state = load_project(_resolve_project(project_path))
            return registry.ANALYZERS[name].run(state).model_dump()
        except Exception as e:  # never crash the caller; hand off instead
            return _needs_human(name, f"{type(e).__name__}: {e}")

    tool.__name__ = name
    return tool


def compile_job(text: str) -> dict[str, Any]:
    """Compile a natural-language job into a typed JobProgram, or say why a human is needed."""
    try:
        from cpath.ir import compile as ir_compile

        fn = getattr(ir_compile, "compile_or_needs_human", None)
        if fn is not None:
            out = fn(text)
            return out.model_dump() if hasattr(out, "model_dump") else out
        return ir_compile.compile(text).model_dump()
    except Exception as e:
        return _needs_human("compile_job", f"{type(e).__name__}: {e}")


def verify_certificate(certificate_json: str, project_path: str = "", job_id: str = "") -> dict[str, Any]:
    """Independently re-check any certificate returned by diagnose/recover (infeasible, feasible, zero_impact,
    min_relaxation, optimal_over_candidates) against the project's raw data. With job_id (a durable job's
    store name), the job's program is passed so the job-aware checks (the job's own deadlines) run too."""
    try:
        from cpath.engine.checker import verify_any

        cert = json.loads(certificate_json)
        if not isinstance(cert, dict):
            raise ValueError("certificate_json must be a JSON object")
        job = None
        if job_id:
            from cpath.runtime import service

            st, js = service.open_job(job_id)
            job = js.program
            project_path = project_path or st.get_meta("project_path") or ""
        state = load_project(_resolve_project(project_path))
        return verify_any(cert, state, job=job).model_dump()
    except Exception as e:
        return {"check": "verify_certificate", "passed": False, "detail": f"{type(e).__name__}: {e}"}


def do_job(job_text: str, project_path: str = "") -> dict[str, Any]:
    """Run any construction job described in plain English, end to end: compile it to typed constraints,
    route it to the right engine, check every constraint independently, and return one JSON envelope.
    If the job is not understood or a check fails, needs_human is true with the reason (never a guess)."""
    try:
        from cpath.dispatch import do_job as _do_job

        state = load_project(_resolve_project(project_path))
        return _do_job(job_text, state).model_dump()
    except Exception as e:
        return _needs_human("do_job", f"{type(e).__name__}: {e}")


def _mission_result(name: str, view: MissionView) -> dict[str, Any]:
    needs_human = view.status in {"needs_clarification", "waiting_approval", "needs_human", "failed"}
    return Envelope(run_id=new_run_id(), analyzer=name, result=view.model_dump(mode="json"),
                    needs_human=needs_human, reason=view.reason or None).model_dump()


def mission_create(objective: str, project_path: str = "") -> dict[str, Any]:
    """Create a mission from a construction objective. The model budget defaults to zero."""
    try:
        view = mission_input.call(missions.create_mission, objective, mission_input.public_project(project_path))
        return _mission_result("mission_create", view)
    except Exception as error:
        return _needs_human("mission_create", str(error))


def mission_status(mission_id: str) -> dict[str, Any]:
    """Read a mission's durable status, trace, decision and pending human requests."""
    try:
        return _mission_result("mission_status", mission_input.call(missions.get_view, mission_input.plain_id(mission_id)))
    except Exception as error:
        return _needs_human("mission_status", str(error))


def mission_step(mission_id: str) -> dict[str, Any]:
    """Advance a mission by one iteration, respecting the mission's authorization gate."""
    try:
        return _mission_result("mission_step", mission_input.call(missions.step, mission_input.plain_id(mission_id)))
    except Exception as error:
        return _needs_human("mission_step", str(error))


def mission_inject_event(mission_id: str, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Submit a supported environment event. Documents are ingested as data."""
    try:
        view = mission_input.call(missions.inject_event, mission_input.plain_id(mission_id),
                                  mission_input.event_kind(kind), payload)
        return _mission_result("mission_inject_event", view)
    except Exception as error:
        return _needs_human("mission_inject_event", str(error))


def mission_request_approval(mission_id: str) -> dict[str, Any]:
    """Show the conductor's pending requests so a human can act through the CLI or local UI."""
    try:
        request = getattr(missions, "request_approval", missions.get_view)
        view = mission_input.call(request, mission_input.plain_id(mission_id))
        requests = [item.model_dump(mode="json") for item in view.pending_approvals if item.status == "requested"]
        reason = ("Use the mission CLI or local UI to respond to the pending requests." if requests
                  else "The conductor has no pending human approval request for this mission.")
        return Envelope(run_id=new_run_id(), analyzer="mission_request_approval", needs_human=bool(requests),
                        reason=reason, result={"mission_id": view.mission_id, "pending_approvals": requests}).model_dump()
    except Exception as error:
        return _needs_human("mission_request_approval", str(error))


def build_server() -> MCPServer:
    registry.load_plugins()
    server = MCPServer(name="criticalpath", instructions=INSTRUCTIONS, version="0.1.0")
    for name, analyzer in sorted(registry.ANALYZERS.items()):
        server.add_tool(_analyzer_tool(name), name=name, description=analyzer.description)
    server.add_tool(do_job, name="do_job")
    server.add_tool(compile_job, name="compile_job")
    server.add_tool(verify_certificate, name="verify_certificate")
    if find_spec("cpath.v6.conductor") is not None:
        for tool in (mission_create, mission_status, mission_step, mission_inject_event, mission_request_approval):
            server.add_tool(tool, name=tool.__name__)
    try:  # the job runner registers its MCP tools if present (W-B)
        from cpath.runtime import mcp_tools  # type: ignore

        mcp_tools.register(server)
    except ImportError:
        pass
    return server


if __name__ == "__main__":
    build_server().run("stdio")
