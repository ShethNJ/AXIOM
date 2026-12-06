"""Closed-loop simulator for act / ask / reserve / wait policies (independent of the production package).

INSTANCE (the agent's model; everything in it may be shown to a policy):

    {
      "project": <raw project dict, INTERFACES conventions: activities with duration.outcomes/probs, factor
                  facts, levers (valid_until_day, cost_schedule, reservation {cost_usd, hold_days}, excludes),
                  questions (latent activity, cost_usd, delay_days, reliability[true outcome][answer] or None)>,
      "milestone": "M",
      "epochs": [0, 2, 4],           # decision days (ascending, project days); the plan locks after the last one
      "delay_cost_per_day": 20000.0, # optional; default = the milestone's delay_cost fact
      "events": [{"id": "E1", "day": 3, "latent": "X", "reliability": None}],  # optional scheduled free signals
    }

TRUE MODEL (hidden; never shown to a policy): the same latent structure with a possibly different distribution,
see gen.oracle.scenarios: {"probs": {...}, "factors": [...], "comonotone": rho}. None = the agent's model.

WORLD = one draw of the hidden state: outcome index per uncertain activity, factor states, realised durations, and
the answer every question / event WOULD give in this world ("signals"; drawn from the reliability row of the true
outcome). Signals are drawn up front, so the same seed gives the same worlds and the same answers to every policy
(paired comparison, common random numbers).

TIMING (shared with gen.expectimax, which imports these rules):
- At epoch day t, first every answer with due day <= t and every event with day <= t is observed; then the
  policy returns one action {"buy": [...], "reserve": [...], "ask": [...]}; then time moves to the next epoch.
- A question asked on day t (each question at most once) costs cost_usd and is answered on day t + delay_days.
- A lever is buyable on day t iff (valid_until_day is None or t <= valid_until_day) or it is held by a reservation
  with hold_until >= t; it costs the scheduled price of day t (last cost_schedule entry with from_day <= t, else
  cost_usd). Levers listed in `excludes` (either direction) cannot both be bought.
- A reservation bought on day t (lever open on day t, not bought, not already reserved) costs reservation.cost_usd
  (sunk) and holds the lever until t + hold_days.
- Loss = lever spend + question spend + reservation spend + delay_cost_per_day * max(0, finish - required_day),
  finish = longest path (gen.oracle.FastNet) with the world's durations and the bought levers.

OBSERVATION keys (never hidden state): day, epoch, epochs, is_last_epoch, bought, reserved, asked, pending,
answers, events, spent, offers. See `OBS_KEYS`.
"""
from __future__ import annotations

import copy
import itertools
import math
from typing import Callable, Iterable, Optional

import numpy as np

from gen import oracle as orc

OBS_KEYS = {"day", "epoch", "epochs", "is_last_epoch", "bought", "reserved", "asked", "pending", "answers",
            "events", "spent", "offers"}

# --------------------------------------------------------------------------- shared timing / pricing rules
# Accept both raw field names (cost_usd, valid_until_day, delay_days) and the short abstract names used by
# gen.expectimax problems (cost, valid_until, delay).


def lever_price(lv: dict, day: int) -> float:
    price = float(lv["cost_usd"] if "cost_usd" in lv else lv["cost"])
    for from_day, cost in sorted(lv.get("cost_schedule") or [], key=lambda e: e[0]):
        if from_day <= day:
            price = float(cost)
    return price


def lever_open(lv: dict, day: int) -> bool:
    v = lv["valid_until_day"] if "valid_until_day" in lv else lv.get("valid_until")
    return v is None or day <= v


def reservation(lv: dict) -> Optional[tuple[float, int]]:
    r = lv.get("reservation")
    if not r:
        return None
    return float(r["cost_usd"] if "cost_usd" in r else r["cost"]), int(r["hold_days"])


def question_cost(q: dict) -> float:
    return float(q["cost_usd"] if "cost_usd" in q else q["cost"])


def question_delay(q: dict) -> int:
    d = int(q["delay_days"] if "delay_days" in q else q["delay"])
    if d < 1:
        raise ValueError(f"question {q['id']}: delay must be >= 1 day")
    return d


def buyable(lv: dict, day: int, holds: dict) -> bool:
    return lever_open(lv, day) or holds.get(lv["id"], -math.inf) >= day


def compatible(levers: dict, ids: Iterable[str]) -> bool:
    s = set(ids)
    return not any(x in s for lid in s for x in (levers[lid].get("excludes") or []))


def legal_actions(levers: dict, questions: dict, day: int, bought: frozenset, holds: dict, asked: Iterable[str]):
    """Every legal action on `day` as (buy, reserve, ask) tuples of sorted ids."""
    asked = set(asked)
    can_buy = [l for l in sorted(levers) if l not in bought and buyable(levers[l], day, holds)]
    can_res = [l for l in sorted(levers) if l not in bought and l not in holds and reservation(levers[l])
               and lever_open(levers[l], day)]
    can_ask = [q for q in sorted(questions) if q not in asked]
    for nb in range(len(can_buy) + 1):
        for B in itertools.combinations(can_buy, nb):
            if not compatible(levers, set(B) | set(bought)):
                continue
            rest = [r for r in can_res if r not in B]
            for nr in range(len(rest) + 1):
                for R in itertools.combinations(rest, nr):
                    for nq in range(len(can_ask) + 1):
                        for Q in itertools.combinations(can_ask, nq):
                            yield (B, R, Q)


def action_cost(levers: dict, questions: dict, day: int, action) -> tuple[float, float, float]:
    B, R, Q = action
    return (sum(lever_price(levers[l], day) for l in B), sum(reservation(levers[l])[0] for l in R),
            sum(question_cost(questions[q]) for q in Q))


def normalize_action(a: Optional[dict]) -> tuple:
    a = a or {}
    return (tuple(sorted(set(a.get("buy", ())))), tuple(sorted(set(a.get("reserve", ())))),
            tuple(sorted(set(a.get("ask", ())))))


def is_legal(levers: dict, questions: dict, day: int, bought: frozenset, holds: dict, asked, action) -> bool:
    B, R, Q = action
    asked = set(asked)
    if any(l not in levers or l in bought or not buyable(levers[l], day, holds) for l in B):
        return False
    if not compatible(levers, set(B) | set(bought)):
        return False
    if any(l not in levers or l in bought or l in B or l in holds or not reservation(levers[l])
           or not lever_open(levers[l], day) for l in R):
        return False
    return all(q in questions and q not in asked for q in Q)


# --------------------------------------------------------------------------- instance helpers


def epochs_of(instance: dict) -> list[int]:
    if "epochs" in instance:
        ep = [int(x) for x in instance["epochs"]]
    else:
        t0 = int(instance["project"].get("today", 0))
        ep = list(range(t0, t0 + int(instance["horizon"])))
    if ep != sorted(set(ep)) or not ep:
        raise ValueError("epochs must be a non-empty strictly increasing list of days")
    return ep


def delay_cost(instance: dict) -> float:
    if instance.get("delay_cost_per_day") is not None:
        return float(instance["delay_cost_per_day"])
    for f in instance["project"].get("facts", []):
        v = f.get("value")
        if isinstance(v, dict) and v.get("kind") == "delay_cost" and v.get("milestone") == instance["milestone"]:
            return float(v["usd_per_day"])
    raise ValueError("no delay cost known for the milestone (needs_human)")


def milestone(instance: dict) -> dict:
    return next(m for m in instance["project"]["milestones"] if m["id"] == instance["milestone"])


def levers_of(instance: dict) -> dict:
    return {lv["id"]: lv for lv in instance["project"].get("levers", [])}


def questions_of(instance: dict) -> dict:
    return {q["id"]: q for q in instance["project"].get("questions", [])}


def events_of(instance: dict) -> dict:
    return {e["id"]: e for e in instance.get("events", [])}


def signal_row(source: dict, outcome_index: int, n_outcomes: int) -> list[float]:
    R = source.get("reliability")
    return [1.0 if j == outcome_index else 0.0 for j in range(n_outcomes)] if R is None else list(R[outcome_index])


def _n_outcomes(project: dict, latent: str) -> int:
    a = next(a for a in project["activities"] if a["id"] == latent)
    if not a["duration"].get("outcomes"):
        raise ValueError(f"latent {latent} has no duration outcomes")
    return len(a["duration"]["outcomes"])


# --------------------------------------------------------------------------- worlds


def sample_worlds(instance: dict, n: int, seed: int, true_model: Optional[dict] = None) -> list[dict]:
    """n worlds from the TRUE model (default: the agent's model). Deterministic given (instance, n, seed, model)."""
    project = instance["project"]
    model = true_model or {}
    rng = np.random.default_rng(seed)
    unc = orc.uncertain_activities(project)
    ids = [a["id"] for a in unc]
    probs = {a["id"]: list(model.get("probs", {}).get(a["id"], a["duration"]["probs"])) for a in unc}
    outs = {a["id"]: list(a["duration"]["outcomes"]) for a in unc}
    factors = model.get("factors", orc.factor_defs(project))
    rho = float(model.get("comonotone", 0.0))
    nominal = {a["id"]: orc._duration(a) for a in project["activities"]}
    sources = [(q["id"], q) for q in project.get("questions", [])] + [(e["id"], e) for e in instance.get("events", [])]
    worlds = []
    for w in range(n):
        # fixed draw order: comonotone switch, common u, one u per item, one per factor, one per signal source
        co = rng.random() < rho
        u_common = rng.random()
        u_items = rng.random(len(ids))
        u_fac = rng.random(len(factors))
        u_sig = rng.random(len(sources))
        k = {i: orc._quantile_index(probs[i], u_common if co else u_items[j]) for j, i in enumerate(ids)}
        fstate = {f["name"]: bool(u_fac[j] < f["p_active"]) for j, f in enumerate(factors)}
        d = {i: outs[i][k[i]] for i in ids}
        for f in factors:
            if fstate[f["name"]]:
                for a, add in f.get("shift", {}).items():
                    d[a] = d.get(a, nominal[a]) + int(add)
        sig = {}
        for j, (sid, src) in enumerate(sources):
            row = signal_row(src, k[src["latent"]], _n_outcomes(project, src["latent"]))
            sig[sid] = orc._quantile_index(row, u_sig[j])
        worlds.append({"id": w, "outcome": k, "factors": fstate, "durations": d, "signals": sig})
    return worlds


def exact_worlds(instance: dict, true_model: Optional[dict] = None, cap: int = 200_000) -> list[tuple[float, dict]]:
    """Every (probability, world) of the TRUE model, including every combination of signals."""
    project = instance["project"]
    sources = [(q["id"], q) for q in project.get("questions", [])] + [(e["id"], e) for e in instance.get("events", [])]
    out = []
    for p, k, fstate, d in orc.scenarios(project, true_model):
        rows = [signal_row(src, k[src["latent"]], _n_outcomes(project, src["latent"])) for _, src in sources]
        for ys in itertools.product(*[range(len(r)) for r in rows]):
            ps = p
            for r, y in zip(rows, ys):
                ps *= r[y]
            if ps > 0:
                out.append((ps, {"outcome": k, "factors": fstate, "durations": d,
                                 "signals": {sid: y for (sid, _), y in zip(sources, ys)}}))
                if len(out) > cap:
                    raise ValueError("exact world enumeration exceeds the cap")
    return out


def misspecified_prior(instance: dict, kind: str = "pessimistic", strength: float = 1.0, seed: int = 0) -> dict:
    """A TRUE model whose item marginals differ from the agent's: 'pessimistic' tilts mass to longer outcomes
    (p_k * exp(strength * k / (K-1))), 'optimistic' to shorter, 'random' draws Dirichlet(p * 20 / strength)."""
    rng = np.random.default_rng(seed)
    probs = {}
    for a in orc.uncertain_activities(instance["project"]):
        p = np.array(a["duration"]["probs"], dtype=float)
        K = len(p)
        if kind in ("pessimistic", "optimistic"):
            sgn = 1 if kind == "pessimistic" else -1
            q = p * np.exp(sgn * strength * np.arange(K) / max(1, K - 1))
        elif kind == "random":
            q = rng.dirichlet(np.maximum(p, 1e-3) * 20.0 / max(strength, 1e-6))
        else:
            raise ValueError(kind)
        probs[a["id"]] = list(q / q.sum())
    return {"probs": probs}


def shifted_correlation(instance: dict, rho: float = 0.5, factor_scale: float = 1.0) -> dict:
    """A TRUE model with the agent's marginals but a different dependence: with probability rho all uncertain
    activities move together (comonotone), and every factor's p_active is multiplied by factor_scale (capped)."""
    factors = [dict(f, p_active=min(1.0, f["p_active"] * factor_scale)) for f in orc.factor_defs(instance["project"])]
    return {"comonotone": rho, "factors": factors}


# --------------------------------------------------------------------------- episode


def _observation(day, k, epochs, bought, holds, asked_day, answers, events, spent, levers, questions) -> dict:
    return {"day": day, "epoch": k, "epochs": list(epochs), "is_last_epoch": k == len(epochs) - 1,
            "bought": sorted(bought), "reserved": dict(holds), "asked": sorted(asked_day),
            "pending": {q: asked_day[q] + question_delay(questions[q]) for q in sorted(asked_day) if q not in answers},
            "answers": dict(answers), "events": dict(events), "spent": dict(spent),
            "offers": {l: {"price": lever_price(lv, day), "open": lever_open(lv, day),
                           "buyable": l not in bought and buyable(lv, day, holds),
                           "reservable": bool(reservation(lv)) and l not in bought and l not in holds
                           and lever_open(lv, day)} for l, lv in sorted(levers.items())}}


def run_episode(instance: dict, policy: Callable[[dict], dict], world: dict, on_illegal: str = "raise",
                net: Optional[orc.FastNet] = None) -> dict:
    """Run one policy in one world. on_illegal: 'raise' or 'drop' (an illegal action becomes a no-op, counted)."""
    project = instance["project"]
    epochs = epochs_of(instance)
    levers, questions, events = levers_of(instance), questions_of(instance), events_of(instance)
    m = milestone(instance)
    bought: set = set()
    holds: dict = {}
    asked_day: dict = {}
    answers: dict = {}
    seen_events: dict = {}
    spent = {"levers": 0.0, "reservations": 0.0, "questions": 0.0}
    trace, illegal = [], 0
    for k, day in enumerate(epochs):
        for q, t in asked_day.items():
            if q not in answers and t + question_delay(questions[q]) <= day:
                answers[q] = world["signals"][q]
        for e, ev in events.items():
            if e not in seen_events and int(ev["day"]) <= day:
                seen_events[e] = world["signals"][e]
        obs = _observation(day, k, epochs, bought, holds, asked_day, answers, seen_events, spent, levers, questions)
        act = normalize_action(policy(copy.deepcopy(obs)))
        if not is_legal(levers, questions, day, frozenset(bought), holds, asked_day, act):
            if on_illegal == "raise":
                raise ValueError(f"illegal action on day {day}: {act}")
            illegal += 1
            act = ((), (), ())
        cl, cr, cq = action_cost(levers, questions, day, act)
        spent["levers"] += cl
        spent["reservations"] += cr
        spent["questions"] += cq
        B, R, Q = act
        bought |= set(B)
        for l in R:
            holds[l] = day + reservation(levers[l])[1]
        for q in Q:
            asked_day[q] = day
        trace.append({"day": day, "buy": list(B), "reserve": list(R), "ask": list(Q)})
    net = net or orc.FastNet(project)
    finish = net.finishes(world["durations"], sorted(bought))[m["activity"]]
    late = max(0, finish - int(m["required_day"]))
    loss = delay_cost(instance) * late
    return {"total": spent["levers"] + spent["reservations"] + spent["questions"] + loss, "delay_loss": loss,
            **spent, "finish": finish, "days_late": late, "bought": sorted(bought), "asked": sorted(asked_day),
            "illegal_actions": illegal, "trace": trace}


def simulate(instance: dict, policy_factory: Callable[[dict], Callable], worlds: list[dict],
             on_illegal: str = "raise") -> dict:
    """Run a fresh policy (policy_factory(instance)) in every world; returns per-world results and the mean."""
    net = orc.FastNet(instance["project"])
    res = [run_episode(instance, policy_factory(instance), w, on_illegal, net) for w in worlds]
    tot = np.array([r["total"] for r in res])
    return {"mean": float(tot.mean()), "se": float(tot.std(ddof=1) / math.sqrt(len(tot))) if len(tot) > 1 else 0.0,
            "results": res}


def evaluate_exact(instance: dict, policy_factory: Callable[[dict], Callable], true_model: Optional[dict] = None,
                   on_illegal: str = "raise") -> float:
    """Exact expected total cost of a deterministic policy: every world x signal combination, weighted."""
    net = orc.FastNet(instance["project"])
    return sum(p * run_episode(instance, policy_factory(instance), w, on_illegal, net)["total"]
               for p, w in exact_worlds(instance, true_model))


# --------------------------------------------------------------------------- belief (agent's model) for baselines


class Belief:
    """Exact posterior over the agent's model scenarios given observed answers and events."""

    def __init__(self, instance: dict):
        self.instance = instance
        project = instance["project"]
        self.net = orc.FastNet(project)
        self.act = milestone(instance)["activity"]
        self.req = int(milestone(instance)["required_day"])
        self.rate = delay_cost(instance)
        self.scen = list(orc.scenarios(project))
        self.sources = {**questions_of(instance), **events_of(instance)}
        self._fin: dict = {}

    def weights(self, answers: dict, events: dict) -> list[float]:
        w = []
        for p, k, _, _ in self.scen:
            for sid, y in list(answers.items()) + list(events.items()):
                src = self.sources[sid]
                p *= signal_row(src, k[src["latent"]], _n_outcomes(self.instance["project"], src["latent"]))[y]
            w.append(p)
        z = sum(w)
        if z <= 0:
            raise ValueError("observations are impossible under the agent's model")
        return [x / z for x in w]

    def expected_loss(self, weights: list[float], bought: Iterable[str]) -> float:
        key = tuple(sorted(bought))
        total = 0.0
        for i, (wi, (_, _, _, d)) in enumerate(zip(weights, self.scen)):
            if wi <= 0:
                continue
            fk = (i, key)
            if fk not in self._fin:
                self._fin[fk] = self.net.finishes(d, key)[self.act]
            total += wi * self.rate * max(0, self._fin[fk] - self.req)
        return total

    def marginal(self, weights: list[float], latent: str) -> list[float]:
        n = _n_outcomes(self.instance["project"], latent)
        out = [0.0] * n
        for wi, (_, k, _, _) in zip(weights, self.scen):
            out[k[latent]] += wi
        return out


def best_static_set(instance: dict, belief: Belief, weights: list[float], obs: dict) -> tuple:
    """Lever set (from levers buyable now) minimising price now + posterior expected delay loss."""
    levers = levers_of(instance)
    bought = set(obs["bought"])
    cand = [l for l, o in obs["offers"].items() if o["buyable"]]
    best = None
    for r in range(len(cand) + 1):
        for A in itertools.combinations(cand, r):
            if not compatible(levers, set(A) | bought):
                continue
            v = sum(lever_price(levers[l], obs["day"]) for l in A) + belief.expected_loss(weights, bought | set(A))
            key = (round(v, 6), len(A), A)
            if best is None or key < best[0]:
                best = (key, A, v)
    return best[1], best[2]


# --------------------------------------------------------------------------- baseline policies


def do_nothing(instance: dict):
    return lambda obs: {}


def act_now(instance: dict):
    """Commit at the first epoch to the static best lever set under the prior; never ask."""
    belief = Belief(instance)

    def policy(obs):
        if obs["epoch"] > 0:
            return {}
        A, _ = best_static_set(instance, belief, belief.weights({}, {}), obs)
        return {"buy": list(A)}

    return policy


class _AskThenAct:
    """Shared act rule for the asking baselines: at each epoch compute the posterior static best set A*;
    if no useful answer is still pending, buy A*; otherwise buy only the parts of A* that cannot be bought at the
    next epoch. Never reserves. Subclasses choose which questions to ask."""

    def __init__(self, instance: dict):
        self.instance = instance
        self.belief = Belief(instance)
        self.levers = levers_of(instance)
        self.questions = questions_of(instance)
        self.epochs = epochs_of(instance)

    def useful(self, q: str, day: int) -> bool:
        return day + question_delay(self.questions[q]) <= self.epochs[-1]

    def choose_questions(self, obs, weights) -> list[str]:
        raise NotImplementedError

    def __call__(self, obs):
        weights = self.belief.weights(obs["answers"], obs["events"])
        ask = [q for q in self.choose_questions(obs, weights) if q not in obs["asked"]]
        pending_useful = any(due <= self.epochs[-1] for due in obs["pending"].values()) or any(
            self.useful(q, obs["day"]) for q in ask)
        A, _ = best_static_set(self.instance, self.belief, weights, obs)
        if pending_useful and not obs["is_last_epoch"]:
            nxt = self.epochs[obs["epoch"] + 1]
            A = tuple(l for l in A if not buyable(self.levers[l], nxt, obs["reserved"]))
        return {"buy": list(A), "ask": ask}


class ChaseAll(_AskThenAct):
    """Ask every question at the first epoch."""

    def choose_questions(self, obs, weights):
        return sorted(self.questions) if obs["epoch"] == 0 else []


class MostUncertainFirst(_AskThenAct):
    """One question at a time (when none is pending): the latent with the highest posterior entropy."""

    def choose_questions(self, obs, weights):
        if obs["pending"]:
            return []
        cand = [q for q in sorted(self.questions) if q not in obs["asked"] and self.useful(q, obs["day"])]
        if not cand:
            return []

        def entropy(q):
            m = self.belief.marginal(weights, self.questions[q]["latent"])
            return -sum(p * math.log(p) for p in m if p > 0)

        return [max(cand, key=lambda q: (round(entropy(q), 12), q))]


class CriticalPathFirst(_AskThenAct):
    """One question at a time (when none is pending): the latent with the lowest nominal total float."""

    def __init__(self, instance: dict):
        super().__init__(instance)
        self.tf = orc.total_floats(instance["project"])

    def choose_questions(self, obs, weights):
        if obs["pending"]:
            return []
        cand = [q for q in sorted(self.questions) if q not in obs["asked"] and self.useful(q, obs["day"])]
        if not cand:
            return []
        big = 10 ** 9
        return [min(cand, key=lambda q: (self.tf.get(self.questions[q]["latent"]) if
                                         self.tf.get(self.questions[q]["latent"]) is not None else big, q))]


BASELINES = {"do-nothing": do_nothing, "act-now": act_now, "chase-all": ChaseAll,
             "most-uncertain-first": MostUncertainFirst, "critical-path-first": CriticalPathFirst}


# --------------------------------------------------------------------------- random small instances

def _lever(id, target, effect, cost, valid_until):
    return {"id": id, "name": id, "kind": "shorten", "target": target, "effect_days": effect, "cost_usd": cost,
            "valid_until_day": valid_until, "cost_schedule": None, "reservation": None, "excludes": []}


def _question(id, latent, cost, delay, reliability):
    return {"id": id, "latent": latent, "cost_usd": cost, "delay_days": delay, "owner_role": "synthetic",
            "reliability": reliability}


def random_small_instance(rng, max_questions: int = 2, single_question: bool = False) -> dict:
    """Seeded random instance inside the exact-expectimax limits (synthetic; for tests and policy comparisons).

    rng: random.Random. 1-2 uncertain activities (2-3 outcomes) feeding END, optional factor, 2-3 epochs in
    days 0..4, 1-3 levers (random expiry, price step, reservation, exclusion), 1..max_questions questions
    (perfect or 70 % / 90 % reliable, delay 1-3), optional scheduled event. single_question=True forces one."""
    n_unc = rng.randint(1, 2)
    acts, precs = [], []
    for i in range(n_unc):
        k = rng.randint(2, 3)
        outs = sorted(rng.sample(range(3, 16), k))
        ps = [rng.random() + 0.1 for _ in range(k)]
        acts.append({"id": f"U{i}", "name": f"U{i}", "release_day": 0,
                     "duration": {"nominal_days": outs[0], "outcomes": outs, "probs": [x / sum(ps) for x in ps],
                                  "factors": []}})
    acts.append({"id": "END", "name": "END", "release_day": None, "duration": {"nominal_days": rng.randint(1, 3)}})
    precs = [{"before": a["id"], "after": "END", "lag_days": 0} for a in acts[:-1]]
    facts = []
    if rng.random() < 0.3:
        facts.append({"id": "F", "role": "forecast", "authority": "synthetic",
                      "source": {"doc_id": "SYNTHETIC", "start": 0, "end": 0, "quote": ""},
                      "value": {"kind": "factor", "name": "FX", "p_active": 0.3, "shift": {"U0": rng.randint(1, 4)}}})
    epochs = sorted(rng.sample(range(0, 5), rng.randint(2, 3)))
    levers = []
    for j in range(rng.randint(1, 3)):
        lv = _lever(id=f"L{j}", target=rng.choice([a["id"] for a in acts]), effect=rng.randint(1, 6),
                   cost=500.0 * rng.randint(1, 20), valid_until=rng.choice([None, epochs[0], epochs[-1] - 1]))
        if rng.random() < 0.3:
            lv["cost_schedule"] = [[rng.choice(epochs), 500.0 * rng.randint(1, 20)]]
        if rng.random() < 0.3:
            lv["reservation"] = {"cost_usd": 250.0 * rng.randint(1, 4), "hold_days": rng.randint(1, 4)}
        levers.append(lv)
    if len(levers) >= 2 and rng.random() < 0.3:
        levers[0]["excludes"] = [levers[1]["id"]]
    qs = []
    for j in range(1 if single_question else rng.randint(1, max_questions)):
        lat = acts[rng.randrange(n_unc)]
        n = len(lat["duration"]["outcomes"])
        acc = rng.choice([None, 0.7, 0.9])
        R = None if acc is None else [[acc if a == b else (1 - acc) / (n - 1) for b in range(n)] for a in range(n)]
        qs.append(_question(f"Q{j}", lat["id"], cost=100.0 * rng.randint(1, 20), delay=rng.randint(1, 3),
                           reliability=R))
    total = max(o for a in acts[:-1] for o in a["duration"]["outcomes"]) + acts[-1]["duration"]["nominal_days"]
    events = []
    if rng.random() < 0.25:
        events.append({"id": "E", "day": rng.choice(epochs), "latent": "U0", "reliability": None})
    return {"project": {"today": epochs[0], "activities": acts, "precedences": precs,
                        "milestones": [{"id": "M", "name": "M", "activity": "END",
                                        "required_day": total - rng.randint(0, 8)}],
                        "levers": levers, "questions": qs, "facts": facts},
            "milestone": "M", "epochs": epochs, "delay_cost_per_day": 1000.0 * rng.randint(1, 5), "events": events}


# --------------------------------------------------------------------------- adapter for external agents


def public_view(instance: dict, obs: dict) -> dict:
    """What an external agent (e.g. the production one-step policy, called from bench/) may see on this epoch:
    a project dict as of obs['day'] with bought levers applied and removed, expired levers removed, reserved
    levers' validity extended to their hold, asked questions removed, answers still on their way and future
    scheduled events added as INTERFACES "scheduled_update" facts, and the uncertain activities' outcome
    probabilities replaced by the agent-model POSTERIOR marginals given the answers and events so far (bought
    `shorten` levers shift every outcome, floor 0, see gen.oracle.apply_levers).

    The posterior marginals are exact for the agent's model when items are independent of each other and of the
    factors (the INTERFACES model); the view never contains world data."""
    project = copy.deepcopy(instance["project"])
    day = obs["day"]
    belief = Belief(instance)
    w = belief.weights(obs["answers"], obs["events"])
    for a in orc.uncertain_activities(project):
        a["duration"]["probs"] = belief.marginal(w, a["id"])
    project = orc.apply_levers(project, obs["bought"])
    keep = []
    for lv in project.get("levers", []):
        if lv["id"] in obs["bought"]:
            continue
        if not compatible({**{x["id"]: x for x in instance["project"].get("levers", [])}},
                          set(obs["bought"]) | {lv["id"]}):
            continue  # excluded by a lever already bought
        hold = obs["reserved"].get(lv["id"])
        if hold is not None and hold >= day:
            v = lv.get("valid_until_day")
            lv["valid_until_day"] = None if v is None else max(v, hold)
        if not lever_open(lv, day):
            continue
        keep.append(lv)
    project["levers"] = keep
    questions = {q["id"]: q for q in project.get("questions", [])}
    project["questions"] = [q for q in questions.values() if q["id"] not in obs["asked"]]
    # information already on its way is shown as INTERFACES "scheduled_update" facts: pending answers (due day,
    # the question's reliability) and instance events not yet observed
    upd = [(f"SIM-PENDING-{q}", due, questions[q]["latent"], questions[q].get("reliability"))
           for q, due in sorted(obs["pending"].items())]
    upd += [(f"SIM-EVENT-{e['id']}", int(e["day"]), e["latent"], e.get("reliability"))
            for e in instance.get("events", []) if e["id"] not in obs["events"]]
    for fid, due, latent, R in upd:
        project.setdefault("facts", []).append({
            "id": fid, "role": "forecast", "authority": "simulator",
            "source": {"doc_id": "SIMULATOR", "start": 0, "end": 0, "quote": ""},
            "value": {"kind": "scheduled_update", "day": due, "latent": latent, "reliability": R, "name": fid}})
    project["today"] = day
    return {"project": project, "milestone": instance["milestone"], "delay_cost_per_day": delay_cost(instance),
            "observation": copy.deepcopy(obs)}


def view_policy(decide: Callable[[dict], dict]) -> Callable[[dict], Callable]:
    """Policy factory for an external decision function decide(public_view) -> action dict."""

    def factory(instance: dict):
        return lambda obs: decide(public_view(instance, obs))

    return factory
