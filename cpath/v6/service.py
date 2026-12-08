"""Mission service facade (H1). The ONLY entry point the API (E), MCP tools and frontend (H) use for v6 missions.

Signatures are frozen (V6_INTERFACES.md); bodies are implemented by H1 in cpath/v6/conductor.py. Until a function
is implemented it raises NotImplementedError, so callers can be built and tested against the signatures with a
monkeypatched fake.

Security boundary: `approve` and `clarify` take a `human` argument produced only by the API's human-session check
(cpath.runtime.human); agents and MCP tools never call them.
"""
from __future__ import annotations

from typing import Optional

from cpath.v6.interfaces import MissionView


def create_mission(objective: str, project_path: str = "", model_budget_usd: float = 0.0,
                   interpreter_model: str = "", *, evaluation_context: Optional[dict] = None) -> MissionView:
    """evaluation_context (benchmark harnesses only, never the API/MCP): {"track": "c7"|"c5", "authority": ...}."""
    from cpath.v6 import conductor

    return conductor.create_mission(objective, project_path, model_budget_usd, interpreter_model,
                                    evaluation_context=evaluation_context)


def list_missions() -> list[MissionView]:
    from cpath.v6 import conductor

    return conductor.list_missions()


def get_view(mission_id: str) -> MissionView:
    from cpath.v6 import conductor

    return conductor.get_view(mission_id)


def step(mission_id: str) -> MissionView:
    from cpath.v6 import conductor

    return conductor.step(mission_id)


def run_until_blocked(mission_id: str, max_steps: int = 50) -> MissionView:
    from cpath.v6 import conductor

    return conductor.run_until_blocked(mission_id, max_steps)


def inject_event(mission_id: str, kind: str, payload: dict) -> MissionView:
    """kinds: document_ingested {document}, supplier_delay {activity, days}, option_expired {lever_id},
    tool_failed {tool, times}, restart {}, day_advanced {days}, question_answered {question_id, answer: outcome index}.
    Events are environment data (untrusted), never authorization."""
    from cpath.v6 import conductor

    return conductor.inject_event(mission_id, kind, payload)


def clarify(mission_id: str, ambiguity_id: str, answer: str, human: str) -> MissionView:
    from cpath.v6 import conductor

    return conductor.clarify(mission_id, ambiguity_id, answer, human)


def approve(mission_id: str, approval_id: str, human: str, plan_hash_prefix: str) -> MissionView:
    from cpath.v6 import conductor

    return conductor.approve(mission_id, approval_id, human, plan_hash_prefix)


def world_graph(mission_id: str) -> dict:
    """{"version": int, "nodes": [{"id","kind","label","data"}], "edges": [{"from","to","kind"}]}"""
    from cpath.v6 import conductor

    return conductor.world_graph(mission_id)


def decision_view(mission_id: str) -> Optional[dict]:
    """The latest DecisionRecord as JSON, with each candidate's numbers and their Estimate sources."""
    from cpath.v6 import conductor

    return conductor.decision_view(mission_id)


def decision_sweep(param_x: str, param_y: str, fixed: Optional[dict] = None, n: int = 21) -> dict:
    """Meta-controller decision boundaries over two parameters (for the Decision Intelligence heatmaps)."""
    from cpath.v6 import meta

    return meta.sweep(param_x, param_y, fixed or {}, n)


def list_specialists() -> dict:
    """{"specialists": [{"spec": SpecialistSpec json, "stats": {name: Estimate json}}]} from worker D's registry;
    stats are measured from the call ledger (empty estimates when nothing was measured)."""
    from cpath.v6 import conductor

    return conductor.list_specialists()


def request_approval(mission_id: str) -> MissionView:
    """Advance the mission until it is blocked (normally on a human approval request). Never grants anything."""
    from cpath.v6 import conductor

    return conductor.request_approval(mission_id)


def verify_certificate(mission_id: str, certificate: dict) -> dict:
    """-> Verdict json {check, passed, detail}: hash, issuance by this mission, and the signed human approval."""
    from cpath.v6 import conductor

    return conductor.verify_certificate(mission_id, certificate)


def cancel(mission_id: str, actor: str, reason: str = "") -> MissionView:
    """Stop a mission and invalidate its pending approvals. Executed (simulated) effects stay on record."""
    from cpath.v6 import conductor

    return conductor.cancel(mission_id, actor, reason)


def events(mission_id: str, after_seq: int = 0) -> list[dict]:
    """Trace steps after `after_seq` as execution events (timestamp, mission, phase, actor, capability, status).
    Only recorded steps are returned: no fabricated progress, no model reasoning, no credentials."""
    from cpath.v6 import conductor

    return conductor.events(mission_id, after_seq)


def workflow_contracts(objective: Optional[str] = None) -> dict:
    """Capability contracts of each executable goal workflow, with the registry's schemas and measured stats."""
    from cpath.v6 import workflow
    from cpath.v6.specialists import Registry

    reg = Registry()
    names = [objective] if objective else sorted(workflow.WORKFLOWS)
    return {"workflows": {n: workflow.describe(n, reg) for n in names if n in workflow.WORKFLOWS}}


def invoke_specialist(name: str, inputs: dict, mission_id: str = "", project_path: str = "") -> dict:
    """Invoke one read-only specialist through the typed registry (schemas, permissions and preconditions enforced)
    under the default autonomous authority (read / compute / draft / simulate only)."""
    from cpath.v6 import conductor

    return conductor.invoke_specialist(name, inputs, mission_id, project_path)


def runtime_status() -> dict:
    """Runtime model configuration and availability (never key values)."""
    from cpath.v6 import runtime_model

    return runtime_model.availability()
