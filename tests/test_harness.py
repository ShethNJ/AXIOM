"""Harness tests: generator determinism + independence, engine vs brute force, providers without keys,
run records (pending never scored), statistics, sandbox refusal."""
from __future__ import annotations

import json
import math

import pytest

from bench import baseline, providers, report, run, sandbox_agent
from bench.construction.suite import SUITE_C1, SUITE_C3
from cpath import llm
from gen import generator as G


def test_generator_is_deterministic_and_answers_hidden(tmp_path):
    a = G.generate_one("c3", "dev", 3)
    b = G.generate_one("c3", "dev", 3)
    assert a == b
    m = G.write("c1", "dev", 3, tmp_path)
    inst = tmp_path / "instances" / "c1" / "dev" / "c1-dev-0000"
    visible = [p.name for p in inst.rglob("*")]
    assert "project.json" in visible and "question.txt" in visible
    assert not any("answer" in n for n in visible)
    assert (tmp_path / "answers" / "c1" / "dev" / "c1-dev-0000.json").exists()
    assert len(m["seeds"]) == 3 and m["dataset_sha256"]


def test_generator_does_not_import_cpath():
    import re

    src = open(G.__file__, encoding="utf-8").read()
    assert not re.search(r"^\s*(from|import)\s+cpath", src, re.M)


def test_quotes_match_documents():
    _, _, project, _ = G.generate_one("c3", "heldout", 1)
    docs = {d["doc_id"]: d["text"] for d in project["documents"]}
    for f in project["facts"]:
        s = f["source"]
        assert docs[s["doc_id"]][s["start"]:s["end"]] == s["quote"]


def test_dev_and_heldout_configs_differ():
    assert G.CONFIGS["dev"] != G.CONFIGS["heldout"]
    dev_seeds = {G.CONFIGS["dev"]["seed_base"] + G.TRACK_OFFSET[t] + i for t in G.TRACK_OFFSET for i in range(1000)}
    ho_seeds = {G.CONFIGS["heldout"]["seed_base"] + G.TRACK_OFFSET[t] + i for t in G.TRACK_OFFSET for i in range(1000)}
    assert not dev_seeds & ho_seeds


@pytest.mark.parametrize("suite", [SUITE_C1, SUITE_C3])
def test_engine_matches_brute_force_on_dev(suite):
    items = suite.items("dev", 15)
    for it in items:
        assert suite.score(it, suite.run_engine(it))["correct"], it["item_id"]
        assert suite.score(it, suite.oracle_output(it))["correct"], it["item_id"]


def test_c3_scoring_rejects_bad_plans():
    it = SUITE_C3.items("dev", 1)[0]
    assert not SUITE_C3.score(it, {"plan": ["NOPE"], "zero_impact": []})["correct"]
    assert not SUITE_C3.score(it, None)["correct"]


def test_parse_answer():
    assert baseline.parse_answer('think...\n```json\n{"plan": ["O1"], "zero_impact": []}\n```') == {
        "plan": ["O1"], "zero_impact": []}
    assert baseline.parse_answer("no json here") is None


def test_providers_raise_notconfigured_without_keys(monkeypatch):
    for ks in providers.KEY_ENV.values():
        for k in ks:
            monkeypatch.delenv(k, raising=False)
    for vendor, fn in providers.PROVIDERS.items():
        assert not providers.has_key(vendor)
        with pytest.raises(llm.NotConfigured):
            fn("hi", "x", {})


def test_run_records_pending_never_scored(tmp_path, monkeypatch):
    for ks in providers.KEY_ENV.values():
        for k in ks:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "cache")
    rid = run.main(["--suite", "cib-c1", "--models", "criticalpath-v5,claude-haiku-5-5,claude-haiku-5-5+sandbox",
                    "--limit", "2", "--out", str(tmp_path)])
    recs = [json.loads(x) for x in (tmp_path / rid / "records.jsonl").read_text().splitlines()]
    required = {"model_id", "reasoning", "dataset_version", "item_id", "seed", "prompt_version", "tool_config",
                "tokens_in", "tokens_out", "cost_usd", "cost_estimated", "latency_ms", "status", "raw_output",
                "verdict", "git_commit", "failure_reason"}
    for r in recs:
        assert required <= set(r)
    by = {}
    for r in recs:
        by.setdefault(r["model_id"], []).append(r)
    assert all(r["status"] == run.PENDING_CREDS and r["verdict"] is None for r in by["claude-haiku-5-5"])
    assert all(r["status"] == run.REFUSED_SANDBOX and r["verdict"] is None for r in by["claude-haiku-5-5+sandbox"])
    assert all(r["verdict"] == "pass" for r in by["criticalpath-v5"])
    rows = report.summarise(report.load_records(tmp_path))
    pend = [x for x in rows if x["model_id"] == "claude-haiku-5-5"][0]
    assert pend["status"] != "scored" and "accuracy" not in pend


def test_wilson_and_bootstraps():
    lo, hi = report.wilson(50, 50)
    assert hi == 1.0 and 0.92 < lo < 0.94
    lo, hi = report.wilson(5, 10)
    assert math.isclose(lo, 0.2366, abs_tol=1e-3) and math.isclose(hi, 0.7634, abs_tol=1e-3)
    d = report.paired_bootstrap([1, 1, 1, 0], [0, 1, 1, 0])
    assert d["diff"] == 0.25 and d["lo"] <= d["diff"] <= d["hi"]
    c = report.clustered_bootstrap([1, 1, 0, 0], ["a", "a", "b", "b"])
    assert c["mean"] == 0.5 and c["n_clusters"] == 2


def test_sandbox_refuses_without_isolation(monkeypatch):
    monkeypatch.setattr(sandbox_agent.shutil, "which", lambda name: None)
    with pytest.raises(sandbox_agent.SandboxUnavailable):
        sandbox_agent.run_item({})
