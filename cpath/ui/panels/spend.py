"""Spend panel: counterfactual lever table with ZERO-IMPACT badges, the cheapest certified plan, act-1 comparison."""
from __future__ import annotations

import json
from typing import Optional

from cpath import registry
from cpath.project import ROOT
from cpath.schemas import Envelope, ProjectState
from cpath.ui.common import badge, checks_matching, esc, fmt_short, g, money, num, panel, table

ACT1_PATH = ROOT / "demo" / "act1_cached.json"


def load_act1() -> dict | None:
    """The real cached general-model answer, or None while it is still PENDING / absent."""
    try:
        d = json.loads(ACT1_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or str(d.get("status") or "PENDING").strip().upper().startswith("PENDING"):
        return None
    if not g(d, "quote", "recommendation", "answer_excerpt", "answer"):
        return None  # never show an empty "general model" answer
    return d


def act1_agreement(d: dict, best_ids: set[str]) -> Optional[bool]:
    """Does the recorded answer recommend exactly the certified cheapest plan? Computed, never asserted by hand.
    None when the recording does not list its recommended options."""
    opts, mapping = d.get("recommended_options"), d.get("option_levers") or {}
    if not opts or not best_ids:
        return None
    return {mapping.get(str(o)) for o in opts} == set(best_ids)


def _act1_html(best_ids: set[str]) -> str:
    d = load_act1()
    if not d:
        return ""
    quote = g(d, "quote", "recommendation", "answer_excerpt", "answer", default="")
    quote = str(quote)
    if len(quote) > 400:
        quote = quote[:400].rstrip() + "…"
    model = g(d, "model", "model_name", default="unknown model")
    when = g(d, "date", "captured", "captured_on", default="undated")
    agree = act1_agreement(d, best_ids)
    verdict = ""
    if agree is not None:
        verdict = (f'<div class="small strong {"green" if agree else "red"}">'
                   + num("spend.act1.agrees_with_certified_plan", agree,
                         "Same lever set as the certified cheapest plan below. What the answer cannot give: a "
                         "checkable certificate, and how likely this plan is to land on time (see Risk)."
                         if agree else "Differs from the certified cheapest plan below.")
                   + "</div>")
    summary = f'<div class="small">{esc(d["summary"])}</div>' if d.get("summary") else ""
    method = d.get("method_file") or d.get("prompt_file") or ""
    return (f'<div class="act1"><div class="act1-l">Recorded general-model answer (verbatim'
            f'{"; method: " + esc(method) if method else ""}):</div>'
            f'<blockquote class="q">“{esc(quote)}”<cite>{esc(model)}, {esc(when)}</cite></blockquote>'
            f'{verdict}{summary}</div>')


def render(env: Envelope, state: ProjectState) -> str:
    r = env.result
    effects = r.get("effects") or []
    best = r.get("best_plan") or None
    best_ids = set((best or {}).get("lever_ids") or [])
    rows = []
    for e in effects:
        lid = e.get("lever_id", "")
        gained = int(e.get("days_gained", 0))
        zero = bool(e.get("zero_impact", False))
        try:
            lv = state.lever(lid)
            target = lv.target
            until = f"book by {fmt_short(state, lv.valid_until_day)}" if lv.valid_until_day is not None else ""
        except StopIteration:
            target, until = "", ""
        lv_checks = [v for v in env.checks if v.check.endswith(f":{lid}")]
        cert_mark = ""
        if lv_checks:
            ok_l = all(v.passed for v in lv_checks)
            cert_mark = (f' <span class="small strong {"green" if ok_l else "red"}">'
                         f'{"✓ certified" if ok_l else "✗ certificate failed"}</span>')
        combo = zero and lid in best_ids  # 0 days alone, but needed with others (a parallel branch also binds)
        if combo:
            status = (badge("0 days alone · pays off in combination", "amber") + cert_mark
                      + f'<div class="reason">{esc(e.get("reason", ""))}</div>')
        elif zero:
            status = badge("ZERO-IMPACT", "red") + cert_mark + f'<div class="reason">{esc(e.get("reason", ""))}</div>'
        else:
            status = badge(f"gains {gained} d", "green") + cert_mark + f'<div class="reason">{esc(e.get("reason", ""))}</div>'
        name = f'<b>{esc(e.get("name", lid))}</b><div class="small">{esc(lid)} · {esc(target)} {esc(until)}</div>'
        if lid in best_ids:
            name += badge("in cheapest plan", "blue")
        rows.append([name,
                     num(f"spend.{lid}.cost_usd", e.get("cost_usd"), money(e.get("cost_usd"))),
                     f'<span class="strong {"amber" if combo else ("red" if zero else "")}">'
                     f'{num(f"spend.{lid}.days_gained", gained)}</span>',
                     f'<span data-k="spend.{esc(lid)}.zero_impact" data-v="{"true" if zero else "false"}"></span>'
                     + status])
    tbl = table(["Lever (one at a time)", "Cost", "Days gained", "Effect on the milestone"], rows, cls="levers")

    if best:
        ids = list(best.get("lever_ids") or [])
        cert = best.get("certificate") or {}
        plan_checks = ([v for v in env.checks if "best_plan" in v.check]
                       or checks_matching(env, "plan", "certificate", "checker"))
        ok = all(v.passed for v in plan_checks) if plan_checks else None
        vline = ("" if ok is None else
                 f'<div class="verify {"green" if ok else "red"}">Plan certificate checked independently '
                 f'{num("spend.plan_verified", ok, "✓" if ok else "✗")}</div>')
        new_day = int(best.get("new_earliest_day"))
        plan = (f'<div class="plan"><div class="plan-l">Cheapest certified recovery</div>'
                f'<div class="plan-v">{num("spend.best_plan.lever_ids", sorted(ids), " + ".join(ids))}</div>'
                f'<div class="plan-k"><span class="big green">'
                f'{num("spend.best_plan.cost_usd", best.get("cost_usd"), money(best.get("cost_usd")))}</span>'
                f' → finish {num("spend.best_plan.finish_date", fmt_short(state, new_day))} '
                f'(day {num("spend.best_plan.new_earliest_day", new_day)}) '
                f'{badge("FEASIBLE", "green") if best.get("feasible") else badge("NOT FEASIBLE", "red")}</div>'
                f'<div class="cert-claim">Certificate ({esc(cert.get("kind", ""))}): {esc(cert.get("claim", ""))}</div>'
                f'{vline}</div>')
    else:
        plan = (f'<div class="plan red">No certified recovery: '
                f'{esc(r.get("infeasible_reason") or "no plan meets the required date")}</div>')
    return panel("Spend", "which fix is worth paying for", _act1_html(best_ids) + tbl + plan,
                 subtitle="Each lever is re-solved on the full network; days gained = old earliest finish − new.")


registry.register_panel("Spend", "recover", render, 30)
