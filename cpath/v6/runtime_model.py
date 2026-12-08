"""Axiom's runtime language model: configuration, availability and the mission requester.

The product's default runtime model is **DeepSeek V4.1 Flash through the Cline API**
(`cline:deepseek/deepseek-v4.1-flash`). Two other routes are configured and selectable:
**MiniMax M2.5 through Cline** (`cline:minimax/minimax-m2.5`, the route of the first live integration test) and
**Claude Opus 5.5 at medium effort** (`claude-opus-5-5`, Anthropic first, else Cline), the higher-capability option.
The runtime model is configured independently from any development model, entirely server-side through environment
variables (never sent to the frontend):

| Variable | Default | Meaning |
| --- | --- | --- |
| `CPATH_RUNTIME_MODEL` | `cline:deepseek/deepseek-v4.1-flash` | a key of `bench/models.yaml` router.models (`cline:...` routes use Cline only) |
| `CPATH_RUNTIME_PROVIDER` | `auto` | `auto` (first provider with a key), `anthropic`, `cline`, or `offline` |
| `CPATH_RUNTIME_EFFORT` | `medium` | reasoning effort sent where the provider interface supports it |
| `CPATH_MISSION_MODEL_BUDGET_USD` | `0` | default per-mission inference budget when a request does not give one |
| `CPATH_LLM_PROCESS_BUDGET_USD` | `0` | global (process-wide) inference cap enforced by the router |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL` | – | Anthropic API key and optional https endpoint override |
| `CLINE_API_KEY`, `CPATH_CLINE_BASE_URL` | – | Cline API key (OpenAI-compatible gateway) and optional endpoint override |
| `REPLAY=1` | – | serve recorded replies only (no network) |

A live call needs a key **and** positive per-call, per-mission and global budgets; otherwise the router refuses
before sending and the conductor falls back to the deterministic rules path (the trace says so). Nothing here
reads or returns a key's value: availability reports only whether one is set.
"""
from __future__ import annotations

import os
from typing import Optional

from cpath.v6.interfaces import ModelReply, ModelRequest

DEFAULT_MODEL = "cline:deepseek/deepseek-v4.1-flash"
OPUS_MODEL = "claude-opus-5-5"
MINIMAX_MODEL = "cline:minimax/minimax-m2.5"
DEFAULT_EFFORT = "medium"
CLINE_MODEL = "cline:anthropic/claude-opus-5.5"  # Opus 5.5 through Cline when only a Cline key exists
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def _env_float(name: str, default: float = 0.0) -> float:
    try:
        v = float(os.environ.get(name, default))
    except ValueError:
        return default
    return v if v >= 0 and v == v and v != float("inf") else default


def config() -> dict:
    provider = os.environ.get("CPATH_RUNTIME_PROVIDER", "auto").strip().lower() or "auto"
    effort = os.environ.get("CPATH_RUNTIME_EFFORT", DEFAULT_EFFORT).strip().lower()
    if effort not in EFFORTS:
        effort = DEFAULT_EFFORT
    model = os.environ.get("CPATH_RUNTIME_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    return {"model": model, "provider": provider, "effort": effort,
            "default_mission_budget_usd": _env_float("CPATH_MISSION_MODEL_BUDGET_USD"),
            "global_budget_usd": _env_float("CPATH_LLM_PROCESS_BUDGET_USD")}


def _has_key(vendor: str) -> bool:
    from cpath.v6.providers.http import KEY_ENV

    return any(os.environ.get(k) for k in KEY_ENV.get(vendor, ()))


def resolve() -> dict:
    """-> {"route": model name for the router or "", "vendor", "effort_supported", "reason"}."""
    c = config()
    if os.environ.get("REPLAY") == "1":
        return {"route": c["model"], "vendor": "replay", "effort_supported": None,
                "reason": "REPLAY=1: recorded replies only"}
    if c["provider"] == "offline":
        return {"route": "", "vendor": "", "effort_supported": None, "reason": "runtime model disabled (offline)"}
    candidates = []
    via_cline = c["model"].startswith("cline:")
    if c["provider"] in ("auto", "anthropic") and not via_cline:
        candidates.append(("anthropic", c["model"], True))
    if c["provider"] in ("auto", "cline"):
        cline_model = c["model"] if via_cline else (CLINE_MODEL if c["model"] == OPUS_MODEL
                                                    else f"cline:anthropic/{c['model']}")
        candidates.append(("cline", cline_model, os.environ.get("CPATH_CLINE_EFFORT_PARAM") == "reasoning"))
    for vendor, route, effort_ok in candidates:
        if _has_key(vendor):
            return {"route": route, "vendor": vendor, "effort_supported": effort_ok,
                    "reason": "" if effort_ok else
                    "Cline's documented Chat Completions API has no reasoning-effort field: the provider default "
                    "effort applies (reported as effort_applied=false)"}
    wanted = "/".join(v for v, _, _ in candidates) or c["provider"]
    return {"route": "", "vendor": "", "effort_supported": None,
            "reason": f"no API key configured for {wanted}: deterministic execution"}


def availability() -> dict:
    """Safe to show in the UI: what would serve a model call now, and why not if nothing would."""
    c, r = config(), resolve()
    return {"runtime_model": c["model"], "requested_effort": c["effort"], "provider_setting": c["provider"],
            "selected_provider": r["vendor"] or None, "route": r["route"] or None,
            "effort_supported": r["effort_supported"], "keys_present": {v: _has_key(v) for v in ("anthropic", "cline")},
            "default_mission_budget_usd": c["default_mission_budget_usd"],
            "global_budget_usd": c["global_budget_usd"],
            "live_possible": bool(r["route"]) and r["vendor"] not in ("replay",) and c["global_budget_usd"] > 0,
            "mode": "replay" if r["vendor"] == "replay" else ("live" if r["route"] and c["global_budget_usd"] > 0
                                                              else "deterministic"),
            "reason": r["reason"] if not (r["route"] and c["global_budget_usd"] > 0) or r["reason"] else "",
            "notes": ["Budgets: a live call needs positive per-call, per-mission and global (process) budgets.",
                      "The served model id is recorded from the provider reply; an accepted request name alone does "
                      "not establish which model served it."]}


def mission_model() -> str:
    """The router model name a mission should use by default ("" = deterministic rules only)."""
    return resolve()["route"]


def default_budget() -> float:
    return config()["default_mission_budget_usd"]


def request(req: ModelRequest) -> ModelReply:
    """Mission requester: routes through the accounted router with the configured effort."""
    from cpath import llm
    from cpath.v6 import models

    c = config()
    opts: Optional[dict] = {"effort": c["effort"]}
    return models.safe_request(req, llm.CACHE_DIR, llm.LEDGER_DIR, provider_options=opts)
