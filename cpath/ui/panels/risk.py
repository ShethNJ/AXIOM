"""Risk panel (V1): modeled P50 / P90 / P(on time) for the nominal plan, the deterministically feasible plan and
the plan reliable at the target, plus the cost-vs-reliability frontier. Every number is tagged via num()."""
from __future__ import annotations

from cpath import registry
from cpath.schemas import Envelope, ProjectState
from cpath.ui.common import badge, esc, fmt_short, money, num, panel, table


def _pct(x) -> str:
    return "—" if x is None else f"{float(x):.1%}"


def _row(state: ProjectState, key: str, label: str, p: dict | None, lcb_note: str = "") -> list[str] | None:
    if not p:
        return None
    ids = p.get("lever_ids") or []
    lo, hi = p.get("p_on_time_ci95") or [None, None]
    return [
        esc(label),
        num(f"risk.{key}.levers", ids, ", ".join(ids) or "none"),
        num(f"risk.{key}.cost_usd", p.get("cost_usd"), money(p.get("cost_usd"))),
        num(f"risk.{key}.p_on_time", p.get("p_on_time"), _pct(p.get("p_on_time")), cls="strong")
        + (f' <span class="mute">(95% {num(f"risk.{key}.p_on_time_ci95", [lo, hi], f"{_pct(lo)}–{_pct(hi)}")})</span>'
           if lo is not None else ""),
        num(f"risk.{key}.p_on_time_lcb", p.get("p_on_time_lcb"), _pct(p.get("p_on_time_lcb"))) + esc(lcb_note),
        num(f"risk.{key}.p50_day", p.get("p50_day"), f"day {p.get('p50_day')} ({fmt_short(state, p['p50_day'])})"),
        num(f"risk.{key}.p90_day", p.get("p90_day"), f"day {p.get('p90_day')} ({fmt_short(state, p['p90_day'])})"),
        num(f"risk.{key}.expected_days_late", round(float(p.get("expected_days_late", 0.0)), 2),
            f"{float(p.get('expected_days_late', 0.0)):.1f}"),
    ]


def _verdict(c: dict) -> str:
    v = c.get("verdict") or ("accepted" if c.get("passed") else "not accepted")
    color = {"accepted": "green", "not accepted": "red"}.get(v, "grey")
    return badge(v.upper(), color) + num(f"risk.claim.{c['rank']}.verdict", v, "")


def _frontier(front: list[dict], minimum) -> str:
    if not front:
        return ""
    rows = []
    for i, r in enumerate(front):
        meets = minimum is not None and r["p_on_time"] >= minimum
        rows.append([num(f"risk.frontier.{i}.levers", r["lever_ids"], ", ".join(r["lever_ids"]) or "none"),
                     num(f"risk.frontier.{i}.cost_usd", r["cost_usd"], money(r["cost_usd"])),
                     num(f"risk.frontier.{i}.p_on_time", r["p_on_time"], _pct(r["p_on_time"]))
                     + (" " + badge("meets target (point est.)", "green") if meets else "")])
    n = front[0].get("n")
    return (f"<h3>Cost vs modeled reliability (cheapest set at each level; search set, n={esc(n)})</h3>"
            + table(["Lever set", "Cost", "Modeled P(on time)"], rows, cls="compact"))


def render(env: Envelope, state: ProjectState) -> str:
    r = env.result
    ms = r.get("milestone_id", "")
    if r.get("unsupported"):
        items = "".join(f"<li>{esc(x)}</li>" for x in r["unsupported"])
        return panel("Risk", ms, f"<p>{badge('NEEDS HUMAN', 'red')} The risk model cannot represent this input:</p>"
                     f"<ul>{items}</ul>")
    minimum = r.get("minimum")
    best = r.get("best_plan")
    rows = [x for x in (
        _row(state, "nominal", "As planned (no levers)", r.get("nominal"), " (95% one-sided)"),
        _row(state, "deterministic", "Deterministically feasible plan", r.get("deterministic_plan"),
             " (95% one-sided)"),
        _row(state, "reliable", "Reliable at target (validated)", best,
             f" (validated, Bonferroni z={best['validation']['z']:.2f})" if best else ""),
    ) if x is not None]
    head = ""
    if minimum is not None:
        head = (f"<p>Target: modeled P(on time) for {esc(ms)} (day {num('risk.required_day', r.get('required_day'))}) "
                f"≥ {num('risk.minimum', minimum, _pct(minimum), cls='strong')}, accepted only on the validated "
                f"lower bound.</p>")
    ch = r.get("chance") or {}
    status = ""
    if env.needs_human:
        status = f"<p>{badge('NEEDS HUMAN', 'red')} {esc(env.reason)}</p>"
    elif best:
        status = (f"<p>{badge('RELIABLE AT TARGET (modeled)', 'green')} cheapest set: "
                  f"{num('risk.best.cost_usd', best['cost_usd'], money(best['cost_usd']), cls='strong')} "
                  f"({esc(', '.join(best['lever_ids']) or 'no levers')}).</p>")
    if r.get("max_lag_note"):
        status += f"<p class=\"mute\">{esc(r['max_lag_note'])}</p>"
    for note in r.get("notes") or []:
        status += f"<p class=\"mute\">{esc(note)}</p>"
    claims = ch.get("claims") or []
    ctab = ""
    if claims:
        crow = [[num(f"risk.claim.{c['rank']}.levers", c["lever_ids"], ", ".join(c["lever_ids"]) or "none"),
                 num(f"risk.claim.{c['rank']}.cost_usd", c["cost_usd"], money(c["cost_usd"])),
                 num(f"risk.claim.{c['rank']}.p_search", c["p_on_time_search"], _pct(c["p_on_time_search"])),
                 num(f"risk.claim.{c['rank']}.lcb", c["validation"]["lcb"], _pct(c["validation"]["lcb"])),
                 _verdict(c)] for c in claims]
        ctab = ("<h3>Validation of the cheapest candidates (fresh independent samples, n="
                f"{esc(claims[0]['validation']['n'])} each)</h3>"
                + table(["Lever set", "Cost", "Search estimate", "Validated lower bound", "Verdict"], crow,
                        cls="compact"))
    loss = r.get("expected_loss")
    ltxt = ""
    if loss and not loss.get("needs_human"):
        v = loss["validation"]
        dl = loss.get("delay_loss") or {}
        extra = ""
        if dl.get("cap_usd") is not None:
            extra += f", capped at {num('risk.delay_cap_usd', dl['cap_usd'], money(dl['cap_usd']))}"
        for i, (d, u) in enumerate(dl.get("steps") or []):
            extra += f", + {num(f'risk.delay_step.{i}.usd', u, money(u))} once {num(f'risk.delay_step.{i}.days', d)} days late"
        ltxt = (f"<p>Minimum expected loss at {num('risk.delay_cost_usd_per_day', loss['usd_per_day'], money(loss['usd_per_day']))}/day{extra}: "
                f"{esc(', '.join(loss['lever_ids']) or 'no levers')} "
                f"({num('risk.loss.cost_usd', loss['cost_usd'], money(loss['cost_usd']))}), expected loss "
                f"{num('risk.loss.expected_loss_usd', round(v['expected_loss_usd'], 2), money(v['expected_loss_usd']))}"
                f" (fresh samples).</p>")
    body = (head + status
            + table(["Plan", "Levers", "Cost", "Modeled P(on time)", "Lower bound", "P50 finish", "P90 finish",
                     "E[days late]"], rows)
            + ctab + ltxt + _frontier(r.get("frontier") or [], minimum)
            + f"<p class=\"mute\">{esc(r.get('policy_note', ''))}</p>")
    return panel("Risk", ms, body,
                 subtitle="Modeled probabilities under stated synthetic duration distributions; not a forecast.")


registry.register_panel("Risk", "risk", render, 35)
