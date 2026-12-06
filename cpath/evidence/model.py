"""Optional model extractor (PLAN §4.C C1), through cpath.llm.call only (cached, REPLAY-able).

Used only for sentences that mention a tracked subject and in which the rules found no value. The model must
return JSON matching SCHEMA; every claim's quote must be an exact substring of the sentence, and its value is
then re-parsed from the quote by the C6 checks (a value that does not round-trip is refuted, never trusted).
No provider (NotConfigured), a REPLAY cache miss (CacheMiss) or no model id => the sentence is recorded in
`DocExtraction.model_skipped` with the reason. Nothing is guessed.
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Optional

from cpath import llm

DEFAULT_MODEL = "claude-opus-5-5"
KINDS = ("date", "duration", "money", "status", "incoterm", "po")
ATTRIBUTES = ("date", "start_date", "finish_date", "not_before", "due_date", "duration_days", "lead_time_days",
              "status", "incoterm", "po_number", "cost")
SCHEMA = {
    "type": "object",
    "properties": {"claims": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "quote": {"type": "string", "description": "exact substring of the sentence containing the value"},
            "kind": {"enum": list(KINDS)},
            "attribute": {"enum": list(ATTRIBUTES)},
            "value": {"description": "date: YYYY-MM-DD; duration: integer calendar days; money: number; "
                                     "status: approved|approved_as_noted|revise_resubmit|rejected|open|submitted; "
                                     "incoterm: EXW..DDP; po: the PO number"},
            "role": {"enum": ["required", "committed", "forecast", "actual", "other"]},
        },
        "required": ["quote", "kind", "attribute", "value", "role"]}}},
    "required": ["claims"],
}
PROMPT = """You extract schedule claims from one sentence of a construction project document.
Return JSON matching this schema (no prose): {schema}
Rules: quote must be copied exactly from the sentence; do not infer values that are not written; if the
sentence states no date, duration, amount, status, Incoterm or PO number, return {{"claims": []}}.
Document subject: {subject}
Sender: {sender}
Sent: {sent}
Sentence: {sentence}"""


def run(w, sentences) -> None:
    """Fill w.out.claims / model_skipped / usage for w.out.model_candidates."""
    from cpath.evidence.extract import Sentence, _Value

    model = w.ctx.model
    for cand in w.out.model_candidates:
        if not model:
            w.out.model_skipped.append({**_ref(cand), "reason": "model extractor not requested (no model id)"})
            continue
        prompt = PROMPT.format(schema=json.dumps(SCHEMA, sort_keys=True), subject=w.doc.subject, sender=w.doc.sender,
                               sent=w.anchor.isoformat(), sentence=cand["text"])
        try:
            text, usage = llm.call(prompt, model, temperature=0, response_schema=SCHEMA)
        except (llm.NotConfigured, llm.CacheMiss) as e:
            w.out.model_skipped.append({**_ref(cand), "reason": f"{type(e).__name__}: {e}"})
            continue
        w.out.usage.append(usage)
        try:
            items = json.loads(text).get("claims", [])
            assert isinstance(items, list)
        except Exception as e:  # noqa: BLE001
            w.out.model_skipped.append({**_ref(cand), "reason": f"unparseable model reply: {e!r}"})
            continue
        sent = next((s for s in sentences if s.start == cand["start"]), Sentence(cand["start"], cand["end"]))
        for it in items:
            v = _to_value(it, cand, w)
            if v is None:
                w.out.model_skipped.append({**_ref(cand), "reason": f"model claim rejected: {it!r}"})
                continue
            role = it.get("role") if it.get("role") in ("required", "committed", "forecast", "actual", "other") \
                else "other"
            w.out.claims.extend(w.make_claims(sent, v, None, f"model:{model}",
                                              role_override=(role, f"model:{model}")))


def _ref(cand: dict) -> dict:
    return {k: cand[k] for k in ("doc_id", "start", "end", "text")}


def _to_value(it: dict, cand: dict, w) -> Optional[object]:
    from cpath.evidence.extract import _Value

    q = it.get("quote")
    if not isinstance(q, str) or not q or q not in cand["text"]:
        return None
    s = cand["start"] + cand["text"].index(q)
    e = s + len(q)
    kind, raw = it.get("kind"), it.get("value")
    try:
        if kind == "date":
            d = dt.date.fromisoformat(str(raw))
            val = {"kind": "date", "date": d.isoformat(), "day": (d - w.ctx.day0).days}
        elif kind == "duration":
            val = {"kind": "duration", "days": int(raw), "amount": int(raw), "unit": "day"}
        elif kind == "money":
            val = {"kind": "money", "amount": float(raw), "currency": "USD"}
        elif kind == "status":
            val = {"kind": "status", "status": str(raw)}
        elif kind == "incoterm":
            t = str(raw).upper()
            val = {"kind": "incoterm", "term": t,
                   "group": "origin" if t in ("EXW", "FCA", "FAS", "FOB", "CFR", "CIF", "CPT", "CIP") else "destination"}
        elif kind == "po":
            val = {"kind": "po", "number": str(raw).upper()}
        else:
            return None
    except (ValueError, TypeError):
        return None
    attr = it.get("attribute") if it.get("attribute") in ATTRIBUTES else ""
    if not attr:
        return None
    k = "date" if kind == "date" else kind
    return _Value(s, e, k, val, attribute=attr, notes=["model-extracted; value re-parsed by code (C6)"])
