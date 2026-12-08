"""Durable, atomic spend reservations and append-only usage observations."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path
from threading import Lock
from uuid import uuid4

NANOS = 10**9
_PROCESS_ID = f"{os.getpid()}-{uuid4().hex}"
_WRITE_LOCK = Lock()


def budget_nanos(value) -> int:
    amount = Decimal(str(value))
    if not amount.is_finite() or not 0 <= amount <= 10**8:
        raise ValueError("invalid model budget")
    return int((amount * NANOS).to_integral_value(rounding=ROUND_FLOOR))


def price_nanos(tokens: int, rate: Decimal) -> int:
    return int((tokens * rate * 1000).to_integral_value(rounding=ROUND_CEILING))


@contextmanager
def _transaction(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(directory / "budget.sqlite3", timeout=1)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS charges (
                id TEXT PRIMARY KEY, process TEXT NOT NULL, mission TEXT, nanos INTEGER NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS by_process ON charges(process)")
            db.execute("CREATE INDEX IF NOT EXISTS by_mission ON charges(mission)")
            yield db
    finally:
        db.close()


def reserve(directory: Path, worst: int, process_cap: int, mission: str | None,
            mission_cap: int | None) -> str | None:
    if worst > process_cap or (mission_cap is not None and worst > mission_cap):
        return None
    with _transaction(directory) as db:
        for field, key, limit in (("process", _PROCESS_ID, process_cap), ("mission", mission, mission_cap)):
            if limit is None:
                continue
            used, = db.execute(f"SELECT COALESCE(SUM(nanos), 0) FROM charges WHERE {field} = ?", (key,)).fetchone()
            if used + worst > limit:
                return None
        charge = uuid4().hex
        db.execute("INSERT INTO charges VALUES (?, ?, ?, ?)", (charge, _PROCESS_ID, mission, worst))
        return charge


def settle(directory: Path, charge: str, nanos: int) -> None:
    with _transaction(directory) as db:
        db.execute("UPDATE charges SET nanos = ? WHERE id = ?", (nanos, charge))


def append(directory: Path, event: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    row = json.dumps({"version": 1, "unix_time": time.time(), **event}, allow_nan=False) + "\n"
    with _WRITE_LOCK, (directory / f"{_PROCESS_ID}.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(row)


def records(directory: Path):
    for path in sorted(directory.glob("*.jsonl")):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue  # a torn final line carries no observation
                if isinstance(row, dict):
                    yield row
