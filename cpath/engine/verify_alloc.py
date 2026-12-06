"""F1/F2: decision-critical verification (KICKOFF_v5 section 6, PLAN section 4 F).

Question answered: which uncertain or ambiguous facts could change TODAY's decision, what is it worth to resolve
each one, and which verification is worth its cost and delay?

Economics (the SAME loss as V1 risk and V2 ask):
    loss of a lever set A = price of A on its execution day + E[delay loss at the milestone]
    delay loss            = chance.delay_loss_from (the delay_cost fact, rate / cap / LD steps)
    belief                = the joint belief of cpath.engine.voi (exact enumeration of every uncertain duration and
                            shared factor when small, else CRN Monte Carlo); lever prices, availability, approval
                            latency (1 day, as in the ask analyzer), reservations and the decision horizon follow
                            the ask analyzer's timing exactly.
    today's plan a0       = argmin_A loss on the project state as recorded (point facts at their primary value,
                            uncertain durations at their distributions) = voi's "act now" set.

For a fact f with readings r (probabilities p_r):
    EVPI_f      = sum_r p_r [Loss_r(a0) - Loss_r(a*(r))]           (PLAN F1; a*(r) = best plan if r were true)
    evpi_bayes  = textbook EVPI against the best plan under the mixture of readings (<= EVPI_f)
    "can change today's decision" <=> EVPI_f > EPS_USD (half a cent: a numerical tolerance, not a tuning knob).
For a verification method m (accuracy matrix R[r, answer], cost c_m, delay tau_m):
    EVSI_m      = value of m's answer if it were free and instant
    net_m       = V_now - V_ask(m)  =  EVSI_m - c_m - delay_cost_m
    delay_cost  = what the tau_m days of waiting cost, after the best commit-now / reserve option (as in voi)
    V_now is the best plan under today's belief, so a method with an uninformative answer has net = -c_m.

Readings come from:
    * Fact.alternatives (point facts; e.g. the "03/04" date). A reading is applied to every network object that
      cites the fact (Activity / Milestone / Lever / Precedence fact_ids) or to the delay cost; a fact no object
      cites cannot change any plan: EVPI = $0 exactly, and the reason says so.
    * duration_outcomes facts: each outcome of the activity is a reading (the activity's OWN outcome, before
      factor shifts); kind "factor" facts: each factor state is a reading.
    * ambiguous claims of the evidence compiler (optional): matched to the fact with the same document span; an
      unmatched claim about an untracked subject cannot change a plan (EVPI $0); an unmatched claim about a network
      subject cannot be valued automatically -> needs_human (fail closed).
A fact with a single reading on record has EVPI $0 UNDER THE MODEL: nothing in the belief says it could be
otherwise. That is not proof that it is right; the panel says so.

Verification ladder (F1):
    code   free, instant: exact-quote check (cpath.project.quote_ok) re-run here. It cannot tell readings apart
           (parse and locale evidence are already inside the reading probabilities), so its EVSI is $0.
    model  cheap re-read of the source span by a DIFFERENT model id (MODEL_REREAD). Accuracy and price are
           SYNTHETIC assumptions (labelled). No model is ever called here: status "pending" when no provider is
           configured. Two models agreeing is evidence, not proof.
    human  a stakeholder / human confirmation: the project's own V2 Question when one targets the fact's latent
           (cost, delay, reliability from the data), else HUMAN_CONFIRM (SYNTHETIC defaults, labelled).
Spend (allocate): greedy by marginal net value per dollar; after each step the value of every further method on
that fact is recomputed given the methods already chosen (combined answers), so the ladder is adaptive.
Facts are valued one at a time (the others at today's belief); the joint value of verifying two facts can differ.

F2 mandatory floor: required_verifications(state, action_or_plan) lists the mandatory_verification facts an
action depends on that still lack a passing code check or a human confirmation, whatever their EVPI.

STABLE API (other modules and the C8 harness read these shapes; add, never rename):
    analyse(state, milestone=None, job=None, evidence=None, today=None) -> dict
        {"status", "needs_human", "reason", "milestone_id", "today", "todays_plan": {...},
         "items": [item], "critical": [fact ids], "skipped": [fact ids], "single_reading": [{...}],
         "counts": {...}, "allocation": {...}, "mandatory": {...}, "assumptions": [...]}
        item = {"fact_id", "kind", "subject", "readings": [{"label", "value", "probability", "plan_if_true",
                "loss_if_true_usd", "loss_of_todays_plan_usd", "regret_usd"}], "evpi_usd", "evpi_bayes_usd",
                "can_change_decision", "linked", "reason", "methods": [method], "best_method", "status", ...}
        method = {"method", "level", "by", "cost_usd", "delay_days", "accuracy", "synthetic", "available",
                  "status", "evsi_usd", "delay_cost_usd", "net_usd", "net_per_usd"}
    evpi_from_losses(p, loss, a0) -> float          (pure arithmetic: loss[r][a], used by tests and checkers)
    allocate(state, budget_usd, **kw) -> dict        (greedy; C8 hook)
    allocate_bruteforce(state, budget_usd, **kw) -> dict   (reference: every subset, small instances only)
    required_verifications(state, action_or_plan) -> list[dict]
All numbers are MODELED under the stated (synthetic) distributions, in US dollars.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date
from itertools import combinations, product
from typing import Any, Iterable, Optional, Sequence

import numpy as np

from cpath.engine import chance, voi
from cpath.engine import stochastic as st
from cpath.schemas import Fact, JobProgram, ProjectState

EPS_USD = 0.005  # EVPI above half a cent => "can change today's decision" (numerical tolerance only)
APPROVAL_LATENCY_DAYS = 1  # same as cpath.analyzers.ask.APPROVAL_LATENCY_DAYS (tested)
MAX_BRUTE_PAIRS = 16  # allocate_bruteforce enumerates 2^pairs subsets
MAX_POINT_READINGS = 8

# SYNTHETIC assumptions (labelled in every output that uses them; replace with measured values when available).
MODEL_REREAD = {"method": "model re-read", "level": "model", "by": "gemini-frontier", "accuracy": 0.90,
                "cost_usd": 0.01, "delay_days": 0, "synthetic": True,
                "note": "SYNTHETIC accuracy 0.90 and price $0.01 per re-read (order of magnitude of one short "
                        "prompt at frontier-model prices); a different model id from the extractor's"}
HUMAN_CONFIRM = {"method": "ask the sender", "level": "stakeholder", "by": "document sender", "accuracy": 0.98,
                 "cost_usd": 25.0, "delay_days": 1, "synthetic": True,
                 "note": "SYNTHETIC: 0.98 accuracy, $25 of staff time, answer next day"}
CODE_CHECK = {"method": "code check", "level": "code", "by": "quote_ok", "accuracy": None, "cost_usd": 0.0,
              "delay_days": 0, "synthetic": False,
              "note": "exact-quote check re-run now; cannot tell the readings apart (parse and locale evidence are "
                      "already in the reading probabilities)"}
RECORD_ACCURACY = {"model": MODEL_REREAD["accuracy"], "human": HUMAN_CONFIRM["accuracy"],
                   "stakeholder": HUMAN_CONFIRM["accuracy"]}

DAY_FIELDS = ("required_day", "release_day", "valid_until_day")
NUM_FIELDS = ("duration_days", "effect_days", "usd_per_day", "cost_usd", "lag_days")

ASSUMPTIONS = [
    "Loss = price of the lever set on its execution day + expected delay loss at the milestone (the delay_cost "
    "fact: rate, cap and LD steps), the same loss as the risk and ask analyzers.",
    "Today's plan = the lever set the ask analyzer would buy now (approval latency 1 day) on the project as "
    "recorded; EVPI is measured against it (PLAN F1).",
    "Facts are valued one at a time, the others at today's belief.",
    "A fact with a single reading on record has EVPI $0 under the model; that is not proof that it is right.",
    "Model re-read and stakeholder-confirmation accuracies and prices are SYNTHETIC unless the project defines a "
    "Question for the fact; no model is called by this module.",
]


# --------------------------------------------------------------------------- small helpers


def _r2(x) -> Optional[float]:
    return None if x is None else round(float(x), 2) + 0.0


def evpi_from_losses(p: Sequence[float], loss: Sequence[Sequence[float]], a0: int) -> float:
    """Pure arithmetic. p[r] probabilities, loss[r][a] = Loss_r(a) (normalised per reading), a0 = today's plan.
    EVPI = sum_r p_r (loss[r][a0] - min_a loss[r][a])."""
    return float(sum(pr * (row[a0] - min(row)) for pr, row in zip(p, loss)))


def _iso_day(state: ProjectState, v) -> Optional[int]:
    if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return (date.fromisoformat(v) - date.fromisoformat(state.day0_date)).days
    return None


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _confusion(k: int, acc: Optional[float]) -> np.ndarray:
    """k x k answer matrix: diagonal acc, the rest spread evenly; acc None => uninformative (all rows equal)."""
    if acc is None or k < 2:
        return np.full((k, 1), 1.0)
    R = np.full((k, k), (1.0 - acc) / (k - 1))
    np.fill_diagonal(R, acc)
    return R


def _links(state: ProjectState) -> dict[str, list[tuple[str, Any]]]:
    out: dict[str, list[tuple[str, Any]]] = {}
    for kind, coll in (("activity", state.activities), ("milestone", state.milestones), ("lever", state.levers),
                       ("precedence", state.precedences), ("submittal", state.submittals),
                       ("quote", state.quotes)):
        for o in coll:
            for fid in getattr(o, "fact_ids", []) or []:
                out.setdefault(fid, []).append((kind, o))
    return out


def _milestone(state: ProjectState, job: Optional[JobProgram], milestone: Optional[str]):
    """Milestone with a delay cost: argument, job DelayCost/Deadline, else the first delay_cost fact, else the
    first late milestone (same order as the ask analyzer's resolve)."""
    if milestone:
        return state.milestone(milestone)
    for p in (job.constraints if job else []):
        if getattr(p, "type", None) in ("delay_cost", "deadline") and getattr(p, "milestone", None):
            return state.milestone(p.milestone)
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "delay_cost" and v.get("milestone"):
            try:
                return state.milestone(v["milestone"])
            except StopIteration:
                continue
    return state.milestones[0] if state.milestones else None


# --------------------------------------------------------------------------- belief (voi.Joint) with our loss


def _joint(state: ProjectState, m, dl: chance.DelayLoss, today: int, required: int, lever_ids: Optional[list[str]],
           latency: int, horizon: int) -> voi.Joint:
    levers = voi.relevant_levers(state, m.activity) if lever_ids is None else [state.lever(x) for x in lever_ids]
    J = voi.make_joint(state, m.id, dl.usd_per_day, today, required, levers, [], latency, horizon, None)
    if dl.cap_usd is not None or dl.steps:  # same piecewise-linear loss as the risk analyzer
        net = st._net(state)
        for A in range(J.nA):
            fin, _ = st.finish_days(state, J.draws.base, [J.levers[i] for i in range(len(J.levers)) if A >> i & 1],
                                    net)
            J.L[A] = dl(np.maximum(0, fin[m.id] - required))
    return J


@dataclass
class _Reading:
    label: str
    value: Any
    p: float
    LW: np.ndarray  # (nA,) expected delay loss x p  (unnormalised)
    J: voi.Joint  # whose cost(day) prices this reading's lever sets
    note: str = ""


@dataclass
class FactModel:
    """Readings of one fact on a shared lever indexing; values follow voi.Joint's timing exactly."""

    J0: voi.Joint
    readings: list[_Reading]
    today: int
    _act: dict = field(default_factory=dict)

    @property
    def k(self) -> int:
        return len(self.readings)

    def _C(self, day: int) -> np.ndarray:
        return np.array([r.J.cost(day) for r in self.readings])  # (k, nA)

    def _P(self) -> np.ndarray:
        return np.array([r.p for r in self.readings])

    def _LW(self) -> np.ndarray:
        return np.array([r.LW for r in self.readings])

    def act(self, lam: np.ndarray, t: int, bought: int = 0, holds: tuple = ()) -> tuple[float, int]:
        """min over lever sets A (compatible, >= bought, open at t + latency) of
        sum_r lam_r [p_r (c_r(A) - c_r(bought)) + LW_r(A)]; after the horizon nothing more can be bought."""
        J = self.J0
        lam = np.asarray(lam, dtype=float)
        if t > J.horizon_day:
            return float(lam @ self._LW()[:, bought]), bought
        te = t + J.latency
        C = self._C(te)
        w = lam * self._P()
        tot = w @ (C - C[:, [bought]]) + lam @ self._LW()
        allowed = bought | J.open_bits(te, holds)
        mask = J.compat & ((J.bits & bought) == bought) & ((J.bits & ~allowed) == 0)
        tot = np.where(mask, tot, np.inf)
        A = int(np.argmin(tot))
        return float(tot[A]), A

    def value_of(self, A: int, r: int, t: int) -> float:
        """Unnormalised loss of buying A now if reading r is true (p_r x Loss_r(A))."""
        te = t + self.J0.latency
        rd = self.readings[r]
        return float(rd.p * rd.J.cost(te)[A] + rd.LW[A])

    def ask(self, methods: list[dict], t: int) -> dict:
        """Best (commit-now A0, reserve R) then act on the combined answer of `methods` (voi.Joint.ask semantics).
        Returns {"value", "A0", "R", "policy"}; value includes the methods' cost."""
        J = self.J0
        mats = [np.asarray(mm["R"], dtype=float) for mm in methods]
        cost = float(sum(mm["cost_usd"] for mm in methods))
        delay = max([int(mm["delay_days"]) for mm in methods] or [0])
        ys = list(product(*[range(M.shape[1]) for M in mats]))
        lik = np.array([[float(np.prod([M[r, y[j]] for j, M in enumerate(mats)])) for r in range(self.k)]
                        for y in ys]) if mats else np.ones((1, self.k))
        te = t + J.latency
        t_ans = t + delay
        tb = t_ans + J.latency
        now_open = J.open_bits(te)
        perish = reservable = 0
        for i, lv in enumerate(J.levers):
            if not (now_open >> i & 1):
                continue
            later_open = voi.buyable(lv, tb) and t_ans <= J.horizon_day
            if not later_open or voi.price(lv, tb) > voi.price(lv, te) + voi.EPS:
                perish |= 1 << i
            if (lv.reservation is not None and voi.buyable(lv, te) and not voi.buyable(lv, tb)
                    and te + lv.reservation.hold_days >= tb and t_ans <= J.horizon_day):
                reservable |= 1 << i
        C = self._C(te)
        P = self._P()
        best = None
        for A0 in voi._submasks(perish):
            if not J.compat[A0]:
                continue
            for R in voi._submasks(reservable & ~A0):
                res_cost = sum(J.levers[i].reservation.cost_usd for i in range(len(J.levers)) if R >> i & 1)
                holds = tuple(sorted((i, te + J.levers[i].reservation.hold_days)
                                     for i in range(len(J.levers)) if R >> i & 1))
                total = cost + float(P @ C[:, A0]) + res_cost
                pol = []
                for yi in range(len(ys)):
                    v, A = self.act(lik[yi], t_ans, A0, holds)
                    total += v
                    pol.append(A)
                key = (round(total, 6), bin(R).count("1"), bin(A0).count("1"))
                if best is None or key < best[0]:
                    best = (key, {"value": total, "A0": A0, "R": R, "policy": pol, "answers": ys,
                                  "p_answer": [float(lik[yi] @ P) for yi in range(len(ys))]})
        return best[1]

    def instant(self, methods: list[dict], t: int) -> float:
        """Expected loss if the methods' answers were free and instant (no commit / reserve needed)."""
        mats = [np.asarray(mm["R"], dtype=float) for mm in methods]
        ys = list(product(*[range(M.shape[1]) for M in mats]))
        tot = 0.0
        for y in ys:
            lam = np.array([float(np.prod([M[r, y[j]] for j, M in enumerate(mats)])) for r in range(self.k)])
            tot += self.act(lam, t)[0]
        return tot


# --------------------------------------------------------------------------- readings of a fact


def _reading_fields(state: ProjectState, f: Fact, value) -> Optional[dict]:
    """Fields a reading overrides: a dict reading as given; a scalar mapped onto the fact value's single
    day / number field. None => the reading has no field the network could take."""
    if isinstance(value, dict):
        out = dict(value)
        if "date" in out and not any(k in out for k in DAY_FIELDS) and isinstance(f.value, dict):
            d = _iso_day(state, out["date"])
            tgt = next((k for k in DAY_FIELDS if k in f.value), None)
            if d is not None and tgt:
                out[tgt] = d
        return out
    if not isinstance(f.value, dict):
        return None
    d = _iso_day(state, value)
    if d is not None:
        tgt = next((k for k in DAY_FIELDS if k in f.value), None)
        return {tgt: d, "date": value} if tgt else None
    if _num(value):
        tgt = next((k for k in NUM_FIELDS if k in f.value), None)
        return {tgt: value} if tgt else None
    return None


def apply_reading(state: ProjectState, f: Fact, value, links: Optional[dict] = None):
    """(state', delay_cost_value or None, required_day or None, changed: list[str], problems: list[str]).
    `changed` empty and no problems => nothing in the decision model reads this reading."""
    links = _links(state) if links is None else links
    fields = _reading_fields(state, f, value)
    objs = links.get(f.id, [])
    if fields is None:
        if objs:
            return state, None, None, [], [f"reading {value!r} of {f.id} does not map onto a field of "
                                           f"{[k for k, _ in objs]} it supports"]
        return state, None, None, [], []
    s = state.model_copy(deep=True)
    changed, problems, dc, req = [], [], None, None
    if isinstance(f.value, dict) and f.value.get("kind") == "delay_cost":
        dc = {**f.value, **{k: v for k, v in fields.items() if k in ("usd_per_day", "cap_usd", "steps")}}
        changed.append("delay_cost")
    for kind, o in objs:
        oid = getattr(o, "id", None) or f"{o.before}->{o.after}"
        if kind == "activity":
            a = s.activity(o.id)
            if "duration_days" in fields and _num(fields["duration_days"]):
                delta = int(fields["duration_days"]) - a.duration.nominal_days
                if delta:
                    a.duration.nominal_days += delta
                    if a.duration.outcomes:
                        a.duration.outcomes = [max(0, int(x) + delta) for x in a.duration.outcomes]
                    changed.append(f"{oid}.duration {delta:+d} d")
            if "release_day" in fields and _num(fields["release_day"]) and a.release_day is not None:
                if int(fields["release_day"]) != a.release_day:
                    a.release_day = int(fields["release_day"])
                    changed.append(f"{oid}.release_day={a.release_day}")
        elif kind == "milestone" and "required_day" in fields and _num(fields["required_day"]):
            ms = s.milestone(o.id)
            if int(fields["required_day"]) != ms.required_day:
                ms.required_day = req = int(fields["required_day"])
                changed.append(f"{oid}.required_day={req}")
        elif kind == "lever":
            lv = s.lever(o.id)
            if "from_day" in (f.value if isinstance(f.value, dict) else {}) and "cost_usd" in fields:
                fd = int(f.value["from_day"])
                sched = [(d, c) for d, c in (lv.cost_schedule or []) if d != fd] + [(fd, float(fields["cost_usd"]))]
                if sorted(sched) != sorted(lv.cost_schedule or []):
                    lv.cost_schedule = sorted(sched)
                    changed.append(f"{oid}.price from day {fd}={fields['cost_usd']}")
            else:
                for k in ("effect_days", "cost_usd", "valid_until_day"):
                    if k in fields and _num(fields[k]) and getattr(lv, k) != fields[k]:
                        setattr(lv, k, type(getattr(lv, k) or 0)(fields[k]) if k != "valid_until_day"
                                else int(fields[k]))
                        changed.append(f"{oid}.{k}={fields[k]}")
        elif kind == "precedence" and "lag_days" in fields and _num(fields["lag_days"]):
            for p in s.precedences:
                if p.before == o.before and p.after == o.after and p.lag_days != int(fields["lag_days"]):
                    p.lag_days = int(fields["lag_days"])
                    changed.append(f"{oid}.lag={p.lag_days}")
    usable = {"duration_days", "release_day", "required_day", "effect_days", "cost_usd", "valid_until_day",
              "lag_days", "usd_per_day", "cap_usd", "steps"}
    if objs and not changed and (set(fields) & usable) == set() and fields:
        problems.append(f"reading {value!r} of {f.id}: none of its fields {sorted(fields)} is used by "
                        f"{[k for k, _ in objs]}")
    return s, dc, req, changed, problems


def _is_primary(state: ProjectState, f: Fact, v) -> bool:
    """True if reading v says the same as the fact's recorded value (equal, or every field it sets agrees)."""
    if v == f.value:
        return True
    fields = _reading_fields(state, f, v) if isinstance(f.value, dict) else None
    return bool(fields) and all(f.value.get(k) == x for k, x in fields.items() if k != "date")


def _readings_of(state: ProjectState, f: Fact) -> list[tuple[str, Any, float, str]]:
    """(label, value, probability, note) for a fact's alternatives; the primary value is added if missing."""
    alts = [(str(a.value if not isinstance(a.value, dict) else a.value.get("date", a.value)), a.value,
             float(a.probability), a.note) for a in f.alternatives]
    if not any(_is_primary(state, f, v) for _, v, _, _ in alts):
        rest = 1.0 - sum(p for _, _, p, _ in alts)
        if rest > 1e-9:
            alts.insert(0, (str(f.value), f.value, rest, "primary value on record"))
    tot = sum(p for _, _, p, _ in alts)
    return [(lab, v, p / tot, n) for lab, v, p, n in alts] if tot > 0 else []


def _record_likelihood(state: ProjectState, f: Fact, values: list) -> tuple[np.ndarray, list[str]]:
    """Posterior multiplier over readings from verification records on the fact (confirmed / refuted refer to
    the primary value). Code records do not discriminate between readings."""
    k = len(values)
    lam = np.ones(k)
    used = []
    prim = [_is_primary(state, f, v) for v in values]
    for rec in f.verification:
        acc = RECORD_ACCURACY.get(rec.level)
        if acc is None or rec.verdict == "unclear" or k < 2:
            continue
        other = (1.0 - acc) / (k - 1)
        if rec.verdict == "confirmed":
            lam *= np.array([acc if pr else other for pr in prim])
        else:
            lam *= np.array([1.0 - acc if pr else 1.0 - other for pr in prim])
        used.append(f"{rec.level} {rec.verdict} on day {rec.day}")
    return lam, used


# --------------------------------------------------------------------------- items


def _latent_items(state: ProjectState, J0: voi.Joint) -> list[dict]:
    """Uncertain activity durations (one item per duration_outcomes fact / activity) and factor states."""
    out, seen = [], set()
    by_act = {}
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "duration_outcomes" and v.get("activity"):
            by_act.setdefault(v["activity"], f.id)
    for a in state.activities:
        if not a.duration.outcomes or len(a.duration.outcomes) < 2:
            continue
        fid = by_act.get(a.id) or (a.fact_ids[0] if a.fact_ids else f"activity:{a.id}")
        oi = np.asarray(J0.draws.outcome_idx[a.id])
        probs = a.duration.probs or [1.0 / len(a.duration.outcomes)] * len(a.duration.outcomes)
        rd = [(f"{o} d", int(o), float(probs[i]), (oi == i).astype(float)) for i, o in enumerate(a.duration.outcomes)]
        out.append({"fact_id": fid, "kind": "outcomes", "subject": a.id, "latent": a.id, "readings": rd})
        seen.add(fid)
    for fm in st.factor_models(state):
        fs = np.asarray(J0.draws.factor_state.get(fm["name"]))
        if fs is None or fs.ndim == 0:
            continue
        labels = ["active", "inactive"] if fm["binary"] else [f"state {i}" for i in range(len(fm["states"]))]
        rd = [(labels[i], labels[i], float(s_["p"]), (fs == i).astype(float)) for i, s_ in enumerate(fm["states"])]
        out.append({"fact_id": fm["fact_id"], "kind": "factor", "subject": fm["name"], "latent": None, "readings": rd})
    return out


def _source(state: ProjectState, fid: str) -> Optional[dict]:
    try:
        return state.fact(fid).source.model_dump()
    except StopIteration:
        return None


def _methods_for(state: ProjectState, item: dict, k: int) -> list[dict]:
    """The verification ladder for an item with k readings; each method carries its answer matrix R[r, y]."""
    from cpath.project import quote_ok

    out = []
    try:
        f = state.fact(item["fact_id"])
    except StopIteration:
        f = None
    if f is not None:
        ok = quote_ok(state, f.source)
        out.append({**CODE_CHECK, "R": _confusion(k, None), "available": True,
                    "status": "done: quote matches the source" if ok else "done: QUOTE MISMATCH"})
    if item["kind"] in ("alternatives", "evidence_claim"):
        from cpath import llm

        try:
            configured = llm._vendor(MODEL_REREAD["by"]) in llm._PROVIDERS
        except Exception:  # noqa: BLE001
            configured = False
        out.append({**MODEL_REREAD, "R": _confusion(k, MODEL_REREAD["accuracy"]), "available": configured,
                    "status": "available" if configured else "pending: no model provider configured (no keys)"})
    qs = [q for q in state.questions if q.latent in (item.get("latent"), item["fact_id"])]
    for q in qs:
        R = voi.reliability(q, k) if item.get("latent") else (np.array(q.reliability, dtype=float)
                                                              if q.reliability else np.eye(k))
        out.append({"method": f"ask {q.id}", "level": "stakeholder", "by": q.owner_role, "accuracy": None,
                    "question_id": q.id, "cost_usd": float(q.cost_usd), "delay_days": int(q.delay_days),
                    "synthetic": False, "R": R, "available": True, "status": "available",
                    "note": "the project's own V2 question (cost, delay and reliability from the data)"})
    if not qs and item["kind"] in ("alternatives", "evidence_claim"):
        out.append({**HUMAN_CONFIRM, "R": _confusion(k, HUMAN_CONFIRM["accuracy"]), "available": True,
                    "status": "available"})
    return out


def _evidence_items(state: ProjectState, evidence: Optional[dict], facts_with_alts: set[str]) -> tuple[list, list]:
    """(extra items for unmatched ambiguous claims, {fact_id: claim_id} matches)."""
    if not evidence:
        return [], []
    out, matches = [], []
    acts = {a.id for a in state.activities}
    for c in evidence.get("ambiguous") or []:
        m = re.search(r":v\d+:(\d+)-(\d+):", c.get("claim_id", ""))
        span = (int(m.group(1)), int(m.group(2))) if m else None
        hit = None
        for f in state.facts:
            s = f.source
            if s.doc_id == c.get("doc_id") and span and s.start <= span[0] and span[1] <= s.end:
                hit = f.id
                break
        if hit:
            matches.append({"claim_id": c["claim_id"], "fact_id": hit})
            continue
        subj = str(c.get("subject") or "")
        tracked = subj.split(".")[0] in acts
        rd = [(str((r["value"] or {}).get("date", r["value"])), r["value"], float(r["probability"]), r.get("note", ""))
              for r in c.get("readings") or []]
        out.append({"fact_id": c["claim_id"], "kind": "evidence_claim", "subject": subj, "readings_raw": rd,
                    "tracked": tracked, "quote": c.get("quote"), "doc_id": c.get("doc_id")})
    return out, matches


# --------------------------------------------------------------------------- analysis


def _method_values(fm: FactModel, methods: list[dict], t: int, v_bayes: float) -> None:
    for mm in methods:
        if mm["R"].shape[1] < 2:
            ev, dly, net = 0.0, 0.0, -float(mm["cost_usd"])
        else:
            inst = fm.instant([mm], t)
            ask = fm.ask([mm], t)
            ev = v_bayes - inst
            net = v_bayes - ask["value"]
            dly = ev - float(mm["cost_usd"]) - net
            mm["commit_now"] = fm.J0.ids(ask["A0"])
            mm["reserve"] = fm.J0.ids(ask["R"])
        mm["evsi_usd"], mm["delay_cost_usd"], mm["net_usd"] = _r2(ev), _r2(dly), _r2(net)
        mm["net_per_usd"] = (None if mm["cost_usd"] <= 0 else _r2(net / mm["cost_usd"]))


def _public_method(mm: dict) -> dict:
    out = {k: v for k, v in mm.items() if k != "R"}
    out["answer_matrix"] = np.asarray(mm["R"]).round(6).tolist()
    return out


def _status(item: dict) -> str:
    f_rec = item.get("verified_by") or []
    if item["can_change_decision"]:
        if f_rec:
            return "verified (" + "; ".join(f_rec) + ")"
        best = item.get("best_method")
        if best:
            return f"verify: {best['method']} (net {best['net_usd']:+,.2f} USD)"
        if any(m["level"] != "code" for m in item["methods"]):
            return "can change the decision, but no verification method is worth its cost and delay"
        return "can change the decision; no verification method on record (an outcome not yet knowable)"
    return "skipped: cannot change today's decision"


def analyse(state: ProjectState, milestone: Optional[str] = None, job: Optional[JobProgram] = None,
            evidence: Optional[dict] = None, today: Optional[int] = None,
            latency: int = APPROVAL_LATENCY_DAYS, budget_usd: Optional[float] = None) -> dict:
    """Value of resolving every fact with more than one reading, the verification ladder per fact, and the
    greedy allocation of `budget_usd` (None = every method with positive net value)."""
    res, items, t = _core(state, milestone, job, evidence, today, latency)
    if res.get("status") != "ok":
        return res
    res["allocation"] = _allocate_items(items, budget_usd, t, greedy=True)
    for x in items:
        x.pop("_methods_raw", None)
        x.pop("_fm", None)
    return res


def _core(state: ProjectState, milestone: Optional[str], job: Optional[JobProgram], evidence: Optional[dict],
          today: Optional[int], latency: int) -> tuple[dict, list[dict], int]:
    """analyse() without the allocation; items keep their internal models (_fm, _methods_raw)."""
    m = _milestone(state, job, milestone)
    if m is None:
        return {"status": "needs_human", "needs_human": True, "reason": "project has no milestones"}, [], 0
    dl, probs = chance.delay_loss_from(state, job, m.id)
    if probs or dl is None:
        return {"status": "needs_human", "needs_human": True, "milestone_id": m.id,
                "reason": "no usable delay cost for " + m.id + ("; " + "; ".join(probs) if probs else "")
                          + ": the value of verifying a fact cannot be computed without it"}, [], 0
    unsup = st.unsupported(state, job)
    if unsup:
        return {"status": "needs_human", "needs_human": True, "milestone_id": m.id,
                "reason": "unsupported model: " + "; ".join(unsup)}, [], 0
    t = state.today if today is None else int(today)
    req = m.required_day
    horizon = max(req, t)
    J0 = _joint(state, m, dl, t, req, None, latency, horizon)
    lever_ids = [lv.id for lv in J0.levers]
    v0, a0 = J0.act(t, 0, (), J0.p, 0.0)
    links = _links(state)
    items: list[dict] = []
    problems: list[str] = []

    # latent items: readings are scenario subsets of the shared belief
    for it in _latent_items(state, J0):
        rds = [_Reading(lab, val, float(J0.p @ mask), J0.L @ (J0.p * mask), J0) for lab, val, _, mask in it["readings"]]
        it["model"] = FactModel(J0, rds, t)
        it["linked"] = True
        items.append(it)

    # point facts with alternatives (and evidence claims matched to them)
    ev_items, ev_matches = _evidence_items(state, evidence, {f.id for f in state.facts if f.alternatives})
    matched = {x["fact_id"]: x["claim_id"] for x in ev_matches}
    for f in state.facts:
        if not f.alternatives:
            continue
        rd = _readings_of(state, f)[:MAX_POINT_READINGS]
        it = {"fact_id": f.id, "kind": "alternatives", "subject": f.subject or (f.value if not isinstance(f.value, dict)
                                                                                 else ""),
              "evidence_claim": matched.get(f.id), "notes": [x[3] for x in rd]}
        readings, changed_any, fprobs = [], [], []
        for lab, val, p, note in rd:
            s2, dc, rq, changed, pr = apply_reading(state, f, val, links)
            fprobs += pr
            if not changed:
                readings.append(_Reading(lab, val, p, p * (J0.L @ J0.p), J0, note))
                continue
            changed_any += changed
            dl2 = dl if dc is None else chance.make_delay_loss(dc, f"reading:{f.id}")[0]
            m2 = s2.milestone(m.id)
            J2 = _joint(s2, m2, dl2, t, rq if rq is not None else m2.required_day, lever_ids, latency, horizon)
            readings.append(_Reading(lab, val, p, p * (J2.L @ J2.p), J2, note))
        lam, used = _record_likelihood(state, f, [r.value for r in readings])
        if used:
            post = np.array([r.p for r in readings]) * lam
            post = post / post.sum()
            for r, pn in zip(readings, post):
                r.LW = r.LW * (pn / r.p if r.p > 0 else 0.0)
                r.p = float(pn)
            it["posterior_from_records"] = used
        it["changed"] = sorted(set(changed_any))
        it["linked"] = bool(links.get(f.id)) or (isinstance(f.value, dict) and f.value.get("kind") == "delay_cost")
        if fprobs:
            it["problems"] = fprobs
            problems += fprobs
        it["model"] = FactModel(J0, readings, t)
        items.append(it)

    # unmatched evidence claims: untracked => cannot change a plan; tracked => cannot be valued here (fail closed)
    for it in ev_items:
        rd = it.pop("readings_raw")
        it["linked"] = False
        if it["tracked"]:
            it["problems"] = [f"{it['fact_id']}: claim about network subject {it['subject']} has no fact the model "
                              f"reads; cannot be valued automatically"]
            problems += it["problems"]
        it["model"] = FactModel(J0, [_Reading(lab, val, p, p * (J0.L @ J0.p), J0, note) for lab, val, p, note in rd], t)
        items.append(it)

    out_items = []
    for it in items:
        fm: FactModel = it.pop("model")
        k = fm.k
        evpi = 0.0
        rows = []
        for r in range(k):
            lam = np.zeros(k)
            lam[r] = 1.0
            best, Ab = fm.act(lam, t)
            va0 = fm.value_of(a0, r, t)
            rd = fm.readings[r]
            evpi += va0 - best
            pr = rd.p if rd.p > 0 else 1.0
            rows.append({"label": rd.label, "value": rd.value, "probability": round(rd.p, 6),
                         "plan_if_true": J0.ids(Ab), "loss_if_true_usd": _r2(best / pr),
                         "loss_of_todays_plan_usd": _r2(va0 / pr), "regret_usd": _r2((va0 - best) / pr),
                         **({"note": rd.note} if rd.note else {})})
        v_now = sum(fm.value_of(a0, r, t) for r in range(k))
        v_bayes, a_b = fm.act(np.ones(k), t)
        methods = _methods_for(state, it, k)
        _method_values(fm, methods, t, v_bayes)
        worth = [mm for mm in methods if mm["available"] and (mm["net_usd"] or 0) > EPS_USD]
        worth.sort(key=lambda mm: (-(mm["net_usd"] or 0), mm["cost_usd"]))
        try:
            f = state.fact(it["fact_id"])
            vrec = [f"{r.level} {r.verdict} ({r.by})" for r in f.verification
                    if r.level in ("human", "stakeholder") and r.verdict == "confirmed"]
            mand = f.mandatory_verification
        except StopIteration:
            vrec, mand = [], False
        reason = None
        if it.get("problems"):
            reason = "; ".join(it["problems"])
        elif not it["linked"] and it["kind"] in ("alternatives", "evidence_claim"):
            reason = ("no activity, lever, milestone or delay cost cites this fact: no reading can change a plan"
                      if it["kind"] == "alternatives" else
                      f"subject {it['subject']} is not in the schedule network: no reading can change a plan")
        elif evpi <= EPS_USD:
            reason = "today's plan is already the best plan under every reading"
        item = {
            "fact_id": it["fact_id"], "kind": it["kind"], "subject": it.get("subject"),
            "source": _source(state, it["fact_id"]) if it["kind"] != "evidence_claim" else None,
            "quote": it.get("quote"), "evidence_claim": it.get("evidence_claim"),
            "readings": rows, "evpi_usd": _r2(evpi), "evpi_bayes_usd": _r2(v_bayes - sum(fm.act(np.eye(k)[r], t)[0]
                                                                                   for r in range(k))),
            "mixture_gain_usd": _r2(v_now - v_bayes), "plan_under_mixture": J0.ids(a_b),
            "can_change_decision": bool(evpi > EPS_USD) and not it.get("problems"),
            "needs_human": bool(it.get("problems")), "linked": it["linked"], "changed_by_readings": it.get("changed"),
            "reason": reason, "methods": [_public_method(mm) for mm in methods],
            "best_method": _public_method(worth[0]) if worth else None,
            "verified_by": vrec, "mandatory": mand,
            **({"posterior_from_records": it["posterior_from_records"]} if it.get("posterior_from_records") else {}),
        }
        item["status"] = "needs human: " + reason if item["needs_human"] else _status(item)
        item["_methods_raw"] = methods
        item["_fm"] = fm
        out_items.append(item)

    # facts with a single reading on record
    valued = {x["fact_id"] for x in out_items}
    single = []
    for f in state.facts:
        if f.id in valued:
            continue
        ver = [f"{r.level} {r.verdict}" for r in f.verification if r.verdict == "confirmed"]
        single.append({"fact_id": f.id, "evpi_usd": 0.0, "verified": bool(ver), "verified_by": ver,
                       "mandatory": f.mandatory_verification,
                       "reason": "single reading on record: EVPI $0 under the model (not proof it is right)"})

    out_items.sort(key=lambda x: (-(x["evpi_usd"] or 0), x["fact_id"]))
    critical = [x["fact_id"] for x in out_items if x["can_change_decision"]]
    skipped_amb = [x["fact_id"] for x in out_items if not x["can_change_decision"] and not x["needs_human"]]
    skipped_single = [x["fact_id"] for x in single if not x["verified"]]
    res = {
        "status": "ok", "label": "modeled", "needs_human": bool(problems),
        "reason": "; ".join(problems) if problems else None,
        "milestone_id": m.id, "required_day": req, "today": t, "approval_latency_days": latency,
        "delay_loss": dl.describe(),
        "belief": {"method": J0.method, "scenarios": int(J0.draws.n), "exact": bool(J0.draws.exact)},
        "levers_considered": lever_ids,
        "todays_plan": {"lever_ids": J0.ids(a0), "expected_loss_usd": _r2(v0),
                        "note": "the lever set the ask analyzer would buy now ('act now')"},
        "threshold_usd": EPS_USD,
        "items": out_items, "critical": critical,
        "skipped": skipped_amb + skipped_single, "skipped_ambiguous": skipped_amb,
        "single_reading": single,
        "counts": {"critical": len(critical), "skipped": len(skipped_amb) + len(skipped_single),
                   "skipped_ambiguous": len(skipped_amb), "skipped_single_reading": len(skipped_single),
                   "valued": len(out_items), "needs_human": sum(1 for x in out_items if x["needs_human"]),
                   "facts": len(state.facts)},
        "allocation": None,
        "mandatory": mandatory_summary(state),
        "assumptions": list(ASSUMPTIONS) + [f"Belief: {J0.method} over {J0.draws.n} scenarios."],
    }
    return res, out_items, t


def demo_properties(result: dict) -> dict:
    """Facts behind DEMO_SPEC property 11 (decision-critical verification), read from analyse() output."""
    items = {x["fact_id"]: x for x in result.get("items") or []}
    attic = items.get("F-BUSWAY-ATTIC-SHIP") or {}
    return {"11": {"critical": result.get("critical"), "critical_count": (result.get("counts") or {}).get("critical"),
                   "skipped_count": (result.get("counts") or {}).get("skipped"),
                   "evpi": {k: v["evpi_usd"] for k, v in items.items()},
                   "attic_0304_evpi_usd": attic.get("evpi_usd"), "attic_0304_status": attic.get("status")}}


# --------------------------------------------------------------------------- allocation (C8 hook)


def _net_of(item: dict, chosen: tuple, t: int, cache: dict) -> float:
    """net value of using the methods `chosen` (indices into item's methods) together on this fact."""
    if not chosen:
        return 0.0
    key = (item["fact_id"], chosen)
    if key not in cache:
        fm: FactModel = item["_fm"]
        ms = [item["_methods_raw"][i] for i in chosen]
        if all(np.asarray(mm["R"]).shape[1] < 2 for mm in ms):
            cache[key] = -sum(mm["cost_usd"] for mm in ms)
        else:
            k = fm.k
            v_bayes = fm.act(np.ones(k), t)[0]
            cache[key] = v_bayes - fm.ask(ms, t)["value"]
    return cache[key]


def _pairs(items: list[dict]) -> list[tuple[int, int]]:
    return [(i, j) for i, it in enumerate(items) for j, mm in enumerate(it["_methods_raw"])
            if mm["available"] and mm["level"] != "code"]


def _alloc_result(items, chosen: dict, spent: float, steps: list, budget, method: str, cache, t) -> dict:
    plan = []
    total = 0.0
    for i, js in sorted(chosen.items()):
        if not js:
            continue
        v = _net_of(items[i], tuple(sorted(js)), t, cache)
        total += v
        plan.append({"fact_id": items[i]["fact_id"], "methods": [items[i]["_methods_raw"][j]["method"] for j in sorted(js)],
                     "cost_usd": _r2(sum(items[i]["_methods_raw"][j]["cost_usd"] for j in js)), "net_usd": _r2(v)})
    return {"method": method, "budget_usd": budget, "spent_usd": _r2(spent), "net_value_usd": _r2(total),
            "plan": plan, "steps": steps,
            "note": "net value = expected loss with today's belief - expected loss after the answers (incl. their "
                    "cost and delay); facts valued one at a time"}


def _allocate_items(items: list[dict], budget: Optional[float], t: int, greedy: bool = True) -> dict:
    cache: dict = {}
    pairs = _pairs(items)
    if greedy:
        chosen: dict[int, set] = {}
        spent, steps = 0.0, []
        while True:
            best = None
            for i, j in pairs:
                if j in chosen.get(i, set()):
                    continue
                c = items[i]["_methods_raw"][j]["cost_usd"]
                if budget is not None and spent + c > budget + 1e-9:
                    continue
                cur = tuple(sorted(chosen.get(i, set())))
                gain = _net_of(items[i], tuple(sorted(set(cur) | {j})), t, cache) - _net_of(items[i], cur, t, cache)
                if gain <= EPS_USD:
                    continue
                ratio = math.inf if c <= 0 else gain / c
                key = (ratio, gain, -c)
                if best is None or key > best[0]:
                    best = (key, i, j, gain, c)
            if best is None:
                break
            _, i, j, gain, c = best
            chosen.setdefault(i, set()).add(j)
            spent += c
            steps.append({"fact_id": items[i]["fact_id"], "method": items[i]["_methods_raw"][j]["method"],
                          "cost_usd": _r2(c), "marginal_net_usd": _r2(gain),
                          "net_per_usd": None if c <= 0 else _r2(gain / c)})
        return _alloc_result(items, chosen, spent, steps, budget, "greedy by marginal net value per dollar",
                             cache, t)
    if len(pairs) > MAX_BRUTE_PAIRS:
        return {"method": "brute force", "needs_human": True,
                "reason": f"{len(pairs)} (fact, method) pairs: brute force is capped at {MAX_BRUTE_PAIRS}"}
    best = (0.0, {}, 0.0)
    for k in range(1, len(pairs) + 1):
        for combo in combinations(pairs, k):
            c = sum(items[i]["_methods_raw"][j]["cost_usd"] for i, j in combo)
            if budget is not None and c > budget + 1e-9:
                continue
            ch: dict[int, set] = {}
            for i, j in combo:
                ch.setdefault(i, set()).add(j)
            v = sum(_net_of(items[i], tuple(sorted(js)), t, cache) for i, js in ch.items())
            if v > best[0] + 1e-9 or (abs(v - best[0]) <= 1e-9 and best[1] and c < best[2] - 1e-9):
                best = (v, ch, c)
    return _alloc_result(items, best[1], best[2], [], budget, "brute force over every subset of (fact, method)",
                         cache, t)


def _prepared(state: ProjectState, milestone=None, job=None, evidence=None, today=None,
              latency: int = APPROVAL_LATENCY_DAYS) -> tuple[list[dict], int]:
    res, items, t = _core(state, milestone, job, evidence, today, latency)
    if res.get("status") != "ok":
        raise ValueError(res.get("reason") or "verify analysis unavailable")
    return items, t


def allocate(state: ProjectState, budget_usd: Optional[float], **kw) -> dict:
    """C8 hook: spend `budget_usd` on verification greedily by marginal net value per dollar (adaptive: values are
    recomputed given the methods already chosen). Returns {"method", "budget_usd", "spent_usd", "net_value_usd",
    "plan": [{fact_id, methods, cost_usd, net_usd}], "steps": [...]}."""
    items, t = _prepared(state, **kw)
    out = _allocate_items(items, budget_usd, t, greedy=True)
    out["pairs_considered"] = len(_pairs(items))
    return out


def allocate_bruteforce(state: ProjectState, budget_usd: Optional[float], **kw) -> dict:
    """Reference for small instances: the subset of (fact, method) pairs with the highest total net value within
    the budget, under the same per-fact value model as allocate()."""
    items, t = _prepared(state, **kw)
    out = _allocate_items(items, budget_usd, t, greedy=False)
    out["pairs_considered"] = len(_pairs(items))
    return out


# --------------------------------------------------------------------------- F2 mandatory floor


def _plan_fact_ids(state: ProjectState, action) -> tuple[list[tuple[str, str]], list[str]]:
    """(fact id, why) pairs an action depends on; problems for references that do not exist."""
    def get(k):
        return action.get(k) if isinstance(action, dict) else getattr(action, k, None)

    lever_ids, subs, facts, acts, probs = [], [], [], [], []
    is_plan = False  # a plan decision (levers to buy, possibly none) vs a narrow action (a chase, named facts)
    if isinstance(action, (list, tuple, set)):
        lever_ids, is_plan = list(action), True
    elif isinstance(action, str):
        lever_ids, is_plan = [action], True
    elif action is not None:
        lever_ids = list(get("lever_ids") or get("levers") or get("lever_ids_now") or [])
        is_plan = any(get(k) is not None for k in ("lever_ids", "levers", "lever_ids_now"))
        for k in ("submittal_id", "submittal"):
            if get(k):
                subs.append(get(k))
        subs += list(get("submittal_ids") or [])
        facts += list(get("fact_ids") or [])
        acts += list(get("activity_ids") or [])
    deps: list[tuple[str, str]] = []
    for lid in lever_ids:
        try:
            lv = state.lever(lid)
        except StopIteration:
            probs.append(f"unknown lever {lid}")
            continue
        deps += [(f, f"lever {lid}") for f in lv.fact_ids]
        acts.append(lv.target)
        acts += [a for a, _ in (lv.effects or [])]
    for sid in subs:
        s = next((x for x in state.submittals if x.id == sid), None)
        if s is None:
            probs.append(f"unknown submittal {sid}")
            continue
        deps += [(f, f"submittal {sid}") for f in s.fact_ids]
        acts.append(s.gates_activity)
    for aid in dict.fromkeys(acts):
        try:
            deps += [(f, f"activity {aid}") for f in state.activity(aid).fact_ids]
        except StopIteration:
            probs.append(f"unknown activity {aid}")
    if is_plan and not subs:
        # A plan decision (including "buy nothing / accept the schedule") rests on the whole milestone network:
        # every activity and precedence on a path into a milestone, the milestone dates and the delay cost.
        # (C8 dev finding: with an empty plan, or a mandatory status on a non-target critical activity, the
        # floor used to require nothing.) Max lags tie successors back, so the walk follows min-lag edges
        # backwards and max-lag edges both ways: a superset of the network, never a subset.
        preds: dict[str, set[str]] = {}
        for p in state.precedences:
            preds.setdefault(p.after, set()).add(p.before)
            if p.max_lag_days is not None:
                preds.setdefault(p.before, set()).add(p.after)
        net: list[str] = []
        stack = [m.activity for m in state.milestones]
        while stack:
            a = stack.pop()
            if a in net:
                continue
            net.append(a)
            stack += sorted(preds.get(a, ()))
        label = "plan" if lever_ids else "decision to buy nothing (accept the schedule)"
        net_set = set(net)
        for aid in net:
            act = next((x for x in state.activities if x.id == aid), None)
            if act is not None:
                deps += [(f, f"activity {aid} on the milestone network ({label})") for f in act.fact_ids]
        for p in state.precedences:
            if p.before in net_set and p.after in net_set:
                deps += [(f, f"precedence {p.before}->{p.after} ({label})") for f in p.fact_ids]
        for m in state.milestones:
            deps += [(f, f"milestone {m.id}") for f in m.fact_ids]
        for f in state.facts:
            if isinstance(f.value, dict) and f.value.get("kind") in ("delay_cost", "reliability_target"):
                deps.append((f.id, f"{f.value['kind']} of the plan"))
    deps += [(f, "named by the action") for f in facts]
    seen, out = set(), []
    for f, why in deps:
        if f not in seen:
            seen.add(f)
            out.append((f, why))
    return out, probs


def required_verifications(state: ProjectState, action_or_plan) -> list[dict]:
    """F2: before a consequential action or plan decision (an empty plan = "buy nothing" is a decision too), every
    mandatory_verification fact it depends on (for a plan: the whole milestone network) needs a passing code
    check AND a human (or stakeholder) confirmation, whatever its EVPI. Returns one entry per fact still missing
    something: {"fact_id", "depends_via", "missing": ["code"|"human"], "have": [...], "blocking": True, "reason"}.
    The code check (exact quote) is free, so it is run here. Unknown references are returned as blocking entries
    (fail closed). An empty list means the floor is met."""
    from cpath.project import quote_ok

    deps, probs = _plan_fact_ids(state, action_or_plan)
    out = [{"fact_id": None, "depends_via": p, "missing": ["human"], "have": [], "blocking": True,
            "reason": f"cannot resolve what the action depends on: {p}"} for p in probs]
    known = {f.id: f for f in state.facts}
    for fid, why in deps:
        f = known.get(fid)
        if f is None or not f.mandatory_verification:
            continue
        have, missing = [], []
        recs = sorted(f.verification, key=lambda r: r.day)
        code_recs = [r for r in recs if r.level == "code"]
        code_ok = quote_ok(state, f.source) and not (code_recs and code_recs[-1].verdict == "refuted")
        (have if code_ok else missing).append("code")
        hum = [r for r in recs if r.level in ("human", "stakeholder")]
        if hum and hum[-1].verdict == "confirmed":
            have.append(f"human ({hum[-1].by}, day {hum[-1].day})")
        else:
            missing.append("human")
        if missing:
            last = hum[-1].verdict if hum else None
            out.append({"fact_id": fid, "depends_via": why, "missing": missing, "have": have, "blocking": True,
                        "reason": ("latest human check " + last if last in ("refuted", "unclear") else
                                   "mandatory fact without " + " and ".join(missing) + " confirmation")})
    return out


MANDATORY_RULES = [
    ("submittal status", lambda v: isinstance(v, dict) and "submittal" in v and "status" in v),
    ("contract date", lambda v: isinstance(v, dict) and "required_day" in v),
    ("liquidated damages", lambda v: isinstance(v, dict) and v.get("kind") == "delay_cost"),
    ("spec compliance", lambda v: isinstance(v, dict) and v.get("kind") in ("spec", "spec_compliance")),
]


def mandatory_summary(state: ProjectState) -> dict:
    """Facts flagged mandatory_verification (enforced) and facts that MATCH a mandatory category but are not
    flagged in the data (reported only, never enforced: the flag is the data's decision)."""
    flagged = [f.id for f in state.facts if f.mandatory_verification]
    suggested = []
    for f in state.facts:
        if f.mandatory_verification:
            continue
        for name, rule in MANDATORY_RULES:
            if rule(f.value):
                suggested.append({"fact_id": f.id, "category": name})
                break
    return {"flagged": flagged, "suggested_not_flagged": suggested,
            "rule": "mandatory facts need a code check and a human confirmation before any consequential action "
                    "that depends on them, whatever their EVPI"}
