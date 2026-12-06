"""Shared helpers for the specialists: call log, hashing, synthetic fixture loading. Not an analyzer."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Callable, Optional

from cpath.project import new_run_id
from cpath.schemas import Activity, Document, Envelope, Fact, JobProgram, ProjectState, Quote, SourceRef

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "specialists"


def digest(obj) -> str:
    blob = json.dumps(obj, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def input_digest(state: ProjectState, job: Optional[JobProgram]) -> str:
    return digest({"state": state.model_dump(mode="json"), "job": job.model_dump(mode="json") if job else None})


def logged(name: str, fn: Callable[[], Envelope], state: ProjectState, job: Optional[JobProgram]) -> Envelope:
    """Run a specialist and append its call-log entry (model=none: every specialist here is deterministic code)."""
    t0 = time.perf_counter()
    env = fn()
    ms = int((time.perf_counter() - t0) * 1000)
    env.specialist_calls = list(env.specialist_calls) + [{
        "specialist": name, "input_hash": input_digest(state, job), "output_hash": digest(env.result),
        "latency_ms": ms, "model": "none"}]
    return env


def needs_human(name: str, reason: str, result: Optional[dict] = None, **kw) -> Envelope:
    return Envelope(run_id=new_run_id(), analyzer=name, result=result or {}, needs_human=True, reason=reason,
                    confidence=0.0, **kw)


def prims(job: Optional[JobProgram], cls) -> list:
    return [p for p in (job.constraints if job else []) if isinstance(p, cls)]


# --------------------------------------------------------------------------- synthetic fixtures


def _with_docs_and_facts(state: ProjectState, data: dict) -> ProjectState:
    new = state.model_copy(deep=True)
    docs = {d.doc_id: d for d in new.documents}
    for d in data.get("documents", []):
        doc = Document.model_validate(d)
        new.documents.append(doc)
        docs[doc.doc_id] = doc
    for f in data.get("facts", []):
        text = docs[f["doc"]].text
        start = text.find(f["quote"])
        if start < 0 or text.find(f["quote"], start + 1) >= 0:
            raise ValueError(f"fixture fact {f['id']}: quote must occur exactly once in {f['doc']}")
        new.facts.append(Fact(id=f["id"], value=f["value"], role=f.get("role", "other"),
                              authority=f.get("authority", ""), subject=f.get("subject", ""),
                              attribute=f.get("attribute", ""),
                              source=SourceRef(doc_id=f["doc"], start=start, end=start + len(f["quote"]),
                                               quote=f["quote"])))
    return new


def with_procurement(state: ProjectState) -> ProjectState:
    """Project + SYNTHETIC switchgear spec sheet and five quotations (fictional vendors)."""
    data = json.loads((FIXTURES / "alpha_procurement.json").read_text(encoding="utf-8"))
    new = _with_docs_and_facts(state, data)
    new.quotes = list(new.quotes) + [Quote.model_validate(q) for q in data["quotes"]]
    return new


def with_logistics(state: ProjectState) -> ProjectState:
    """Project + SYNTHETIC crane usage on three install activities and Monday booking windows."""
    data = json.loads((FIXTURES / "alpha_logistics.json").read_text(encoding="utf-8"))
    new = _with_docs_and_facts(state, data)
    acts: dict[str, Activity] = {a.id: a for a in new.activities}
    for a, use in data["resources"].items():
        acts[a].resources = dict(use)
        acts[a].fact_ids = list(acts[a].fact_ids) + ["F-LOGI-CRANE"]
    bw = data["booking_windows"]
    days = list(range(bw["first_day"], bw["until_day"] + 1, bw["every_days"]))
    for a in bw["activities"]:
        acts[a].windows = days
        acts[a].fact_ids = list(acts[a].fact_ids) + ["F-LOGI-MONDAYS"]
    return new


def spec_requirements(state: ProjectState, package: str) -> list[tuple[dict, str]]:
    """(requirement dict, fact id) for every spec_requirement fact of `package` (case-insensitive, spaces ignored)."""
    key = package.replace(" ", "").lower()
    out = []
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "spec_requirement" and \
                str(v.get("package", "")).replace(" ", "").lower() == key:
            out.append(({k: v[k] for k in ("attribute", "op", "value", "unit", "mandatory") if k in v}, f.id))
    return out


def norm_package(name: str) -> str:
    return name.replace(" ", "").lower()
