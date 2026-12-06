"""The ONLY door to any language model. Caches every reply (for offline replay) and logs cost and latency.

REPLAY=1  -> serve from cache/llm only; a cache miss is an error (the demo never calls the network).
Providers are added in _PROVIDERS. Tonight no provider is wired: live calls raise NotConfigured,
so nothing in the build silently depends on a model.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Callable

from cpath.schemas import ModelUsage

CACHE_DIR = Path(__file__).resolve().parent.parent / "cache" / "llm"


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


def call(prompt: str, model: str, **params) -> tuple[str, ModelUsage]:
    key = cache_key(prompt, model, params)
    path = CACHE_DIR / f"{key}.json"
    if path.exists():
        rec = json.loads(path.read_text(encoding="utf-8"))
        return rec["text"], ModelUsage(model=model, tokens_in=rec["tokens_in"], tokens_out=rec["tokens_out"],
                                       cost_usd=rec["cost_usd"], latency_ms=rec["latency_ms"], cached=True)
    if os.environ.get("REPLAY") == "1":
        raise CacheMiss(f"REPLAY=1 and no cached reply for {model} key {key}")
    vendor = _vendor(model)
    if vendor not in _PROVIDERS:
        raise NotConfigured(f"no provider registered for {vendor}; set one up in cpath/llm.py")
    t0 = time.perf_counter()
    text, tin, tout, cost = _PROVIDERS[vendor](prompt, model, params)
    ms = int((time.perf_counter() - t0) * 1000)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"model": model, "params": params, "prompt": prompt, "text": text,
                                "tokens_in": tin, "tokens_out": tout, "cost_usd": cost, "latency_ms": ms},
                               indent=2), encoding="utf-8")
    return text, ModelUsage(model=model, tokens_in=tin, tokens_out=tout, cost_usd=cost, latency_ms=ms)
