"""ConstructionIntervene-Bench (CIB) suites, registered with cpath.registry (via bench/suites/cib.py).

Stable API (used by bench/run.py; keep it):
  suite.name, suite.track, suite.systems {system_id: description}, suite.oracle_available, suite.direct_protocol
  items(split, limit) -> [{item_id, split, seed, dir, source_instance, tags, complexity}]
  visible_inputs(item) -> (docs, question)         direct models (text tracks C1/C3/C4 only)
  run_engine(item) -> dict                          "criticalpath-v5" (production code)
  run_system(system_id, item) -> dict               deterministic systems / baselines / ablations / reference
  oracle_output(item) -> dict                       the hidden answer as an output (sanity ceiling)
  score(item, out) -> {"correct": bool, "metrics": {...}, "detail": str}
  dataset_version(split), case_mix(split), run() (registry Suite protocol: dev split, criticalpath-v5)

Data: dev instances and hidden answers are committed under bench/construction/data/{instances,answers}; held-out
data is regenerated on demand into var/cib_heldout and must match the sealed manifest
(bench/construction/data/sealed_manifest_<track>_heldout.json). Agents see only instances/<track>/<split>/<item>/;
answers live in a separate tree and are read only by score() / oracle_output() / the reference system.
criticalpath-v5 reads the STRUCTURED instance (project.json / instance.json), never the hidden answers; it is
structured input, not text extraction.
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
NO_DIRECT_NOTE = "closed-loop track: a multi-turn protocol for direct models is not built (no score, not a fail)"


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


def data_root(split: str) -> Path:
    return DATA if split == "dev" else G.HELDOUT_OUT


class CIBSuite:
    """Shared data handling. Subclasses implement run_engine / score (and systems)."""

    oracle_available = True
    direct_protocol = True
    systems: dict[str, str] = {}

    def __init__(self, track: str):
        self.track = track
        self.name = f"cib-{track}"
        self._answers: dict = {}

    # ---------------------------------------------------------------- data
    def _manifest(self, split: str) -> dict:
        root = data_root(split)
        m = root / f"manifest_{self.track}_{split}.json"
        sealed = DATA / f"sealed_manifest_{self.track}_{split}.json"
        if not m.exists():
            if split == "dev":
                raise FileNotFoundError(f"{m} missing: run `python -m gen.generator --track {self.track} --split dev`")
            G.write(self.track, split)  # held-out: regenerate deterministically from the sealed seeds
        man = json.loads(m.read_text(encoding="utf-8"))
        if sealed.exists():
            want = json.loads(sealed.read_text(encoding="utf-8"))["dataset_sha256"]
            if man["dataset_sha256"] != want:
                raise ValueError(f"{split} data for {self.track} does not match the sealed manifest "
                                 f"({man['dataset_sha256'][:16]} != {want[:16]}): regenerate, do not edit")
        return man

    def dataset_version(self, split: str = "dev") -> str:
        try:
            man = self._manifest(split)
        except FileNotFoundError:
            return "missing"
        return f"{man['generator_version']}:{man['dataset_sha256'][:16]}"

    def case_mix(self, split: str = "dev") -> dict:
        return self._manifest(split).get("case_mix", {})

    def items(self, split: str = "dev", limit: Optional[int] = None) -> list[dict]:
        man = self._manifest(split)
        root = data_root(split) / "instances" / self.track / split
        meta = {m["item_id"]: m for m in man.get("items", [])}
        out = []
        for i, seed in enumerate(man["seeds"][: limit or None]):
            item_id = f"{self.track}-{split}-{i:04d}"
            m = meta.get(item_id, {})
            out.append({"item_id": item_id, "split": split, "seed": seed, "dir": root / item_id,
                        "source_instance": item_id, "tags": m.get("tags", []), "complexity": m.get("complexity", {})})
        return out

    def visible_inputs(self, item: dict) -> tuple[list[tuple[str, str]], str]:
        d = Path(item["dir"])
        docs = [(p.name, p.read_text(encoding="utf-8")) for p in sorted((d / "docs").glob("*.txt"))]
        return docs, (d / "question.txt").read_text(encoding="utf-8")

    def _answer(self, item: dict) -> dict:
        key = (item["split"], item["item_id"])
        if key not in self._answers:
            p = data_root(item["split"]) / "answers" / self.track / item["split"] / f"{item['item_id']}.json"
            self._answers[key] = json.loads(p.read_text(encoding="utf-8"))
        return self._answers[key]

    def _project_dict(self, item: dict) -> dict:
        return json.loads((Path(item["dir"]) / "project.json").read_text(encoding="utf-8"))

    def run_system(self, system_id: str, item: dict) -> dict:
        if system_id == "reference-policy":
            return self.oracle_output(item)
        if system_id == "criticalpath-v3":
            return self.run_engine(item)
        raise KeyError(f"{self.name} has no system {system_id!r}")

    # ---------------------------------------------------------------- registry Suite protocol
    def run(self) -> list[Verdict]:
        out = []
        for it in self.items("dev"):
            s = self.score(it, self.run_engine(it))
            out.append(Verdict(check=f"{self.name}:{it['item_id']}", passed=s["correct"], detail=s["detail"]))
        return out


# =========================================================================== C1 temporal diagnosis


class C1Suite(CIBSuite):
    systems = {"criticalpath-v3": "deterministic engine (identical to criticalpath-v5 on this deterministic track)",
               "reference-policy": "brute-force ground truth (gen.generator)"}

    def run_engine(self, item: dict) -> dict:
        registry.load_plugins()
        state = load_project(Path(item["dir"]) / "project.json")
        env = registry.ANALYZERS["diagnose"].run(state)
        ms = env.result["milestones"][0]
        return {"feasible": ms["feasible"], "slip_days": ms["slip_days"],
                "binding_chain": _chain_acts(ms["binding_chain"]),
                "_engine_checks_passed": all(v.passed for v in env.checks)}

    def oracle_output(self, item: dict) -> dict:
        a = self._answer(item)
        return {"feasible": a["feasible"], "slip_days": a["slip_days"], "binding_chain": a["binding_chains"][0]}

    def score(self, item: dict, out: Optional[dict]) -> dict:
        a = self._answer(item)
        if not isinstance(out, dict):
            return {"correct": False, "metrics": {}, "detail": "no parseable answer"}
        feas_ok = out.get("feasible") is a["feasible"]
        slip_ok = isinstance(out.get("slip_days"), int) and out["slip_days"] == a["slip_days"]
        chain = out.get("binding_chain") or []
        f1 = max((_f1(set(chain), set(g)) for g in a["binding_chains"]), default=0.0)
        return {"correct": bool(feas_ok and slip_ok),
                "metrics": {"feasibility_acc": float(feas_ok), "slip_exact": float(slip_ok), "chain_f1": f1},
                "detail": f"gold feasible={a['feasible']} slip={a['slip_days']}"}


# =========================================================================== C3 deterministic recovery


def greedy_levers(state, required: int, milestone) -> Optional[list[str]]:
    """-global optimisation ablation: repeatedly add the compatible lever with the most days gained per dollar
    (production schedule code) until the milestone meets `required`; None if it never does."""
    from cpath.engine import stn

    chosen: list[str] = []
    fin = stn.compute_schedule(state).ef[milestone.activity]
    while fin > required:
        best = None
        for lv in state.levers:
            if lv.id in chosen or any(x in chosen for x in lv.excludes) or \
                    any(lv.id in state.lever(c).excludes for c in chosen):
                continue
            f = stn.compute_schedule(stn.apply_levers(state, chosen + [lv.id])).ef[milestone.activity]
            gain = fin - f
            if gain <= 0:
                continue
            key = (gain / max(lv.cost_usd, 1e-9), -lv.cost_usd, lv.id)
            if best is None or key > best[0]:
                best = (key, lv.id, f)
        if best is None:
            return None
        chosen.append(best[1])
        fin = best[2]
    return chosen


class C3Suite(CIBSuite):
    systems = {**C1Suite.systems,
               "ablation-greedy-levers": "greedy days-per-dollar lever selection instead of global optimisation"}

    def run_system(self, system_id: str, item: dict) -> dict:
        if system_id == "ablation-greedy-levers":
            state = load_project(Path(item["dir"]) / "project.json")
            m = state.milestones[0]
            return {"plan": greedy_levers(state, m.required_day, m), "zero_impact": []}
        return super().run_system(system_id, item)

    def run_engine(self, item: dict) -> dict:
        registry.load_plugins()
        state = load_project(Path(item["dir"]) / "project.json")
        env = registry.ANALYZERS["recover"].run(state)
        r = env.result
        plan = r["best_plan"]["lever_ids"] if r.get("best_plan") else None
        return {"plan": plan, "zero_impact": sorted(e["lever_id"] for e in r["effects"] if e["zero_impact"]),
                "_engine_checks_passed": all(v.passed for v in env.checks)}

    def oracle_output(self, item: dict) -> dict:
        a = self._answer(item)
        return {"plan": a["optimal_plans"][0] if a["recoverable"] else None, "zero_impact": a["zero_impact"]}

    def score(self, item: dict, out: Optional[dict]) -> dict:
        a = self._answer(item)
        if not isinstance(out, dict):
            return {"correct": False, "metrics": {}, "detail": "no parseable answer"}
        proj = self._project_dict(item)
        plan = out.get("plan")
        zi_f1 = _f1(set(out.get("zero_impact") or []), set(a["zero_impact"]))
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


# =========================================================================== stubs (depend on other workers)


class PendingSuite:
    """Registered so every track appears in reports; every row is 'pending: depends on ...' (never a score)."""

    oracle_available = False
    direct_protocol = False
    systems: dict[str, str] = {}

    def __init__(self, track: str, depends: str):
        self.track, self.name, self.depends = track, f"cib-{track}", depends
        self.status = f"pending: depends on {depends}"
        self.direct_protocol_note = self.status

    def dataset_version(self, split: str = "dev") -> str:
        return self.status

    def items(self, split: str = "dev", limit: Optional[int] = None) -> list[dict]:
        return []

    def run(self) -> list[Verdict]:
        return []


# Backward-compatible module-level names (tests and scripts import these)
SUITE_C1 = registry.register_suite(C1Suite("c1"))
SUITE_C3 = registry.register_suite(C3Suite("c3"))

from bench.construction import c4 as _c4, c5 as _c5, c6 as _c6  # noqa: E402  (they subclass CIBSuite)

SUITE_C4 = registry.register_suite(_c4.C4Suite("c4"))
SUITE_C5 = registry.register_suite(_c5.C5Suite("c5"))
SUITE_C6 = registry.register_suite(_c6.C6Suite("c6"))
SUITE_C2 = registry.register_suite(PendingSuite(
    "c2", "a C2 generator with an independent gold (cpath.evidence is merged; generator not built in wave 2c)"))
SUITE_C7 = registry.register_suite(PendingSuite("c7", "wF (job language / composed jobs)"))
SUITE_C8 = registry.register_suite(PendingSuite(
    "c8", "a C8 generator with an independent gold (hook cpath.engine.verify_alloc.allocate is merged; "
          "generator not built in wave 2c)"))
