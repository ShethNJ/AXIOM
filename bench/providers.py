"""Model providers for the benchmark harness, registered through cpath.llm.register_provider.

Keys are read from the environment ONLY (ANTHROPIC_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY / GOOGLE_API_KEY) at
call time. They are never printed, logged, cached or written to results. A missing key raises
cpath.llm.NotConfigured, which bench/run.py records as status "pending: no credentials".

Raw HTTPS (urllib) is used because no vendor SDK is installed in the project venv; request shapes follow each
vendor's public REST API. Cost is ESTIMATED from bench/models.yaml prices (vendors do not return a price).
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable

from cpath import llm
from cpath.llm import NotConfigured

KEY_ENV = {"anthropic": ["ANTHROPIC_API_KEY"], "openai": ["OPENAI_API_KEY"], "google": ["GEMINI_API_KEY", "GOOGLE_API_KEY"]}
TIMEOUT_S = 180

# price table (USD per 1M tokens), filled by bench/run.py from models.yaml: api_model_id -> (in, out)
PRICES: dict[str, tuple[float, float]] = {}


class ProviderError(RuntimeError):
    """A provider call failed (HTTP error, malformed reply). `retryable` marks 429/5xx/timeouts."""

    def __init__(self, msg: str, retryable: bool = False):
        super().__init__(msg)
        self.retryable = retryable


def has_key(vendor: str) -> bool:
    return any(os.environ.get(k) for k in KEY_ENV.get(vendor, []))


def _key(vendor: str) -> str:
    for k in KEY_ENV[vendor]:
        if os.environ.get(k):
            return os.environ[k]
    raise NotConfigured(f"no credentials for {vendor}: set {' or '.join(KEY_ENV[vendor])}")


def estimate_cost(model: str, tin: int, tout: int) -> float:
    pin, pout = PRICES.get(model, (float("nan"), float("nan")))
    return tin / 1e6 * pin + tout / 1e6 * pout


def _post(url: str, headers: dict, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:  # the error body never contains our key; status code only
        raise ProviderError(f"HTTP {e.code} from {url.split('?')[0]}", retryable=e.code == 429 or e.code >= 500)
    except (urllib.error.URLError, TimeoutError) as e:
        raise ProviderError(f"network error: {type(e).__name__}", retryable=True)


def anthropic_provider(prompt: str, model: str, params: dict) -> tuple[str, int, int, float]:
    key = _key("anthropic")
    body = {"model": model, "max_tokens": int(params.get("max_tokens", 16000)),
            "messages": [{"role": "user", "content": prompt}]}
    if params.get("effort"):
        body["output_config"] = {"effort": params["effort"]}
    r = _post("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}, body)
    text = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")
    u = r.get("usage", {})
    tin, tout = int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0))
    return text, tin, tout, estimate_cost(model, tin, tout)


def openai_provider(prompt: str, model: str, params: dict) -> tuple[str, int, int, float]:
    key = _key("openai")
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_completion_tokens": int(params.get("max_tokens", 16000))}
    if params.get("effort"):
        body["reasoning_effort"] = params["effort"]
    r = _post("https://api.openai.com/v1/chat/completions", {"authorization": f"Bearer {key}"}, body)
    text = (r.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    u = r.get("usage", {})
    tin, tout = int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0))
    return text, tin, tout, estimate_cost(model, tin, tout)


def google_provider(prompt: str, model: str, params: dict) -> tuple[str, int, int, float]:
    key = _key("google")
    body: dict = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                  "generationConfig": {"maxOutputTokens": int(params.get("max_tokens", 16000))}}
    if params.get("thinking_budget") is not None:
        body["generationConfig"]["thinkingConfig"] = {"thinkingBudget": int(params["thinking_budget"])}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    r = _post(url, {"x-goog-api-key": key}, body)
    parts = ((r.get("candidates") or [{}])[0].get("content") or {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    u = r.get("usageMetadata", {})
    tin = int(u.get("promptTokenCount", 0))
    tout = int(u.get("candidatesTokenCount", 0)) + int(u.get("thoughtsTokenCount", 0))
    return text, tin, tout, estimate_cost(model, tin, tout)


PROVIDERS: dict[str, Callable] = {"anthropic": anthropic_provider, "openai": openai_provider,
                                  "google": google_provider}


def register_all() -> None:
    """Register every provider with the single model door. Safe without keys (calls then raise NotConfigured)."""
    for vendor, fn in PROVIDERS.items():
        llm.register_provider(vendor, fn)
