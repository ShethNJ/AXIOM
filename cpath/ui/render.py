"""Decision Card renderer (W-F): one self-contained static HTML file, no external assets, works offline.

render_page(envelopes, state, extra) -> str
  envelopes: analyzer name -> Envelope ("diagnose", "recover", "job:chase", ... later "risk", "ask", "verify")
  A panel from registry.PANELS renders only if its analyzer's envelope is present, so V1-V4 panels appear
  automatically once their analyzer is registered and run.
  extra (optional): {"unavailable": {panel_or_module: reason}, "notes": [str], "store": str}

Every on-screen number is tagged by cpath.ui.common.num(); this module gathers the tags into
<script type="application/json" id="displayed-numbers"> so `python -m cpath.demo --verify` can check them.
"""
from __future__ import annotations

import html
import importlib
import json
import pkgutil
import re
from typing import Any

from cpath import registry
from cpath.schemas import Envelope, ProjectState
from cpath.ui.common import FOCUS_MILESTONE, esc, fmt_date, money

TITLE = "CriticalPath · Project Alpha (synthetic)"
_TAG = re.compile(r'data-k="([^"]*)" data-v="([^"]*)"')
_BLOCK = re.compile(r'<script type="application/json" id="displayed-numbers">(.*?)</script>', re.S)


def ensure_panels() -> list[str]:
    """Import every panel module (they register themselves). Returns import errors instead of raising."""
    errors: list[str] = []
    try:
        pkg = importlib.import_module("cpath.ui.panels")
    except Exception as e:  # noqa: BLE001
        return [f"cpath.ui.panels: {e!r}"]
    for mod in pkgutil.iter_modules(pkg.__path__):
        try:
            importlib.import_module(f"cpath.ui.panels.{mod.name}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"cpath.ui.panels.{mod.name}: {e!r}")
    return errors


def collect_numbers(fragment: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in _TAG.findall(fragment):
        key = html.unescape(k)
        try:
            out[key] = json.loads(html.unescape(v))
        except ValueError:
            out[key] = html.unescape(v)
    return out


def extract_displayed_numbers(page: str) -> dict[str, Any]:
    """Read back the displayed-numbers block from a rendered page (used by --verify and tests)."""
    m = _BLOCK.search(page)
    if not m:
        return {}
    return json.loads(m.group(1).replace("<\\/", "</"))


CSS = """
:root{--red:#b42318;--amber:#a15c07;--green:#067647;--blue:#1d4ed8;--grey:#475467;--ink:#101828;--mute:#475467;
--line:#d0d5dd;--bg:#f2f4f7;--card:#ffffff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:18px/1.5 "Segoe UI",system-ui,-apple-system,Roboto,Helvetica,Arial,sans-serif}
header{background:#0b1f3a;color:#fff;padding:22px 40px;display:flex;flex-wrap:wrap;gap:18px;align-items:center;justify-content:space-between}
header h1{margin:0;font-size:30px;letter-spacing:.2px}
header .meta{font-size:18px;opacity:.95}
.synth{background:#fde68a;color:#3b2a00;font-weight:700;padding:4px 12px;border-radius:999px;font-size:15px;text-transform:uppercase;letter-spacing:.6px}
main{max-width:1280px;margin:0 auto;padding:26px 28px 40px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:0 1px 3px rgba(16,24,40,.08);overflow:hidden}
.card-h{padding:20px 30px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:10px}
.card-h h2{margin:0;font-size:26px}
.card-h .ms{color:var(--mute);font-size:18px}
.panel{padding:24px 30px;border-bottom:1px solid var(--line)}
.panel:last-child{border-bottom:0}
.panel h2{margin:0 0 4px;font-size:24px}
.panel h3{margin:22px 0 8px;font-size:19px;color:var(--mute)}
.panel-name{display:inline-block;min-width:88px;background:#0b1f3a;color:#fff;border-radius:8px;padding:2px 12px;margin-right:8px;font-size:18px;text-align:center;vertical-align:middle}
.panel-sub{color:var(--mute);font-size:16px;margin-bottom:14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin:12px 0}
.kpi{border:1px solid var(--line);border-radius:12px;padding:14px 18px}
.kpi-l{font-size:15px;color:var(--mute);text-transform:uppercase;letter-spacing:.5px}
.kpi-v{font-size:30px;font-weight:700;line-height:1.25}
.kpi-s{font-size:16px;color:var(--mute)}
.big{font-size:30px;font-weight:800}
td .strong{white-space:nowrap}
.red{color:var(--red)}.green{color:var(--green)}.amber{color:var(--amber)}.strong{font-weight:700}
.small{font-size:15px;color:var(--mute)}
.badge{display:inline-block;font-size:14px;font-weight:800;letter-spacing:.5px;padding:3px 10px;border-radius:6px;text-transform:uppercase;margin:2px 4px 2px 0;color:#fff}
.b-red{background:var(--red)}.b-amber{background:var(--amber)}.b-green{background:var(--green)}.b-grey{background:var(--grey)}.b-blue{background:var(--blue)}
table{width:100%;border-collapse:collapse;margin:8px 0;font-size:17px}
th{text-align:left;font-size:14px;text-transform:uppercase;letter-spacing:.5px;color:var(--mute);border-bottom:2px solid var(--line);padding:8px 10px}
td{border-bottom:1px solid #eaecf0;padding:10px;vertical-align:top}
table.compact td{padding:6px 10px}
.reason{font-size:15px;color:var(--mute);margin-top:2px}
ol.chain{list-style:none;padding:0;margin:10px 0;border-left:4px solid var(--red);padding-left:18px}
.step{margin:0 0 10px}
.step.link{color:var(--mute);font-size:15px;margin:-4px 0 8px}
.step-h{font-size:18px}
.step .w{float:right;font-weight:700;font-variant-numeric:tabular-nums}
.kind{display:inline-block;font-size:13px;text-transform:uppercase;letter-spacing:.5px;background:#eef2f6;border-radius:5px;padding:1px 7px;margin-right:6px;color:var(--mute)}
.chain-sum{font-weight:700;margin:6px 0 4px}
blockquote.q{margin:6px 0 6px 0;padding:8px 14px;background:#f8fafc;border-left:4px solid #98a2b3;font-style:italic}
blockquote.q cite{display:block;font-style:normal;font-size:14px;color:var(--mute);margin-top:2px}
.cert,.plan,.rec,.act1{border:2px solid var(--line);border-radius:12px;padding:14px 18px;margin:14px 0}
.cert-l,.plan-l,.rec-l,.act1-l{font-size:15px;text-transform:uppercase;letter-spacing:.5px;color:var(--mute)}
.cert-v{font-size:32px;font-weight:800;font-variant-numeric:tabular-nums}
.cert-claim{font-size:16px;color:var(--mute)}
.plan{border-color:var(--green);background:#f0fdf4}
.plan-v{font-size:22px;font-weight:700}
.act1{border-color:var(--amber);background:#fffbeb}
.verify{font-size:20px;font-weight:700;margin-top:8px}
.banner{padding:14px 30px;font-weight:700;font-size:18px}
.banner.human{background:#fef3f2;color:var(--red);border-bottom:1px solid #fecdca}
.banner.unavail{background:#f9fafb;color:var(--grey);border-bottom:1px solid var(--line);font-weight:600}
footer{max-width:1280px;margin:0 auto;padding:0 28px 40px;color:var(--mute);font-size:15px}
footer table{font-size:15px}
"""


def _usage_rows(envelopes: dict[str, Envelope]) -> tuple[str, bool]:
    rows = []
    for name, env in envelopes.items():
        for u in env.usage:
            rows.append(f"<tr><td>{esc(name)}</td><td>{esc(u.model)}</td><td>{u.tokens_in}/{u.tokens_out}</td>"
                        f"<td>{esc(money(u.cost_usd) if u.cost_usd >= 1 else f'${u.cost_usd:.4f}')}</td>"
                        f"<td>{u.latency_ms} ms</td><td>{'cache' if u.cached else 'live'}</td></tr>")
    return "".join(rows), bool(rows)


def render_page(envelopes: dict[str, Envelope], state: ProjectState, extra: dict | None = None) -> str:
    extra = dict(extra or {})
    unavailable: dict[str, str] = dict(extra.get("unavailable") or {})
    for err in ensure_panels():
        unavailable.setdefault("panel import", err)

    try:
        ms = state.milestone(FOCUS_MILESTONE)
        ms_line = f"{ms.id} · {ms.name} · required {fmt_date(state, ms.required_day)}"
    except StopIteration:
        ms_line = FOCUS_MILESTONE

    body_parts: list[str] = []
    seen: set[str] = set()
    for p in registry.PANELS:
        if p.name in seen:  # defensive: a module imported under two names would register twice
            continue
        seen.add(p.name)
        env = envelopes.get(p.analyzer)
        if env is None:
            continue
        try:
            body_parts.append(p.render(env, state))
        except Exception as e:  # noqa: BLE001  a broken panel must not take the card down
            body_parts.append(f'<section class="panel"><h2><span class="panel-name">{esc(p.name)}</span> '
                              f'unavailable</h2><p class="small">Panel failed to render: {esc(repr(e))}</p></section>')
    body = "".join(body_parts) or '<section class="panel"><p>No analyzer results in this run.</p></section>'
    numbers = collect_numbers(body)
    numbers["meta.panels"] = [p.name for p in registry.PANELS if p.analyzer in envelopes]

    banners = ""
    for name, env in envelopes.items():
        if env.needs_human:
            banners += (f'<div class="banner human">⚠ Needs a human ({esc(name)}): '
                        f'{esc(env.reason or "no reason given")}</div>')
    for name, why in unavailable.items():
        banners += f'<div class="banner unavail">Unavailable in this run: {esc(name)} — {esc(why)}</div>'

    today = fmt_date(state, state.today)
    usage_html, any_usage = _usage_rows(envelopes)
    runs = "".join(
        f"<tr><td>{esc(n)}</td><td><code>{esc(e.run_id)}</code></td><td>{e.confidence:.0%}</td>"
        f"<td>{sum(v.passed for v in e.checks)}/{len(e.checks)} passed</td>"
        f"<td>{len(e.sources)}</td><td>{'yes: ' + esc(e.reason or '') if e.needs_human else 'no'}</td></tr>"
        for n, e in envelopes.items())
    models = (f"<table><thead><tr><th>Analyzer</th><th>Model</th><th>Tokens in/out</th><th>Cost</th><th>Latency</th>"
              f"<th>Source</th></tr></thead><tbody>{usage_html}</tbody></table>" if any_usage
              else "<p><b>no model calls in this run</b> (deterministic engine; every number recomputed from the project data)</p>")
    notes = "".join(f"<li>{esc(n)}</li>" for n in extra.get("notes") or [])
    numbers_json = json.dumps(numbers, sort_keys=True, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(TITLE)}</title><style>{CSS}</style></head>
<body>
<header><div><h1>CriticalPath · {esc(state.name)}</h1>
<div class="meta">Project {esc(state.project_id)} · today {esc(today)} (day {state.today})</div></div>
<span class="synth">synthetic data</span></header>
<main>
<div class="card">
<div class="card-h"><h2>Decision Card</h2><div class="ms">{esc(ms_line)}</div></div>
{banners}
{body}
</div>
</main>
<footer>
<h3>Runs</h3>
<table><thead><tr><th>Analyzer</th><th>Run id</th><th>Confidence</th><th>Checks</th><th>Sources</th><th>Needs human</th></tr></thead>
<tbody>{runs}</tbody></table>
<h3>Models, cost and latency</h3>
{models}
{f'<ul>{notes}</ul>' if notes else ''}
<p>All companies, people and documents in Project Alpha are fictional. Every quote is an exact substring of its
source document, checked by code.</p>
</footer>
<script type="application/json" id="displayed-numbers">{numbers_json}</script>
</body></html>
"""
