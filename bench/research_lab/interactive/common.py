"""Shared helpers for the I1-I3 exporters (wRL-INT): provenance, evidence lookup, JSON/CSV writers.

Every number the exporters write comes from a call into the real engine (cpath.engine.* / cpath.analyzers.*).
Nothing here computes a statistic: it only loads the demo project, records provenance and serialises results.
"""
from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import json
import math
import platform
import subprocess
from pathlib import Path
from typing import Any, Iterable, Optional

ROOT = Path(__file__).resolve().parents[3]
DEMO_PROJECT = ROOT / "demo" / "project_alpha" / "project.json"
WEB_OUT = ROOT / "web" / "public" / "research" / "interactive"
FIG_OUT = ROOT / "results" / "research_lab" / "figures"
DATA_OUT = ROOT / "results" / "research_lab" / "data"

# Brief §3 data contract: one row per plotted number, exactly these columns.
CSV_COLUMNS = ["figure_id", "panel", "series", "x", "metric", "value", "ci_lo", "ci_hi", "n", "unit", "split",
               "ci_method", "source_ids"]
# The demo project is a synthetic engine evaluation (structured input, no model in the loop). Brief rule 3 asks
# for a visible split label on every number; none of held-out / diagnostic / dev applies to a designed demo.
SPLIT = "demo (synthetic Project Alpha; deterministic engine evaluation, not a benchmark split)"
SYNTHETIC_NOTE = ("Project Alpha is synthetic: every company, person, price and probability in it is fictional. "
                  "Dollar figures are modeled values (modeled $), not money spent.")
NAME_NOTE = ("'Axiom' is the CriticalPath engine (criticalpath-v5). 'Axiom Controls' is a fictional BMS "
             "subcontractor inside the synthetic demo project; the two are unrelated.")


def git_commit() -> str:
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def git_dirty() -> Optional[bool]:
    try:
        r = subprocess.run(["git", "status", "--porcelain", "--", "cpath", "demo"], cwd=ROOT, capture_output=True,
                           text=True, timeout=10)
        return bool(r.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return None


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rel(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix()


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def provenance(figure_id: str, engine_functions: list[str], parameters: dict, seeds: dict, notes: list[str],
               project_path: Path = DEMO_PROJECT, runtime_s: Optional[float] = None) -> dict:
    import numpy as np

    return {
        "figure_id": figure_id,
        "git_commit": git_commit(),
        "engine_source_dirty": git_dirty(),
        "generated_at": now_iso(),
        "exporter": f"bench/research_lab/interactive (python -m bench.research_lab.interactive --only {figure_id})",
        "engine_functions": engine_functions,
        "parameters": parameters,
        "seeds": seeds,
        "project": {"path": rel(project_path), "sha256": sha256_file(project_path)},
        "python": platform.python_version(),
        "numpy": np.__version__,
        "runtime_s": runtime_s,
        "notes": [SYNTHETIC_NOTE, NAME_NOTE, *notes],
    }


def load_state(path: Path = DEMO_PROJECT):
    from cpath.project import load_project

    return load_project(path)


def clean(x: Any) -> Any:
    """JSON-safe copy: numpy scalars/arrays to Python, non-finite floats to None, pydantic models dumped."""
    import numpy as np

    if hasattr(x, "model_dump"):
        return clean(x.model_dump())
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, np.ndarray):
        return clean(x.tolist())
    if isinstance(x, np.bool_):
        return bool(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, (float, np.floating)):
        v = float(x)
        return v if math.isfinite(v) else None
    return x


def write_json(obj: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clean(obj), ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return path


def write_csv(rows: Iterable[dict], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="raise")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in CSV_COLUMNS})
    return path


# --------------------------------------------------------------------------- evidence


def document_meta(state) -> dict[str, dict]:
    return {d.doc_id: {"doc_id": d.doc_id, "kind": d.kind, "sender": d.sender, "sent_day": d.sent_day,
                       "subject": d.subject} for d in state.documents}


def fact_evidence(state, fact_id: str) -> Optional[dict]:
    """{fact_id, doc_id, start, end, quote} for a fact, or None if the project has no such fact."""
    f = next((x for x in state.facts if x.id == fact_id), None)
    if f is None:
        return None
    s = f.source
    return {"fact_id": f.id, "doc_id": s.doc_id, "start": s.start, "end": s.end, "quote": s.quote}


def source_evidence(src, fact_id: Optional[str] = None) -> dict:
    """Evidence from a SourceRef (dict or model) as the engine attached it to a constraint."""
    d = src.model_dump() if hasattr(src, "model_dump") else dict(src)
    return {"fact_id": fact_id, "doc_id": d["doc_id"], "start": d["start"], "end": d["end"], "quote": d["quote"]}


def facts_mentioning(state, key: str, value: str) -> list[str]:
    """Ids of facts whose dict value has value[key] == value (e.g. question facts for a question id)."""
    return [f.id for f in state.facts if isinstance(f.value, dict) and f.value.get(key) == value]
