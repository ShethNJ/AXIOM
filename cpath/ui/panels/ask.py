"""Ask + Reserve panels (V2): which questions are worth asking, who not to chase, and expiring options."""
from __future__ import annotations

from cpath import registry
from cpath.schemas import Envelope, ProjectState
from cpath.ui.common import badge, esc, fmt_short, money, num, panel, table

REASON_TEXT = {
    "no_flip": ("no answer changes the plan", "grey"),
    "too_late": ("answer arrives too late", "amber"),
    "costs_more": ("costs more than it saves", "red"),
    "unsupported": ("cannot be valued", "red"),
}


def _decision_line(r: dict, state: ProjectState) -> str:
    d = r.get("decision") or {}
    choice = d.get("choice", "")
    color = {"act now": "blue", "ask": "green", "reserve+ask": "green", "wait": "amber"}.get(choice, "grey")
    extra = ""
    if d.get("question_id"):
        extra += f' · ask {num("ask.decision.question_id", d["question_id"])}'
    if d.get("reserve"):
        extra += f' · hold {num("ask.decision.reserve", d["reserve"], " + ".join(d["reserve"]))}'
    if d.get("lever_ids_now"):
        extra += f' · buy now {num("ask.decision.lever_ids_now", d["lever_ids_now"], " + ".join(d["lever_ids_now"]))}'
    if d.get("until_day") is not None:
        extra += f' · until {num("ask.decision.until_day", d["until_day"], fmt_short(state, d["until_day"]))}'
    return (f'<div class="plan"><div class="plan-l">Recommended now</div>'
            f'<div class="plan-v">{badge(choice.upper(), color)}{extra}</div>'
            f'<div class="plan-k">expected cost <span class="big green">'
            f'{num("ask.decision.value", d.get("value"), money(d.get("value")))}</span>'
            f' · saves {num("ask.decision.saving_vs_act", d.get("saving_vs_act"), money(d.get("saving_vs_act")))}'
            f' against acting now</div></div>')


def render_ask(env: Envelope, state: ProjectState) -> str:
    r = env.result
    rows = []
    for q in r.get("ask") or []:
        qid = q["question_id"]
        net = q.get("net_value") or 0.0
        then = "; ".join(f'{p["answer"]}: buy {" + ".join(p["then_buy"]) or "nothing"}' for p in q.get("then") or [])
        how = []
        if q.get("commit_now"):
            how.append("buy now " + " + ".join(q["commit_now"]))
        if q.get("reserve"):
            how.append("hold " + " + ".join(q["reserve"]))
        rows.append([
            num(f"ask.{qid}.rank", q.get("rank")),
            f'<b>{esc(qid)}</b><div class="small">{esc(q.get("owner_role"))} · about {esc(q.get("latent"))} · '
            f'{esc(q.get("reliability"))} answer</div>',
            num(f"ask.{qid}.cost_usd", q.get("cost_usd"), money(q.get("cost_usd"))),
            f'{num(f"ask.{qid}.delay_days", q.get("delay_days"))} d → '
            f'{num(f"ask.{qid}.answer_day", q.get("answer_day"), fmt_short(state, q.get("answer_day")))}',
            num(f"ask.{qid}.Q_ask", q.get("Q_ask"), money(q.get("Q_ask")))
            + (f'<div class="small">{esc(", ".join(how))}</div>' if how else ""),
            f'<span class="strong {"green" if net > 0 else "red"}">'
            f'{num(f"ask.{qid}.net_value", net, money(net))}</span>'
            + (f'<div class="reason">{esc(then)}</div>' if net > 0 and then else ""),
        ])
    act = r.get("act") or {}
    head = (f'<div class="small">Acting now costs {num("ask.act.value", act.get("value"), money(act.get("value")))} '
            f'({esc(" + ".join(act.get("lever_ids") or []) or "do nothing")}); doing nothing '
            f'{num("ask.act.nothing", act.get("nothing"), money(act.get("nothing")))} expected; delay cost '
            f'{num("ask.delay_cost_usd_per_day", r.get("delay_cost_usd_per_day"), money(r.get("delay_cost_usd_per_day")))}'
            f'/day at {num("ask.milestone_id", r.get("milestone_id"))}.</div>')
    b = r.get("belief") or {}
    if b:
        head += (f'<div class="small">Belief: {esc(b.get("method"))} over '
                 f'{num("ask.belief.scenarios", b.get("scenarios"))} scenarios; purchases execute '
                 f'{num("ask.approval_latency_days", r.get("approval_latency_days"))} day(s) after approval; '
                 f'decisions until day {num("ask.horizon_day", r.get("horizon_day"))}.</div>')
    ts = r.get("two_step") or None
    if ts:
        head += (f'<div class="small">Two-step lookahead (for reference): '
                 f'{num("ask.two_step.value", ts.get("value"), money(ts.get("value")))} expected.</div>')
    tbl = table(["#", "Question", "Cost", "Answer", "Expected cost if asked", "Net value"], rows, cls="levers")
    dc_rows = []
    for d in r.get("dont_chase") or []:
        txt, color = REASON_TEXT.get(d.get("reason"), (d.get("reason"), "grey"))
        qid = d.get("question_id")
        dc_rows.append([f"<b>{esc(qid)}</b>",
                        badge(txt, color) + f' <span class="small">{num(f"ask.dont_chase.{qid}.reason", d.get("reason"))}</span>',
                        num(f"ask.dont_chase.{qid}.number", d.get("number")),
                        f'<div class="reason">{esc(d.get("detail"))}</div>'])
    dc = ("<h3>Don't chase</h3>" + table(["Question", "Why not", "Number", "Detail"], dc_rows)) if dc_rows else ""
    chase = ""
    c = r.get("chase")
    if c:
        chase = (f'<div class="small">Chasing under your policy <b>{esc(c.get("policy"))}</b>: '
                 f'{num("ask.chase.contacts_made", c.get("contacts_made"))} contacts, '
                 f'{num("ask.chase.contacts_could_change_plan", c.get("contacts_could_change_plan"))} could change the plan, '
                 f'{num("ask.chase.contacts_avoidable_under_recommended", c.get("contacts_avoidable_under_recommended"))} '
                 f'avoidable under {esc(c.get("recommended_policy"))}. {esc(c.get("note"))}</div>')
    return panel("Ask", "what to find out before spending", _decision_line(r, state) + head + tbl + dc + chase,
                 subtitle="Net value = expected cost of acting now − expected cost of asking first (incl. the "
                          "question's cost), over the joint belief of every uncertain duration and factor.")


def render_reserve(env: Envelope, state: ProjectState) -> str:
    r = env.result
    rows = []
    for e in r.get("expiring") or []:
        lid = e["lever_id"]
        rv = e.get("reservation_value_usd")
        rows.append([
            f'<b>{esc(e.get("name"))}</b><div class="small">{esc(lid)}</div>'
            + (badge("reserve now", "green") if e.get("reserve_recommended") else ""),
            f'{num(f"reserve.{lid}.valid_until_day", e.get("valid_until_day"), fmt_short(state, e.get("valid_until_day")))}'
            f' ({num(f"reserve.{lid}.days_left", e.get("days_left"))} d left)',
            num(f"reserve.{lid}.price_now", e.get("price_now"), money(e.get("price_now"))),
            (num(f"reserve.{lid}.reservation_cost_usd", e.get("reservation_cost_usd"), money(e.get("reservation_cost_usd")))
             + f' / {num(f"reserve.{lid}.hold_days", e.get("hold_days"))} d') if e.get("reservation_cost_usd") is not None
            else "no hold offered",
            num(f"reserve.{lid}.reservation_value_usd", rv, money(rv)) if rv is not None else "—",
        ])
    exp = table(["Expiring option", "Book by", "Price now", "Hold cost", "Value of holding"], rows) if rows else \
        '<div class="small">No expiring options.</div>'
    cmp_rows = []
    for i, c in enumerate(r.get("comparison") or []):
        cmp_rows.append([
            f'<b>{esc(c["option"])}</b>' + (" " + badge("chosen", "green") if c.get("chosen") else ""),
            esc(c.get("detail")),
            num(f"reserve.compare.{c['option'].replace(' ', '_')}", c.get("value"), money(c.get("value"))),
        ])
    cmp = table(["Choice", "How", "Expected cost"], cmp_rows, cls="levers")
    return panel("Reserve", "keep an option open while you find out", exp + "<h3>Act · ask · reserve+ask · wait</h3>" + cmp,
                 subtitle="Expected cost = spend + probability-weighted delay cost; a hold is sunk, not credited.")


registry.register_panel("Ask", "ask", render_ask, 40)
registry.register_panel("Reserve", "ask", render_reserve, 41)
