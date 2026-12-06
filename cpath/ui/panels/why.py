"""Why panel: the binding chain with quotes, the certificate arithmetic, and the independent checker verdict."""
from __future__ import annotations

from cpath import registry
from cpath.schemas import Envelope, ProjectState
from cpath.ui.common import (chain_activities, checks_matching, esc, focus_milestone, num, panel,
                             quote_block)


def _minus(n: int) -> str:
    return f"−{abs(n)}" if n < 0 else str(n)


def render(env: Envelope, state: ProjectState) -> str:
    m = focus_milestone(env.result)
    if m is None:
        return panel("Why", "No milestone in diagnosis", "<p>Nothing to explain.</p>")
    chain = m.get("binding_chain") or []
    cert = m.get("certificate") or {}
    steps = []
    shown: set[tuple] = set()  # each quote once: later steps citing the same span don't repeat it
    for c in chain:
        kind = c.get("kind", "")
        fresh = [s for s in c.get("sources") or [] if (s.get("doc_id"), s.get("start"), s.get("end")) not in shown]
        shown.update((s.get("doc_id"), s.get("start"), s.get("end")) for s in fresh)
        quotes = "".join(quote_block(state, s) for s in fresh)
        if kind == "precedence" and not quotes:
            steps.append(f'<li class="step link"><span class="arrow">↓</span> {esc(c.get("description", ""))}</li>')
            continue
        w = abs(int(c.get("weight", 0)))
        wtxt = f'<span class="w">{w} d</span>' if kind == "duration" else (
            f'<span class="w">day {w}</span>' if kind in ("deadline", "release") else "")
        steps.append(
            f'<li class="step"><div class="step-h"><span class="kind k-{esc(kind)}">{esc(kind)}</span> '
            f'<b>{esc(c.get("description", ""))}</b> {wtxt}</div>{quotes}</li>')
    acts = chain_activities(chain)
    names = " → ".join(f"{esc(a)}" for a in acts)
    chain_html = (f'<div class="chain-sum">{num("why.chain", acts, names)}</div>'
                  f'<ol class="chain">{"".join(steps)}</ol>') if chain else "<p>No binding chain reported.</p>"

    req, earliest = int(m["required_day"]), int(m["earliest_day"])
    total = cert.get("total")
    if total is not None:
        arith = (f'<div class="cert"><div class="cert-l">Certificate ({esc(cert.get("kind", ""))})</div>'
                 f'<div class="cert-v">{esc(req)} − {esc(earliest)} = '
                 f'{num("why.certificate_total", int(total), _minus(int(total)), cls="red" if total < 0 else "green")}'
                 f'</div><div class="cert-claim">{esc(cert.get("claim", ""))}</div></div>')
    else:
        arith = (f'<div class="cert"><div class="cert-l">Certificate ({esc(cert.get("kind", "none"))})</div>'
                 f'<div class="cert-claim">{esc(cert.get("claim", "no certificate"))}</div></div>')

    mid = m.get("milestone_id", "")
    verdicts = ([v for v in env.checks if v.check.endswith(f":{mid}")]
                or checks_matching(env, "certificate", "checker") or list(env.checks))
    if verdicts:
        ok = all(v.passed for v in verdicts)
        detail = "; ".join(f"{v.check}: {v.detail}" if v.detail else v.check for v in verdicts)
        line = (f'<div class="verify {"green" if ok else "red"}">Verified by independent checker '
                f'{num("why.verified", ok, "✓" if ok else "✗")}<div class="small">{esc(detail)}</div></div>')
    else:
        line = f'<div class="verify red">Verified by independent checker {num("why.verified", False, "✗")} ' \
               f'<span class="small">(no checker verdict in this run)</span></div>'
    return panel("Why", f"{m.get('milestone_id', '')} is {'late' if earliest > req else 'on time'}: the binding chain",
                 chain_html + arith + line,
                 subtitle="Every step is a constraint from a document; each quote is checked against its source by code.")


registry.register_panel("Why", "diagnose", render, 20)
