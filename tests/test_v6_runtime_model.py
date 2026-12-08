"""Runtime model wiring (Claude Opus 5.5, medium effort; Anthropic or Cline) with a mocked transport: request
shape, effort handling, served-model recording, provider-reported cost, budgets and refusal without keys. No
network call is made; fake keys are never echoed."""
from __future__ import annotations

from threading import Event

import pytest

from cpath import llm
from cpath.v6 import models, runtime_model
from cpath.v6.interfaces import ModelRequest
from cpath.v6.providers import ProviderError, http

FAKE = "sk-fake-test-key-000"


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(llm, "LEDGER_DIR", tmp_path / "ledger")
    monkeypatch.setattr(models, "_PROVIDERS", {})
    for k in (*[k for keys in http.KEY_ENV.values() for k in keys], "REPLAY", "CPATH_RUNTIME_PROVIDER",
              "CPATH_RUNTIME_MODEL", "CPATH_RUNTIME_EFFORT", "CPATH_CLINE_EFFORT_PARAM", "CPATH_CLINE_BASE_URL",
              "ANTHROPIC_BASE_URL", "CPATH_LLM_PROCESS_BUDGET_USD", "CPATH_MISSION_MODEL_BUDGET_USD"):
        monkeypatch.delenv(k, raising=False)


def _anthropic_events(model="claude-opus-5-5-20261120"):
    yield from ([
        {"type": "message_start", "message": {"model": model, "content": [], "usage": {"input_tokens": 12}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "{\"ok\": true}"}},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 5}},
        {"type": "message_stop"}])


def test_resolution_defaults_and_no_key_fallback(monkeypatch):
    a = runtime_model.availability()
    assert a["runtime_model"] == "cline:deepseek/deepseek-v4.1-flash" and a["requested_effort"] == "medium"
    assert a["mode"] == "deterministic" and "no API key" in a["reason"] and runtime_model.mission_model() == ""
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE)
    assert runtime_model.resolve()["vendor"] == ""  # the default is a Cline route: an Anthropic key alone is not used
    monkeypatch.setenv("CPATH_RUNTIME_MODEL", "claude-opus-5-5")  # the higher-capability option
    r = runtime_model.resolve()
    assert r["vendor"] == "anthropic" and r["route"] == "claude-opus-5-5" and r["effort_supported"]
    monkeypatch.setenv("CPATH_RUNTIME_PROVIDER", "cline")
    assert runtime_model.resolve()["vendor"] == ""  # cline selected but no Cline key: never silently Anthropic
    monkeypatch.setenv("CLINE_API_KEY", FAKE)
    r = runtime_model.resolve()
    assert r["vendor"] == "cline" and r["route"] == "cline:anthropic/claude-opus-5.5" and r["effort_supported"] is False
    monkeypatch.setenv("CPATH_RUNTIME_PROVIDER", "offline")
    assert runtime_model.resolve()["route"] == ""
    monkeypatch.setenv("CPATH_RUNTIME_EFFORT", "bogus")
    assert runtime_model.config()["effort"] == "medium"
    assert FAKE not in repr(runtime_model.availability())


def test_anthropic_request_carries_medium_effort_and_records_served_model(monkeypatch):
    sent = {}

    def fake_events(url, headers, body, timeout, cancel):
        sent.update(url=url, headers=headers, body=body)
        return _anthropic_events()

    monkeypatch.setattr(http, "_events", fake_events)
    p = http.HTTPProvider("anthropic", FAKE, effort="medium")
    c = p.complete(ModelRequest(purpose="t", prompt="hi", model="claude-opus-5-5", max_tokens=64,
                                json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}},
                                             "additionalProperties": False}), Event())
    assert sent["url"] == "https://api.anthropic.com/v1/messages"
    assert sent["body"]["output_config"]["effort"] == "medium"
    assert sent["body"]["output_config"]["format"]["type"] == "json_schema"
    assert c.served_model == "claude-opus-5-5-20261120" and c.effort_applied is True and c.ok
    assert FAKE not in repr(p) and FAKE not in repr(c)


def test_cline_request_reports_effort_limitation_and_provider_cost(monkeypatch):
    sent = {}

    def fake_post(url, headers, body, timeout, cancel):
        sent.update(url=url, headers=headers, body=body)
        return {"model": "anthropic/claude-opus-5.5", "choices": [{"message": {"content": "{}"},
                                                                    "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3, "cost": 0.00052}}

    monkeypatch.setattr(http, "_post", fake_post)
    p = http.HTTPProvider("cline", FAKE, api="chat", effort="medium")
    c = p.complete(ModelRequest(purpose="t", prompt="hi", model="anthropic/claude-opus-5.5", max_tokens=32), Event())
    assert sent["url"] == "https://api.cline.bot/api/v1/chat/completions"
    assert sent["headers"]["Authorization"] == f"Bearer {FAKE}" and "reasoning" not in sent["body"]
    # non-streaming, standard OpenAI response shape (Cline's `stream` defaults to true)
    assert sent["body"]["stream"] is False and sent["headers"]["X-Response-Format"] == "openai"
    assert sent["body"]["max_tokens"] == 32
    assert c.effort_applied is False and c.served_model == "anthropic/claude-opus-5.5"
    assert c.reported_cost_usd == pytest.approx(0.00052)
    monkeypatch.setenv("CPATH_CLINE_EFFORT_PARAM", "reasoning")
    c = p.complete(ModelRequest(purpose="t", prompt="hi", model="anthropic/claude-opus-5.5", max_tokens=32), Event())
    assert sent["body"]["reasoning"] == {"effort": "medium"} and c.effort_applied is True


def test_cline_legacy_envelope_and_error_bodies(monkeypatch):
    p = http.HTTPProvider("cline", FAKE, api="chat")
    req = ModelRequest(purpose="t", prompt="hi", model="minimax/minimax-m2.5", max_tokens=32)
    reply = {"model": "minimax/minimax-m2.5", "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 5, "completion_tokens": 2, "cost": 0.00001}}
    monkeypatch.setattr(http, "_post", lambda *a: {"success": True, "data": reply})
    assert p.complete(req, Event()).served_model == "minimax/minimax-m2.5"
    monkeypatch.setattr(http, "_post", lambda *a: {"success": False, "data": {"error": "x"}})
    with pytest.raises(ProviderError):
        p.complete(req, Event())
    monkeypatch.setattr(http, "_post", lambda *a: {"error": "bad"})
    with pytest.raises(ProviderError):
        p.complete(req, Event())


def test_empty_content_500_is_not_retried(monkeypatch):
    import io
    from urllib.error import HTTPError

    def opener(*_a, **_k):
        class O:
            def open(self, req, timeout):
                raise HTTPError(req.full_url, 500, "x", {}, io.BytesIO(b'{"error":"empty response content",'
                                                                       b'"success":false}'))
        return O()

    monkeypatch.setattr(http, "build_opener", opener)
    with pytest.raises(ProviderError) as e:
        http._post("https://api.cline.bot/api/v1/chat/completions", {}, {}, 5, Event())
    assert not e.value.retryable and e.value.may_charge and "empty content" in str(e.value)


def test_minimax_route_is_opt_in_with_reasoning_headroom_and_timeout_floor(monkeypatch):
    monkeypatch.setenv("CLINE_API_KEY", FAKE)
    monkeypatch.setenv("CPATH_LLM_PROCESS_BUDGET_USD", "1.00")
    monkeypatch.setenv("CPATH_RUNTIME_PROVIDER", "cline")
    # the default runtime route is DeepSeek V4.1 Flash via Cline; MiniMax is opt-in
    assert runtime_model.mission_model() == runtime_model.DEFAULT_MODEL == "cline:deepseek/deepseek-v4.1-flash"
    monkeypatch.setenv("CPATH_RUNTIME_MODEL", "cline:minimax/minimax-m2.5")
    route = runtime_model.mission_model()
    assert route == "cline:minimax/minimax-m2.5"
    cfg = models._config()
    assert all(route not in names for names in cfg["tiers"].values())  # not in any production tier
    sent = {}

    def fake_post(url, headers, body, timeout, cancel):
        sent.update(body=body, timeout=timeout)
        return {"model": "minimax/minimax-m2.5", "choices": [{"message": {"content": "{\"a\": 1}"},
                                                               "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3000,
                          "completion_tokens_details": {"reasoning_tokens": 2990}, "cost": 0.0036}}

    monkeypatch.setattr(http, "_post", fake_post)
    r = runtime_model.request(ModelRequest(purpose="interpret_objective", prompt="hi", model=route, max_tokens=2048,
                                           budget_usd=0.10, timeout_s=120))
    headroom = cfg["models"][route]["reasoning_headroom_tokens"]
    assert r.ok, r.error
    assert sent["body"]["max_tokens"] == 2048 + headroom and sent["body"]["stream"] is False
    assert sent["timeout"] >= 200  # the route's timeout floor, not the caller's 120 s
    assert r.served_model == "minimax/minimax-m2.5" and r.usage.tokens_out == 3000


@pytest.mark.parametrize("url", ["http://api.cline.bot/api/v1", "https://user:pw@api.cline.bot/api/v1",
                                 "https://api.cline.bot/api/v1?x=1"])
def test_endpoint_overrides_must_be_plain_https(monkeypatch, url):
    monkeypatch.setenv("CPATH_CLINE_BASE_URL", url)
    with pytest.raises(ProviderError):
        http._https_base("CPATH_CLINE_BASE_URL", http.CLINE_URL)


def test_router_refuses_without_budget_and_records_served_model_with_budget(monkeypatch):
    monkeypatch.setenv("CLINE_API_KEY", FAKE)
    monkeypatch.setenv("CPATH_RUNTIME_PROVIDER", "cline")
    monkeypatch.setenv("CPATH_RUNTIME_MODEL", "claude-opus-5-5")  # Opus 5.5 through Cline
    calls = []

    def fake_post(url, headers, body, timeout, cancel):
        calls.append(body)
        return {"model": "anthropic/claude-opus-5.5", "choices": [{"message": {"content": "{\"a\": 1}"},
                                                                    "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3, "cost": 0.0003}}

    monkeypatch.setattr(http, "_post", fake_post)
    route = runtime_model.mission_model()
    # the router reserves the worst case before sending (max billable input 60k tokens at list price, ~0.24 USD)
    small = ModelRequest(purpose="interpret_objective", prompt="hello", model=route, max_tokens=32, budget_usd=0.05)
    monkeypatch.setenv("CPATH_LLM_PROCESS_BUDGET_USD", "1.00")
    r = runtime_model.request(small)
    assert not r.ok and not calls and "budget" in r.error
    req = small.model_copy(update={"budget_usd": 0.50})
    monkeypatch.setenv("CPATH_LLM_PROCESS_BUDGET_USD", "0")
    r = runtime_model.request(req)
    assert not r.ok and not calls  # no global (process) budget configured: refused before sending
    monkeypatch.setenv("CPATH_LLM_PROCESS_BUDGET_USD", "1.00")
    r = runtime_model.request(req)
    assert r.ok and r.mode == "live" and len(calls) == 1, r.error
    assert r.provider == "cline" and r.served_model == "anthropic/claude-opus-5.5"
    assert r.effort == "medium" and r.effort_applied is False
    assert r.usage.cost_usd is not None and r.usage.cost_usd <= 0.50
