"""Small HTML helpers shared by the Decision Card panels (W-F).

Every number a panel shows goes through `num(...)`, which tags it with a data attribute.
render_page() collects those tags into the `displayed-numbers` JSON block, so `cpath.demo --verify`
can compare exactly what is on screen against the envelopes and DEMO_SPEC.
"""
from __future__ import annotations

import html
import json
from datetime import date, timedelta
from typing import Any, Iterable

from cpath.schemas import Envelope, ProjectState

FOCUS_MILESTONE = "ENERGIZE-H2"


def esc(x: Any) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def num(key: str, value: Any, text: Any = None, cls: str = "") -> str:
    """An on-screen value, tagged for re-extraction. `text` is what the reader sees (default: value)."""
    shown = value if text is None else text
    payload = esc(json.dumps(value, sort_keys=True, default=str))
    c = f' class="{esc(cls)}"' if cls else ""
    return f'<span{c} data-k="{esc(key)}" data-v="{payload}">{esc(shown)}</span>'


def day_to_date(state: ProjectState, day: int) -> date:
    return date.fromisoformat(state.day0_date) + timedelta(days=int(day))


def fmt_date(state: ProjectState, day: int) -> str:
    d = day_to_date(state, day)
    return f"{d.day} {d.strftime('%B %Y')}"


def fmt_short(state: ProjectState, day: int) -> str:
    d = day_to_date(state, day)
    return f"{d.day} {d.strftime('%b %Y')}"


def money(x: float | int | None) -> str:
    if x is None:
        return "—"
    return f"${x:,.0f}"


def signed(n: int) -> str:
    return f"+{n}" if n > 0 else (f"−{abs(n)}" if n < 0 else "0")


def badge(text: str, color: str) -> str:
    """color in {red, amber, green, grey, blue}."""
    return f'<span class="badge b-{esc(color)}">{esc(text)}</span>'


def float_color(f: int) -> str:
    if f < 0:
        return "red"
    if f <= 5:
        return "amber"
    return "green"


def g(obj: Any, *keys: str, default: Any = None) -> Any:
    """Get the first present key from a dict (tolerant of field-name drift in result dicts)."""
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k] is not None:
                return obj[k]
    return default


def focus_milestone(result: dict, milestone_id: str = FOCUS_MILESTONE) -> dict | None:
    ms = result.get("milestones") or []
    for m in ms:
        if m.get("milestone_id") == milestone_id:
            return m
    return ms[0] if ms else None


def activity_name(state: ProjectState, act_id: str) -> str:
    try:
        return state.activity(act_id).name
    except StopIteration:
        return act_id


def node_activity(node: str) -> str | None:
    if node == "Z":
        return None
    for suf in (".s", ".f"):
        if node.endswith(suf):
            return node[: -len(suf)]
    return node


def chain_activities(constraints: Iterable[dict]) -> list[str]:
    out: list[str] = []
    for c in constraints:
        for node in (c.get("frm"), c.get("to")):
            a = node_activity(node or "Z")
            if a and a not in out:
                out.append(a)
    return out


def checks_matching(env: Envelope, *needles: str) -> list:
    return [v for v in env.checks if any(n in v.check.lower() for n in needles)]


def table(headers: list[str], rows: list[list[str]], cls: str = "") -> str:
    """rows are already-escaped HTML cells."""
    h = "".join(f"<th>{esc(x)}</th>" for x in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    c = f' class="{esc(cls)}"' if cls else ""
    return f"<table{c}><thead><tr>{h}</tr></thead><tbody>{body}</tbody></table>"


def panel(name: str, title: str, body: str, subtitle: str = "") -> str:
    sub = f'<div class="panel-sub">{esc(subtitle)}</div>' if subtitle else ""
    return (f'<section class="panel" id="panel-{esc(name.lower())}">'
            f'<h2><span class="panel-name">{esc(name)}</span> {esc(title)}</h2>{sub}{body}</section>')


def quote_block(state: ProjectState, src: dict) -> str:
    """Show a source quote with its doc id; mark it if the quote does not match the document span."""
    from cpath.project import quote_ok
    from cpath.schemas import SourceRef

    try:
        ok = quote_ok(state, SourceRef.model_validate(src))
    except Exception:  # noqa: BLE001
        ok = False
    mark = "" if ok else ' <span class="badge b-red">quote not found in source</span>'
    return (f'<blockquote class="q">“{esc(src.get("quote", ""))}”'
            f'<cite>{esc(src.get("doc_id", "?"))} [{esc(src.get("start"))}:{esc(src.get("end"))}]</cite>{mark}</blockquote>')
