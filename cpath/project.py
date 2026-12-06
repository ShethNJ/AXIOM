"""Core helpers shared by every module (H1-owned)."""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from cpath.schemas import ProjectState, SourceRef

ROOT = Path(__file__).resolve().parent.parent
DEMO_PROJECT = ROOT / "demo" / "project_alpha" / "project.json"


def load_project(path: str | Path = DEMO_PROJECT) -> ProjectState:
    return ProjectState.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


def new_run_id() -> str:
    return uuid.uuid4().hex[:12]


def quote_ok(state: ProjectState, src: SourceRef) -> bool:
    """Trust rule: a quote must be an exact substring of its source at the stated span."""
    try:
        return state.doc(src.doc_id).text[src.start:src.end] == src.quote
    except StopIteration:
        return False
