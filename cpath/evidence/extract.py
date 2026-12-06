"""Rule extractors (PLAN §4.C C1): documents -> claims (Fact objects with v2 fields), with exact spans.

What is extracted (each with the exact character span of the value and of its sentence):
dates (dates.py: absolute, numeric with locale readings, ISO weeks, relative, ranges), durations and lead times,
duration ranges and shifts ("about 4 days longer"), submittal statuses (approved / approved as noted /
revise and resubmit / rejected / open / submitted), Incoterms, money, PO numbers, probabilities ("90% chance"),
and pipe tables (schedule extracts, submittal logs).

For each value the extractor decides
- the subject `<ENTITY>.<event>` (aliases.py; how it was found is kept in `subject_basis`),
- the attribute (date, start_date, not_before, due_date, duration_days, lead_time_days, status, incoterm, ...),
- the role (required | committed | forecast | actual | other) from the nearest role keyword, else a documented
  default (`DEFAULT_ROLE_RULES`), with `role_basis` recording which,
- the modality: assertion | option (an offer / lever) | conditional ("if ...") | question. Only assertions
  about MAINTAINED attributes enter truth maintenance; the rest are listed, never treated as the current value.

Never-a-guess rules: quoted text and header lines never yield claims; a numeric date with two valid readings
keeps both; a value introduced by "not", "instead of", "previously", "moved from" is an old value, not a claim.
The optional model extractor (model.py) is consulted only for sentences that mention a tracked subject and
yield no rule claim; without a provider the sentence is recorded as skipped.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from cpath.evidence import authority as auth
from cpath.evidence import threads
from cpath.evidence.aliases import EVENT_RES, AliasTable, events_in
from cpath.evidence.dates import (NUMBER_WORDS, DateMention, LocalePrior, find_dates, locale_prior, project_day,
                                  unambiguous_conventions)
from cpath.schemas import Document, Fact, ModelUsage, ProjectState, Reading, SourceRef, VerificationRecord

RULES_ID = "rules-v1"
MAINTAINED = {"date", "start_date", "finish_date", "not_before", "due_date", "duration_days", "lead_time_days",
              "status", "incoterm", "po_number"}
DATE_ATTRS = {"date", "start_date", "finish_date", "not_before", "due_date", "offer_deadline"}

# --------------------------------------------------------------------------- keyword tables

ROLE_KEYWORDS: list[tuple[str, re.Pattern]] = [
    ("actual", re.compile(
        r"\b(?:was|were|has been|have been|had been|got)\s+(?:shipped|delivered|received|dispatched|despatched|"
        r"installed|completed|loaded|returned)\b|\b(?:shipped|dispatched|despatched|delivered|arrived|received|"
        r"loaded)\s+(?:on|at|yesterday|today|this morning|last)\b|\b(?:has|have)\s+(?:shipped|arrived|left)\b|"
        r"\bwe (?:shipped|delivered|received|dispatched)\b|\b(?:shipped|delivered|received|arrived|dispatched)\s*:|"
        r"\bactual(?:ly)?\b|\bleft (?:the|our) (?:factory|works|plant)\b|\bproof of delivery\b|\bpassed\b|"
        r"\bcompleted on\b", re.I)),
    ("required", re.compile(
        r"\brequired\b|\bmust\b|\bno later than\b|\bnot later than\b|\bneed(?:ed|s)?\s+(?:it\s+|them\s+|on site\s+)?"
        r"(?:by|on|before)\b|\bdeadline\b|\bat the latest\b|\brequires?\b", re.I)),
    ("forecast", re.compile(
        r"\bestimat\w*|\bforecast\w*|\bexpect\w*|\banticipat\w*|\bETA\b|\bapprox\w*|\babout\b|\baround\b|"
        r"\btentativ\w*|\bshould\b|\blikely\b|\bprobabl\w*|\bprojected\b|\btarget\w*|\bour plan\b|\bplanned\b|"
        r"\bhope\w*|\banywhere from\b|\bmaybe\b|\bindicative\b|\bbest guess\b|\bpencil\w*|\brevised\b", re.I)),
    ("committed", re.compile(
        r"\bconfirm\w*|\bcommit\w*|\bguarantee\w*|\backnowledg\w*|\bshall\b|\bcontract\w*|\bfirm\b|"
        r"\bagreed\b|\bpromise\w*", re.I)),
]
ROLE_PRIORITY = {"actual": 0, "required": 1, "forecast": 2, "committed": 3}

OPTION_STRONG = re.compile(
    r"\boptions?\b|\bwe can\b|\bwe could\b|\bcan offer\b|\bcould offer\b|\bif you (?:want|need|prefer|like)\b|"
    r"\bif it helps\b|\bexpedit\w*|\badditional fee\b|\bfee\b|\bfor (?:US\$|USD|INR|₹|Rs\.?|€|EUR|£|\$)|"
    r"\bat a cost of\b|\bpremium\b|\bupgrade\b|\bwould cost\b|\bpriced\b|\bcan put\b", re.I)
CONDITIONAL = re.compile(
    r"\bif\b|\bunless\b|\bin case\b|\bassuming\b|\bprovided that\b|\bshould (?:the|it|they|yours)\b|\bmight\b|"
    r"\bcan run to\b|\bcould take\b|\bwhen that happens\b|\bin that case\b|\bif so\b|\bworst case\b", re.I)
CONDITIONAL_MAY = re.compile(r"(?<!\d )\bmay\b(?!\s*\d)")
OPTION_WEAK = re.compile(r"\binstead of\b|\bsaves?\b|\balternatively\b|\brather than\b", re.I)
OFFER_CONTEXT = re.compile(r"\bbook\w*|\bslot\b|\breserv\w*|\bdeposit\b|\bprice\w*|\brate\b|\boffer\w*|\bquot\w*|"
                           r"\bvalid\w*|\bhold\w*|\bexpress\b|\bair[- ]?freight\b|\bexpedit\w*", re.I)

_NEG_PREFIX = re.compile(r"(?:\bnot|n't|\binstead of|\brather than|\bpreviously|\boriginally|\bformerly|"
                         r"\bno longer|\bold)\s+(?:(?:the|a|an|on|for|at|by)\s+)?$", re.I)
_NEG_PREFIX_DATE = re.compile(r"(?:\bwas|\bwere)\s+(?:(?:the|on|for|at|by)\s+)?$", re.I)
_CHANGE_FROM = re.compile(r"\b(?:moved|move|pushed|push|slipped|slip|changed|change|revised|revise|delayed|"
                          r"postponed|brought\s+forward|pulled\s+in|shifted|shift)\b[^.;]{0,40}\bfrom\s+$", re.I)
_REFERENCE_PREFIX = re.compile(r"(?:\bas of|\bdated|\b(?:e-?mail|letter|message|note|call|meeting|order|PO)\s+"
                               r"(?:of|dated|on|from)|\bsince)\s+(?:the\s+)?$", re.I)
_NOT_BEFORE = re.compile(r"(?:\b(?:no|not|cannot|can't|won't|will not|never)\b[^.;]{0,60}\bbefore|\bnot before|"
                         r"\bearliest\b[^.;]{0,30}?(?:is|of|on|:)?)\s+$", re.I)
_START = re.compile(r"\b(?:begin|begins|began|start|starts|started|commenc\w*|kicks?\s+off)\b(?:\s+\w+){0,3}?"
                    r"\s+(?:on|from)?\s*$", re.I)
_FINISH = re.compile(r"\b(?:finish\w*|complet\w*)\b(?:\s+\w+){0,3}?\s+(?:on|by)?\s*$", re.I)
_DUE = re.compile(r"\bdue\b(?:\s+\w+){0,2}?\s*(?:on|by)?\s*$", re.I)
_OFFER_DEADLINE = re.compile(r"\b(?:confirm\w*|book\w*|reserv\w*|hold\w*|release\w*|valid\w*|expir\w*|order\w*)\b"
                             r"[^.;:]{0,40}\b(?:by|before|until|after|on|from|through|till)\s+$", re.I)
_QUALIFIER = re.compile(r"\b(by|before|until|after|on|from|through|till|no later than|not later than)\s+$", re.I)

_NUMWORDS = "|".join(sorted((k for k in NUMBER_WORDS if k not in ("a", "an", "a couple of")), key=len, reverse=True))
_UNIT = r"(?P<cal>calendar\s+|working\s+|business\s+)?(?P<u>days?|weeks?|wks?|months?)\b"
_DUR_RANGE = re.compile(rf"(?:(?:anywhere\s+)?from\s+|between\s+)?(?<![\d.,$])(?P<a>\d+)\s*(?:-|–|to|and)\s*"
                        rf"(?P<b>\d+)\s+{_UNIT}", re.I)
_DUR = re.compile(rf"(?<![\w.,$/])(?P<n>\d+(?:\.\d+)?|{_NUMWORDS}|an?)(?:\s+|-)(?:more\s+|extra\s+|additional\s+)?"
                  rf"{_UNIT}(?P<paren>\s*\(\s*(?P<pn>\d+)\s+(?:calendar\s+)?days?\s*\))?", re.I)
_SHIFT_AFTER = re.compile(r"\s*(?:longer|late|later|more|extra|of delay|delay|behind)\b", re.I)
_SHIFT_BEFORE = re.compile(r"\b(?:add|adds|plus|another|an extra|extra)\s+$", re.I)
_SAVE_AFTER = re.compile(r"\s*(?:off|faster|earlier|sooner|less|quicker)\b", re.I)
_SAVE_BEFORE = re.compile(r"\bsav(?:e|es|ing)\s+(?:about\s+|up to\s+)?$", re.I)
_HOLD_BEFORE = re.compile(r"\bhold\w*\b[^.;]{0,40}\bfor\s+$", re.I)
_LEAD = re.compile(r"\blead[- ]?times?\b|\bARO\b|\bafter receipt of (?:order|PO)\b", re.I)
_MONEY = re.compile(
    r"(?P<cur>US\$|USD\s?|\$|₹\s?|INR\s?|Rs\.?\s?|€\s?|EUR\s?|£\s?|GBP\s?)(?P<amt>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|"
    r"\d+(?:\.\d+)?)(?:\s*(?P<mult>k|K|m|M|million|mn|lakhs?|crores?)\b)?")
_PER_DAY = re.compile(r"\s*(?:per|a|/)\s*(?:calendar\s+)?day\b", re.I)
_PERCENT = re.compile(r"(?P<p>\d{1,3}(?:\.\d+)?)\s*%(?=[^.;]{0,25}\b(?:chance|probability|confidence|likel\w*|sure|"
                      r"certain\w*|reliab\w*))", re.I)
_INCOTERM = re.compile(
    r"\b(?P<t>EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b(?:\s+(?P<place>(?:our|your|the)\s+site|site|"
    r"(?-i:[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)))?|\b(?P<w>ex[- ]works|free on board|free carrier|delivered duty paid|"
    r"delivered at place|cost,? insurance and freight)\b", re.I)
INCOTERM_WORDS = {"ex works": "EXW", "ex-works": "EXW", "free on board": "FOB", "free carrier": "FCA",
                  "delivered duty paid": "DDP", "delivered at place": "DAP", "cost insurance and freight": "CIF",
                  "cost, insurance and freight": "CIF"}
ORIGIN_TERMS = {"EXW", "FCA", "FAS", "FOB", "CFR", "CIF", "CPT", "CIP"}
_PO = re.compile(r"\b(?:PO|P\.O\.|purchase order)\s*(?:#|no\.?|number|num\.?)?\s*[:\-]?\s*"
                 r"(?P<n>(?=[A-Z0-9\-/]*\d)[A-Z]{0,4}-?[A-Z0-9][A-Z0-9\-/]{2,})", re.I)
STATUS_VOCAB: list[tuple[str, str]] = [
    ("approved_as_noted", r"approved as noted|approved as corrected|approved with comments|make corrections noted|"
                          r"\bAAN\b"),
    ("revise_resubmit", r"revise (?:and|&) resubmit|revise/resubmit|\bR&R\b|returned for resubmission"),
    ("rejected", r"rejected"),
    ("approved", r"approved|no exceptions taken"),
    ("open", r"open\s*-\s*not received|not received|not yet submitted|outstanding"),
    ("submitted", r"submitted|received for review|under review|in review"),
]
_STATUS_ANY = re.compile("|".join(f"(?P<{k}>{p})" for k, p in STATUS_VOCAB), re.I)
_STATUS_LEAD = re.compile(r"(?:\b(?:is|was|are|were|has been|have been|had been|been|got|came back|returned|marked|"
                          r"stamped|now)\s+(?:as\s+|now\s+|back\s+)?[\"'(“]?|\bstatus\b\s*(?:is\s*)?[:\-–]?\s*[\"'(“]?|"
                          r"[(\"“])\s*$", re.I)
_STATUS_BLOCK = re.compile(r"\b(?:until|unless|once|after|before|when|if|only|whether|pending|awaiting|cannot|"
                           r"can't|not|never|n't)\b", re.I)
_LIST_MARK = re.compile(r"^[ \t]*(?:[-*•]|\d+[.)]|[a-z][.)])[ \t]+")
_EXPLICIT_NP = re.compile(r"\b(?:the|our|your|this|these|all)\s+(?P<np>(?:[a-z][\w-]*\s+){0,3}[a-z][\w-]*)\s+"
                          r"(?:will|is|are|was|were|has|have|shall|should|to)\s+(?:be\s+)?(?:\w+\s+)?"
                          r"(?:ship|deliver|arriv|dispatch|leav)\w*", re.I)
_GENERIC_NP = {"unit", "units", "order", "equipment", "goods", "material", "materials", "shipment", "delivery",
               "lineup", "it", "they", "everything", "items", "item", "consignment", "package", "load", "loads",
               "balance", "rest", "remainder", "parts", "kit", "truck", "vessel", "container", "crate", "crates",
               "first", "second", "last", "next", "lot", "batch", "release"}
_POINT_EVENT = re.compile(r"\bship\w*|\bdeliver\w*|\barriv\w*|\bready\b|\bdispatch\w*|\bon site\b|\bETA\b|"
                          r"\bleav\w*|\bcomplet\w*|\bfinish\w*", re.I)
_MODAL_BEFORE = re.compile(r"\b(?:will|to|be|being|shall|should|can|could|would|may|might|must)\s+(?:be\s+)?$", re.I)
_IF_CLAUSE = re.compile(r"\b(?:if|unless|when|once)\b[^,;]*?(?=,|;|\s(?:it|then|we|they)\b|$)", re.I)
_CLAUSE_SPLIT = re.compile(r"[;,]|\s(?:and|but|while|whereas)\s", re.I)
_TO_LINE = re.compile(r"^[ \t]*To[ \t]*:(.*)$", re.M | re.I)
_ABBREV = re.compile(r"(?:\b(?:No|no|Nr|e\.g|i\.e|approx|Art|Inc|Ltd|Co|vs|etc|Mr|Ms|Dr|St|Fig|Ref|Rev|P\.O)\.|"
                     r"\b[A-Z]\.)$")

# Default role when no role keyword is near the value (documented, testable): first match wins.
DEFAULT_ROLE_RULES: list[tuple[str, str]] = [
    ("modality option", "committed"),
    ("modality conditional", "forecast"),
    ("source contract / PO / PO acknowledgment", "committed"),
    ("source submittal log / shipping notice / inspection report / receiving record", "actual"),
    ("source owner schedule", "required"),
    ("source GC schedule", "forecast"),
    ("attribute status", "actual"),
    ("attribute po_number", "other"),
    ("attribute probability from the owner", "required"),
    ("sender owner", "required"),
    ("start date / not-before / offer deadline / incoterm from the sender (its own action)", "committed"),
    ("durations and lead times from the performing party (vendor, carrier, subcontractor, engineer)", "committed"),
    ("dates from a vendor, carrier or the GC (delivery is not in their sole control)", "forecast"),
    ("money", "committed"),
    ("anything else", "other"),
]


# --------------------------------------------------------------------------- data


@dataclass
class Claim:
    fact: Fact
    extractor: str
    sender: str
    sender_role: str
    source_type: str
    thread: str
    modality: str  # assertion | option | conditional | question
    value_span: tuple[int, int]
    entity: str
    event: str
    subject_basis: str  # sentence | explicit_np | list_header | subject_line | sender | event | table | untracked | none
    role_basis: str
    rank: int = 0
    correction: bool = False
    sent_day: int = 0
    flags: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.fact.id

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.fact.subject, self.fact.attribute, self.fact.role)

    @property
    def doc_id(self) -> str:
        return self.fact.source.doc_id

    @property
    def effective_day(self) -> int:
        return self.fact.effective_day if self.fact.effective_day is not None else self.sent_day

    @property
    def maintained(self) -> bool:
        return (self.modality == "assertion" and self.fact.attribute in MAINTAINED and bool(self.entity)
                and not self.entity.startswith("UNTRACKED:") and self.fact.role != "other")

    @property
    def semantic_ok(self) -> bool:
        return all(v.verdict == "confirmed" for v in self.fact.verification if v.level == "code")

    @property
    def needs_human_if_decision_relevant(self) -> bool:
        """C6: a semantic check refuted the claim (value does not parse back, subject not named, inconsistent),
        or the value has several readings. V4 decides whether the decision depends on it. 'unclear' checks
        (subject from context, role from a default rule) only lower the confidence."""
        refuted = any(v.verdict == "refuted" for v in self.fact.verification if v.level == "code")
        return refuted or len(self.fact.alternatives) > 1

    def to_dict(self) -> dict:
        d = self.fact.model_dump()
        d.update({"extractor": self.extractor, "sender": self.sender, "sender_role": self.sender_role,
                  "source_type": self.source_type, "thread": self.thread, "modality": self.modality,
                  "value_span": list(self.value_span), "entity": self.entity, "event": self.event,
                  "subject_basis": self.subject_basis, "role_basis": self.role_basis, "rank": self.rank,
                  "correction": self.correction, "maintained": self.maintained, "semantic_ok": self.semantic_ok,
                  "needs_human_if_decision_relevant": self.needs_human_if_decision_relevant,
                  "flags": list(self.flags), "notes": list(self.notes)})
        return d


@dataclass
class DocExtraction:
    doc_id: str
    version: int
    claims: list[Claim] = field(default_factory=list)
    excluded: list[tuple[int, int]] = field(default_factory=list)
    quoted: list[tuple[int, int]] = field(default_factory=list)
    quoted_values_ignored: list[dict] = field(default_factory=list)
    negated_values: list[dict] = field(default_factory=list)
    corrections: list[threads.Correction] = field(default_factory=list)
    model_candidates: list[dict] = field(default_factory=list)
    model_skipped: list[dict] = field(default_factory=list)
    usage: list[ModelUsage] = field(default_factory=list)


@dataclass
class ExtractContext:
    day0: dt.date
    aliases: AliasTable
    sender_roles: dict[str, str] = field(default_factory=dict)  # address or domain -> role override
    own_conventions: dict[str, list[str]] = field(default_factory=dict)  # sender address -> ["MDY", "DMY", ...]
    model: Optional[str] = None  # model id for the optional model extractor (None = not requested)

    @classmethod
    def build(cls, documents: Iterable[Document], day0: dt.date | str, aliases: AliasTable,
              sender_roles: Optional[dict[str, str]] = None, model: Optional[str] = None) -> "ExtractContext":
        if isinstance(day0, str):
            day0 = dt.date.fromisoformat(day0)
        own: dict[str, list[str]] = {}
        for d in sorted(documents, key=lambda x: (x.doc_id, x.version)):
            ex = threads.quoted_spans(d) + threads.header_spans(d)
            own.setdefault(auth.sender_address(d.sender), []).extend(unambiguous_conventions(d.text, ex))
        return cls(day0=day0, aliases=aliases, sender_roles=dict(sender_roles or {}), own_conventions=own,
                   model=model)

    @classmethod
    def from_state(cls, state: ProjectState, documents: Optional[Iterable[Document]] = None,
                   aliases: Optional[AliasTable] = None, sender_roles: Optional[dict[str, str]] = None,
                   model: Optional[str] = None) -> "ExtractContext":
        docs = list(documents if documents is not None else state.documents)
        table = AliasTable.from_state(state)
        if aliases is not None:
            table = table.merged(aliases)
        return cls.build(docs, state.day0_date, table, sender_roles, model)


# --------------------------------------------------------------------------- segmentation


@dataclass
class Sentence:
    start: int
    end: int
    header: Optional[tuple[int, int]] = None  # list-introduction line for list items
    label_end: Optional[int] = None  # end of "label:" for "label: value" items


def _sentences(text: str, excluded: list[tuple[int, int]]) -> list[Sentence]:
    out: list[Sentence] = []
    lines = []
    pos = 0
    for raw in text.split("\n"):
        lines.append((pos, pos + len(raw)))
        pos += len(raw) + 1
    prev_header: Optional[tuple[int, int]] = None
    prev_was_item = False
    blank_run = 0
    for ls, le in lines:
        line = text[ls:le]
        if not line.strip():
            blank_run += 1
            if blank_run > 1:
                prev_header = None
            continue
        if threads.overlaps(ls, le, excluded) and all(threads.in_spans(i, excluded) for i in range(ls, le)
                                                     if not text[i].isspace()):
            blank_run = 0
            continue
        if line.count("|") >= 2:
            blank_run = 0
            continue  # table rows are handled by _tables
        is_item = bool(_LIST_MARK.match(line))
        header = prev_header if is_item else None
        body_start = ls + (_LIST_MARK.match(line).end() if is_item else len(line) - len(line.lstrip()))
        for s, e in _split_line(text, body_start, le):
            seg = text[s:e]
            colon = re.match(r"[^:]{2,80}?:\s+", seg)
            out.append(Sentence(s, e, header, s + colon.end() if colon else None))
        if not is_item:
            prev_header = (ls, le) if line.rstrip().endswith(":") else None
        elif prev_header is None and prev_was_item:
            prev_header = None
        prev_was_item = is_item
        blank_run = 0
    return out


def _split_line(text: str, s: int, e: int) -> list[tuple[int, int]]:
    spans = []
    cur = s
    for m in re.finditer(r"[.!?](?=\s+[A-Z0-9(\"'“])", text[s:e]):
        cut = s + m.end()
        if _ABBREV.search(text[max(cur, cut - 6):cut]):
            continue
        if re.search(r"\d\.$", text[cut - 2:cut]) and re.match(r"\s+\d", text[cut:cut + 3]):
            continue
        spans.append((cur, cut))
        cur = cut
        while cur < e and text[cur].isspace():
            cur += 1
    spans.append((cur, e))
    out = []
    for a, b in spans:
        while b > a and text[b - 1].isspace():
            b -= 1
        if b > a:
            out.append((a, b))
    return out


def _clause_bounds(text: str, sent: Sentence, pos: int) -> tuple[int, int]:
    a, b = sent.start, sent.end
    for m in _CLAUSE_SPLIT.finditer(text, sent.start, sent.end):
        if m.end() <= pos:
            a = max(a, m.end())
        elif m.start() >= pos:
            b = min(b, m.start())
            break
    return a, b


# --------------------------------------------------------------------------- value finders


@dataclass
class _Value:
    start: int
    end: int
    kind: str  # date | duration | duration_range | money | status | incoterm | po | probability
    value: dict
    readings: list[tuple[dict, float, str]] = field(default_factory=list)  # (value, probability, note)
    attribute: str = ""
    flags: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    mention: Optional[DateMention] = None


def _date_value(r, day0: dt.date, qualifier: str = "") -> dict:
    if r.start == r.end:
        v = {"kind": "date", "date": r.start.isoformat(), "day": project_day(r.start, day0)}
    else:
        v = {"kind": "date_range", "start": r.start.isoformat(), "end": r.end.isoformat(),
             "start_day": project_day(r.start, day0), "end_day": project_day(r.end, day0)}
    if qualifier:
        v["qualifier"] = qualifier
    return v


def _num_value(s: str) -> Optional[float]:
    s = s.lower().strip()
    if s in NUMBER_WORDS:
        return float(NUMBER_WORDS[s])
    try:
        return float(s)
    except ValueError:
        return None


def parse_duration_text(t: str) -> Optional[dict]:
    """Parse a duration span on its own (used by the C6 round-trip check)."""
    m = _DUR_RANGE.search(t)
    if m:
        f = _unit_days(m.group("u"), m.group("cal"))
        if f is None:
            return None
        return {"kind": "duration_range", "min_days": round(int(m.group("a")) * f),
                "max_days": round(int(m.group("b")) * f)}
    m = _DUR.search(t)
    if not m:
        return None
    n = _num_value(m.group("n"))
    f = _unit_days(m.group("u"), m.group("cal"))
    if n is None or f is None:
        return None
    days = int(m.group("pn")) if m.group("pn") else round(n * f)
    return {"kind": "duration", "days": days}


def _unit_days(u: str, cal: Optional[str]) -> Optional[float]:
    u = u.lower()
    if u.startswith("day"):
        return 7 / 5 if cal and cal.strip().lower() in ("working", "business") else 1.0
    if u.startswith("w"):
        return 7.0
    if u.startswith("month"):
        return 30.44
    return None


def parse_money_text(t: str) -> Optional[dict]:
    m = _MONEY.search(t)
    if not m:
        return None
    return _money_value(m)


def _money_value(m: re.Match) -> dict:
    cur = m.group("cur").strip().rstrip(".").upper().replace("US$", "USD").replace("$", "USD")
    cur = {"₹": "INR", "RS": "INR", "€": "EUR", "£": "GBP"}.get(cur, cur)
    amt = float(m.group("amt").replace(",", ""))
    mult = (m.group("mult") or "").lower()
    amt *= {"k": 1e3, "m": 1e6, "million": 1e6, "mn": 1e6, "lakh": 1e5, "lakhs": 1e5, "crore": 1e7,
            "crores": 1e7}.get(mult, 1.0)
    return {"kind": "money", "amount": amt, "currency": cur}


def parse_status_text(t: str) -> Optional[dict]:
    m = _STATUS_ANY.search(t)
    if not m:
        return None
    return {"kind": "status", "status": next(k for k, _p in STATUS_VOCAB if m.group(k))}


def parse_incoterm_text(t: str) -> Optional[dict]:
    m = _INCOTERM.search(t)
    if not m:
        return None
    return _incoterm_value(m)


def _incoterm_value(m: re.Match) -> dict:
    term = (m.group("t") or "").upper() or INCOTERM_WORDS.get(re.sub(r"\s+", " ", m.group("w").lower()), "")
    if not term:
        term = INCOTERM_WORDS.get(m.group("w").lower().replace("-", " "), m.group("w").upper())
    v = {"kind": "incoterm", "term": term, "group": "origin" if term in ORIGIN_TERMS else "destination"}
    if m.groupdict().get("place"):
        v["place"] = m.group("place")
    return v


def parse_po_text(t: str) -> Optional[dict]:
    m = _PO.search(t)
    return {"kind": "po", "number": m.group("n").upper()} if m else None


def parse_probability_text(t: str) -> Optional[dict]:
    m = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%", t)
    return {"kind": "probability", "p": round(float(m.group(1)) / 100, 6)} if m else None


# --------------------------------------------------------------------------- extraction


class _DocWork:
    def __init__(self, doc: Document, ctx: ExtractContext):
        self.doc = doc
        self.ctx = ctx
        self.text = doc.text
        self.quoted = threads.quoted_spans(doc)
        self.excluded = threads._merge(self.quoted + threads.header_spans(doc))
        self.sender = auth.sender_address(doc.sender)
        self.sender_role = auth.classify_sender(doc.sender, ctx.sender_roles)
        self.source_type = auth.source_type(doc, self.sender_role)
        self.thread = threads.thread_key(doc)
        self.eff = doc.effective_day if doc.effective_day is not None else doc.sent_day
        self.anchor = ctx.day0 + dt.timedelta(days=doc.sent_day)
        to = _TO_LINE.search(doc.text)
        own = [c for c in ctx.own_conventions.get(self.sender, [])]
        self.prior: LocalePrior = locale_prior(doc.sender, to.group(1) if to else "", own)
        self.corrections = threads.corrections(doc, self.excluded)
        self.out = DocExtraction(doc.doc_id, doc.version, excluded=self.excluded, quoted=self.quoted,
                                 corrections=self.corrections)

    # ------------------------------------------------------------------ sentence-level values
    def values_in(self, sent: Sentence) -> list[_Value]:
        t, s, e = self.text, sent.start, sent.end
        vals: list[_Value] = []
        seg = t[s:e]
        for m in find_dates(seg, self.anchor, self.prior):
            vals.append(_Value(s + m.start, s + m.end, "date", {}, mention=m, flags=list(m.flags)))
        # relative dates are kept only in sentences about a point event ("ship", "arrive", ...); "in two weeks"
        # also needs no duration marker ("takes", "review in", ...), else it is a duration
        for v in list(vals):
            if v.mention.kind == "relative":
                strict = bool(re.match(r"(?i)(in|within)\s", v.mention.text))
                if not self._relative_is_date(sent, v, strict) or re.match(r"'s\b", t[v.end:v.end + 3]):
                    vals.remove(v)
        taken = [(v.start, v.end) for v in vals]
        for m in _DUR_RANGE.finditer(t, s, e):
            if threads.overlaps(m.start(), m.end(), taken):
                continue
            f = _unit_days(m.group("u"), m.group("cal"))
            if f is None:
                continue
            a, b = int(m.group("a")), int(m.group("b"))
            if a >= b:
                continue
            vals.append(_Value(m.start("a"), m.end(), "duration_range",
                               {"kind": "duration_range", "min_days": round(a * f), "max_days": round(b * f)}))
            taken.append((m.start(), m.end()))
        for m in _DUR.finditer(t, s, e):
            if threads.overlaps(m.start(), m.end(), taken):
                continue
            n = _num_value(m.group("n"))
            f = _unit_days(m.group("u"), m.group("cal"))
            if n is None or f is None:
                continue
            notes, flags = [], []
            days = round(n * f)
            unit = m.group("u").lower()
            if m.group("pn"):
                pn = int(m.group("pn"))
                if pn != days:
                    flags.append(f"inconsistent: {m.group('n')} {unit} = {days} days but the parenthesis says {pn}")
                days = pn
            if f not in (1.0, 7.0):
                notes.append(f"{m.group(0).strip()} converted to about {days} calendar days (approximation)")
            vals.append(_Value(m.start(), m.end(), "duration",
                               {"kind": "duration", "days": days, "amount": n, "unit": unit.rstrip("s")},
                               flags=flags, notes=notes))
            taken.append((m.start(), m.end()))
        for m in _MONEY.finditer(t, s, e):
            if threads.overlaps(m.start(), m.end(), taken):
                continue
            v = _money_value(m)
            end = m.end()
            pd = _PER_DAY.match(t, m.end())
            if pd:
                v["per"] = "day"
                end = pd.end()
            vals.append(_Value(m.start(), end, "money", v))
            taken.append((m.start(), end))
        for m in _PERCENT.finditer(t, s, e):
            vals.append(_Value(m.start(), m.end(), "probability",
                               {"kind": "probability", "p": round(float(m.group("p")) / 100, 6)}))
        for m in _INCOTERM.finditer(t, s, e):
            if threads.overlaps(m.start(), m.end(), taken):
                continue
            vals.append(_Value(m.start(), m.end(), "incoterm", _incoterm_value(m)))
        for m in _PO.finditer(t, s, e):
            if threads.overlaps(m.start("n"), m.end("n"), taken):
                continue
            vals.append(_Value(m.start(), m.end(), "po", {"kind": "po", "number": m.group("n").upper()}))
        for m in _STATUS_ANY.finditer(t, s, e):
            lead = t[max(s, m.start() - 40):m.start()]
            if not _STATUS_LEAD.search(lead):
                continue
            if _STATUS_BLOCK.search(t[sent.start:m.start()]):
                continue
            st = next(k for k, _p in STATUS_VOCAB if m.group(k))
            vals.append(_Value(m.start(), m.end(), "status", {"kind": "status", "status": st}))
        vals = [v for v in vals if not threads.overlaps(v.start, v.end, self.excluded)]
        return sorted(vals, key=lambda v: (v.start, v.end))

    def _relative_is_date(self, sent: Sentence, v: _Value, strict: bool = True) -> bool:
        seg = self.text[sent.start:sent.end]
        if strict and re.search(r"\btakes?\b|\binstead of\b|\bcalendar days\b|\breview\b|\bturnaround\b|\bbuilt in\b|"
                     r"\blead[- ]?time\b|\breply\b|\breport\b|\bdelivers in\b", seg, re.I):
            return False
        ca, cb = _clause_bounds(self.text, sent, v.start)
        return bool(_POINT_EVENT.search(self.text[ca:cb]))

    # ------------------------------------------------------------------ decisions
    def modality(self, sent: Sentence, v: _Value) -> str:
        seg = self.text[sent.start:sent.end]
        header = self.text[sent.header[0]:sent.header[1]] if sent.header else ""
        if seg.rstrip().endswith("?"):
            return "question"
        if v.attribute in ("offer_deadline", "saving_days", "hold_days", "deposit"):
            return "option"
        if v.kind == "money" and (OFFER_CONTEXT.search(seg) or OFFER_CONTEXT.search(header)
                                  or re.search(r"\bconfirm\w*", seg, re.I)):
            return "option"
        if OPTION_STRONG.search(seg) or OPTION_STRONG.search(header):
            return "option"
        if CONDITIONAL.search(seg) or CONDITIONAL_MAY.search(seg):
            return "conditional"
        if OPTION_WEAK.search(seg):
            return "option"
        return "assertion"

    def event(self, sent: Sentence, v: _Value, incoterm: Optional[dict]) -> tuple[str, str]:
        t = self.text
        if v.attribute == "offer_deadline" or v.attribute in ("deposit", "hold_days"):
            return "booking", "offer"
        if v.kind == "status":
            return "submittal", "status"
        if v.kind == "po":
            return "order", "po"
        if v.kind == "incoterm":
            return "delivery", "incoterm"
        if v.kind == "date" and incoterm is not None:
            return ("ship" if incoterm["group"] == "origin" else "delivery"), f"incoterm {incoterm['term']}"
        is_dur = v.kind in ("duration", "duration_range")
        # event words inside an "if ..." clause describe the condition, not the value (unless the value is in it)
        mask = [(m.start(), m.end()) for m in _IF_CLAUSE.finditer(t, sent.start, sent.end)]
        mask = [] if threads.overlaps(v.start, v.end, mask) else mask

        def evs(a: int, b: int, text: Optional[str] = None) -> list[tuple[int, int, str]]:
            src = t if text is None else text
            return [x for x in events_in(src, a, b)
                    if not (is_dur and x[2] in ("submittal", "order"))
                    and (text is not None or not threads.overlaps(x[0], x[1], mask))]

        if sent.label_end is not None and v.start >= sent.label_end - 1 and \
                not t[sent.label_end:v.start].strip(" ()~"):
            found = evs(sent.start, sent.label_end)
            if found:
                return found[0][2], "label"
        ca, cb = _clause_bounds(t, sent, v.start)
        before = [x for x in evs(sent.start, v.start) if x[1] <= v.start]
        in_clause = [x for x in before if x[0] >= ca]
        if in_clause:
            return in_clause[-1][2], "clause"
        after = evs(v.end, cb)
        if after:
            return after[0][2], "clause_after"
        if before:
            return before[-1][2], "sentence"
        after = evs(v.end, sent.end)
        if after:
            return after[0][2], "sentence_after"
        if sent.header:
            found = evs(*sent.header)
            if found:
                return found[-1][2], "list_header"
        subj = self.doc.subject or ""
        found = evs(0, len(subj), subj)
        if found:
            return found[-1][2], "subject_line"
        return "", "none"

    def entity(self, sent: Sentence, v: _Value, event: str) -> tuple[str, str, list[str]]:
        """Entity for a value: an explicit untracked noun phrase ("the attic stock will ship"), else the best
        alias in the sentence, the list header, the subject line, the sender (in that order). Weak aliases
        (vendor first names, "Hall 2") only count inside the sentence. An entity named nearby whose activities do
        not include the event is used only if no level has a compatible one; the unique entity owning the event
        is used only when no alias is found anywhere."""
        t, al = self.text, self.ctx.aliases
        notes: list[str] = []
        subj = self.doc.subject or ""
        if v.kind == "date" and event in ("ship", "delivery"):
            for m in _EXPLICIT_NP.finditer(t, sent.start, v.start):
                np_ = m.group("np").strip()
                if al.mentions(np_):
                    break
                if np_.split()[-1].lower() in _GENERIC_NP or len(np_) < 3:
                    break
                ctx_key = self._best(al.mentions(subj), event, None, None, 1, True)
                if ctx_key:
                    notes.append(f"the document subject names {ctx_key}, but the sentence names "
                                 f"'{np_}', which is not a tracked subject")
                return "UNTRACKED:" + re.sub(r"[^a-z0-9]+", "-", np_.lower()).strip("-"), "untracked", notes
        levels = [("sentence", al.mentions(t, sent.start, sent.end), v.start, v.end, 0)]
        if sent.header:
            levels.append(("list_header", al.mentions(t, *sent.header), None, None, 1))
        levels.append(("subject_line", al.mentions(subj), None, None, 1))
        levels.append(("sender", al.mentions(self.doc.sender or ""), None, None, 1))
        for basis, ms, vs, ve, min_w in levels:
            got = self._best(ms, event, vs, ve, min_w, False)
            if got:
                return self._refine(got, event), basis, notes
        for basis, ms, vs, ve, _min_w in levels[:-1]:
            got = self._best(ms, event, vs, ve, 2, True)
            if got:
                notes.append(f"{got} has no '{event}' activity; kept as named in the {basis.replace('_', ' ')}")
                return got, basis, notes
        if event and not any(m.weights.get(k, 0) >= 1 for _b, ms, *_ in levels for m in ms for k in m.keys):
            owners = sorted(k for k, e in al.entities.items() if event in e.activities)
            if len(owners) == 1:
                return owners[0], "event", notes
        return "", "none", notes

    def _compatible(self, key: str, event: str) -> bool:
        ent = self.ctx.aliases.entities.get(key)
        if ent is None:
            return False
        if event in ("", "booking", "order", "submittal"):
            return True
        if not ent.activities:
            return ent.kind != "submittal"
        return ent.activity_for(event) is not None

    def _best(self, mentions, event: str, vs: Optional[int], ve: Optional[int], min_w: int,
              allow_incompatible: bool) -> Optional[str]:
        al = self.ctx.aliases
        cands = []
        for m in mentions:
            for k in m.keys:
                w = m.weights.get(k, 2)
                key = k
                if w < min_w:
                    continue
                if not self._compatible(key, event):
                    parent = al.entities[k].parent if k in al.entities else ""
                    if parent and self._compatible(parent, event):
                        key, w = parent, w - 1
                    elif not allow_incompatible:
                        continue
                kind = al.entities[key].kind
                pref = 1 if (event in ("review", "submittal") and kind == "submittal") or \
                    (event not in ("review", "submittal") and kind != "submittal") else 0
                if vs is None:
                    dist = 0
                elif m.end <= vs:
                    dist = vs - m.end
                else:
                    dist = m.start - (ve or vs) + 10
                cands.append((-pref, -(1 if w >= 2 else 0), dist, -w, key))
        if not cands:
            return None
        cands.sort()
        return cands[0][-1]

    def _refine(self, key: str, event: str) -> str:
        al = self.ctx.aliases
        ent = al.entities.get(key)
        if ent and ent.kind != "submittal" and event in ("review", "submittal"):
            subs = [k for k, e in al.entities.items() if e.parent == key and e.kind == "submittal"]
            if len(subs) == 1:
                return subs[0]
        return key

    def role(self, sent: Sentence, v: _Value, modality: str) -> tuple[str, str]:
        t = self.text
        if v.attribute == "offer_deadline":
            return "committed", "attribute offer_deadline (the sender's offer terms)"
        ca, cb = _clause_bounds(t, sent, v.start)
        hits = []
        for role, rx in ROLE_KEYWORDS:
            for m in rx.finditer(t, sent.start, sent.end):
                if v.start <= m.start() < v.end:
                    continue
                if role == "actual" and _MODAL_BEFORE.search(t[max(sent.start, m.start() - 20):m.start()]):
                    continue  # "will be delivered on" is a plan, not an actual
                hits.append((role, m.start(), m.end(), m.group(0)))
        in_clause = [h for h in hits if ca <= h[1] < cb]
        if in_clause:
            def score(h):
                d = v.start - h[2] if h[2] <= v.start else h[1] - v.end + 15
                return (max(d, 0), ROLE_PRIORITY[h[0]])
            h = min(in_clause, key=score)
            return h[0], f"keyword '{h[3]}'"
        if hits:
            h = min(hits, key=lambda h: (ROLE_PRIORITY[h[0]], abs(h[1] - v.start)))
            return h[0], f"keyword '{h[3]}' (sentence)"
        return self.default_role(v, modality)

    def default_role(self, v: _Value, modality: str) -> tuple[str, str]:
        st, sr, a = self.source_type, self.sender_role, v.attribute
        if modality == "option":
            return "committed", "default: an offer stands as stated"
        if modality == "conditional":
            return "forecast", "default: a conditional value is a forecast outcome"
        if st in ("contract", "po", "po_ack"):
            return "committed", f"default: {st}"
        if st in ("submittal_log", "shipping_notice", "inspection_report", "receiving_record"):
            return "actual", f"default: {st} records what happened"
        if st == "owner_schedule":
            return "required", "default: owner schedule"
        if st == "schedule":
            return "forecast", "default: GC schedule"
        if a == "status":
            return "actual", "default: a status is the current state"
        if a == "po_number":
            return "other", "default: identifier"
        if v.kind == "probability":
            return ("required", "default: owner") if sr == "owner" else ("forecast", "default: stated probability")
        if sr == "owner":
            return "required", "default: the owner states requirements"
        if a in ("start_date", "not_before", "incoterm"):
            return "committed", "default: the sender's own action / terms"
        if v.kind in ("duration", "duration_range") and sr in ("vendor", "carrier", "subcontractor",
                                                              "engineer of record"):
            return "committed", "default: duration stated by the performing party"
        if v.kind == "date":
            return "forecast", "default: a date from a vendor / carrier / GC is a forecast unless committed"
        if v.kind == "money":
            return "committed", "default: a stated price"
        return "other", "default: no rule"

    def date_attribute(self, sent: Sentence, v: _Value, prev: Optional[_Value]) -> tuple[str, str]:
        t = self.text
        pre = t[sent.start:v.start]
        seg = t[sent.start:sent.end]
        header = t[sent.header[0]:sent.header[1]] if sent.header else ""
        offer_ctx = bool(OFFER_CONTEXT.search(seg) or OFFER_CONTEXT.search(header) or _MONEY.search(seg))
        q = _QUALIFIER.search(pre)
        qual = q.group(1).lower() if q else ""
        if prev is not None and prev.attribute == "offer_deadline" and \
                re.fullmatch(r"\s*(?:or|and|to|-|–)\s*", t[prev.end:v.start]):
            return "offer_deadline", qual
        if offer_ctx and _OFFER_DEADLINE.search(pre):
            return "offer_deadline", qual
        if _NOT_BEFORE.search(pre):
            return "not_before", "not before"
        if _START.search(pre):
            return "start_date", qual
        if _FINISH.search(pre):
            return "finish_date", qual
        if _DUE.search(pre):
            return "due_date", qual
        return "date", qual

    def duration_attribute(self, sent: Sentence, v: _Value) -> str:
        t = self.text
        pre = t[sent.start:v.start]
        if _SAVE_BEFORE.search(pre) or _SAVE_AFTER.match(t, v.end):
            return "saving_days"
        if _SHIFT_BEFORE.search(pre) or _SHIFT_AFTER.match(t, v.end):
            return "shift_days"
        if _HOLD_BEFORE.search(pre):
            return "hold_days"
        if _LEAD.search(t[sent.start:sent.end]):
            return "lead_time_days"
        return "duration_days"

    def negated(self, sent: Sentence, v: _Value) -> Optional[str]:
        pre = self.text[sent.start:v.start]
        if _CHANGE_FROM.search(pre):
            return "old value in a change ('moved from X to Y')"
        if _NEG_PREFIX.search(pre):
            return "negated / superseded value ('not', 'instead of', 'previously')"
        if v.kind == "date" and _NEG_PREFIX_DATE.search(pre):
            return "old value ('was')"
        if v.kind == "date" and _REFERENCE_PREFIX.search(pre):
            return "reference date (as of / dated / e-mail of)"
        if v.kind in ("duration", "duration_range") and re.search(r"\bthe\s+$", pre, re.I):
            return "reference to an earlier stated duration ('the 60 days')"
        return None

    # ------------------------------------------------------------------ claims
    def make_claims(self, sent: Sentence, v: _Value, incoterm: Optional[dict], extractor: str,
                    entity_override: Optional[tuple[str, str]] = None, role_override: Optional[tuple[str, str]] = None,
                    quote_span: Optional[tuple[int, int]] = None, modality: Optional[str] = None) -> list[Claim]:
        t = self.text
        event, ev_basis = self.event(sent, v, incoterm) if entity_override is None or not entity_override[1] \
            else (entity_override[1], "table")
        modality = modality or self.modality(sent, v)
        if entity_override is not None:
            keys = [(entity_override[0], "table", [])]
        else:
            keys = []
            each = re.match(r"\s*each\b", t[v.end:v.end + 8], re.I) or \
                re.search(r"\beach\s*$", t[sent.start:v.start], re.I)
            if each:
                ca, _cb = _clause_bounds(t, sent, v.start)
                label_end = sent.label_end or v.start
                ms = self.ctx.aliases.mentions(t, sent.start, min(label_end, v.start))
                for m in ms:
                    k = self._best([m], event, None, None, 0, False)
                    if k:
                        keys.append((self._refine(k, event), "sentence", []))
            if not keys:
                keys = [self.entity(sent, v, event)]
        role, role_basis = role_override or self.role(sent, v, modality)
        qs, qe = quote_span or (sent.start, sent.end)
        quote = t[qs:qe]
        out = []
        seen = set()
        for key, basis, notes in keys:
            if key in seen:
                continue
            seen.add(key)
            subject = f"{key or '?'}.{event}" if event else (key or "?")
            value, alts, conf = self._value_and_readings(v)
            fid = f"EV:{self.doc.doc_id}:v{self.doc.version}:{v.start}-{v.end}:{v.attribute}:{subject}"
            mandatory = v.attribute == "status" or self.source_type == "contract"
            fact = Fact(id=fid, value=value, source=SourceRef(doc_id=self.doc.doc_id, start=qs, end=qe, quote=quote),
                        role=role, authority=self.sender_role, confidence=conf, alternatives=alts,
                        subject=subject, attribute=v.attribute, effective_day=self.eff, doc_version=self.doc.version,
                        mandatory_verification=mandatory)
            c = Claim(fact=fact, extractor=extractor, sender=self.sender, sender_role=self.sender_role,
                      source_type=self.source_type, thread=self.thread, modality=modality,
                      value_span=(v.start, v.end), entity=key, event=event, subject_basis=basis,
                      role_basis=role_basis, rank=auth.rank(event, role, self.source_type),
                      correction=bool(self.corrections), sent_day=self.doc.sent_day,
                      flags=list(v.flags), notes=list(v.notes) + notes + [f"event from {ev_basis}"])
            out.append(c)
        return out

    def _value_and_readings(self, v: _Value) -> tuple[dict, list[Reading], float]:
        if not v.readings:
            return v.value, [], 1.0
        alts = [Reading(value=val, probability=p, note=n) for val, p, n in v.readings]
        primary = max(v.readings, key=lambda r: r[1])
        return primary[0], (alts if len(alts) > 1 else []), primary[1]


def extract(doc: Document, ctx: ExtractContext) -> DocExtraction:
    """All claims in one document (rules, then the optional model extractor for leftover sentences)."""
    w = _DocWork(doc, ctx)
    t = doc.text
    sentences = _sentences(t, w.excluded)
    for sent in sentences:
        vals = w.values_in(sent)
        incoterm = next((v.value for v in vals if v.kind == "incoterm"), None)
        prev_date: Optional[_Value] = None
        sent_claims: list[Claim] = []
        for v in vals:
            neg = w.negated(sent, v)
            if neg:
                w.out.negated_values.append({"doc_id": doc.doc_id, "start": v.start, "end": v.end,
                                             "text": t[v.start:v.end], "reason": neg})
                continue
            if v.kind == "date":
                attr, qual = w.date_attribute(sent, v, prev_date)
                v.attribute = attr
                rs = v.mention.readings
                v.readings = [(_date_value(r, ctx.day0, qual), r.probability, r.note) for r in rs]
                v.value = v.readings[0][0] if len(v.readings) == 1 else max(v.readings, key=lambda r: r[1])[0]
                if len(v.readings) == 1:
                    v.readings = []
                if v.mention.year_inferred:
                    v.notes.append("year inferred from the sent date")
                prev_date = v
            elif v.kind in ("duration", "duration_range"):
                v.attribute = w.duration_attribute(sent, v)
            elif v.kind == "money":
                seg = t[sent.start:sent.end]
                v.attribute = "deposit" if re.search(r"\bdeposit\b", seg, re.I) else \
                    ("cost_per_day" if v.value.get("per") == "day" else "cost")
            elif v.kind == "status":
                v.attribute = "status"
            elif v.kind == "incoterm":
                v.attribute = "incoterm"
            elif v.kind == "po":
                v.attribute = "po_number"
            elif v.kind == "probability":
                v.attribute = "probability"
            sent_claims.extend(w.make_claims(sent, v, incoterm, f"{RULES_ID}:{v.kind}"))
        w.out.claims.extend(sent_claims)
        if not sent_claims and not vals:
            ms = ctx.aliases.mentions(t, sent.start, sent.end)
            if ms:
                w.out.model_candidates.append({"doc_id": doc.doc_id, "start": sent.start, "end": sent.end,
                                               "text": t[sent.start:sent.end]})
    _tables(w)
    _quoted_values(w)
    if w.out.model_candidates:
        from cpath.evidence import model as model_ex
        model_ex.run(w, sentences)
    from cpath.evidence.checks import check_claim
    for c in w.out.claims:
        check_claim(c, doc, ctx, w.prior)
    w.out.claims.sort(key=lambda c: (c.value_span, c.fact.attribute, c.fact.subject))
    return w.out


def extract_facts(doc: Document, ctx: ExtractContext) -> list[Fact]:
    return [c.fact for c in extract(doc, ctx).claims]


# --------------------------------------------------------------------------- tables

_HDR_ID = re.compile(r"^(?:activity\s*id|id|item|ref|activity|submittal|no\.?)$", re.I)
_HDR_DUR = re.compile(r"^(?:duration|dur\.?|days)\b", re.I)
_HDR_DUE = re.compile(r"^(?:due|due date|required|need by|required by)$", re.I)
_HDR_STATUS = re.compile(r"^status$", re.I)
_HDR_ETA = re.compile(r"^(?:eta|delivery|delivery date|ship date|ship|forecast)$", re.I)


def _tables(w: _DocWork) -> None:
    t = w.text
    lines = []
    pos = 0
    for raw in t.split("\n"):
        lines.append((pos, pos + len(raw)))
        pos += len(raw) + 1
    header: Optional[list[tuple[int, int, str]]] = None
    cols: dict[str, int] = {}
    for ls, le in lines:
        line = t[ls:le]
        if line.count("|") < 2 or threads.overlaps(ls, le, w.quoted):
            header, cols = None, {}
            continue
        cells = []
        cs = ls
        for part in line.split("|"):
            ce = cs + len(part)
            a, b = cs, ce
            while a < b and t[a].isspace():
                a += 1
            while b > a and t[b - 1].isspace():
                b -= 1
            cells.append((a, b, t[a:b]))
            cs = ce + 1
        if header is None:
            names = [c[2] for c in cells]
            found = {}
            for i, n in enumerate(names):
                for role, rx in (("id", _HDR_ID), ("duration", _HDR_DUR), ("due", _HDR_DUE), ("status", _HDR_STATUS),
                                 ("eta", _HDR_ETA)):
                    if role not in found and rx.match(n):
                        found[role] = i
            if "id" in found and len(found) >= 2:
                header, cols = cells, found
            continue
        _table_row(w, cells, cols, (ls, le))


def _table_row(w: _DocWork, cells, cols: dict[str, int], line_span: tuple[int, int]) -> None:
    t, al = w.text, w.ctx.aliases
    if len(cells) <= cols["id"]:
        return
    ida, idb, ident = cells[cols["id"]]
    key, event = "", ""
    if ident in al.activity_index:
        key, event = al.activity_index[ident]
    elif ident in al.entities:
        key = ident
    else:
        ms = al.mentions(t, line_span[0], line_span[1])
        if ms:
            key = ms[0].keys[0]
    if not key:
        return
    qs, qe = line_span[0] + (len(t[line_span[0]:line_span[1]]) - len(t[line_span[0]:line_span[1]].lstrip())), \
        line_span[0] + len(t[line_span[0]:line_span[1]].rstrip())
    sent = Sentence(qs, qe)
    unit_days = "calendar days" if re.search(r"durations? in calendar days|calendar days", t, re.I) else "days"
    for role_name, idx in cols.items():
        if role_name == "id" or idx >= len(cells):
            continue
        a, b, cell = cells[idx]
        if not cell:
            continue
        v: Optional[_Value] = None
        ev = event
        if role_name == "duration" and re.fullmatch(r"\d+", cell):
            v = _Value(a, b, "duration", {"kind": "duration", "days": int(cell), "amount": int(cell), "unit": "day"},
                       attribute="duration_days", notes=[f"table column in {unit_days}"])
        elif role_name in ("due", "eta"):
            ms = find_dates(cell, w.anchor, w.prior)
            if ms:
                m = ms[0]
                attr = "due_date" if role_name == "due" else "date"
                rs = [(_date_value(r, w.ctx.day0), r.probability, r.note) for r in m.readings]
                v = _Value(a + m.start, a + m.end, "date", max(rs, key=lambda r: r[1])[0],
                           readings=rs if len(rs) > 1 else [], attribute=attr, mention=m)
                ev = "submittal" if (al.entities.get(key) and al.entities[key].kind == "submittal") else \
                    (event or "delivery")
        elif role_name == "status":
            p = parse_status_text(cell)
            if p:
                v = _Value(a, b, "status", p, attribute="status")
                ev = "submittal"
        if v is None:
            continue
        modality = "assertion"
        role = w.default_role(v, modality)
        w.out.claims.extend(w.make_claims(sent, v, None, f"{RULES_ID}:table", entity_override=(key, ev),
                                          role_override=role, quote_span=(qs, qe), modality=modality))


def _quoted_values(w: _DocWork) -> None:
    """Values inside quoted text are reported (for transparency) and never become claims."""
    t = w.text
    for s, e in w.quoted:
        for m in find_dates(t[s:e], w.anchor, w.prior):
            w.out.quoted_values_ignored.append({"doc_id": w.doc.doc_id, "start": s + m.start, "end": s + m.end,
                                                "text": m.text, "kind": "date"})
