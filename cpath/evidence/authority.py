"""Fact-level authority (PLAN §4.C C4): who is entitled to state what.

Authority is decided per claim from three things:
- the *event group* of the claim's subject (supply: fabrication/test/ship/delivery/order/booking;
  review: engineer review and submittal status; install; milestone: energization / required dates),
- the claim's *role* (required | committed | forecast | actual | other),
- the *source type* of the document: (Document.kind, sender role) -> one of SOURCE_TYPES.

`AUTHORITY` maps (event group, role) -> {source type: rank}. Rank 3 = the authoritative record for that kind of
statement, 2 = authoritative, 1 = weak (usable only when nothing better exists), absent = not entitled (rank 0:
the claim is kept and shown, but never becomes the current value while any entitled claim exists).
Truth maintenance (truth.py) compares rank first, then effective day.

The table is data: `authority_rows()` lists it with the rationale so it can be rendered and tested.
"""
from __future__ import annotations

import re
from typing import Optional

from cpath.schemas import Document

SENDER_ROLES = ("owner", "engineer of record", "general contractor", "subcontractor", "vendor", "carrier", "unknown")
SOURCE_TYPES = ("contract", "po", "po_ack", "owner_schedule", "schedule", "submittal_log", "shipping_notice",
                "inspection_report", "receiving_record", "owner_message", "engineer_message", "gc_message",
                "sub_message", "vendor_message", "carrier_message", "unknown_message")

EVENT_GROUP = {
    "fabrication": "supply", "test": "supply", "ship": "supply", "delivery": "supply", "order": "supply",
    "booking": "supply", "review": "review", "submittal": "review", "install": "install",
    "energization": "milestone", "": "other",
}

_SUPPLY_COMMITTED = {"po_ack": 3, "contract": 3, "po": 2, "vendor_message": 2, "carrier_message": 2}
# (event group, role) -> {source type: rank}
AUTHORITY: dict[tuple[str, str], dict[str, int]] = {
    # required dates come from the owner (contract, owner schedule, owner's written instruction)
    **{(g, "required"): {"contract": 3, "owner_schedule": 3, "owner_message": 3, "schedule": 1, "gc_message": 1}
       for g in ("supply", "review", "install", "milestone", "other")},
    # commitments: PO acknowledgment / contract for supply; the engineer for its own reviews; the trade for its work
    ("supply", "committed"): _SUPPLY_COMMITTED,
    ("review", "committed"): {"engineer_message": 3, "contract": 2, "gc_message": 1},
    ("install", "committed"): {"sub_message": 3, "contract": 2, "gc_message": 1},
    ("milestone", "committed"): {"contract": 3, "sub_message": 2, "gc_message": 2, "owner_message": 2},
    ("other", "committed"): {"contract": 3, "po_ack": 3, "po": 2, "vendor_message": 2, "carrier_message": 2,
                             "engineer_message": 2, "sub_message": 2, "owner_message": 2, "gc_message": 1},
    # forecasts: the performing party's latest message; the GC schedule repeats them (weak)
    ("supply", "forecast"): {"vendor_message": 2, "carrier_message": 2, "schedule": 1, "gc_message": 1},
    ("review", "forecast"): {"engineer_message": 2, "schedule": 1, "gc_message": 1},
    ("install", "forecast"): {"sub_message": 2, "schedule": 1, "gc_message": 1},
    ("milestone", "forecast"): {"sub_message": 2, "gc_message": 2, "schedule": 2, "owner_message": 1},
    ("other", "forecast"): {"vendor_message": 2, "carrier_message": 2, "engineer_message": 2, "sub_message": 2,
                            "schedule": 1, "gc_message": 1},
    # actuals: the record of the event (shipping notice, receiving record, inspection report, submittal log)
    ("supply", "actual"): {"shipping_notice": 3, "receiving_record": 3, "inspection_report": 3, "carrier_message": 2,
                           "gc_message": 2, "vendor_message": 1, "submittal_log": 1},
    ("review", "actual"): {"engineer_message": 3, "submittal_log": 2, "gc_message": 1, "vendor_message": 1},
    ("install", "actual"): {"inspection_report": 3, "gc_message": 2, "sub_message": 2},
    ("milestone", "actual"): {"inspection_report": 3, "gc_message": 2, "owner_message": 2, "sub_message": 2},
    ("other", "actual"): {"inspection_report": 3, "shipping_notice": 3, "submittal_log": 2, "gc_message": 2,
                          "carrier_message": 2, "vendor_message": 1, "engineer_message": 2},
}
RATIONALE = {
    "required": "required dates are the owner's: contract, owner schedule or the owner's written instruction",
    "committed": "commitments come from the party bound by them: PO acknowledgment / contract for supply, "
                 "the engineer of record for its reviews, the trade for its own work",
    "forecast": "forecasts come from the performing party's latest message; a GC schedule only repeats them",
    "actual": "actuals come from the record of the event: shipping notice, receiving record, inspection report, "
              "the engineer's returned submittal or the submittal log",
}

# --------------------------------------------------------------------------- sender classification

_ROLE_PATTERNS: list[tuple[str, str]] = [
    ("engineer of record", r"engineer of record|\bEOR\b|consulting engineer|\bP\.?E\.?\b(?=[,)>])"),
    ("owner", r"\bowner'?s?\b|\bclient\b|\bdeveloper\b"),
    ("carrier", r"\bcarrier\b|heavy haul|\bhaulage\b|freight forwarder|\bforwarder\b|\blogistics\b|dispatch manager"),
    ("subcontractor", r"subcontractor|\bsub-contractor\b"),
    ("general contractor", r"general contractor|project controls|document control|contracts team|site team|"
                           r"\bsite\b.*\breceiving\b|receiving desk|\bGC\b"),
    ("vendor", r"vendor|supplier|manufacturer|sales|order manager|account manager|project manager,|"
               r"switchgear|transformers?|power systems|busway|generators?|controls|lighting|tray"),
]
_ROLE_RES = [(r, re.compile(p, re.I)) for r, p in _ROLE_PATTERNS]
_ADDR = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def sender_address(sender: str) -> str:
    m = _ADDR.search(sender or "")
    return m.group(0).lower() if m else re.sub(r"\s+", " ", (sender or "").strip().lower())


def sender_domain(sender: str) -> str:
    a = sender_address(sender)
    return a.split("@", 1)[1] if "@" in a else ""


def classify_sender(sender: str, overrides: Optional[dict[str, str]] = None) -> str:
    """Sender role from the sender string. `overrides` maps an address or a domain to a role (fixtures, CIB)."""
    ov = overrides or {}
    addr = sender_address(sender)
    if addr in ov:
        return ov[addr]
    dom = sender_domain(sender)
    if dom and dom in ov:
        return ov[dom]
    # the parenthesised role description is the most specific part of the sender string
    paren = " ".join(re.findall(r"\(([^)]*)\)", sender or ""))
    for text in (paren, sender or ""):
        if not text:
            continue
        for role, rx in _ROLE_RES:
            if rx.search(text):
                return role
    return "unknown"


_MESSAGE_TYPE = {"owner": "owner_message", "engineer of record": "engineer_message",
                 "general contractor": "gc_message", "subcontractor": "sub_message", "vendor": "vendor_message",
                 "carrier": "carrier_message", "unknown": "unknown_message"}


def source_type(doc: Document, sender_role: str) -> str:
    k = doc.kind
    if k == "contract":
        return "contract"
    if k == "po":
        return "po_ack" if sender_role == "vendor" else "po"
    if k == "shipping_notice":
        return "shipping_notice"
    if k == "inspection_report":
        return "inspection_report"
    if k == "submittal_log":
        return "submittal_log"
    if k == "schedule":
        return "owner_schedule" if sender_role == "owner" else "schedule"
    if k == "note" and re.search(r"\b(contract|agreement)\b", doc.subject or "", re.I) and \
            sender_role in ("general contractor", "owner"):
        return "contract"  # a contract extract filed as a note
    if k == "note" and re.search(r"\breceiv(ing|ed)\b", (doc.subject or "") + doc.text[:300], re.I) and \
            sender_role == "general contractor":
        return "receiving_record"
    if re.search(r"\b(PO|purchase order)\s+acknowledge?ment\b|\border acknowledge?ment\b", doc.subject or "", re.I):
        return "po_ack" if sender_role == "vendor" else _MESSAGE_TYPE[sender_role]
    return _MESSAGE_TYPE.get(sender_role, "unknown_message")


def rank(event: str, role: str, src_type: str) -> int:
    group = EVENT_GROUP.get(event, "other")
    return AUTHORITY.get((group, role), {}).get(src_type, 0)


def explain(event: str, role: str, src_type: str) -> str:
    r = rank(event, role, src_type)
    group = EVENT_GROUP.get(event, "other")
    base = RATIONALE.get(role, "role 'other' carries no authority ranking")
    return f"{src_type} for a {role} {group} claim: rank {r} ({'not entitled' if r == 0 else 'entitled'}); {base}"


def authority_rows() -> list[dict]:
    rows = []
    for (group, role), table in sorted(AUTHORITY.items()):
        for st, r in sorted(table.items(), key=lambda kv: (-kv[1], kv[0])):
            rows.append({"event_group": group, "role": role, "source_type": st, "rank": r,
                         "rationale": RATIONALE.get(role, "")})
    return rows
