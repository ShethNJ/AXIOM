"""Shared helpers: data paths, pinned revisions, seeded subsets, Wilson intervals, result writing."""
from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any, Iterable

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
RESULTS = HERE.parent.parent / "results" / "public"

# Pinned revisions (verified 2026-12-06 via the HF / GitHub APIs).
TCP_SHA = "27bbd54afb88b46b759530417afe85e4e8c69266"
SCHEDBENCH_SHA = "ef7824987893b1197affdc53a91bc6866ff3c1d8"
NATURAL_PLAN_SHA = "ca76db336072ff8931db43bc1ca8d381038cf073"

SOURCES = {
    "tcp": [
        (f"https://huggingface.co/datasets/Beanbagdzf/TCP/resolve/{TCP_SHA}/{f}", f"tcp/{f}")
        for f in ("README.md", "TCP_short.jsonl", "TCP_long.jsonl")
    ],
    "natural_plan": [
        (f"https://raw.githubusercontent.com/google-deepmind/natural-plan/{NATURAL_PLAN_SHA}/{src}", f"natural_plan/{dst}")
        for src, dst in (("LICENSE", "LICENSE"), ("README.md", "README_root.md"), ("data/README.md", "README_data.md"),
                         ("data/calendar_scheduling.json", "calendar_scheduling.json"),
                         ("evaluate_calendar_scheduling.py", "evaluate_calendar_scheduling.py"))
    ],
    "schedbench": [
        (f"https://huggingface.co/datasets/SCHEDBench/SCHEDBench/resolve/{SCHEDBENCH_SHA}/{f}", f"schedbench/{f}")
        for f in ("README.md", "SCHEDBench-v1.jsonl")
    ],
}


class ParseError(ValueError):
    """A rule-based parser could not read an item; the item is scored as a failure."""


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def seeded_subset(ids: list[Any], n: int, seed: int = 0) -> list[Any]:
    """Deterministic subset, chosen before looking at any result (seed fixed in BENCHMARKS.md)."""
    rng = random.Random(seed)
    ids = sorted(ids)
    return sorted(rng.sample(ids, min(n, len(ids))))


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Wilson score 95% interval for a binomial proportion."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def summarise(records: Iterable[dict], key: str = "correct") -> dict:
    recs = list(records)
    k = sum(1 for r in recs if r.get(key))
    n = len(recs)
    lo, hi = wilson(k, n)
    return {"n": n, "k": k, "accuracy": (k / n if n else None), "wilson95": [lo, hi]}


def write_result(name: str, payload: dict) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / name
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return path
