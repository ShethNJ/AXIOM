"""Harness tests (bench/run.py, bench/report.py, providers, sandbox guard).

Generator / CIB-suite correctness (determinism, leakage, engine vs oracle) lives in tests/test_cib*.py.
Most tests here use a small fake suite so they do not depend on generated data."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from bench import baseline, providers, report, run, sandbox_agent
from cpath import llm, registry

ROOT = Path(__file__).resolve().parent.parent


class FakeSuite:
    """Two source instances x two items; engine right on odd ids; no oracle; one system defined."""

    name = "fake-harness"
    oracle_available = False
    systems = {"criticalpath-v3": "fake deterministic system"}

    def items(self, split="dev", limit=None):
        its = [{"item_id": f"f{i}", "split": split, "seed": i, "source_instance": f"s{i // 2}", "tags": ["t"],
                "complexity": {"n_activities": 5 + i}} for i in range(4)]
        return its[: limit or None]

    def dataset_version(self, split="dev"):
        return "fake:1"

    def run_engine(self, item):
        return {"x": int(item["item_id"][1:]) % 2, "_engine_checks_passed": True}

    def run_system(self, system_id, item):
        return {"x": 1}

    def oracle_output(self, item):  # pragma: no cover - must never be called
        raise AssertionError("oracle_available is False")

    def visible_inputs(self, item):
        return [("a.txt", "doc")], "q"

    def direct_prompt(self, item):
        return "OFFICIAL PROMPT " + item["item_id"]

    def parse_direct(self, text):
        return {"x": 1} if "ONE" in text else {"x": 0}

    def score(self, item, out):
        ok = isinstance(out, dict) and out.get("x") == 1
        return {"correct": ok, "metrics": {"regret_usd": 0.0 if ok else 100.0, "p_pred": 0.8, "realised": float(ok)},
                "detail": "fake"}

    def run(self):
        return []


@pytest.fixture
def fake(monkeypatch, tmp_path):
    for ks in providers.KEY_ENV.values():
        for k in ks:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(sandbox_agent.shutil, "which", lambda name: None)
    s = registry.register_suite(FakeSuite())
    yield s
    registry.SUITES.pop(s.name, None)


def _records(out: Path, rid: str) -> list[dict]:
    return [json.loads(x) for x in (out / rid / "records.jsonl").read_text(encoding="utf-8").splitlines()]


def _cache_reply(suite, item, spec: dict, text: str, tin=1000, tout=100):
    prompt = suite.direct_prompt(item)
    params = dict(spec.get("reasoning") or {})
    params["max_tokens"] = spec.get("max_tokens", 16000)
    p = llm.CACHE_DIR / f"{llm.cache_key(prompt, spec['api_model_id'], params)}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"text": text, "tokens_in": tin, "tokens_out": tout, "cost_usd": 0.0, "latency_ms": 7}))


REQUIRED = {"run_id", "suite", "dataset_version", "git_commit", "harness_version", "model_id", "kind", "reasoning",
            "item_id", "split", "seed", "source_instance", "tags", "complexity", "prompt_version", "tool_config",
            "tokens_in", "tokens_out", "cost_usd", "cost_estimated", "latency_ms", "cached", "status", "raw_output",
            "parsed_output", "verdict", "metrics", "evaluator_detail", "failure_reason"}


def test_run_statuses_and_record_fields(fake, tmp_path):
    rid = run.main(["--suite", fake.name, "--models",
                    "criticalpath-v5,oracle,criticalpath-v3,reference-policy,claude-haiku-5-5,claude-haiku-5-5+sandbox",
                    "--out", str(tmp_path / "runs")])
    recs = _records(tmp_path / "runs", rid)
    for r in recs:
        assert REQUIRED <= set(r), REQUIRED - set(r)
    by: dict = {}
    for r in recs:
        by.setdefault(r["model_id"], []).append(r)
    assert [r["verdict"] for r in by["criticalpath-v5"]] == ["fail", "pass", "fail", "pass"]
    assert all(r["status"] == run.NA_ORACLE and r["verdict"] is None for r in by["oracle"])
    assert all(r["verdict"] == "pass" for r in by["criticalpath-v3"])
    assert all(r["status"] == run.NA_SYSTEM and r["verdict"] is None for r in by["reference-policy"])
    assert all(r["status"] == run.PENDING_CREDS and r["verdict"] is None for r in by["claude-haiku-5-5"])
    assert all(r["status"] == run.REFUSED_SANDBOX == "pending: no isolation" and r["verdict"] is None
               for r in by["claude-haiku-5-5+sandbox"])
    assert by["criticalpath-v5"][0]["tags"] == ["t"] and by["criticalpath-v5"][3]["complexity"] == {"n_activities": 8}
    rows = {r["model_id"]: r for r in report.summarise(report.load_records(tmp_path / "runs"))}
    for m in ("oracle", "reference-policy", "claude-haiku-5-5", "claude-haiku-5-5+sandbox"):
        assert rows[m]["status"] != "scored" and "accuracy" not in rows[m]
    assert rows["criticalpath-v5"]["accuracy"] == 0.5
    assert rows["criticalpath-v3"]["mcnemar_vs_reference"]["b01"] == 0
    assert rows["criticalpath-v3"]["mcnemar_vs_reference"]["b10"] == 2
    assert rows["criticalpath-v5"]["regret"]["mean"] == 50.0
    assert math.isclose(rows["criticalpath-v5"]["brier"], (0.8 ** 2 * 2 + 0.2 ** 2 * 2) / 4)


def test_direct_uses_official_prompt_and_parser(fake, tmp_path):
    spec = run.load_models()["claude-haiku-5-5"]
    item = fake.items()[0]
    _cache_reply(fake, item, spec, "the answer is ONE")
    rec = run.run_one(fake, item, "claude-haiku-5-5", spec, False, {"run_id": "t", "suite": fake.name})
    assert rec["prompt_version"] == "fake-harness-official" and rec["cached"] is True
    assert rec["parsed_output"] == {"x": 1} and rec["verdict"] == "pass"
    assert math.isclose(rec["cost_usd"], 1000 / 1e6 * spec["price_in"] + 100 / 1e6 * spec["price_out"])
    assert rec["cost_estimated"] is True


def test_budget_exhausted(fake, tmp_path):
    spec = run.load_models()["claude-haiku-5-5"]
    for it in fake.items():
        _cache_reply(fake, it, spec, "ONE")
    rid = run.main(["--suite", fake.name, "--models", "claude-haiku-5-5", "--budget-usd", "0.0001",
                    "--out", str(tmp_path / "runs")])
    recs = _records(tmp_path / "runs", rid)
    assert recs[0]["verdict"] == "pass"
    assert [r["status"] for r in recs[1:]] == [run.BUDGET_EXHAUSTED] * 3
    assert all(r["verdict"] is None for r in recs[1:])


def test_smoke_runs_outside_results(tmp_path):
    rid = run.main(["--smoke", "--limit", "2", "--out", str(tmp_path)])
    assert (tmp_path / rid / "records.jsonl").exists()
    assert run.SMOKE_DIR.parts[-2:] == ("var", "smoke_runs")


def test_report_byte_stable_and_figures_embed_run_ids(fake, tmp_path):
    rid = run.main(["--suite", fake.name, "--models", "criticalpath-v5,criticalpath-v3,claude-haiku-5-5",
                    "--out", str(tmp_path / "runs")])
    args = ["--runs-dir", str(tmp_path / "runs"), "--out", str(tmp_path / "rep"), "--figures", str(tmp_path / "fig")]
    report.main(args)
    first = (tmp_path / "rep" / "leaderboard.md").read_bytes(), (tmp_path / "rep" / "summary.json").read_bytes()
    report.main(args)
    assert first == ((tmp_path / "rep" / "leaderboard.md").read_bytes(), (tmp_path / "rep" / "summary.json").read_bytes())
    pngs = sorted((tmp_path / "fig").glob("*.png"))
    assert pngs and all(rid.encode() in p.read_bytes() for p in pngs)
    readme = (tmp_path / "fig" / "README.md").read_text(encoding="utf-8")
    assert "6 C8 verification budget: pending: depends on the C8 generator" in readme
    assert "not scored" in first[0].decode()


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


def test_wilson_and_bootstraps():
    lo, hi = report.wilson(50, 50)
    assert hi == 1.0 and 0.92 < lo < 0.94
    lo, hi = report.wilson(5, 10)
    assert math.isclose(lo, 0.2366, abs_tol=1e-3) and math.isclose(hi, 0.7634, abs_tol=1e-3)
    d = report.paired_bootstrap([1, 1, 1, 0], [0, 1, 1, 0])
    assert d["diff"] == 0.25 and d["lo"] <= d["diff"] <= d["hi"]
    c = report.clustered_bootstrap([1, 1, 0, 0], ["a", "a", "b", "b"])
    assert c["mean"] == 0.5 and c["n_clusters"] == 2
    assert math.isclose(report.detectable_half_width(40), 0.155, abs_tol=5e-4)


def test_mcnemar_brier_reliability_regret_mae():
    m = report.mcnemar([1, 1, 1, 0, 0], [0, 0, 0, 0, 1])  # b10 = 3, b01 = 1, exact: 2 * P(X <= 1 | 4, .5) = 10/16
    assert (m["b10"], m["b01"]) == (3, 1) and math.isclose(m["p_value"], 0.625)
    a = [1] * 30 + [0] * 10
    b = [0] * 30 + [1] * 10
    m = report.mcnemar(a, b)  # chi-square with continuity: (|30 - 10| - 1)^2 / 40 = 9.025, p = erfc(sqrt(9.025/2))
    assert math.isclose(m["statistic"], 9.025) and math.isclose(m["p_value"], math.erfc(math.sqrt(9.025 / 2)))
    assert report.mcnemar([1, 0], [1, 0])["p_value"] == 1.0
    assert math.isclose(report.brier([0.8, 0.2], [1, 0]), 0.04)
    bins = report.reliability_bins([0.05, 0.15, 0.95, 1.0], [0, 1, 1, 1])
    assert [(b["n"], b["freq"]) for b in bins] == [(1, 0.0), (1, 1.0), (2, 1.0)]
    assert math.isclose(bins[2]["mean_p"], 0.975)
    r = report.regret_ci([100, 0, 50, 50], ["a", "a", "b", "b"])
    assert r["mean"] == 50 and r["n_clusters"] == 2 and r["lo"] <= 50 <= r["hi"]
    assert report.mae([1, 2], [2, 4]) == 1.5


def test_sandbox_refuses_without_isolation(monkeypatch):
    monkeypatch.setattr(sandbox_agent.shutil, "which", lambda name: None)
    with pytest.raises(sandbox_agent.SandboxUnavailable):
        sandbox_agent.run_item({})


KEY_RE = re.compile(rb"sk-[A-Za-z0-9_-]{20,}|sk-ant-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}")


def test_no_credentials_in_results_or_bench():
    hits = []
    for top in ("results", "bench", "cache"):
        d = ROOT / top
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if p.is_file() and p.suffix.lower() not in (".png", ".pyc") and p.stat().st_size < 50_000_000:
                if KEY_RE.search(p.read_bytes()):
                    hits.append(str(p))
    assert not hits, hits
