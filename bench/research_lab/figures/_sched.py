"""Shared loaders for the SCHEDBench figures (F08, F09, F10, F14, F16). Every number comes from the raw records."""
from __future__ import annotations

from bench.research_lab import common as C

FAMILIES = ["JSPLib", "RCPSP-SM"]
OUTCOMES = ["near_optimal", "feasible_suboptimal", "invalid", "no_answer", "not_attempted"]
OUTCOME_LABEL = {
    "near_optimal": "near-optimal (feasible, gap ≤ 5 %)",
    "feasible_suboptimal": "feasible, gap > 5 %",
    "invalid": "invalid (infeasible / unparseable)",
    "no_answer": "no answer (timeout, classifier stop)",
    "not_attempted": "not attempted (quota stop / never sent)",
}
DIAG_E2E = "results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl"
DIAG_LEG = "results/schedbench_v2/diagnostic/legacy_bNone_w8_s0.jsonl"
HELD_E2E = "results/schedbench_v2/heldout/e2e_b5.0_w8_s0.jsonl"
HELD_LEG = "results/schedbench_v2/heldout/legacy_bNone_w8_s0.jsonl"
ENGINE_LABEL = {"e2e": "Axiom (CP-SAT, 5 s)", "legacy": "Legacy engine (one-pass heuristic)"}
SHORT = {
    "agy-gemini-4-neon-medium": "Gemini 4 Neon medium (Antigravity)",
    "cc-claude-opus-5-5-medium": "Opus 5.5 medium (Claude Code)",
    "agy-claude-opus-5-5-medium": "Opus 5.5 medium (Antigravity)",
    "codex-gpt-6.2-sol-medium": "GPT-6.2-Sol medium (Codex)",
}
TAGS = list(C.P2_TAGS)


def tag_source(tag: str) -> str:
    return f"results/cli_runs/{tag}/p2"


def diagnostic(fd: C.FigureData) -> dict:
    """The 80 diagnostic items: e2e and legacy records keyed by item id, family per item, and the 4 model rows.
    Verifies that every model record's item id is one of the 80 (raises otherwise)."""
    e2e = {r["item_id"]: r for r in C.v2_records(fd, "diagnostic", "e2e")}
    leg = {r["item_id"]: r for r in C.v2_records(fd, "diagnostic", "legacy")}
    if set(e2e) != set(leg) or len(e2e) != 80:
        raise ValueError("diagnostic e2e / legacy item sets differ or are not 80")
    fam = {i: r["source_family"] for i, r in e2e.items()}
    models = {}
    coverage = {}
    for tag in TAGS:
        recs = C.p2_model_records(fd, tag)
        extra = sorted(set(recs) - set(e2e))
        if extra:
            raise ValueError(f"{tag}: item ids outside the 80 diagnostic items: {extra}")
        models[tag] = recs
        coverage[tag] = (len(recs), 80 - len(recs))
    return {"e2e": e2e, "legacy": leg, "family": fam, "models": models, "coverage": coverage}


def heldout_first100(fd: C.FigureData) -> dict:
    """Held-out primary run (Amendment 3): the first 100 e2e records in run order, legacy paired on the same items."""
    e2e_list = C.v2_records(fd, "heldout", "e2e")
    e2e = {r["item_id"]: r for r in e2e_list}
    leg_all = {r["item_id"]: r for r in C.v2_records(fd, "heldout", "legacy")}
    missing = sorted(set(e2e) - set(leg_all))
    if missing:
        raise ValueError(f"legacy records missing for analysed e2e items: {missing}")
    leg = {i: leg_all[i] for i in e2e}
    return {"e2e": e2e, "legacy": leg, "order": [r["item_id"] for r in e2e_list]}


def model_gap(r: dict):
    sc = (r or {}).get("score") or {}
    m = sc.get("metrics") or {}
    return m.get("gap") if m.get("feasible") else None


def public_index(fd: C.FigureData) -> dict:
    """item_id (schedbench-<instance_id>) -> public legacy record (bks, size, source_instance)."""
    out = {}
    for name in ("schedbench_jsp_parser_dispatch.json", "schedbench_rcpsp_sm_parser_sgs.json"):
        d = fd.read_json(C.PUBLIC / name)
        for r in d["records"]:
            out[f"schedbench-{r['instance_id']}"] = r
    return out
