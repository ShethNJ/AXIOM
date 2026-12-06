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
    ProjectState, Scope,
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
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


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


def _resolve_milestone(t: str, state: Optional[ProjectState]) -> tuple[str, int]:
    """Milestone named by the text (hall number / energization words). Ambiguous or absent -> NeedsHuman."""
    halls = set(re.findall(r"\bhall\s*(\d+)\b", t))
    energize = bool(re.search(r"\benergi[sz]\w*\b", t))
    if not halls and not energize:
        raise NeedsHuman("recovery job: which milestone? name it (e.g. 'Hall 2 energization')")
    if state is None:
        if halls == {"2"} and energize:
            return "ENERGIZE-H2", 95  # DEMO_SPEC default when no project is given
        raise NeedsHuman("recovery job: no project given to resolve the milestone; say 'Hall 2 energization' "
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
        what = "no" if not cands else "more than one"
        raise NeedsHuman(f"recovery job: {what} project milestone matches the text; known milestones: {known}")
    return cands[0].id, cands[0].required_day


# --------------------------------------------------------------------------- compiler


def compile(text: str, state: Optional[ProjectState] = None) -> JobProgram:  # noqa: A001 - contract name
    """Compile a job. Raises NeedsHuman(reason) if not understood. If `state` is given, also type-checks."""
    if not text or not text.strip():
        raise NeedsHuman("empty job text")
    t = " ".join(text.lower().split())
    day0 = _dt.date.fromisoformat(state.day0_date if state else DEFAULT_DAY0)
    jid = job_id_for(text)

    # (a) chase overdue submittals
    if re.search(r"\b(chase|follow[ -]?up( on)?|expedite|nudge|ping|remind)\b", t) and re.search(r"\bsubmittals?\b", t):
        n = parse_overdue_days(t)
        if n is None:
            if re.search(r"\b(late|overdue|past due|behind)\b", t):
                n = 0  # literal reading: any submittal past its due day
            else:
                raise NeedsHuman("chase which submittals? no lateness condition stated (e.g. 'more than a week late')")
        rule = "voi_positive_only" if re.search(r"\bonly\b.*\b(at risk|matter|critical|change the plan)\b", t) else "all_overdue"
        prog = JobProgram(job_id=jid, raw_text=text, objective="chase", compiler="rules",
                          constraints=[ContactPolicy(rule=rule, overdue_days=n), ApprovalRequired(action_kind="send_email")])

    # (b) order a package by a date within a budget
    elif re.search(r"\b(order(ed)?|procure(d)?|buy|purchase(d)?|place (the )?order)\b", t):
        pkg = _package(t)
        if pkg is None:
            raise NeedsHuman("order job: cannot tell which package to order")
        when = parse_date(t)
        if when is None:
            raise NeedsHuman("order job: no deadline date I can read (use e.g. 2027-03-15)")
        cons = [Deadline(milestone=f"{pkg[1]}-ORDER", day=(when - day0).days)]
        if re.search(r"\b(budget|under|within|no more than|max(imum)?|cap)\b", t) or "$" in t:
            usd = parse_usd(t)
            if usd is None:
                raise NeedsHuman("order job: a budget is mentioned but no amount I can read (e.g. '$50k')")
            cons.append(Budget(max_usd=usd))
        m = re.search(r"(\d+(?:\.\d+)?\s*(?:k?v)\s+)?" + pkg[0], t)
        cons += [Scope(packages=[m.group(0).strip() if m else pkg[0]]), ApprovalRequired(action_kind="place_order")]
        prog = JobProgram(job_id=jid, raw_text=text, objective="min_cost", compiler="rules", constraints=cons)

    # (d) which questions are worth asking before spending (V2 act / ask / reserve / wait)
    elif _is_ask(t):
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
        prog = JobProgram(job_id=jid, raw_text=text, objective="rank_risks", compiler="rules", constraints=cons)

    # (b2) recover a milestone (cheapest certified recovery). Composable modifiers in any combination:
    # budget, probability target, delay cost, buffer, scope. The objective follows from which are present.
    elif _is_recovery(t) or (parse_probability(t) is not None and re.search(r"\benergi[sz]\w*|\bhall\s*\d", t)):
        per_day, rest = parse_delay_cost(t)
        milestone, day = _resolve_milestone(rest, state)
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
        prog = JobProgram(job_id=jid, raw_text=text, objective=objective, compiler="rules", constraints=cons)

    # (c) diagnose
    elif re.search(r"\b(why|what('s| is)?|which|diagnose|status|late|behind|slip(ping)?|critical path|on track)\b", t) and \
            re.search(r"\b(late|behind|slip|slipping|delay(ed)?|diagnose|critical|on track|status|energi[sz]\w*)\b", t):
        halls = [f"Hall {h}" for h in re.findall(r"\bhall\s*(\d+)\b", t)]
        cons = [Scope(halls=halls)] if halls else []
        prog = JobProgram(job_id=jid, raw_text=text, objective="diagnose_only", compiler="rules", constraints=cons)
    else:
        raise NeedsHuman("job not understood by the rule compiler: supported jobs are chasing overdue submittals, "
                         "ordering a package by a date within a budget, recovering a milestone (cheapest way to finish on time), "
                         "diagnosing what is late, and asking which questions are worth asking before spending")

    if state is not None:
        problems = typecheck(prog, state)
        if problems:
            raise NeedsHuman("job references unknown project items: " + "; ".join(problems))
    return prog


def typecheck(program: JobProgram, state: ProjectState) -> list[str]:
    """Constraints must reference known milestones / packages / halls. Returns a list of problems."""
    problems = []
    acts = {a.id for a in state.activities}
    ms = {m.id for m in state.milestones}
    pk_text = " ".join([a.package for a in state.activities] + [a.name for a in state.activities] +
                       [s.package for s in state.submittals] + [s.title for s in state.submittals]).lower()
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
    return problems


def compile_or_needs_human(text: str, state: Optional[ProjectState] = None) -> Envelope:
    """Envelope(analyzer="ir:compile"): result = JobProgram dump, or needs_human=True with the reason."""
    try:
        prog = compile(text, state)
    except NeedsHuman as e:
        return Envelope(run_id=new_run_id(), analyzer="ir:compile", result={"raw_text": text}, confidence=0.0,
                        needs_human=True, reason=e.reason)
    return Envelope(run_id=new_run_id(), analyzer="ir:compile", result=prog.model_dump(), confidence=prog.confidence)
