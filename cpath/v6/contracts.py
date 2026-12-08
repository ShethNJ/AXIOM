"""Goal contracts (A): interpretation proposals, merging, and independent five-stage validation.

Interpreters produce *proposals*; validation decides. Two interpreters exist:

* ``rules`` (this module, deterministic): reads every term it can locate in the objective with an exact span
  (money, per-day delay cost, budget, approval thresholds, probabilities, deadlines, milestones, packages / entities
  via the project's alias table, intent verbs). It also lifts the existing rule compiler's ``JobProgram`` when that
  compiler understands the objective, so supported objectives keep their deterministic route. Objectives the rule
  compiler rejects still get a contract built from the located terms and intents (capability composition), with
  consequential gaps turned into clarification questions instead of guesses.
* an LLM interpreter (``cpath.v6.interpret``) proposes a contract as JSON against the same schema.

Neither is truth. ``merge`` keeps the union of located terms and turns every consequential disagreement into an
``Ambiguity``. ``validate`` is independent of whichever interpreter wrote the contract: (1) schema, (2) semantic,
(3) constraints, (4) evidence, (5) permissions. Errors reject; unresolved consequential ambiguities ask a human.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Optional

from cpath.schemas import ProjectState
from cpath.v6.interfaces import (Ambiguity, Authority, CompletionCondition, ContractTerm, Goal, GoalContract,
                                 ValidationIssue, canonical_hash)

CONSEQUENTIAL_ACTIONS = ("send_external", "spend", "reserve", "commit_schedule", "contract")

# capability names (D's registry resolves them; the conductor falls back to the built-in engines)
INTENTS: list[tuple[str, str, list[str], str]] = [
    # (regex, goal objective route, capabilities, description)
    (r"\b(recover|catch up|claw back|pull (?:it|this) back|get back on (?:track|schedule))\b", "min_expected_loss",
     ["diagnose_delay", "min_expected_loss_recovery", "value_of_information"], "recover the milestone"),
    (r"\b(on time|nothing slips|doesn'?t slip|does not slip|no slip|protect|keep .{0,40}on (?:track|schedule)|"
     r"make sure|hold the date|meet the deadline)\b", "min_expected_loss",
     ["diagnose_delay", "min_expected_loss_recovery", "value_of_information", "monitor"], "protect the milestone"),
    (r"\b(figure out|what (?:should|do) we do|what to do|diagnose|why|what'?s late|what is late|assess)\b",
     "diagnose_only", ["diagnose_delay"], "diagnose the schedule"),
    (r"\b(ask|question|worth asking|find out|confirm|check with)\b", "min_expected_loss",
     ["value_of_information"], "decide which questions are worth asking"),
    (r"\b(chase|follow[ -]?up|overdue|nag)\b", "chase", ["chase_overdue"], "chase overdue items"),
    (r"\b(quote|quotation|order|procure|buy|purchase|award)\b", "select_quote", ["select_quote"],
     "select / order equipment"),
    (r"\b(monitor|watch|alert|keep an eye)\b", "monitor", ["monitor"], "monitor the plan"),
    (r"\b(cheapest|minimum cost|min(?:imum)? cost|least cost)\b", "min_cost", ["min_cost_recovery"],
     "cheapest way to finish on time"),
    (r"\b(\d{1,3}\s*%|probability|confiden\w*|reliab\w*|likely)\b", "max_p_on_time", ["chance_constrained"],
     "reach a reliability target"),
]
ECONOMIC_ROUTES = {"min_expected_loss", "min_cost", "max_p_on_time"}

_MONEY = re.compile(r"(?:\$|usd\s*)\s*(\d[\d,]*(?:\.\d+)?)\s*(k|m|thousand|million)?\b", re.I)
_PER_DAY = re.compile(r"\s*(?:per|a|/|each)\s*(?:calendar\s+)?day\b", re.I)
_PCT = re.compile(r"\b(\d{1,3}(?:\.\d+)?)\s*(?:%|percent)", re.I)
_DAY = re.compile(r"\bday\s+(-?\d{1,4})\b", re.I)
_ISO = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _mult(s: Optional[str]) -> float:
    return {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}.get((s or "").lower(), 1.0)


def numbers_in(text: str) -> set[float]:
    """Every number a reader could take from `text` (money with k/m multipliers, percentages as fractions, ints)."""
    out: set[float] = set()
    for m in _MONEY.finditer(text):
        out.add(round(float(m.group(1).replace(",", "")) * _mult(m.group(2)), 6))
    for m in _PCT.finditer(text):
        out.add(round(float(m.group(1)) / 100, 6))
    for m in re.finditer(r"-?\d[\d,]*(?:\.\d+)?", text):
        try:
            out.add(round(float(m.group(0).replace(",", "")), 6))
        except ValueError:
            pass
    return out


def stated_values(kind: str, text: str) -> set[float]:
    """The values a term of `kind` may carry given its quoted `text`. Money terms take the money reading when the text
    has one ("$80k" states 80000, not 80); reliability takes the percentage reading when the text has one ("99%"
    states 0.99, not 99). Otherwise every reading of `numbers_in`."""
    if kind in ("budget", "delay_cost", "authority"):
        money = {round(float(m.group(1).replace(",", "")) * _mult(m.group(2)), 6) for m in _MONEY.finditer(text)}
        if money:
            return money
    if kind == "reliability":
        pct = {round(float(m.group(1)) / 100, 6) for m in _PCT.finditer(text)}
        if pct:
            return pct
    return numbers_in(text)


def _window(text: str, start: int, end: int, before: int = 60, after: int = 50) -> tuple[str, str]:
    return text[max(0, start - before):start].lower(), text[end:end + after].lower()


def _milestone_terms(text: str, state: ProjectState) -> tuple[Optional[str], list[ContractTerm], list[Ambiguity]]:
    """The milestone the objective is about, with the words that name it (or a project default)."""
    from cpath.ir.compile import NeedsHuman, _resolve_milestone

    terms: list[ContractTerm] = []
    amb: list[Ambiguity] = []
    ms_id: Optional[str] = None
    try:
        ms_id, _ = _resolve_milestone(text.lower(), state)
    except NeedsHuman:
        ms_id = None
    if ms_id is None:
        hits = [m for m in state.milestones if re.search(re.escape(m.name), text, re.I)]
        if len(hits) == 1:
            ms_id = hits[0].id
    span = ""
    if ms_id is not None:
        m = state.milestone(ms_id)
        for pat in (re.escape(m.name), r"hall\s*\d+\s+energi[sz]\w*", r"energi[sz]\w*(?:\s+of)?\s+hall\s*\d+"):
            mm = re.search(pat, text, re.I)
            if mm:
                span = text[mm.start():mm.end()]
                break
    elif len(state.milestones) == 1:
        ms_id = state.milestones[0].id
    elif state.milestones:
        amb.append(Ambiguity(id="A-milestone", question="Which milestone is this objective about?",
                             options=[f"{m.id} ({m.name})" for m in state.milestones], affects=["*"]))
    if ms_id is not None:
        m = state.milestone(ms_id)
        terms.append(ContractTerm(id="T-milestone", kind="scope", subject=ms_id,
                                  params={"milestone": ms_id, "entities": [], "halls": []}, text=span,
                                  source="user" if span else "project_default", consequential=True))
    return ms_id, terms, amb


def rules_interpret(text: str, state: ProjectState, world: Any = None) -> GoalContract:
    """Deterministic interpreter. Every user term carries the exact words it was read from."""
    from cpath.ir.compile import NeedsHuman, compile as rule_compile

    terms: list[ContractTerm] = []
    ambiguities: list[Ambiguity] = []
    used: list[tuple[int, int]] = []

    def free(s: int, e: int) -> bool:
        return all(e <= a or s >= b for a, b in used)

    ms_id, mterms, mamb = _milestone_terms(text, state)
    terms += mterms
    ambiguities += mamb
    authority = Authority()
    # money: per-day delay cost, approval thresholds, budgets
    for m in _MONEY.finditer(text):
        val = float(m.group(1).replace(",", "")) * _mult(m.group(2))
        pd = _PER_DAY.match(text, m.end())
        pre, post = _window(text, m.start(), m.end())
        if pd:
            s, e = m.start(), pd.end()
            terms.append(ContractTerm(id=f"T-delay-{len(terms)}", kind="delay_cost", subject=ms_id or "",
                                      params={"milestone": ms_id, "usd_per_day": val}, text=text[s:e]))
        elif re.search(r"without (?:asking|approval|checking|my (?:ok|approval|sign-?off))|before (?:asking|"
                       r"spending)|check with me|ask(?:ing)? me first|need(?:s)? (?:my )?approval", post + " " + pre):
            s, e = m.start(), m.end()
            terms.append(ContractTerm(id=f"T-approve-{len(terms)}", kind="authority",
                                      params={"approval_above_usd": val}, text=text[s:e]))
            authority = authority.model_copy(update={"spend_limit_usd": val})
        elif re.search(r"budget|spend|cap|ceiling|no more than|not more than|up to|at most|at or below|or less|below|"
                       r"under|limit|max(?:imum)?|commitments", pre[-40:]):
            s, e = m.start(), m.end()
            terms.append(ContractTerm(id=f"T-budget-{len(terms)}", kind="budget", params={"usd": val},
                                      text=text[s:e]))
        else:
            s, e = m.start(), m.end()
            ambiguities.append(Ambiguity(id=f"A-money-{s}", question=f"What is the amount '{text[s:e]}' for?",
                                         options=["budget cap", "delay cost per day", "approval threshold",
                                                  "ignore"], affects=[]))
        used.append((s, e))
    # reliability
    for m in _PCT.finditer(text):
        pre, _ = _window(text, m.start(), m.end(), before=50)
        if free(m.start(), m.end()) and re.search(r"confiden|likel|probab|reliab|chance|sure|at least", pre + text[
                m.end():m.end() + 30].lower()):
            p = float(m.group(1)) / 100
            terms.append(ContractTerm(id=f"T-rel-{len(terms)}", kind="reliability", subject=ms_id or "",
                                      params={"milestone": ms_id, "p": p}, text=text[m.start():m.end()]))
            used.append((m.start(), m.end()))
    # deadlines stated in the text
    day0 = dt.date.fromisoformat(state.day0_date) if isinstance(state.day0_date, str) else state.day0_date
    for m in list(_DAY.finditer(text)) + list(_ISO.finditer(text)):
        if not free(m.start(), m.end()):
            continue
        pre, _ = _window(text, m.start(), m.end(), before=30)
        if not re.search(r"\b(by|before|no later than|not later than|until|deadline|due)\b", pre):
            continue
        day = int(m.group(1)) if m.re is _DAY else (dt.date.fromisoformat(m.group(1)) - day0).days
        terms.append(ContractTerm(id=f"T-deadline-{len(terms)}", kind="deadline", subject=ms_id or "",
                                  params={"milestone": ms_id, "day": day, "hard": True},
                                  text=text[m.start():m.end()]))
        used.append((m.start(), m.end()))
    if ms_id is not None and not any(t.kind == "deadline" for t in terms):
        terms.append(ContractTerm(id="T-deadline-project", kind="deadline", subject=ms_id,
                                  params={"milestone": ms_id, "day": state.milestone(ms_id).required_day,
                                          "hard": True}, source="project_default", consequential=True))
    # entities (packages, equipment) named in the text
    from cpath.evidence.aliases import AliasTable

    table = AliasTable.from_state(state)
    ents: dict[str, tuple[int, int]] = {}
    for mention in table.mentions(text):
        for k in mention.keys:
            ents.setdefault(k, (mention.start, mention.end))
    if ents:
        s0, e0 = min(ents.values())
        terms.append(ContractTerm(id="T-scope-entities", kind="scope", params={"entities": sorted(ents), "halls": []},
                                  text=text[s0:e0], consequential=False))
    # goals from intents (composition, not workflow lookup)
    goals: list[Goal] = []
    low = text.lower()
    for i, (pat, route, caps, desc) in enumerate(INTENTS):
        if re.search(pat, low):
            if any(g.objective == route and set(caps) <= set(g.required_capabilities) for g in goals):
                continue
            goals.append(Goal(id=f"G{len(goals) + 1}", description=desc, objective=route,
                              required_capabilities=list(caps), term_ids=[t.id for t in terms]))
    program = None
    try:
        program = rule_compile(text, state)
    except NeedsHuman:
        program = None
    except Exception:  # the rule compiler is a proposal source; its failure is not a mission failure
        program = None
    if program is not None and program.objective != "composite":
        route = program.objective
        if not any(g.objective == route for g in goals):
            goals.insert(0, Goal(id="G0", description=f"supported objective: {route}", objective=route,
                                 required_capabilities=[], term_ids=[t.id for t in terms]))
    if not goals:
        ambiguities.append(Ambiguity(id="A-intent", question="What outcome do you want from this mission?",
                                     options=["recover the milestone at minimum expected loss",
                                              "diagnose what is late", "monitor and alert"], affects=["*"]))
    needs_econ = any(g.objective in ECONOMIC_ROUTES for g in goals)
    # A chance-constrained objective (reliability term, no expected-loss goal) is "minimum cost subject to
    # P(on time) >= p": it does not need a delay cost, so its absence is not a consequential ambiguity.
    needs_delay = any(g.objective == "min_expected_loss" for g in goals) or (
        needs_econ and not any(t.kind == "reliability" for t in terms))
    if needs_econ and not any(t.kind == "delay_cost" for t in terms):
        ev = _delay_cost_from_evidence(world, ms_id)
        if ev is not None and (needs_delay or not ev.params.get("conditional")):
            terms.append(ev)
            if ev.params.get("conditional"):
                ambiguities.append(Ambiguity(
                    id="A-delay-cost", question=f"The project documents state {ev.params['usd_per_day']:,.0f} USD per "
                    f"day only conditionally (\"{ev.source_refs[0].quote}\"). What does one day of delay cost "
                    "(USD per day)?", options=[f"{ev.params['usd_per_day']:.0f}", "50000", "100000"],
                    affects=[ev.id]))
        elif needs_delay:
            ambiguities.append(Ambiguity(id="A-delay-cost", question="What does one day of delay to the milestone "
                                                                      "cost (USD per day)?",
                                         options=["20000", "50000", "100000"], affects=["G1"]))
    completion = []
    rel = next((t for t in terms if t.kind == "reliability"), None)
    if needs_econ and ms_id and rel is not None:
        completion.append(CompletionCondition(
            id="C1", description=f"a plan whose validated lower bound on P(on time) is at least "
                                 f"{float(rel.params['p']):.0%} is approved and executed (or no action is needed)",
            check="state_predicate", params={"predicate": "chance_constraint_certified", "milestone": ms_id,
                                             "p": float(rel.params["p"])}))
    elif needs_econ and ms_id:
        completion.append(CompletionCondition(id="C1", description="a recovery plan is approved and executed, and no "
                                                                   "further action has positive expected value",
                                              check="state_predicate", params={"predicate": "plan_settled",
                                                                               "milestone": ms_id}))
    elif goals:
        completion.append(CompletionCondition(id="C1", description="the requested analysis is produced",
                                              check="action_done", params={"action": goals[0].objective}))
    authority = authority.model_copy(update={"needs_approval": list(CONSEQUENTIAL_ACTIONS)})
    summary = "; ".join(g.description for g in goals) or "unclear objective"
    return GoalContract(id="GC-" + canonical_hash(text)[:10], objective_text=text, summary=summary, goals=goals,
                        terms=terms, completion=completion, authority=authority, ambiguities=ambiguities,
                        interpreter="rules")


def _delay_cost_from_evidence(world: Any, ms_id: Optional[str]) -> Optional[ContractTerm]:
    """A per-day delay cost stated in the project's documents (e.g. liquidated damages), cited."""
    if world is None:
        return None
    from cpath.schemas import SourceRef

    for c in world.nodes("claim"):
        if c.attribute == "cost_per_day" and isinstance(c.value, dict) and c.value.get("amount"):
            if c.superseded_by:
                continue
            return ContractTerm(id="T-delay-evidence", kind="delay_cost", subject=ms_id or "",
                                params={"milestone": ms_id, "usd_per_day": float(c.value["amount"]),
                                        "claim_id": c.id, "conditional": bool(c.conditional_on)},
                                text="", source="evidence", source_refs=[SourceRef(**c.span.model_dump())],
                                confidence=1.0, consequential=True)
    return None


# --------------------------------------------------------------------------- merging proposals

def _term_key(t: ContractTerm) -> tuple:
    return (t.kind, t.subject or t.params.get("milestone") or "")


def _term_value(t: ContractTerm) -> Any:
    p = t.params
    return {"deadline": p.get("day"), "budget": p.get("usd"), "reliability": p.get("p"),
            "delay_cost": p.get("usd_per_day"), "authority": p.get("approval_above_usd")}.get(t.kind, None)


def merge(rules: GoalContract, other: Optional[GoalContract]) -> GoalContract:
    """Union of proposals; a consequential disagreement on a value becomes an Ambiguity (never silently resolved)."""
    if other is None:
        return rules
    terms = list(rules.terms)
    amb = list(rules.ambiguities)
    by_key = {}
    for t in rules.terms:
        by_key.setdefault(_term_key(t), []).append(t)
    for t in other.terms:
        mine = by_key.get(_term_key(t), [])
        v = _term_value(t)
        if not mine:
            terms.append(t.model_copy(update={"id": f"L-{t.id}"}))
            continue
        if v is not None and all(_term_value(m) is not None and abs(float(_term_value(m)) - float(v)) > 1e-9
                                 for m in mine):
            if t.consequential or any(m.consequential for m in mine):
                aid = f"A-disagree-{t.kind}-{len(amb)}"
                amb.append(Ambiguity(id=aid, question=f"The objective's {t.kind.replace('_', ' ')} was read two ways: "
                                                      f"{_term_value(mine[0])} (rules) or {v} ({other.interpreter}). "
                                                      "Which is right?",
                                     options=[str(_term_value(mine[0])), str(v)], affects=[mine[0].id]))
    goals = list(rules.goals)
    routes = {g.objective for g in goals}
    for g in other.goals:
        if g.objective not in routes:
            goals.append(g.model_copy(update={"id": f"L-{g.id}"}))
    # A question raised only by the model interpreter is advisory: recorded on the contract and shown to the human,
    # but it does not block the mission. Blocking questions come from the rules interpreter and validation (missing
    # values, unknown milestones) and from value disagreements above, so a model question never makes a mission
    # proceed where the deterministic path would have stopped. (Live finding, 2026-12-08: a model asked for facts
    # the project data already determines, e.g. submittal due dates, and stalled otherwise-complete missions.)
    for a in other.ambiguities:
        if a.id not in {x.id for x in amb}:
            amb.append(a.model_copy(update={"consequential": False}))
    usage = list(rules.usage) + list(other.usage)
    return rules.model_copy(update={"terms": terms, "goals": goals, "ambiguities": amb, "usage": usage,
                                    "interpreter": f"rules+{other.interpreter}"})


# --------------------------------------------------------------------------- validation (independent)

_PARAM_SCHEMA: dict[str, dict[str, tuple]] = {
    "deadline": {"day": (int,)},
    "budget": {"usd": (int, float)},
    "reliability": {"p": (int, float)},
    "delay_cost": {"usd_per_day": (int, float)},
    "authority": {},
    "scope": {},
}


def _apply_resolutions(c: GoalContract) -> GoalContract:
    """A human answer to a disagreement or a missing value becomes a user term (source="user", text = the answer)."""
    terms = list(c.terms)
    for a in c.ambiguities:
        if not a.resolution:
            continue
        nums = sorted(numbers_in(a.resolution))
        if a.id == "A-delay-cost" and nums:
            ms = next((t.params.get("milestone") for t in terms if t.params.get("milestone")), None)
            terms = [t for t in terms if t.kind != "delay_cost"]
            terms.append(ContractTerm(id="T-delay-clarified", kind="delay_cost", subject=ms or "",
                                      params={"milestone": ms, "usd_per_day": float(nums[-1])}, text="",
                                      source="user", confidence=1.0,
                                      source_refs=[]))
        elif a.id.startswith("A-disagree-") and nums:
            for i, t in enumerate(terms):
                if t.id in a.affects:
                    key = {"deadline": "day", "budget": "usd", "reliability": "p", "delay_cost": "usd_per_day",
                           "authority": "approval_above_usd"}.get(t.kind)
                    if key:
                        val: Any = nums[-1]
                        if t.kind == "deadline":
                            val = int(val)
                        terms[i] = t.model_copy(update={"params": {**t.params, key: val}, "source": "user"})
    return c.model_copy(update={"terms": terms})


def validate(contract: GoalContract, state: ProjectState, world: Any = None,
             authorized_model_budget_usd: float = 0.0) -> GoalContract:
    c = _apply_resolutions(contract)
    issues: list[ValidationIssue] = []

    def add(stage, sev, msg, tid=""):
        issues.append(ValidationIssue(stage=stage, severity=sev, message=msg, term_id=tid))

    # 1. schema
    ids = [t.id for t in c.terms] + [g.id for g in c.goals]
    if len(ids) != len(set(ids)):
        add("schema", "error", "duplicate term / goal ids")
    # A malformed term (e.g. a model proposal without a numeric value) is an error and is excluded from every
    # check below that computes with its values: validation never fails on untrusted input.
    malformed: set[str] = set()
    for t in c.terms:
        for k, types in _PARAM_SCHEMA.get(t.kind, {}).items():
            if not isinstance(t.params.get(k), types) or isinstance(t.params.get(k), bool):
                add("schema", "error", f"{t.kind} term needs numeric '{k}'", t.id)
                malformed.add(t.id)
        v0 = _term_value(t)
        if v0 is not None and (isinstance(v0, bool) or not isinstance(v0, (int, float)) or v0 != v0
                               or v0 in (float("inf"), float("-inf"))):
            add("schema", "error", f"{t.kind} term has a non-numeric or non-finite value", t.id)
            malformed.add(t.id)
        ms0 = t.params.get("milestone")
        if ms0 is not None and not isinstance(ms0, str):
            add("schema", "error", "milestone must be a milestone id string", t.id)
            malformed.add(t.id)
        if "entities" in t.params and not (isinstance(t.params["entities"], list)
                                           and all(isinstance(e, str) for e in t.params["entities"])):
            add("schema", "error", "entities must be a list of entity keys", t.id)
            malformed.add(t.id)
        if not 0.0 <= t.confidence <= 1.0:
            add("schema", "error", "confidence outside [0, 1]", t.id)
    gids = {g.id for g in c.goals}
    for g in c.goals:
        for d in g.depends_on:
            if d not in gids:
                add("schema", "error", f"goal {g.id} depends on unknown goal {d}", g.id)
    # 2. semantic
    for t in c.terms:
        if t.source == "user" and t.text == "" and not t.id.endswith("clarified") and t.kind != "scope":
            if not any(a.resolution for a in c.ambiguities):
                add("semantic", "error", "a user term must quote the words it was read from", t.id)
        if t.text and t.text not in c.objective_text:
            add("semantic", "error", f"term text {t.text!r} is not in the objective", t.id)
        if t.id in malformed:
            continue
        v = _term_value(t)
        if t.source == "user" and t.text and v is not None and round(float(v), 6) not in stated_values(t.kind,
                                                                                                        t.text):
            add("semantic", "error", f"value {v} is not stated in {t.text!r}", t.id)
        ms = t.params.get("milestone")
        if ms and ms not in {m.id for m in state.milestones}:
            add("semantic", "error", f"unknown milestone {ms!r}", t.id)
        if t.kind == "reliability" and not 0 < float(t.params.get("p", 0)) < 1:
            add("semantic", "error", "reliability must be strictly between 0 and 1", t.id)
        if t.kind in ("budget", "delay_cost") and float(_term_value(t) or 0) < 0:
            add("semantic", "error", "negative amount", t.id)
        if t.kind == "deadline" and int(t.params.get("day", 0)) < int(state.today or 0):
            add("semantic", "warning", "the deadline is already in the past", t.id)
        if t.kind == "scope":
            from cpath.evidence.aliases import AliasTable

            known = set(AliasTable.from_state(state).entities)
            for e in t.params.get("entities", []):
                if e not in known:
                    add("semantic", "error", f"unknown entity {e!r}", t.id)
    # 3. constraints
    wf = [t for t in c.terms if t.id not in malformed]
    by_ms: dict[str, set] = {}
    for t in wf:
        if t.kind == "deadline":
            by_ms.setdefault(t.params.get("milestone") or "", set()).add(int(t.params["day"]))
    for ms, days in by_ms.items():
        user_days = {int(t.params["day"]) for t in wf if t.kind == "deadline" and t.source != "project_default"
                     and (t.params.get("milestone") or "") == ms}
        if len(user_days) > 1:
            add("constraints", "error", f"contradictory deadlines for {ms}: {sorted(user_days)}")
    budgets = [float(t.params["usd"]) for t in wf if t.kind == "budget"]
    if len(set(budgets)) > 1:
        add("constraints", "error", f"contradictory budgets: {sorted(set(budgets))}")
    try:
        from cpath.engine import stn

        for t in wf:
            if t.kind == "deadline" and t.params.get("milestone"):
                m = state.milestone(t.params["milestone"])
                ef = stn.earliest_finish(state, m.activity)
                if ef > int(t.params["day"]):
                    add("constraints", "info", f"nominal earliest finish day {ef} is after the deadline day "
                                               f"{t.params['day']}: recovery actions are needed", t.id)
    except Exception as e:  # finding, not an error
        add("constraints", "info", f"schedule check unavailable: {type(e).__name__}")
    # 4. evidence
    docs = {d.doc_id: d for d in state.documents}
    for t in wf:
        if t.source != "evidence":
            continue
        if not t.source_refs:
            add("evidence", "error", "evidence term without a cited span", t.id)
        for r in t.source_refs:
            text = None
            if world is not None:
                doc = world._docs.get(next((k for k in world._docs if k[0] == r.doc_id), ("", 0)))
                text = doc.text if doc is not None else None
            elif r.doc_id in docs:
                text = docs[r.doc_id].text
            if text is None or text[r.start:r.end] != r.quote:
                add("evidence", "error", f"cited span does not match document {r.doc_id}", t.id)
        if world is not None and t.params.get("claim_id"):
            node = next((x for x in world.nodes("claim") if x.id == t.params["claim_id"]), None)
            if node is None or (isinstance(node.value, dict) and float(node.value.get("amount", -1)) !=
                                float(_term_value(t) or -2)):
                add("evidence", "error", "the cited claim does not carry the term's value", t.id)
            elif node.conditional_on:
                add("evidence", "warning", "the cited claim is conditional: " + "; ".join(node.conditional_on), t.id)
    # 5. permissions
    a = c.authority
    for act in CONSEQUENTIAL_ACTIONS:
        if act in a.autonomous:
            add("permissions", "error", f"'{act}' is consequential and cannot be autonomous")
        if act not in a.needs_approval:
            add("permissions", "error", f"'{act}' must require human approval")
    if a.model_budget_usd > authorized_model_budget_usd + 1e-9:
        add("permissions", "error", f"model budget {a.model_budget_usd} exceeds the authorized "
                                    f"{authorized_model_budget_usd}")
    for g in c.goals:
        if g.objective in ECONOMIC_ROUTES:
            add("permissions", "info", f"{g.id} may propose spending or external contact: each such action needs a "
                                       "human approval bound to its plan and evidence", g.id)
    errors = [i for i in issues if i.severity == "error"]
    open_amb = [x for x in c.ambiguities if x.consequential and not x.resolution]
    status = "rejected" if errors else ("needs_clarification" if open_amb else "validated")
    return c.model_copy(update={"validation": issues, "status": status})
