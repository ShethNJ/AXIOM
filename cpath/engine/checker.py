"""Independent certificate checker. Does NOT import the solver (cpath.engine.stn, cpath.engine.optimize, ...);
check.py enforces this. Everything here is re-derived from the raw ProjectState with its own code: a
longest-path fixpoint for earliest times (not a topological pass, not Bellman-Ford), its own lever
application, its own prices and its own subset enumeration.

verify_certificate(cert, state, lever_ids=None, milestone_id=None, job=None) -> Verdict  (schemas.Certificate)
verify_any(cert_or_dict, state, job=None) -> Verdict                                     (every kind below)

Deadlines are never taken from a certificate: they are re-derived by expected_deadlines(state, job) - each
milestone's required day, replaced by the job's Deadline day for that milestone (tightest if several; a job
may relax the contract date) and tightened to (required day - days) by a Buffer. A certificate whose deadline
differs from that, or that drops a deadline the job states, fails.

Certificate kinds
- infeasible: a closed chain of constraints, each implied by the data, whose weights sum to < 0.
  Tag {inherent} in the claim = the cycle has no deadline edge (the network is contradictory by itself).
  A claim "M cannot finish by day R: the chain A(d) -> B(d) needs N days" is re-derived: the cycle has one
  deadline edge (M at R), is tight (total = R - own earliest finish), N = own earliest finish, and the chain
  named is the cycle's activities in order with their own durations.
- feasible: a schedule satisfying every constraint of the stated network (checked edge by edge), plus the
  stated deadline(s). The levers of {levers: ...} must be admissible on state.today (no two exclusive, every
  prerequisite present, one mode per activity, none expired) and a stated "($X)" must be their price sum.
- zero_impact: lever set L leaves the milestone's earliest finish unchanged (own forward pass with and
  without L); if constraints are given they must be a chain Z -> m.f under L, implied by the data, of total
  length = the old finish, containing no edge that L changes (so L cannot shorten it).
- min_relaxation (RelaxationCertificate): a tight cycle (exactly one deadline edge at the required day,
  weight exactly -delta) proves "delta - 1 is infeasible"; a schedule meeting every deadline + delta proves
  "delta is feasible". Together: delta is the minimum relaxation.
- optimal_over_candidates (OptimalityCertificate): the chosen lever subset is feasible and every subset of
  the K candidate levers that precedes it in the order (price, then larger slack, then fewer levers, then
  ids) is listed with a reason it fails, each re-checked here. "Cheapest among the 2^K subsets of these K
  levers": nothing about levers outside the candidate set beyond the stated exclusion reasons.

Claim tags (machine-readable, inside Certificate.claim):
    {levers: A, B, C}   the certificate is about `state` with these levers applied
    {milestone: M}      the milestone the claim is about
    {inherent}          infeasible without any deadline edge
Explicit keyword arguments override the tags.
"""
from __future__ import annotations

import itertools
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel

from cpath.project import quote_ok
from cpath.schemas import Certificate, Constraint, ProjectState, Verdict

_LEVERS_RE = re.compile(r"\{levers:\s*([^}]*)\}")
_MS_RE = re.compile(r"\{milestone:\s*([^}]*)\}")
INF = float("inf")
MAX_VERIFY_LEVERS = 16
EPS = 1e-6


def claim_levers(claim: str) -> list[str]:
    m = _LEVERS_RE.search(claim or "")
    if not m:
        return []
    return [x.strip() for x in m.group(1).split(",") if x.strip()]


def claim_milestone(claim: str) -> Optional[str]:
    m = _MS_RE.search(claim or "")
    return m.group(1).strip() if m else None


# --------------------------------------------------------------------------- certificate formats (new kinds)


class RelaxationCertificate(BaseModel):
    """delta = the minimum uniform relaxation of `deadlines` (milestone -> day) for `state` + `levers`."""

    kind: Literal["min_relaxation"] = "min_relaxation"
    claim: str
    deadlines: dict[str, int]
    delta: int
    cycle: list[Constraint] = []  # tight: one deadline edge at deadlines[m], total == -delta (empty iff delta 0)
    schedule: dict[str, int]  # meets every deadline + delta
    levers: list[str] = []


class SubsetRecord(BaseModel):
    levers: list[str]
    cost_usd: float
    reason: Literal["deadline", "budget", "excludes", "prerequisite", "mode", "tie_break", "contradiction"]
    finish: dict[str, int] = {}  # milestone -> earliest finish (deadline / tie_break reasons)
    detail: str = ""


class OptimalityCertificate(BaseModel):
    kind: Literal["optimal_over_candidates"] = "optimal_over_candidates"
    claim: str
    day: int  # decision day: availability and prices
    candidates: list[str]  # the K levers the claim is about
    excluded: dict[str, str] = {}  # every other lever of the state -> "expired" (valid_until_day < day)
    deadlines: dict[str, int]  # milestone -> latest allowed finish (job day / required day - buffer)
    budget_usd: Optional[float] = None
    chosen: list[str]
    chosen_cost_usd: float
    chosen_finish: dict[str, int]
    n_subsets: int  # 2^K
    preceding: list[SubsetRecord]  # EVERY subset ordered before `chosen`, with the reason it is not chosen


# --------------------------------------------------------------------------- raw data (own derivation)


def price_on(lever, day: int) -> float:
    """INTERFACES: price on day t = cost of the last cost_schedule entry with from_day <= t, else cost_usd."""
    price = float(lever.cost_usd)
    for from_day, cost in sorted(lever.cost_schedule or [], key=lambda e: e[0]):
        if from_day <= day:
            price = float(cost)
    return price


def _lever_pairs(lv) -> list[tuple[str, int]]:
    return [(lv.target, int(lv.effect_days))] + [(t, int(d)) for t, d in (getattr(lv, "effects", None) or [])]


def expected_deadlines(state: ProjectState, job: Any = None) -> tuple[dict[str, int], set[str]]:
    """Own derivation of the deadlines a certificate must use: ({milestone: day}, milestones the job sets).
    Required day; else the job's Deadline (tightest of several, may be later than the contract); then
    min(that, required - buffer) for a Buffer. Pseudo milestones (e.g. <PKG>-ORDER) are ignored here."""
    out = {m.id: m.required_day for m in state.milestones}
    set_by_job: set[str] = set()
    prims = list(getattr(job, "constraints", None) or []) if job is not None else []
    dls: dict[str, int] = {}
    for p in prims:
        if getattr(p, "type", None) == "deadline" and p.milestone in out:
            dls[p.milestone] = min(dls.get(p.milestone, int(p.day)), int(p.day))
    out.update(dls)
    set_by_job |= set(dls)
    req = {m.id: m.required_day for m in state.milestones}
    for p in prims:
        if getattr(p, "type", None) == "buffer" and p.milestone in out:
            out[p.milestone] = min(out[p.milestone], req[p.milestone] - int(p.days))
            set_by_job.add(p.milestone)
    return out, set_by_job


def _deadline_mismatch(stated: dict[str, int], state: ProjectState, job: Any) -> Optional[str]:
    want, by_job = expected_deadlines(state, job)
    for mid, day in stated.items():
        if mid not in want:
            return f"{mid} is not a milestone of the state"
        if int(day) != want[mid]:
            src = "the job's deadline" if mid in by_job else "the required day"
            return f"deadline {mid} day {day} != {src} {want[mid]} (re-derived from the state" + \
                   (" and the job)" if job is not None else ")")
    missing = sorted(by_job - set(stated))
    if missing:
        return f"the job's deadline(s) {missing} are missing from the certificate"
    return None


_CHAIN_RE = re.compile(r"cannot finish by day (-?\d+): the chain (.*?) needs (-?\d+) days")
_STEP_RE = re.compile(r"([^\s()>]+)\((-?\d+)\)")
_PRICE_RE = re.compile(r"\(\$(\d[\d,]*(?:\.\d+)?)\)")


def _admissible(state: ProjectState, lever_ids: list[str], day: int) -> Optional[str]:
    levers = {lv.id: lv for lv in state.levers}
    if len(set(lever_ids)) != len(lever_ids):
        return "a lever is listed twice"
    prob = _subset_problem(levers, list(lever_ids), set(lever_ids))
    if prob:
        return prob[1]
    for i in lever_ids:
        v = levers[i].valid_until_day
        if v is not None and v < day:
            return f"{i} expired on day {v} (today is day {day})"
    return None


class _Net:
    """Durations / releases / lags / deadlines read straight from the state, levers applied by own code."""

    def __init__(self, state: ProjectState, lever_ids: list[str], deadlines: Optional[dict[str, int]] = None):
        self.dur = {a.id: a.duration.nominal_days for a in state.activities}
        self.rel = {a.id: a.release_day for a in state.activities}
        levers = {lv.id: lv for lv in state.levers}
        changed_dur: set[str] = set()
        changed_rel: set[str] = set()
        total: dict[tuple[str, str], int] = {}
        for lid in lever_ids:
            lv = levers[lid]  # KeyError -> caller reports
            for t, d in _lever_pairs(lv):
                if t not in self.dur:
                    raise KeyError(t)
                total[(lv.kind, t)] = total.get((lv.kind, t), 0) + d
        for (kind, t), d in total.items():
            if kind == "shorten":
                self.dur[t] = max(0, self.dur[t] - d)
                changed_dur.add(t)
            elif kind == "advance_release" and self.rel[t] is not None:
                self.rel[t] = self.rel[t] - d
                changed_rel.add(t)
        self.changed_dur, self.changed_rel = changed_dur, changed_rel
        self.prec = [(p.before, p.after, p.lag_days) for p in state.precedences]
        self.maxlag = [(p.before, p.after, int(getattr(p, "max_lag_days")))
                       for p in state.precedences if getattr(p, "max_lag_days", None) is not None]
        dl = deadlines or {}
        self.deadlines = [(m.id, m.activity, dl.get(m.id, m.required_day)) for m in state.milestones]

    def floor(self, a: str) -> int:
        r = self.rel[a]
        return max(r if r is not None else 0, 0)

    def structural(self) -> list[tuple[str, str, int]]:
        """(frm, to, weight) for every duration / release / precedence / max-lag constraint."""
        out = []
        for a, d in self.dur.items():
            out.append((f"{a}.s", f"{a}.f", d))
            out.append((f"{a}.f", f"{a}.s", -d))
            out.append((f"{a}.s", "Z", -self.floor(a)))
        for b, af, lag in self.prec:
            out.append((f"{af}.s", f"{b}.f", -lag))
        for b, af, u in self.maxlag:
            out.append((f"{b}.f", f"{af}.s", u))
        return out

    def earliest_start(self) -> dict[str, int]:
        """Least solution by fixpoint iteration of the start-time inequalities:
        es[after] >= es[before] + dur[before] + lag;  es[before] >= es[after] - max_lag - dur[before].
        Raises ValueError if it does not converge (a positive cycle: the network is contradictory)."""
        es = {a: self.floor(a) for a in self.dur}
        for _ in range(len(self.dur) + 2):
            changed = False
            for b, af, lag in self.prec:
                t = es[b] + self.dur[b] + lag
                if t > es[af]:
                    es[af] = t
                    changed = True
            for b, af, u in self.maxlag:
                t = es[af] - u - self.dur[b]
                if t > es[b]:
                    es[b] = t
                    changed = True
            if not changed:
                return es
        raise ValueError("contradictory network (precedence cycle or max lag that cannot be met)")

    def earliest_finish(self) -> dict[str, int]:
        es = self.earliest_start()
        return {a: es[a] + self.dur[a] for a in self.dur}

    def latest_start(self, required: dict[str, int]) -> dict[str, float]:
        """Milestone-relative latest starts (INF = no milestone deadline reachable: unconstrained)."""
        ls: dict[str, float] = {a: (required[a] - self.dur[a]) if a in required else INF for a in self.dur}
        for _ in range(len(self.dur) + 2):
            changed = False
            for b, af, lag in self.prec:
                t = ls[af] - lag - self.dur[b]
                if t < ls[b]:
                    ls[b] = t
                    changed = True
            for b, af, u in self.maxlag:
                t = ls[b] + self.dur[b] + u
                if t < ls[af]:
                    ls[af] = t
                    changed = True
            if not changed:
                return ls
        raise ValueError("contradictory network")

    def total_float(self, required: dict[str, int]) -> dict[str, int]:
        """Float relative to milestone required days; unconstrained activities: slack to the horizon
        T = max(max EF, max required) among unconstrained activities (display convention of the engine)."""
        es = self.earliest_start()
        ls = self.latest_start(required)
        horizon = max([es[a] + self.dur[a] for a in self.dur] + list(required.values()) + [0])
        free = {a for a in self.dur if ls[a] == INF}
        lsh = {a: horizon - self.dur[a] for a in free}
        for _ in range(len(self.dur) + 2):
            changed = False
            for b, af, lag in self.prec:
                if b in free and af in free:
                    t = lsh[af] - lag - self.dur[b]
                    if t < lsh[b]:
                        lsh[b] = t
                        changed = True
            if not changed:
                break
        return {a: int(lsh[a] if a in free else ls[a]) - es[a] for a in self.dur}


def _derive_weight(c: Constraint, net: _Net) -> tuple[bool, str]:
    """True iff c.weight equals the weight implied by raw state data."""
    def act(node: str, suffix: str) -> Optional[str]:
        if node.endswith(suffix) and node[: -len(suffix)] in net.dur:
            return node[: -len(suffix)]
        return None

    if c.kind == "duration":
        a = act(c.frm, ".s")
        if a and c.to == f"{a}.f":
            return c.weight == net.dur[a], f"duration {a} = {net.dur[a]}"
        a = act(c.frm, ".f")
        if a and c.to == f"{a}.s":
            return c.weight == -net.dur[a], f"duration {a} = {net.dur[a]}"
        return False, f"malformed duration edge {c.frm}->{c.to}"
    if c.kind == "release":
        a = act(c.frm, ".s")
        if a and c.to == "Z":
            return c.weight == -net.floor(a), f"release {a} = {net.floor(a)}"
        return False, f"malformed release edge {c.frm}->{c.to}"
    if c.kind == "precedence":
        af, b = act(c.frm, ".s"), act(c.to, ".f")
        if af and b:  # min lag: b.f - af.s <= -lag
            lags = [lag for (bb, aa, lag) in net.prec if bb == b and aa == af]
            if not lags:
                return False, f"no precedence {b} -> {af} in state"
            return (-c.weight) in lags, f"lag {b}->{af} = {lags}"
        b, af = act(c.frm, ".f"), act(c.to, ".s")
        if b and af:  # max lag: af.s - b.f <= u
            us = [u for (bb, aa, u) in net.maxlag if bb == b and aa == af]
            if not us:
                return False, f"no max lag {b} -> {af} in state"
            return c.weight in us, f"max lag {b}->{af} = {us}"
        return False, f"malformed precedence edge {c.frm}->{c.to}"
    if c.kind == "deadline":
        a = act(c.to, ".f")
        reqs = [r for (_, ma, r) in net.deadlines if ma == a]
        if c.frm != "Z" or not reqs:
            return False, f"no milestone on {c.to}"
        return c.weight in reqs, f"required day(s) {reqs}"
    return False, f"unknown kind {c.kind}"


def _edge_changed_by_levers(c: Constraint, net: _Net) -> bool:
    if c.kind == "duration":
        return c.frm[:-2] in net.changed_dur
    if c.kind == "release":
        return c.frm[:-2] in net.changed_rel
    return False


def _allowed_sources(c: Constraint, state: ProjectState) -> Optional[set]:
    """SourceRefs a constraint may cite: the sources of the facts of the data element it comes from."""
    facts = {f.id: f for f in state.facts}

    def srcs(fids):
        return {(facts[f].source.doc_id, facts[f].source.start, facts[f].source.end, facts[f].source.quote)
                for f in fids if f in facts}

    acts = {a.id: a for a in state.activities}
    if c.kind in ("duration", "release"):
        a = acts.get(c.frm[:-2])
        return srcs(a.fact_ids) if a else None
    if c.kind == "precedence":
        ends = {c.frm[:-2], c.to[:-2]}
        out: set = set()
        for p in state.precedences:
            if {p.before, p.after} == ends:
                out |= srcs(p.fact_ids)
        return out
    if c.kind == "deadline":
        out = set()
        for m in state.milestones:
            if f"{m.activity}.f" == c.to:
                out |= srcs(m.fact_ids)
        return out
    return None


def check_sources(constraints: list[Constraint], state: ProjectState) -> list[str]:
    """A5: every quote is the exact document span, and every cited source belongs to a fact of the data
    element the constraint comes from (no invented provenance)."""
    bad = []
    for c in constraints:
        allowed = None
        for s in c.sources:
            if not quote_ok(state, s):
                bad.append(f"quote mismatch {s.doc_id}[{s.start}:{s.end}]")
                continue
            if allowed is None:
                allowed = _allowed_sources(c, state) or set()
            if (s.doc_id, s.start, s.end, s.quote) not in allowed:
                bad.append(f"source {s.doc_id}[{s.start}:{s.end}] is not a fact of {c.frm}->{c.to}")
    return bad


def _check_cycle(cs: list[Constraint], net: _Net) -> tuple[bool, str, int]:
    if not cs:
        return False, "empty cycle", 0
    for c in cs:
        ok, why = _derive_weight(c, net)
        if not ok:
            return False, f"weight {c.weight} on {c.frm}->{c.to} not implied ({why})", 0
    for i, c in enumerate(cs):
        nxt = cs[(i + 1) % len(cs)]
        if c.to != nxt.frm:
            return False, f"chain broken at {c.to} != {nxt.frm}", 0
    return True, "", sum(c.weight for c in cs)


def _check_schedule(sched: dict[str, int], net: _Net) -> tuple[bool, str]:
    if not sched:
        return False, "no schedule"
    if sched.get("Z", 0) != 0:
        return False, "schedule Z must be 0"
    t = dict(sched)
    t["Z"] = 0
    for frm, to, w in net.structural():
        if frm not in t or to not in t:
            return False, f"schedule missing {frm if frm not in t else to}"
        if t[to] - t[frm] > w:
            return False, f"violated {to} - {frm} <= {w}"
    return True, ""


def verify_certificate(cert: Certificate, state: ProjectState, lever_ids: Optional[list[str]] = None,
                       milestone_id: Optional[str] = None, job: Any = None) -> Verdict:
    name = f"certificate:{cert.kind}"
    try:
        lever_ids = claim_levers(cert.claim) if lever_ids is None else list(lever_ids)
        net = _Net(state, lever_ids, expected_deadlines(state, job)[0] if job is not None else None)
    except KeyError as e:
        return Verdict(check=name, passed=False, detail=f"unknown lever or activity {e}")
    errors = check_sources(cert.constraints, state)
    if errors:
        return Verdict(check=name, passed=False, detail="; ".join(errors[:5]))

    if cert.kind == "infeasible":
        ok, why, total = _check_cycle(cert.constraints, net)
        if not ok:
            return Verdict(check=name, passed=False, detail=why)
        if cert.total is not None and total != cert.total:
            return Verdict(check=name, passed=False, detail=f"sum {total} != stated total {cert.total}")
        if total >= 0:
            return Verdict(check=name, passed=False, detail=f"cycle total {total} is not negative")
        if "{inherent}" in (cert.claim or "") and any(c.kind == "deadline" for c in cert.constraints):
            return Verdict(check=name, passed=False, detail="'inherent' contradiction must not use a deadline")
        cm = _CHAIN_RE.search(cert.claim or "")
        if cm or "cannot finish" in (cert.claim or ""):
            why = _check_chain_claim(cert, net, milestone_id, cm, total)
            if why:
                return Verdict(check=name, passed=False, detail=why)
            return Verdict(check=name, passed=True,
                           detail=f"{len(cert.constraints)}-edge cycle, total {total} < 0, tight; chain and "
                                  f"{cm.group(3)} days re-derived")
        return Verdict(check=name, passed=True, detail=f"{len(cert.constraints)}-edge cycle, total {total} < 0")

    if cert.kind == "feasible":
        if lever_ids:
            bad = _admissible(state, lever_ids, state.today)
            if bad:
                return Verdict(check=name, passed=False, detail=f"plan not admissible on day {state.today}: {bad}")
            pm = _PRICE_RE.search(cert.claim or "")
            if pm:
                levers = {lv.id: lv for lv in state.levers}
                own = sum(price_on(levers[i], state.today) for i in lever_ids)
                stated = float(pm.group(1).replace(",", ""))
                if abs(own - stated) >= 0.5 + EPS:
                    return Verdict(check=name, passed=False,
                                   detail=f"stated price ${stated:,.0f} != own price sum ${own:,.2f} on day "
                                          f"{state.today}")
        ok, why = _check_schedule(cert.schedule or {}, net)
        if not ok:
            return Verdict(check=name, passed=False, detail=why)
        t = dict(cert.schedule or {})
        t["Z"] = 0
        stated = list(cert.constraints)
        ms = milestone_id or claim_milestone(cert.claim)
        for (mid, a, r) in net.deadlines:
            if mid == ms and t.get(f"{a}.f", 10**9) > r:
                return Verdict(check=name, passed=False, detail=f"{mid} finishes {t.get(a + '.f')} > required {r}")
        for c in stated:
            if c.kind == "deadline":
                a = c.to[:-2]
                reqs = [r for (_, ma, r) in net.deadlines if ma == a]
                if c.frm != "Z" or not reqs or c.weight > min(reqs):
                    return Verdict(check=name, passed=False,
                                   detail=f"deadline {c.weight} on {c.to} looser than "
                                          + ("the job's deadline" if job is not None else "the state's required day"))
            else:
                ok, why = _derive_weight(c, net)
                if not ok:
                    return Verdict(check=name, passed=False, detail=f"weight on {c.frm}->{c.to} not implied ({why})")
            if t.get(c.to, 10**9) - t.get(c.frm, -(10**9)) > c.weight:
                return Verdict(check=name, passed=False, detail=f"violated {c.description}")
        return Verdict(check=name, passed=True,
                       detail=f"schedule satisfies all {len(net.structural())} network constraints"
                              + (f" + {len(stated)} stated" if stated else "")
                              + (f" with levers {', '.join(lever_ids)}" if lever_ids else ""))

    if cert.kind == "zero_impact":
        ms = milestone_id or claim_milestone(cert.claim)
        mrows = [(mid, a, r) for (mid, a, r) in net.deadlines if mid == ms]
        if not mrows or not lever_ids:
            return Verdict(check=name, passed=False, detail="claim needs {levers: ...} and {milestone: ...}")
        _, a, _ = mrows[0]
        base = _Net(state, [])
        try:
            before = base.earliest_finish()[a]
            after = net.earliest_finish()[a]
        except ValueError as e:
            return Verdict(check=name, passed=False, detail=str(e))
        if before != after:
            return Verdict(check=name, passed=False, detail=f"{ms} moves {before} -> {after}")
        extra = ""
        if cert.constraints:
            chain = list(reversed(cert.constraints))  # cycle order: m.f -> ... -> Z
            if chain[0].frm != f"{a}.f" or chain[-1].to != "Z":
                return Verdict(check=name, passed=False, detail="chain must run from Z to the milestone finish")
            for i, c in enumerate(chain):
                ok, why = _derive_weight(c, net)
                if not ok:
                    return Verdict(check=name, passed=False, detail=f"chain weight on {c.frm}->{c.to}: {why}")
                if i + 1 < len(chain) and c.to != chain[i + 1].frm:
                    return Verdict(check=name, passed=False, detail=f"chain broken at {c.to}")
                if _edge_changed_by_levers(c, net):
                    return Verdict(check=name, passed=False, detail=f"chain uses {c.frm}->{c.to}, changed by the levers")
            length = -sum(c.weight for c in chain)
            if length != before:
                return Verdict(check=name, passed=False, detail=f"chain length {length} != finish {before}")
            extra = f"; binding chain of {length} days avoids every lever target"
        return Verdict(check=name, passed=True,
                       detail=f"{ms} earliest finish stays day {before} with {', '.join(lever_ids)}{extra}")

    return Verdict(check=name, passed=False, detail=f"unknown certificate kind {cert.kind}")


def _check_chain_claim(cert: Certificate, net: _Net, milestone_id: Optional[str], cm, total: int) -> Optional[str]:
    """R-MATH-9: the stated chain / day count of an infeasibility claim, re-derived (None = holds)."""
    if cm is None:
        return "claim says 'cannot finish' but not in the form 'by day R: the chain ... needs N days'"
    ms = milestone_id or claim_milestone(cert.claim)
    rows = [(mid, a, r) for (mid, a, r) in net.deadlines if mid == ms]
    if not rows:
        return "claim needs {milestone: ...} naming a milestone of the state"
    _, a, _ = rows[0]
    R, N = int(cm.group(1)), int(cm.group(3))
    dls = [c for c in cert.constraints if c.kind == "deadline"]
    if len(dls) != 1 or dls[0].to != f"{a}.f" or dls[0].weight != R:
        return f"the cycle must hold exactly one deadline edge, on {a}.f at day {R}"
    try:
        ef = net.earliest_finish()[a]
    except ValueError as e:
        return str(e)
    if N != ef:
        return f"claim says the chain needs {N} days; own earliest finish of {ms} is {ef}"
    if total != R - ef:
        return f"cycle total {total} != {R} - {ef} = {R - ef}: not the binding (tight) chain"
    steps = [(x, int(d)) for x, d in _STEP_RE.findall(cm.group(2))]
    order = []
    for c in cert.constraints:  # cycle order runs Z -> m.f -> ... back to Z: chain order is reversed
        if c.kind == "duration" and c.frm.endswith(".f") and c.to == c.frm[:-2] + ".s":
            order.append(c.frm[:-2])
    order.reverse()
    if [x for x, _ in steps] != order:
        return f"chain named {[x for x, _ in steps]} != the cycle's chain {order}"
    for x, d in steps:
        if net.dur.get(x) != d:
            return f"{x}({d}) in the claim, own duration {net.dur.get(x)}"
    return None


# --------------------------------------------------------------------------- min_relaxation


def verify_relaxation(cert: RelaxationCertificate, state: ProjectState, job: Any = None) -> Verdict:
    name = "certificate:min_relaxation"
    try:
        net = _Net(state, list(cert.levers), expected_deadlines(state, job)[0] if job is not None else None)
    except KeyError as e:
        return Verdict(check=name, passed=False, detail=f"unknown lever or activity {e}")
    ms = {m.id: m for m in state.milestones}
    if not cert.deadlines or any(k not in ms for k in cert.deadlines):
        return Verdict(check=name, passed=False, detail="deadlines must name milestones of the state")
    bad = _deadline_mismatch(cert.deadlines, state, job)
    if bad:
        return Verdict(check=name, passed=False, detail=bad)
    if cert.delta < 0:
        return Verdict(check=name, passed=False, detail="delta must be >= 0")
    errors = check_sources(cert.cycle, state)
    if errors:
        return Verdict(check=name, passed=False, detail="; ".join(errors[:5]))
    # upper bound: the schedule meets every deadline + delta
    ok, why = _check_schedule(cert.schedule, net)
    if not ok:
        return Verdict(check=name, passed=False, detail=f"schedule: {why}")
    for mid, day in cert.deadlines.items():
        fin = cert.schedule.get(f"{ms[mid].activity}.f")
        if fin is None or fin > day + cert.delta:
            return Verdict(check=name, passed=False, detail=f"{mid} finishes {fin} > {day} + {cert.delta}")
    if cert.delta == 0:
        return Verdict(check=name, passed=True, detail="schedule meets every deadline: no relaxation needed")
    # lower bound: tight cycle with exactly one deadline edge at the stated (unrelaxed) day, total -delta
    cs = cert.cycle
    dl = [c for c in cs if c.kind == "deadline"]
    if len(dl) != 1:
        return Verdict(check=name, passed=False, detail="tight cycle must contain exactly one deadline edge")
    d = dl[0]
    owner = [mid for mid, day in cert.deadlines.items() if f"{ms[mid].activity}.f" == d.to and day == d.weight]
    if d.frm != "Z" or not owner:
        return Verdict(check=name, passed=False, detail=f"deadline edge {d.frm}->{d.to} ({d.weight}) is not stated")
    core = [c for c in cs if c.kind != "deadline"]
    for c in core:
        ok, why = _derive_weight(c, net)
        if not ok:
            return Verdict(check=name, passed=False, detail=f"weight on {c.frm}->{c.to} not implied ({why})")
    for i, c in enumerate(cs):
        if c.to != cs[(i + 1) % len(cs)].frm:
            return Verdict(check=name, passed=False, detail=f"cycle broken at {c.to}")
    total = sum(c.weight for c in cs)
    if total != -cert.delta:
        return Verdict(check=name, passed=False, detail=f"cycle total {total} != -delta {-cert.delta} (not tight)")
    return Verdict(check=name, passed=True,
                   detail=f"relaxing by {cert.delta - 1} leaves a cycle of weight -1 (infeasible); the schedule "
                          f"meets every deadline + {cert.delta}: minimum relaxation = {cert.delta}")


# --------------------------------------------------------------------------- optimal_over_candidates


def _subset_problem(levers: dict, ids: list[str], candidates: set) -> Optional[tuple[str, str]]:
    s = set(ids)
    for i in ids:
        for x in levers[i].excludes or []:
            if x in s:
                return "excludes", f"{i} excludes {x}"
    for i in ids:
        for x in getattr(levers[i], "prerequisites", None) or []:
            if x not in s:
                return "prerequisite", f"{i} needs {x}" + ("" if x in candidates else " (not a candidate)")
    groups: dict[str, list[str]] = {}
    for i in ids:
        g = getattr(levers[i], "mode_of", None)
        if g:
            groups.setdefault(g, []).append(i)
    for g, members in groups.items():
        if len(members) > 1:
            return "mode", f"{', '.join(sorted(members))} are alternative modes of {g}"
    return None


def verify_optimality(cert: OptimalityCertificate, state: ProjectState, job: Any = None) -> Verdict:
    name = "certificate:optimal_over_candidates"

    def fail(msg: str) -> Verdict:
        return Verdict(check=name, passed=False, detail=msg)

    levers = {lv.id: lv for lv in state.levers}
    ms = {m.id: m for m in state.milestones}
    K = list(cert.candidates)
    if len(set(K)) != len(K) or any(k not in levers for k in K):
        return fail("candidates must be distinct levers of the state")
    if len(K) > MAX_VERIFY_LEVERS:
        return fail(f"{len(K)} candidates > {MAX_VERIFY_LEVERS}: not verifiable by enumeration")
    if cert.n_subsets != 2 ** len(K):
        return fail(f"n_subsets {cert.n_subsets} != 2^{len(K)}")
    for lid, lv in levers.items():
        if lid in K:
            if lv.valid_until_day is not None and lv.valid_until_day < cert.day:
                return fail(f"{lid} expired on day {lv.valid_until_day} but is a candidate on day {cert.day}")
            continue
        why = cert.excluded.get(lid)
        if why != "expired" or lv.valid_until_day is None or lv.valid_until_day >= cert.day:
            return fail(f"lever {lid} is neither a candidate nor verifiably expired on day {cert.day}")
    if not cert.deadlines or any(k not in ms for k in cert.deadlines):
        return fail("deadlines must name milestones of the state")
    bad = _deadline_mismatch(cert.deadlines, state, job)
    if bad:
        return fail(bad)
    if any(c not in K for c in cert.chosen):
        return fail("chosen levers must be candidates")
    price = {k: price_on(levers[k], cert.day) for k in K}
    cand = set(K)

    def evaluate(ids: list[str]) -> Optional[dict[str, int]]:
        try:
            ef = _Net(state, ids).earliest_finish()
        except ValueError:
            return None
        return {mid: ef[ms[mid].activity] for mid in cert.deadlines}

    def slack(fin: dict[str, int]) -> int:
        return min(cert.deadlines[m] - f for m, f in fin.items())

    # the chosen subset
    prob = _subset_problem(levers, cert.chosen, cand)
    if prob:
        return fail(f"chosen subset invalid: {prob[1]}")
    cost = sum(price[k] for k in cert.chosen)
    if abs(cost - cert.chosen_cost_usd) > EPS:
        return fail(f"chosen cost ${cert.chosen_cost_usd:,.2f} != own price sum ${cost:,.2f} on day {cert.day}")
    if cert.budget_usd is not None and cost > cert.budget_usd + EPS:
        return fail("chosen subset exceeds the budget")
    fin = evaluate(cert.chosen)
    if fin is None or fin != cert.chosen_finish:
        return fail(f"chosen finish {cert.chosen_finish} != own {fin}")
    if any(fin[m] > d for m, d in cert.deadlines.items()):
        return fail(f"chosen subset misses a deadline: {fin} vs {cert.deadlines}")
    chosen_key = (cost, -slack(fin), len(cert.chosen), tuple(sorted(cert.chosen)))
    # every preceding subset is listed, and each reason holds
    listed: dict[frozenset, SubsetRecord] = {}
    for r in cert.preceding:
        k = frozenset(r.levers)
        if k in listed or not k <= cand:
            return fail(f"duplicate or non-candidate subset {sorted(k)}")
        listed[k] = r
    n_checked = 0
    for n in range(len(K) + 1):
        for combo in itertools.combinations(K, n):
            ids = list(combo)
            c = sum(price[k] for k in ids)
            if frozenset(ids) == frozenset(cert.chosen) or c > cost + EPS:
                continue
            rec = listed.pop(frozenset(ids), None)
            if rec is None:
                return fail(f"subset {sorted(ids)} (${c:,.0f} <= ${cost:,.0f}) is not accounted for")
            n_checked += 1
            if abs(rec.cost_usd - c) > EPS:
                return fail(f"subset {sorted(ids)} stated ${rec.cost_usd:,.2f} != own ${c:,.2f}")
            p = _subset_problem(levers, ids, cand)
            if rec.reason in ("excludes", "prerequisite", "mode"):
                if p is None or p[0] != rec.reason:
                    return fail(f"subset {sorted(ids)}: reason {rec.reason} does not hold")
                continue
            if p is not None:
                return fail(f"subset {sorted(ids)} is invalid ({p[1]}) but listed as {rec.reason}")
            if rec.reason == "budget":
                if cert.budget_usd is None or c <= cert.budget_usd + EPS:
                    return fail(f"subset {sorted(ids)}: within budget")
                continue
            f = evaluate(ids)
            if rec.reason == "contradiction":
                if f is not None:
                    return fail(f"subset {sorted(ids)}: network is not contradictory")
                continue
            if f is None:
                return fail(f"subset {sorted(ids)}: contradictory network listed as {rec.reason}")
            if rec.finish and rec.finish != f:
                return fail(f"subset {sorted(ids)}: stated finish {rec.finish} != own {f}")
            meets = all(f[m] <= d for m, d in cert.deadlines.items())
            if rec.reason == "deadline":
                if meets:
                    return fail(f"subset {sorted(ids)} meets every deadline ({f})")
                continue
            if rec.reason == "tie_break":
                if cert.budget_usd is not None and c > cert.budget_usd + EPS:
                    return fail(f"subset {sorted(ids)} is over budget, not a tie")
                key = (c, -slack(f), len(ids), tuple(sorted(ids)))
                if not meets or abs(c - cost) > EPS or not (chosen_key[1:] < key[1:]):
                    return fail(f"subset {sorted(ids)}: tie-break does not favour the chosen subset")
                continue
            return fail(f"unknown reason {rec.reason}")
    if listed:
        return fail(f"listed subsets that do not precede the chosen one: {[sorted(k) for k in listed][:3]}")
    return Verdict(check=name, passed=True,
                   detail=f"cheapest among the {cert.n_subsets} subsets of these {len(K)} levers on day {cert.day}: "
                          f"{n_checked} subsets costing <= ${cost:,.0f} re-checked and each fails")


# --------------------------------------------------------------------------- dispatch


def verify_any(cert: Any, state: ProjectState, job: Any = None) -> Verdict:
    """Verify any certificate kind given as a model or a dict (deadlines re-derived from state + job)."""
    if isinstance(cert, BaseModel):
        cert = cert.model_dump()
    kind = (cert or {}).get("kind")
    try:
        if kind == "min_relaxation":
            return verify_relaxation(RelaxationCertificate.model_validate(cert), state, job)
        if kind == "optimal_over_candidates":
            return verify_optimality(OptimalityCertificate.model_validate(cert), state, job)
        return verify_certificate(Certificate.model_validate(cert), state, job=job)
    except Exception as e:  # noqa: BLE001 - a malformed certificate is a failed verification
        return Verdict(check=f"certificate:{kind}", passed=False, detail=f"malformed: {type(e).__name__}: {e}")


def total_float(state: ProjectState) -> dict[str, int]:
    """Independent float computation (vs milestone required days; see the engine's convention)."""
    net = _Net(state, [])
    req: dict[str, int] = {}
    for _, a, r in net.deadlines:
        req[a] = min(req.get(a, r), r)
    return net.total_float(req)


def unconstrained_activities(state: ProjectState) -> set[str]:
    net = _Net(state, [])
    req: dict[str, int] = {}
    for _, a, r in net.deadlines:
        req[a] = min(req.get(a, r), r)
    ls = net.latest_start(req)
    return {a for a, v in ls.items() if v == INF}


# --------------------------------------------------------------------------- resource sequencing (B5)


def verify_sequence(state: ProjectState, seq: dict) -> Verdict:
    """Independent check of a scheduler.sequence() result: the schedule (P50 or nominal scenario) meets durations, precedences,
    releases, booking windows and every capacity; and every pair of activities sharing a resource that the
    partial order (precedences + arcs) leaves unordered overlapped in that schedule - so any set of mutually
    unordered activities was running at one common instant (intervals on a line) and can never exceed the
    capacity, whatever the durations."""
    name = "sequence:resource_feasible"
    try:
        cap = {k: int(v) for k, v in seq["capacities"].items()}
        dur = {k: int(v) for k, v in seq["durations"].items()}
        sch = {k: (int(v[0]), int(v[1])) for k, v in seq["schedule"].items()}
        arcs = [tuple(x) for x in seq.get("arcs", [])]
    except (KeyError, TypeError, ValueError) as e:
        return Verdict(check=name, passed=False, detail=f"malformed: {e}")
    acts = {a.id: a for a in state.activities}
    if set(sch) != set(acts) or set(dur) != set(acts):
        return Verdict(check=name, passed=False, detail="schedule must cover every activity")
    scen = str(seq.get("scenario", "p50"))
    if scen == "nominal":
        off = [a for a in acts if dur[a] != acts[a].duration.nominal_days]
        if off:
            return Verdict(check=name, passed=False, detail=f"nominal scenario but durations differ for {off[:3]}")
    for a, (s, f) in sch.items():
        if f - s != dur[a]:
            return Verdict(check=name, passed=False, detail=f"{a}: {f} - {s} != duration {dur[a]}")
        r = acts[a].release_day
        if s < max(r if r is not None else 0, 0):
            return Verdict(check=name, passed=False, detail=f"{a} starts before its release")
        w = list(getattr(acts[a], "windows", None) or [])
        if w and s not in w:
            return Verdict(check=name, passed=False, detail=f"{a} starts on day {s}, not a booking window")
    for p in state.precedences:
        if sch[p.after][0] < sch[p.before][1] + p.lag_days:
            return Verdict(check=name, passed=False, detail=f"precedence {p.before} -> {p.after} violated")
    for i, j in arcs:
        if sch[j][0] < sch[i][1]:
            return Verdict(check=name, passed=False, detail=f"arc {i} -> {j} not respected by the schedule")
    use = {a.id: dict(getattr(a, "resources", None) or {}) for a in state.activities}
    horizon = max([f for _, f in sch.values()] + [0])
    for r, c in cap.items():
        for t in range(horizon):
            u = sum(use[a].get(r, 0) for a, (s, f) in sch.items() if s <= t < f)
            if u > c:
                return Verdict(check=name, passed=False, detail=f"{r}: {u} units on day {t} > capacity {c}")
    succ: dict[str, set] = {a: set() for a in acts}
    for p in state.precedences:
        succ[p.before].add(p.after)
    for i, j in arcs:
        succ[i].add(j)

    def reach(a: str) -> set:
        seen, stack = set(), [a]
        while stack:
            for b in succ[stack.pop()]:
                if b not in seen:
                    seen.add(b)
                    stack.append(b)
        return seen

    r_of = {a: reach(a) for a in acts}
    for i, j in itertools.combinations(sorted(acts), 2):
        if not any(use[i].get(r, 0) > 0 and use[j].get(r, 0) > 0 for r in cap):
            continue
        if j in r_of[i] or i in r_of[j]:
            continue
        (si, fi), (sj, fj) = sch[i], sch[j]
        if not (si < fj and sj < fi) and dur[i] > 0 and dur[j] > 0:
            return Verdict(check=name, passed=False,
                           detail=f"{i} and {j} share a resource, are unordered, and did not overlap")
    return Verdict(check=name, passed=True,
                   detail=f"{scen} schedule within every capacity; {len(arcs)} sequencing arcs make the partial order "
                          f"resource-feasible for any durations")
