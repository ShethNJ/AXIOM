import json
from threading import Event

import pytest

from cpath import llm
from cpath.v6 import models
from cpath.v6.interfaces import ModelRequest
from cpath.v6.providers import Completion, ProviderError, ScriptedProvider
from cpath.v6.providers import accounting, http
from cpath.v6.providers.structured import _check_fallback, _matches


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(llm, "LEDGER_DIR", tmp_path / "ledger")
    monkeypatch.setattr(models, "_PROVIDERS", {})
    for key in (*[k for keys in http.KEY_ENV.values() for k in keys], "CPATH_LOCAL_OPENAI_URL", "REPLAY",
                "CPATH_ALLOW_CLI_PROVIDERS", "CPATH_ALLOW_SCRIPTED_PROVIDER", "CPATH_LLM_PROCESS_BUDGET_USD",
                "CPATH_LLM_CONFIG"):
        monkeypatch.delenv(key, raising=False)


class RecordingScript(ScriptedProvider):
    def __init__(self, outcomes):
        super().__init__(outcomes)
        self.calls = []

    def complete(self, req, cancel):
        self.calls.append(req)
        return super().complete(req, cancel)


def config(monkeypatch, tmp_path, **sections):
    path = tmp_path / "router.json"
    path.write_text(json.dumps(sections), encoding="utf-8")
    monkeypatch.setenv("CPATH_LLM_CONFIG", str(path))


def test_routes_by_purpose_and_never_substitutes_explicit_model(monkeypatch, tmp_path):
    config(monkeypatch, tmp_path, tiers={"cheap": ["scripted:small"], "frontier": ["scripted:large"]})
    provider = RecordingScript([Completion("first", 2, 1), Completion("second")])
    llm.register_transport("scripted", provider)
    for purpose, text, model in (("extract_claims", "first", "small"), ("plan", "second", "large")):
        reply = llm.request(ModelRequest(purpose=purpose, prompt="synthetic"))
        assert (reply.ok, reply.mode, reply.text, reply.usage.model) == (True, "scripted", text, model)
    reply = llm.request(ModelRequest(purpose="plan", model="gemini-explicit", prompt="synthetic"))
    assert not reply.ok and reply.usage.model == "gemini-explicit"
    assert "not configured" in reply.error and len(provider.calls) == 2
    assert llm.stats()["modes"]["scripted"] == 2
    assert not list(llm.CACHE_DIR.glob("*.json"))


SCHEMA = {"type": "object", "required": ["count"], "properties": {"count": {"type": "integer"}},
          "additionalProperties": False}


@pytest.mark.parametrize("corrected,ok", [('{"count":2}', True), ('{"count":false}', False)])
def test_structured_repair_and_fail_closed(corrected, ok):
    script = RecordingScript([Completion('{"count":"two"}', 4, 3), Completion(corrected, 7, 3)])
    llm.register_transport("scripted", script)
    reply = llm.request(ModelRequest(purpose="test", prompt="synthetic", model="scripted", json_schema=SCHEMA))
    assert reply.ok is ok and reply.parsed == ({"count": 2} if ok else None)
    assert reply.mode == "scripted" and reply.usage.tokens_in == 11
    assert len(script.calls) == 2 and "failed validation" in script.calls[1].prompt
    assert '"two"' not in script.calls[1].prompt
    if not ok:
        assert reply.text == "" and "reply rejected" in reply.error


@pytest.mark.parametrize("raw", ['{"count":2,"count":4}', '{"count":NaN}', '[2]'])
def test_structured_rejects_ambiguous_or_non_object_json(raw):
    llm.register_transport("scripted", ScriptedProvider([Completion(raw), Completion(raw)]))
    reply = llm.request(ModelRequest(purpose="test", prompt="synthetic", model="scripted", json_schema=SCHEMA))
    assert not reply.ok and reply.parsed is None


def test_spend_cap_refuses_before_transport(monkeypatch, tmp_path):
    class ForbiddenTransport:
        def complete(self, req, cancel):
            pytest.fail("spend-cap refusal must precede send")

    config(monkeypatch, tmp_path, models={"synthetic": {
        "vendor": "test-metered", "price_in": 1, "price_out": 2, "max_input_tokens": 1000}})
    llm.register_transport("test-metered", ForbiddenTransport())
    req = ModelRequest(purpose="test", model="synthetic", prompt="fixture", max_tokens=500, budget_usd=.0019)
    assert "positive budgets" in llm.request(req).error
    monkeypatch.setenv("CPATH_LLM_PROCESS_BUDGET_USD", ".01")
    assert "call budget exceeded" in llm.request(req).error
    req = req.model_copy(update={"budget_usd": .005})
    with llm.model_context("synthetic mission", .0019):
        assert "mission or process budget exceeded" in llm.request(req).error
    monkeypatch.setenv("CPATH_LLM_PROCESS_BUDGET_USD", ".0019")
    assert "mission or process budget exceeded" in llm.request(req).error
    assert llm.stats()["attempts"] == 0


def test_reservations_roll_up_and_settle(tmp_path):
    first = accounting.reserve(tmp_path, 70, 100, "m", 80)
    assert first
    assert accounting.reserve(tmp_path, 20, 100, "m", 80) is None
    assert accounting.reserve(tmp_path, 40, 100, "another", 80) is None
    accounting.settle(tmp_path, first, 35)
    assert accounting.reserve(tmp_path, 45, 100, "m", 80)


def test_retryable_vs_permanent_errors():
    script = RecordingScript([ProviderError("busy", retryable=True), Completion("valid"),
                              ProviderError("permanent"), Completion("unused")])
    llm.register_transport("scripted", script)
    req = ModelRequest(purpose="test", model="scripted", prompt="synthetic")
    assert llm.request(req).ok and len(script.calls) == 2
    reply = llm.request(req)
    assert not reply.ok and reply.error == "permanent" and len(script.calls) == 3


def test_timeout_signals_transport_and_cancellation_prevents_retry():
    stopped = Event()

    class WaitingScript(RecordingScript):
        def complete(self, req, cancel):
            cancel.wait(2)
            stopped.set()
            return Completion("late fixture")

    llm.register_transport("scripted", WaitingScript([]))
    req = ModelRequest(purpose="test", model="scripted", prompt="fixture", timeout_s=.15)
    reply = llm.request(req)
    assert not reply.ok and reply.mode == "scripted" and "timed out" in reply.error
    assert stopped.wait(2)

    cancel = Event()

    class CancelBetweenAttempts(RecordingScript):
        def complete(self, req, stop):
            self.calls.append(req)
            cancel.set()
            raise ProviderError("transient failure", retryable=True)

    script = CancelBetweenAttempts([])
    llm.register_transport("scripted", script)
    with llm.model_context("synthetic mission", 0, cancel):
        reply = llm.request(req.model_copy(update={"timeout_s": 2}))
    assert not reply.ok and reply.error == "cancelled" and len(script.calls) == 1


def test_legacy_and_typed_replay_hit_miss(monkeypatch):
    prompt = "synthetic replay fixture"
    model = "gemini-explicit"
    params = {"temperature": 0, "max_tokens": 16}
    rec = {"text": "cached fixture", "tokens_in": 9, "tokens_out": 4, "latency_ms": 13, "cost_usd": 0.0}
    path = llm.CACHE_DIR / (llm.cache_key(prompt, model, params) + ".json")
    llm.CACHE_DIR.mkdir()
    path.write_text(json.dumps(rec), encoding="utf-8")
    monkeypatch.setenv("REPLAY", "1")
    req = ModelRequest(purpose="test", model=model, prompt=prompt, **params)
    text, usage = llm.call(prompt, model, **params)
    assert text == rec["text"] and usage.cached and usage.latency_ms == rec["latency_ms"]
    reply = llm.request(req)
    assert reply.mode == "replay" and reply.ok and reply.usage == usage
    structured_req = req.model_copy(update={"json_schema": SCHEMA})
    route = models.Route(model, "google", {})
    new_path = next(models._paths(llm.CACHE_DIR, structured_req, route))
    models.write_cache(new_path, {**rec, "origin": "google", "version": 2, "text": '{"count":2}'})
    assert llm.request(structured_req).parsed == {"count": 2}
    assert not llm.request(req.model_copy(update={"prompt": "missing"})).ok
    with pytest.raises(llm.CacheMiss):
        llm.call("missing", model, **params)


def test_cli_flag_is_off_and_product_cannot_enable_it(monkeypatch):
    req = ModelRequest(purpose="test", prompt="synthetic", model="codex-cli:gpt-6.2-sol", budget_usd=1)
    assert "unavailable" in llm.request_evaluation(req).error
    monkeypatch.setenv("CPATH_ALLOW_CLI_PROVIDERS", "1")
    assert "evaluation CLI" in llm.request(req).error


def test_fallback_validator_handles_local_refs_and_refuses_unknown_keywords():
    schema = {**SCHEMA, "properties": {"count": {"$ref": "#/$defs/count"}},
              "$defs": {"count": {"type": "integer", "minimum": 1}}}
    _check_fallback(schema, schema)
    assert _matches({"count": 1}, schema, schema)
    assert not _matches({"count": False}, schema, schema)
    assert not _matches({"count": 0}, schema, schema)
    with pytest.raises(ValueError):
        _check_fallback({"unevaluatedProperties": False}, {})


def test_stream_parsers_retain_terminal_usage_without_network():
    events = [
        {"type": "message_start", "message": {"content": [], "usage": {"input_tokens": 9}}},
        {"type": "content_block_start", "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "synthetic"}},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 5}},
        {"type": "message_stop"},
    ]
    message = http._anthropic_message(iter(events))
    assert message["content"][0]["text"] == "synthetic"
    assert message["usage"] == {"input_tokens": 9, "output_tokens": 5}
    terminal = {"status": "completed", "usage": {"input_tokens": 9, "output_tokens": 5}}
    assert http._openai_response(iter([{"type": "response.completed", "response": terminal}])) == terminal
    sdk = {"usage_metadata": {"prompt_token_count": 9, "candidates_token_count": 5, "thoughts_token_count": 2,
                              "cached_content_token_count": 4},
           "candidates": [{"finish_reason": "STOP", "content": {"parts": [{"text": "synthetic"}]}}]}
    assert http._gemini_completion(sdk) == Completion("synthetic", 9, 7, 4, reasoning_tokens=2)
