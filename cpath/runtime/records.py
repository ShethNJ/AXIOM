"""Read-only access to recorded results for the local API. Computes NOTHING new: every value returned is the
content of a committed file, with its path (and run id where the file has one)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from cpath.project import ROOT


def _rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def _json(p: Path) -> dict[str, Any]:
    try:
        return {"file": _rel(p), "content": json.loads(p.read_text(encoding="utf-8")), "error": None}
    except (OSError, ValueError) as e:
        return {"file": _rel(p), "content": None, "error": f"{type(e).__name__}: {e}"}


def _text(p: Path) -> dict[str, Any]:
    if not p.exists():
        return {"file": _rel(p), "text": None, "missing": True}
    return {"file": _rel(p), "text": p.read_text(encoding="utf-8"), "missing": False}


def benchmarks(root: Optional[Path] = None) -> dict[str, Any]:
    root = root or ROOT
    res = root / "results"
    public = [_json(p) for p in sorted((res / "public").glob("*.json"))]
    cli = [_json(p) for p in sorted((res / "cli_runs").glob("summary*.json"))]
    runs = []
    for d in sorted(p for p in (res / "runs").glob("*") if p.is_dir() and not p.name.startswith("_")):
        man = d / "manifest.json"
        recs = d / "records.jsonl"
        entry = {"run_id": d.name, "dir": _rel(d), "manifest": _json(man) if man.exists() else None,
                 "records_file": _rel(recs) if recs.exists() else None,
                 "records_bytes": recs.stat().st_size if recs.exists() else None}
        runs.append(entry)
    rep = res / "runs" / "_report"
    report = {"summary": _json(rep / "summary.json") if (rep / "summary.json").exists() else None,
              "leaderboard": _text(rep / "leaderboard.md"),
              "figures": [_rel(p) for p in sorted(rep.glob("*.png"))]} if rep.exists() else None
    return {"public": public, "cli_runs": {"summaries": cli, "plan": _text(res / "cli_runs" / "PLAN.md")},
            "runs": runs, "runs_report": report,
            "note": "records only: file contents as committed; nothing here is recomputed by the API"}


def limitations(root: Optional[Path] = None) -> dict[str, Any]:
    root = root or ROOT
    return {"limitations": _text(root / "LIMITATIONS.md"), "benchmarks": _text(root / "BENCHMARKS.md")}
