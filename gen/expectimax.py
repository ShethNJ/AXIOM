"""Exact finite-horizon expectimax for small act / ask / reserve / wait problems (independent reference).

The reference policy sees exactly what an online agent sees (no peeking at the hidden state): the day, what it
has bought, reserved and asked, and the answers that have arrived. The hindsight oracle (which knows the
hidden state at day 0) is computed separately and must only be reported as a lower bound.

Problem format (plain dict, JSON-able except the optional callable "finish_fn"):

    {
      "states": ["slow", "fast"],          # hidden outcomes (use the joint space if there are several latents)
      "prior": [0.4, 0.6],                 # P(state), sums to 1
      "horizon": 5,                        # decisions on days 0 .. horizon-1; the plan is locked on day `horizon`
      "required_day": 100,                 # milestone deadline
      "delay_cost_per_day": 10000.0,       # loss L = delay_cost_per_day * max(0, finish - required_day)
      "finish": {"slow": 110, "fast": 100},  # finish day per state with no levers
      "levers": [{
          "id": "EXP",
          "cost": 14000.0,                 # price; "cost_schedule": [[from_day, cost], ...] overrides from that day
          "valid_until": 1,                # last day it can be bought (None = always)
          "gain": 10,                      # days removed from the finish; or {"slow": 10, "fast": 0}
          "reservation": {"cost": 2000.0, "hold_days": 2},   # optional: pay on day t (sunk) to keep it
                                           # buyable until day t + hold_days, at the price of the day bought
          "excludes": [],                  # mutually exclusive lever ids
      }],
      "questions": [{
          "id": "Q1", "cost": 1000.0,
          "delay": 2,                      # asked on day t, the answer is observed on day t + delay (delay >= 1)
          "reliability": None,             # P(answer j | state i) matrix; None = perfect (answer = state index)
      }],
      # optional, overrides finish/gain: "finish_table": {"": {...}, "A+B": {state: day}} keyed by '+'-joined
      # sorted lever ids, or "finish_fn": callable(state, frozenset(lever_ids)) -> finish day.
    }

Timing on day t: answers due on day t are observed first; then the agent may in one step buy any compatible
set of buyable levers, reserve any reservable levers (lever open on day t and not yet reserved or bought),
and ask any not-yet-asked questions (each question once); then the day advances. Lever gains are additive
in the default model ("finish" minus the sum of gains). Answers of different questions are conditionally
independent given the state.
"""
from __future__ import annotations

import itertools
from functools import lru_cache
from typing import Callable, Optional

EPS = 1e-12


class _Model:
    def __init__(self, problem: dict, prior: Optional[list[float]] = None):
        self.p = problem
        self.states = list(problem["states"])
        self.prior = list(prior if prior is not None else problem["prior"])
        if abs(sum(self.prior) - 1) > 1e-9:
            raise ValueError("prior must sum to 1")
        self.H = int(problem["horizon"])
        self.req = problem["required_day"]
        self.rate = float(problem["delay_cost_per_day"])
        self.levers = {lv["id"]: lv for lv in problem.get("levers", [])}
        self.questions = {q["id"]: q for q in problem.get("questions", [])}
        for q in self.questions.values():
            if int(q["delay"]) < 1:
                raise ValueError("question delay must be >= 1 day")
            R = q.get("reliability")
            if R is not None and len(R) != len(self.states):
                raise ValueError(f"{q['id']}: reliability needs one row per state")

    # ---- primitives
    def price(self, lid: str, day: int) -> float:
        lv = self.levers[lid]
        price = float(lv["cost"])
        for from_day, cost in sorted(lv.get("cost_schedule") or [], key=lambda e: e[0]):
            if from_day <= day:
                price = float(cost)
        return price

    def open_on(self, lid: str, day: int) -> bool:
        v = self.levers[lid].get("valid_until")
        return v is None or day <= v

    def finish(self, si: int, bought: frozenset) -> float:
        s = self.states[si]
        if "finish_fn" in self.p:
            return self.p["finish_fn"](s, bought)
        if "finish_table" in self.p:
            return self.p["finish_table"]["+".join(sorted(bought))][s]
        f = self.p["finish"][s]
        for lid in bought:
            g = self.levers[lid].get("gain", 0)
            f -= g[s] if isinstance(g, dict) else g
        return f

    def loss(self, si: int, bought: frozenset) -> float:
        return self.rate * max(0.0, self.finish(si, bought) - self.req)

    def lik(self, qid: str, si: int, y: int) -> float:
        R = self.questions[qid].get("reliability")
        return (1.0 if si == y else 0.0) if R is None else float(R[si][y])

    def n_answers(self, qid: str) -> int:
        R = self.questions[qid].get("reliability")
        return len(self.states) if R is None else len(R[0])

    def posterior(self, answers: tuple) -> list[float]:
        w = []
        for si, p0 in enumerate(self.prior):
            x = p0
            for qid, y in answers:
                x *= self.lik(qid, si, y)
            w.append(x)
        z = sum(w)
        return [x / z for x in w] if z > EPS else w

    def compatible(self, ids) -> bool:
        s = set(ids)
        return not any(x in s for lid in s for x in (self.levers[lid].get("excludes") or []))

    # ---- action enumeration on day t for an information state
    def actions(self, t: int, bought: frozenset, res: tuple, asked: frozenset):
        held = dict(res)
        buyable = [lid for lid in sorted(self.levers) if lid not in bought
                   and (self.open_on(lid, t) or held.get(lid, -1) >= t)]
        reservable = [lid for lid in sorted(self.levers) if lid not in bought and lid not in held
                      and self.levers[lid].get("reservation") and self.open_on(lid, t)]
        askable = [q for q in sorted(self.questions) if q not in asked]
        for nb in range(len(buyable) + 1):
            for B in itertools.combinations(buyable, nb):
                if not self.compatible(set(B) | bought):
                    continue
                rest = [r for r in reservable if r not in B]
                for nr in range(len(rest) + 1):
                    for Rv in itertools.combinations(rest, nr):
                        for nq in range(len(askable) + 1):
                            for Q in itertools.combinations(askable, nq):
                                yield (B, Rv, Q)

    def action_cost(self, t: int, a) -> float:
        B, Rv, Q = a
        return (sum(self.price(l, t) for l in B) + sum(float(self.levers[l]["reservation"]["cost"]) for l in Rv)
                + sum(float(self.questions[q]["cost"]) for q in Q))

    def step(self, t: int, info: tuple, a):
        """Apply action a on day t; return the list of (probability, next_info) after observing day t+1."""
        bought, res, asked, pending, answers = info
        B, Rv, Q = a
        bought2 = bought | frozenset(B)
        held = dict(res)
        for lid in Rv:
            held[lid] = t + int(self.levers[lid]["reservation"]["hold_days"])
        res2 = tuple(sorted(held.items()))
        asked2 = asked | frozenset(Q)
        pend2 = tuple(sorted(pending + tuple((q, t + int(self.questions[q]["delay"])) for q in Q)))
        due = [q for q, d in pend2 if d == t + 1]
        still = tuple(e for e in pend2 if e[1] != t + 1)
        if not due:
            return [(1.0, (bought2, res2, asked2, still, answers))]
        post = self.posterior(answers)
        out = []
        for ys in itertools.product(*[range(self.n_answers(q)) for q in due]):
            pr = 0.0
            for si, ps in enumerate(post):
                x = ps
                for q, y in zip(due, ys):
                    x *= self.lik(q, si, y)
                pr += x
            if pr > EPS:
                out.append((pr, (bought2, res2, asked2, still, tuple(sorted(answers + tuple(zip(due, ys)))))))
        return out

    def terminal(self, info: tuple) -> float:
        bought, _, _, _, answers = info
        return sum(p * self.loss(si, bought) for si, p in enumerate(self.posterior(answers)))


ROOT = (frozenset(), (), frozenset(), (), ())


def _solver(m: _Model):
    @lru_cache(maxsize=None)
    def V(t: int, info: tuple) -> float:
        if t >= m.H:
            return m.terminal(info)
        return min(Q(t, info, a) for a in m.actions(t, info[0], info[1], info[2]))

    def Q(t: int, info: tuple, a) -> float:
        return m.action_cost(t, a) + sum(p * V(t + 1, nxt) for p, nxt in m.step(t, info, a))

    return V, Q


def value(problem: dict, prior: Optional[list[float]] = None) -> float:
    """Optimal expected total cost (lever + reservation + question spend + delay loss), online information."""
    m = _Model(problem, prior)
    V, _ = _solver(m)
    return V(0, ROOT)


def _fmt(a) -> dict:
    B, Rv, Q = a
    return {"buy": list(B), "reserve": list(Rv), "ask": list(Q)}


def solve(problem: dict) -> dict:
    """Optimal value, best first action, and the KICKOFF v5 §5 quantities on day 0.

    act      = min over lever sets A of c_A(0) + E[L | A]   (commit now, no further information)
    nothing  = E[L | no levers]
    wait     = first action empty, optimal afterwards
    ask[q]   = {"alone": ask q only on day 0 then optimal; "best": best day-0 action that asks q (with any A0, R)}
    net_value[q] = act - ask[q]["best"]   (> 0: worth asking)
    hindsight = sum_s P(s) * optimal value when s is known on day 0 (lower bound; report separately)
    """
    m = _Model(problem)
    V, Q = _solver(m)
    v = V(0, ROOT)
    first = [(Q(0, ROOT, a), a) for a in m.actions(0, frozenset(), (), frozenset())]
    first.sort(key=lambda e: (e[0] + 0.0, len(e[1][0]) + len(e[1][1]) + len(e[1][2])))
    nothing = m.terminal(ROOT)
    act = nothing
    act_set: tuple = ()
    for v_a, a in first:
        B, Rv, Qs = a
        if Rv or Qs:
            continue
        static = m.action_cost(0, a) + sum(m.prior[si] * m.loss(si, frozenset(B)) for si in range(len(m.states)))
        if static < act - 1e-9:
            act, act_set = static, B
    asks = {}
    for qid in sorted(m.questions):
        alone = Q(0, ROOT, ((), (), (qid,)))
        best_v, best_a = min(((x, a) for x, a in first if qid in a[2]), key=lambda e: e[0])
        asks[qid] = {"alone": alone, "best": best_v, "best_action": _fmt(best_a)}
    wait = Q(0, ROOT, ((), (), ()))
    return {"value": v, "first_action": _fmt(first[0][1]), "act": act, "act_levers": list(act_set),
            "nothing": nothing, "wait": wait, "ask": asks,
            "net_value": {q: act - a["best"] for q, a in asks.items()},
            "hindsight": hindsight_value(problem)}


def hindsight_value(problem: dict) -> float:
    """Clairvoyant lower bound: the state is revealed for free on day 0. Never compare it as a policy."""
    n = len(problem["states"])
    total = 0.0
    for si, p in enumerate(problem["prior"]):
        if p > 0:
            total += p * value(problem, prior=[1.0 if j == si else 0.0 for j in range(n)])
    return total


def evaluate_policy(problem: dict, policy: Callable[[int, dict], dict]) -> float:
    """Exact expected cost of an online policy under the same information and timing.

    policy(day, obs) -> {"buy": [...], "reserve": [...], "ask": [...]} where obs has keys bought, reserved
    ({lever: hold_until}), asked, answers ({question: answer index}). Illegal actions raise ValueError.
    """
    m = _Model(problem)

    @lru_cache(maxsize=None)
    def W(t: int, info: tuple) -> float:
        if t >= m.H:
            return m.terminal(info)
        bought, res, asked, _, answers = info
        obs = {"bought": sorted(bought), "reserved": dict(res), "asked": sorted(asked), "answers": dict(answers)}
        d = policy(t, obs)
        a = (tuple(sorted(d.get("buy", []))), tuple(sorted(d.get("reserve", []))), tuple(sorted(d.get("ask", []))))
        if a not in set(m.actions(t, bought, res, asked)):
            raise ValueError(f"illegal action on day {t}: {d}")
        return m.action_cost(t, a) + sum(p * W(t + 1, nxt) for p, nxt in m.step(t, info, a))

    return W(0, ROOT)


def problem_from_project(project: dict, milestone_id: str, horizon: int,
                         delay_cost_per_day: Optional[float] = None) -> dict:
    """Build an expectimax problem from a RAW project dict (INTERFACES conventions, small instances only).

    Hidden state = joint outcome of every activity with duration.outcomes, times every factor fact
    (value.kind == "factor": active with p_active, adds shift[activity] days when active). Activities are
    independent given the factors. A question on activity X reveals X's outcome index through its reliability
    matrix (None = perfect). Finish per state and lever set comes from gen.oracle with the realised durations.
    Day t of the problem = project day today + t (expiries, price schedules and reservations are shifted).
    The delay cost defaults to the milestone's delay_cost fact.
    """
    from gen import oracle as orc

    today = int(project.get("today", 0))
    m = next(x for x in project["milestones"] if x["id"] == milestone_id)
    facts = [f["value"] for f in project.get("facts", []) if isinstance(f.get("value"), dict)]
    if delay_cost_per_day is None:
        dc = [v for v in facts if v.get("kind") == "delay_cost" and v.get("milestone") == milestone_id]
        if not dc:
            raise ValueError("no delay cost known for the milestone (needs_human)")
        delay_cost_per_day = float(dc[0]["usd_per_day"])
    factors = [v for v in facts if v.get("kind") == "factor"]
    unc = [a for a in project["activities"] if a["duration"].get("outcomes")]
    axes = [[(True, f["p_active"]), (False, 1 - f["p_active"])] for f in factors]
    axes += [list(zip(range(len(a["duration"]["outcomes"])), a["duration"]["probs"])) for a in unc]
    states, prior, durs = [], [], []
    for combo in itertools.product(*axes):
        p = 1.0
        for _, q in combo:
            p *= q
        if p <= 0:
            continue
        nf = len(factors)
        d = {a["id"]: a["duration"]["outcomes"][combo[nf + k][0]] for k, a in enumerate(unc)}
        for f, (active, _) in zip(factors, combo[:nf]):
            if active:
                for aid, add in f.get("shift", {}).items():
                    d[aid] = d.get(aid, next(x for x in project["activities"] if x["id"] == aid)["duration"]
                                   ["nominal_days"]) + add
        states.append("|".join(f"{a['id']}={combo[nf + k][0]}" for k, a in enumerate(unc))
                      + "".join(f"|{f['name']}={'on' if c[0] else 'off'}" for f, c in zip(factors, combo[:nf])))
        prior.append(p)
        durs.append((d, {a["id"]: combo[nf + k][0] for k, a in enumerate(unc)}))
    idx = {s: i for i, s in enumerate(states)}
    cache: dict = {}

    def finish_fn(state: str, bought: frozenset) -> int:
        key = (state, bought)
        if key not in cache:
            p2 = orc.copy.deepcopy(project)
            for a in p2["activities"]:
                if a["id"] in durs[idx[state]][0]:
                    a["duration"]["nominal_days"] = int(durs[idx[state]][0][a["id"]])
            cache[key] = orc.milestone_finish(orc.apply_levers(p2, sorted(bought)), milestone_id)
        return cache[key]

    levers = []
    for lv in project.get("levers", []):
        v = lv.get("valid_until_day")
        if v is not None and v < today:
            continue
        e = {"id": lv["id"], "cost": orc.lever_price(lv, today), "valid_until": None if v is None else v - today,
             "cost_schedule": [[max(0, d0 - today), c] for d0, c in (lv.get("cost_schedule") or []) if d0 > today],
             "excludes": list(lv.get("excludes") or [])}
        if lv.get("reservation"):
            e["reservation"] = {"cost": float(lv["reservation"]["cost_usd"]),
                                "hold_days": int(lv["reservation"]["hold_days"])}
        levers.append(e)
    questions = []
    for q in project.get("questions", []):
        R = q.get("reliability")
        n_out = len(next(a for a in unc if a["id"] == q["latent"])["duration"]["outcomes"])
        rows = []
        for i in range(len(states)):
            o = durs[i][1][q["latent"]]
            rows.append(list(R[o]) if R is not None else [1.0 if j == o else 0.0 for j in range(n_out)])
        questions.append({"id": q["id"], "cost": float(q["cost_usd"]), "delay": int(q["delay_days"]),
                          "reliability": rows})
    return {"states": states, "prior": prior, "horizon": horizon, "required_day": int(m["required_day"]),
            "delay_cost_per_day": float(delay_cost_per_day), "finish_fn": finish_fn, "levers": levers,
            "questions": questions}


def kickoff_example(valid_until: int = 1, delay: int = 1, reservation: Optional[dict] = None,
                    horizon: int = 5) -> dict:
    """KICKOFF v5 §5 worked example: P(expedite needed) = 0.4, expedite $14k, miss $100k, ask $1k."""
    lever = {"id": "EXPEDITE", "cost": 14000.0, "valid_until": valid_until, "gain": 10}
    if reservation:
        lever["reservation"] = reservation
    return {"states": ["needed", "not_needed"], "prior": [0.4, 0.6], "horizon": horizon, "required_day": 100,
            "delay_cost_per_day": 10000.0, "finish": {"needed": 110, "not_needed": 100}, "levers": [lever],
            "questions": [{"id": "ASK", "cost": 1000.0, "delay": delay, "reliability": None}]}
