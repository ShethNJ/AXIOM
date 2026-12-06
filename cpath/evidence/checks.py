"""Semantic checks beyond substring (PLAN §4.C C6). Code-level, free, deterministic.

For each claim:
1. quote_exact      the quote equals document.text[start:end] (the trust rule).
2. value_roundtrip  the value parsed back from the value span equals the claim value (for dates: the same
                    set of readings). Catches span bugs and wrong values from a model extractor.
3. subject_mention  the quote names the subject (alias table): confirmed; the subject came from context
                    (list header, subject line, sender, event): unclear; the quote names no tracked subject
                    (untracked / unresolved): refuted.
4. role_keyword     the role came from a keyword in the quote: confirmed; from a default rule: unclear;
                    a model-claimed role with only other roles' keywords in the quote: refuted.
5. consistency      "8 weeks (56 calendar days)" agrees; a stated weekday matches the date.

Results are stored as VerificationRecord(level="code") on Fact.verification. Confidence is multiplied by 0.9
per unclear and 0.5 per refuted check (stated assumption); `Claim.needs_human_if_decision_relevant` exposes the
flag and V4 decides whether the decision depends on the claim.
"""
from __future__ import annotations

import datetime as dt
import re

from cpath.evidence.dates import LocalePrior, find_dates
from cpath.schemas import Document, VerificationRecord

PENALTY = {"confirmed": 1.0, "unclear": 0.9, "refuted": 0.5}


def _date_set(value: dict, alternatives) -> set:
    vals = [value] + [a.value for a in alternatives]
    out = set()
    for v in vals:
        if not isinstance(v, dict):
            continue
        if v.get("kind") == "date":
            out.add((v["date"], v["date"]))
        elif v.get("kind") == "date_range":
            out.add((v["start"], v["end"]))
    return out


def parse_back(kind_value: dict, span_text: str, anchor: dt.date, prior: LocalePrior):
    """Re-parse the span on its own; returns a comparable object or None."""
    from cpath.evidence.extract import (parse_duration_text, parse_incoterm_text, parse_money_text, parse_po_text,
                                        parse_probability_text, parse_status_text)

    k = kind_value.get("kind")
    if k in ("date", "date_range"):
        ms = find_dates(span_text, anchor, prior)
        if not ms:
            return None
        return {(r.start.isoformat(), r.end.isoformat()) for r in ms[0].readings}
    if k in ("duration", "duration_range"):
        if re.fullmatch(r"\s*\d+\s*", span_text):
            return {"kind": "duration", "days": int(span_text)}
        return parse_duration_text(span_text)
    if k == "money":
        return parse_money_text(span_text)
    if k == "status":
        return parse_status_text(span_text)
    if k == "incoterm":
        return parse_incoterm_text(span_text)
    if k == "po":
        return parse_po_text(span_text)
    if k == "probability":
        return parse_probability_text(span_text)
    return None


def _same(kind_value: dict, alternatives, parsed) -> bool:
    k = kind_value.get("kind")
    if parsed is None:
        return False
    if k in ("date", "date_range"):
        return _date_set(kind_value, alternatives) == parsed
    if k == "duration":
        return parsed.get("kind") == "duration" and parsed.get("days") == kind_value.get("days")
    if k == "duration_range":
        return parsed.get("min_days") == kind_value.get("min_days") and parsed.get("max_days") == kind_value.get("max_days")
    if k == "money":
        return abs(parsed["amount"] - kind_value.get("amount", -1)) < 1e-6 and parsed["currency"] == kind_value.get("currency")
    if k == "status":
        return parsed["status"] == kind_value.get("status")
    if k == "incoterm":
        return parsed["term"] == kind_value.get("term")
    if k == "po":
        return parsed["number"] == kind_value.get("number")
    if k == "probability":
        return abs(parsed["p"] - kind_value.get("p", -1)) < 1e-9
    return False


def check_claim(c, doc: Document, ctx, prior: LocalePrior) -> None:
    from cpath.evidence.extract import ROLE_KEYWORDS

    f = c.fact
    recs: list[VerificationRecord] = []
    t = doc.text
    day = doc.sent_day

    ok = t[f.source.start:f.source.end] == f.source.quote
    recs.append(VerificationRecord(level="code", verdict="confirmed" if ok else "refuted", by="quote_exact", day=day))

    vs, ve = c.value_span
    anchor = ctx.day0 + dt.timedelta(days=doc.sent_day)
    parsed = parse_back(f.value if isinstance(f.value, dict) else {}, t[vs:ve], anchor, prior)
    same = _same(f.value if isinstance(f.value, dict) else {}, f.alternatives, parsed)
    recs.append(VerificationRecord(level="code", verdict="confirmed" if same else "refuted", by="value_roundtrip",
                                   day=day, note=f"span {t[vs:ve]!r} parses to {parsed!r}"))

    quote = f.source.quote
    if c.entity.startswith("UNTRACKED:") or not c.entity:
        v, note = "refuted", "the quote names no tracked subject" + (
            f" ({c.entity.split(':', 1)[1]} is not tracked)" if c.entity else "")
    elif c.subject_basis == "table" or ctx.aliases.mentions_entity(quote, c.entity) or c.entity in quote:
        v, note = "confirmed", f"the quote names {c.entity}"
    else:
        v, note = "unclear", f"subject {c.entity} taken from the {c.subject_basis.replace('_', ' ')}, not the quote"
    recs.append(VerificationRecord(level="code", verdict=v, by="subject_mention", day=day, note=note))

    found = {role for role, rx in ROLE_KEYWORDS if rx.search(quote)}
    if c.role_basis.startswith("keyword"):
        v, note = "confirmed", c.role_basis
    elif c.role_basis.startswith("model"):
        if f.role in found:
            v, note = "confirmed", f"a '{f.role}' keyword is in the quote"
        elif found:
            v, note = "refuted", f"model said {f.role}; the quote only has keywords for {sorted(found)}"
        else:
            v, note = "unclear", "no role keyword in the quote"
    else:
        v, note = "unclear", c.role_basis
    recs.append(VerificationRecord(level="code", verdict=v, by="role_keyword", day=day, note=note))

    bad = [x for x in c.flags if x.startswith("inconsistent") or x.startswith("weekday mismatch")]
    recs.append(VerificationRecord(level="code", verdict="refuted" if bad else "confirmed", by="consistency", day=day,
                                   note="; ".join(bad)))

    f.verification = [r for r in f.verification if r.level != "code"] + recs
    conf = f.confidence
    for r in recs:
        conf *= PENALTY[r.verdict]
    f.confidence = round(conf, 4)
