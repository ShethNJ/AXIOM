"""V2: decision-aware information acquisition (KICKOFF_v5 section 5).

PRODUCTION = the JOINT ENGINE at the bottom of this file (`rank_questions`):
    Q_act(b,t)          = min_A [ c_A(t+lat) + E_b[L | A] ]
    Q_ask(b,t,q,A0,R)   = C(q) + c_A0(t+lat) + c_R
                          + E_y[ min_{A ⊇ A0, A ∈ avail(t+τ_q+lat, R)} ( c_{A∖A0}(t+τ_q+lat) + E_{b|y}[L | A] ) ]
    Q_wait(b,t)         = E_events[ Q_act(b', t_event) ]  (explicit scheduled update events only, finite horizon)
    net value of q      = Q_act − min_{A0,R} Q_ask(·,q,A0,R)            ("net EVSI"; > 0 ⇒ worth asking)
The belief b is the joint distribution over every uncertain duration and factor (cpath.engine.stochastic:
exact enumeration when small, else CRN Monte Carlo); a posterior is the prior reweighted by P(y | scenario).
lat = approval latency (the ask analyzer uses 1 day; engine default 0 = INTERFACES timing). Two-step lookahead (pairs together and ask -> see -> ask again) is
reported for <= 3 questions; the recommended decision is one-step.

REFERENCE PATH (wave 1, `rank_questions_one_latent`): one latent at a time through cpath.engine.stn, kept to
cross-check the joint engine when a single activity is uncertain (tests/test_voi.py).

Loss L = delay_cost_usd_per_day * max(0, finish_day - required_day). Lever prices/validity/reservations/excludes
follow INTERFACES.md "Levers over time". Reuses cpath.engine.stn and cpath.engine.stochastic unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations, product
from typing import Iterable, Optional

import numpy as np

from cpath.engine import stn, stochastic
from cpath.schemas import ContactPolicy, Lever, ProjectState, Question

MAX_LEVERS = 8          # relevant levers enumerated exactly (2^8 subsets); more are truncated (stated in assumptions)
MAX_SCENARIOS = 4096    # joint outcome enumeration cap
EPS = 1e-6

ASSUMPTIONS = [
    "One latent at a time: each question's latent is one activity's duration outcome, enumerated exactly; "
    "every other activity is held at its nominal duration.",
    "One-step lookahead: after the answer arrives the best lever set is bought; no further questions are "
    "considered (two-step pairs are reported separately for <= 3 questions).",
    "A lever's effect does not depend on the day it is bought, only its price and availability do.",
    "Waiting is only valued for explicit scheduled update events inside the finite horizon; never indefinitely.",
    "Loss = delay cost per day x days late at the milestone; spend and loss are in the same US dollars.",
]


# --------------------------------------------------------------------------- levers over time


def price(lv: Lever, day: int) -> float:
    """Cost of the last cost_schedule entry with from_day <= day, else cost_usd."""
    c = lv.cost_usd
    for from_day, cost in sorted(lv.cost_schedule or []):
        if from_day <= day:
            c = cost
    return float(c)


def buyable(lv: Lever, day: int) -> bool:
    return lv.valid_until_day is None or day <= lv.valid_until_day


def relevant_levers(state: ProjectState, activity_id: str) -> list[Lever]:
    """Levers acting (target or v2 `effects`) on the milestone activity or one of its predecessors, plus the
    prerequisites of those levers (others cannot move the milestone)."""
    preds: dict[str, list[str]] = {}
    for p in state.precedences:
        preds.setdefault(p.after, []).append(p.before)
    seen, stack = {activity_id}, [activity_id]
    while stack:
        for b in preds.get(stack.pop(), []):
            if b not in seen:
                seen.add(b)
                stack.append(b)
    keep = {lv.id for lv in state.levers if any(t in seen for t, _ in stochastic.lever_targets(lv))}
    by_id = {lv.id: lv for lv in state.levers}
    stack = list(keep)
    while stack:
        for pr in getattr(by_id[stack.pop()], "prerequisites", None) or []:
            if pr in by_id and pr not in keep:
                keep.add(pr)
                stack.append(pr)
    return [lv for lv in state.levers if lv.id in keep]


# --------------------------------------------------------------------------- core context


@dataclass
class Ctx:
    state: ProjectState
    milestone_id: str
    activity: str
    required_day: int
    usd_per_day: float
    today: int
    levers: list[Lever]
    max_usd: Optional[float] = None
    truncated: list[str] = field(default_factory=list)
    _loss_cache: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        n = len(self.levers)
        self.nA = 1 << n
        ids = [lv.id for lv in self.levers]
        idx = {lid: i for i, lid in enumerate(ids)}
        excl = [0] * n
        for i, lv in enumerate(self.levers):
            for x in lv.excludes:
                if x in idx:
                    excl[i] |= 1 << idx[x]
                    excl[idx[x]] |= 1 << i
        self.compat = np.array([all(not (A >> i & 1) or not (A & excl[i]) for i in range(n))
                                for A in range(self.nA)], dtype=bool)
        self.bits = np.arange(self.nA)

    # lever-set helpers ---------------------------------------------------
    def ids(self, A: int) -> list[str]:
        return [lv.id for i, lv in enumerate(self.levers) if A >> i & 1]

    def cost_vec(self, day: int) -> np.ndarray:
        p = [price(lv, day) for lv in self.levers]
        return np.array([sum(p[i] for i in range(len(p)) if A >> i & 1) for A in range(self.nA)], dtype=float)

    def avail_bits(self, day: int) -> int:
        return sum(1 << i for i, lv in enumerate(self.levers) if buyable(lv, day))

    def finish(self, overrides: tuple, A: int) -> int:
        key = (overrides, A)
        if key not in self._loss_cache:
            s = self.state.model_copy(deep=True)
            acts = {a.id: a for a in s.activities}
            for aid, d in overrides:
                acts[aid].duration.nominal_days = int(d)
            s = stn.apply_levers(s, self.ids(A))
            self._loss_cache[key] = stn.earliest_finish(s, self.activity)
        return self._loss_cache[key]

    def loss(self, fin: int) -> float:
        return self.usd_per_day * max(0, fin - self.required_day)


@dataclass
class Belief:
    """Joint enumeration over the outcomes of `latents` (others nominal)."""
    latents: list[str]
    scen: list[tuple]          # per scenario: tuple of outcome indices, one per latent
    overrides: list[tuple]     # per scenario: ((activity, days), ...)
    p: np.ndarray              # prior probability per scenario


def make_belief(state: ProjectState, latents: Iterable[str]) -> Belief:
    latents = list(dict.fromkeys(latents))
    outs, probs = [], []
    for a in latents:
        d = state.activity(a).duration
        if d.outcomes:
            pr = d.probs if d.probs else [1.0 / len(d.outcomes)] * len(d.outcomes)
            outs.append(list(d.outcomes))
            probs.append(list(pr))
        else:
            outs.append([d.nominal_days])
            probs.append([1.0])
    scen, ov, p = [], [], []
    for combo in product(*[range(len(o)) for o in outs]):
        scen.append(combo)
        ov.append(tuple((a, outs[k][i]) for k, (a, i) in enumerate(zip(latents, combo))))
        p.append(float(np.prod([probs[k][i] for k, i in enumerate(combo)])))
    if len(scen) > MAX_SCENARIOS:
        raise ValueError(f"{len(scen)} joint scenarios exceed the exact-enumeration cap {MAX_SCENARIOS}")
    return Belief(latents, scen, ov, np.array(p, dtype=float))


def loss_matrix(ctx: Ctx, b: Belief) -> tuple[np.ndarray, np.ndarray]:
    """(L[A, s], finish[A, s]) for every lever subset A (incompatible ones too; masked later)."""
    fin = np.array([[ctx.finish(b.overrides[s], A) for s in range(len(b.scen))] for A in range(ctx.nA)], dtype=float)
    L = ctx.usd_per_day * np.maximum(0.0, fin - ctx.required_day)
    return L, fin


def reliability(q: Question, n_out: int) -> np.ndarray:
    if q.reliability is None:
        return np.eye(n_out)
    r = np.array(q.reliability, dtype=float)
    if r.shape[0] != n_out or np.any(np.abs(r.sum(axis=1) - 1.0) > 1e-6) or np.any(r < 0):
        raise ValueError(f"question {q.id}: reliability must be {n_out} rows of probabilities summing to 1")
    return r


def answer_likelihoods(state: ProjectState, b: Belief, qs: list[Question]) -> tuple[list[tuple], np.ndarray]:
    """Joint answers y (tuple of answer index per question) and lik[y, s] = P(y | scenario s)."""
    mats = []
    for q in qs:
        k = b.latents.index(q.latent)
        n_out = len(state.activity(q.latent).duration.outcomes or [0])
        mats.append((k, reliability(q, n_out)))
    ys = list(product(*[range(m.shape[1]) for _, m in mats]))
    lik = np.array([[float(np.prod([m[sc[k], y[j]] for j, (k, m) in enumerate(mats)])) for sc in b.scen]
                    for y in ys], dtype=float)
    return ys, lik


def answer_label(state: ProjectState, qs: list[Question], y: tuple) -> str:
    parts = []
    for q, j in zip(qs, y):
        outs = state.activity(q.latent).duration.outcomes or [state.activity(q.latent).duration.nominal_days]
        parts.append(f"{q.latent} {outs[j]} d")
    return "answer says " + ", ".join(parts)


# --------------------------------------------------------------------------- Q values


def q_act(ctx: Ctx, L: np.ndarray, p: np.ndarray, day: int) -> tuple[float, int]:
    cost = ctx.cost_vec(day)
    av = ctx.avail_bits(day)
    mask = ctx.compat & ((ctx.bits & ~av) == 0)
    if ctx.max_usd is not None:
        mask &= cost <= ctx.max_usd + EPS
    tot = np.where(mask, cost + L @ p, np.inf)
    A = int(np.argmin(tot))
    return float(tot[A]), A


def q_ask_all(ctx: Ctx, L: np.ndarray, p: np.ndarray, lik: np.ndarray, t: int, t_arr: int, q_cost: float,
              allow_commit: bool = True, allow_reserve: bool = True) -> list[dict]:
    """Q_ask for every (A0, R) combination. Returns rows {A0, R, value, res_cost, policy[y] -> A}."""
    n = len(ctx.levers)
    cost_t, cost_tp = ctx.cost_vec(t), ctx.cost_vec(t_arr)
    av_t, av_tp = ctx.avail_bits(t), ctx.avail_bits(t_arr)
    W = lik * p[None, :]                       # W[y, s] = P(s) P(y|s)
    Py = W.sum(axis=1)
    LW = W @ L.T                                # LW[y, A] = P(y) E_{b|y}[L | A]
    reservable = 0
    if allow_reserve:
        for i, lv in enumerate(ctx.levers):
            if (lv.reservation is not None and buyable(lv, t) and not buyable(lv, t_arr)
                    and t_arr <= t + lv.reservation.hold_days):
                reservable |= 1 << i
    rows = []
    a0_range = [A for A in range(ctx.nA) if ctx.compat[A] and not (A & ~av_t)] if allow_commit else [0]
    for A0 in a0_range:
        rbits = reservable & ~A0
        r_list = [R for R in range(ctx.nA) if not (R & ~rbits)]
        for R in r_list:
            res_cost = sum(ctx.levers[i].reservation.cost_usd for i in range(n) if R >> i & 1)
            base = q_cost + cost_t[A0] + res_cost
            allowed = A0 | av_tp | R
            rest = cost_tp - cost_tp[A0]
            mask = ctx.compat & ((ctx.bits & A0) == A0) & ((ctx.bits & ~allowed) == 0)
            if ctx.max_usd is not None:
                mask &= base + rest <= ctx.max_usd + EPS
            if not mask.any():
                continue
            val, policy = base, []
            for y in range(len(Py)):
                tot = np.where(mask, Py[y] * rest + LW[y], np.inf)
                A = int(np.argmin(tot))
                val += float(tot[A])
                policy.append(A)
            rows.append({"A0": A0, "R": R, "value": val, "res_cost": res_cost, "policy": policy, "Py": Py})
    return rows


def _r2(x: Optional[float]) -> Optional[float]:
    return None if x is None else round(float(x) + 0.0, 2)


# --------------------------------------------------------------------------- per-question evaluation


def evaluate_questions(ctx: Ctx, qs: list[Question]) -> dict:
    """Value of asking the questions `qs` together (answers all arrive at t + max delay)."""
    state, t = ctx.state, ctx.today
    b = make_belief(state, [q.latent for q in qs])
    L, fin = loss_matrix(ctx, b)
    ys, lik = answer_likelihoods(state, b, qs)
    act_v, act_A = q_act(ctx, L, b.p, t)
    nothing = float(L[0] @ b.p)
    q_cost = sum(q.cost_usd for q in qs)
    t_arr = t + max(q.delay_days for q in qs)
    rows = q_ask_all(ctx, L, b.p, lik, t, t_arr, q_cost)
    alone = next((r for r in rows if r["A0"] == 0 and r["R"] == 0), None)
    best = min(rows, key=lambda r: (round(r["value"], 6), bin(r["R"]).count("1"),
                                    bin(r["A0"]).count("1"))) if rows else None
    no_r = [r for r in rows if r["R"] == 0]
    best_no_r = min(no_r, key=lambda r: r["value"]) if no_r else None
    # value if the answer were free and instant (used for the no_flip test)
    inst = q_ask_all(ctx, L, b.p, lik, t, t, 0.0, allow_commit=False, allow_reserve=False)
    value_instant = act_v - inst[0]["value"] if inst else 0.0
    gross = act_v - (best["value"] - q_cost) if best else 0.0
    net = act_v - best["value"] if best else -q_cost
    per_res = {}
    for i, lv in enumerate(ctx.levers):
        with_r = [r for r in rows if r["R"] >> i & 1]
        if with_r and best_no_r is not None:
            per_res[lv.id] = best_no_r["value"] - min(r["value"] for r in with_r)
    policy = []
    if best is not None:
        for y, A, py in zip(ys, best["policy"], best["Py"]):
            if py > EPS:
                policy.append({"answer": answer_label(state, qs, y), "p_answer": round(float(py), 6),
                               "then_buy": [x for x in ctx.ids(A) if x not in ctx.ids(best["A0"])]})
    slack = [ctx.required_day - int(f) for f in fin[0]]
    return {
        "latents": b.latents, "answer_day": t_arr, "q_cost": q_cost,
        "Q_act": act_v, "act_A": act_A, "nothing": nothing, "best": best, "alone": alone, "best_no_r": best_no_r,
        "value_instant": value_instant, "gross": gross, "net": net, "reservation_value": per_res, "policy": policy,
        "min_slack_days": min(slack), "finish_no_levers": sorted(set(int(f) for f in fin[0])),
    }


def _reason(ctx: Ctx, q: Question, ev: dict) -> tuple[str, float, str]:
    if ev["value_instant"] <= EPS:
        if ev["min_slack_days"] >= 0:
            return ("no_flip", float(ev["min_slack_days"]),
                    f"Every answer leaves {q.latent} with at least {ev['min_slack_days']} days of slack before "
                    f"{ctx.milestone_id}, so no answer changes the best lever set (value even if free and instant: $0).")
        return ("no_flip", 0.0, "No answer changes the best lever set (value even if free and instant: $0).")
    if ev["gross"] <= EPS:
        exp = [lv for lv in ctx.levers if lv.valid_until_day is not None and lv.valid_until_day < ev["answer_day"]]
        last = max((lv.valid_until_day for lv in exp), default=None)
        return ("too_late", float(ev["answer_day"]),
                f"The answer arrives on day {ev['answer_day']}, after the levers it could change expire"
                + (f" (last on day {last})" if last is not None else "")
                + "; no reservation is worth buying.")
    return ("costs_more", float(q.cost_usd),
            f"Asking costs ${q.cost_usd:,.0f} but can save at most ${ev['gross']:,.0f}.")


# --------------------------------------------------------------------------- scheduled updates (wait)


def scheduled_updates(state: ProjectState) -> list[dict]:
    """Facts with value {"kind": "scheduled_update", "day": int, "latent": activity_id, "reliability": ...}."""
    out = []
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "scheduled_update":
            out.append({"day": int(v["day"]), "latent": v["latent"], "reliability": v.get("reliability"),
                        "name": v.get("name", f.id), "fact_id": f.id})
    return out


def q_wait(ctx: Ctx, events: list[dict], horizon: int) -> dict:
    """Q_wait = E_y[Q_act(b|y, day)] for the earliest scheduled event in (today, horizon]; None if none."""
    inside = sorted([e for e in events if ctx.today < e["day"] <= horizon], key=lambda e: e["day"])
    ignored = [e for e in events if e not in inside]
    best = None
    for e in inside:
        pseudo = Question(id=f"event:{e['name']}", latent=e["latent"], cost_usd=0.0,
                          delay_days=e["day"] - ctx.today, owner_role="scheduled", reliability=e.get("reliability"))
        b = make_belief(ctx.state, [e["latent"]])
        L, _ = loss_matrix(ctx, b)
        _, lik = answer_likelihoods(ctx.state, b, [pseudo])
        act_v, _ = q_act(ctx, L, b.p, ctx.today)
        rows = q_ask_all(ctx, L, b.p, lik, ctx.today, e["day"], 0.0, allow_commit=False, allow_reserve=False)
        if not rows:
            continue
        val = rows[0]["value"]
        cand = {"value": _r2(val), "event": e["name"], "day": e["day"], "latent": e["latent"],
                "Q_act": _r2(act_v), "net_value": _r2(act_v - val), "fact_id": e.get("fact_id")}
        if best is None or cand["net_value"] > best["net_value"]:
            best = cand
    return {"best": best, "horizon_day": horizon, "events_considered": len(inside),
            "events_ignored_outside_horizon": [e["name"] for e in ignored]}


# --------------------------------------------------------------------------- reference path (wave 1)


def rank_questions_one_latent(state: ProjectState, milestone: str, delay_cost_usd_per_day: float,
                   today: Optional[int] = None, required_day: Optional[int] = None, max_usd: Optional[float] = None,
                   events: Optional[list[dict]] = None, horizon: Optional[int] = None,
                   two_step: bool = True) -> dict:
    """REFERENCE PATH (wave 1): one latent at a time via cpath.engine.stn, no approval latency or horizon.
    Kept to cross-check the joint engine when only one activity is uncertain (tests/test_voi.py)."""
    m = state.milestone(milestone)
    t = state.today if today is None else today
    req = m.required_day if required_day is None else required_day
    rel = relevant_levers(state, m.activity)
    truncated = []
    if len(rel) > MAX_LEVERS:
        rel = sorted(rel, key=lambda lv: (price(lv, t), lv.id))[:MAX_LEVERS]
        truncated = [lv.id for lv in relevant_levers(state, m.activity) if lv not in rel]
    ctx = Ctx(state, m.id, m.activity, req, float(delay_cost_usd_per_day), t, rel, max_usd, truncated)
    assumptions = list(ASSUMPTIONS)
    if truncated:
        assumptions.append(f"Only the {MAX_LEVERS} cheapest relevant levers were enumerated; ignored: {truncated}.")
    if max_usd is not None:
        assumptions.append(f"Every branch respects the ${max_usd:,.0f} budget (question + reservations + levers).")

    asks, dont_chase, evals = [], [], {}
    usable = []
    for q in state.questions:
        try:
            ev = evaluate_questions(ctx, [q])
        except (ValueError, StopIteration) as e:
            dont_chase.append({"question_id": q.id, "reason": "unsupported", "number": None, "detail": str(e)})
            continue
        evals[q.id] = ev
        usable.append(q)
        best = ev["best"]
        row = {
            "question_id": q.id, "latent": q.latent, "owner_role": q.owner_role, "cost_usd": q.cost_usd,
            "delay_days": q.delay_days, "answer_day": ev["answer_day"],
            "reliability": "perfect" if q.reliability is None else "imperfect",
            "Q_act": _r2(ev["Q_act"]), "nothing": _r2(ev["nothing"]),
            "Q_ask": _r2(best["value"]) if best else None,
            "ask_alone": _r2(ev["alone"]["value"]) if ev["alone"] else None,
            "best_ask_without_reservation": _r2(ev["best_no_r"]["value"]) if ev["best_no_r"] else None,
            "net_value": _r2(ev["net"]), "gross_value": _r2(ev["gross"]), "value_if_free_and_instant": _r2(ev["value_instant"]),
            "commit_now": ctx.ids(best["A0"]) if best else [], "reserve": ctx.ids(best["R"]) if best else [],
            "reservation_cost_usd": _r2(best["res_cost"]) if best else 0.0,
            "then": ev["policy"],
        }
        asks.append(row)
        if ev["net"] <= EPS:
            code, number, detail = _reason(ctx, q, ev)
            dont_chase.append({"question_id": q.id, "reason": code, "number": number, "detail": detail})
            row["dont_chase"] = code
    asks.sort(key=lambda r: (-(r["net_value"] or 0), r["question_id"]))
    for i, r in enumerate(asks, 1):
        r["rank"] = i

    # act: under the belief of the top-ranked question's latent (one latent at a time); nominal if no question
    top = asks[0] if asks else None
    if top is not None:
        ev = evals[top["question_id"]]
        act = {"value": _r2(ev["Q_act"]), "lever_ids": ctx.ids(ev["act_A"]), "nothing": _r2(ev["nothing"]),
               "latent": top["latent"]}
    else:
        b = make_belief(state, [])
        L, _ = loss_matrix(ctx, b)
        v, A = q_act(ctx, L, b.p, t)
        act = {"value": _r2(v), "lever_ids": ctx.ids(A), "nothing": _r2(float(L[0] @ b.p)), "latent": None}
    act_by_latent = {}
    for qid, ev in evals.items():
        lat = ev["latents"][0]
        act_by_latent.setdefault(lat, {"value": _r2(ev["Q_act"]), "lever_ids": ctx.ids(ev["act_A"]),
                                       "nothing": _r2(ev["nothing"])})

    # wait: explicit scheduled update events, finite horizon
    evs = scheduled_updates(state) + list(events or [])
    hz = req if horizon is None else horizon
    wait = q_wait(ctx, evs, hz)

    # decision
    best_ask = top if (top is not None and (top["net_value"] or 0) > EPS) else None
    wait_net = (wait["best"] or {}).get("net_value") or 0.0
    if best_ask is None and wait_net <= EPS:
        decision = {"choice": "act now", "lever_ids_now": act["lever_ids"], "value": act["value"],
                    "saving_vs_act": 0.0, "question_id": None, "reserve": []}
    elif wait_net > EPS and (best_ask is None or wait_net >= best_ask["net_value"]):
        decision = {"choice": "wait", "lever_ids_now": [], "value": wait["best"]["value"],
                    "saving_vs_act": wait_net, "question_id": None, "reserve": [],
                    "until_day": wait["best"]["day"], "event": wait["best"]["event"]}
    else:
        decision = {"choice": "reserve+ask" if best_ask["reserve"] else "ask",
                    "lever_ids_now": best_ask["commit_now"], "value": best_ask["Q_ask"],
                    "saving_vs_act": best_ask["net_value"], "question_id": best_ask["question_id"],
                    "reserve": best_ask["reserve"]}

    # comparison table for the decision's latent (Reserve panel)
    comparison = [{"option": "act now", "detail": " + ".join(act["lever_ids"]) or "do nothing", "value": act["value"]},
                  {"option": "do nothing", "detail": "accept the expected delay loss", "value": act["nothing"]}]
    if top is not None:
        comparison.append({"option": "ask", "detail": f"{top['question_id']}, then decide", "value": top["ask_alone"]})
        if top["commit_now"] and not top["reserve"]:
            comparison.append({"option": "ask + commit now", "detail": " + ".join(top["commit_now"]),
                               "value": top["best_ask_without_reservation"]})
        if top["reserve"]:
            comparison.append({"option": "reserve+ask", "detail": "hold " + " + ".join(top["reserve"]),
                               "value": top["Q_ask"]})
    if wait["best"] is not None:
        comparison.append({"option": "wait", "detail": f"until day {wait['best']['day']} ({wait['best']['event']})",
                           "value": wait["best"]["value"]})
    for c in comparison:
        c["chosen"] = (c["option"] == decision["choice"]
                       or (decision["choice"] == "ask" and c["option"] == "ask + commit now"
                           and bool(decision["lever_ids_now"])))
    if decision["choice"] == "ask" and decision["lever_ids_now"]:
        for c in comparison:
            if c["option"] == "ask":
                c["chosen"] = False

    # expiring options (Reserve panel)
    expiring = []
    for lv in state.levers:
        if lv.valid_until_day is None or lv.valid_until_day < t:
            continue
        vals = [evals[q]["reservation_value"][lv.id] for q in evals if lv.id in evals[q]["reservation_value"]]
        expiring.append({"lever_id": lv.id, "name": lv.name, "valid_until_day": lv.valid_until_day,
                         "days_left": lv.valid_until_day - t, "price_now": _r2(price(lv, t)),
                         "reservation_cost_usd": _r2(lv.reservation.cost_usd) if lv.reservation else None,
                         "hold_days": lv.reservation.hold_days if lv.reservation else None,
                         "reservation_value_usd": _r2(max(vals)) if vals else None,
                         "reserve_recommended": lv.id in decision.get("reserve", [])})

    # optional two-step lookahead: pairs of questions asked together (<= 3 questions)
    pairs = []
    if two_step and 2 <= len(usable) <= 3:
        for q1, q2 in combinations(usable, 2):
            try:
                ev = evaluate_questions(ctx, [q1, q2])
            except ValueError:
                continue
            single = max(evals[q1.id]["net"], evals[q2.id]["net"])
            pairs.append({"question_ids": [q1.id, q2.id], "Q_act": _r2(ev["Q_act"]),
                          "Q_ask": _r2(ev["best"]["value"]) if ev["best"] else None, "net_value": _r2(ev["net"]),
                          "complementary": bool(ev["net"] > single + EPS)})

    best_plan = None
    if decision["lever_ids_now"]:
        s = stn.apply_levers(state, decision["lever_ids_now"])
        best_plan = {"lever_ids": decision["lever_ids_now"],
                     "cost_usd": _r2(sum(price(state.lever(x), t) for x in decision["lever_ids_now"])),
                     "new_earliest_day": stn.earliest_finish(s, m.activity)}

    return {
        "milestone_id": m.id, "milestone": m.id, "required_day": req, "today": t,
        "delay_cost_usd_per_day": float(delay_cost_usd_per_day), "budget_usd": max_usd,
        "act": act, "act_by_latent": act_by_latent, "ask": asks, "wait": wait, "decision": decision,
        "dont_chase": dont_chase, "comparison": comparison, "expiring": expiring, "pairs": pairs,
        "best_plan": best_plan, "levers_considered": [lv.id for lv in rel], "assumptions": assumptions,
    }


# --------------------------------------------------------------------------- CHASE integration


def overdue_submittals(state: ProjectState, overdue_days: int = 0, today: Optional[int] = None) -> list:
    t = state.today if today is None else today
    return [s for s in state.submittals if s.status in ("open", "revise_resubmit") and s.due_day < t - overdue_days]


def chase_report(state: ProjectState, ranking: dict, policy: ContactPolicy, today: Optional[int] = None) -> dict:
    """Obey the user's ContactPolicy (never override it); say which contacts could change the plan and which
    would be avoided under voi_positive_only. A submittal maps to the question whose latent is the activity
    it gates; submittals without a question cannot be valued and are never counted as avoidable."""
    od = overdue_submittals(state, policy.overdue_days or 0, today)
    by_latent: dict[str, dict] = {}
    for r in ranking.get("ask", []):
        cur = by_latent.get(r["latent"])
        if cur is None or (r["net_value"] or 0) > (cur["net_value"] or 0):
            by_latent[r["latent"]] = r
    rows = []
    for s in od:
        q = by_latent.get(s.gates_activity)
        if q is None:
            could, worth, why = None, None, "no question models this submittal's activity: not valued"
        else:
            could = (q["gross_value"] or 0) > EPS
            worth = (q["net_value"] or 0) > EPS
            why = (f"net value ${q['net_value']:,.0f}" if worth else
                   f"{q.get('dont_chase', 'costs_more')}: net value ${q['net_value']:,.0f}")
        if policy.rule == "all_overdue":
            contact = True
        elif policy.rule == "voi_positive_only":
            contact = bool(worth)
        else:
            contact = False
        rows.append({"submittal_id": s.id, "vendor": s.vendor, "gates_activity": s.gates_activity,
                     "question_id": q["question_id"] if q else None, "contact": contact,
                     "could_change_plan": could, "voi_positive": worth, "why": why})
    made = [r for r in rows if r["contact"]]
    return {
        "policy": policy.rule, "overdue_days": policy.overdue_days, "overrode_user": False,
        "contacts": rows,
        "contacts_made": len(made),
        "contacts_could_change_plan": sum(1 for r in made if r["could_change_plan"]),
        "contacts_avoidable_under_recommended": sum(1 for r in made if r["voi_positive"] is False),
        "contacts_unvalued": sum(1 for r in made if r["voi_positive"] is None),
        "recommended_policy": "voi_positive_only",
        "note": ("Your instruction was followed exactly; voi_positive_only is a recommendation for next time."
                 if policy.rule == "all_overdue" else "Contacts follow your stated policy."),
    }


# =========================================================================== JOINT ENGINE (wave 2, production)
#
# Belief = JOINT distribution over every uncertain duration and every shared factor (cpath.engine.stochastic):
# exact enumeration (stochastic.enumerate_exact) when the joint scenario count is <= EXACT_CAP, otherwise the
# common-random-number Monte Carlo sampler with equal weights. A finish tensor F[A, s] is computed once for
# every lever subset A; any posterior after answers y is the prior weight vector times P(y | scenario)
# (Question.reliability over the asked activity's outcome index), so no re-solving is needed.
#
# Decision epochs (E3): the agent decides on day t; every purchase or reservation executes after the approval
# latency (t + lat); a question asked on day t is answered on day t + delay. Decisions are allowed up to the
# horizon day; after it the plan is locked and the terminal loss E[L | bought] is paid. Committed levers are
# sunk (applied, never re-charged); the budget is the remaining budget and binds along every branch.

EXACT_CAP = 20000
MAX_TENSOR = 4_000_000  # lever subsets x scenarios kept in memory
MAX_ENUM_LEVERS = 14
MC_SIZES = (4000, 16000, 32000)
MIN_ESS = 500
MIN_BRANCH_P = 0.01
TWO_STEP_MARGIN = 0.01  # two-step must beat one-step by more than a cent to change the decision

JOINT_ASSUMPTIONS = [
    "Joint belief over every uncertain duration and shared factor (exact enumeration when small, otherwise "
    "Monte Carlo with common random numbers); a posterior is the prior reweighted by P(answer | scenario).",
    "A question reveals its activity's own outcome (before any factor shift), through its reliability matrix.",
    "One-step lookahead in production: after the answer the best lever set is bought (two-step values are "
    "reported separately for <= 3 questions).",
    "A lever's effect does not depend on the day it is bought, only its price and availability do.",
    "Every purchase and reservation executes after the approval latency; questions are sent without it.",
    "Waiting is only valued for explicit scheduled update events inside the finite horizon; never indefinitely.",
    "Loss = delay cost per day x days late at the milestone; spend and loss are in the same US dollars.",
    "Committing a lever before an answer is only considered when it would expire or get dearer before the answer "
    "can act on it (otherwise deferring it is never worse), and likewise for reservations.",
]


def _submasks(m: int):
    """Every submask of bit mask m (including 0 and m)."""
    sub = m
    while True:
        yield sub
        if sub == 0:
            return
        sub = (sub - 1) & m


def outcome_index(state: ProjectState, draws, activity_id: str) -> np.ndarray:
    """Per scenario: index of `activity_id`'s own outcome (before factor shifts), from the risk engine."""
    if not state.activity(activity_id).duration.outcomes:
        raise ValueError(f"{activity_id} has no duration outcomes: a question about it cannot be valued")
    return stochastic.own_outcome_index(state, draws, activity_id)


@dataclass
class Source:
    """Something that reveals one activity's own outcome: a question (costs money, answers `delay_days` after it is
    asked) or a scheduled update (free, arrives on the absolute `day`; waiting for it is the only action)."""
    id: str
    latent: str
    reliability: Optional[list] = None
    cost_usd: float = 0.0
    delay_days: Optional[int] = None
    day: Optional[int] = None
    kind: str = "question"
    name: str = ""
    fact_id: Optional[str] = None

    def answer_day(self, t: int) -> int:
        return self.day if self.day is not None else t + int(self.delay_days or 0)


def question_source(q: Question) -> Source:
    return Source(id=q.id, latent=q.latent, reliability=q.reliability, cost_usd=float(q.cost_usd),
                  delay_days=int(q.delay_days), kind="question", name=q.id)


def update_source(e: dict) -> Source:
    return Source(id=f"update:{e['name']}:{e['day']}", latent=e["latent"], reliability=e.get("reliability"),
                  cost_usd=0.0, day=int(e["day"]), kind="update", name=str(e["name"]), fact_id=e.get("fact_id"))


@dataclass
class Joint:
    state: ProjectState
    milestone_id: str
    activity: str
    required_day: int
    usd_per_day: float
    today: int
    levers: list[Lever]
    committed: list[str]
    latency: int
    horizon_day: int
    budget: Optional[float]           # remaining budget for this decision (None = no limit)
    draws: object = None
    p: np.ndarray = None
    method: str = ""
    loss_fn: object = None            # delay loss of days late (chance.DelayLoss: rate, cap, steps); None = rate

    def __post_init__(self) -> None:
        n = len(self.levers)
        self.nA = 1 << n
        idx = {lv.id: i for i, lv in enumerate(self.levers)}
        excl, need = [0] * n, [0] * n
        missing_prereq = 0
        for i, lv in enumerate(self.levers):
            for x in lv.excludes:
                if x in idx:
                    excl[i] |= 1 << idx[x]
                    excl[idx[x]] |= 1 << i
            for pr in getattr(lv, "prerequisites", None) or []:
                if pr in idx:
                    need[i] |= 1 << idx[pr]
                elif pr not in self.committed:
                    missing_prereq |= 1 << i  # its prerequisite is not on offer: never buyable
        # excl_ok: no two mutually exclusive levers (used for partial commitments A0);
        # compat: a complete lever set (also every prerequisite included, Lever.prerequisites v2)
        self.excl_ok = np.array([all(not (A >> i & 1) or not (A & excl[i]) for i in range(n))
                                 for A in range(self.nA)], dtype=bool)
        self.compat = self.excl_ok & np.array([all(not (A >> i & 1) or ((A & need[i]) == need[i]
                                                                         and not (missing_prereq >> i & 1))
                                                   for i in range(n)) for A in range(self.nA)], dtype=bool)
        self.bits = np.arange(self.nA)
        self.bitmat = np.array([[bool(A >> i & 1) for i in range(n)] for A in range(self.nA)], dtype=bool).reshape(
            self.nA, n)
        self._cost: dict[int, np.ndarray] = {}
        self._best: dict = {}
        if self.loss_fn is None:
            self.loss_fn = lambda late: self.usd_per_day * np.asarray(late, dtype=float)
        net = stochastic._net(self.state)
        fixed = [self.state.lever(x) for x in self.committed]
        L = np.empty((self.nA, self.draws.n), dtype=float)
        self.max_lag_repaired = 0
        for A in range(self.nA):
            chosen = fixed + [self.levers[i] for i in range(n) if A >> i & 1]
            fin_d, _, viol = stochastic.forward(self.state, self.draws.base, chosen, net)
            fin = np.asarray(fin_d[self.milestone_id], dtype=np.int64).copy()
            if viol is not None and viol.any():
                # The ASAP pass broke a maximum lag: the real earliest finish comes from the full STN
                # (same network semantics as diagnose); an infeasible scenario is refused, never treated as on time.
                for s_ in np.flatnonzero(viol):
                    fin[s_] = self._stn_finish(self.draws.base[s_], tuple(lv.id for lv in chosen))
                    self.max_lag_repaired += 1
            L[A] = self.loss_fn(np.maximum(0, fin - self.required_day))
        self.L = L  # L[A, s]: delay loss of lever subset A in scenario s
        self._lik: dict = {}

    def _stn_finish(self, durations, lever_ids: tuple) -> int:
        key = (tuple(int(x) for x in durations), lever_ids)
        cache = self.__dict__.setdefault("_stn_cache", {})
        if key not in cache:
            st = self.state.model_copy(deep=True)
            for a, d in zip(st.activities, key[0]):
                a.duration.nominal_days = int(d)
            try:
                cache[key] = int(stn.compute_schedule(stn.apply_levers(st, list(lever_ids))).ef[self.activity])
            except Exception as e:  # noqa: BLE001
                raise ValueError(f"maximum-lag constraints cannot be met in some scenario ({e}); "
                                 "the value of information is undefined") from None
        return cache[key]

    # ------------------------------------------------------------------ helpers
    def ids(self, A: int) -> list[str]:
        return [lv.id for i, lv in enumerate(self.levers) if A >> i & 1]

    def cost(self, day: int) -> np.ndarray:
        """Price of every lever subset if bought on `day` (no deferral)."""
        if day not in self._cost:
            pr = [price(lv, day) for lv in self.levers]
            self._cost[day] = np.array([sum(pr[i] for i in range(len(pr)) if A >> i & 1) for A in range(self.nA)],
                                       dtype=float)
        return self._cost[day]

    def best_prices(self, day: int, holds: tuple = ()) -> tuple[np.ndarray, list]:
        """Per lever: the cheapest price at which it can still be bought on some day in [day, last purchase day]
        (open naturally or held), and that day; inf / None if it cannot. Without new information, buying a
        committed lever on its cheapest open day is optimal (its effect does not depend on the day)."""
        key = (day, holds)
        if key not in self._best:
            held = dict(holds)
            last = self.horizon_day + self.latency
            bp, bd = [], []
            for i, lv in enumerate(self.levers):
                best, bday = np.inf, None
                for d in range(day, max(day, last) + 1):
                    if buyable(lv, d) or held.get(i, -1) >= d:
                        pr = price(lv, d)
                        if pr < best - EPS:
                            best, bday = pr, d
                    elif lv.valid_until_day is not None and d > lv.valid_until_day and held.get(i, -1) < d:
                        break
                bp.append(best)
                bd.append(bday)
            self._best[key] = (np.array(bp, dtype=float), bd)
        return self._best[key]

    def subset_cost(self, bp: np.ndarray, exclude: int = 0) -> np.ndarray:
        """Cost of every subset A from per-lever prices bp, not counting levers in `exclude` (already paid)."""
        b = bp.copy()
        for i in range(len(b)):
            if exclude >> i & 1:
                b[i] = 0.0
        return np.where(self.bitmat, b[None, :], 0.0).sum(axis=1) if len(b) else np.zeros(self.nA)

    def open_bits(self, day: int, holds: tuple = ()) -> int:
        held = dict(holds)
        return sum(1 << i for i, lv in enumerate(self.levers) if buyable(lv, day) or held.get(i, -1) >= day)

    def lik(self, latent: str, rel: Optional[list[list[float]]], key: str) -> np.ndarray:
        """lik[y, s] = P(answer y | scenario s)."""
        if key not in self._lik:
            oi = outcome_index(self.state, self.draws, latent)
            n_out = len(self.state.activity(latent).duration.outcomes)
            R = np.eye(n_out) if rel is None else np.array(rel, dtype=float)
            if R.shape[0] != n_out or np.any(R < 0) or np.any(np.abs(R.sum(axis=1) - 1.0) > 1e-6):
                raise ValueError(f"{key}: reliability must be {n_out} rows of probabilities summing to 1")
            self._lik[key] = R[oi].T.copy()
        return self._lik[key]

    # ------------------------------------------------------------------ values (unnormalised: weight mass W)
    def act(self, t: int, bought: int, holds: tuple, W: np.ndarray, spent: float) -> tuple[float, int]:
        P = float(W.sum())
        LW = self.L @ W
        if t > self.horizon_day:
            return float(LW[bought]), bought
        te = t + self.latency
        bp, _ = self.best_prices(te, holds)
        rest = self.subset_cost(bp, exclude=bought)
        allowed = bought | sum(1 << i for i in range(len(self.levers)) if np.isfinite(bp[i]))
        mask = self.compat & ((self.bits & bought) == bought) & ((self.bits & ~allowed) == 0)
        if self.budget is not None:
            mask &= spent + rest <= self.budget + EPS
        tot = np.where(mask, P * rest + LW, np.inf)
        A = int(np.argmin(tot))
        return float(tot[A]), A

    def ask_options(self, q, t: int, bought: int, holds: tuple):
        """(A0, R) candidates for asking q on day t: commit/reserve only what would otherwise be lost."""
        te = t + self.latency
        t_ans = q.answer_day(t)
        tb = t_ans + self.latency  # earliest execution after the answer
        bp_now, _ = self.best_prices(te, holds)
        bp_later, _ = self.best_prices(tb, holds) if t_ans <= self.horizon_day else (np.full(len(self.levers), np.inf), [])
        held = dict(holds)
        perish = 0
        reservable = 0
        for i, lv in enumerate(self.levers):
            if bought >> i & 1 or not np.isfinite(bp_now[i]):
                continue
            if bp_later[i] > bp_now[i] + EPS:  # cheapest before the answer can act on it (or lost afterwards)
                perish |= 1 << i
            if (lv.reservation is not None and i not in held and buyable(lv, te) and not buyable(lv, tb)
                    and te + lv.reservation.hold_days >= tb and t_ans <= self.horizon_day):
                reservable |= 1 << i
        for A0 in _submasks(perish):
            if not self.excl_ok[A0 | bought]:
                continue
            for R in _submasks(reservable & ~A0):
                yield A0, R

    def ask(self, q, t: int, bought: int, holds: tuple, W: np.ndarray, spent: float, qs_left: tuple, depth: int,
            A0: int, R: int, record: bool = False):
        te = t + self.latency
        bp, _ = self.best_prices(te, holds)
        res_cost = sum(self.levers[i].reservation.cost_usd for i in range(len(self.levers)) if R >> i & 1)
        now = q.cost_usd + sum(float(bp[i]) for i in range(len(self.levers)) if A0 >> i & 1) + res_cost
        spent2 = spent + now
        if self.budget is not None and spent2 > self.budget + EPS:
            return None
        hd = dict(holds)
        hd.update({i: te + self.levers[i].reservation.hold_days for i in range(len(self.levers)) if R >> i & 1})
        holds2 = tuple(sorted(hd.items()))
        lik = self.lik(q.latent, q.reliability, q.id)
        total = float(W.sum()) * now
        branches = []
        rest_qs = tuple(x for x in qs_left if x.id != q.id)
        for y in range(lik.shape[0]):
            Wy = W * lik[y]
            if Wy.sum() <= 1e-15:
                continue
            v, plan = self.value(q.answer_day(t), bought | A0, holds2, Wy, spent2, rest_qs, depth - 1)
            total += v
            if record:
                branches.append((y, float(Wy.sum()), plan, Wy))
        return total, branches

    def value(self, t: int, bought: int, holds: tuple, W: np.ndarray, spent: float, qs_left: tuple, depth: int):
        """min(act, ask any remaining question) with `depth` more questions allowed. Returns (value, plan)."""
        v, A = self.act(t, bought, holds, W, spent)
        best = (v, {"act": A})
        if depth > 0 and t <= self.horizon_day:
            for q in qs_left:
                if q.answer_day(t) <= t and q.kind == "update":
                    continue  # an update already due is part of the belief, not an option
                for A0, R in self.ask_options(q, t, bought, holds):
                    r = self.ask(q, t, bought, holds, W, spent, qs_left, depth, A0, R)
                    if r is not None and r[0] < best[0] - EPS:
                        best = (r[0], {"ask": q.id, "A0": A0, "R": R})
        return best


def make_joint(state: ProjectState, milestone: str, usd_per_day: float, today: int, required_day: int,
               levers: list[Lever], committed: list[str], latency: int, horizon_day: int, budget: Optional[float],
               n_mc: Optional[int] = None, seed: int = 0, loss_fn=None) -> Joint:
    m = state.milestone(milestone)
    draws = None if n_mc else stochastic.enumerate_exact(state, cap=EXACT_CAP)
    if draws is not None:
        p, method = draws.weights, "exact enumeration"
    else:
        n = n_mc or MC_SIZES[0]
        draws = stochastic.draw(state, n, seed)
        p, method = np.full(n, 1.0 / n), f"monte carlo (n={n}, seed={seed}, common random numbers)"
    cap = lever_cap(draws.n)
    if len(levers) > cap:  # never silent: rank_questions reports the dropped levers and the analyzer refuses
        levers = sorted(levers, key=lambda lv: (price(lv, today), lv.id))[:cap]
    return Joint(state, m.id, m.activity, required_day, float(usd_per_day), today, levers, committed, latency,
                 horizon_day, budget, draws=draws, p=np.asarray(p, dtype=float), method=method, loss_fn=loss_fn)


def lever_cap(n_scenarios: int) -> int:
    """How many levers can be enumerated exactly (2^n subsets x scenarios kept in memory)."""
    return int(max(4, min(MAX_ENUM_LEVERS, np.floor(np.log2(MAX_TENSOR / max(1, n_scenarios))))))


def _ess(W: np.ndarray) -> float:
    s2 = float((W ** 2).sum())
    return float(W.sum()) ** 2 / s2 if s2 > 0 else 0.0


def _answer_text(state: ProjectState, q: Question, y: int) -> str:
    outs = state.activity(q.latent).duration.outcomes
    return f"answer says {q.latent} {outs[y]} d"


def _latent_float(state: ProjectState, latent: str, lever_ids: list[str], committed: list[str]) -> Optional[int]:
    """Worst-case total float of the latent activity with the given levers: every uncertain activity at its longest
    outcome and every factor active. Durations only lengthen, so this is a lower bound over all scenarios."""
    try:
        s = state.model_copy(deep=True)
        acts = {a.id: a for a in s.activities}
        for a in s.activities:
            if a.duration.outcomes:
                a.duration.nominal_days = max(a.duration.outcomes)
        for f in stochastic.factor_facts(s):
            for aid, add in f["shift"].items():
                acts[aid].duration.nominal_days += int(add)
        sched = stn.compute_schedule(stn.apply_levers(s, list(committed) + list(lever_ids)))
        return int(sched.total_float[latent])
    except Exception:  # noqa: BLE001
        return None


def _joint_question(J: Joint, q: Question, t: int, committed_bits: int) -> dict:
    """One-step values for question q under the joint belief."""
    W = J.p
    act_v, act_A = J.act(t, 0, (), W, 0.0)
    rows = []
    for A0, R in J.ask_options(q, t, 0, ()):
        r = J.ask(q, t, 0, (), W, 0.0, (q,), 1, A0, R, record=True)
        if r is not None:
            rows.append((r[0], bin(R).count("1"), bin(A0).count("1"), A0, R, r[1]))
    rows.sort(key=lambda x: (round(x[0], 6), x[1], x[2]))
    best = rows[0] if rows else None
    alone = next((x for x in rows if x[3] == 0 and x[4] == 0), None)
    no_r = [x for x in rows if x[4] == 0]
    best_no_r = no_r[0] if no_r else None
    # value if the answer were free and instant
    lik = J.lik(q.latent, q.reliability, q.id)
    inst = sum(J.act(t, 0, (), W * lik[y], 0.0)[0] for y in range(lik.shape[0]))
    per_res = {}
    for i, lv in enumerate(J.levers):
        with_r = [x for x in rows if x[4] >> i & 1]
        if with_r and best_no_r is not None:
            per_res[lv.id] = best_no_r[0] - min(x[0] for x in with_r)
    policy, ess = [], []
    if best is not None:
        for y, py, plan, Wy in best[5]:
            ess.append((py, _ess(Wy)))
            policy.append({"answer": _answer_text(J.state, q, y), "p_answer": round(py, 6),
                           "then_buy": [x for x in J.ids(plan["act"]) if x not in J.ids(best[3])]})
    net = act_v - best[0] if best else -q.cost_usd
    return {"Q_act": act_v, "act_A": act_A, "nothing": float(J.L[0] @ W), "best": best, "alone": alone,
            "best_no_r": best_no_r, "value_instant": act_v - inst, "net": net,
            "gross": (act_v - (best[0] - q.cost_usd)) if best else 0.0, "reservation_value": per_res,
            "policy": policy, "answer_day": q.answer_day(t), "ess": ess}


def _joint_reason(J: Joint, q: Question, ev: dict, committed: list[str]) -> tuple[str, float, str]:
    if ev["value_instant"] <= EPS:
        fl = _latent_float(J.state, q.latent, J.ids(ev["act_A"]), committed)
        if fl is not None and fl >= 0:
            return ("no_flip", float(fl),
                    f"Even in the worst case (every duration at its longest, every factor active) {q.latent} keeps "
                    f"{fl} days of float with the best lever set "
                    f"({', '.join(J.ids(ev['act_A'])) or 'none'}), so no answer changes it "
                    f"(value even if free and instant: $0).")
        return ("no_flip", 0.0, "No answer changes the best lever set (value even if free and instant: $0).")
    if ev["gross"] <= EPS:
        tb = ev["answer_day"] + J.latency
        exp = [lv for lv in J.levers if lv.valid_until_day is not None and lv.valid_until_day < tb]
        last = max((lv.valid_until_day for lv in exp), default=None)
        return ("too_late", float(ev["answer_day"]),
                f"The answer arrives on day {ev['answer_day']} (purchase executes day {tb}), after the levers it "
                f"could change expire" + (f" (last on day {last})" if last is not None else "")
                + "; no reservation is worth buying.")
    return ("costs_more", float(q.cost_usd),
            f"Asking costs ${q.cost_usd:,.0f} but can save at most ${ev['gross']:,.0f}.")


def rank_questions(state: ProjectState, milestone: str, delay_cost_usd_per_day: float, today: Optional[int] = None,
                   required_day: Optional[int] = None, max_usd: Optional[float] = None,
                   events: Optional[list[dict]] = None, horizon: Optional[int] = None, two_step: bool = True,
                   approval_latency_days: int = 0, committed: Iterable[str] = (), spent_usd: float = 0.0,
                   n_mc: Optional[int] = None, seed: int = 0, delay_loss=None) -> dict:
    """Act / ask / reserve+ask / wait under the JOINT belief (INTERFACES.md: cpath.engine.voi).

    horizon: last decision day (absolute; default max(required_day, today)). committed: lever ids already bought
    (sunk). spent_usd: already spent against the Budget max_usd (the remaining budget binds every branch).
    approval_latency_days: added to every purchase and reservation (engine default 0 = INTERFACES timing,
    as in gen.expectimax; the ask analyzer passes APPROVAL_LATENCY_DAYS = 1). n_mc forces Monte Carlo.
    delay_loss: a chance.DelayLoss (rate + cap_usd + steps, as the risk engine uses); default = the plain rate.
    If the relevant levers are too many to enumerate exactly, the result says so in `needs_human_reason`."""
    m = state.milestone(milestone)
    t = state.today if today is None else today
    req = m.required_day if required_day is None else required_day
    hz = max(req, t) if horizon is None else horizon
    committed = list(committed)
    cset = set(committed)
    blocked = {x for c in committed for x in state.lever(c).excludes} | \
              {lv.id for lv in state.levers if cset & set(lv.excludes)}
    rel = [lv for lv in relevant_levers(state, m.activity) if lv.id not in cset and lv.id not in blocked]
    budget = None if max_usd is None else max_usd - spent_usd
    probs = stochastic.unsupported(state)
    if probs:
        raise ValueError("unsupported model: " + "; ".join(probs))

    # belief: exact if small, else Monte Carlo grown until every likely answer branch keeps ESS >= MIN_ESS
    srcs_q = {q.id: question_source(q) for q in state.questions}
    evs = scheduled_updates(state) + list(events or [])
    inside = sorted([e for e in evs if t < int(e["day"]) <= hz], key=lambda e: int(e["day"]))
    srcs_u = [update_source(e) for e in inside]
    sizes = [None] if (n_mc is None and stochastic.scenario_count(state) <= EXACT_CAP) else \
        ([n_mc] if n_mc else list(MC_SIZES))
    for n in sizes:
        J = make_joint(state, m.id, delay_cost_usd_per_day, t, req, rel, committed, approval_latency_days, hz,
                       budget, n_mc=n, seed=seed, loss_fn=delay_loss)
        evals, bad, uevals = {}, [], {}
        for q in state.questions:
            try:
                evals[q.id] = _joint_question(J, srcs_q[q.id], t, 0)
            except ValueError as e:
                bad.append((q.id, str(e)))
        for u in srcs_u:
            try:
                uevals[u.id] = _joint_question(J, u, t, 0)
            except ValueError:
                continue
        low = [] if J.draws.exact else [(qid, e) for qid, ev in {**evals, **uevals}.items() for py, e in ev["ess"]
                                        if py >= MIN_BRANCH_P and e < MIN_ESS]
        if not low:
            break
    truncated = [lv.id for lv in rel if lv not in J.levers]
    rel = J.levers
    assumptions = list(JOINT_ASSUMPTIONS)
    assumptions.append(f"Belief: {J.method} over {J.draws.n} scenarios.")
    needs_human_reason = None
    if truncated:
        needs_human_reason = (f"{len(rel) + len(truncated)} relevant levers are too many to enumerate exactly "
                              f"(limit {len(rel)} for {J.draws.n} scenarios); the decision could depend on the "
                              f"ignored ones: {truncated}")
        assumptions.append(f"Only the {len(rel)} cheapest relevant levers were enumerated; ignored: {truncated}.")
    if J.max_lag_repaired:
        assumptions.append(f"{J.max_lag_repaired} scenario x lever-set finishes broke a maximum lag on the "
                           "as-soon-as-possible pass and were re-solved on the full temporal network.")
    if delay_loss is not None and (getattr(delay_loss, "cap_usd", None) is not None or getattr(delay_loss, "steps", ())):
        assumptions.append(f"Delay loss with cap/steps: {delay_loss.describe()}.")
    if budget is not None:
        assumptions.append(f"Remaining budget ${budget:,.0f} binds every branch (question + reservations + levers).")
    if committed:
        assumptions.append(f"Committed levers {committed} are sunk: applied, never charged again.")
    if approval_latency_days:
        assumptions.append(f"Approval latency: {approval_latency_days} day(s) before any purchase or hold executes.")

    def res_cost(R: int) -> float:
        return sum(J.levers[i].reservation.cost_usd for i in range(len(J.levers)) if R >> i & 1)

    asks, dont_chase = [], []
    for qid, err in bad:
        dont_chase.append({"question_id": qid, "reason": "unsupported", "number": None, "detail": err})
    for q in state.questions:
        if q.id not in evals:
            continue
        ev = evals[q.id]
        best = ev["best"]
        row = {
            "question_id": q.id, "latent": q.latent, "owner_role": q.owner_role, "cost_usd": q.cost_usd,
            "delay_days": q.delay_days, "answer_day": ev["answer_day"],
            "reliability": "perfect" if q.reliability is None else "imperfect",
            "Q_act": _r2(ev["Q_act"]), "nothing": _r2(ev["nothing"]),
            "Q_ask": _r2(best[0]) if best else None,
            "ask_alone": _r2(ev["alone"][0]) if ev["alone"] else None,
            "best_ask_without_reservation": _r2(ev["best_no_r"][0]) if ev["best_no_r"] else None,
            "net_value": _r2(ev["net"]), "gross_value": _r2(ev["gross"]),
            "value_if_free_and_instant": _r2(ev["value_instant"]),
            "commit_now": J.ids(best[3]) if best else [], "reserve": J.ids(best[4]) if best else [],
            "reservation_cost_usd": _r2(res_cost(best[4])) if best else 0.0,
            "then": ev["policy"],
            "min_branch_ess": None if J.draws.exact else _r2(min((e for _, e in ev["ess"]), default=0.0)),
        }
        asks.append(row)
        if ev["net"] <= EPS:
            code, number, detail = _joint_reason(J, srcs_q[q.id], ev, committed)
            dont_chase.append({"question_id": q.id, "reason": code, "number": number, "detail": detail})
            row["dont_chase"] = code
    asks.sort(key=lambda r: (-(r["net_value"] or 0), r["question_id"]))
    for i, r in enumerate(asks, 1):
        r["rank"] = i

    act_v, act_A = J.act(t, 0, (), J.p, 0.0)
    act = {"value": _r2(act_v), "lever_ids": J.ids(act_A), "nothing": _r2(float(J.L[0] @ J.p)),
           "latent": "joint"}

    # wait: explicit scheduled updates inside the horizon. Waiting may be combined with holds (reserve+wait) or
    # with committing what would otherwise be lost, exactly like a free question that cannot be asked earlier.
    wbest, wbest_ev = None, None
    for u in srcs_u:
        ev = uevals.get(u.id)
        if ev is None or ev["best"] is None:
            continue
        b_ = ev["best"]
        cand = {"value": _r2(b_[0]), "event": u.name, "day": u.day, "latent": u.latent, "Q_act": _r2(act_v),
                "net_value": _r2(act_v - b_[0]), "fact_id": u.fact_id,
                "wait_alone": _r2(ev["alone"][0]) if ev["alone"] else None,
                "commit_now": J.ids(b_[3]), "reserve": J.ids(b_[4]), "reservation_cost_usd": _r2(res_cost(b_[4])),
                "then": ev["policy"]}
        if wbest is None or cand["net_value"] > wbest["net_value"] + EPS:
            wbest, wbest_ev = cand, ev
    for e in (x for x in evs if x not in inside):
        e.setdefault("name", str(e.get("name", "update")))
    wait = {"best": wbest, "horizon_day": hz, "events_considered": len(inside),
            "events_ignored_outside_horizon": [e["name"] for e in evs if e not in inside]}

    # one-step decision: the cheapest of act / best ask / best wait (ties: act, then wait, then ask)
    top = asks[0] if asks else None
    cands = [(act_v, 0, "act")]
    if wbest is not None:
        cands.append((wbest_ev["best"][0], 1, "wait"))
    if top is not None and top["Q_ask"] is not None:
        cands.append((evals[top["question_id"]]["best"][0], 2, "ask"))
    one_raw, _, kind = min(cands, key=lambda c: (round(c[0], 6), c[1]))
    if kind == "act":
        decision = {"choice": "act now", "lever_ids_now": act["lever_ids"], "value": act["value"],
                    "question_id": None, "reserve": [], "option": "act now"}
    elif kind == "wait":
        ch = "reserve+wait" if wbest["reserve"] else "wait"
        decision = {"choice": ch, "lever_ids_now": wbest["commit_now"], "value": wbest["value"],
                    "question_id": None, "reserve": wbest["reserve"], "until_day": wbest["day"],
                    "event": wbest["event"],
                    "option": ch if (wbest["reserve"] or not wbest["commit_now"]) else "wait + commit now"}
    else:
        ch = "reserve+ask" if top["reserve"] else "ask"
        decision = {"choice": ch, "lever_ids_now": top["commit_now"], "value": top["Q_ask"],
                    "question_id": top["question_id"], "reserve": top["reserve"],
                    "option": ch if (top["reserve"] or not top["commit_now"]) else "ask + commit now"}
    decision["rule"] = "one-step"
    decision["saving_vs_act"] = _r2(act_v - one_raw) if kind != "act" else 0.0

    comparison = [{"option": "act now", "detail": " + ".join(act["lever_ids"]) or "do nothing", "value": act["value"]},
                  {"option": "do nothing", "detail": "accept the expected delay loss", "value": act["nothing"]}]
    if top is not None:
        comparison.append({"option": "ask", "detail": f"{top['question_id']}, then decide", "value": top["ask_alone"]})
        if top["commit_now"] and not top["reserve"]:
            comparison.append({"option": "ask + commit now", "detail": " + ".join(top["commit_now"]),
                               "value": top["best_ask_without_reservation"]})
        if top["reserve"]:
            comparison.append({"option": "reserve+ask", "detail": "hold " + " + ".join(top["reserve"]),
                               "value": top["Q_ask"]})
    if wbest is not None:
        comparison.append({"option": "wait", "detail": f"until day {wbest['day']} ({wbest['event']})",
                           "value": wbest["wait_alone"]})
        if wbest["reserve"]:
            comparison.append({"option": "reserve+wait", "detail": "hold " + " + ".join(wbest["reserve"])
                               + f" until day {wbest['day']} ({wbest['event']})", "value": wbest["value"]})
        elif wbest["commit_now"]:
            comparison.append({"option": "wait + commit now", "detail": " + ".join(wbest["commit_now"]),
                               "value": wbest["value"]})

    # E2: two-step lookahead for <= 3 information sources (questions + scheduled updates)
    pairs, sequential, two_step_value = [], [], None
    usable = [srcs_q[q.id] for q in state.questions if q.id in evals]
    sources = usable + [u for u in srcs_u if u.id in uevals]
    if two_step and 2 <= len(usable) <= 3:
        for q1, q2 in combinations(usable, 2):
            pairs.append(_pair_together(J, q1, q2, t, act_v, evals))
        for q1 in usable:
            for q2 in usable:
                if q1.id == q2.id:
                    continue
                v = _sequential(J, q1, q2, t)
                if v is not None:
                    sequential.append({"first": q1.id, "then_maybe": q2.id, "value": _r2(v),
                                       "net_value": _r2(act_v - v),
                                       "beats_first_question_alone": bool(v < (evals[q1.id]["best"][0] if evals[
                                           q1.id]["best"] else np.inf) - EPS)})
    if two_step and 2 <= len(sources) <= 3:
        v2, plan2 = J.value(t, 0, (), J.p, 0.0, tuple(sources), 2)
        src2 = next((x for x in sources if x.id == plan2.get("ask")), None)
        if src2 is None:
            first = {"act": J.ids(plan2["act"])}
        elif src2.kind == "update":
            first = {"wait_for": src2.name, "until_day": src2.day, "commit_now": J.ids(plan2["A0"]),
                     "reserve": J.ids(plan2["R"])}
        else:
            first = {"ask": src2.id, "commit_now": J.ids(plan2["A0"]), "reserve": J.ids(plan2["R"])}
        two_step_value = {"value": _r2(v2), "net_value": _r2(act_v - v2), "first_action": first}
        # F4: when looking two steps ahead is strictly cheaper, the DECISION follows it (one-step kept for display)
        if src2 is not None and v2 < one_raw - TWO_STEP_MARGIN:
            one_step = dict(decision)
            A0n, Rn = J.ids(plan2["A0"]), J.ids(plan2["R"])
            if src2.kind == "update":
                ch = "reserve+wait" if Rn else "wait"
                decision = {"choice": ch, "lever_ids_now": A0n, "value": _r2(v2), "question_id": None,
                            "reserve": Rn, "until_day": src2.day, "event": src2.name}
            else:
                ch = "reserve+ask" if Rn else "ask"
                decision = {"choice": ch, "lever_ids_now": A0n, "value": _r2(v2), "question_id": src2.id,
                            "reserve": Rn}
            decision.update({"rule": "two-step", "option": f"{ch} (two-step)", "saving_vs_act": _r2(act_v - v2),
                             "one_step": one_step})
            then = [s_.id for s_ in sources if s_.id != src2.id and s_.kind == "question"]
            comparison.append({"option": f"{ch} (two-step)",
                               "detail": (f"ask {src2.id}" if src2.kind == "question" else f"wait for {src2.name}")
                               + (", then maybe " + " / ".join(then) if then else "") + ", then decide",
                               "value": _r2(v2)})
            for d in dont_chase:
                if d["question_id"] == src2.id:
                    d["two_step_asks_anyway"] = True
            for r_ in asks:
                if r_["question_id"] == src2.id:
                    r_["two_step_first"] = True
    # levers whose cheapest open day is later are scheduled, not bought now (no information arrives meanwhile)
    bp0, bd0 = J.best_prices(t + approval_latency_days, ())
    idx = {lv.id: i for i, lv in enumerate(J.levers)}
    later = [x for x in decision["lever_ids_now"] if x in idx and bd0[idx[x]] not in (None, t + approval_latency_days)]
    if later:
        decision["lever_ids_now"] = [x for x in decision["lever_ids_now"] if x not in later]
        decision["scheduled_purchases"] = [{"lever_id": x, "day": bd0[idx[x]], "price_usd": _r2(bp0[idx[x]])}
                                           for x in later]
    if two_step_value is not None:
        f = two_step_value["first_action"]
        buy = f.get("act", f.get("commit_now", []))
        f["buy_now"] = [x for x in buy if not (x in idx and bd0[idx[x]] not in (None, t + approval_latency_days))]
    decision["executes_day"] = (t + approval_latency_days if (decision["lever_ids_now"] or decision["reserve"])
                                else None)
    for c in comparison:
        c["chosen"] = c["option"] == decision["option"]

    expiring = []
    for lv in state.levers:
        if lv.valid_until_day is None or lv.valid_until_day < t:
            continue
        vals = [ev["reservation_value"][lv.id] for ev in {**evals, **uevals}.values()
                if lv.id in ev["reservation_value"]]
        expiring.append({"lever_id": lv.id, "name": lv.name, "valid_until_day": lv.valid_until_day,
                         "days_left": lv.valid_until_day - t, "price_now": _r2(price(lv, t + approval_latency_days)),
                         "reservation_cost_usd": _r2(lv.reservation.cost_usd) if lv.reservation else None,
                         "hold_days": lv.reservation.hold_days if lv.reservation else None,
                         "reservation_value_usd": _r2(max(vals)) if vals else None,
                         "reserve_recommended": lv.id in decision.get("reserve", [])})

    best_plan = None
    if decision["lever_ids_now"]:
        s = stn.apply_levers(state, committed + decision["lever_ids_now"])
        best_plan = {"lever_ids": decision["lever_ids_now"],
                     "cost_usd": _r2(sum(price(state.lever(x), t + approval_latency_days)
                                         for x in decision["lever_ids_now"])),
                     "new_earliest_day": stn.earliest_finish(s, m.activity)}

    return {
        "milestone_id": m.id, "milestone": m.id, "required_day": req, "today": t,
        "delay_cost_usd_per_day": float(delay_cost_usd_per_day), "budget_usd": max_usd,
        "remaining_budget_usd": budget, "spent_usd": spent_usd, "committed": committed,
        "approval_latency_days": approval_latency_days, "horizon_day": hz,
        "belief": {"method": J.method, "scenarios": J.draws.n, "exact": bool(J.draws.exact),
                   "low_ess": [{"question_id": q, "ess": _r2(e)} for q, e in low]},
        "act": act, "ask": asks, "wait": wait, "decision": decision,
        "dont_chase": dont_chase, "comparison": comparison, "expiring": expiring, "pairs": pairs,
        "sequential": sequential, "two_step": two_step_value,
        "best_plan": best_plan, "levers_considered": [lv.id for lv in rel], "assumptions": assumptions,
        "levers_ignored": truncated, "needs_human_reason": needs_human_reason,
        "delay_loss": delay_loss.describe() if delay_loss is not None and hasattr(delay_loss, "describe")
        else {"usd_per_day": float(delay_cost_usd_per_day), "cap_usd": None, "steps": []},
    }


def _pair_together(J: Joint, q1: Source, q2: Source, t: int, act_v: float, evals: dict) -> dict:
    """Both asked on day t; the decision waits for the later answer (A0/R options as for a single question)."""
    later = q1 if q1.answer_day(t) >= q2.answer_day(t) else q2
    pseudo = Source(id=f"{q1.id}+{q2.id}", latent=later.latent, cost_usd=q1.cost_usd + q2.cost_usd,
                    delay_days=later.answer_day(t) - t, kind="question")
    l1 = J.lik(q1.latent, q1.reliability, q1.id)
    l2 = J.lik(q2.latent, q2.reliability, q2.id)
    J._lik[pseudo.id] = np.einsum("as,bs->abs", l1, l2).reshape(-1, l1.shape[1])
    best = None
    for A0, R in J.ask_options(pseudo, t, 0, ()):
        r = J.ask(pseudo, t, 0, (), J.p, 0.0, (pseudo,), 1, A0, R)
        if r is not None and (best is None or r[0] < best - EPS):
            best = r[0]
    single = max(evals[q1.id]["net"], evals[q2.id]["net"])
    net = act_v - best if best is not None else None
    return {"question_ids": [q1.id, q2.id], "Q_act": _r2(act_v), "Q_ask": _r2(best), "net_value": _r2(net),
            "complementary": bool(net is not None and net > single + EPS)}


def _sequential(J: Joint, q1: Source, q2: Source, t: int) -> Optional[float]:
    """Ask q1 (best A0/R), see the answer, then either act or ask q2 (best A0/R) and act after its answer."""
    best = None
    for A0, R in J.ask_options(q1, t, 0, ()):
        r = J.ask(q1, t, 0, (), J.p, 0.0, (q1, q2), 2, A0, R)
        if r is not None and (best is None or r[0] < best - EPS):
            best = r[0]
    return best


# --------------------------------------------------------------------------- E5 prep: value of one contact


def contact_value(state: ProjectState, item_id: str, milestone: Optional[str] = None,
                  ranking: Optional[dict] = None, delay_cost_usd_per_day: Optional[float] = None,
                  **rank_kw) -> dict:
    """Value of contacting about one item, for the CHASE job (pure; no side effects).

    item_id: a Question id, or a Submittal id (mapped to the questions about the activity it gates; the best one
    counts). `ranking` reuses a rank_questions result; otherwise the milestone (default: the one with a
    delay_cost fact, else the first) and its delay loss (chance.delay_loss_from: rate, cap, steps; or the given
    rate) are used. Returns
        {"could_change_plan": bool, "net_value_usd": float | None, "reason": str, "question_id": str | None,
         "valued": bool, "reason_code": "voi_positive" | "two_step_first" | "no_flip" | "too_late" | "costs_more"
                                        | "not_valued" | "worth_but_not_first"}
    could_change_plan = some answer, arriving in time, changes the best lever set (gross value > 0) or the
    two-step plan asks it first. An item no question models cannot be valued: could_change_plan is True (fail
    closed: never call a contact avoidable without evidence) and valued is False."""
    from cpath.engine import chance  # local: keeps voi importable without the risk engine's optional parts

    qs = [q for q in state.questions if q.id == item_id]
    if not qs:
        sub = next((s for s in state.submittals if s.id == item_id), None)
        if sub is not None:
            qs = [q for q in state.questions if q.latent == sub.gates_activity]
    if not qs:
        return {"could_change_plan": True, "net_value_usd": None, "question_id": None, "valued": False,
                "reason_code": "not_valued",
                "reason": f"no question models {item_id}: its value cannot be computed, so it is not called avoidable"}
    if ranking is None:
        if milestone is None:
            dc = [f.value.get("milestone") for f in state.facts
                  if isinstance(f.value, dict) and f.value.get("kind") == "delay_cost"]
            milestone = dc[0] if dc else state.milestones[0].id
        dl = None
        if delay_cost_usd_per_day is None:
            dl, probs = chance.delay_loss_from(state, None, milestone)
            if dl is None or probs:
                return {"could_change_plan": True, "net_value_usd": None, "question_id": qs[0].id, "valued": False,
                        "reason_code": "not_valued",
                        "reason": "no usable delay cost for " + milestone + (": " + "; ".join(probs) if probs else "")}
            delay_cost_usd_per_day = dl.usd_per_day
        ranking = rank_questions(state, milestone, float(delay_cost_usd_per_day), delay_loss=dl, **rank_kw)
    rows = {r["question_id"]: r for r in ranking.get("ask") or []}
    cand = [rows[q.id] for q in qs if q.id in rows]
    if not cand:
        return {"could_change_plan": True, "net_value_usd": None, "question_id": qs[0].id, "valued": False,
                "reason_code": "not_valued", "reason": f"{qs[0].id} could not be valued by the engine"}
    best = max(cand, key=lambda r: (r.get("two_step_first", False), r["net_value"] or 0.0))
    dc = {d["question_id"]: d for d in ranking.get("dont_chase") or []}
    net = float(best["net_value"] or 0.0)
    if best.get("two_step_first"):
        code, could = "two_step_first", True
        why = (f"{best['question_id']} is the first question of the cheaper two-step plan "
               f"(one-step net value ${net:,.0f})")
    elif net > EPS:
        code, could = "voi_positive", True
        why = f"asking {best['question_id']} lowers expected cost by ${net:,.0f}"
    else:
        d = dc.get(best["question_id"], {})
        code = d.get("reason", "costs_more")
        could = (best.get("gross_value") or 0.0) > EPS
        why = d.get("detail") or f"net value ${net:,.0f}"
    return {"could_change_plan": bool(could), "net_value_usd": net, "question_id": best["question_id"],
            "valued": True, "reason_code": code, "reason": why}
