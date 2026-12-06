"""wR-sci independent scientific review (did not build any of this). Reviewed: master 8e76e12.

Each test marked xfail(strict=True, reason="SCI-<n> ...") demonstrates a defect listed in
research/reviews/SCIENTIFIC_REVIEW.md. It FAILS on the current tree and turns the gate red (XPASS) once the defect
is fixed: then delete the marker. Unmarked tests pin properties that were checked and found sound.

The tests read committed files only (results/, docs, dev data); they make no model calls and need no network.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "results" / "runs"
CLI = ROOT / "results" / "cli_runs"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# --------------------------------------------------------------------------- SCI-1 (critical)


@pytest.mark.xfail(strict=True, reason="SCI-1: committed model runs (results/cli_runs) contradict 'no model has "
                                       "been run' in README / LIMITATIONS / BENCHMARKS, and are unreported")
def test_sci1_docs_do_not_deny_committed_model_runs():
    summary = json.loads((CLI / "summary.json").read_text(encoding="utf-8"))
    vendor_rows = [k for k in summary if k.split("/")[0] in ("codex", "agy", "claude")]
    assert vendor_rows, "precondition: committed vendor rows exist"
    denials = {
        "README.md": ["No model has been run", "Model baselines are pending API keys"],
        "LIMITATIONS.md": ["No model baselines have been run"],
        "BENCHMARKS.md": ["no LLM was called"],
    }
    found = [(f, s) for f, ss in denials.items() for s in ss if s in _read(f)]
    assert not found, found


# --------------------------------------------------------------------------- SCI-3 (major)


@pytest.mark.xfail(strict=True, reason="SCI-3: the P1/TCP answer extractor scores a correct written date as wrong; "
                                       "the prompt states no answer format, so model rows measure format, not "
                                       "reasoning")
def test_sci3_tcp_scorer_accepts_a_correct_answer_written_as_a_date():
    from bench.public import tcp

    # verbatim opening of the GPT-6.2-Astra reply in results/cli_runs/codex/p1/ (gold 2011-12-21, scored wrong)
    reply = "**Wednesday, December 21, 2011**, is the earliest finish if one person handles each task."
    assert tcp.score_answer(reply, "2011-12-21", "long")


def test_sci3_tcp_scorer_accepts_iso_stamp():
    """Sanity: the extractor itself works on ISO stamps (the defect is format coverage, not the comparison)."""
    from bench.public import tcp

    assert tcp.score_answer("2011-12-21", "2011-12-21", "long")


# --------------------------------------------------------------------------- SCI-4 (major)


@pytest.mark.xfail(strict=True, reason="SCI-4: Claude CLI-run records claim effort 'high' while the run plan says "
                                       "'session default' (the effort was never observed)")
def test_sci4_claude_effort_label_matches_run_plan():
    plan = _read("results/cli_runs/PLAN.md")
    row = next(l for l in plan.splitlines() if l.startswith("| Claude Opus 5.5 |"))
    planned = row.strip("|").split("|")[-1].strip()
    efforts = {json.loads(p.read_text(encoding="utf-8")).get("effort")
               for p in (CLI / "claude").rglob("*.json")}
    assert efforts == {planned}, (planned, efforts)


# --------------------------------------------------------------------------- SCI-5 (major)

ANSWER_DERIVED = {
    "late", "on-time", "tied-binding-chains",  # C1: computed from the hidden slip / chains
    "no-feasible-recovery", "target-reachable", "no-intervention-needed", "deterministic-plan-insufficient",
    "multi-lever-optimum", "jointly-useful-low-impact-levers",  # C3/C4: from the hidden optimum
}


def _answer_derived(tag: str) -> bool:
    return tag in ANSWER_DERIVED or tag.endswith("-optimal") or tag.startswith("greedy-")


@pytest.mark.xfail(strict=True, reason="SCI-5: the item dict handed to run_engine / run_system carries case-mix "
                                       "tags computed from the hidden answer (e.g. C5 '<first action>-optimal')")
@pytest.mark.parametrize("suite_name", ["SUITE_C1", "SUITE_C5"])
def test_sci5_items_given_to_systems_carry_no_answer_derived_tags(suite_name):
    from bench.construction import suite as S

    su = getattr(S, suite_name)
    leaked = {t for it in su.items("dev") for t in it["tags"] if _answer_derived(t)}
    assert not leaked, sorted(leaked)


def test_sci5_dev_instances_still_contain_no_answer_fields():
    """Sound: the instance tree itself (what systems read) has no answer keys (re-checked independently of
    tests/test_cib.py, including the C5 tag vocabulary)."""
    root = ROOT / "bench" / "construction" / "data" / "instances"
    for p in root.rglob("*.json"):
        text = p.read_text(encoding="utf-8")
        for k in ("binding_chains", "optimal_plans", "true_model", "realised_world", "-optimal\""):
            assert k not in text, (p, k)


# --------------------------------------------------------------------------- SCI-8 (major)


@pytest.mark.xfail(strict=True, reason="SCI-8: the deck titles a slide 'The $40k mistake' although the project's "
                                       "own Act-1 samples (3/3) show the model did not make it")
def test_sci8_deck_does_not_imply_the_model_made_the_40k_mistake():
    assert "We do not claim that models make" in _read("LIMITATIONS.md")  # the project's own finding
    heads = [l for l in _read("deck/deck.md").splitlines() if l.startswith("#")]
    assert not [h for h in heads if "$40k mistake" in h], heads


# --------------------------------------------------------------------------- SCI-9 (major)


@pytest.mark.xfail(strict=True, reason="SCI-9: README's SCHEDBench JSPLib row reports only feasibility (trivial "
                                       "for parse->dispatch) and omits the gap / joint metric (7/40)")
def test_sci9_readme_schedbench_row_reports_quality_not_only_feasibility():
    rows = [l for l in _read("README.md").splitlines() if "JSPLib" in l and l.startswith("|")]
    assert rows
    assert all(re.search(r"gap|7/40|17\.5", r) for r in rows), rows


# --------------------------------------------------------------------------- SCI-10 (minor)


def _scored_runs_by_row() -> dict:
    out: dict = defaultdict(set)
    for f in sorted(RUNS.glob("*/records.jsonl")):
        if f.parent.name.startswith("_"):
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            if '"verdict": "pass"' not in line and '"verdict": "fail"' not in line:
                continue
            r = json.loads(line)
            out[(r["suite"], r["split"], r["model_id"])].add(f.parent.name)
    return out


@pytest.mark.xfail(strict=True, reason="SCI-10: the report keeps only the latest record per item and does not list "
                                       "superseded held-out runs (PREREGISTRATION v2.2 promises it does)")
def test_sci10_report_lists_every_run_that_scored_a_row():
    summary = json.loads((RUNS / "_report" / "summary.json").read_text(encoding="utf-8"))
    listed = {(r["suite"], r["split"], r["model_id"]): set(r.get("runs", [])) | set(r.get("superseded_runs", []))
              for r in summary}
    missing = {k: sorted(v - listed.get(k, set())) for k, v in _scored_runs_by_row().items()
               if k[1] == "heldout" and v - listed.get(k, set())}
    assert not missing, missing


# --------------------------------------------------------------------------- SCI-11 (minor)


@pytest.mark.xfail(strict=True, reason="SCI-11: run provenance gaps (a held-out run without manifest.json; dev "
                                       "runs with git_commit None / 'unknown')")
def test_sci11_every_run_has_a_manifest_with_a_commit():
    bad = []
    for d in sorted(p for p in RUNS.iterdir() if p.is_dir() and not p.name.startswith("_")):
        m = d / "manifest.json"
        if not m.exists():
            bad.append((d.name, "no manifest.json"))
            continue
        c = json.loads(m.read_text(encoding="utf-8")).get("git_commit")
        if not (isinstance(c, str) and re.fullmatch(r"[0-9a-f]{40}", c)):
            bad.append((d.name, c))
    assert not bad, bad


# --------------------------------------------------------------------------- SCI-20 (minor)


@pytest.mark.xfail(strict=True, reason="SCI-20: CLI summary rows for the engine do not say it reads structured "
                                       "input (C1/C3) or is a template parser (P3), next to text-reading models")
def test_sci20_cli_summary_labels_engine_input_mode():
    s = json.loads((CLI / "summary.json").read_text(encoding="utf-8"))
    labels = {k: s[k]["model"] for k in ("criticalpath-v5/cib-c1", "criticalpath-v5/cib-c3", "criticalpath-v5/p3")}
    assert "structured" in labels["criticalpath-v5/cib-c1"].lower(), labels
    assert "structured" in labels["criticalpath-v5/cib-c3"].lower(), labels
    assert "parser" in labels["criticalpath-v5/p3"].lower(), labels


# --------------------------------------------------------------------------- sound properties (pinned)


def test_solid_p3_official_rate_recomputes_from_saved_records():
    """README's P3 headline (96/100 held-out) recomputes offline with the vendored official scorer."""
    from bench.public import np_official_eval as E

    j = json.loads((ROOT / "results" / "public" / "natural_plan_calendar_parser_solver.json").read_text("utf-8"))
    r = j["records_eval"]
    assert len(r) == 100
    assert E.compute_solve_rate([x["response"] for x in r], [x["golden_plan"] for x in r]) == pytest.approx(0.96)


def test_solid_posthoc_normalisers_are_format_only_and_idempotent_on_official_format():
    """normalise_p3 leaves an already-official answer unchanged (so it cannot help the engine row or a compliant
    model); it is applied to every vendor row by cmd_score."""
    from bench.cli_models import normalise_p3

    s = "Here is the proposed time: Monday, 9:30 - 10:00"
    assert normalise_p3(s) == s
