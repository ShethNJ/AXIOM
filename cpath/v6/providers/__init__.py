"""Transport contract for the model router. Provider adapters never retry independently."""
from __future__ import annotations

from dataclasses import dataclass
from threading import Event, Lock
from typing import Protocol

from cpath.v6.interfaces import ModelRequest


class ProviderError(RuntimeError):
    """Provider adapters expose sanitized errors and flag ambiguous billing."""

    def __init__(self, message: str, *, retryable: bool = False, may_charge: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.may_charge = may_charge


@dataclass(frozen=True)
class Completion:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_input_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    ok: bool = True
    served_model: str = ""  # model id the provider reported serving (may differ from the requested id)
    reported_cost_usd: float | None = None  # provider-reported charge, when the API returns one (e.g. Cline)
    effort_applied: bool | None = None  # whether a reasoning-effort setting was actually sent


class Provider(Protocol):
    def complete(self, req: ModelRequest, cancel: Event) -> Completion: ...


class ScriptedProvider:
    """Explicit deterministic test double. Each invocation consumes one scripted outcome."""

    def __init__(self, outcomes: list[Completion | ProviderError]):
        self._outcomes = iter(outcomes)
        self._lock = Lock()

    def complete(self, req: ModelRequest, cancel: Event) -> Completion:
        with self._lock:
            outcome = next(self._outcomes, ProviderError("script exhausted"))
        if isinstance(outcome, ProviderError):
            raise outcome
        return outcome
