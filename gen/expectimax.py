"""Exact finite-horizon expectimax for small act / ask / reserve / wait problems (independent reference).

The reference policy sees exactly what an online agent sees in gen.simulator (no peeking at the hidden state):
the epoch, what it has bought, reserved and asked, and the answers and scheduled events observed so far. It uses
the simulator's own timing, pricing and legality rules (imported from gen.simulator), so "same observations,
same actions, same timing" holds by construction. The hindsight value (hidden state revealed for free before the
first epoch) is a lower bound only and is reported separately, never as a policy.

Two input forms:

1. An INSTANCE (see gen.simulator): compiled by `from_instance`. Size limits for exact solution (checked):
   <= 6 decision epochs, <= 3 questions, <= 4 levers, <= 3 outcomes per latent.

2. An ABSTRACT PROBLEM (plain dict; used for hand cases):

    {
      "states": ["slow", "fast"],          # hidden states (joint space if there are several latents)
      "prior": [0.4, 0.6],
      "epochs": [0, 1, 2, 3, 4],           # decision days; or "horizon": H meaning epochs 0 .. H-1
      "required_day": 100,
      "delay_cost_per_day": 10000.0,       # loss = rate * max(0, finish - required_day)
      "finish": {"slow": 110, "fast": 100},  # finish per state without levers (gains are additive), or
                                           # "finish_table": {"A+B": {state: day}} or "finish_fn": f(state, frozenset)
      "levers": [{"id": "EXP", "cost": 14000.0, "cost_schedule": [[from_day, cost]], "valid_until": 1,
                  "gain": 10 or {state: days}, "reservation": {"cost": 2000.0, "hold_days": 2}, "excludes": []}],
      "questions": [{"id": "Q1", "cost": 1000.0, "delay": 2, "reliability": None}],
                                           # reliability[state][answer]; None = perfect (answer = state index)
      "events": [{"id": "E1", "day": 3, "reliability": None}],   # optional scheduled free signals
    }

Action pruning inside the solver removes only dominated actions (all costs are >= 0): asking a question whose
answer would arrive after the last epoch, and a reservation that would not keep the lever buyable at any later
epoch at which it is otherwise closed. Policies under evaluation may still take those actions.
"""
from __future__ import annotations

import copy
import itertools
from functools import lru_cache
from typing import Callable, Optional

from gen import oracle as orc
from gen import simulator as sim

EPS = 1e-12
LIMITS = {"epochs": 6, "questions": 3, "levers": 4, "outcomes": 3}


# --------------------------------------------------------------------------- compiled model


class Model:
    def __init__(self, problem: dict, prior: Optional[list[float]] = None):
        self.p = problem
        self.states = list(problem["states"])
        self.prior = list(prior if prior is not None else problem["prior"])
        if abs(sum(self.prior) - 1) > 1e-9:
            raise ValueError("prior must sum to 1")
        self.epochs = [int(e) for e in problem["epochs"]] if "epochs" in problem else list(range(int(problem["horizon"])))
        self.req = problem["required_day"]
        self.rate = float(problem["delay_cost_per_day"])
        self.levers = {lv["id"]: lv for lv in problem.get("levers", [])}
        self.questions = {q["id"]: q for q in problem.get("questions", [])}
        self.events = {e["id"]: e for e in problem.get("events", [])}
        self.sources = {**self.questions, **self.events}
        for s in self.sources.values():
            R = s.get("reliability")
            if R is not None and len(R) != len(self.states):
                raise ValueError(f"{s['id']}: reliability needs one row per state")
        for q in self.questions.values():
            sim.question_delay(q)  # validates delay >= 1
        self._loss: dict = {}
        self._post: dict = {}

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
        k = (si, bought)
        if k not in self._loss:
            self._loss[k] = self.rate * max(0.0, self.finish(si, bought) - self.req)
        return self._loss[k]

    def lik(self, sid: str, si: int, y: int) -> float:
        R = self.sources[sid].get("reliability")
        return (1.0 if si == y else 0.0) if R is None else float(R[si][y])

    def n_answers(self, sid: str) -> int:
        R = self.sources[sid].get("reliability")
        return len(self.states) if R is None else len(R[0])

    def posterior(self, evidence: tuple) -> list[float]:
        if evidence not in self._post:
            w = []
            for si, p0 in enumerate(self.prior):
                x = p0
                for sid, y in evidence:
                    x *= self.lik(sid, si, y)
                w.append(x)
            z = sum(w)
            self._post[evidence] = [x / z for x in w] if z > EPS else w
        return self._post[evidence]

    def expected_loss(self, evidence: tuple, bought: frozenset) -> float:
        return sum(p * self.loss(si, bought) for si, p in enumerate(self.posterior(evidence)) if p > 0)

    # info = (bought frozenset, holds tuple((lever, until)), asked tuple((q, due or -1 once observed)), evidence)
    def reveal(self, k: int, info: tuple) -> list[tuple[float, tuple]]:
        """Observations made on entering epoch k: answers due and events scheduled on or before its day."""
        bought, holds, asked, evidence = info
        day = self.epochs[k]
        seen = {sid for sid, _ in evidence}
        due = [q for q, d in asked if d != -1 and d <= day]
        due += [e for e, ev in sorted(self.events.items()) if e not in seen and int(ev["day"]) <= day]
        if not due:
            return [(1.0, info)]
        asked2 = tuple(sorted((q, -1 if q in due else d) for q, d in asked))
        post = self.posterior(evidence)
        out = []
        for ys in itertools.product(*[range(self.n_answers(s)) for s in due]):
            pr = 0.0
            for si, ps in enumerate(post):
                if ps > 0:
                    x = ps
                    for s, y in zip(due, ys):
                        x *= self.lik(s, si, y)
                    pr += x
            if pr > EPS:
                out.append((pr, (bought, holds, asked2, tuple(sorted(evidence + tuple(zip(due, ys)))))))
        return out

    def candidate_actions(self, k: int, info: tuple):
        bought, holds, asked, _ = info
        day, last = self.epochs[k], self.epochs[-1]
        hd = dict(holds)
        for a in sim.legal_actions(self.levers, self.questions, day, bought, hd, [q for q, _ in asked]):
            B, R, Q = a
            if any(day + sim.question_delay(self.questions[q]) > last for q in Q):
                continue
            if any(not any(e > day and not sim.lever_open(self.levers[l], e)
                           and e <= day + sim.reservation(self.levers[l])[1] for e in self.epochs) for l in R):
                continue
            yield a

    def apply(self, k: int, info: tuple, a) -> tuple:
        bought, holds, asked, evidence = info
        B, R, Q = a
        day = self.epochs[k]
        hd = dict(holds)
        for l in R:
            hd[l] = day + sim.reservation(self.levers[l])[1]
        asked2 = tuple(sorted(asked + tuple((q, day + sim.question_delay(self.questions[q])) for q in Q)))
        return (bought | frozenset(B), tuple(sorted(hd.items())), asked2, evidence)

    def cost(self, k: int, a) -> float:
        return sum(sim.action_cost(self.levers, self.questions, self.epochs[k], a))


ROOT = (frozenset(), (), (), ())


class Solver:
    def __init__(self, model: Model):
        self.m = model
        self.K = len(model.epochs)
        self.V_pre = lru_cache(maxsize=None)(self._v_pre)
        self.V_dec = lru_cache(maxsize=None)(self._v_dec)

    def _v_pre(self, k: int, info: tuple) -> float:
        if k >= self.K:
            return self.m.expected_loss(info[3], info[0])
        return sum(p * self.V_dec(k, nxt) for p, nxt in self.m.reveal(k, info))

    def Q(self, k: int, info: tuple, a) -> float:
        return self.m.cost(k, a) + self.V_pre(k + 1, self.m.apply(k, info, a))

    def _v_dec(self, k: int, info: tuple) -> float:
        return min(self.Q(k, info, a) for a in self.m.candidate_actions(k, info))

    def best_action(self, k: int, info: tuple):
        """argmin with a deterministic tie-break: fewest items, then cheapest, then lexicographic."""
        best = None
        for a in self.m.candidate_actions(k, info):
            key = (round(self.Q(k, info, a), 6), sum(len(x) for x in a), round(self.m.cost(k, a), 6), a)
            if best is None or key < best:
                best = key
        return best[3], best[0]


def value(problem: dict, prior: Optional[list[float]] = None) -> float:
    """Optimal expected total cost (levers + reservations + questions + delay loss) with online information."""
    return Solver(Model(problem, prior)).V_pre(0, ROOT)


def _fmt(a) -> dict:
    B, R, Q = a
    return {"buy": list(B), "reserve": list(R), "ask": list(Q)}


def hindsight_value(problem: dict) -> float:
    """Clairvoyant lower bound: the state is revealed for free before the first epoch. Report separately."""
    n = len(problem["states"])
    return sum(p * value(problem, prior=[1.0 if j == si else 0.0 for j in range(n)])
               for si, p in enumerate(problem["prior"]) if p > 0)


def solve(problem: dict) -> dict:
    """Optimal value, best first action, and the KICKOFF v5 §5 quantities at the first epoch.

    act      = min over lever sets A of c_A(t0) + E[L | A]   (commit now, no further information)
    nothing  = E[L | no levers]
    wait     = first action empty, optimal afterwards
    ask[q]   = {"alone": ask q only, then optimal; "best": best first action that asks q (any A0, R)}
    net_value[q] = act - ask[q]["best"]   (> 0: worth asking)
    hindsight = lower bound (state known before the first epoch); never compared as a policy
    The first-action fields are None when events are observed before the first decision.
    """
    m = Model(problem)
    S = Solver(m)
    v = S.V_pre(0, ROOT)
    out = {"value": v, "hindsight": hindsight_value(problem), "nothing": m.expected_loss((), frozenset())}
    root = m.reveal(0, ROOT)
    if len(root) != 1:
        return {**out, "first_action": None, "act": None, "wait": None, "ask": {}, "net_value": {}}
    info = root[0][1]
    a0, _ = S.best_action(0, info)
    legal = list(sim.legal_actions(m.levers, m.questions, m.epochs[0], frozenset(), {}, []))
    act, act_set = out["nothing"], ()
    for a in legal:
        if not a[1] and not a[2]:
            static = m.cost(0, a) + m.expected_loss((), frozenset(a[0]))
            if static < act - 1e-9:
                act, act_set = static, a[0]
    asks = {}
    for q in sorted(m.questions):
        with_q = [(S.Q(0, info, a), a) for a in legal if q in a[2]]
        best_v, best_a = min(with_q, key=lambda e: (round(e[0], 6), sum(len(x) for x in e[1])))
        asks[q] = {"alone": S.Q(0, info, ((), (), (q,))), "best": best_v, "best_action": _fmt(best_a)}
    return {**out, "first_action": _fmt(a0), "act": act, "act_levers": list(act_set),
            "wait": S.Q(0, info, ((), (), ())), "ask": asks,
            "net_value": {q: act - a["best"] for q, a in asks.items()}}


def evaluate_policy(problem: dict, policy: Callable[[int, dict], dict]) -> float:
    """Exact expected cost of an online policy on an abstract problem (same information and timing).

    policy(day, obs) -> {"buy", "reserve", "ask"}; obs has bought, reserved ({lever: hold_until}), asked,
    answers ({source id: answer index}, questions and events). Illegal actions raise ValueError."""
    m = Model(problem)

    @lru_cache(maxsize=None)
    def pre(k: int, info: tuple) -> float:
        if k >= len(m.epochs):
            return m.expected_loss(info[3], info[0])
        return sum(p * dec(k, nxt) for p, nxt in m.reveal(k, info))

    def dec(k: int, info: tuple) -> float:
        bought, holds, asked, evidence = info
        obs = {"bought": sorted(bought), "reserved": dict(holds), "asked": sorted(q for q, _ in asked),
               "answers": dict(evidence)}
        a = sim.normalize_action(policy(m.epochs[k], obs))
        if not sim.is_legal(m.levers, m.questions, m.epochs[k], bought, dict(holds), [q for q, _ in asked], a):
            raise ValueError(f"illegal action on day {m.epochs[k]}: {a}")
        return m.cost(k, a) + pre(k + 1, m.apply(k, info, a))

    return pre(0, ROOT)


# --------------------------------------------------------------------------- instances (gen.simulator format)


def check_limits(instance: dict) -> None:
    p = instance["project"]
    n = {"epochs": len(sim.epochs_of(instance)), "questions": len(p.get("questions", [])),
         "levers": len(p.get("levers", [])),
         "outcomes": max([len(a["duration"]["outcomes"]) for a in orc.uncertain_activities(p)] + [0])}
    over = {k: v for k, v in n.items() if v > LIMITS[k]}
    if over:
        raise ValueError(f"instance exceeds the exact-expectimax limits {LIMITS}: {over}")


def from_instance(instance: dict, model: Optional[dict] = None, enforce_limits: bool = True) -> dict:
    """Compile a simulator instance into an abstract problem over the agent's model (or `model`, e.g. the true
    model, for diagnostics). States = exact scenarios of gen.oracle.scenarios (factors x items)."""
    if enforce_limits:
        check_limits(instance)
    project = instance["project"]
    scen = list(orc.scenarios(project, model))
    net = orc.FastNet(project)
    act = sim.milestone(instance)["activity"]
    states = [str(i) for i in range(len(scen))]
    cache: dict = {}

    def finish_fn(state: str, bought: frozenset) -> int:
        key = (state, bought)
        if key not in cache:
            cache[key] = net.finishes(scen[int(state)][3], sorted(bought))[act]
        return cache[key]

    def rows(src: dict) -> list[list[float]]:
        n = sim._n_outcomes(project, src["latent"])
        return [sim.signal_row(src, k[src["latent"]], n) for _, k, _, _ in scen]

    return {"states": states, "prior": [s[0] for s in scen], "epochs": sim.epochs_of(instance),
            "required_day": int(sim.milestone(instance)["required_day"]),
            "delay_cost_per_day": sim.delay_cost(instance), "finish_fn": finish_fn,
            "levers": [copy.deepcopy(lv) for lv in project.get("levers", [])],
            "questions": [dict(q, reliability=rows(q)) for q in project.get("questions", [])],
            "events": [dict(e, reliability=rows(e)) for e in instance.get("events", [])],
            "scenarios": scen}


def _info_from_obs(m: Model, obs: dict) -> tuple:
    asked = tuple(sorted((q, -1 if q in obs["answers"] else obs["pending"][q]) for q in obs["asked"]))
    evidence = tuple(sorted(list(obs["answers"].items()) + list(obs["events"].items())))
    return (frozenset(obs["bought"]), tuple(sorted(obs["reserved"].items())), asked, evidence)


class ExpectimaxPolicy:
    """The exact reference policy for gen.simulator: optimal under the agent's model, observations only."""

    def __init__(self, instance: dict, enforce_limits: bool = True):
        self.problem = from_instance(instance, enforce_limits=enforce_limits)
        self.model = Model(self.problem)
        self.solver = Solver(self.model)

    def __call__(self, obs: dict) -> dict:
        a, _ = self.solver.best_action(obs["epoch"], _info_from_obs(self.model, obs))
        return _fmt(a)

    def value(self) -> float:
        return self.solver.V_pre(0, ROOT)


_SHARED: dict = {}


def expectimax_policy(instance: dict) -> ExpectimaxPolicy:
    """Policy factory for gen.simulator.simulate; the solved tree is shared across worlds of one instance."""
    key = id(instance)
    if key not in _SHARED or _SHARED[key][0] is not instance:
        _SHARED.clear()
        _SHARED[key] = (instance, ExpectimaxPolicy(instance))
    return _SHARED[key][1]


def instance_value(instance: dict) -> dict:
    """Exact optimal expected cost and the hindsight lower bound (reported separately) for an instance."""
    prob = from_instance(instance)
    return {"expectimax": value(prob), "hindsight": hindsight_value(prob)}


# --------------------------------------------------------------------------- greedy one-step (KICKOFF v5 §5 rule)


class GreedyOneStep:
    """Independent re-implementation of the one-step lookahead rule, for comparison with expectimax.

    At each epoch: Q_act = best static set now; Q_ask(q, A0, R) = ask ONE question q (with commitments A0 and
    reservations R), observe everything that arrives by the first epoch at or after q's answer, then commit to
    the best static set there; Q_wait = do nothing now, observe what arrives by the next epoch, then commit.
    Takes the minimum (ties: act, then wait, then ask). Re-plans at every epoch."""

    def __init__(self, instance: dict, enforce_limits: bool = True):
        self.problem = from_instance(instance, enforce_limits=enforce_limits)
        self.m = Model(self.problem)

    def _commit_value(self, k: int, info: tuple) -> float:
        bought, holds, asked, evidence = info
        day = self.m.epochs[k]
        hd = dict(holds)
        cand = [l for l in sorted(self.m.levers) if l not in bought and sim.buyable(self.m.levers[l], day, hd)]
        best = self.m.expected_loss(evidence, bought)
        for r in range(1, len(cand) + 1):
            for A in itertools.combinations(cand, r):
                if sim.compatible(self.m.levers, set(A) | bought):
                    best = min(best, sum(sim.lever_price(self.m.levers[l], day) for l in A)
                               + self.m.expected_loss(evidence, bought | frozenset(A)))
        return best

    def _after(self, k_obs: int, info: tuple) -> float:
        return sum(p * self._commit_value(k_obs, nxt) for p, nxt in self.m.reveal(k_obs, info))

    def __call__(self, obs: dict) -> dict:
        m, k = self.m, obs["epoch"]
        info = _info_from_obs(m, obs)
        day = m.epochs[k]
        options = []
        best_act, act_v = None, None
        for a in m.candidate_actions(k, info):
            if not a[1] and not a[2]:
                v = m.cost(k, a) + m.expected_loss(info[3], info[0] | frozenset(a[0]))
                if act_v is None or v < act_v - 1e-9:
                    best_act, act_v = a, v
        options.append((round(act_v, 6), 0, best_act))
        if k + 1 < len(m.epochs):
            options.append((round(self._after(k + 1, m.apply(k, info, ((), (), ()))), 6), 1, ((), (), ())))
        for a in m.candidate_actions(k, info):
            if len(a[2]) != 1:
                continue
            due = day + sim.question_delay(m.questions[a[2][0]])
            k_obs = next(j for j, e in enumerate(m.epochs) if e >= due)
            v = m.cost(k, a) + self._after(k_obs, m.apply(k, info, a))
            options.append((round(v, 6), 2, a))
        options.sort(key=lambda o: (o[0], o[1], sum(len(x) for x in o[2]), o[2]))
        return _fmt(options[0][2])


# --------------------------------------------------------------------------- convenience


def problem_from_project(project: dict, milestone_id: str, horizon: int,
                         delay_cost_per_day: Optional[float] = None) -> dict:
    """Abstract problem from a raw project with decision epochs today .. today + horizon - 1 (no size limits)."""
    inst = {"project": project, "milestone": milestone_id, "horizon": horizon,
            "delay_cost_per_day": delay_cost_per_day}
    return from_instance(inst, enforce_limits=False)


def kickoff_example(valid_until: int = 1, delay: int = 1, reservation: Optional[dict] = None,
                    horizon: int = 5) -> dict:
    """KICKOFF v5 §5 worked example: P(expedite needed) = 0.4, expedite $14k, miss $100k, ask $1k."""
    lever = {"id": "EXPEDITE", "cost": 14000.0, "valid_until": valid_until, "gain": 10}
    if reservation:
        lever["reservation"] = reservation
    return {"states": ["needed", "not_needed"], "prior": [0.4, 0.6], "horizon": horizon, "required_day": 100,
            "delay_cost_per_day": 10000.0, "finish": {"needed": 110, "not_needed": 100}, "levers": [lever],
            "questions": [{"id": "ASK", "cost": 1000.0, "delay": delay, "reliability": None}]}


def case_tags(instance: dict) -> dict:
    """Labels for benchmark case mixes (C5): what the exact policy does first, and the reference values.

    first_action_kind: act-now | ask | act+ask | reserve+ask | reserve | wait | no-intervention
    greedy_gap = exact value of GreedyOneStep - expectimax (> 0: greedy information acquisition suboptimal)
    evpi = expectimax - hindsight (value of free perfect information; 0 = nothing left to learn)."""
    pol = ExpectimaxPolicy(instance)
    prob = pol.problem
    v = pol.value()
    hs = hindsight_value(prob)
    greedy = sim.evaluate_exact(instance, lambda inst: GreedyOneStep(inst))
    m = pol.model
    nothing = m.expected_loss((), frozenset())
    root = m.reveal(0, ROOT)
    kind = None
    if len(root) == 1:
        B, R, Q = pol.solver.best_action(0, root[0][1])[0]
        if R:
            kind = "reserve+ask" if Q else "reserve"
        elif Q:
            kind = "act+ask" if B else "ask"
        elif B:
            kind = "act-now"
        else:
            kind = "wait" if v < nothing - 1e-6 else "no-intervention"
    return {"first_action_kind": kind, "expectimax": v, "hindsight": hs, "greedy_one_step": greedy,
            "greedy_gap": greedy - v, "evpi": v - hs, "do_nothing": nothing}
