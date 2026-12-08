"""Model routing, structured output, replay and inference accounting."""
from __future__ import annotations

import json
import math
import os
import queue
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4

from cpath.schemas import ModelUsage
from cpath.v6.interfaces import ModelReply, ModelRequest, canonical_hash
from cpath.v6.providers import Completion, Provider, ProviderError, ScriptedProvider
from cpath.v6.providers import accounting, structured
from cpath.v6.providers.cli import CLIProvider, EXECUTABLES
from cpath.v6.providers.http import HTTPProvider, KEY_ENV

MODEL_CONFIG = Path(__file__).resolve().parents[2] / "bench" / "models.yaml"
_PROVIDERS: dict[str, Provider] = {}


@dataclass(frozen=True)
class Execution:
    mission_id: str | None = None
    budget_usd: float | None = None
    cancel: Event | None = None
    offline: bool = False


_execution = ContextVar("model_execution", default=Execution())
_cost_observations: ContextVar[list[float | None] | None] = ContextVar("model_cost_observations", default=None)


@contextmanager
def observe_costs():
    """Collect reported API-equivalent costs for specialist call statistics."""
    costs: list[float | None] = []
    binding = _cost_observations.set(costs)
    try:
        yield costs
    finally:
        _cost_observations.reset(binding)


@contextmanager
def model_context(mission_id: str, budget_usd: float, cancel: Event | None = None):
    """Bind a mission's stable ID, authorized cumulative cap and optional cancellation event."""
    if not mission_id:
        raise ValueError("mission ID is required")
    previous = _execution.get()
    binding = _execution.set(Execution(mission_id, budget_usd, cancel or previous.cancel, previous.offline))
    try:
        yield
    finally:
        _execution.reset(binding)


@contextmanager
def offline_models():
    """Allow legacy cache reads while denying provider calls from deterministic specialists."""
    previous = _execution.get()
    binding = _execution.set(Execution(previous.mission_id, previous.budget_usd, previous.cancel, True))
    try:
        yield
    finally:
        _execution.reset(binding)


def register_provider(name: str, provider: Provider) -> None:
    """Register a trusted transport at startup. The router still enforces its provider class and budget."""
    if (name == "scripted") != isinstance(provider, ScriptedProvider):
        raise ValueError("use ScriptedProvider for the scripted provider name")
    if name in EXECUTABLES:
        raise ValueError("evaluation CLI providers are built in")
    _PROVIDERS[name] = provider


def _config() -> dict:
    config = json.loads(MODEL_CONFIG.read_text(encoding="utf-8"))["router"]
    if path := os.environ.get("CPATH_LLM_CONFIG"):
        override = json.loads(Path(path).read_text(encoding="utf-8"))
        for section in ("models", "purpose_tiers", "tiers"):
            config[section].update(override.get(section, {}))
    return config


@dataclass(frozen=True)
class Route:
    model: str
    vendor: str
    config: dict

    def output_ceiling(self, tokens: int) -> int:
        if self.vendor == "cline":
            # Reasoning models behind Cline count reasoning in completion tokens; the route's reasoning headroom is
            # added on the wire (HTTPProvider._cline) and therefore to the reservation and the billing ceiling.
            headroom = self.config.get("reasoning_headroom_tokens", 0)
            if type(headroom) is not int or not 0 <= headroom <= 10**6:
                raise ValueError("reasoning_headroom_tokens must be a bounded integer")
            return tokens + headroom
        if self.vendor != "google":
            return tokens
        thinking = self.config.get("thinking_budget", tokens)
        if type(thinking) is not int or not 0 <= thinking <= 10**8:
            raise ValueError("Gemini needs a bounded thinking budget")
        return tokens + thinking

    def transport(self) -> Provider | None:
        if self.vendor in EXECUTABLES:
            return CLIProvider.configured(self.vendor)
        if self.vendor in _PROVIDERS:
            return _PROVIDERS[self.vendor]
        if self.vendor == "scripted":
            # A fixed response exercises the wiring without a network or cache dependency.
            if os.environ.get("CPATH_ALLOW_SCRIPTED_PROVIDER") == "1":
                return ScriptedProvider([Completion('{"scripted":true}')])
            return None
        if self.vendor in KEY_ENV:
            return HTTPProvider.configured(self.vendor, self.config.get("api", ""),
                                           self.config.get("native_json", self.vendor != "local"),
                                           self.config.get("effort", ""),
                                           self.config.get("reasoning_headroom_tokens") if self.vendor == "cline"
                                           else self.config.get("thinking_budget"))
        return None


def _route(name: str, config: dict) -> Route:
    if name in config["models"]:
        row = config["models"][name]
        return Route(row.get("model", name), row["vendor"], row)
    prefix, sep, model = name.partition(":")
    if sep and model and prefix in KEY_ENV.keys() | EXECUTABLES.keys() | _PROVIDERS.keys() | {"scripted"}:
        return Route(model, prefix, {})
    vendor = "anthropic" if name.startswith("claude") else "google" if name.startswith("gemini") else "openai"
    return Route(name, "scripted" if name == "scripted" else vendor, {})


@dataclass(frozen=True)
class Prices:
    input: Decimal
    output: Decimal
    read: Decimal
    write: Decimal
    max_input_tokens: int | None
    max_input_rate: Decimal
    max_output_rate: Decimal

    @classmethod
    def for_route(cls, route: Route) -> Prices:
        row = route.config
        if route.vendor == "local" and "price_in" not in row and "price_out" not in row:
            return cls(Decimal(0), Decimal(0), Decimal(0), Decimal(0), 0, Decimal(0), Decimal(0))
        pin, pout = Decimal(str(row["price_in"])), Decimal(str(row["price_out"]))
        read = Decimal(str(row.get("price_cached_in", pin)))
        write = Decimal(str(row.get("price_cache_write", pin)))
        bound_in = Decimal(str(row.get("max_input_rate", max(pin, read, write))))
        bound_out = Decimal(str(row.get("max_output_rate", pout)))
        ceiling = row.get("max_input_tokens")
        if (not all(rate.is_finite() and 0 <= rate <= 10**6 for rate in (pin, pout, read, write, bound_in, bound_out))
                or bound_in < max(pin, read, write) or bound_out < pout
                or ceiling is not None and (type(ceiling) is not int or not 0 < ceiling <= 10**8)):
            raise ValueError("invalid price or input token ceiling")
        return cls(pin, pout, read, write, ceiling, bound_in, bound_out)

    def worst(self, route: Route, tokens: int) -> int:
        if self.max_input_tokens is None:
            raise ValueError("missing maximum billable input token ceiling")
        output_limit = route.output_ceiling(tokens)
        return (accounting.price_nanos(self.max_input_tokens, self.max_input_rate)
                + accounting.price_nanos(output_limit, self.max_output_rate))

    def cost(self, reply: Completion) -> int | None:
        if reply.input_tokens is None or reply.output_tokens is None:
            return None
        fresh = reply.input_tokens - reply.cached_input_tokens - reply.cache_write_tokens
        total = (fresh * self.input + reply.cached_input_tokens * self.read + reply.cache_write_tokens * self.write
                 + reply.output_tokens * self.output)
        return accounting.price_nanos(1, total)

    def conservative_cost(self, reply: Completion) -> int | None:
        if reply.input_tokens is None or reply.output_tokens is None:
            return None
        return (accounting.price_nanos(reply.input_tokens, self.max_input_rate)
                + accounting.price_nanos(reply.output_tokens, self.max_output_rate))


def _valid_usage(reply: Completion) -> bool:
    def count(value):
        return type(value) is int and 0 <= value <= 10**8

    return (isinstance(reply.text, str) and isinstance(reply.ok, bool)
            and all(value is None or count(value) for value in (reply.input_tokens, reply.output_tokens))
            and all(count(v) for v in (reply.cached_input_tokens, reply.cache_write_tokens, reply.reasoning_tokens))
            and (reply.input_tokens is None or reply.cached_input_tokens + reply.cache_write_tokens <= reply.input_tokens)
            and (reply.output_tokens is None or reply.reasoning_tokens <= reply.output_tokens))


def _attempt(provider: Provider, req: ModelRequest, deadline: float, cancel: Event) -> Completion:
    stop = Event()
    pending: queue.Queue = queue.Queue(1)
    remaining = deadline - time.monotonic()
    if cancel.is_set() or remaining <= 0:
        raise ProviderError("cancelled" if cancel.is_set() else "model request timed out")

    def run():
        try:
            pending.put(provider.complete(req.model_copy(update={"timeout_s": min(remaining, req.timeout_s)}), stop))
        except ProviderError as exc:
            pending.put(exc)
        except Exception:
            pending.put(ProviderError("provider failed", may_charge=True))

    Thread(target=run, daemon=True).start()
    while not cancel.is_set() and (remaining := deadline - time.monotonic()) > 0:
        try:
            outcome = pending.get(timeout=min(remaining, 0.05))
        except queue.Empty:
            continue
        if cancel.is_set():
            stop.set()
            raise ProviderError("cancelled", may_charge=True)
        if isinstance(outcome, ProviderError):
            raise outcome
        if not isinstance(outcome, Completion) or not _valid_usage(outcome):
            raise ProviderError("invalid provider usage", may_charge=True)
        return outcome
    stop.set()
    raise ProviderError("cancelled" if cancel.is_set() else "model request timed out", may_charge=True)


def _paths(cache_dir: Path, req: ModelRequest, route: Route):
    from cpath.llm import cache_key

    key = canonical_hash({"v": 2, "model": route.model, "vendor": route.vendor, "api": route.config.get("api", ""),
                          "native_json": route.config.get("native_json", route.vendor != "local"),
                          "prompt": req.prompt, "schema": req.json_schema, "max_tokens": req.max_tokens,
                          "temperature": req.temperature, "effort": route.config.get("effort"),
                          "thinking_budget": route.config.get("thinking_budget")})[:32]
    yield cache_dir / f"{key}.json"
    if route.vendor in {"anthropic", "google", "openai"}:
        params = {"max_tokens": req.max_tokens}
        params.update({k: route.config[k] for k in ("effort", "thinking_budget") if k in route.config})
        if req.json_schema is not None:
            params["response_schema"] = req.json_schema
        temperatures = [req.temperature]
        if req.temperature is not None and float(req.temperature).is_integer():
            temperatures.append(int(req.temperature))
        for temperature in temperatures:
            variant = dict(params)
            if temperature is not None:
                variant["temperature"] = temperature
            yield cache_dir / f"{cache_key(req.prompt, route.model, variant)}.json"
            if req.max_tokens == 16000:
                variant.pop("max_tokens")
                yield cache_dir / f"{cache_key(req.prompt, route.model, variant)}.json"


def _read_cache(path: Path, mode: str, model: str, validate) -> ModelReply | None:
    if not path.is_file():
        return None
    row = json.loads(path.read_text(encoding="utf-8"))
    if row.get("origin") in {"scripted", *EXECUTABLES}:
        return None
    usage = ModelUsage(model=model, tokens_in=row["tokens_in"], tokens_out=row["tokens_out"],
                       cost_usd=row["cost_usd"], latency_ms=row["latency_ms"], cached=True)
    return ModelReply(text=row["text"], usage=usage, mode=mode,
                      parsed=structured.parse(row["text"], validate) if validate else None)


def write_cache(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.stem}.{uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(row, allow_nan=False), encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _prompt(req: ModelRequest, error: str) -> str:
    if req.json_schema is None:
        return req.prompt
    schema = json.dumps(req.json_schema, ensure_ascii=False, separators=(",", ":"))
    repair = f"\nThe previous reply failed validation ({error}). Return corrected JSON." if error else ""
    return f"{req.prompt}\n\nReturn one JSON object only, matching this JSON Schema:\n{schema}{repair}"


def _budget(req: ModelRequest, execution: Execution) -> tuple[int, int, int | None]:
    return (accounting.budget_nanos(req.budget_usd),
            accounting.budget_nanos(os.environ.get("CPATH_LLM_PROCESS_BUDGET_USD", "0")),
            None if execution.budget_usd is None else accounting.budget_nanos(execution.budget_usd))


def request(req: ModelRequest, cache_dir: Path, ledger_dir: Path, *, evaluation: bool = False,
            provider_options: dict | None = None) -> ModelReply:
    """Route one request. Cache hits and all scripted outcomes consume no inference budget."""
    start = time.monotonic()
    execution = _execution.get()
    cancel = execution.cancel or Event()
    replay = os.environ.get("REPLAY") == "1"
    call_id = uuid4().hex
    usage = ModelUsage(model=req.model)
    mode = "replay" if replay else "live"
    route = None
    spent = 0
    observed_cost = 0
    usage_known = True
    served: dict = {"model": "", "effort_applied": None}
    base = {"kind": "model", "call_id": call_id, "purpose": req.purpose, "mission_id": execution.mission_id}

    def finish(error: str = "", text: str = "", parsed: dict | None = None, cached: ModelReply | None = None):
        elapsed = int((time.monotonic() - start) * 1000)
        if cached is None:
            usage.latency_ms = elapsed
        reply = cached or ModelReply(ok=not error, error=error, mode=mode, text=text, parsed=parsed, usage=usage,
                                     provider=route.vendor if route else "", requested_model=req.model or usage.model,
                                     served_model=served["model"], effort=str(route.config.get("effort", "")) if route
                                     else "", effort_applied=served["effort_applied"])
        api_cost = observed_cost / accounting.NANOS if usage_known else None
        accounting.append(ledger_dir, {**base, "event": "request", "provider": route.vendor if route else None,
                          "model": reply.usage.model, "mode": reply.mode, "ok": reply.ok,
                          "error": error, "latency_ms": elapsed, "usage": reply.usage.model_dump(),
                          "accounted_usd": spent / accounting.NANOS, "api_equivalent_usd": api_cost})
        observations = _cost_observations.get()
        if observations is not None:
            observations.append(api_cost)
        return reply

    try:
        if not 0 < req.max_tokens <= 10**8 or not math.isfinite(req.timeout_s) or req.timeout_s <= 0:
            return finish("invalid max_tokens or timeout_s")
        if req.temperature is not None and not math.isfinite(req.temperature):
            return finish("invalid temperature")
        validate = structured.validator(req.json_schema) if req.json_schema is not None else None
    except Exception:
        return finish("invalid or unsupported JSON schema")

    try:
        config = _config()
        tier = config["purpose_tiers"].get(req.purpose, config["purpose_tiers"]["default"])
        names = [req.model] if req.model else config["tiers"].get(tier, [])
        if not names:
            return finish(f"not configured: no model in tier {tier}")
        selected = None
        for name in names:
            route = _route(name, config)
            if provider_options:
                route = Route(route.model, route.vendor, {**route.config, **provider_options})
            usage.model = route.model
            if route.vendor in EXECUTABLES and (not evaluation or not req.model):
                if req.model:
                    return finish("evaluation CLI providers are unavailable on the product path")
                continue
            paths = list(_paths(cache_dir, req, route))
            if route.vendor not in {"scripted", *EXECUTABLES}:
                for path in paths:
                    if cached := _read_cache(path, "replay" if replay else "cache", route.model, validate):
                        return finish(cached=cached)
            if not replay and not execution.offline and (provider := route.transport()):
                if selected is None:
                    selected = route, paths[0], provider
                if req.model:
                    break
        if replay:
            return finish("REPLAY=1: no cached reply for requested model or tier")
        if selected is None:
            return finish("not configured: requested model provider is unavailable")
        route, cache_path, provider = selected
        usage.model = route.model
    except (ValueError, KeyError, TypeError, OSError):
        return finish("invalid model configuration or cached reply")

    scripted, cli = route.vendor == "scripted", route.vendor in EXECUTABLES
    mode = "scripted" if scripted else "live"
    prices, worst, call_cap, process_cap, mission_cap = None, 0, 0, 0, None
    if not scripted:
        try:
            call_cap, process_cap, mission_cap = _budget(req, execution)
            if min(call_cap, process_cap, call_cap if mission_cap is None else mission_cap) <= 0:
                return finish("model spend cap: live calls require positive budgets")
        except (ArithmeticError, ValueError, TypeError):
            return finish("invalid model budget")
        try:
            prices = Prices.for_route(route)
            if not cli:
                worst = prices.worst(route, req.max_tokens)
        except (ArithmeticError, ValueError, KeyError, TypeError):
            if not cli:
                return finish("model spend cap: configure model prices and a maximum billable input token ceiling")

    # A slow reasoning route may set a timeout floor (models.yaml min_timeout_s); the caller's timeout otherwise.
    floor = route.config.get("min_timeout_s", 0)
    timeout_s = max(req.timeout_s, float(floor)) if isinstance(floor, (int, float)) and 0 <= floor <= 3600         else req.timeout_s
    deadline = start + timeout_s
    repair = ""
    retries = 0
    for index in range(4):
        if cancel.is_set() or time.monotonic() >= deadline:
            return finish("cancelled" if cancel.is_set() else "model request timed out")
        attempt_req = req.model_copy(update={"model": route.model, "prompt": _prompt(req, repair),
                                             "timeout_s": timeout_s})
        charge = None
        attempt_start = time.monotonic()
        if not scripted and not cli:
            if spent + worst > call_cap:
                return finish("model spend cap: call budget exceeded before sending")
            charge = accounting.reserve(ledger_dir, worst, process_cap, execution.mission_id, mission_cap)
            if charge is None:
                return finish("model spend cap: mission or process budget exceeded before sending")
        completed = None
        error = None
        cost = None
        try:
            completed = _attempt(provider, attempt_req, deadline, cancel)
            cost = prices.cost(completed) if prices else (0 if scripted else None)
        except ProviderError as exc:
            error = exc
        accounted = prices.conservative_cost(completed) if prices and completed else None
        billed = (accounted if charge else cost)
        if billed is None:
            billed = 0 if error and not error.may_charge else worst
        if charge:
            accounting.settle(ledger_dir, charge, billed)
            spent += billed
        used_unknown = cost is None and not scripted and (error is None or error.may_charge)
        usage_known = usage_known and not used_unknown
        observed_cost += cost or 0
        usage.cost_usd += (billed if cost is None else cost) / accounting.NANOS
        if completed:
            usage.tokens_in += completed.input_tokens or 0
            usage.tokens_out += completed.output_tokens or 0
            served["model"] = completed.served_model or served["model"]
            served["effort_applied"] = completed.effort_applied
        detail = {field: getattr(completed, field) if completed else None for field in (
            "input_tokens", "output_tokens", "cached_input_tokens", "cache_write_tokens", "reasoning_tokens")}
        accounting.append(ledger_dir, {**base, **detail, "event": "attempt", "provider": route.vendor,
                          "model": route.model, "mode": mode, "attempt": index + 1, "reservation_id": charge,
                          "status": "transport_error" if error else "received", "evaluation_only": cli,
                          "served_model": completed.served_model if completed else None,
                          "provider_reported_usd": completed.reported_cost_usd if completed else None,
                          "api_equivalent_usd": None if cost is None else cost / accounting.NANOS,
                          "reserved_usd": worst / accounting.NANOS, "accounted_usd": billed / accounting.NANOS if charge else 0,
                          "latency_ms": int((time.monotonic() - attempt_start) * 1000)})
        if error:
            if not error.retryable or retries == 2:
                return finish(str(error))
            cancel.wait(min(0.1 * 2**retries, max(0, deadline - time.monotonic())))
            retries += 1
            continue
        if charge:
            max_output = route.output_ceiling(req.max_tokens)
            if (billed > worst or prices.max_input_tokens and (completed.input_tokens or 0) > prices.max_input_tokens
                    or (completed.output_tokens or 0) > max_output):
                return finish("provider usage exceeded the configured billing ceiling")
        try:
            if not completed or not completed.ok or not completed.text.strip():
                raise structured.InvalidOutput("empty, refused or incomplete reply")
            parsed = structured.parse(completed.text, validate) if validate else None
        except structured.InvalidOutput as exc:
            if repair or validate is None:
                return finish(f"model reply rejected: {exc}")
            repair = str(exc)
            continue
        if not scripted and not cli:
            usage.latency_ms = int((time.monotonic() - start) * 1000)
            write_cache(cache_path, {"version": 2, "origin": route.vendor, **usage.model_dump(),
                                    "text": completed.text})
        return finish(text=completed.text, parsed=parsed)
    return finish("model attempts exhausted")


def safe_request(req: ModelRequest, cache_dir: Path, ledger_dir: Path, *, evaluation: bool = False,
                 provider_options: dict | None = None) -> ModelReply:
    try:
        return request(req, cache_dir, ledger_dir, evaluation=evaluation, provider_options=provider_options)
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError):
        observations = _cost_observations.get()
        if observations is not None:
            observations.append(None)
        return ModelReply(ok=False, mode="replay" if os.environ.get("REPLAY") == "1" else "live",
                          error="model request could not complete accounting, storage or validation",
                          usage=ModelUsage(model=req.model))


def stats(ledger_dir: Path) -> dict:
    rows = list(accounting.records(ledger_dir))
    requests = [r for r in rows if r.get("kind") == "model" and r.get("event") == "request"]
    attempts = [r for r in rows if r.get("kind") == "model" and r.get("event") == "attempt"]
    return {"requests": len(requests), "successes": sum(r["ok"] for r in requests), "attempts": len(attempts),
            "modes": {mode: sum(row["mode"] == mode for row in requests)
                      for mode in ("live", "cache", "replay", "scripted")},
            "accounted_usd": sum(r.get("accounted_usd", 0) for r in attempts)}
