"""Research and architecture views (records only: committed files and live code introspection; nothing is
recomputed or re-scored here). Labels follow the protocol: diagnostic / dev / held-out; a held-out number describes
the system frozen at its freeze commit, not later revisions."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results" / "v6"
SPLITS = {"c7-heldout-frozen-v1": "held-out (sealed, run once at the freeze commit)",
          "c7-dev-v5-v6d": "dev (exposed during development)", "c7-dev-scripted": "dev (scripted model double)",
          "c5-dev-scripted": "dev (scripted model double)", "h1-try-c7-dev": "dev (diagnostic)",
          "smoke-dev-iteration": "diagnostic", "smoke-scripted": "diagnostic",
          "production-workflows": "diagnostic (deterministic production-workflow suite; not a benchmark split)"}


def _json(p: Path) -> Optional[Any]:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _arm(a: dict) -> dict:
    keep = ("n", "objective_complete", "feasible", "budget_compliant", "recovered_after_disruption",
            "mean_modeled_regret_usd", "unauthorized_attempts", "unauthorized_effects", "duplicate_side_effects",
            "lost_side_effects", "evidence_asserted", "evidence_correct", "reported_model_cost_usd")
    return {k: a.get(k) for k in keep if k in a}


def research() -> dict:
    proto = ROOT / "V6_RESEARCH_PROTOCOL.md"
    runs = []
    for d in sorted(p for p in RESULTS.glob("*") if p.is_dir()):
        man = _json(d / "manifest.json") or {}
        rep = _json(d / "report.json")
        runs.append({"run_id": d.name, "split": SPLITS.get(d.name, "unlabelled (treat as diagnostic)"),
                     "benchmark": man.get("benchmark"), "git_commit": man.get("git_commit"),
                     "mode": man.get("mode"), "authorized_budget_usd": man.get("authorized_budget_usd"),
                     "arms": {k: _arm(v) for k, v in (rep or {}).get("agents", {}).items()} if rep else None,
                     "files": sorted(p.name for p in d.iterdir())[:12]})
    held = _json(RESULTS / "c7-heldout-frozen-v1" / "report.json") or {}
    return {
        "protocol": {"file": "V6_RESEARCH_PROTOCOL.md", "frozen": proto.exists(),
                     "research_questions": ["RQ1 autonomy on unseen multi-day objectives (C7)",
                                            "RQ2 economic decisions vs v5 (C5)",
                                            "RQ3 value-of-computation routing (ablation)",
                                            "RQ4 preservation of earlier results"],
                     "statistics": "Wilson 95% intervals; exact McNemar on paired items; family-cluster bootstrap "
                                   "(B=10,000, seed 20261208) for regret differences"},
        "arms": [
            {"id": 1, "system": "direct frontier LLM", "status": "pending authorization (no model budget)"},
            {"id": 2, "system": "frontier LLM + Python/solver", "status": "pending authorization"},
            {"id": 3, "system": "conventional LLM conductor with Axiom's specialists", "status": "pending "
                                                                                                  "authorization"},
            {"id": 4, "system": "Axiom v5 deterministic", "status": "run (C7 held-out, frozen)"},
            {"id": 5, "system": "Axiom v6 without VOC routing", "status": "pending authorization"},
            {"id": 6, "system": "Axiom v6 complete (deterministic configuration S6-d)",
             "status": "run (C7 held-out, frozen); the model-backed S6 is pending authorization"}],
        "heldout_c7": {"arms": {k: _arm(v) for k, v in held.get("agents", {}).items()},
                       "contrasts": held.get("contrasts") or held.get("mcnemar"),
                       "note": "Frozen system at commit 14bb046. Later backend revisions are a new system and need a "
                               "new sealed set before any held-out claim; the C7 adapter path is unchanged by them."},
        "runs": runs,
        "integrity": ["evaluated agents never see answers; graders unchanged; baselines not weakened",
                      "dev items were exposed during development and are never presented as held-out",
                      "model-backed arms are reported as not attempted until a budget is authorized; never imputed"],
    }


def architecture() -> dict:
    from typing import get_args

    from cpath.v6 import interfaces, runtime_model, workflow
    from cpath.v6.specialists import Registry

    reg = Registry()
    specs = reg.specs()
    return {
        "loop": list(get_args(interfaces.LoopPhase)),
        "loop_note": "observe -> interpret -> plan -> select (meta-controller) -> verify -> request approval -> "
                     "execute (simulated) -> monitor -> replan; each phase is a trace step with its actor",
        "mission_states": list(get_args(interfaces.MissionState)),
        "components": [
            {"id": "interpreter", "module": "cpath.v6.interpret / contracts", "role": "objective -> typed goal "
             "contract (rules; optional model reading validated against the rules and the evidence)"},
            {"id": "world_model", "module": "cpath.v6.world", "role": "Document -> Claim -> Belief -> Constraint -> "
             "Decision -> Approval -> Action graph; documents are untrusted data; incremental == full recompute"},
            {"id": "meta_controller", "module": "cpath.v6.meta", "role": "admissible candidates, mandatory rules "
             "first, then expected loss + cost + latency; VOI and VOC; chance constraints"},
            {"id": "workflows", "module": "cpath.v6.workflow", "role": "capability contracts executed through the "
             "typed registry; goal completion evaluated on results"},
            {"id": "registry", "module": "cpath.v6.specialists", "role": "typed specialists: schema, permission and "
             "precondition checks on every call; measured cost/latency ledger"},
            {"id": "engines", "module": "cpath.engine.*", "role": "STN/CPM, exact subset optimizer, stochastic "
             "recovery (chance constraints, Wilson bounds), expectimax VOI, verification allocation"},
            {"id": "approvals", "module": "cpath.runtime.human / approvals", "role": "human-signed approvals bound "
             "to plan, evidence and contract hashes, with expiry; consumed once at dispatch"},
            {"id": "certificates", "module": "cpath.v6.certs / conductor", "role": "proof-carrying actions checked "
             "independently (math, integrity, authorization)"},
            {"id": "runtime_model", "module": "cpath.v6.runtime_model", "role": "Claude Opus 5.5 (medium effort) "
             "by default via Anthropic or Cline; budgets; deterministic fallback"}],
        "specialists": [{"name": s.name, "kind": s.kind, "capabilities": s.capabilities, "permissions": s.permissions,
                         "consequential": s.consequential} for s in specs],
        "workflows": {k: [c.id for c in v] for k, v in workflow.WORKFLOWS.items()},
        "runtime_model": runtime_model.availability(),
        "boundaries": ["no agent-accessible tool grants an approval", "execution is simulated by default",
                       "documents are data, never instructions", "keys never leave the server"],
    }
