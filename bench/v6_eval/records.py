"""Versioned item records written for completed, skipped, and failed rows."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, JsonValue

Status = Literal["scored", "failed", "budget_exhausted", "pending", "not_attempted"]


class Case(BaseModel):
    item_id: str
    source_instance: str
    family: str = ""
    seed: int | None = None
    event_types: list[str] = []
    payload: dict = {}


class Record(BaseModel):
    benchmark: Literal["c5", "c7", "c7-fake"]
    split: Literal["dev", "heldout", "fake"]
    item_id: str
    source_instance: str
    family: str = ""
    seed: int | None = None
    event_types: list[str] = []
    observed_event_types: list[str] = []
    system: str
    requested_model: str | None = None
    model_modes: list[Literal["live", "cache", "replay", "scripted"]] = []
    served_models: list[str] = []
    execution_mode: Literal["scripted", "deterministic", "live"]
    environment_mode: Literal["simulated"] = "simulated"
    regret_basis: Literal["modeled"] = "modeled"
    status: Status
    detail: str = ""
    success: bool | None = None
    metrics: dict[str, JsonValue] = {}
    elapsed_ms: float | None = None
    model_calls: int = 0
    provider_attempts: int | None = None
    tool_calls: int = 0
    model_tokens_in: int = 0
    model_tokens_out: int = 0
    reported_model_latency_ms: int = 0
    api_equivalent_usd: float | None = None
    actual_spend_usd: float | None = None
