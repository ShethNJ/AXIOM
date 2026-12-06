"""Date understanding for evidence extraction (PLAN §4.C C2).

Every mention found in a text comes back as a `DateMention` with an exact character span and one or more
`DateReading`s. A mention with more than one reading is *ambiguous*: the alternatives are kept with
probabilities and are never silently collapsed to one value.

Handled forms
- ISO dates `2027-03-12`; textual `12 March 2027`, `March 12, 2027`, `Mon 7 Dec`, `12th of March`.
- Numeric `03/04`, `03/04/2027`, `3.4.2027`, `03-04-27`: if both parts could be a month the mention has two
  readings (month/day and day/month) with a locale prior (`locale_prior`).
- ISO weeks `wk 32`, `week 32`, `CW32`, `KW 32`, `2027-W32` -> the Monday..Sunday range.
- Relative dates anchored on the sent day: today / tomorrow / yesterday, `in two weeks`, `within 10 days`,
  `next Friday` (ambiguous when said earlier in the same week), `this Friday`, `end of month`,
  `end of next month`, `end of March`, `early/mid/late April`, `next week`, `this week`.
- Ranges `10-14 March`, `March 10-14`, `between 10 and 14 March`, `from 10 March to 14 March`.

Year inference (stated assumption): a date written without a year is placed in the year that puts it inside
[anchor - 90 days, anchor + 275 days]; the reading's note says the year was inferred.
Project days: `day = (date - day0_date).days` (INTERFACES.md: day 0 = ProjectState.day0_date).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

# --------------------------------------------------------------------------- vocab

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5,
    "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2, "thursday": 3,
    "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}
NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "eighteen": 18, "twenty": 20, "thirty": 30, "a couple of": 2,
}

_MONTH_RE = r"(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
_WEEKDAY_RE = r"(?:" + "|".join(sorted(WEEKDAYS, key=len, reverse=True)) + r")\.?"
_NUMWORD_RE = r"(?:" + "|".join(sorted((k for k in NUMBER_WORDS if k not in ("a", "an")), key=len, reverse=True)) + r")"
_ORD = r"(?:st|nd|rd|th)?"

YEAR_WINDOW = (-90, 275)  # days around the anchor in which a year-less date is placed

# Likelihood ratios used by locale_prior (documented assumptions, see function docstring).
LR_SENDER_LOCALE = 4.0
LR_RECIPIENT_LOCALE = 1.5
LR_OWN_UNAMBIGUOUS = 9.0
MAX_OWN_FACTOR = 81.0
P_CLIP = (0.03, 0.97)

# --------------------------------------------------------------------------- data


@dataclass(frozen=True)
class DateReading:
    start: dt.date
    end: dt.date
    probability: float
    note: str = ""
    convention: Optional[str] = None  # "MDY" / "DMY" for numeric readings (used to pair range ends)

    @property
    def is_range(self) -> bool:
        return self.start != self.end


@dataclass
class DateMention:
    start: int
    end: int
    text: str
    kind: str  # iso | absolute | numeric | iso_week | relative | range | month_part
    readings: list[DateReading]
    year_inferred: bool = False
    flags: list[str] = field(default_factory=list)

    @property
    def ambiguous(self) -> bool:
        return len({(r.start, r.end) for r in self.readings}) > 1

    @property
    def primary(self) -> DateReading:
        return max(self.readings, key=lambda r: (r.probability, -r.start.toordinal()))


@dataclass
class LocalePrior:
    p_mdy: float = 0.5
    evidence: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- helpers


def project_day(d: dt.date, day0: dt.date) -> int:
    return (d - day0).days


def date_of_day(day: int, day0: dt.date) -> dt.date:
    return day0 + dt.timedelta(days=day)


def _infer_year(month: int, day: int, anchor: dt.date) -> Optional[dt.date]:
    lo = anchor + dt.timedelta(days=YEAR_WINDOW[0])
    hi = anchor + dt.timedelta(days=YEAR_WINDOW[1])
    for y in (anchor.year - 1, anchor.year, anchor.year + 1):
        try:
            d = dt.date(y, month, day)
        except ValueError:
            continue
        if lo <= d <= hi:
            return d
    return None


def _make_date(year: Optional[int], month: int, day: int, anchor: dt.date) -> tuple[Optional[dt.date], bool]:
    if year is None:
        return _infer_year(month, day, anchor), True
    if year < 100:
        year += 2000
    try:
        return dt.date(year, month, day), False
    except ValueError:
        return None, False


def _end_of_month(y: int, m: int) -> dt.date:
    nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
    return nxt - dt.timedelta(days=1)


def _add_months(d: dt.date, n: int) -> dt.date:
    m0 = d.month - 1 + n
    y, m = d.year + m0 // 12, m0 % 12 + 1
    return dt.date(y, m, min(d.day, _end_of_month(y, m).day))


def _num(word: str) -> Optional[float]:
    w = word.lower().strip()
    if w in NUMBER_WORDS:
        return NUMBER_WORDS[w]
    try:
        return float(w)
    except ValueError:
        return None


# --------------------------------------------------------------------------- locale prior

_MDY_COUNTRIES = {"us", "usa", "ph", "fm", "pw", "mh"}
_DMY_COUNTRIES = {"in", "uk", "gb", "au", "nz", "ie", "de", "fr", "es", "it", "nl", "be", "ae", "sg", "za", "br",
                  "mx", "ar", "pk", "bd", "lk", "np", "my", "id", "sa", "qa", "eg", "ke", "ng", "pt", "pl", "se",
                  "no", "dk", "fi", "at", "ch", "tr", "gr", "il", "ru", "eu"}
_RESERVED_TLDS = {"example", "test", "invalid", "localhost"}
_US_PLACES = (
    r"USA|U\.S\.A\.?|U\.S\.|United States|Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|"
    r"Delaware|Florida|Georgia, USA|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|"
    r"Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|"
    r"New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|"
    r"South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington State|West Virginia|Wisconsin|"
    r"Wyoming"
)
_DMY_PLACES = (
    r"India|Pune|Mumbai|Bombay|Bengaluru|Bangalore|Delhi|Gurugram|Gurgaon|Noida|Chennai|Hyderabad|Kolkata|"
    r"Ahmedabad|United Kingdom|England|Scotland|Wales|London|Manchester|Ireland|Dublin|Australia|Sydney|Melbourne|"
    r"New Zealand|Germany|France|Spain|Italy|Netherlands|Singapore|UAE|Dubai|Abu Dhabi|South Africa|Brazil|Mexico"
)
_US_PLACE_RE = re.compile(r"\b(?:" + _US_PLACES + r")\b")
_DMY_PLACE_RE = re.compile(r"\b(?:" + _DMY_PLACES + r")\b", re.I)
_EMAIL_RE = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")


def domain_country(domain: str) -> Optional[str]:
    """Country hint from an e-mail domain. Reserved test TLDs (.example etc.) are stripped first, so
    `vendor.us.example` -> "us" (synthetic data keeps the country label just before the reserved TLD)."""
    labels = [x for x in domain.lower().split(".") if x]
    while labels and labels[-1] in _RESERVED_TLDS:
        labels.pop()
    if len(labels) < 2:
        return None
    last = labels[-1]
    if last in ("com", "org", "net", "biz", "info", "io", "co"):
        return None
    if last in _MDY_COUNTRIES or last in _DMY_COUNTRIES:
        return last
    return None


def locale_hint(text: str) -> tuple[Optional[str], str]:
    """("MDY"|"DMY"|None, reason) from an e-mail address or a stated location in a sender / recipient string."""
    if not text:
        return None, ""
    for m in _EMAIL_RE.finditer(text):
        c = domain_country(m.group(1))
        if c in _MDY_COUNTRIES:
            return "MDY", f"domain {m.group(1)} (country label '{c}')"
        if c in _DMY_COUNTRIES:
            return "DMY", f"domain {m.group(1)} (country label '{c}')"
    m = _US_PLACE_RE.search(text)
    if m:
        return "MDY", f"stated location '{m.group(0)}'"
    m = _DMY_PLACE_RE.search(text)
    if m:
        return "DMY", f"stated location '{m.group(0)}'"
    return None, ""


def locale_prior(sender: str, recipient: str = "", own_unambiguous: Iterable[str] = ()) -> LocalePrior:
    """P(month/day) for an ambiguous numeric date, from three kinds of evidence (odds form, prior 1:1):

    1. sender locale (domain country label or stated location): likelihood ratio 4 for that convention;
    2. recipient locale (writers sometimes adopt the reader's convention): likelihood ratio 1.5;
    3. the sender's own *unambiguous* numeric dates elsewhere (e.g. "03/25" can only be month/day):
       likelihood ratio 9 each, the product capped at 81.
    The result is clipped to [0.03, 0.97]: a numeric date with two valid readings always keeps both.
    These ratios are modelling assumptions (stated, not fitted)."""
    odds = 1.0
    ev: list[str] = []
    conv, why = locale_hint(sender)
    if conv:
        odds *= LR_SENDER_LOCALE if conv == "MDY" else 1 / LR_SENDER_LOCALE
        ev.append(f"sender {why} suggests {conv} (x{LR_SENDER_LOCALE:g})")
    conv, why = locale_hint(recipient)
    if conv:
        odds *= LR_RECIPIENT_LOCALE if conv == "MDY" else 1 / LR_RECIPIENT_LOCALE
        ev.append(f"recipient {why} suggests {conv} (x{LR_RECIPIENT_LOCALE:g})")
    own = list(own_unambiguous)
    n_mdy, n_dmy = own.count("MDY"), own.count("DMY")
    if n_mdy or n_dmy:
        f = min(MAX_OWN_FACTOR, LR_OWN_UNAMBIGUOUS ** abs(n_mdy - n_dmy)) if n_mdy != n_dmy else 1.0
        odds *= f if n_mdy > n_dmy else 1 / f
        ev.append(f"sender's other numeric dates: {n_mdy} month/day-only, {n_dmy} day/month-only (x{f:g})")
    p = odds / (1 + odds)
    p = min(P_CLIP[1], max(P_CLIP[0], p))
    return LocalePrior(p_mdy=p, evidence=ev or ["no locale evidence: 50/50"])


# --------------------------------------------------------------------------- regexes

_RE_ISO = re.compile(r"(?<![\d-])(\d{4})-(\d{2})-(\d{2})(?![\d-])")
_RE_DMY_TEXT = re.compile(
    rf"\b(?:(?P<wd>{_WEEKDAY_RE}),?\s+)?(?:the\s+)?(?P<d>\d{{1,2}}){_ORD}(?!\d)\s+(?:of\s+)?(?P<m>{_MONTH_RE})"
    rf"(?:,?\s+(?P<y>\d{{4}}))?(?![\w])", re.I)
_RE_MDY_TEXT = re.compile(
    rf"\b(?:(?P<wd>{_WEEKDAY_RE}),?\s+)?(?P<m>{_MONTH_RE})\s+(?P<d>\d{{1,2}}){_ORD}(?![\d:])"
    rf"(?:,?\s+(?P<y>\d{{4}}))?(?![\w])", re.I)
_RE_NUMERIC = re.compile(
    r"(?<![\d/.$\-])(?P<a>\d{1,2})(?P<sep>[/.\-])(?P<b>\d{1,2})(?:(?P=sep)(?P<y>\d{4}|\d{2}))?(?![\d/]|\.\d)")
_RE_NUMERIC_EXCLUDE_AFTER = re.compile(r"\s*(?:\"|”|in\b|inch|mm\b|cm\b|m\b|kv|v\b|a\b|%|x\b|weeks?|days?|months?|"
                                       r"hours?|hrs?|ft|')", re.I)
_RE_WEEK = re.compile(
    r"(?<![\w-])(?:(?P<y1>\d{4})-?W(?P<w1>\d{2})|(?:ISO\s+)?(?:wk|week|cw|kw)\.?\s*#?\s*(?P<w2>\d{1,2})"
    r"(?:\s*(?:/|,|of)?\s*(?P<y2>\d{4}))?)(?![\w])", re.I)
_RE_REL_SIMPLE = re.compile(r"\b(today|tomorrow|yesterday|tonight)\b", re.I)
_RE_REL_IN = re.compile(
    rf"\b(?P<prep>in|within)\s+(?:about\s+|approximately\s+|another\s+)?(?P<n>\d+|{_NUMWORD_RE}|an?)\s+"
    r"(?:more\s+)?(?:calendar\s+)?(?P<u>days?|weeks?|months?)(?:'?\s*time)?\b"
    r"(?!\s+(?:of|after|from|following|once|instead)\b)", re.I)
_RE_REL_FROMNOW = re.compile(
    rf"\b(?P<n>\d+|{_NUMWORD_RE}|an?)\s+(?P<u>days?|weeks?|months?)\s+from\s+(?:now|today)\b", re.I)
_RE_REL_WEEKDAY = re.compile(rf"\b(?P<q>next|this|coming|last|on|by)?\s*(?P<wd>{_WEEKDAY_RE})(?!\s*,?\s*\d)\b", re.I)
_RE_REL_EOM = re.compile(
    rf"\b(?:the\s+)?(?:end|close)\s+of\s+(?:the\s+)?(?P<which>this\s+month|next\s+month|month|(?P<m>{_MONTH_RE})"
    rf"(?:\s+(?P<y>\d{{4}}))?)\b|\b(?P<eom>month[- ]end|EOM)\b", re.I)
_RE_REL_EOW = re.compile(r"\b(?:the\s+)?end\s+of\s+(?:the\s+|this\s+)?week\b", re.I)
_RE_REL_WEEK = re.compile(r"\b(?P<q>next|this|the\s+following)\s+week\b", re.I)
_RE_MONTH_PART = re.compile(
    rf"\b(?P<part>early|mid|middle\s+of|late|end\s+of|first\s+week\s+of|beginning\s+of)[\s-]+(?P<m>{_MONTH_RE})"
    rf"(?:\s+(?P<y>\d{{4}}))?\b", re.I)
_RE_RANGE_DM = re.compile(  # 10-14 March 2027, 10 to 14 March, 10th–14th of March
    rf"\b(?:between\s+)?(?P<d1>\d{{1,2}}){_ORD}\s*(?:-|–|—|to|and|until|through)\s*(?P<d2>\d{{1,2}}){_ORD}\s+"
    rf"(?:of\s+)?(?P<m>{_MONTH_RE})(?:,?\s+(?P<y>\d{{4}}))?(?![\w])", re.I)
_RE_RANGE_MD = re.compile(  # March 10-14, 2027
    rf"\b(?P<m>{_MONTH_RE})\s+(?P<d1>\d{{1,2}}){_ORD}\s*(?:-|–|—|to|through)\s*(?P<d2>\d{{1,2}}){_ORD}(?!\d)"
    rf"(?:,?\s+(?P<y>\d{{4}}))?(?![\w])", re.I)
_RE_RANGE_JOIN = re.compile(r"^\s*(?:-|–|—|to|and|until|through|till)\s*$", re.I)
_RE_RANGE_LEAD = re.compile(r"(?:\bbetween|\bfrom)\s+$", re.I)
_RE_CHANGE_VERB = re.compile(r"\b(?:moved|move|pushed|push|slipped|slip|changed|change|revised|revise|delayed|"
                             r"postponed|brought\s+forward|pulled\s+in|shifted|shift)\b[^.\n]{0,40}$", re.I)


# --------------------------------------------------------------------------- core parser


class _Occupancy:
    def __init__(self) -> None:
        self.spans: list[tuple[int, int]] = []

    def free(self, s: int, e: int) -> bool:
        return all(e <= a or s >= b for a, b in self.spans)

    def take(self, s: int, e: int) -> None:
        self.spans.append((s, e))


def _single(d: dt.date, note: str = "", p: float = 1.0) -> list[DateReading]:
    return [DateReading(d, d, p, note)]


def find_dates(text: str, anchor: dt.date, prior: Optional[LocalePrior] = None,
               excluded: Iterable[tuple[int, int]] = ()) -> list[DateMention]:
    """Every date mention in `text` (sorted by start). `anchor` = the date the text was written (sent_day).
    `excluded` spans (quoted text, headers) are skipped entirely."""
    prior = prior or LocalePrior()
    occ = _Occupancy()
    for s, e in excluded:
        occ.take(s, e)
    out: list[DateMention] = []

    def add(m: DateMention) -> None:
        if occ.free(m.start, m.end) and m.readings:
            occ.take(m.start, m.end)
            out.append(m)

    # compact ranges first (they contain single dates)
    for rx in (_RE_RANGE_DM, _RE_RANGE_MD):
        for m in rx.finditer(text):
            mon = MONTHS[m.group("m").lower().rstrip(".")]
            y = int(m.group("y")) if m.group("y") else None
            d1, inf1 = _make_date(y, mon, int(m.group("d1")), anchor)
            d2, _ = _make_date(y if y else (d1.year if d1 else None), mon, int(m.group("d2")), anchor)
            if d1 and d2 and d1 < d2:
                add(DateMention(m.start(), m.end(), m.group(0), "range",
                                [DateReading(d1, d2, 1.0, "range" + (" (year inferred)" if inf1 else ""))],
                                year_inferred=inf1))
    for m in _RE_ISO.finditer(text):
        try:
            d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        add(DateMention(m.start(), m.end(), m.group(0), "iso", _single(d)))
    for m in _RE_MONTH_PART.finditer(text):
        mon = MONTHS[m.group("m").lower().rstrip(".")]
        y = int(m.group("y")) if m.group("y") else None
        first, inferred = _make_date(y, mon, 1, anchor)
        if first is None:
            continue
        last = _end_of_month(first.year, mon)
        part = re.sub(r"\s+", " ", m.group("part").lower())
        lo, hi = {"early": (1, 10), "beginning of": (1, 10), "first week of": (1, 7), "mid": (11, 20),
                  "middle of": (11, 20), "late": (21, last.day), "end of": (last.day, last.day)}[part]
        add(DateMention(m.start(), m.end(), m.group(0), "month_part",
                        [DateReading(first.replace(day=lo), first.replace(day=hi), 1.0, f"{part} {first:%B %Y}")],
                        year_inferred=inferred))
    for rx in (_RE_DMY_TEXT, _RE_MDY_TEXT):
        for m in rx.finditer(text):
            mon = MONTHS[m.group("m").lower().rstrip(".")]
            y = int(m.group("y")) if m.group("y") else None
            d, inferred = _make_date(y, mon, int(m.group("d")), anchor)
            if d is None:
                continue
            flags = []
            note = "year inferred from the sent date" if inferred else ""
            if m.group("wd"):
                wd = WEEKDAYS[m.group("wd").lower().rstrip(".")]
                if wd != d.weekday():
                    flags.append(f"weekday mismatch: '{m.group('wd')}' but {d.isoformat()} is a {d:%A}")
            add(DateMention(m.start(), m.end(), m.group(0), "absolute", _single(d, note), inferred, flags))
    for m in _RE_NUMERIC.finditer(text):
        sep, ys = m.group("sep"), m.group("y")
        if sep != "/" and not ys:
            continue  # "3-4 weeks", "2.5 MVA": only slash dates may omit the year
        if _RE_NUMERIC_EXCLUDE_AFTER.match(text, m.end()) or m.group(0) == "24/7":
            continue
        a, b = int(m.group("a")), int(m.group("b"))
        y = int(ys) if ys else None
        cands = []
        for conv, (mo, da) in (("MDY", (a, b)), ("DMY", (b, a))):
            if 1 <= mo <= 12:
                d, inferred = _make_date(y, mo, da, anchor)
                if d:
                    cands.append((conv, d, inferred))
        if not cands:
            continue
        distinct = {c[1] for c in cands}
        inferred = any(c[2] for c in cands)
        if len(distinct) == 1:
            conv = cands[0][0] if len(cands) == 1 else None
            note = (f"only the {'month/day' if conv == 'MDY' else 'day/month'} reading is a valid date"
                    if conv else "same date either way")
            add(DateMention(m.start(), m.end(), m.group(0), "numeric",
                            [DateReading(cands[0][1], cands[0][1], 1.0, note, conv)], inferred))
            continue
        readings = []
        for conv, d, _inf in cands:
            p = prior.p_mdy if conv == "MDY" else 1 - prior.p_mdy
            label = "month/day" if conv == "MDY" else "day/month"
            note = f"{label} reading: {d.day} {d:%B %Y}; " + "; ".join(prior.evidence)
            readings.append(DateReading(d, d, round(p, 4), note, conv))
        add(DateMention(m.start(), m.end(), m.group(0), "numeric", readings, inferred, ["locale_ambiguous"]))
    for m in _RE_WEEK.finditer(text):
        w = int(m.group("w1") or m.group("w2"))
        ys = m.group("y1") or m.group("y2")
        if not 1 <= w <= 53:
            continue
        monday = None
        inferred = ys is None
        years = [int(ys)] if ys else [anchor.year - 1, anchor.year, anchor.year + 1]
        lo, hi = anchor + dt.timedelta(days=YEAR_WINDOW[0]), anchor + dt.timedelta(days=YEAR_WINDOW[1])
        for yy in years:
            try:
                cand = dt.date.fromisocalendar(yy, w, 1)
            except ValueError:
                continue
            if ys or lo <= cand <= hi:
                monday = cand
                break
        if monday is None:
            continue
        iy = monday.isocalendar()[0]
        add(DateMention(m.start(), m.end(), m.group(0), "iso_week",
                        [DateReading(monday, monday + dt.timedelta(days=6), 1.0,
                                     f"ISO week {w} of {iy}: Monday {monday.isoformat()} to Sunday"
                                     + (" (year inferred)" if inferred else ""))], inferred))
    _relative(text, anchor, add)
    out.sort(key=lambda x: x.start)
    return _join_ranges(text, out)


def _relative(text: str, anchor: dt.date, add) -> None:
    for m in _RE_REL_SIMPLE.finditer(text):
        off = {"today": 0, "tonight": 0, "tomorrow": 1, "yesterday": -1}[m.group(1).lower()]
        add(DateMention(m.start(), m.end(), m.group(0), "relative",
                        _single(anchor + dt.timedelta(days=off), f"'{m.group(1)}' relative to the sent date {anchor}")))
    for rx in (_RE_REL_IN, _RE_REL_FROMNOW):
        for m in rx.finditer(text):
            n = _num(m.group("n"))
            if n is None or n != int(n):
                continue
            n = int(n)
            u = m.group("u").lower()
            if u.startswith("day"):
                d = anchor + dt.timedelta(days=n)
            elif u.startswith("week"):
                d = anchor + dt.timedelta(days=7 * n)
            else:
                d = _add_months(anchor, n)
            prep = m.groupdict().get("prep") or "from now"
            note = f"'{m.group(0)}' = {d.isoformat()} counted from the sent date {anchor}"
            if prep.lower() == "within":
                note += " (an upper bound: 'within')"
            add(DateMention(m.start(), m.end(), m.group(0), "relative", _single(d, note)))
    for m in _RE_REL_EOM.finditer(text):
        if m.group("eom") or (m.group("which") or "").lower() in ("month", "this month"):
            d = _end_of_month(anchor.year, anchor.month)
        elif (m.group("which") or "").lower().startswith("next"):
            nm = _add_months(anchor.replace(day=1), 1)
            d = _end_of_month(nm.year, nm.month)
        else:
            mon = MONTHS[m.group("m").lower().rstrip(".")]
            y = int(m.group("y")) if m.group("y") else None
            first, _ = _make_date(y, mon, 1, anchor)
            if first is None:
                continue
            d = _end_of_month(first.year, mon)
        add(DateMention(m.start(), m.end(), m.group(0), "relative", _single(d, f"end of month = {d.isoformat()}")))
    for m in _RE_REL_EOW.finditer(text):
        fri = anchor + dt.timedelta(days=(4 - anchor.weekday()) % 7)
        add(DateMention(m.start(), m.end(), m.group(0), "relative",
                        _single(fri, "end of week = Friday (business-week convention)")))
    for m in _RE_REL_WEEK.finditer(text):
        q = re.sub(r"\s+", " ", m.group("q").lower())
        monday = anchor - dt.timedelta(days=anchor.weekday()) + dt.timedelta(days=0 if q == "this" else 7)
        add(DateMention(m.start(), m.end(), m.group(0), "relative",
                        [DateReading(monday, monday + dt.timedelta(days=6), 1.0, f"{q} week: Monday {monday}")]))
    for m in _RE_REL_WEEKDAY.finditer(text):
        q = (m.group("q") or "").lower()
        wd = WEEKDAYS[m.group("wd").lower().rstrip(".")]
        if not q and (len(m.group("wd").rstrip(".")) <= 4 or not m.group("wd")[0].isupper()):
            continue  # a bare weekday must be a capitalised full name ("Friday"), not "sat" / "Mon"
        aw = anchor.weekday()
        ahead = (wd - aw) % 7
        s, e = m.start("wd") if not q else m.start(), m.end()
        if q == "last":
            back = (aw - wd) % 7 or 7
            add(DateMention(s, e, text[s:e], "relative", _single(anchor - dt.timedelta(days=back), "last weekday")))
        elif q == "next":
            first = anchor + dt.timedelta(days=ahead or 7)
            if 0 < ahead and aw < wd:  # target is later this same week: "next Friday" can mean either Friday
                add(DateMention(s, e, text[s:e], "relative", [
                    DateReading(first, first, 0.5, f"the coming {first:%A} ({first.isoformat()})"),
                    DateReading(first + dt.timedelta(days=7), first + dt.timedelta(days=7), 0.5,
                                f"{first:%A} of next week ({(first + dt.timedelta(days=7)).isoformat()})"),
                ], flags=["relative_ambiguous"]))
            else:
                add(DateMention(s, e, text[s:e], "relative", _single(first, f"next {first:%A} = {first.isoformat()}")))
        else:
            d = anchor + dt.timedelta(days=ahead)
            add(DateMention(s, e, text[s:e], "relative",
                            _single(d, f"the coming {d:%A} ({d.isoformat()}) relative to the sent date")))


def _join_ranges(text: str, ms: list[DateMention]) -> list[DateMention]:
    """`between X and Y`, `from X to Y`, `X - Y` with two single-day mentions -> one range mention.
    `moved from X to Y` is a change, not a range: left as two mentions (the caller treats X as the old value)."""
    out: list[DateMention] = []
    i = 0
    while i < len(ms):
        a = ms[i]
        if i + 1 < len(ms):
            b = ms[i + 1]
            gap = text[a.end:b.start]
            lead = _RE_RANGE_LEAD.search(text, 0, a.start)
            lead_ok = lead is not None and lead.end() == a.start
            joiner_ok = bool(_RE_RANGE_JOIN.match(gap)) and ("and" not in gap.lower() or lead_ok)
            change = _RE_CHANGE_VERB.search(text[max(0, a.start - 60):a.start]) is not None
            if joiner_ok and not change and all(not r.is_range for r in a.readings + b.readings):
                readings = _pair_readings(a, b)
                if readings:
                    s = lead.start() if lead_ok else a.start
                    out.append(DateMention(s, b.end, text[s:b.end], "range", readings,
                                           a.year_inferred or b.year_inferred, a.flags + b.flags))
                    i += 2
                    continue
        out.append(a)
        i += 1
    return out


def _pair_readings(a: DateMention, b: DateMention) -> list[DateReading]:
    out = []
    for ra in a.readings:
        for rb in b.readings:
            if ra.convention and rb.convention and ra.convention != rb.convention:
                continue  # both ends are written in the same convention
            if rb.start < ra.start:
                continue
            p = ra.probability if (ra.convention and ra.convention == rb.convention) else ra.probability * rb.probability
            out.append(DateReading(ra.start, rb.end, p, f"range {ra.start} to {rb.end}", ra.convention or rb.convention))
    tot = sum(r.probability for r in out)
    return [DateReading(r.start, r.end, round(r.probability / tot, 4), r.note, r.convention) for r in out] if tot else []


def unambiguous_conventions(text: str, excluded: Iterable[tuple[int, int]] = ()) -> list[str]:
    """Conventions revealed by the writer's own unambiguous numeric dates ("25/03" -> DMY, "03/25" -> MDY)."""
    ex = list(excluded)
    out = []
    for m in _RE_NUMERIC.finditer(text):
        if any(not (m.end() <= s or m.start() >= e) for s, e in ex):
            continue
        if m.group("sep") != "/" and not m.group("y"):
            continue
        if _RE_NUMERIC_EXCLUDE_AFTER.match(text, m.end()):
            continue
        a, b = int(m.group("a")), int(m.group("b"))
        if a > 12 and 1 <= b <= 12 and a <= 31:
            out.append("DMY")
        elif b > 12 and 1 <= a <= 12 and b <= 31:
            out.append("MDY")
    return out
