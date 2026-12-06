"""Plug-in registries: FROZEN for Phase A. Only H1 edits this file.

Every later module plugs in by creating a file and calling one register_* function at import time.
`load_plugins()` imports every module in the plugin packages, so registering = existing.
"""
from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol

from cpath.schemas import Envelope, JobProgram, ProjectState, Verdict

# --------------------------------------------------------------------------- analyzers


class Analyzer(Protocol):
    name: str
    description: str  # shown to other agents as the MCP tool description
    needs: set[str]  # data the project must have, e.g. {"durations.outcomes"}; empty = always runs

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope: ...


ANALYZERS: dict[str, Analyzer] = {}


def register_analyzer(analyzer: Analyzer) -> Analyzer:
    ANALYZERS[analyzer.name] = analyzer
    return analyzer


def has_need(state: ProjectState, need: str) -> bool:
    if need == "durations.outcomes":
        return any(a.duration.outcomes for a in state.activities)
    if need == "questions":
        return bool(state.questions)
    if need == "facts.alternatives":
        return any(f.alternatives for f in state.facts)
    if need == "levers":
        return bool(state.levers)
    if need == "submittals":
        return bool(state.submittals)
    raise KeyError(f"unknown need {need!r}: add it here (H1) when a module needs it")


def applicable_analyzers(state: ProjectState) -> list[Analyzer]:
    return [a for a in ANALYZERS.values() if all(has_need(state, n) for n in a.needs)]


# --------------------------------------------------------------------------- primitive checkers

# check(primitive, state, plan_result_dict) -> Verdict. Written WITHOUT importing the solver.
Checker = Callable[[object, ProjectState, dict], Verdict]
CHECKERS: dict[str, Checker] = {}


def register_checker(primitive_type: str, fn: Checker) -> Checker:
    CHECKERS[primitive_type] = fn
    return fn


# --------------------------------------------------------------------------- event kinds

EVENT_KINDS: dict[str, str] = {}  # kind -> one-line description


def register_event_kind(kind: str, description: str) -> None:
    EVENT_KINDS[kind] = description


for _k, _d in {
    "email_received": "a new email arrived (payload: document)",
    "submittal_reply": "a vendor replied to a chase (payload: submittal_id, new_status, document)",
    "approval_given": "a human approved an action (payload: action_id, plan_hash, approved_by)",
    "approval_revoked": "an approval was withdrawn (payload: action_id)",
    "tool_failed": "an external tool call failed (payload: tool, error)",
    "restart": "the agent process restarted",
    "day_advanced": "simulated time moved forward (payload: day)",
}.items():
    register_event_kind(_k, _d)

# --------------------------------------------------------------------------- UI panels


@dataclass(order=True)
class Panel:
    order: int
    name: str = field(compare=False)
    analyzer: str = field(compare=False)  # panel renders only if this analyzer produced a result
    render: Callable[[Envelope, ProjectState], str] = field(compare=False)  # returns an HTML fragment


PANELS: list[Panel] = []


def register_panel(name: str, analyzer: str, render: Callable[[Envelope, ProjectState], str], order: int) -> None:
    PANELS.append(Panel(order=order, name=name, analyzer=analyzer, render=render))
    PANELS.sort()


# --------------------------------------------------------------------------- bench suites


class Suite(Protocol):
    name: str

    def run(self) -> list[Verdict]: ...


SUITES: dict[str, Suite] = {}


def register_suite(suite: Suite) -> Suite:
    SUITES[suite.name] = suite
    return suite


# --------------------------------------------------------------------------- discovery

PLUGIN_PACKAGES = ["cpath.analyzers", "cpath.checkers", "cpath.specialists", "cpath.ui.panels", "bench.suites"]


def load_plugins() -> None:
    for pkg_name in PLUGIN_PACKAGES:
        try:
            pkg = importlib.import_module(pkg_name)
        except ModuleNotFoundError:
            continue
        for mod in pkgutil.iter_modules(pkg.__path__):
            importlib.import_module(f"{pkg_name}.{mod.name}")
