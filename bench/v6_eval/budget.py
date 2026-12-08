"""Shared item budget and the single model gateway for matched evaluations."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import math
import os
import re
import time
from pathlib import Path
import json
from typing import Literal

from cpath.schemas import ModelUsage
from cpath.v6.interfaces import ModelReply, ModelRequest

Mode = Literal["live", "scripted"]
Requester = Callable[[ModelRequest], ModelReply]
BUDGET_ENV = "CPATH_EVAL_AUTHORIZED_BUDGET_USD"


class BudgetExceeded(RuntimeError):
    pass


class Pending(RuntimeError):
    pass


class QuotaStop(RuntimeError):
    pass


class InvalidReply(RuntimeError):
    pass


@dataclass(frozen=True)
class Limits:
    wall_seconds: float = 120.0
    model_calls: int = 12
    tool_calls: int = 8
    output_tokens: int = 4096  # cap per model call; model context limit remains provider-specific
    model_usd: float = 0.0   # cumulative API-equivalent cap

    def __post_init__(self) -> None:
        if not math.isfinite(self.wall_seconds) or self.wall_seconds <= 0:
            raise ValueError("wall_seconds must be finite and positive")
        if min(self.model_calls, self.tool_calls) < 0 or self.output_tokens < 1:
            raise ValueError("invalid call or token limit")
        if not math.isfinite(self.model_usd) or self.model_usd < 0:
            raise ValueError("model_usd must be finite and non-negative")


def authorized_budget() -> Decimal:
    try:
        amount = Decimal(os.environ.get(BUDGET_ENV, "0"))
    except InvalidOperation:
        return Decimal(0)
    return amount if amount.is_finite() and amount > 0 else Decimal(0)


def is_quota_stop(error: str) -> bool:
    return bool(re.search(
        r"quota[_ -]?(?:exhausted|reached|stop|exceeded)|usage limit|resource_exhausted|"
        r"rate[_ -]?limit|\b429\b", error, re.IGNORECASE,
    ))


class ItemBudget:
    def __init__(self, limits: Limits, model: str, mode: Mode, requester: Requester | None,
                 *, live_authorized: bool = False, served_model: str | None = None):
        self.limits = limits
        self.model = model
        self.served_model = served_model or model
        self.mode = mode
        self.requester = requester
        self.live_authorized = live_authorized
        self.started_at = time.perf_counter()
        self.model_calls = 0
        self.tool_calls = 0
        self.replies: list[ModelReply] = []

    def remaining_time(self) -> float:
        remaining = self.limits.wall_seconds - (time.perf_counter() - self.started_at)
        if remaining <= 0:
            raise BudgetExceeded("item wall-clock limit")
        return remaining

    def begin_tool(self) -> float:
        remaining = self.remaining_time()
        if self.tool_calls >= self.limits.tool_calls:
            raise BudgetExceeded("item tool-call limit")
        self.tool_calls += 1
        return remaining

    @property
    def api_equivalent(self) -> Decimal:
        return sum((Decimal(str(reply.usage.cost_usd)) for reply in self.replies), Decimal(0))

    def usage(self) -> list[ModelUsage]:
        return [reply.usage for reply in self.replies]

    def request(self, req: ModelRequest) -> ModelReply:
        if self.mode == "live" and (
            not self.live_authorized or authorized_budget() < Decimal(str(self.limits.model_usd))
        ):
            raise Pending("no authorization")
        if self.requester is None:
            raise Pending("cpath.llm.request unavailable")
        remaining = Decimal(str(self.limits.model_usd)) - self.api_equivalent
        if self.model_calls >= self.limits.model_calls:
            raise BudgetExceeded("item model-call limit")
        if self.mode == "live" and remaining <= 0:
            raise BudgetExceeded("item model-dollar limit")
        cap = min(remaining, Decimal(str(req.budget_usd))) if req.budget_usd > 0 else remaining
        req = req.model_copy(update={
            "model": self.model,
            "budget_usd": float(cap),
            "timeout_s": min(self.remaining_time(), req.timeout_s),
            "max_tokens": min(self.limits.output_tokens, req.max_tokens),
        })
        self.model_calls += 1
        try:
            reply = self.requester(req)
        except Exception as exc:
            if is_quota_stop(str(exc)):
                raise QuotaStop("provider quota") from None
            if type(exc).__name__ in {"NotConfigured", "CacheMiss"}:
                raise Pending(type(exc).__name__) from None
            raise
        cost = reply.usage.cost_usd
        if not math.isfinite(cost) or cost < 0:
            raise InvalidReply("invalid usage cost")
        self.replies.append(reply)
        if self.mode == "scripted" and reply.mode != "scripted":
            raise InvalidReply("scripted requester returned another mode")
        if self.mode == "live" and reply.mode == "scripted":
            raise InvalidReply("live requester returned scripted output")
        if reply.usage.model != self.served_model:
            raise InvalidReply("provider returned a different model")
        if self.api_equivalent > Decimal(str(self.limits.model_usd)):
            raise BudgetExceeded("reported charges exceed item model-dollar limit")
        if not reply.ok and not reply.text and reply.parsed is None:
            if is_quota_stop(reply.error):
                raise QuotaStop("provider quota")
            if "not configured" in reply.error.lower():
                raise Pending("provider not configured")
            if "budget" in reply.error.lower() or "spend cap" in reply.error.lower():
                raise BudgetExceeded("router refused the call budget")
        return reply


def accounted_usage(ledger: Path, replies: list[ModelReply]) -> dict:
    """Read only this row's router attempt records. Reservations are not bills."""
    attempts = []
    requests = []
    for path in sorted(ledger.glob("*.jsonl")):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:  # a worker can stop while appending
                    continue
                if row.get("kind") == "model":
                    if row.get("event") == "attempt":
                        attempts.append(row)
                    if row.get("event") == "request":
                        requests.append(row)
    if not attempts and not requests:
        return {}
    cached = [reply for reply in replies if reply.mode in {"cache", "replay"} and reply.ok]
    equivalents = [attempt["api_equivalent_usd"] for attempt in attempts
                   if attempt["status"] == "received" or attempt.get("accounted_usd", 0) > 0]
    actual = [attempt["api_equivalent_usd"] for attempt in attempts
              if not attempt.get("evaluation_only")
              and (attempt["status"] == "received" or attempt.get("accounted_usd", 0) > 0)]
    complete = {row["call_id"] for row in attempts} <= {row["call_id"] for row in requests}
    return {
        "provider_attempts": len(attempts),
        "api_equivalent_usd": sum(equivalents) + sum(reply.usage.cost_usd for reply in cached)
        if complete and None not in equivalents else None,
        "actual_spend_usd": sum(actual) if complete and None not in actual else None,
    }
