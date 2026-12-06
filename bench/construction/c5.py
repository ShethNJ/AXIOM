"""CIB C5: information acquisition in closed loop (act / ask / reserve / wait), scored as $ regret.

Runner: any policy factory `factory(instance) -> policy(observation) -> {"buy", "reserve", "ask"}` runs through
gen.simulator on the SAME seeded worlds as the reference (common random numbers; worlds drawn from the hidden TRUE
model, which differs from the agent's model on misspecified-prior items). regret_usd = mean over worlds of
(loss(policy) - loss(expectimax reference)). The reference is gen.expectimax.ExpectimaxPolicy: optimal under the
agent's model with the same observations, actions and timing. exact_regret_usd = exact expectation over every
world x signal combination when that enumeration has <= EXACT_CAP worlds.

Systems (register more with `register_policy(system_id, factory, description)`, e.g. cpath/engine/policies.py
policies once they merge; until then the baselines are STAND-INS from gen.simulator / gen.expectimax):
  criticalpath-v5            production one-step rule: cpath.engine.voi.rank_questions on gen.simulator.public_view
  ablation-no-voi            the same production rule with every question hidden (never asks)
  ablation-no-reservations   the same production rule with every reservation option hidden
  criticalpath-v3            deterministic: on the first decision day buy the recover-analyzer plan for the NOMINAL
                             schedule; never asks or reserves
  baseline-act-now / -chase-all / -most-uncertain-first / -critical-path-first   gen.simulator stand-ins
  baseline-greedy-one-step   gen.expectimax.GreedyOneStep (independent one-step reference)
  reference-policy           gen.expectimax.ExpectimaxPolicy (regret 0 by construction; sanity row)
correct := regret_usd <= 1.0 and no illegal action and no policy error.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from cpath import registry
from cpath.schemas import ProjectState
from gen import expectimax as ex
from gen import simulator as sim

from bench.construction.suite import NO_DIRECT_NOTE, CIBSuite

EXACT_CAP = 3000
TOL_USD = 1.0
STAND_IN = "stand-in from gen (until cpath/engine/policies.py merges)"


def _state(view: dict) -> ProjectState:
    return ProjectState.model_validate({"project_id": "cib-c5", "name": "CIB C5 (synthetic)",
                                        "day0_date": "2027-01-04", **view["project"]})


def _voi_decide(view: dict) -> dict:
    from cpath.engine import voi

    d = voi.rank_questions(_state(view), view["milestone"], view["delay_cost_per_day"])["decision"]
    return {"buy": list(d.get("lever_ids_now") or []), "reserve": list(d.get("reserve") or []),
            "ask": [d["question_id"]] if d.get("question_id") else []}


def _hide(view: dict, questions: bool = False, reservations: bool = False) -> dict:
    v = copy.deepcopy(view)
    if questions:
        v["project"]["questions"] = []
    if reservations:
        for lv in v["project"].get("levers", []):
            lv["reservation"] = None
    return v


def _v3_decide(view: dict) -> dict:
    if view["observation"]["epoch"] != 0:
        return {}
    registry.load_plugins()
    env = registry.ANALYZERS["recover"].run(_state(view))
    bp = env.result.get("best_plan")
    return {"buy": list(bp["lever_ids"])} if bp else {}


class _Memo:
    """Policy factory around decide(public_view) with a per-instance memo keyed by the observation (the policy is a
    deterministic function of the observation, so identical observations across worlds share one call)."""

    def __init__(self, decide: Callable[[dict], dict]):
        self.decide = decide
        self.cache: dict = {}
        self.errors: list[str] = []

    def factory(self, instance: dict):
        def policy(obs):
            key = json.dumps(obs, sort_keys=True)
            if key not in self.cache:
                try:
                    self.cache[key] = self.decide(sim.public_view(instance, obs))
                except Exception as e:  # noqa: BLE001  a crash is recorded and scored as a failure
                    self.errors.append(f"{type(e).__name__}: {e}"[:300])
                    self.cache[key] = {}
            return copy.deepcopy(self.cache[key])

        return policy


def _memo_factory(decide):
    def make():
        return _Memo(decide)
    return make


def _plain(factory):
    """Stateless reference/baseline policies (they decide from the observation alone): one object per instance."""

    class _P:
        def __init__(self):
            self.errors: list = []
            self._by_instance: dict = {}

        def factory(self, instance):
            if id(instance) not in self._by_instance:
                self._by_instance[id(instance)] = (instance, factory(instance))
            return self._by_instance[id(instance)][1]

    return lambda: _P()


POLICIES: dict[str, tuple[Callable, str]] = {
    "criticalpath-v5": (_memo_factory(_voi_decide), "production one-step rule (cpath.engine.voi) via public_view"),
    "ablation-no-voi": (_memo_factory(lambda v: _voi_decide(_hide(v, questions=True))),
                        "production rule with questions hidden (-VOI)"),
    "ablation-no-reservations": (_memo_factory(lambda v: _voi_decide(_hide(v, reservations=True))),
                                 "production rule with reservations hidden (-reservations)"),
    "criticalpath-v3": (_memo_factory(_v3_decide), "deterministic recover plan on nominal durations at day 0"),
    "baseline-act-now": (_plain(sim.act_now), f"act now, never ask ({STAND_IN})"),
    "baseline-chase-all": (_plain(sim.ChaseAll), f"ask everything first ({STAND_IN})"),
    "baseline-most-uncertain-first": (_plain(sim.MostUncertainFirst), f"highest entropy first ({STAND_IN})"),
    "baseline-critical-path-first": (_plain(sim.CriticalPathFirst), f"lowest float first ({STAND_IN})"),
    "baseline-greedy-one-step": (_plain(lambda inst: ex.GreedyOneStep(inst)), "gen.expectimax.GreedyOneStep"),
    "reference-policy": (_plain(ex.expectimax_policy), "gen.expectimax.ExpectimaxPolicy (exact reference)"),
}


def register_policy(system_id: str, factory: Callable, description: str, memo_decide: bool = False) -> None:
    """Add a C5 system: factory(instance) -> policy(obs), or (memo_decide=True) decide(public_view) -> action."""
    POLICIES[system_id] = ((_memo_factory(factory) if memo_decide else _plain(factory)), description)


def _try_register_production_policies() -> None:
    try:
        from cpath.engine import policies  # noqa: F401  (wE-voi, wave 2c)
    except Exception:  # noqa: BLE001  not merged yet: stand-ins stay
        return
    table = getattr(policies, "POLICIES", None)
    if isinstance(table, dict):
        for name, fn in table.items():
            register_policy(f"policy-{name}", fn, f"cpath.engine.policies.{name}")


_try_register_production_policies()


class C5Suite(CIBSuite):
    direct_protocol = False
    direct_protocol_note = NO_DIRECT_NOTE

    def __init__(self, track: str):
        super().__init__(track)
        self._ref: dict = {}

    @property
    def systems(self) -> dict[str, str]:  # type: ignore[override]
        return {k: d for k, (_, d) in POLICIES.items() if k != "criticalpath-v5"}

    def _instance(self, item: dict) -> dict:
        return json.loads((Path(item["dir"]) / "instance.json").read_text(encoding="utf-8"))

    def _worlds(self, item: dict, inst: dict) -> list[dict]:
        a = self._answer(item)
        return sim.sample_worlds(inst, a["n_worlds"], a["world_seed"], a["true_model"])

    def _simulate(self, system_id: str, item: dict) -> dict:
        inst = self._instance(item)
        a = self._answer(item)
        worlds = self._worlds(item, inst)
        holder = POLICIES[system_id][0]()
        res = sim.simulate(inst, holder.factory, worlds, on_illegal="drop")
        losses = [r["total"] for r in res["results"]]
        out = {"losses": losses, "mean_loss": float(np.mean(losses)),
               "illegal_actions": int(sum(r["illegal_actions"] for r in res["results"])),
               "policy_errors": list(getattr(holder, "errors", []))[:5],
               "first_action": res["results"][0]["trace"][0] if res["results"] else None}
        n_exact = None
        try:
            exw = sim.exact_worlds(inst, a["true_model"], cap=EXACT_CAP)
            n_exact = len(exw)
            net = None
            out["exact_loss"] = float(sum(p * sim.run_episode(inst, holder.factory(inst), w, "drop", net)["total"]
                                          for p, w in exw))
        except ValueError:
            out["exact_loss"] = None
        out["n_exact_worlds"] = n_exact
        return out

    def run_engine(self, item: dict) -> dict:
        return self._simulate("criticalpath-v5", item)

    def run_system(self, system_id: str, item: dict) -> dict:
        if system_id not in POLICIES:
            raise KeyError(f"{self.name} has no system {system_id!r}")
        return self._simulate(system_id, item)

    def oracle_output(self, item: dict) -> dict:
        return self._simulate("reference-policy", item)

    def _reference(self, item: dict) -> dict:
        key = (item["split"], item["item_id"])
        if key not in self._ref:
            self._ref[key] = self._simulate("reference-policy", item)
        return self._ref[key]

    def score(self, item: dict, out: Optional[dict]) -> dict:
        a = self._answer(item)
        if not isinstance(out, dict) or not isinstance(out.get("losses"), list):
            return {"correct": False, "metrics": {}, "detail": "no simulation output"}
        ref = self._reference(item)
        if len(out["losses"]) != len(ref["losses"]):
            return {"correct": False, "metrics": {}, "detail": "world count mismatch"}
        d = np.asarray(out["losses"], float) - np.asarray(ref["losses"], float)
        regret = float(d.mean())
        m = {"regret_usd": regret, "loss_usd": out["mean_loss"], "reference_loss_usd": ref["mean_loss"],
             "illegal_actions": float(out["illegal_actions"]), "policy_errors": float(len(out["policy_errors"])),
             "optimal_first_action": float(out.get("first_action") == ref.get("first_action"))}
        if out.get("exact_loss") is not None:
            m["exact_regret_usd"] = out["exact_loss"] - a["expectimax_under_true_model"]
        ok = regret <= TOL_USD and out["illegal_actions"] == 0 and not out["policy_errors"]
        return {"correct": bool(ok), "metrics": m,
                "detail": f"regret ${regret:,.2f} over {len(d)} worlds (ref ${ref['mean_loss']:,.2f}); "
                          f"kind={a['first_action_kind']} mis={a['misspecification']}"}
