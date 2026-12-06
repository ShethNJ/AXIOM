"""One harness for every model and suite.

  python -m bench.run --suite cib-c1 --models criticalpath-v5,oracle,claude-opus-5-5 [--split dev] [--limit N]
                      [--seed 0] [--dry-run] [--budget-usd X] [--out results/runs]
  python -m bench.run --smoke          # small deterministic smoke run into var/smoke_runs (never results/runs)

Writes <out>/<run_id>/records.jsonl (one record per model x item, failures kept) and manifest.json.

Suites come ONLY from cpath.registry (registry.load_plugins() imports bench/suites/*: cib-*, p1-p3).

Model kinds (bench/models.yaml):
  engine   suite.run_engine(item)            (criticalpath-v5; structured input unless the suite says otherwise)
  system   suite.run_system(model_id, item)  deterministic systems the suite defines in `suite.systems`
           (criticalpath-v3, reference-policy, baselines, ablations); not defined -> "n/a: system not defined ..."
  oracle   suite.oracle_output(item)         `suite.oracle_available is False` -> "n/a: no oracle for this suite"
  direct   one prompt -> cpath.llm.call      the suite's official `direct_prompt(item)` / `parse_direct(text)` when
           defined, else bench.baseline.build_prompt(visible_inputs) / parse_answer
  sandbox  bench.sandbox_agent               refuses without isolation -> "pending: no isolation"

Status strings (never scores): "pending: no credentials", "pending: model id not set", "pending: replay cache miss",
"pending: no isolation", "n/a: no oracle for this suite", "n/a: system not defined for this suite",
"budget exhausted", "dry-run". Scored records have status "ok" or "error" and verdict "pass" / "fail".

Record fields: run_id, suite, dataset_version, git_commit, harness_version, harness_seed, dry_run, model_id, kind,
api_model_id, reasoning, item_id, split, seed, source_instance, tags, complexity, prompt_version, tool_config,
tokens_in, tokens_out, cost_usd, cost_estimated, latency_ms, cached, status, raw_output, parsed_output, verdict,
metrics, evaluator_detail, failure_reason (+ prompt_sha256, tokens_in_estimate, retries for direct rows).

Budgets (K4): max_tokens per call from models.yaml; 1 retry on transport errors only (HTTP 429/5xx, network);
per-model USD cap from --budget-usd or models.yaml "budget_usd": once a model's cumulative estimated cost reaches
the cap, its remaining items are recorded as "budget exhausted".
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from cpath import llm, registry
from bench import baseline, providers, sandbox_agent

ROOT = Path(__file__).resolve().parent.parent
MODELS_FILE = Path(__file__).resolve().parent / "models.yaml"
RUNS_DIR = ROOT / "results" / "runs"
SMOKE_DIR = ROOT / "var" / "smoke_runs"
HARNESS_VERSION = "harness-v2"
MAX_RETRIES = 1  # transport errors only (429/5xx/network); preregistered (PLAN K4)
BACKOFF_S = (5,)

PENDING_CREDS = "pending: no credentials"
PENDING_ID = "pending: model id not set"
PENDING_REPLAY = "pending: replay cache miss"
REFUSED_SANDBOX = "pending: no isolation"
NA_ORACLE = "n/a: no oracle for this suite"
NA_SYSTEM = "n/a: system not defined for this suite"
BUDGET_EXHAUSTED = "budget exhausted"
DRY_RUN = "dry-run"
NA_DIRECT = "n/a: no direct-model protocol for this track"

SMOKE = [("cib-c1", "criticalpath-v5,oracle,claude-haiku-5-5"), ("cib-c3", "criticalpath-v5,oracle,claude-haiku-5-5")]


def load_models(path: Path = MODELS_FILE) -> dict:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(text)
    except ImportError:
        data = json.loads(text)
    return data["models"]


def git_commit() -> str:
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10)
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                               capture_output=True, text=True, timeout=10).stdout.strip()
        return r.stdout.strip() + ("+dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def load_suites() -> None:
    """Every suite registers itself through cpath.registry plugins (bench/suites/*.py)."""
    registry.load_plugins()


def _price(spec: dict, tin: int, tout: int) -> tuple[Optional[float], bool]:
    if spec.get("price_in") is None or spec.get("price_out") is None:
        return None, True
    return tin / 1e6 * spec["price_in"] + tout / 1e6 * spec["price_out"], bool(spec.get("price_estimated", True))


def _call_with_retries(prompt: str, api_id: str, params: dict):
    last = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            return llm.call(prompt, api_id, **params), attempt
        except providers.ProviderError as e:
            last = e
            if not e.retryable or attempt == MAX_RETRIES:
                raise
            time.sleep(BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)])
    raise last  # pragma: no cover


def _deterministic(rec: dict, fn, t0: float) -> None:
    try:
        rec["cost_usd"] = 0.0  # no model call
        out = fn()
        rec["raw_output"] = json.dumps(out, default=str, sort_keys=True)
        rec["parsed_output"] = {k: v for k, v in out.items() if not str(k).startswith("_")} \
            if isinstance(out, dict) else out
        if isinstance(out, dict) and out.get("_engine_checks_passed") is False:
            rec["failure_reason"] = "engine certificate check failed"
    except Exception as e:  # noqa: BLE001  failed runs are kept (scored as failures)
        rec["status"], rec["failure_reason"] = "error", f"{type(e).__name__}: {e}"
    rec["latency_ms"] = int((time.perf_counter() - t0) * 1000)


def base_record(item: dict, model_id: str, spec: dict, base: dict) -> dict:
    rec = dict(base)
    rec.update({"model_id": model_id, "kind": spec["kind"], "api_model_id": spec.get("api_model_id"),
                "reasoning": spec.get("reasoning"), "item_id": item["item_id"], "split": item["split"],
                "seed": item.get("seed"), "source_instance": item.get("source_instance", item["item_id"]),
                "tags": list(item.get("tags", []) or []), "complexity": dict(item.get("complexity", {}) or {}),
                "prompt_version": None, "tool_config": None,
                "tokens_in": 0, "tokens_out": 0, "cost_usd": None, "cost_estimated": False, "latency_ms": None,
                "cached": False, "status": "ok", "raw_output": None, "parsed_output": None, "verdict": None,
                "metrics": {}, "evaluator_detail": None, "failure_reason": None})
    return rec


def run_one(suite, item: dict, model_id: str, spec: dict, dry_run: bool, base: dict) -> dict:
    rec = base_record(item, model_id, spec, base)
    kind = spec["kind"]
    t0 = time.perf_counter()
    pending = getattr(suite, "status", None)
    if isinstance(pending, str) and pending.startswith("pending"):  # track not built yet (depends on a worker)
        rec["prompt_version"] = "none"
        rec["tool_config"] = {}
        rec["status"] = rec["failure_reason"] = pending
        return rec
    if kind == "engine":
        rec["prompt_version"] = "structured-input"
        rec["tool_config"] = {"input": "structured instance (see suite docs)"}
        _deterministic(rec, lambda: suite.run_engine(item), t0)
    elif kind == "system":
        rec["prompt_version"] = "deterministic-system"
        systems = getattr(suite, "systems", {}) or {}
        if model_id not in systems:
            rec["status"] = rec["failure_reason"] = NA_SYSTEM
            return rec
        rec["tool_config"] = {"system": systems[model_id]}
        _deterministic(rec, lambda: suite.run_system(model_id, item), t0)
    elif kind == "oracle":
        rec["prompt_version"] = "hidden-answer"
        rec["tool_config"] = {"input": "hidden answers"}
        if getattr(suite, "oracle_available", True) is False:
            rec["status"] = rec["failure_reason"] = NA_ORACLE
            return rec
        _deterministic(rec, lambda: suite.oracle_output(item), t0)
    elif kind == "sandbox":
        rec["prompt_version"] = "sandbox-v0 (design only)"
        rec["tool_config"] = {"tools": ["python (isolated container)"], "max_steps": spec.get("max_steps", 15)}
        try:
            sandbox_agent.run_item(item)
        except sandbox_agent.SandboxUnavailable as e:
            rec["status"], rec["failure_reason"] = REFUSED_SANDBOX, str(e)
            return rec
    elif kind == "direct" and getattr(suite, "direct_protocol", True) is False:
        rec["prompt_version"] = "none"
        rec["tool_config"] = {"tools": []}
        rec["status"] = NA_DIRECT
        rec["failure_reason"] = getattr(suite, "direct_protocol_note", NA_DIRECT)
        return rec
    elif kind == "direct":
        official = callable(getattr(suite, "direct_prompt", None))
        if official:
            try:
                prompt = suite.direct_prompt(item)
            except NotImplementedError:
                official = False
        if official:
            rec["prompt_version"] = f"{suite.name}-official"
            rec["tool_config"] = {"tools": [], "input": "official benchmark prompt, unchanged"}
        else:
            docs, question = suite.visible_inputs(item)
            prompt = baseline.build_prompt(docs, question)
            rec["prompt_version"] = baseline.PROMPT_VERSION
            rec["tool_config"] = {"tools": [], "input": "docs/*.txt + question.txt"}
        rec["prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()[:16]
        params = dict(spec.get("reasoning") or {})
        params["max_tokens"] = spec.get("max_tokens", 16000)
        api_id = spec["api_model_id"] or ""
        has_cache = (llm.CACHE_DIR / f"{llm.cache_key(prompt, api_id, params)}.json").exists()
        if dry_run or "FILL-ME" in api_id:
            rec["tokens_in_estimate"] = baseline.estimate_tokens(prompt)
            if not providers.has_key(spec["vendor"]) and not has_cache:
                rec["status"] = PENDING_CREDS
            elif "FILL-ME" in api_id:
                rec["status"] = PENDING_ID
            else:
                rec["status"] = DRY_RUN
            rec["failure_reason"] = rec["status"]
            return rec
        try:
            (text, usage), attempt = _call_with_retries(prompt, api_id, params)
            rec.update({"tokens_in": usage.tokens_in, "tokens_out": usage.tokens_out, "latency_ms": usage.latency_ms,
                        "cached": usage.cached, "raw_output": text, "retries": attempt})
            cost, est = _price(spec, usage.tokens_in, usage.tokens_out)
            rec["cost_usd"], rec["cost_estimated"] = cost, est
            parse = getattr(suite, "parse_direct", None) if official else None
            rec["parsed_output"] = parse(text) if callable(parse) else baseline.parse_answer(text)
            if rec["parsed_output"] is None:
                rec["failure_reason"] = "unparseable answer (scored as failure)"
        except llm.NotConfigured:
            rec["status"] = rec["failure_reason"] = PENDING_CREDS
            return rec
        except llm.CacheMiss:
            rec["status"] = rec["failure_reason"] = PENDING_REPLAY
            return rec
        except Exception as e:  # noqa: BLE001  provider errors after retries: kept as failed runs
            rec["status"], rec["failure_reason"] = "error", f"{type(e).__name__}: {e}"
            rec["latency_ms"] = int((time.perf_counter() - t0) * 1000)
    else:
        rec["status"], rec["failure_reason"] = "error", f"unknown model kind {kind!r}"
    if rec["status"] in ("ok", "error"):
        try:
            s = suite.score(item, rec["parsed_output"])  # errors score as failures
        except Exception as e:  # noqa: BLE001
            s = {"correct": False, "metrics": {}, "detail": f"scorer raised {type(e).__name__}: {e}"}
        rec["verdict"] = "pass" if s["correct"] else "fail"
        rec["metrics"] = s.get("metrics", {})
        rec["evaluator_detail"] = s.get("detail")
    return rec


def _budget_record(suite, item: dict, model_id: str, spec: dict, base: dict, cap: float) -> dict:
    rec = base_record(item, model_id, spec, base)
    rec.update({"status": BUDGET_EXHAUSTED, "failure_reason": f"{BUDGET_EXHAUSTED}: cap USD {cap:g} reached"})
    return rec


def main(argv=None) -> str:
    ap = argparse.ArgumentParser(description="Run a benchmark suite across models.")
    ap.add_argument("--suite")
    ap.add_argument("--models", help="comma-separated ids from bench/models.yaml, or 'all'")
    ap.add_argument("--split", default="dev", choices=["dev", "heldout"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--seed", type=int, default=0, help="harness seed (recorded; CIB items carry their own seeds)")
    ap.add_argument("--dry-run", action="store_true", help="no model calls; record what would run")
    ap.add_argument("--budget-usd", type=float, default=None,
                    help="per-model USD cap (default: models.yaml budget_usd; none if absent)")
    ap.add_argument("--out", default=None, help="runs directory (default results/runs; --smoke: var/smoke_runs)")
    ap.add_argument("--smoke", action="store_true", help="small deterministic smoke run into var/smoke_runs")
    a = ap.parse_args(argv)

    if a.smoke:
        out = a.out or str(SMOKE_DIR)
        last = ""
        for suite, models in SMOKE:
            last = main(["--suite", suite, "--models", models, "--limit", str(a.limit or 3), "--dry-run",
                         "--out", out])
        return last
    if not a.suite or not a.models:
        ap.error("--suite and --models are required (or use --smoke)")

    load_suites()
    providers.register_all()
    if a.suite not in registry.SUITES:
        ap.error(f"unknown suite {a.suite!r}; registered: {sorted(registry.SUITES)}")
    suite = registry.SUITES[a.suite]
    models = load_models()
    ids = list(models) if a.models == "all" else [m.strip() for m in a.models.split(",") if m.strip()]
    unknown = [m for m in ids if m not in models]
    if unknown:
        ap.error(f"unknown models {unknown}; known: {sorted(models)}")
    for spec in models.values():
        if spec.get("api_model_id") and spec.get("price_in") is not None:
            providers.PRICES[spec["api_model_id"]] = (spec["price_in"], spec["price_out"])

    items = suite.items(a.split, a.limit)
    if not items and str(getattr(suite, "status", "")).startswith("pending"):
        items = [{"item_id": f"{suite.name}-{a.split}-pending", "split": a.split, "seed": None,
                  "source_instance": f"{suite.name}-pending"}]
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    tag = "dry" if a.dry_run else "run"
    run_id = f"{stamp}-{a.suite}-{a.split}-{tag}-{hashlib.sha1(','.join(ids).encode()).hexdigest()[:6]}"
    out_dir = Path(a.out or RUNS_DIR) / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    commit = git_commit()
    dataset_version = suite.dataset_version(a.split) if hasattr(suite, "dataset_version") else "n/a"
    base = {"run_id": run_id, "suite": a.suite, "dataset_version": dataset_version, "git_commit": commit,
            "harness_version": HARNESS_VERSION, "harness_seed": a.seed, "dry_run": a.dry_run}
    caps = {m: (a.budget_usd if a.budget_usd is not None else models[m].get("budget_usd")) for m in ids}
    manifest = {**base, "models": {m: {k: v for k, v in models[m].items() if not k.startswith("_")} for m in ids},
                "split": a.split, "limit": a.limit, "n_items": len(items), "started_utc": stamp,
                "max_retries": MAX_RETRIES, "timeout_s": providers.TIMEOUT_S, "budget_usd": caps}
    counts: dict[str, dict[str, int]] = {}
    spent: dict[str, float] = {}
    with (out_dir / "records.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for m in ids:
            for it in items:
                cap = caps[m]
                if cap is not None and spent.get(m, 0.0) >= cap:
                    rec = _budget_record(suite, it, m, models[m], base, cap)
                else:
                    rec = run_one(suite, it, m, models[m], a.dry_run, base)
                    if rec.get("cost_usd"):
                        spent[m] = spent.get(m, 0.0) + float(rec["cost_usd"])
                f.write(json.dumps(rec, default=str) + "\n")
                c = counts.setdefault(m, {})
                key = rec["verdict"] or rec["status"]
                c[key] = c.get(key, 0) + 1
    manifest["finished_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    manifest["outcome_counts"] = counts
    manifest["spent_usd_estimated"] = spent
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str), encoding="utf-8",
                                           newline="\n")
    print(f"run {run_id} -> {out_dir}")
    for m, c in counts.items():
        print(f"  {m:28s} {c}")
    return run_id


if __name__ == "__main__":
    main(sys.argv[1:])
