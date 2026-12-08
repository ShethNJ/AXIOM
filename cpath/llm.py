"""The single model entry point for typed requests and historical cached callers."""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Callable

from cpath.schemas import ModelUsage
from cpath.v6 import models
from cpath.v6.interfaces import ModelReply, ModelRequest

CACHE_DIR = Path(__file__).resolve().parent.parent / "cache" / "llm"
LEDGER_DIR = CACHE_DIR.parents[1] / "var" / "llm_ledger"

model_context = models.model_context
register_transport = models.register_provider


class NotConfigured(RuntimeError):
    pass


class CacheMiss(RuntimeError):
    pass


# provider(prompt, model, params) -> (text, tokens_in, tokens_out, cost_usd)
_PROVIDERS: dict[str, Callable[[str, str, dict], tuple[str, int, int, float]]] = {}


def register_provider(vendor: str, fn: Callable[[str, str, dict], tuple[str, int, int, float]]) -> None:
    _PROVIDERS[vendor] = fn


def _vendor(model: str) -> str:
    if model.startswith("claude"):
        return "anthropic"
    if model.startswith("gemini"):
        return "google"
    return "openai"


def cache_key(prompt: str, model: str, params: dict) -> str:
    blob = json.dumps({"prompt": prompt, "model": model, "params": params}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def request(req: ModelRequest) -> ModelReply:
    return models.safe_request(req, CACHE_DIR, LEDGER_DIR)


def request_evaluation(req: ModelRequest) -> ModelReply:
    """Explicit benchmark entry point for the opt-in subscription CLI providers."""
    return models.safe_request(req, CACHE_DIR, LEDGER_DIR, evaluation=True)


def stats() -> dict:
    return models.stats(LEDGER_DIR)


def call(prompt: str, model: str, **params) -> tuple[str, ModelUsage]:
    key = cache_key(prompt, model, params)
    path = CACHE_DIR / f"{key}.json"
    if path.exists():
        rec = json.loads(path.read_text(encoding="utf-8"))
        return rec["text"], ModelUsage(model=model, tokens_in=rec["tokens_in"], tokens_out=rec["tokens_out"],
                                       cost_usd=rec["cost_usd"], latency_ms=rec["latency_ms"], cached=True)
    if os.environ.get("REPLAY") == "1":
        raise CacheMiss(f"REPLAY=1 and no cached reply for {model} key {key}")
    execution = models._execution.get()
    if execution.offline:
        raise NotConfigured("deterministic specialist: model transport disabled")
    vendor = _vendor(model)
    adapter = _PROVIDERS.get(vendor)
    # Keep the old injected callback shape for offline fixtures. Known benchmark API adapters and
    # credentialed vendors enter the same budgeted transport path as v6 requests.
    if (adapter is not None and getattr(adapter, "__module__", "") != "bench.providers"
            and not any(os.environ.get(key) for key in models.KEY_ENV[vendor])):
        start = time.perf_counter()
        text, tin, tout, cost = adapter(prompt, model, params)
        usage = ModelUsage(model=model, tokens_in=tin, tokens_out=tout, cost_usd=cost,
                           latency_ms=int((time.perf_counter() - start) * 1000))
        models.write_cache(path, {**usage.model_dump(), "text": text})
        return text, usage
    prefix = model.partition(":")[0]
    if (not any(os.environ.get(key) for key in models.KEY_ENV[vendor]) and vendor not in models._PROVIDERS
            and prefix not in {"local", "scripted", *models._PROVIDERS} and model != "scripted"):
        raise NotConfigured(f"no provider configured for {vendor}")
    req = ModelRequest(purpose="legacy", prompt=prompt, model=model,
                       json_schema=params.get("response_schema") or params.get("json_schema"),
                       max_tokens=params.get("max_tokens", 16000), temperature=params.get("temperature"),
                       timeout_s=params.get("timeout_s", 120.0),
                       budget_usd=params.get("budget_usd", execution.budget_usd or 0.0))
    options = {k: params[k] for k in ("effort", "thinking_budget") if params.get(k) is not None}
    reply = models.safe_request(req, CACHE_DIR, LEDGER_DIR, provider_options=options)
    if not reply.ok:
        raise NotConfigured(reply.error)
    if reply.mode != "scripted":
        models.write_cache(path, {**reply.usage.model_dump(), "text": reply.text})
    return reply.text, reply.usage
