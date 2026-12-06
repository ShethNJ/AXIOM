"""Status panel: required vs earliest date, Δ*, feasible badge, confidence, float of gated activities."""
from __future__ import annotations

from cpath import registry
from cpath.schemas import Envelope, ProjectState
from cpath.ui.common import (badge, esc, float_color, fmt_date, focus_milestone, num, panel, signed, table)


def render(env: Envelope, state: ProjectState) -> str:
    m = focus_milestone(env.result)
    if m is None:
        return panel("Status", "No milestone in diagnosis", "<p>The diagnose result has no milestones.</p>")
    req, earliest = int(m["required_day"]), int(m["earliest_day"])
    slip = int(m.get("slip_days", max(0, earliest - req)))
    feasible = bool(m.get("feasible", earliest <= req))
    late = slip > 0
    verdict = (f'{num("status.slip_days", slip, f"{slip} days late", cls="big red")}' if late
               else '<span class="big green">On time</span>')
    feas = badge("FEASIBLE", "green") if feasible else badge("INFEASIBLE as planned", "red")
    head = f"""
<div class="kpis">
  <div class="kpi"><div class="kpi-l">Required</div>
    <div class="kpi-v">{num("status.required_date", fmt_date(state, req))}</div>
    <div class="kpi-s">day {num("status.required_day", req)}</div></div>
  <div class="kpi"><div class="kpi-l">Earliest possible</div>
    <div class="kpi-v {'red' if late else 'green'}">{num("status.earliest_date", fmt_date(state, earliest))}</div>
    <div class="kpi-s">day {num("status.earliest_day", earliest)}</div></div>
  <div class="kpi"><div class="kpi-l">Δ* (slip)</div><div class="kpi-v">{verdict}</div>
    <div class="kpi-s">{feas} <span data-k="status.feasible" data-v="{'true' if feasible else 'false'}"></span></div></div>
  <div class="kpi"><div class="kpi-l">Confidence</div>
    <div class="kpi-v">{num("status.confidence", round(env.confidence, 2), f"{env.confidence:.0%}")}</div>
    <div class="kpi-s">deterministic engine</div></div>
</div>"""
    # float of every activity that a submittal gates (where chasing can matter)
    rows_by_id = {r["activity_id"]: r for r in env.result.get("schedule", [])}
    rows = []
    for s in state.submittals:
        r = rows_by_id.get(s.gates_activity)
        if r is None:
            continue
        tf = int(r["total_float"])
        rows.append([esc(s.gates_activity), esc(r.get("name", "")),
                     f'<span class="{float_color(tf)} strong">'
                     f'{num(f"float.{s.gates_activity}", tf, signed(tf) + " d")}</span>',
                     esc(s.id)])
    ftable = ""
    if rows:
        ftable = ("<h3>Total float of activities gated by submittals</h3>"
                  + table(["Activity", "Name", "Float", "Gated by"], rows, cls="compact"))
    return panel("Status", m.get("milestone_id", ""),
                 head + ftable,
                 subtitle="Negative float = this activity alone makes the milestone late.")


registry.register_panel("Status", "diagnose", render, 10)
