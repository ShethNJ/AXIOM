"""Judge mode (local API): what-if recomputation on a DEEP COPY of the project. Never writes a file.

Overrides (all optional), applied to the copy only:
  deadline_day   the milestone's required day
  target         the reliability target (the project's reliability_target fact for the milestone; added, labelled
                 as a judge-mode override, if the project has none)
  levers_off     levers removed from the candidate set (and from other levers' exclusion lists)
  lever_prices   lever id -> USD (replaces that lever's price schedule)
  delay_cost     {usd_per_day, cap_usd?}: the milestone's delay_cost fact (added if missing, labelled)
  activity_delays activity id -> additional days, applied to nominal and modeled durations
  documents      extra Document objects (e.g. a vendor email): the evidence compiler and everything reading
                 documents sees them
Then the decision-card analyzers (diagnose, recover, risk, ask, verify, evidence) re-run on the copy, and
`diff` lists every changed result value against the unmodified baseline.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Annotated, Any, Optional

from pydantic import BaseModel, Field

from cpath.schemas import Document, Envelope, Fact, ProjectState, SourceRef

CARD = ("diagnose", "recover", "risk", "ask", "verify", "evidence")
IGNORED_KEYS = {"run_id", "usage", "latency_ms", "tensor_key", "tensor_build_ms", "build_ms", "elapsed_ms",
                "cache", "timings_ms"}
MAX_CHANGES = 300
JUDGE_DOC = "judge-mode"


class DelayCostOverride(BaseModel):
    usd_per_day: float = Field(ge=0.0)
    cap_usd: Optional[float] = Field(default=None, ge=0.0)


class JudgeOverrides(BaseModel):
    project_path: str = ""
    milestone: Optional[str] = None  # default: the project's first milestone
    deadline_day: Optional[int] = None
    target: Optional[float] = Field(default=None, gt=0.0, lt=1.0)
    levers_off: list[str] = []
    lever_prices: dict[str, float] = {}
    delay_cost: Optional[DelayCostOverride] = None
    activity_delays: dict[str, Annotated[int, Field(ge=0, le=60)]] = Field(default_factory=dict, max_length=30)
    documents: list[dict[str, Any]] = []
    analyzers: list[str] = []  # default: the decision card (CARD)


class OverrideError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def _override_fact(s: ProjectState, kind: str, milestone: str, value: dict, fid: str) -> str:
    for f in s.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == kind and v.get("milestone") == milestone:
            f.value = {**v, **value}
            return f"fact {f.id} ({kind}) set to {f.value}"
    s.facts.append(Fact(id=fid, value={"kind": kind, "milestone": milestone, **value}, role="other",
                        authority="judge mode", source=SourceRef(doc_id=JUDGE_DOC, start=0, end=0,
                                                                 quote="judge-mode override (not project data)")))
    return f"fact {fid} ({kind}) added as a judge-mode override: {value}"


def apply_overrides(state: ProjectState, ov: JudgeOverrides) -> tuple[ProjectState, list[str]]:
    """-> (a deep copy with the overrides applied, what was applied). Raises OverrideError. Never mutates `state`."""
    s = state.model_copy(deep=True)
    problems: list[str] = []
    ms_ids = [m.id for m in s.milestones]
    ms = ov.milestone or (ms_ids[0] if ms_ids else None)
    if ms is None:
        problems.append("the project has no milestone")
    elif ms not in ms_ids:
        problems.append(f"unknown milestone {ms!r} (known: {', '.join(ms_ids)})")
    lever_ids = {lv.id for lv in s.levers}
    for lid in list(ov.levers_off) + list(ov.lever_prices):
        if lid not in lever_ids:
            problems.append(f"unknown lever {lid!r}")
    for lid, usd in ov.lever_prices.items():
        if usd < 0:
            problems.append(f"lever price for {lid} must be >= 0")
    activities = {activity.id: activity for activity in s.activities}
    for activity_id in ov.activity_delays:
        if activity_id not in activities:
            problems.append(f"unknown activity {activity_id!r}")
    docs = []
    known_docs = {d.doc_id for d in s.documents}
    for raw in ov.documents:
        try:
            d = Document.model_validate(raw)
        except Exception as e:  # noqa: BLE001
            problems.append(f"invalid document: {e}")
            continue
        if d.doc_id in known_docs:
            problems.append(f"document id {d.doc_id!r} already exists in the project")
        known_docs.add(d.doc_id)
        docs.append(d)
    if problems:
        raise OverrideError(problems)
    applied = []
    if ov.deadline_day is not None:
        m = next(x for x in s.milestones if x.id == ms)
        applied.append(f"{ms} required day {m.required_day} -> {ov.deadline_day}")
        m.required_day = int(ov.deadline_day)
    if ov.target is not None:
        applied.append(_override_fact(s, "reliability_target", ms, {"minimum": float(ov.target)},
                                      "F-JUDGE-RELIABILITY"))
    if ov.delay_cost is not None:
        val = {"usd_per_day": float(ov.delay_cost.usd_per_day)}
        if ov.delay_cost.cap_usd is not None:
            val["cap_usd"] = float(ov.delay_cost.cap_usd)
        applied.append(_override_fact(s, "delay_cost", ms, val, "F-JUDGE-DELAY-COST"))
    for activity_id, days in ov.activity_delays.items():
        if not days:
            continue
        activity = activities[activity_id]
        for duration in (activity.duration, *(mode.duration for mode in activity.modes)):
            duration.nominal_days += days
            if duration.outcomes is not None:
                duration.outcomes = [outcome + days for outcome in duration.outcomes]
        applied.append(f"{activity_id} hypothetical duration increased by {days} days")
    for lv in s.levers:
        if lv.id in ov.lever_prices:
            applied.append(f"lever {lv.id} price {lv.cost_usd:g} -> {ov.lever_prices[lv.id]:g} (schedule cleared)")
            lv.cost_usd = float(ov.lever_prices[lv.id])
            lv.cost_schedule = None
    off = set(ov.levers_off)
    if off:
        s.levers = [lv for lv in s.levers if lv.id not in off]
        for lv in s.levers:
            lv.excludes = [x for x in lv.excludes if x not in off]
        applied.append(f"levers switched off: {', '.join(sorted(off))}")
    if docs:
        s.documents = list(s.documents) + docs
        applied.append(f"documents injected: {', '.join(d.doc_id for d in docs)}")
    return s, applied


def run_card(state: ProjectState, names: tuple[str, ...] | list[str] = CARD) -> dict[str, dict]:
    """Each analyzer's Envelope (as a dict). An analyzer failure is a needs_human Envelope, never an exception."""
    from cpath import registry

    registry.load_plugins()
    out = {}
    for n in names:
        an = registry.ANALYZERS.get(n)
        try:
            if an is None:
                raise LookupError(f"analyzer {n!r} is not installed")
            out[n] = an.run(state).model_dump()
        except Exception as e:  # noqa: BLE001
            out[n] = Envelope(run_id="error", analyzer=n, result={}, confidence=0.0, needs_human=True,
                              reason=f"{type(e).__name__}: {e}").model_dump()
    return out


_BASE_LOCK = threading.Lock()
_BASE_CACHE: dict[tuple, dict] = {}


def baseline_card(project_file: Path, state: ProjectState) -> dict[str, dict]:
    """The unmodified card, cached per (project file, mtime) for this process."""
    key = (str(project_file), project_file.stat().st_mtime_ns)
    with _BASE_LOCK:
        if key not in _BASE_CACHE:
            _BASE_CACHE.clear()
            _BASE_CACHE[key] = run_card(state)
        return _BASE_CACHE[key]


def _flatten(obj: Any, prefix: str, out: dict) -> None:
    if isinstance(obj, dict):
        for k in sorted(obj, key=str):
            if k in IGNORED_KEYS or str(k).endswith("_ms"):
                continue
            _flatten(obj[k], f"{prefix}.{k}" if prefix else str(k), out)
    elif isinstance(obj, list) and obj and all(isinstance(x, (dict, list)) for x in obj):
        for i, x in enumerate(obj):
            _flatten(x, f"{prefix}.{i}", out)
    else:
        out[prefix] = obj


def diff_envelopes(before: dict[str, dict], after: dict[str, dict]) -> dict[str, dict]:
    """Per analyzer: every changed leaf value (path, before, after), most significant first (short paths)."""
    out = {}
    for name in sorted(set(before) | set(after)):
        a, b = {}, {}
        _flatten({k: v for k, v in (before.get(name) or {}).items() if k not in ("sources", "usage")}, "", a)
        _flatten({k: v for k, v in (after.get(name) or {}).items() if k not in ("sources", "usage")}, "", b)
        changed = []
        for p in sorted(set(a) | set(b), key=lambda x: (x.count("."), x)):
            if a.get(p, "<absent>") != b.get(p, "<absent>"):
                changed.append({"path": p, "before": a.get(p), "after": b.get(p),
                                "status": "added" if p not in a else "removed" if p not in b else "changed"})
        out[name] = {"n_changed": len(changed), "changed": changed[:MAX_CHANGES],
                     "truncated": len(changed) > MAX_CHANGES}
    return out


def recompute(ov: JudgeOverrides) -> dict:
    from cpath.runtime import service

    path = service.resolve_project(ov.project_path)
    base_state = service.load_state(ov.project_path)
    state, applied = apply_overrides(base_state, ov)
    names = tuple(ov.analyzers) if ov.analyzers else CARD
    after = run_card(state, names)
    base = baseline_card(path, base_state)
    before = {n: base[n] for n in names if n in base} if set(names) <= set(CARD) else run_card(base_state, names)
    return {**after, "overrides": ov.model_dump(), "applied": applied, "analyzers": list(names),
            "diff": diff_envelopes(before, after),
            "note": "computed on a deep copy of the project; no file was written"}


def _mentions(obj: Any, doc_id: str) -> bool:
    return f'"{doc_id}"' in json.dumps(obj, default=str)


def evidence_preview(document: dict, project_path: str = "") -> dict:
    """Evidence for one document (claims, conflicts, ambiguities it is part of) + which analyzer outputs change."""
    rec = recompute(JudgeOverrides(project_path=project_path, documents=[document]))
    doc_id = document.get("doc_id")
    ev = (rec.get("evidence") or {}).get("result") or {}
    claims = [c for c in ev.get("claims", []) if (c.get("source") or {}).get("doc_id") == doc_id]
    return {"document": document, "claims": claims,
            "conflicts": [c for c in ev.get("conflicts", []) if _mentions(c, doc_id)],
            "ambiguous": [c for c in ev.get("ambiguous", []) if _mentions(c, doc_id)],
            "changed_analyzers": sorted(n for n, d in rec["diff"].items() if d["n_changed"]),
            "diff": rec["diff"], "evidence_needs_human": (rec.get("evidence") or {}).get("needs_human"),
            "note": rec["note"]}


def samples(project_path: str = "") -> dict:
    """Prepared SYNTHETIC evidence emails for judge mode."""
    from cpath.project import ROOT
    from cpath.runtime import service

    out = []
    state = service.load_state(project_path)
    try:
        from cpath.demo import SCENE_SUBMITTAL, scene_email

        out.append({"id": "scene-cs-reply", "label": "SYNTHETIC (scripted demo email, Project Alpha)",
                    "applies_to_project": True,
                    "description": f"{SCENE_SUBMITTAL}'s vendor promises a submission date (demo scene 'days')",
                    "document": scene_email(state)})
    except Exception as e:  # noqa: BLE001
        out.append({"id": "scene-cs-reply", "label": "unavailable", "applies_to_project": False,
                    "description": f"demo scene email unavailable: {type(e).__name__}: {e}", "document": None})
    fx = ROOT / "tests" / "fixtures" / "evidence"
    for f in sorted(fx.glob("*.json")) if fx.exists() else []:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for d in data.get("documents") or []:
            out.append({"id": f"{f.stem}:{d.get('doc_id')}",
                        "label": "SYNTHETIC evidence-compiler test fixture (" + str(data.get("_label", "")) + ")",
                        "applies_to_project": False,
                        "description": (f"phenomenon '{f.stem}' from tests/fixtures/evidence/{f.name}; written for "
                                        f"another synthetic project (day 0 {data.get('day0')}), so it may not "
                                        f"change Project Alpha's numbers"),
                        "document": d})
    return {"samples": out, "label": "synthetic: every sample is invented test/demo data"}
