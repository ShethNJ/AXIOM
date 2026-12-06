"""One harness for every model and suite.

  python -m bench.run --suite cib-c1 --models criticalpath-v5,oracle,claude-opus-5-5 [--split dev] [--limit N]
                      [--seed 0] [--dry-run] [--out results/runs]

Writes results/runs/<run_id>/records.jsonl (one record per model x item, failures kept) and manifest.json.
A model with no credentials is recorded as status "pending: no credentials" (never as a score).
Suites come from cpath.registry.SUITES; bench.construction.suite registers cib-c1 / cib-c3.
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

from cpath import llm, registry
from bench import baseline, providers, sandbox_agent

ROOT = Path(__file__).resolve().parent.parent
MODELS_FILE = Path(__file__).resolve().parent / "models.yaml"
RUNS_DIR = ROOT / "results" / "runs"
HARNESS_VERSION = "harness-v1"
MAX_RETRIES = 2  # transient provider errors (429/5xx/network) only; preregistered
BACKOFF_S = (5, 20)

PENDING_CREDS = "pending: no credentials"
PENDING_ID = "pending: model id not set"
PENDING_REPLAY = "pending: replay cache miss"
REFUSED_SANDBOX = "refused: no isolation available"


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
    registry.load_plugins()
    import bench.construction.suite  # noqa: F401  (registers cib-c1, cib-c3)


def _price(spec: dict, tin: int, tout: int) -> tuple[float | None, bool]:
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


def run_one(suite, item: dict, model_id: str, spec: dict, dry_run: bool, base: dict) -> dict:
    rec = dict(base)
    rec.update({"model_id": model_id, "kind": spec["kind"], "api_model_id": spec.get("api_model_id"),
                "reasoning": spec.get("reasoning"), "item_id": item["item_id"], "split": item["split"],
                "seed": item["seed"], "source_instance": item.get("source_instance", item["item_id"]),
                "tokens_in": 0, "tokens_out": 0, "cost_usd": None, "cost_estimated": False, "latency_ms": None,
                "cached": False, "status": "ok", "raw_output": None, "parsed_output": None, "verdict": None,
                "metrics": {}, "failure_reason": None})
    kind = spec["kind"]
    t0 = time.perf_counter()
    if kind in ("engine", "oracle"):
        rec["prompt_version"] = "structured-input" if kind == "engine" else "hidden-answer"
        rec["tool_config"] = {"input": "project.json (structured)"} if kind == "engine" else {"input": "answers/"}
        try:
            rec["cost_usd"] = 0.0  # no model call
            out = suite.run_engine(item) if kind == "engine" else suite.oracle_output(item)
            rec["raw_output"] = json.dumps(out)
            rec["parsed_output"] = {k: v for k, v in out.items() if not k.startswith("_")}
            if out.get("_engine_checks_passed") is False:
                rec["failure_reason"] = "engine certificate check failed"
        except Exception as e:  # noqa: BLE001  failed runs are kept
            rec["status"], rec["failure_reason"] = "error", f"{type(e).__name__}: {e}"
        rec["latency_ms"] = int((time.perf_counter() - t0) * 1000)
    elif kind == "sandbox":
        rec["prompt_version"] = "sandbox-v0 (design only)"
        rec["tool_config"] = {"tools": ["python (isolated container)"], "max_steps": spec.get("max_steps", 15)}
        try:
            sandbox_agent.run_item(item)
        except sandbox_agent.SandboxUnavailable as e:
            rec["status"], rec["failure_reason"] = REFUSED_SANDBOX, str(e)
    elif kind == "direct":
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
                rec["status"] = "dry-run"
            rec["failure_reason"] = rec["status"]
            return rec
        try:
            (text, usage), attempt = _call_with_retries(prompt, api_id, params)
            rec.update({"tokens_in": usage.tokens_in, "tokens_out": usage.tokens_out, "latency_ms": usage.latency_ms,
                        "cached": usage.cached, "raw_output": text, "retries": attempt})
            cost, est = _price(spec, usage.tokens_in, usage.tokens_out)
            rec["cost_usd"], rec["cost_estimated"] = cost, est
            rec["parsed_output"] = baseline.parse_answer(text)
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
    if rec["status"] in ("ok", "error") and not rec["status"].startswith("pending"):
        s = suite.score(item, rec["parsed_output"])  # errors score as failures
        rec["verdict"] = "pass" if s["correct"] else "fail"
        rec["metrics"] = s["metrics"]
        rec["evaluator_detail"] = s["detail"]
    return rec


def main(argv=None) -> str:
    ap = argparse.ArgumentParser(description="Run a benchmark suite across models.")
    ap.add_argument("--suite", required=True)
    ap.add_argument("--models", required=True, help="comma-separated ids from bench/models.yaml, or 'all'")
    ap.add_argument("--split", default="dev", choices=["dev", "heldout"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--seed", type=int, default=0, help="harness seed (recorded; CIB items carry their own seeds)")
    ap.add_argument("--dry-run", action="store_true", help="no model calls; record what would run")
    ap.add_argument("--out", default=str(RUNS_DIR))
    a = ap.parse_args(argv)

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
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    tag = "dry" if a.dry_run else "run"
    run_id = f"{stamp}-{a.suite}-{a.split}-{tag}-{hashlib.sha1(','.join(ids).encode()).hexdigest()[:6]}"
    out_dir = Path(a.out) / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    commit = git_commit()
    dataset_version = suite.dataset_version(a.split) if hasattr(suite, "dataset_version") else "n/a"
    base = {"run_id": run_id, "suite": a.suite, "dataset_version": dataset_version, "git_commit": commit,
            "harness_version": HARNESS_VERSION, "harness_seed": a.seed, "dry_run": a.dry_run}
    manifest = {**base, "models": {m: {k: v for k, v in models[m].items() if not k.startswith("_")} for m in ids},
                "split": a.split, "limit": a.limit, "n_items": len(items), "started_utc": stamp,
                "max_retries": MAX_RETRIES, "timeout_s": providers.TIMEOUT_S}
    counts: dict[str, dict[str, int]] = {}
    with (out_dir / "records.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for m in ids:
            for it in items:
                rec = run_one(suite, it, m, models[m], a.dry_run, base)
                f.write(json.dumps(rec, default=str) + "\n")
                c = counts.setdefault(m, {})
                key = rec["verdict"] or rec["status"]
                c[key] = c.get(key, 0) + 1
    manifest["finished_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    manifest["outcome_counts"] = counts
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str), encoding="utf-8",
                                           newline="\n")
    print(f"run {run_id} -> {out_dir}")
    for m, c in counts.items():
        print(f"  {m:28s} {c}")
    return run_id


if __name__ == "__main__":
    main(sys.argv[1:])
