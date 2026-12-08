"""Validation shared by the v6 mission transport entry points."""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import ParamSpec, TypeVar

from cpath.project import ROOT
from cpath.runtime.service import resolve_project

_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
_EVENTS = {"document_ingested", "supplier_delay", "option_expired", "tool_failed", "restart", "day_advanced",
           "question_answered"}
_PRIVATE_DIRS = {"var", ".git", ".aws", ".agents", ".codex", "answers", "heldout", "held-out"}

P = ParamSpec("P")
T = TypeVar("T")


class MissionUnavailable(RuntimeError):
    """This checkout does not have the requested mission facade implementation."""


def call(fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    try:
        return fn(*args, **kwargs)
    except NotImplementedError as error:
        raise MissionUnavailable("mission service is unavailable in this checkout") from error
    except ImportError as error:
        if error.name not in {"cpath.v6", "cpath.v6.conductor", "cpath.v6.meta"}:
            raise
        raise MissionUnavailable("mission service is unavailable in this checkout") from error


def plain_id(value: str) -> str:
    if not _NAME.fullmatch(value) or value in {".", ".."}:
        raise ValueError("mission id must be a simple name (letters, digits, _ . -)")
    return value


def public_project(value: str) -> str:
    if not value:
        return value
    path = resolve_project(value).relative_to(ROOT)
    if any(part.lower() in _PRIVATE_DIRS or part.lower().startswith("sealed") for part in path.parts):
        raise ValueError("project_path must refer to an accessible project fixture")
    return path.as_posix()


def event_kind(kind: str) -> str:
    if kind not in _EVENTS:
        raise ValueError("unsupported mission event kind; human decisions use the human channel")
    return kind
