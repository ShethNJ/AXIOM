"""ConstructionIntervene-Bench suites "cib-c1" (temporal diagnosis) and "cib-c3" (deterministic recovery).

Agents:
  criticalpath-v5  runs the real engine (registry analyzers `diagnose` / `recover`) on the STRUCTURED instance
                   (project.json). This is structured input, NOT text extraction from the documents.
  oracle           returns the hidden answer (sanity ceiling; must score 100%).
  direct models    see only docs/*.txt + question.txt (see bench/baseline.py).
Scoring re-evaluates every proposed plan with the self-contained brute-force evaluator in gen/generator.py.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from cpath import registry
from cpath.project import load_project
from cpath.schemas import Verdict
from gen import generator as G

DATA = Path(__file__).resolve().parent / "data"
PROMPT_VERSION = "cib-direct-v1"


def _f1(pred: set, gold: set) -> float:
    if not pred and not gold:
        return 1.0
    if not pred or not gold:
        return 0.0
    tp = len(pred & gold)
    if tp == 0:
        return 0.0
    p, r = tp / len(pred), tp / len(gold)
    return 2 * p * r / (p + r)


def _chain_acts(constraints: list[dict]) -> list[str]:
    out: list[str] = []
    for c in constraints:
        for node in (c["frm"], c["to"]):
            if node != "Z":
                a = node.rsplit(".", 1)[0]
                if a not in out:
                    out.append(a)
    return out


class CIBSuite:
    def __init__(self, track: str):
        self.track = track
        self.name = f"cib-{track}"

    # ---------------------------------------------------------------- data
    def dataset_version(self, split: str = "dev") -> str:
        m = DATA / f"manifest_{self.track}_{split}.json"
        if not m.exists():
            return "missing"
        man = json.loads(m.read_text(encoding="utf-8"))
        return f"{man['generator_version']}:{man['dataset_sha256'][:16]}"

    def items(self, split: str = "dev", limit: Optional[int] = None) -> list[dict]:
        m = DATA / f"manifest_{self.track}_{split}.json"
        if not m.exists():
            raise FileNotFoundError(f"{m} missing: run `python -m gen.generator --track {self.track} --split {split}`")
        man = json.loads(m.read_text(encoding="utf-8"))
        sealed = DATA / f"sealed_manifest_{self.track}_{split}.json"
        if sealed.exists():
            want = json.loads(sealed.read_text(encoding="utf-8"))["dataset_sha256"]
            if man["dataset_sha256"] != want:
                raise ValueError(f"{split} data for {self.track} does not match the sealed manifest "
                                 f"({man['dataset_sha256'][:16]} != {want[:16]}): regenerate, do not edit")
        root = DATA / "instances" / self.track / split
        out = []
        for i, seed in enumerate(man["seeds"][: limit or None]):
            item_id = f"{self.track}-{split}-{i:04d}"
            out.append({"item_id": item_id, "split": split, "seed": seed, "dir": root / item_id,
                        "source_instance": item_id})
        return out

    def visible_inputs(self, item: dict) -> tuple[list[tuple[str, str]], str]:
        d = Path(item["dir"])
        docs = [(p.name, p.read_text(encoding="utf-8")) for p in sorted((d / "docs").glob("*.txt"))]
        return docs, (d / "question.txt").read_text(encoding="utf-8")

    def _answer(self, item: dict) -> dict:
        p = DATA / "answers" / self.track / item["split"] / f"{item['item_id']}.json"
        return json.loads(p.read_text(encoding="utf-8"))

    def _project_dict(self, item: dict) -> dict:
        return json.loads((Path(item["dir"]) / "project.json").read_text(encoding="utf-8"))

    # ---------------------------------------------------------------- agents
    def run_engine(self, item: dict) -> dict:
        """criticalpath-v5 on the structured instance. Returns the normalised answer + engine checks."""
        registry.load_plugins()
        state = load_project(Path(item["dir"]) / "project.json")
        if self.track == "c1":
            env = registry.ANALYZERS["diagnose"].run(state)
            ms = env.result["milestones"][0]
            out = {"feasible": ms["feasible"], "slip_days": ms["slip_days"],
                   "binding_chain": _chain_acts(ms["binding_chain"])}
        else:
            env = registry.ANALYZERS["recover"].run(state)
            r = env.result
            plan = r["best_plan"]["lever_ids"] if r.get("best_plan") else None
            out = {"plan": plan, "zero_impact": sorted(e["lever_id"] for e in r["effects"] if e["zero_impact"])}
        out["_engine_checks_passed"] = all(v.passed for v in env.checks)
        return out

    def oracle_output(self, item: dict) -> dict:
        a = self._answer(item)
        if self.track == "c1":
            return {"feasible": a["feasible"], "slip_days": a["slip_days"], "binding_chain": a["binding_chains"][0]}
        return {"plan": a["optimal_plans"][0] if a["recoverable"] else None, "zero_impact": a["zero_impact"]}

    # ---------------------------------------------------------------- scoring
    def score(self, item: dict, out: Optional[dict]) -> dict:
        """Returns {"correct": bool, "metrics": {...}, "detail": str}. `out` None/invalid => failure."""
        a = self._answer(item)
        if not isinstance(out, dict):
            return {"correct": False, "metrics": {}, "detail": "no parseable answer"}
        if self.track == "c1":
            feas_ok = out.get("feasible") is a["feasible"]
            slip_ok = isinstance(out.get("slip_days"), int) and out["slip_days"] == a["slip_days"]
            chain = out.get("binding_chain") or []
            f1 = max((_f1(set(chain), set(g)) for g in a["binding_chains"]), default=0.0)
            return {"correct": bool(feas_ok and slip_ok),
                    "metrics": {"feasibility_acc": float(feas_ok), "slip_exact": float(slip_ok), "chain_f1": f1},
                    "detail": f"gold feasible={a['feasible']} slip={a['slip_days']}"}
        proj = self._project_dict(item)
        plan = out.get("plan")
        zi = set(out.get("zero_impact") or [])
        zi_f1 = _f1(zi, set(a["zero_impact"]))
        if plan is None:
            ok = not a["recoverable"]
            return {"correct": ok, "metrics": {"plan_verified": float(ok), "cost_optimal": float(ok),
                                               "zero_impact_f1": zi_f1},
                    "detail": "agent: no plan; gold recoverable=" + str(a["recoverable"])}
        if not isinstance(plan, list) or not all(isinstance(x, str) for x in plan):
            return {"correct": False, "metrics": {"plan_verified": 0.0, "cost_optimal": 0.0, "zero_impact_f1": zi_f1},
                    "detail": "malformed plan"}
        ev = G.evaluate_plan(proj, plan)
        verified = ev["admissible"] and ev["meets_deadline"]
        optimal = bool(verified and a["recoverable"] and abs(ev["cost"] - a["opt_cost_usd"]) < 1e-6)
        m = {"plan_verified": float(verified), "cost_optimal": float(optimal), "zero_impact_f1": zi_f1}
        if verified and a["recoverable"] and a["opt_cost_usd"]:
            m["cost_gap"] = (ev["cost"] - a["opt_cost_usd"]) / a["opt_cost_usd"]
        return {"correct": optimal, "metrics": m,
                "detail": f"plan finish={ev['finish']} cost={ev['cost']} opt={a['opt_cost_usd']}"}

    # ---------------------------------------------------------------- registry Suite protocol
    def run(self) -> list[Verdict]:
        out = []
        for it in self.items("dev"):
            s = self.score(it, self.run_engine(it))
            out.append(Verdict(check=f"{self.name}:{it['item_id']}", passed=s["correct"], detail=s["detail"]))
        return out


SUITE_C1 = registry.register_suite(CIBSuite("c1"))
SUITE_C3 = registry.register_suite(CIBSuite("c3"))
