"""CIB C4: risk-aware recovery (cheapest lever set meeting a reliability target).

Systems
  criticalpath-v5   cpath.engine.chance.min_cost_for_reliability on the structured instance (search 2,000 samples,
                    validation 10,000 fresh samples per claim, one-sided Wilson lower bound must clear the target).
                    p_pred = the accepted claim's validation estimate. Not accepted -> plan null (needs_human).
  criticalpath-v3   deterministic engine (recover analyzer) on NOMINAL durations, no stochastic layer (= the
                    "-stochastic" ablation). Its plan implicitly claims the milestone is met: p_pred = 1.0.
  reference-policy  exact optimum by enumeration (gen.oracle), p_pred = exact probability.
Scoring (gen.oracle numbers stored in the hidden answer): target_met = exact P(on time | plan) >= target;
correct = target_met and cost == exact optimum (or both say no admissible set reaches the target);
abs_err = |p_pred - exact P(plan)|; calibration: p_pred against the realised outcome of one seeded world.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from cpath import registry
from cpath.engine import chance
from cpath.project import load_project
from gen import oracle as orc

from bench.construction.suite import CIBSuite

SEED = 0


def _target(project_state) -> float:
    for f in project_state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "reliability_target":
            return float(v["minimum"])
    raise ValueError("no reliability_target fact")


class C4Suite(CIBSuite):
    systems = {"criticalpath-v3": "deterministic engine on nominal durations (no stochastic layer)",
               "reference-policy": "exact optimum by enumeration (gen.oracle)"}

    def run_engine(self, item: dict) -> dict:
        state = load_project(Path(item["dir"]) / "project.json")
        tau = _target(state)
        r = chance.min_cost_for_reliability(state, "M1", tau, seed=SEED)
        acc = r.get("accepted")
        if acc:
            return {"plan": list(acc["lever_ids"]), "p_on_time": acc["validation"]["p_hat"],
                    "_status": r.get("status"), "_lcb": acc["validation"]["lcb"]}
        return {"plan": None, "p_on_time": None, "_status": r.get("status"), "_reason": r.get("reason")}

    def run_system(self, system_id: str, item: dict) -> dict:
        if system_id == "criticalpath-v3":
            registry.load_plugins()
            state = load_project(Path(item["dir"]) / "project.json")
            env = registry.ANALYZERS["recover"].run(state)
            bp = env.result.get("best_plan")
            if bp is None:
                late = env.result.get("slip_days", 0) > 0
                return {"plan": None if late else [], "p_on_time": None if late else 1.0,
                        "_note": "deterministic: nominal schedule " + ("late, no plan" if late else "on time")}
            return {"plan": list(bp["lever_ids"]), "p_on_time": 1.0,
                    "_note": "deterministic plan meets the nominal schedule (implicit certainty claim)"}
        return super().run_system(system_id, item)

    def oracle_output(self, item: dict) -> dict:
        a = self._answer(item)
        if not a["reachable"]:
            return {"plan": None, "p_on_time": None}
        plan = a["optimal_plans"][0]
        return {"plan": plan, "p_on_time": a["subsets"]["+".join(plan)]["p_on_time"]}

    def score(self, item: dict, out: Optional[dict]) -> dict:
        a = self._answer(item)
        if not isinstance(out, dict):
            return {"correct": False, "metrics": {}, "detail": "no parseable answer"}
        proj = self._project_dict(item)
        plan = out.get("plan")
        p_pred = out.get("p_on_time")
        if plan is None:
            ok = not a["reachable"]
            return {"correct": ok, "metrics": {"target_met": float(ok), "cost_optimal": float(ok),
                                               "accepted": 0.0},
                    "detail": f"no plan; gold reachable={a['reachable']} best exact P={a['best_achievable_p']:.4f}"}
        if not isinstance(plan, list) or not all(isinstance(x, str) for x in plan):
            return {"correct": False, "metrics": {"target_met": 0.0, "cost_optimal": 0.0, "accepted": 1.0},
                    "detail": "malformed plan"}
        ids = [lv["id"] for lv in proj["levers"]]
        if any(x not in ids for x in plan) or len(set(plan)) != len(plan):
            return {"correct": False, "metrics": {"target_met": 0.0, "cost_optimal": 0.0, "accepted": 1.0},
                    "detail": f"unknown or repeated lever in {plan}"}
        key = "+".join(sorted(plan, key=ids.index))
        row = a["subsets"].get(key)
        if row is None:
            return {"correct": False, "metrics": {"target_met": 0.0, "cost_optimal": 0.0, "accepted": 1.0},
                    "detail": f"inadmissible combination {plan}"}
        p_exact, cost = row["p_on_time"], row["cost_usd"]
        met = p_exact >= a["target"] - 1e-9
        optimal = bool(met and a["reachable"] and abs(cost - a["opt_cost_usd"]) < 1e-6)
        net = orc.FastNet(proj)
        realised = net.finishes(a["realised_world"]["durations"], plan)[proj["milestones"][0]["activity"]] \
            <= a["required_day"]
        m = {"target_met": float(met), "cost_optimal": float(optimal), "accepted": 1.0, "p_exact": p_exact,
             "realised": float(realised)}
        if met:
            m["cost_at_target"] = cost
            if a["reachable"] and a["opt_cost_usd"]:
                m["cost_gap"] = (cost - a["opt_cost_usd"]) / a["opt_cost_usd"]
        if isinstance(p_pred, (int, float)):
            m["p_pred"] = float(p_pred)
            m["abs_err"] = abs(float(p_pred) - p_exact)
        return {"correct": optimal, "metrics": m,
                "detail": f"plan={plan} exact P={p_exact:.4f} target={a['target']} cost={cost} "
                          f"opt={a['opt_cost_usd']}"}
