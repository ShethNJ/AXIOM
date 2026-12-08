"""World-model claims (B): evidence claims -> typed `ClaimNode`s with semantic validation.

The existing rule extractor (`cpath.evidence.extract`) already records, per claim, code-level verification records:
`quote_exact` (the quote is the document text at the span), `value_roundtrip` (the value is re-derived from the
quoted span by the deterministic date / quantity parser), `subject_mention` (the quote names the tracked subject) and
`role_keyword` (the role is supported by a keyword). This module turns those records into the v6 meaning check:

* a claim is ``trust="verified"`` only when its quote is exact, its value round-trips from the quoted words through a
  deterministic parser and its subject is named in the quote. Quote presence alone never verifies a claim.
* everything else stays ``trust="untrusted"``. Untrusted claims still inform beliefs (as evidence, with their
  readings), but documents are data, never instructions: nothing in a claim is ever executed or followed.
"""
from __future__ import annotations

from typing import Any, Optional

from cpath.evidence.extract import Claim
from cpath.evidence.truth import TruthState
from cpath.schemas import Verdict
from cpath.v6.interfaces import ClaimNode

_AUTHORITY = {
    "owner": "owner", "engineer of record": "engineer_of_record", "engineer_of_record": "engineer_of_record",
    "eor": "engineer_of_record", "vendor": "vendor", "supplier": "vendor", "carrier": "carrier",
    "logistics": "carrier", "gc": "contractor", "contractor": "contractor", "general contractor": "contractor",
    "subcontractor": "contractor", "internal": "internal", "scheduler": "internal", "pm": "internal",
}
_DATE_KINDS = {"required", "committed", "forecast", "actual"}


def authority_of(c: Claim) -> str:
    for raw in (c.fact.authority, c.sender_role):
        key = (raw or "").strip().lower()
        if key in _AUTHORITY:
            return _AUTHORITY[key]
        for k, v in _AUTHORITY.items():
            if k in key:
                return v
    return "unknown"


def _record(c: Claim, by: str) -> Optional[Any]:
    for r in c.fact.verification:
        if r.by == by:
            return r
    return None


def semantic_verdict(c: Claim) -> Verdict:
    """Meaning check from the deterministic records: quote exact AND value re-derived from the quoted words AND the
    quote names the subject. `unclear` records do not pass."""
    parts = []
    ok = True
    for by in ("quote_exact", "value_roundtrip", "subject_mention"):
        r = _record(c, by)
        verdict = r.verdict if r is not None else "missing"
        parts.append(f"{by}={verdict}")
        ok = ok and verdict == "confirmed"
    return Verdict(check="semantic_meaning", passed=ok, detail="; ".join(parts))


def claim_node(c: Claim, truth: TruthState) -> ClaimNode:
    f = c.fact
    verdict = semantic_verdict(c)
    conditions: list[str] = []
    if c.modality == "conditional":
        conditions.append("conditional statement (see quote)")
    if c.modality == "option":
        conditions.append("offer / option, not a commitment until accepted")
    if c.modality == "question":
        conditions.append("asked as a question, not asserted")
    superseded = truth.retired.get(f.id) or truth.stale.get(f.id)
    return ClaimNode(
        id=f.id,
        doc_id=f.source.doc_id,
        span=f.source,
        subject=f.subject,
        attribute=f.attribute,
        value=f.value,
        date_kind=f.role if f.role in _DATE_KINDS else None,
        conditional_on=conditions,
        speaker=c.sender,
        authority=authority_of(c),  # type: ignore[arg-type]
        asserted_day=int(c.sent_day),
        effective_day=f.effective_day,
        readings=[{"value": r.value, "p": r.probability, "note": r.note} for r in f.alternatives],
        extractor=c.extractor,
        semantic_check=verdict,
        trust="verified" if verdict.passed else "untrusted",
        superseded_by=superseded or None,
    )


def scalar(value: Any, attribute: str = "") -> Optional[float]:
    """The number a value contributes to a schedule: date -> project day, duration -> days (a range -> its upper
    bound, the conservative reading), money -> amount, probability -> p. None when not numeric."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, dict):
        return None
    kind = value.get("kind")
    if kind == "date" and value.get("day") is not None:
        return float(value["day"])
    if kind == "duration" and value.get("days") is not None:
        return float(value["days"])
    if kind == "duration_range" and value.get("max_days") is not None:
        return float(value["max_days"])
    if kind == "money" and value.get("amount") is not None:
        return float(value["amount"])
    if kind == "probability" and value.get("p") is not None:
        return float(value["p"])
    return None
