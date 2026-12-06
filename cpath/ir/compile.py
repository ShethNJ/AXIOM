"""Rule-based job compiler: text -> JobProgram (compiler="rules"). Never guesses silently.

Understood tonight (Kaya's three example jobs and close paraphrases):
  (a) "Chase every submittal more than a week late"         -> objective "chase"
  (b) "Get the 480 V switchgear package ordered by <date> within budget $50k" -> objective "min_cost"
  (b2) "Find the cheapest way to get Hall 2 energized on time [within $15k]" -> "min_cost" on the milestone
  (c) "What is late?" / "Why is Hall 2 late?"                 -> objective "diagnose_only"
  (d) "What should I ask before spending on Hall 2?"          -> objective "rank_risks"
Composable modifiers on recovery jobs (any combination): "with 90% confidence" -> Probability (objective
max_p_on_time), "delays cost $20k per day" -> DelayCost (objective min_expected_loss unless a probability is
given), "with a 3-day buffer" -> Buffer (deadline tightened by the buffer), "within $15k" -> Budget, "Hall 2" -> Scope.
Anything else, or a recognised job with a missing / unparseable required value, raises NeedsHuman(reason).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import re
from typing import Optional

from cpath.project import new_run_id
from cpath.schemas import (
    ApprovalRequired, Budget, Buffer, ContactPolicy, Deadline, DelayCost, Envelope, JobProgram, Probability,
    ProjectState, ResourceCapacity, Scope, SpecCompliance, SpecRequirement, Trigger, Window,
)

DEFAULT_DAY0 = "2026-12-07"

_NUM_WORDS = {"one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
              "eight": 8, "nine": 9, "ten": 10, "fourteen": 14, "twenty": 20, "thirty": 30}
_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], start=1)}
_MONTHS.update({k[:3]: v for k, v in list(_MONTHS.items())})
# package keyword -> activity-id prefix used by the demo network
PACKAGES = {"switchgear": "SWGR", "transformer": "XFMR", "ups": "UPS", "busway": "BUSWAY", "cable tray": "TRAY",
            "tray": "TRAY", "lighting": "LIGHT", "fire alarm": "FA", "bms": "BMS", "generator": "GEN"}


class NeedsHuman(Exception):
    def __init__(self, reason: str, question: Optional[str] = None):
        super().__init__(reason)
        self.reason = reason
        self.question = question  # one clarifying question for the user, when there is one


def job_id_for(text: str) -> str:
    norm = " ".join(text.lower().split())
    return "job-" + hashlib.sha256(norm.encode("utf-8")).hexdigest()[:10]


# --------------------------------------------------------------------------- parsers


def _num(tok: str) -> Optional[int]:
    tok = tok.lower()
    if tok.isdigit():
        return int(tok)
    return _NUM_WORDS.get(tok)


def parse_overdue_days(t: str) -> Optional[int]:
    """'more than a week' -> 7, 'over 10 days' -> 10, 'more than two weeks' -> 14. None if no threshold."""
    m = re.search(r"(?:more than|over|at least|longer than|greater than|>)\s*(\w+)\s*(day|week)s?", t)
    if m:
        n = _num(m.group(1))
        if n is None:
            raise NeedsHuman(f"cannot read the lateness threshold {m.group(0)!r}")
        return n * (7 if m.group(2) == "week" else 1)
    m = re.search(r"(\w+)\s*\+?\s*(day|week)s?\s+(?:late|overdue|behind)", t)
    if m and _num(m.group(1)) is not None:
        return _num(m.group(1)) * (7 if m.group(2) == "week" else 1)
    return None


def parse_date(t: str) -> Optional[_dt.date]:
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    if m:
        return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3,9})\.?,?\s+(\d{4})\b", t)
    if m and m.group(2) in _MONTHS:
        return _dt.date(int(m.group(3)), _MONTHS[m.group(2)], int(m.group(1)))
    m = re.search(r"\b([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", t)
    if m and m.group(1) in _MONTHS:
        return _dt.date(int(m.group(3)), _MONTHS[m.group(1)], int(m.group(2)))
    return None


def parse_usd(t: str) -> Optional[float]:
    """'$50k', '$50,000', 'USD 1.2M', '50k dollars'. None if no amount is present."""
    m = re.search(r"(?:\$|usd\s*)\s*(\d[\d,]*(?:\.\d+)?)\s*(k|m|thousand|million)?\b", t)
    if not m:
        m = re.search(r"\b(\d[\d,]*(?:\.\d+)?)\s*(k|m|thousand|million)?\s*(?:usd|dollars)\b", t)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    mult = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}.get((m.group(2) or "").lower(), 1)
    return v * mult


def _package(t: str) -> Optional[tuple[str, str]]:
    for kw, prefix in PACKAGES.items():
        if re.search(rf"\b{kw}\b", t):
            return kw, prefix
    return None


_RECOVERY = [
    r"\b(cheapest|least expensive|lowest[- ]cost|cheaper)\b",
    r"\brecover(y|ing)?\b",
    r"\bfix\b",
    r"\b(get|got|bring|put|pull)\b.*\bback\b.*\b(on )?(schedule|track|date)\b",
    r"\bback on (schedule|track)\b",
    r"\bcatch up\b",
    r"\b(get|make|have)\b.*\b(on time|by the (required |due )?date)\b",
    r"\b(meet|hit|make|save|keep)\b.*\b(date|deadline|milestone)\b",
]


def parse_probability(t: str) -> Optional[float]:
    """'90% confidence', '95 % likely', 'probability 0.9' -> 0.9. Requires a probability word."""
    if not re.search(r"\b(confiden\w*|likel\w*|probab\w*|reliab\w*|chance|certain\w*|sure)\b", t):
        return None
    m = re.search(r"\b(\d{1,3}(?:\.\d+)?)\s*(?:%|percent)", t)
    if m:
        v = float(m.group(1)) / 100
        return v if 0 < v < 1 else None
    m = re.search(r"\b(0\.\d+)\b", t)
    return float(m.group(1)) if m else None


_PER_DAY = r"(?:\$|usd\s*)\s*(\d[\d,]*(?:\.\d+)?)\s*(k|m|thousand|million)?\s*(?:per|a|/|each)\s*(?:calendar\s+)?day"


def parse_delay_cost(t: str) -> tuple[Optional[float], str]:
    """'delays cost $20k per day' -> (20000, text without that phrase), so it is not read again as a budget."""
    m = re.search(_PER_DAY, t)
    if not m:
        return None, t
    mult = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}.get((m.group(2) or "").lower(), 1)
    return float(m.group(1).replace(",", "")) * mult, (t[: m.start()] + " " + t[m.end():]).strip()


def parse_buffer(t: str) -> Optional[int]:
    """'with a 3-day buffer', '5 days of float', 'buffer of two days' -> days."""
    m = re.search(r"\b(\w+)[- ]days?\s+(?:of\s+)?(?:buffer|float|margin|contingency|cushion)\b", t) or \
        re.search(r"\b(?:buffer|margin|contingency|cushion)\s+of\s+(\w+)\s+days?\b", t)
    return _num(m.group(1)) if m and _num(m.group(1)) is not None else None


_ASK = [
    r"\bwhat should (i|we) (ask|check|verify|confirm)\b",
    r"\b(which|what) questions?\b",
    r"\bworth (asking|checking|verifying|confirming|chasing)\b",
    r"\bwho should (i|we) (call|chase|contact|ask|email)( first)?\b",
    r"\b(ask|verify|check|confirm) before (spending|buying|paying|committing|expediting)\b",
    r"\b(act|buy) now or (ask|wait)\b",
]


def _is_ask(t: str) -> bool:
    return any(re.search(p, t) for p in _ASK)


def _is_recovery(t: str) -> bool:
    return any(re.search(p, t) for p in _RECOVERY)


def _mentions_budget(t: str) -> bool:
    return bool(re.search(r"\b(budget|under|within|no more than|max(imum)?|cap|spend(ing)? (at most|up to))\b", t)
                or "$" in t or re.search(r"\b(usd|dollars)\b", t))


def _resolve_milestone(t: str, state: Optional[ProjectState], what: str = "recovery job") -> tuple[str, int]:
    """Milestone named by the text (hall number / energization words). Ambiguous or absent -> NeedsHuman."""
    halls = set(re.findall(r"\bhall\s*(\d+)\b", t))
    energize = bool(re.search(r"\benergi[sz]\w*\b", t))
    if not halls and not energize:
        raise NeedsHuman(f"{what}: which milestone? name it (e.g. 'Hall 2 energization')")
    if state is None:
        if halls == {"2"} and energize:
            return "ENERGIZE-H2", 95  # DEMO_SPEC default when no project is given
        raise NeedsHuman(f"{what}: no project given to resolve the milestone; say 'Hall 2 energization' "
                         "or pass the project")
    cands = []
    for m in state.milestones:
        label = f"{m.id} {m.name}".lower()
        ok_hall = all(re.search(rf"\bhall\s*{h}\b", label) or re.search(rf"\bh{h}\b", label) for h in halls)
        ok_en = (not energize) or bool(re.search(r"energi[sz]", label))
        if ok_hall and ok_en:
            cands.append(m)
    if len(cands) != 1:
        known = ", ".join(f"{m.id} ({m.name})" for m in state.milestones) or "none"
        what_n = "no" if not cands else "more than one"
        raise NeedsHuman(f"job: {what_n} project milestone matches the text; known milestones: {known}")
    return cands[0].id, cands[0].required_day


# --------------------------------------------------------------------------- v2 parsers (F4)

_DATE_PAT = (r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}(?:st|nd|rd|th)?\s+[a-z]{3,9}\.?,?\s+\d{4}|"
             r"[a-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|day\s+-?\d+)")
_JOB_START = re.compile(r"^(?:also\s+|then\s+)?(?:chase|follow[ -]?up|expedite|monitor|watch|keep an eye|coordinate|"
                        r"sequence|pick|select|choose|award|order|procure|buy|purchase|recover|find|get|book|protect|"
                        r"diagnose|why|what)\b")
_SPLIT = re.compile(r"\s*;\s*|,?\s+and then\s+|,\s*then\s+|,?\s+and\s+(?=(?:also\s+)?(?:chase|follow[ -]?up|monitor|"
                    r"watch|keep an eye|coordinate|sequence|pick|select|choose|order|procure|buy|recover|find|get|"
                    r"book|protect)\b)")


def _day_of(tok: str, day0: _dt.date) -> int:
    m = re.fullmatch(r"day\s+(-?\d+)", tok.strip())
    if m:
        return int(m.group(1))
    d = parse_date(tok)
    if d is None:
        raise NeedsHuman(f"cannot read the date {tok!r} (use e.g. 2027-03-01)")
    return (d - day0).days


_BY_DATE = re.compile(r"\b(?:by|before|on or before|no later than|not later than|until)\s+(" + _DATE_PAT + r")")


def _stated_deadline(t: str, day0: _dt.date, default: int) -> int:
    """A deadline the job states explicitly ('by day 100', 'by 2027-04-10') overrides the milestone's contract day;
    otherwise the contract day. Two different stated deadlines -> NeedsHuman."""
    days = {_day_of(m.group(1), day0) for m in _BY_DATE.finditer(t)}
    if len(days) > 1:
        raise NeedsHuman(f"job states more than one deadline ({', '.join(f'day {d}' for d in sorted(days))}); which one?")
    return days.pop() if days else default


def split_clauses(t: str) -> list[str]:
    """Split a normalised job text into job clauses ("pick a quote ... and chase the vendor ..."). A piece that
    does not start with a job verb ("delays cost $20k per day") stays with the clause before it."""
    parts = [x.strip(" .,") for x in _SPLIT.split(t) if x and x.strip(" .,")]
    out: list[str] = []
    for x in parts:
        if out and not _JOB_START.match(x):
            out[-1] = out[-1] + "; " + x
        else:
            out.append(x)
    return out


_P_WORDS = (r"(?:p\s*\(\s*on[- ]time\s*\)|on[- ]time probability|probability(?: of (?:finishing |being )?on[- ]time)?|"
            r"chance(?: of (?:finishing |being )?on[- ]time)?|confidence|reliability)")
_DOWN = r"(?:drops?|falls?|goes|gets|is|dips?)?\s*(?:below|under|less than|lower than|<)"
_UP = r"(?:rises?|goes|gets|is)?\s*(?:above|over|more than|greater than|exceeds?|>)"


def parse_triggers(t: str, milestone: str) -> list[Trigger]:
    """Typed triggers from monitoring language. Recognised (one milestone):
    P(on time) / probability / chance / confidence below|above N%     -> p_on_time
    float / slack below N days | goes negative; "if <milestone> slips" -> float_days
    expected delay / days late above N days                           -> expected_days_late
    cost to recover / recovery cost above $N                          -> cost_to_target"""
    out: list[Trigger] = []
    for m in re.finditer(_P_WORDS + r"[^.;$]{0,40}?\b(" + _DOWN + "|" + _UP + r")\s*(\d+(?:\.\d+)?)\s*(%|percent)?", t):
        v = float(m.group(2))
        v = v / 100 if (m.group(3) or v > 1) else v
        if not 0 <= v <= 1:
            raise NeedsHuman(f"probability threshold {m.group(2)} is not a probability")
        op = "<" if re.search(r"below|under|less|lower|<", m.group(1)) else ">"
        out.append(Trigger(metric="p_on_time", milestone=milestone, op=op, threshold=v))
    for m in re.finditer(r"\b(?:float|slack)\b[^.;]{0,30}?\b(?:(goes|turns|becomes|is|gets) negative|negative|"
                         r"(" + _DOWN + r")\s*(-?\d+)\s*days?)", t):
        if m.group(2):
            out.append(Trigger(metric="float_days", milestone=milestone, op="<", threshold=float(m.group(3))))
        else:
            out.append(Trigger(metric="float_days", milestone=milestone, op="<", threshold=0.0))
    if not any(x.metric == "float_days" for x in out) and \
            re.search(r"\bif\b[^.;]*\b(slips?|slipping|is late|goes late|becomes late|falls behind|runs late)\b", t) and \
            not re.search(r"\bsubmittals?\b", t):
        out.append(Trigger(metric="float_days", milestone=milestone, op="<", threshold=0.0))
    for m in re.finditer(r"\bexpected (?:delay|lateness|days late|slip)\b[^.;]{0,20}?(" + _UP + r")\s*(\d+(?:\.\d+)?)\s*days?", t):
        out.append(Trigger(metric="expected_days_late", milestone=milestone, op=">", threshold=float(m.group(2))))
    for m in re.finditer(r"\b(?:cost to (?:recover|get back on (?:track|schedule)|catch up|hit the date)|recovery cost)\b"
                         r"[^.;]{0,20}?(" + _UP + r")\s*([^.;]*)", t):
        usd = parse_usd(m.group(2))
        if usd is None:
            raise NeedsHuman("monitor job: a cost threshold is mentioned but no amount I can read (e.g. '$20k')")
        out.append(Trigger(metric="cost_to_target", milestone=milestone, op=">", threshold=float(usd)))
    seen, uniq = set(), []
    for x in out:
        k = (x.metric, x.op, x.threshold)
        if k not in seen:
            seen.add(k)
            uniq.append(x)
    return uniq


def parse_windows(t: str, state: Optional[ProjectState], day0: _dt.date) -> list[Window]:
    """'install the switchgear between 2027-03-01 and 2027-03-12', 'deliver the transformer no earlier than
    day 80', 'switchgear installation by 15 March 2027'. Install and delivery windows bound the START of the
    package's installation (<PREFIX>-INST: installation starts when the equipment is delivered to site)."""
    hits = sorted((m.start(), kw, pre) for kw, pre in PACKAGES.items() for m in re.finditer(rf"\b{kw}\b", t))
    dedup = []
    for h in hits:  # "cable tray" and "tray" are one mention
        if dedup and h[0] < dedup[-1][0] + len(dedup[-1][1]) and h[2] == dedup[-1][2]:
            continue
        dedup.append(h)
    out: list[Window] = []
    for i, (pos, kw, pre) in enumerate(dedup):
        end = dedup[i + 1][0] if i + 1 < len(dedup) else len(t)
        seg = t[max(0, pos - 60) if i == 0 else pos: end]
        earliest = latest = None
        m = re.search(rf"\bbetween\s+({_DATE_PAT})\s+and\s+({_DATE_PAT})", seg)
        if m:
            earliest, latest = _day_of(m.group(1), day0), _day_of(m.group(2), day0)
        else:
            m1 = re.search(rf"\b(?:no earlier than|not before|not earlier than|from|after)\s+({_DATE_PAT})", seg)
            m2 = re.search(rf"\b(?:no later than|not after|not later than|by|before)\s+({_DATE_PAT})", seg)
            if m1:
                earliest = _day_of(m1.group(1), day0)
            if m2:
                latest = _day_of(m2.group(1), day0) - (1 if re.match(r"before\b", m2.group(0)) else 0)
        if earliest is None and latest is None:
            continue
        kind = "SHIP" if re.search(r"\bship(?:ping|ment)?\b", seg) and not re.search(r"\b(install|deliver)", seg) else "INST"
        out.append(Window(activity=f"{pre}-{kind}", earliest=earliest, latest=latest))
    return out


def parse_capacities(t: str) -> list[ResourceCapacity]:
    out = []
    for m in re.finditer(r"\b(only one|just one|one|a single|single|1|two|2|three|3)\s+(crane|hoist|forklift|"
                         r"install(?:ation)? crew|crew)s?\b", t):
        n = {"only one": 1, "just one": 1, "one": 1, "a single": 1, "single": 1, "1": 1, "two": 2, "2": 2,
             "three": 3, "3": 3}[m.group(1)]
        res = m.group(2).replace("installation ", "").replace("install ", "")
        out.append(ResourceCapacity(resource=res, capacity=n))
    return out


def _project_package(state: Optional[ProjectState], prefix: str, kw: str) -> str:
    if state is not None:
        for a in state.activities:
            if (a.id == prefix or a.id.startswith(prefix + "-")) and a.package:
                return a.package
    return kw


def spec_compliance_for(state: Optional[ProjectState], prefix: str, kw: str, asked: bool) -> list[SpecCompliance]:
    """The project's specification requirements for the package (spec_requirement facts), as a SpecCompliance
    primitive. Asked for ("compliant", "meets the spec") but no spec in the project -> NeedsHuman."""
    if state is None:
        if asked:
            raise NeedsHuman("quote job: 'compliant' needs the project's specification; pass the project")
        return []
    from cpath.specialists.common import spec_requirements

    pkg = _project_package(state, prefix, kw)
    reqs = spec_requirements(state, pkg)
    if not reqs:
        if asked:
            raise NeedsHuman(f"quote job: no specification requirements for {pkg} in the project, so 'compliant' "
                             f"cannot be checked: attach the spec sheet")
        return []
    return [SpecCompliance(package=pkg, requirements=[SpecRequirement(**r) for r, _ in reqs])]


class _Ctx:
    """Shared context of a composite job: the package and milestone words of the whole text."""

    def __init__(self, t: str):
        self.full = t
        self.package = _package(t)


def _milestone_text(t: str, ctx: Optional[_Ctx]) -> str:
    if re.search(r"\bhall\s*\d+\b|\benergi[sz]", t) or ctx is None:
        return t
    return t + " " + " ".join(re.findall(r"\bhall\s*\d+\b|\benergi[sz]\w*", ctx.full))


# --------------------------------------------------------------------------- compiler


def compile(text: str, state: Optional[ProjectState] = None) -> JobProgram:  # noqa: A001 - contract name
    """Compile a job. Raises NeedsHuman(reason) if not understood. If `state` is given, also type-checks.
    Several job clauses ("pick a quote ... and chase the vendor if ...") compile to a composite program whose
    sub_jobs are the clauses (conductor pattern); the package / milestone named once is shared."""
    if not text or not text.strip():
        raise NeedsHuman("empty job text")
    t = " ".join(text.lower().split())
    day0 = _dt.date.fromisoformat(state.day0_date if state else DEFAULT_DAY0)
    jid = job_id_for(text)
    clauses = split_clauses(t)
    if len(clauses) > 1:
        ctx = _Ctx(t)
        subs = []
        for i, c in enumerate(clauses):
            try:
                subs.append(_compile_one(c, c, f"{jid}.{i + 1}", state, day0, ctx))
            except NeedsHuman as e:
                raise NeedsHuman(f"part {i + 1} of the job ({c!r}): {e.reason}") from None
        prog = JobProgram(job_id=jid, raw_text=text, objective="composite", compiler="rules", sub_jobs=subs)
    else:
        prog = _compile_one(t, text, jid, state, day0, None)
    if state is not None:
        problems = typecheck(prog, state)
        if problems:
            raise NeedsHuman("job references unknown project items: " + "; ".join(problems))
    return prog


def _compile_one(t: str, text: str, jid: str, state: Optional[ProjectState], day0: _dt.date,
                 ctx: Optional[_Ctx]) -> JobProgram:
    pkg_here = _package(t)
    pkg_any = pkg_here or (ctx.package if ctx else None)
    is_monitor = bool(re.search(r"\b(monitor|watch|keep an eye on|track|alert me|notify me|warn me|tell me)\b", t)) \
        and not re.search(r"\bsubmittals?\b", t)
    is_quote = bool(re.search(r"\b(quotes?|quotations?|bids?|offers?)\b", t)) and \
        bool(re.search(r"\b(pick|select|choose|compare|award|accept|best|cheapest|which|order|buy|go with)\b", t))
    is_window = bool(re.search(r"\b(coordinate|sequence|schedule|book|plan|fit)\b", t)) and \
        bool(re.search(r"\b(deliver\w*|install\w*|crane|window|shipment)\b", t)) and \
        not re.search(r"\bsubmittals?\b", t)

    # (e) monitor an approved plan: typed triggers, no expression language
    if is_monitor:
        milestone, _day = _resolve_milestone(_milestone_text(t, ctx), state, "monitor job")
        trigs = parse_triggers(t, milestone)
        if not trigs:
            raise NeedsHuman("monitor job: what should trigger a re-plan? e.g. 'if P(on time) drops below 80%', "
                             "'if float goes negative', 'if the cost to recover exceeds $20k'")
        return JobProgram(job_id=jid, raw_text=text, objective="monitor", compiler="rules", constraints=trigs)

    # (a) chase overdue submittals (optionally one package's: "chase the switchgear vendor")
    if re.search(r"\b(chase|follow[ -]?up( on)?|expedite|nudge|ping|remind)\b", t) and re.search(r"\bsubmittals?\b", t):
        n = parse_overdue_days(t)
        if n is None:
            if re.search(r"\b(late|overdue|past due|behind|slips?|slipped|slipping)\b", t):
                n = 0  # literal reading: any submittal past its due day
            else:
                raise NeedsHuman("chase which submittals? no lateness condition stated (e.g. 'more than a week late')")
        rule = "voi_positive_only" if re.search(r"\bonly\b.*\b(at risk|matter|critical|change the plan)\b", t) else "all_overdue"
        cons: list = [ContactPolicy(rule=rule, overdue_days=n), ApprovalRequired(action_kind="send_email")]
        if pkg_here or (ctx and pkg_any and re.search(r"\b(the vendor|the supplier|the submittal|its submittal)\b", t)):
            cons.append(Scope(packages=[pkg_any[0]]))
        return JobProgram(job_id=jid, raw_text=text, objective="chase", compiler="rules", constraints=cons)

    # (f) coordinate delivery / installation windows (shared crane)
    if is_window and not is_quote:
        wins = parse_windows(t, state, day0)
        if not wins:
            raise NeedsHuman("window job: which package and which dates? e.g. 'install the switchgear between "
                             "2027-03-01 and 2027-03-12'")
        cons = list(wins) + parse_capacities(t)
        if re.search(r"\bhall\s*\d+\b|\benergi[sz]", t):
            milestone, day = _resolve_milestone(t, state, "window job")
            cons.append(Deadline(milestone=milestone, day=_stated_deadline(t, day0, day)))
        return JobProgram(job_id=jid, raw_text=text, objective="coordinate_windows", compiler="rules", constraints=cons)

    # (b) select a quotation / order a package (by a date, within a budget, technically compliant)
    if is_quote or re.search(r"\b(order(ed)?|procure(d)?|buy|purchase(d)?|place (the )?order)\b", t):
        pkg = pkg_any
        if pkg is None:
            raise NeedsHuman("order job: cannot tell which package to order")
        when = parse_date(t)
        if when is None and not is_quote:
            raise NeedsHuman("order job: no deadline date I can read (use e.g. 2027-03-15)")
        cons = [Deadline(milestone=f"{pkg[1]}-ORDER", day=(when - day0).days)] if when is not None else []
        rest = re.sub(r"\b\d{1,3}(?:\.\d+)?\s*(?:%|percent)", " ", t)
        if re.search(r"\b(budget|under|within|no more than|max(imum)?|cap)\b", rest) or "$" in rest:
            usd = parse_usd(rest)
            if usd is None:
                raise NeedsHuman("order job: a budget is mentioned but no amount I can read (e.g. '$50k')")
            cons.append(Budget(max_usd=usd))
        cons += spec_compliance_for(state, pkg[1], pkg[0], bool(re.search(
            r"\b(compliant|complies|comply|compliance|meets? (the )?spec\w*|to spec|technically)\b", t)))
        if re.search(r"\bhall\s*\d+\b|\benergi[sz]|\bon time\b", t) and (
                re.search(r"\bhall\s*\d+\b|\benergi[sz]", t) or ctx is not None):
            milestone, day = _resolve_milestone(_milestone_text(t, ctx), state, "quote job")
            cons.append(Deadline(milestone=milestone, day=day))
            p = parse_probability(t)
            if p is not None:
                cons.append(Probability(milestone=milestone, minimum=p))
        m = re.search(r"(\d+(?:\.\d+)?\s*(?:k?v)\s+)?" + pkg[0], t)
        cons += [Scope(packages=[m.group(0).strip() if m else pkg[0]]), ApprovalRequired(action_kind="place_order")]
        return JobProgram(job_id=jid, raw_text=text, objective="select_quote", compiler="rules", constraints=cons)

    # (d) which questions are worth asking before spending (V2 act / ask / reserve / wait)
    if _is_ask(t):
        per_day, rest = parse_delay_cost(t)
        milestone, _day = _resolve_milestone(rest, state)
        cons = []
        if per_day is not None:
            cons.append(DelayCost(milestone=milestone, usd_per_day=per_day))
        if _mentions_budget(rest):
            usd = parse_usd(rest)
            if usd is None:
                raise NeedsHuman("ask job: a budget is mentioned but no amount I can read (e.g. '$15,000')")
            cons.append(Budget(max_usd=usd))
        halls = sorted({f"Hall {h}" for h in re.findall(r"\bhall\s*(\d+)\b", t)})
        if halls:
            cons.append(Scope(halls=halls))
        return JobProgram(job_id=jid, raw_text=text, objective="rank_risks", compiler="rules", constraints=cons)

    # (b2) recover a milestone (cheapest certified recovery). Composable modifiers in any combination:
    # budget, probability target, delay cost, buffer, scope. The objective follows from which are present.
    elif _is_recovery(t) or (parse_probability(t) is not None and re.search(r"\benergi[sz]\w*|\bhall\s*\d", t)):
        per_day, rest = parse_delay_cost(t)
        milestone, day = _resolve_milestone(rest, state)
        day = _stated_deadline(rest, day0, day)
        buf = parse_buffer(rest)
        cons = [Deadline(milestone=milestone, day=day - (buf or 0))]
        if buf:
            cons.append(Buffer(milestone=milestone, days=buf))
        p = parse_probability(rest)
        if p is not None:
            cons.append(Probability(milestone=milestone, minimum=p))
        if per_day is not None:
            cons.append(DelayCost(milestone=milestone, usd_per_day=per_day))
        rest_wo_pct = re.sub(r"\b\d{1,3}(?:\.\d+)?\s*(?:%|percent)", " ", rest)
        if _mentions_budget(rest_wo_pct):
            usd = parse_usd(rest_wo_pct)
            if usd is None:
                raise NeedsHuman("recovery job: a budget is mentioned but no amount I can read (e.g. '$15,000')")
            cons.append(Budget(max_usd=usd))
        halls = sorted({f"Hall {h}" for h in re.findall(r"\bhall\s*(\d+)\b", t)})
        if halls:
            cons.append(Scope(halls=halls))
        objective = "max_p_on_time" if p is not None else ("min_expected_loss" if per_day is not None else "min_cost")
        return JobProgram(job_id=jid, raw_text=text, objective=objective, compiler="rules", constraints=cons)

    # (c) diagnose
    elif re.search(r"\b(why|what('s| is)?|which|diagnose|status|late|behind|slip(ping)?|critical path|on track)\b", t) and \
            re.search(r"\b(late|behind|slip|slipping|delay(ed)?|diagnose|critical|on track|status|energi[sz]\w*)\b", t):
        halls = [f"Hall {h}" for h in re.findall(r"\bhall\s*(\d+)\b", t)]
        cons = [Scope(halls=halls)] if halls else []
        return JobProgram(job_id=jid, raw_text=text, objective="diagnose_only", compiler="rules", constraints=cons)
    raise NeedsHuman("job not understood by the rule compiler: supported jobs are chasing overdue submittals, "
                     "ordering a package / picking a compliant quotation, coordinating delivery and installation "
                     "windows, monitoring a plan with triggers, recovering a milestone (cheapest way to finish on "
                     "time), diagnosing what is late, asking which questions are worth asking before spending, and "
                     "combinations of these")



def typecheck(program: JobProgram, state: ProjectState) -> list[str]:
    """Constraints must reference known milestones / packages / halls / activities / resources (sub-jobs too).
    Returns a list of problems."""
    problems = []
    acts = {a.id for a in state.activities}
    ms = {m.id for m in state.milestones}
    pk_text = " ".join([a.package for a in state.activities] + [a.name for a in state.activities] +
                       [s.package for s in state.submittals] + [s.title for s in state.submittals]).lower()
    pk_norm = {x.replace(" ", "").lower() for x in [a.package for a in state.activities if a.package] +
               [q.package for q in state.quotes]}
    resources = {r for a in state.activities for r in (getattr(a, "resources", None) or {})}
    for c in program.constraints:
        if isinstance(c, Deadline):
            if c.milestone in ms:
                continue
            prefix = c.milestone[: -len("-ORDER")] if c.milestone.endswith("-ORDER") else None
            if not (prefix and any(a == prefix or a.startswith(prefix + "-") for a in acts)):
                problems.append(f"deadline milestone {c.milestone!r} is not a project milestone or package")
        elif isinstance(c, Scope):
            for p in c.packages:
                key = p.split()[-1].lower()
                if key not in pk_text:
                    problems.append(f"package {p!r} not found in the project")
            names = " ".join([m.name for m in state.milestones] + [state.name] +
                             [a.name for a in state.activities]).lower()
            for h in c.halls:
                if h.lower() not in names:
                    problems.append(f"{h} not found in the project")
        elif isinstance(c, (Probability, DelayCost, Buffer, Trigger)):
            if c.milestone not in ms:
                problems.append(f"{c.type} milestone {c.milestone!r} is not a project milestone")
        elif isinstance(c, Window):
            if c.activity not in acts:
                problems.append(f"window activity {c.activity!r} is not in the project")
            elif c.earliest is not None and c.latest is not None and c.earliest > c.latest:
                problems.append(f"window for {c.activity} is empty (day {c.earliest} > day {c.latest})")
        elif isinstance(c, ResourceCapacity):
            if c.resource not in resources:
                problems.append(f"resource {c.resource!r} is not used by any activity of the project")
        elif isinstance(c, SpecCompliance):
            if c.package.replace(" ", "").lower() not in pk_norm:
                problems.append(f"spec package {c.package!r} is not in the project")
    for i, sub in enumerate(program.sub_jobs):
        problems += [f"part {i + 1}: {x}" for x in typecheck(sub, state)]
    if program.objective == "composite" and not program.sub_jobs:
        problems.append("composite job without sub-jobs")
    return problems


def _canon_package(x: str) -> str:
    hit = _package(x.lower())
    return hit[1] if hit else x.replace(" ", "").lower()


def canonical(program: JobProgram) -> dict:
    """Order- and wording-independent form for program equivalence: objective, constraints as a sorted list
    (package names reduced to the package key, requirement lists sorted), sub-jobs in order. Ignores job_id,
    raw_text, compiler and confidence."""
    import json

    cons = []
    for c in program.constraints:
        d = c.model_dump(mode="json")
        if d["type"] == "scope":
            d["packages"] = sorted(_canon_package(x) for x in d["packages"])
            d["halls"] = sorted(h.lower() for h in d["halls"])
        elif d["type"] == "spec_compliance":
            d["package"] = _canon_package(d["package"])
            d["requirements"] = sorted(d["requirements"], key=lambda r: json.dumps(r, sort_keys=True))
        elif d["type"] in ("probability", "trigger"):
            for k in ("minimum", "threshold"):
                if k in d:
                    d[k] = round(float(d[k]), 9)
        cons.append(d)
    cons.sort(key=lambda d: json.dumps(d, sort_keys=True))
    return {"objective": program.objective, "constraints": cons,
            "sub_jobs": [canonical(x) for x in program.sub_jobs]}


def equivalent(a: JobProgram, b: JobProgram) -> bool:
    return canonical(a) == canonical(b)


def compile_job(text: str, state: Optional[ProjectState] = None, model: Optional[str] = None) -> JobProgram:
    """The compiler entry point for the C7 generator and the front door: text (+ project) -> JobProgram, or
    NeedsHuman(reason) - never a guess.

    The rule compiler always runs. If the optional model compiler is enabled (cpath.ir.llm_compile: a model id
    via `model` or CPATH_COMPILE_MODEL, through cpath.llm), both must give canonically equal programs; if they
    differ, NeedsHuman carries ONE clarifying question showing both readings. A program only the model
    produced is never accepted on its own (it becomes the clarifying question). With no model configured the
    model compiler is disabled and this is exactly the rule compiler."""
    from cpath.ir import llm_compile

    rules_err: Optional[NeedsHuman] = None
    prog: Optional[JobProgram] = None
    try:
        prog = compile(text, state)
    except NeedsHuman as e:
        rules_err = e
    on, _why = llm_compile.enabled(model)
    if not on:
        if prog is None:
            raise rules_err  # type: ignore[misc]
        return prog
    try:
        other = llm_compile.compile_llm(text, state, model=model, hint=rules_err.reason if rules_err else None)
    except NeedsHuman as e:
        if prog is not None:
            return prog  # the model could not compile it; the rules program stands (it was never required)
        raise NeedsHuman(f"{rules_err.reason if rules_err else ''}; model compiler: {e.reason}") from None
    if prog is None:
        q = llm_compile.clarifying_question(None, other)
        raise NeedsHuman(f"{rules_err.reason if rules_err else 'not understood'}. {q}", question=q)
    if equivalent(prog, other):
        return prog
    q = llm_compile.clarifying_question(prog, other)
    raise NeedsHuman("the rule and model compilers read this job differently. " + q, question=q)


def compile_or_needs_human(text: str, state: Optional[ProjectState] = None) -> Envelope:
    """Envelope(analyzer="ir:compile"): result = JobProgram dump, or needs_human=True with the reason."""
    try:
        prog = compile(text, state)
    except NeedsHuman as e:
        return Envelope(run_id=new_run_id(), analyzer="ir:compile", result={"raw_text": text}, confidence=0.0,
                        needs_human=True, reason=e.reason)
    return Envelope(run_id=new_run_id(), analyzer="ir:compile", result=prog.model_dump(), confidence=prog.confidence)
