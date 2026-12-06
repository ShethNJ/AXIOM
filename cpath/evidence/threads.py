"""E-mail threads (PLAN §4.C C3): quoted text, header blocks, corrections.

- `quoted_spans(doc)`: Document.quoted_spans plus detected quoted blocks ("> " lines, "On ... wrote:",
  "-----Original Message-----", "Begin forwarded message:", a later "From:/Sent:" reply header). Nothing in a
  quoted span becomes a new claim: an old date quoted in a reply is the earlier sender's statement.
- `header_spans(doc)`: the message's own From/To/Date/Subject lines, the synthetic-data banner and
  "as of" / "data date" stamps: metadata, not claims.
- `corrections(doc)`: sentences that retire earlier claims from the same sender ("correction:",
  "please disregard", "supersedes", "should read").
- `thread_key(doc)`: Document.thread_id, else the subject without RE:/FW: prefixes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from cpath.schemas import Document

_QUOTE_LINE = re.compile(r"^[ \t]*>.*$", re.M)
_ON_WROTE = re.compile(r"^[ \t]*On\b[^\n]{0,200}?\bwrote:[ \t]*$|^[ \t]*On\b[^\n]{0,200}\n[^\n]{0,200}?\bwrote:[ \t]*$",
                       re.M)
_ORIGINAL = re.compile(r"^[ \t]*-{2,}\s*(?:Original Message|Forwarded message)\s*-{2,}.*$", re.M | re.I)
_FORWARD = re.compile(r"^[ \t]*Begin forwarded message:.*$", re.M | re.I)
_HDR_LINE = re.compile(r"^[ \t]*(From|To|Cc|Bcc|Date|Sent|Subject)[ \t]*:.*$", re.M | re.I)
_UNDERSCORES = re.compile(r"^[ \t]*_{10,}[ \t]*$", re.M)
_BANNER = re.compile(r"^SYNTHETIC[^\n]*$", re.M)
_STAMP = re.compile(r"\((?:[^()]*\b)?(?:as of|data date)\b[^()]*\)|\bdata date\s+\d{1,2}\s+[A-Za-z]+\s+\d{4}|"
                    r"\([^()]*\b(?:note|memo|letter|report|extract|minutes|rev\.?\s*\d+)\b,?\s[^()]*\d{4}[^()]*\)",
                    re.I)

_CORRECTION = re.compile(
    r"\bcorrection\b\s*[:\-–]|\bcorrected\b|\bplease (?:disregard|ignore)\b|\bdisregard (?:my|our|the) (?:previous|"
    r"earlier|last)\b|\bsupersedes?\b|\bshould (?:read|have read|have said)\b|\b(?:sorry|apologies),? (?:that|the) "
    r"(?:date|eta) (?:was|is) wrong\b|\btypo\b|\bthe correct (?:date|eta|value)\b", re.I)
_DISREGARD_ONLY = re.compile(r"\bplease (?:disregard|ignore)\b|\bdisregard (?:my|our|the) (?:previous|earlier|last)\b",
                             re.I)
_PREFIX = re.compile(r"^\s*((re|fw|fwd|aw|wg)\s*:\s*)+", re.I)


@dataclass
class Correction:
    start: int
    end: int
    text: str
    disregard_only: bool  # "please disregard ..." retracts without stating a new value


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def quoted_spans(doc: Document) -> list[tuple[int, int]]:
    t = doc.text
    spans = [tuple(x) for x in doc.quoted_spans]
    spans += [(m.start(), m.end()) for m in _QUOTE_LINE.finditer(t)]
    for rx in (_ON_WROTE, _ORIGINAL, _FORWARD):
        for m in rx.finditer(t):
            spans.append((m.start(), len(t)))
    # a second header block (From: ... then Sent:/Date: within 4 lines) starts the quoted earlier message
    hdrs = list(_HDR_LINE.finditer(t))
    froms = [m for m in hdrs if m.group(1).lower() == "from"]
    for m in froms[1:]:
        window = t[m.end(): m.end() + 400]
        if re.search(r"^[ \t]*(Sent|Date)[ \t]*:", window, re.M | re.I):
            spans.append((m.start(), len(t)))
            break
    for m in _UNDERSCORES.finditer(t):
        if re.match(r"\s*From[ \t]*:", t[m.end():m.end() + 40], re.I):
            spans.append((m.start(), len(t)))
    return _merge([(int(s), int(e)) for s, e in spans])


def header_spans(doc: Document) -> list[tuple[int, int]]:
    t = doc.text
    spans = [(m.start(), m.end()) for m in _BANNER.finditer(t)]
    spans += [(m.start(), m.end()) for m in _HDR_LINE.finditer(t)]
    spans += [(m.start(), m.end()) for m in _STAMP.finditer(t)]
    return _merge(spans)


def corrections(doc: Document, excluded: list[tuple[int, int]]) -> list[Correction]:
    out = []
    for m in _CORRECTION.finditer(doc.text):
        if any(s <= m.start() < e for s, e in excluded):
            continue
        ls = doc.text.rfind("\n", 0, m.start()) + 1
        le = doc.text.find("\n", m.end())
        le = len(doc.text) if le < 0 else le
        line = doc.text[ls:le]
        out.append(Correction(ls, le, line, bool(_DISREGARD_ONLY.search(line))))
    return out


def thread_key(doc: Document) -> str:
    if doc.thread_id:
        return doc.thread_id
    return _PREFIX.sub("", doc.subject or "").strip().lower()


def in_spans(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(s <= pos < e for s, e in spans)


def overlaps(s: int, e: int, spans: list[tuple[int, int]]) -> bool:
    return any(not (e <= a or s >= b) for a, b in spans)
