"""Verify panel (F3, demo property 11): which facts can change today's decision, and which cannot (skipped).

Every number on screen is tagged data-k (prefix "verify.") with the value from the verify Envelope.result.
"""
from __future__ import annotations

from cpath import registry
from cpath.schemas import Envelope, ProjectState
from cpath.ui.common import badge, esc, money, num, panel, table


def _fact_cell(x: dict) -> str:
    q = (x.get("source") or {}).get("quote") or x.get("quote") or ""
    kind = {"outcomes": f"uncertain duration of {x.get('subject')}", "factor": f"shared risk factor {x.get('subject')}",
            "alternatives": "ambiguous reading", "evidence_claim": "ambiguous claim (evidence compiler)"}.get(
        x["kind"], x["kind"])
    return (f'<b>{esc(x["fact_id"])}</b><div class="small">{esc(kind)}</div>'
            + (f'<div class="reason">“{esc(q)}”</div>' if q else ""))


def _readings_cell(x: dict) -> str:
    fid = x["fact_id"]
    parts = []
    for i, r in enumerate(x.get("readings") or []):
        pct = f"{r['probability']:.0%}"
        parts.append(f'{esc(r["label"])} '
                     f'({num(f"verify.fact.{fid}.reading.{i}.probability", r["probability"], pct)})'
                     f': regret {num(f"verify.fact.{fid}.reading.{i}.regret_usd", r["regret_usd"], money(r["regret_usd"]))}')
    return '<div class="small">' + "<br>".join(parts) + "</div>"


def _method_cell(x: dict) -> str:
    fid = x["fact_id"]
    b = x.get("best_method")
    if not b:
        others = [m for m in x.get("methods") or [] if m["level"] != "code"]
        txt = "; ".join(f'{m["method"]} net {money(m["net_usd"])}' for m in others) or "none on record"
        return f'<div class="small">{esc(txt)}</div>'
    how = []
    if b.get("commit_now"):
        how.append("buy now " + " + ".join(b["commit_now"]))
    if b.get("reserve"):
        how.append("hold " + " + ".join(b["reserve"]))
    return (f'<b>{num(f"verify.fact.{fid}.best_method", b["method"])}</b>'
            f'<div class="small">costs {num(f"verify.fact.{fid}.best_method.cost_usd", b["cost_usd"], money(b["cost_usd"]))}'
            f', answer in {num(f"verify.fact.{fid}.best_method.delay_days", b["delay_days"])} d'
            f'{" (" + esc(", ".join(how)) + ")" if how else ""}; worth '
            f'{num(f"verify.fact.{fid}.best_method.evsi_usd", b["evsi_usd"], money(b["evsi_usd"]))} if free and instant, '
            f'waiting costs {num(f"verify.fact.{fid}.best_method.delay_cost_usd", b["delay_cost_usd"], money(b["delay_cost_usd"]))}'
            f'; net <span class="strong green">'
            f'{num(f"verify.fact.{fid}.best_method.net_usd", b["net_usd"], money(b["net_usd"]))}</span></div>'
            + (f'<div class="small">synthetic: {esc(b.get("note"))}</div>' if b.get("synthetic") else ""))


def render(env: Envelope, state: ProjectState) -> str:
    r = env.result
    if r.get("status") != "ok":
        return panel("Verify", "which facts are worth checking",
                     f'<div class="small">{esc(r.get("reason") or "not available")}</div>')
    c = r.get("counts") or {}
    items = r.get("items") or []
    crit = [x for x in items if x.get("can_change_decision")]
    amb = [x for x in items if not x.get("can_change_decision")]
    plan = r.get("todays_plan") or {}

    head = (f'<div class="plan"><div class="plan-l">Today\'s decision</div>'
            f'<div class="plan-v">buy {num("verify.todays_plan.lever_ids", plan.get("lever_ids"), " + ".join(plan.get("lever_ids") or []) or "nothing")}</div>'
            f'<div class="plan-k">expected cost '
            f'{num("verify.todays_plan.expected_loss_usd", plan.get("expected_loss_usd"), money(plan.get("expected_loss_usd")))}'
            f' · a fact matters only if one of its readings would change this plan (EVPI &gt; '
            f'{num("verify.threshold_usd", r.get("threshold_usd"), money(r.get("threshold_usd")) if (r.get("threshold_usd") or 0) >= 1 else "$0")})'
            f'</div></div>')

    rows = []
    for x in crit:
        fid = x["fact_id"]
        rows.append([_fact_cell(x),
                     f'<span class="strong">{num(f"verify.fact.{fid}.evpi_usd", x["evpi_usd"], money(x["evpi_usd"]))}</span>',
                     _readings_cell(x), _method_cell(x),
                     num(f"verify.fact.{fid}.status", x["status"])])
    crit_html = (f'<h3>{num("verify.critical_count", c.get("critical"))} facts can change today\'s decision: status</h3>'
                 + table(["Fact", "Value of knowing (EVPI)", "Readings", "Best verification", "Status"], rows,
                         cls="levers"))

    arows = []
    for x in amb:
        fid = x["fact_id"]
        arows.append([_fact_cell(x),
                      num(f"verify.fact.{fid}.evpi_usd", x["evpi_usd"], money(x["evpi_usd"])),
                      _readings_cell(x),
                      f'{badge("skipped", "grey")} <span class="small">'
                      f'{num(f"verify.fact.{fid}.status", x["status"], "")}</span>'
                      f'<div class="reason">{esc(x.get("reason"))}</div>'])
    singles = [s for s in r.get("single_reading") or [] if not s.get("verified")]
    slist = ", ".join(esc(s["fact_id"]) + " " + num("verify.single." + s["fact_id"] + ".evpi_usd", s["evpi_usd"],
                                                    money(s["evpi_usd"])) for s in singles)
    skip_html = (f'<h3>{num("verify.skipped_count", c.get("skipped"))} ambiguous or unverified facts cannot: '
                 f'skipped</h3>'
                 f'<div class="small">{num("verify.skipped_ambiguous_count", c.get("skipped_ambiguous"))} have more '
                 f'than one reading but every reading leads to the same plan; '
                 f'{num("verify.skipped_single_count", c.get("skipped_single_reading"))} have a single reading on '
                 f'record (EVPI $0 under the model, which is not proof they are right).</div>'
                 + table(["Fact", "EVPI", "Readings", "Why skipped"], arows)
                 + f'<details><summary class="small">single-reading facts ({len(singles)})</summary>'
                   f'<div class="small">{slist}</div></details>')

    a = r.get("allocation") or {}
    alloc = (f'<div class="small">Verification spend (greedy by net value per dollar, no budget cap): '
             f'{num("verify.allocation.spent_usd", a.get("spent_usd"), money(a.get("spent_usd")))} for a net '
             f'{num("verify.allocation.net_value_usd", a.get("net_value_usd"), money(a.get("net_value_usd")))}'
             f' ({esc("; ".join(p["fact_id"] + ": " + " + ".join(p["methods"]) for p in a.get("plan") or []) or "nothing worth buying")}).</div>')
    md = r.get("mandatory") or {}
    req = plan.get("required_verifications") or []
    mand = (f'<div class="small">Mandatory floor: '
            f'{num("verify.mandatory.flagged_count", len(md.get("flagged") or []))} fact(s) flagged mandatory in the '
            f'data; today\'s plan needs {num("verify.mandatory.required_count", len(req))} more verification(s) '
            f'before it can be bought. '
            f'{num("verify.mandatory.suggested_count", len(md.get("suggested_not_flagged") or []))} fact(s) look like '
            f'mandatory categories (submittal status, contract dates, LDs) but are not flagged: reported, not '
            f'enforced.</div>')
    b = r.get("belief") or {}
    foot = (f'<div class="small">Belief: {esc(b.get("method"))} over '
            f'{num("verify.belief.scenarios", b.get("scenarios"))} scenarios; same loss as Risk and Ask (spend + '
            f'expected delay cost). Model re-read and sender-confirmation accuracies are synthetic.</div>')
    return panel("Verify", "which facts are worth checking before acting", head + crit_html + skip_html + alloc + mand
                 + foot,
                 subtitle="EVPI = expected saving if you knew which reading is true before buying, against today's "
                          "plan. Net value of a check = that saving from its answer − its cost − the cost of waiting.")


registry.register_panel("Verify", "verify", render, 45)
