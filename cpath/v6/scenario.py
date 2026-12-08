"""Flagship scenario sessions (Project Alpha): isolated, resettable copies of the demo project with typed
parameter modifications, for the interactive math views. Sessions are in-memory (process-local), bounded in number,
and never touch the project files or other sessions. Every modification is validated and recorded."""
from __future__ import annotations

import threading
import time
import uuid
from typing import Optional

from pydantic import BaseModel, Field

from cpath.schemas import ProjectState

MAX_SESSIONS = 64
_LOCK = threading.Lock()
_SESSIONS: dict[str, dict] = {}


class Modification(BaseModel):
    """One typed change. kind: activity_duration {activity, days} | lever_cost {lever, usd} |
    required_day {milestone, day} | remove_lever {lever} | today {day}."""

    kind: str = Field(pattern=r"^(activity_duration|lever_cost|required_day|remove_lever|today)$")
    activity: str = ""
    lever: str = ""
    milestone: str = ""
    days: Optional[int] = Field(default=None, ge=0, le=2000)
    day: Optional[int] = Field(default=None, ge=0, le=2000)
    usd: Optional[float] = Field(default=None, ge=0, le=10_000_000, allow_inf_nan=False)


def _alpha() -> ProjectState:
    from cpath.project import load_project

    return load_project()


def describe() -> dict:
    s = _alpha()
    return {"project_id": s.project_id, "name": s.name, "today": s.today,
            "milestones": [{"id": m.id, "name": m.name, "required_day": m.required_day} for m in s.milestones],
            "activities": [{"id": a.id, "name": a.name, "nominal_days": a.duration.nominal_days,
                            "uncertain": bool(a.duration.outcomes)} for a in s.activities],
            "levers": [{"id": lv.id, "name": lv.name, "target": lv.target, "effect_days": lv.effect_days,
                        "cost_usd": lv.cost_usd, "valid_until_day": lv.valid_until_day} for lv in s.levers],
            "questions": [{"id": q.id, "cost_usd": q.cost_usd} for q in s.questions],
            "label": "Project Alpha: a synthetic data-center build (Hall 2 energization). Not a real project."}


def create() -> dict:
    sid = "S-" + uuid.uuid4().hex[:12]
    with _LOCK:
        if len(_SESSIONS) >= MAX_SESSIONS:
            oldest = min(_SESSIONS, key=lambda k: _SESSIONS[k]["touched"])
            _SESSIONS.pop(oldest)
        _SESSIONS[sid] = {"state": _alpha(), "mods": [], "created": time.time(), "touched": time.time()}
    return view(sid)


def _get(sid: str) -> dict:
    s = _SESSIONS.get(sid)
    if s is None:
        raise KeyError(f"unknown scenario session {sid}")
    s["touched"] = time.time()
    return s


def state(sid: Optional[str]) -> ProjectState:
    if not sid:
        return _alpha()
    with _LOCK:
        return _get(sid)["state"].model_copy(deep=True)


def view(sid: str) -> dict:
    with _LOCK:
        s = _get(sid)
        st = s["state"]
        return {"session_id": sid, "modifications": list(s["mods"]), "today": st.today,
                "milestones": [{"id": m.id, "required_day": m.required_day} for m in st.milestones],
                "levers": [{"id": lv.id, "cost_usd": lv.cost_usd} for lv in st.levers],
                "label": "isolated scenario session (in-memory; reset restores Project Alpha)"}


def reset(sid: str) -> dict:
    with _LOCK:
        s = _get(sid)
        s["state"], s["mods"] = _alpha(), []
    return view(sid)


def modify(sid: str, mods: list[dict]) -> dict:
    parsed = [Modification.model_validate(m) for m in mods]
    with _LOCK:
        s = _get(sid)
        st = s["state"].model_copy(deep=True)
        for mod in parsed:
            if mod.kind == "activity_duration":
                a = next((x for x in st.activities if x.id == mod.activity), None)
                if a is None or mod.days is None or mod.days < 1:
                    raise ValueError("activity_duration needs a known activity and days >= 1")
                shift = mod.days - a.duration.nominal_days
                a.duration.nominal_days = mod.days
                if a.duration.outcomes:
                    a.duration.outcomes = [max(1, o + shift) for o in a.duration.outcomes]
            elif mod.kind == "lever_cost":
                lv = next((x for x in st.levers if x.id == mod.lever), None)
                if lv is None or mod.usd is None:
                    raise ValueError("lever_cost needs a known lever and usd")
                lv.cost_usd, lv.cost_schedule = float(mod.usd), None
            elif mod.kind == "remove_lever":
                if not any(x.id == mod.lever for x in st.levers):
                    raise ValueError("unknown lever")
                st.levers = [x for x in st.levers if x.id != mod.lever]
            elif mod.kind == "required_day":
                if mod.day is None or not any(m.id == mod.milestone for m in st.milestones):
                    raise ValueError("required_day needs a known milestone and day")
                st.milestones = [m.model_copy(update={"required_day": mod.day, "fact_ids": []})
                                 if m.id == mod.milestone else m for m in st.milestones]
            elif mod.kind == "today":
                if mod.day is None:
                    raise ValueError("today needs day")
                st.today = mod.day
        s["state"] = st
        s["mods"] += [m.model_dump(exclude_defaults=True) for m in parsed]
    return view(sid)
