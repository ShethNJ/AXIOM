"""V2: decision-aware information acquisition (KICKOFF_v5 section 5), one-step lookahead production policy.

At decision day t with belief b the agent compares
    Q_act(b,t)          = min_A [ c_A(t) + E_b[L | A] ]
    Q_ask(b,t,q,A0,R)   = C(q) + c_A0(t) + c_R
                          + E_y[ min_{A ⊇ A0, A ∈ avail(t+τ_q, R)} ( c_{A∖A0}(t+τ_q) + E_{b|y}[L | A] ) ]
    Q_wait(b,t)         = E_events[ Q_act(b', t+Δ) ]   (explicit scheduled update events only, finite horizon)
    net value of q      = Q_act − min_{A0,R} Q_ask(·,q,A0,R)            ("net EVSI"; > 0 ⇒ worth asking)

Belief (documented approximation, "one latent at a time"): the latent of a question is the duration outcome
of ONE activity (Question.latent). Expectations are EXACT enumerations over that activity's outcomes
(Duration.outcomes / probs); every other activity stays at its nominal duration. Pairs of questions
(two-step lookahead, <= 3 questions) enumerate the joint outcomes of their latents the same way.

Imperfect answers: Question.reliability[i][j] = P(answer j | true outcome i) (INTERFACES.md); posterior by Bayes.
Loss L = delay_cost_usd_per_day * max(0, finish_day - required_day). Lever prices/validity/reservations/excludes
follow INTERFACES.md "Levers over time". Reuses cpath.engine.stn (apply_levers, earliest_finish) unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations, product
from typing import Iterable, Optional

import numpy as np

from cpath.engine import stn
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
    """Levers whose target is the milestone activity or one of its predecessors (others cannot move it)."""
    preds: dict[str, list[str]] = {}
    for p in state.precedences:
        preds.setdefault(p.after, []).append(p.before)
    seen, stack = {activity_id}, [activity_id]
    while stack:
        for b in preds.get(stack.pop(), []):
            if b not in seen:
                seen.add(b)
                stack.append(b)
    return [lv for lv in state.levers if lv.target in seen]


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


# --------------------------------------------------------------------------- public API


def rank_questions(state: ProjectState, milestone: str, delay_cost_usd_per_day: float, today: Optional[int] = None,
                   required_day: Optional[int] = None, max_usd: Optional[float] = None,
                   events: Optional[list[dict]] = None, horizon: Optional[int] = None,
                   two_step: bool = True) -> dict:
    """Act / ask / reserve+ask / wait comparison and the ranked questions (INTERFACES.md: cpath.engine.voi)."""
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
