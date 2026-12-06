"""Act panel: Kaya's chase job: who was chased (with approvals), who is at risk, who was skipped and why."""
from __future__ import annotations

import json

from cpath import registry
from cpath.schemas import Envelope, ProjectState
from cpath.ui.common import badge, esc, float_color, g, num, panel, signed, table


def _sid(item) -> str:
    if isinstance(item, str):
        return item
    return str(g(item, "submittal_id", "id", "submittal", default="?"))


def _submittal(state: ProjectState, sid: str):
    return next((s for s in state.submittals if s.id == sid), None)


def _sent_state(item: dict) -> tuple[str, str]:
    raw = str(g(item, "state", "status", "action_status", default="")).lower()
    sent = g(item, "sent")
    if sent is True or raw in {"sent", "delivered", "done"}:
        return "sent", "green"
    if raw in {"invalidated", "revoked"}:
        return "approval invalidated", "red"
    if "approv" in raw or raw in {"waiting", "waiting_approval", "pending", "drafted", "draft"} or sent is False:
        return "awaiting approval", "amber"
    return (raw or "drafted"), "grey"


def render(env: Envelope, state: ProjectState) -> str:
    r = env.result
    chased = r.get("chased") or []
    skipped = r.get("skipped") or []
    at_risk_ids: list[str] = []
    rows = []
    for it in chased:
        d = it if isinstance(it, dict) else {}
        sid = _sid(it)
        sub = _submittal(state, sid)
        vendor = g(d, "vendor", default=sub.vendor if sub else "")
        late = g(d, "days_late", "late_days")
        if late is None and sub is not None:
            late = state.today - sub.due_day
        fl = g(d, "float", "total_float", "float_days")
        risk = g(d, "at_risk", "risk")
        if risk is None and fl is not None:
            risk = int(fl) <= 5
        if risk:
            at_risk_ids.append(sid)
        st, col = _sent_state(d)
        reason = g(d, "reason", "why", default="")
        fl_html = (f'<span class="strong {float_color(int(fl))}">{num(f"act.float.{sid}", int(fl), signed(int(fl)) + " d")}</span>'
                   if fl is not None else "—")
        rows.append([f'<b>{esc(sid)}</b><div class="small">{esc(sub.title if sub else "")}</div>',
                     esc(vendor),
                     num(f"act.days_late.{sid}", late) if late is not None else "—",
                     (badge("AT RISK", "red") if risk else badge("cannot change the plan", "grey"))
                     + (f'<div class="reason">{esc(reason)}</div>' if reason else ""),
                     fl_html,
                     badge(st, col)])
    chased_ids = [_sid(x) for x in chased]
    tbl = table(["Submittal", "Vendor", "Days late", "Schedule risk", "Float", "Chase email"], rows, cls="chase")

    srows = []
    for it in skipped:
        d = it if isinstance(it, dict) else {}
        srows.append([f"<b>{esc(_sid(it))}</b>", esc(g(d, "reason", "why", default=""))])
    skipped_ids = [_sid(x) for x in skipped]
    stbl = ("<h3>Not chased (rule applied as written)</h3>" + table(["Submittal", "Reason"], srows, cls="compact")
            if srows else "")

    arc = r.get("at_risk_count", len(at_risk_ids))
    contacts = r.get("contacts_made", 0)
    outbox = g(r, "outbox_count", "outbox", default=contacts)
    if isinstance(outbox, list):
        outbox = len(outbox)
    inval = r.get("invalidated_approvals") or []
    inval_n = len(inval) if isinstance(inval, list) else int(inval or 0)
    kpis = f"""
<div class="kpis">
  <div class="kpi"><div class="kpi-l">Chased</div><div class="kpi-v">{num("act.chased_count", len(chased_ids))}</div>
    <div class="kpi-s">{num("act.chased", sorted(chased_ids), ", ".join(chased_ids))}</div></div>
  <div class="kpi"><div class="kpi-l">Put energization at risk</div>
    <div class="kpi-v red">{num("act.at_risk_count", int(arc))}</div>
    <div class="kpi-s">{num("act.at_risk", sorted(at_risk_ids), ", ".join(at_risk_ids))}</div></div>
  <div class="kpi"><div class="kpi-l">Outbox</div><div class="kpi-v">{num("act.outbox_count", int(outbox))}</div>
    <div class="kpi-s">messages sent after approval</div></div>
  <div class="kpi"><div class="kpi-l">Approvals invalidated</div>
    <div class="kpi-v">{num("act.invalidated_approvals", inval_n)}</div>
    <div class="kpi-s">plan hash changed → re-approve</div></div>
</div><span data-k="act.skipped" data-v="{esc(json.dumps(sorted(skipped_ids)))}"></span>"""
    inval_html = ""
    if isinstance(inval, list) and inval:
        items = "".join(
            f'<li>{badge("not executed", "red")} approval by {esc(x.get("approved_by", "?"))} for plan '
            f'<code>{esc(str(x.get("plan_hash", ""))[:10])}</code>: {esc(x.get("reason", ""))}</li>'
            for x in inval if isinstance(x, dict))
        cur = r.get("plan_hash")
        inval_html = (f'<div class="rec"><div class="rec-l">Stale approvals (plan changed before sending)</div>'
                      f'<ul>{items}</ul>'
                      + (f'<div class="small">Emails went out only under the current plan '
                         f'<code>{esc(str(cur)[:10])}</code>.</div>' if cur else "") + '</div>')
    rec = r.get("recommendation")
    rec_html = f'<div class="rec"><div class="rec-l">Recommendation</div>{esc(rec)}</div>' if rec else ""
    return panel("Act", "“Chase every submittal more than a week late”",
                 kpis + inval_html + rec_html + tbl + stbl,
                 subtitle="Every overdue item is chased as instructed; the float decides which ones can move the date. "
                          "Nothing is sent without an approval bound to the plan hash.")


registry.register_panel("Act", "job:chase", render, 40)
