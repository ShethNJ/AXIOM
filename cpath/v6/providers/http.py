"""Vendor API adapters. API keys stay in headers or the corresponding SDK client."""
from __future__ import annotations

import json
import os
from contextlib import closing
from dataclasses import dataclass, field
from threading import Event
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cpath.v6.interfaces import ModelRequest
from cpath.v6.providers import Completion, ProviderError

KEY_ENV = {"anthropic": ("ANTHROPIC_API_KEY",), "openai": ("OPENAI_API_KEY",),
           "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "local": ("CPATH_LOCAL_API_KEY",),
           "cline": ("CLINE_API_KEY",)}
ANTHROPIC_URL = "https://api.anthropic.com"
CLINE_URL = "https://api.cline.bot/api/v1"  # OpenAI-compatible Chat Completions (docs.cline.bot/api, 2026-12-08)


def _https_base(env: str, default: str) -> str:
    """A configured endpoint override: https only, no credentials, query or fragment in the URL."""
    url = (os.environ.get(env) or default).rstrip("/")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ProviderError(f"{env} must be an https URL without credentials")
    return url


class _DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _status_error(code: int) -> ProviderError:
    return ProviderError(f"provider HTTP {code}", retryable=code in {408, 429, 500, 502, 503, 504},
                         may_charge=code == 408 or code >= 500)


def _post(url: str, headers: dict, body: dict, timeout: float, cancel: Event) -> dict:
    req = Request(url, json.dumps(body, ensure_ascii=False).encode(),
                  {"Content-Type": "application/json", **headers}, method="POST")
    try:
        with build_opener(_DirectOnly()).open(req, timeout=timeout) as response:
            chunks = []
            while not cancel.is_set():
                chunk = response.read1(65536)
                if not chunk:
                    return json.loads(b"".join(chunks))
                chunks.append(chunk)
            raise ProviderError("cancelled", may_charge=True)
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read(4096) or b"{}")
        except (ValueError, OSError):
            detail = {}
        finally:
            exc.close()
        if isinstance(detail, dict) and detail.get("error") == "empty response content":
            # Cline: the model produced no answer (e.g. reasoning used the whole output limit). Repeating the same
            # request reproduces it, so it is not retried; tokens may have been generated, so it may charge.
            raise ProviderError("provider returned empty content (output limit may be exhausted by reasoning)",
                                may_charge=True) from None
        raise _status_error(exc.code) from None
    except (URLError, TimeoutError, ConnectionError):
        raise ProviderError("provider transport error", retryable=True, may_charge=True) from None


def _events(url: str, headers: dict, body: dict, timeout: float, cancel: Event):
    req = Request(url, json.dumps({**body, "stream": True}, ensure_ascii=False).encode(),
                  {"Content-Type": "application/json", "Accept": "text/event-stream", **headers}, method="POST")
    try:
        with build_opener(_DirectOnly()).open(req, timeout=timeout) as response:
            data = []
            while not cancel.is_set():
                line = response.readline()
                if not line:
                    if data:
                        yield json.loads(b"\n".join(data))
                    return
                if line.startswith(b"data:"):
                    data.append(line[5:].strip())
                elif not line.strip() and data:
                    raw = b"\n".join(data)
                    data.clear()
                    if raw == b"[DONE]":
                        return
                    yield json.loads(raw)
            raise ProviderError("cancelled", may_charge=True)
    except HTTPError as exc:
        exc.close()
        raise _status_error(exc.code) from None
    except (URLError, TimeoutError, ConnectionError):
        raise ProviderError("provider transport error", retryable=True, may_charge=True) from None


def _anthropic_message(events) -> dict:
    message = None
    for event in events:
        kind = event.get("type")
        if kind == "message_start":
            message = event["message"]
        elif kind == "error":
            retryable = event.get("error", {}).get("type") in {"overloaded_error", "api_error"}
            raise ProviderError("provider stream error", retryable=retryable, may_charge=True)
        elif message is not None:
            if kind == "content_block_start":
                message["content"].append(event["content_block"])
            elif kind == "content_block_delta" and event["delta"]["type"] == "text_delta":
                message["content"][event["index"]]["text"] += event["delta"]["text"]
            elif kind == "message_delta":
                message.update(event["delta"])
                message["usage"].update(event.get("usage") or {})
            elif kind == "message_stop":
                return message
    raise ProviderError("provider stream ended early", retryable=True, may_charge=True)


def _openai_response(events) -> dict:
    for event in events:
        kind = event.get("type")
        if kind in {"response.completed", "response.incomplete", "response.failed"}:
            return event["response"]
        if kind == "error":
            retryable = event.get("code") in {"server_error", "rate_limit_exceeded"}
            raise ProviderError("provider stream error", retryable=retryable, may_charge=True)
    raise ProviderError("provider stream ended early", retryable=True, may_charge=True)


def _closed_objects(schema) -> bool:
    if isinstance(schema, list):
        return all(_closed_objects(s) for s in schema)
    if not isinstance(schema, dict):
        return True
    if schema.get("type") == "object" and schema.get("additionalProperties") is not False:
        return False
    return all(_closed_objects(s) for s in schema.values())


@dataclass(frozen=True)
class HTTPProvider:
    vendor: str
    key: str = field(repr=False)
    api: str = ""
    native_json: bool = True
    local_url: str = field(default="", repr=False)
    effort: str = ""
    thinking_budget: int | None = None

    @classmethod
    def configured(cls, vendor: str, api: str = "", native_json: bool = True, effort: str = "",
                   thinking_budget: int | None = None) -> HTTPProvider | None:
        key = next((os.environ[k] for k in KEY_ENV[vendor] if os.environ.get(k)), "")
        if vendor != "local":
            return cls(vendor, key, api, native_json, effort=effort, thinking_budget=thinking_budget) if key else None
        url = os.environ.get("CPATH_LOCAL_OPENAI_URL", "").rstrip("/")
        parts = urlsplit(url)
        loopback = parts.hostname in {"localhost", "127.0.0.1", "::1"}
        if (not parts.hostname or parts.username or parts.password or parts.query or parts.fragment
                or not (parts.scheme == "https" or parts.scheme == "http" and loopback)):
            return None
        return cls(vendor, key, "chat", native_json, url)

    def complete(self, req: ModelRequest, cancel: Event) -> Completion:
        if cancel.is_set():
            raise ProviderError("cancelled")
        try:
            if self.vendor == "anthropic":
                return self._anthropic(req, cancel)
            if self.vendor == "google":
                return self._gemini(req, cancel)
            if self.vendor == "cline":
                return self._cline(req, cancel)
            return self._openai(req, cancel)
        except ProviderError:
            raise
        except Exception as exc:
            # SDK exceptions can include request headers or echoed prompt text.
            code = getattr(exc, "status_code", getattr(exc, "code", None))
            if isinstance(code, int):
                raise _status_error(code) from None
            retryable = isinstance(exc, (TimeoutError, ConnectionError)) or type(exc).__name__ in {
                "APITimeoutError", "APIConnectionError", "ReadTimeout", "ConnectTimeout", "ConnectError"}
            raise ProviderError("provider transport error" if retryable else "invalid provider response",
                                retryable=retryable, may_charge=True) from None

    def _anthropic(self, req: ModelRequest, cancel: Event) -> Completion:
        body = {"model": req.model, "max_tokens": req.max_tokens,
                "messages": [{"role": "user", "content": req.prompt}]}
        if req.temperature is not None:
            body["temperature"] = req.temperature
        if self.native_json and req.json_schema is not None and _closed_objects(req.json_schema):
            body["output_config"] = {"format": {"type": "json_schema", "schema": req.json_schema}}
        if self.effort:
            body.setdefault("output_config", {})["effort"] = self.effort
        base = _https_base("ANTHROPIC_BASE_URL", ANTHROPIC_URL)
        try:
            from anthropic import Anthropic
        except ImportError:
            stream = _events(f"{base}/v1/messages", {"x-api-key": self.key,
                             "anthropic-version": "2023-06-01"}, body, req.timeout_s, cancel)
            with closing(stream) as events:
                r = _anthropic_message(events)
        else:
            with Anthropic(api_key=self.key, timeout=req.timeout_s, max_retries=0,
                           base_url=base) as client:
                with client.messages.stream(**body) as stream:
                    for _ in stream:
                        if cancel.is_set():
                            raise ProviderError("cancelled", may_charge=True)
                    r = stream.get_final_message().model_dump()
        u = r.get("usage") or {}
        read, write = u.get("cache_read_input_tokens") or 0, u.get("cache_creation_input_tokens") or 0
        text = "".join(b.get("text", "") for b in r["content"] if b.get("type") == "text")
        tin = u.get("input_tokens")
        return Completion(text, None if tin is None else tin + read + write, u.get("output_tokens"), read, write,
                          ok=r.get("stop_reason") in {"end_turn", "stop_sequence"},
                          served_model=str(r.get("model") or ""), effort_applied=bool(self.effort))

    def _cline(self, req: ModelRequest, cancel: Event) -> Completion:
        """Cline API: OpenAI-compatible Chat Completions with a Bearer key and `provider/model` ids. Its documented
        request schema has no reasoning-effort field, so effort is NOT sent unless CPATH_CLINE_EFFORT_PARAM=reasoning
        (OpenRouter-style `reasoning: {effort}`), and the reply records whether it was sent.

        Requests are non-streaming: Cline's `stream` defaults to true, so `stream: false` is sent explicitly together
        with `X-Response-Format: openai`, which returns the standard top-level OpenAI shape (docs.cline.bot/api/
        chat-completions, checked 2026-12-08). A legacy `{success, data}` envelope is unwrapped; an error body is a
        refusal, never an empty success."""
        base = _https_base("CPATH_CLINE_BASE_URL", CLINE_URL)
        # Reasoning headroom (route config reasoning_headroom_tokens, carried in thinking_budget): reasoning tokens
        # count toward max_tokens, so without it a reasoning model can spend the whole limit before answering.
        body: dict = {"model": req.model, "messages": [{"role": "user", "content": req.prompt}],
                      "max_tokens": req.max_tokens + (self.thinking_budget or 0), "stream": False}
        if req.temperature is not None:
            body["temperature"] = req.temperature
        sent_effort = bool(self.effort) and os.environ.get("CPATH_CLINE_EFFORT_PARAM") == "reasoning"
        if sent_effort:
            body["reasoning"] = {"effort": self.effort}
        if self.native_json and req.json_schema is not None:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "cpath_output", "schema": req.json_schema}}
        if cancel.is_set():
            raise ProviderError("cancelled")
        r = _post(f"{base}/chat/completions", {"Authorization": f"Bearer {self.key}", "X-Title": "Axiom",
                                               "X-Response-Format": "openai"}, body, req.timeout_s, cancel)
        if isinstance(r, dict) and "choices" not in r and isinstance(r.get("data"), dict):
            if r.get("success") is False:
                raise ProviderError("provider reported failure", may_charge=True)
            r = r["data"]  # legacy envelope (header ignored)
        if not isinstance(r, dict) or not isinstance(r.get("choices"), list) or r.get("error"):
            raise ProviderError("invalid provider response", may_charge=True)
        u = r.get("usage") or {}
        choice = (r.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        cost = u.get("cost")
        return Completion(msg.get("content") or "", u.get("prompt_tokens"), u.get("completion_tokens"),
                          (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
                          reasoning_tokens=(u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0,
                          ok=choice.get("finish_reason") == "stop" and not msg.get("refusal"),
                          served_model=str(r.get("model") or ""),
                          reported_cost_usd=float(cost) if isinstance(cost, (int, float)) else None,
                          effort_applied=sent_effort)

    def _openai(self, req: ModelRequest, cancel: Event) -> Completion:
        base = self.local_url or "https://api.openai.com/v1"
        chat = self.api == "chat"
        body = {"model": req.model}
        if chat:
            limit_key = "max_tokens" if self.vendor == "local" else "max_completion_tokens"
            body.update({"messages": [{"role": "user", "content": req.prompt}], limit_key: req.max_tokens})
        else:
            body.update(input=req.prompt, max_output_tokens=req.max_tokens, store=False)
        if req.temperature is not None:
            body["temperature"] = req.temperature
        if self.effort:
            if chat:
                body["reasoning_effort"] = self.effort
            else:
                body["reasoning"] = {"effort": self.effort}
        if self.native_json and req.json_schema is not None:
            schema = {"name": "cpath_output", "schema": req.json_schema, "strict": False}
            if chat:
                body["response_format"] = {"type": "json_schema", "json_schema": schema}
            else:
                body["text"] = {"format": {"type": "json_schema", **schema}}
        try:
            from openai import OpenAI
        except ImportError:
            endpoint = "chat/completions" if chat else "responses"
            headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
            if chat:
                r = _post(f"{base}/{endpoint}", headers, body, req.timeout_s, cancel)
            else:
                with closing(_events(f"{base}/{endpoint}", headers, body, req.timeout_s, cancel)) as events:
                    r = _openai_response(events)
        else:
            with OpenAI(api_key=self.key or "local", base_url=base, timeout=req.timeout_s, max_retries=0) as client:
                if chat:
                    r = client.chat.completions.create(**body).model_dump()
                else:
                    with client.responses.create(**body, stream=True) as stream:
                        def events():
                            for event in stream:
                                if cancel.is_set():
                                    raise ProviderError("cancelled", may_charge=True)
                                yield event.model_dump()

                        r = _openai_response(events())
        u = r.get("usage") or {}
        if chat:
            choice = r["choices"][0]
            return Completion(choice["message"].get("content") or "", u.get("prompt_tokens"),
                              u.get("completion_tokens"), (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
                              reasoning_tokens=(u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0,
                              ok=choice.get("finish_reason") == "stop" and not choice["message"].get("refusal"))
        text = "".join(p.get("text", "") for item in r["output"] if item.get("type") == "message"
                       for p in item["content"] if p.get("type") == "output_text")
        return Completion(text, u.get("input_tokens"), u.get("output_tokens"),
                          (u.get("input_tokens_details") or {}).get("cached_tokens") or 0,
                          reasoning_tokens=(u.get("output_tokens_details") or {}).get("reasoning_tokens") or 0,
                          ok=r.get("status") == "completed")

    def _gemini(self, req: ModelRequest, cancel: Event) -> Completion:
        # Gemini's thinking budget is separate from maxOutputTokens. The router reserves both.
        thinking = req.max_tokens if self.thinking_budget is None else self.thinking_budget
        config = {"maxOutputTokens": req.max_tokens, "thinkingConfig": {"thinkingBudget": thinking}}
        if req.temperature is not None:
            config["temperature"] = req.temperature
        if req.json_schema is not None:
            config["responseMimeType"] = "application/json"
            if self.native_json:
                config["responseJsonSchema"] = req.json_schema
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            model = quote(req.model, safe="")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            body = {"contents": [{"role": "user", "parts": [{"text": req.prompt}]}], "generationConfig": config}
            r = _post(url, {"x-goog-api-key": self.key}, body, req.timeout_s, cancel)
        else:
            opts = types.HttpOptions(timeout=max(1, int(req.timeout_s * 1000)), api_version="v1beta",
                                     base_url="https://generativelanguage.googleapis.com",
                                     retry_options=types.HttpRetryOptions(attempts=1))
            with genai.Client(api_key=self.key, vertexai=False, http_options=opts) as client:
                r = client.models.generate_content(model=req.model, contents=req.prompt, config=config).model_dump(
                    mode="json", by_alias=True)
        return _gemini_completion(r)


def _gemini_completion(response: dict) -> Completion:
    # urllib returns the REST JSON names. SDK model dumps may use Python field names.
    u = response.get("usageMetadata") or response.get("usage_metadata") or {}
    candidate = (response.get("candidates") or [{}])[0]
    text = "".join(p.get("text") or "" for p in (candidate.get("content") or {}).get("parts", [])
                   if not p.get("thought"))
    thoughts = u.get("thoughtsTokenCount", u.get("thoughts_token_count")) or 0
    tout = u.get("candidatesTokenCount", u.get("candidates_token_count"))
    tin = u.get("promptTokenCount", u.get("prompt_token_count"))
    cached = u.get("cachedContentTokenCount", u.get("cached_content_token_count")) or 0
    return Completion(text, tin, None if tout is None else tout + thoughts, cached, reasoning_tokens=thoughts,
                      ok=candidate.get("finishReason", candidate.get("finish_reason")) == "STOP")
