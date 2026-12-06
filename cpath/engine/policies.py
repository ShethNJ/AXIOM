"""C5 information-acquisition policies (KICKOFF_v5 §5 policy table, PLAN §4 E4).

Every policy is a decision function `decide(view) -> {"buy": [...], "reserve": [...], "ask": [...]}` over the
PUBLIC VIEW that gen.simulator.public_view(instance, obs) builds (keys: "project" = INTERFACES project dict as of
the decision day with posterior marginals, pending answers and future updates as scheduled_update facts;
"milestone"; "delay_cost_per_day"; "observation" = the simulator observation incl. "epochs" and "offers").
The harness runs them in the closed-loop simulator with `gen.simulator.view_policy(POLICIES[name])`.
This module never imports gen/ (and gen/ never imports cpath).

Policies
- chase-all              ask every question on the first decision day; then the shared act rule.
- most-uncertain-first   one question at a time (none pending): the latent with the highest posterior entropy.
- critical-path-first    one question at a time (none pending): the latent with the lowest nominal total float.
- greedy-net-voi         production engine, one-step rule only (act / ask / reserve+ask / wait / reserve+wait).
- two-step               the first action of the two-step lookahead whenever it is computed (<= 3 sources).
- ours                   the production decision (rank_questions: one-step, overridden by two-step when strictly
                         cheaper); identical to what the `ask` analyzer recommends, without approval latency
                         because the simulator executes actions on the decision day.
Shared act rule for the three heuristic askers (same as gen.simulator._AskThenAct, implemented independently):
buy the posterior-best static lever set now, except the levers that can still be bought on the next decision day
while information that is useful before the last decision day is pending or being requested. They never reserve.
"""
from __future__ import annotations

import math
from typing import Callable, Optional

import numpy as np

from cpath.engine import stn, voi
from cpath.schemas import ProjectState

Decide = Callable[[dict], dict]


def view_state(view: dict) -> ProjectState:
    return ProjectState.model_validate({"project_id": "sim", "name": "simulated view (synthetic)",
                                        "day0_date": "2026-12-07", **view["project"]})


def _obs(view: dict) -> dict:
    return view.get("observation") or {}


def _horizon(view: dict) -> Optional[int]:
    ep = _obs(view).get("epochs")
    return int(ep[-1]) if ep else None


def _legal(view: dict, action: dict) -> dict:
    """Keep only what the simulator offers on this day (bought/held levers may still carry a reservation field)."""
    offers = _obs(view).get("offers") or {}
    asked = set(_obs(view).get("asked") or [])
    buy = [x for x in action.get("buy", []) if offers.get(x, {}).get("buyable", True)]
    res = [x for x in action.get("reserve", []) if offers.get(x, {}).get("reservable", True) and x not in buy]
    ask = [q for q in action.get("ask", []) if q not in asked]
    return {"buy": buy, "reserve": res, "ask": ask}


def _rank(view: dict, two_step: bool = True) -> dict:
    st = view_state(view)
    return voi.rank_questions(st, view["milestone"], float(view["delay_cost_per_day"]), horizon=_horizon(view),
                              two_step=two_step, approval_latency_days=0)


def _from_decision(d: dict) -> dict:
    return {"buy": list(d.get("lever_ids_now") or []), "reserve": list(d.get("reserve") or []),
            "ask": [d["question_id"]] if d.get("question_id") else []}


# --------------------------------------------------------------------------- engine-based policies


def ours(view: dict) -> dict:
    return _legal(view, _from_decision(_rank(view)["decision"]))


def greedy_net_voi(view: dict) -> dict:
    d = _rank(view, two_step=False)["decision"]
    return _legal(view, _from_decision(d))


def two_step(view: dict) -> dict:
    r = _rank(view)
    ts = r.get("two_step")
    if not ts:
        return _legal(view, _from_decision(r["decision"]))
    f = ts["first_action"]
    buy = f.get("buy_now", f.get("act", f.get("commit_now", [])))
    return _legal(view, {"buy": buy, "reserve": f.get("reserve", []), "ask": [f["ask"]] if "ask" in f else []})


# --------------------------------------------------------------------------- heuristic askers


def _act_rule(view: dict, st: ProjectState, asking: list[str]) -> list[str]:
    """Posterior-best static lever set, minus what can wait for pending/requested useful information."""
    r = voi.rank_questions(st.model_copy(update={"questions": []}), view["milestone"],
                           float(view["delay_cost_per_day"]), horizon=_horizon(view), two_step=False,
                           approval_latency_days=0, events=[])
    A = list(r["act"]["lever_ids"])
    obs = _obs(view)
    epochs, k = obs.get("epochs") or [], obs.get("epoch", 0)
    last = epochs[-1] if epochs else st.today
    pending = [due for due in (obs.get("pending") or {}).values() if due <= last]
    qmap = {q.id: q for q in st.questions}
    requested = [q for q in asking if q in qmap and st.today + qmap[q].delay_days <= last]
    if (pending or requested) and epochs and k < len(epochs) - 1:
        nxt = epochs[k + 1]
        held = obs.get("reserved") or {}
        A = [x for x in A if not (voi.buyable(st.lever(x), nxt) or held.get(x, -1) >= nxt)]
    return A


def _useful(st: ProjectState, view: dict) -> list:
    last = _horizon(view)
    return [q for q in st.questions if last is None or st.today + q.delay_days <= last]


def chase_all(view: dict) -> dict:
    st = view_state(view)
    ask = [q.id for q in st.questions] if _obs(view).get("epoch", 0) == 0 else []
    return _legal(view, {"buy": _act_rule(view, st, ask), "ask": ask})


def _entropy(st: ProjectState, act_id: str) -> float:
    p = st.activity(act_id).duration.probs or [1.0]
    return -sum(x * math.log(x) for x in p if x > 0)


def most_uncertain_first(view: dict) -> dict:
    st = view_state(view)
    ask = []
    if not _obs(view).get("pending"):
        cand = _useful(st, view)
        if cand:
            ask = [max(cand, key=lambda q: (round(_entropy(st, q.latent), 12), q.id)).id]
    return _legal(view, {"buy": _act_rule(view, st, ask), "ask": ask})


def critical_path_first(view: dict) -> dict:
    st = view_state(view)
    ask = []
    if not _obs(view).get("pending"):
        cand = _useful(st, view)
        if cand:
            tf = stn.compute_schedule(st).total_float
            ask = [min(cand, key=lambda q: (tf.get(q.latent, 10 ** 9), q.id)).id]
    return _legal(view, {"buy": _act_rule(view, st, ask), "ask": ask})


POLICIES: dict[str, Decide] = {
    "chase-all": chase_all,
    "most-uncertain-first": most_uncertain_first,
    "critical-path-first": critical_path_first,
    "greedy-net-voi": greedy_net_voi,
    "two-step": two_step,
    "ours": ours,
}


def summarize_regret(values: dict[str, list[float]], optimal: list[float]) -> dict:
    """Mean / max regret per policy against per-instance optimal values (e.g. gen.expectimax)."""
    opt = np.asarray(optimal, dtype=float)
    out = {}
    for name, v in values.items():
        reg = np.asarray(v, dtype=float) - opt
        out[name] = {"mean_regret": float(reg.mean()), "max_regret": float(reg.max()),
                     "n_optimal": int((np.abs(reg) < 1e-6).sum()), "n": int(len(reg))}
    return out
