"""CIB C8: decision-critical verification under a fixed budget (hypothesis H4), scored as $ regret.

Each item (gen/c8.py) has ambiguous facts with stated reading probabilities, a menu of verification options per fact
(free deterministic check, second-model re-read, human, stakeholder; cost, delay, answer matrix), a budget, facts
flagged mandatory_verification, and a downstream lever decision with $ delay losses. A system returns a SELECTION of
option ids. The downstream decision is the same for every system: Bayes-optimal under the stated model, computed by
gen.c8.C8Model, so differences between rows come from the selection alone.

Gold (hidden): gen.c8 brute force over every budget-feasible selection that meets the mandatory floor x every joint
reading profile x every joint answer x every commit-now set x every lever set. It shares no code with cpath.

Systems
  criticalpath-v5-floorfix        the same composition, run on the cpath commit that widens required_verifications
                                  to every mandatory fact on the milestone network (H1's fix of the C8 dev finding;
                                  Amendment 3). Rows (a) criticalpath-v5 and (b) this one differ only in cpath code.
  criticalpath-v5                 production composition, as in cpath/analyzers/verify.py: the mandatory floor
                                  va.required_verifications(state, today's plan from va.analyse) is met first (the
                                  cheapest human-level option of each listed fact), then
                                  cpath.engine.verify_alloc.allocate(state, budget - floor cost)
  ablation-allocate-only          verify_alloc.allocate(state, budget) alone (no mandatory floor)
  ablation-exact-per-fact         the floor, then verify_alloc.allocate_bruteforce (cpath's own exact search over
                                  (fact, method) subsets under its per-fact value model; refuses > 16 pairs)
  baseline-verify-all             floor, then for each fact in order the most reliable option that still fits
  baseline-most-uncertain-first   floor, then the same rule with facts by stated entropy (highest first)
  baseline-verify-nothing         floor only
  baseline-random-k               floor, then k ~ U{1..#facts} random affordable options (seeded by the item seed)
  reference-policy                the gold selection
  All baselines meet the mandatory floor first from options.json (visible data), so they are compliant by design.

The built-in second-model re-read of verify_alloc (MODEL_REREAD: accuracy 0.90, USD 0.01, no delay) is the
instance's "model" option. verify_alloc offers it only when a model provider is registered; run_engine registers a
stub provider that refuses every call for the duration of the call (no model is ever called) so the option is
available regardless of credentials, and restores the registry afterwards.

Metrics (per item): regret_usd = E_true[loss(selection')] - E_true[loss(gold)] (primary; can be negative on
misspecified items, as in C5), where selection' = the selection plus, for every mandatory fact it leaves without a
human-level option, that fact's cheapest human-level option (the floor is enforced at execution, so skipping it never
lowers regret); raw_regret_usd (the selection as returned); stated_regret_usd (as regret_usd, stated model;
>= 0 for compliant selections),
selection_match (compliant and stated regret <= $0.01: a tied-optimal selection), exact_set_match, budget_violation,
mandatory_violation, repaired_over_budget (the repaired selection costs more than the budget: the excess is charged
as spend, not otherwise penalised), spent_usd, n_selected, verification_budget.
correct := within budget, mandatory floor met, stated regret <= $1.
"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Optional

from cpath.schemas import ProjectState
from gen import c8 as GC8

from bench.construction.suite import NO_DIRECT_NOTE, CIBSuite

TOL_USD = 1.0
VA_PATH = "cpath/engine/verify_alloc.py"


def _file_commit(rel: str) -> str:
    """Last commit that touched a file (recorded with every floorfix record)."""
    import subprocess

    root = Path(__file__).resolve().parent.parent.parent
    try:
        return subprocess.run(["git", "log", "-1", "--format=%H", "--", rel], cwd=root, capture_output=True,
                              text=True, timeout=10).stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"
LEVEL_RANK = {"human": 0, "stakeholder": 1, "model": 2, "check": 3}


def _files(item: dict) -> tuple[dict, dict]:
    d = Path(item["dir"])
    return (json.loads((d / "project.json").read_text(encoding="utf-8")),
            json.loads((d / "options.json").read_text(encoding="utf-8")))


def floor_options(options: dict, facts) -> list[str]:
    """Cheapest human-level option (human or stakeholder) for each fact in `facts` (ties: option id)."""
    out = []
    for fid in facts:
        cands = sorted((o["cost_usd"], o["option_id"]) for o in options["options"]
                       if o["fact_id"] == fid and o["level"] in ("human", "stakeholder"))
        if cands:
            out.append(cands[0][1])
    return out


def _cost(options: dict, sel) -> float:
    c = {o["option_id"]: o["cost_usd"] for o in options["options"]}
    return float(sum(c[o] for o in set(sel)))


# --------------------------------------------------------------------------- production (cpath)


class _NoCall:
    def __call__(self, *a, **k):
        raise RuntimeError("CIB C8 never calls a model: the provider is registered only to make the re-read option "
                           "available to verify_alloc's valuation")


def _with_model_option(fn):
    from cpath import llm
    from cpath.engine import verify_alloc as va

    vendor = llm._vendor(va.MODEL_REREAD["by"])
    saved = dict(llm._PROVIDERS)
    try:
        if vendor not in llm._PROVIDERS:
            llm.register_provider(vendor, _NoCall())
        return fn()
    finally:
        llm._PROVIDERS.clear()
        llm._PROVIDERS.update(saved)


def _map_plan(alloc: dict, options: dict) -> list[str]:
    """verify_alloc plan [{fact_id, methods}] -> option ids."""
    from cpath.engine import verify_alloc as va

    by_q = {o.get("question_id"): o["option_id"] for o in options["options"] if o.get("question_id")}
    out = []
    for p in alloc.get("plan") or []:
        for m in p["methods"]:
            if m == va.MODEL_REREAD["method"]:
                out.append(f"{p['fact_id']}/model")
            elif m.startswith("ask ") and m[4:] in by_q:
                out.append(by_q[m[4:]])
            else:
                raise ValueError(f"verify_alloc chose a method that is not an instance option: {p['fact_id']} {m!r}")
    return out


def production(item: dict, floor: bool = True, exact: bool = False) -> dict:
    from cpath.engine import verify_alloc as va

    project, options = _files(item)
    state = ProjectState.model_validate(project)
    budget = float(options["budget_usd"])

    def go():
        fl, req = [], []
        if floor:
            res = va.analyse(state, budget_usd=None)
            if res.get("status") != "ok":
                raise ValueError(f"verify analysis: {res.get('reason')}")
            plan = res["todays_plan"]["lever_ids"]
            req = va.required_verifications(state, plan)
            fl = floor_options(options, [r["fact_id"] for r in req if r.get("fact_id") and "human" in r["missing"]])
        rest = budget - _cost(options, fl)
        alloc = (va.allocate_bruteforce if exact else va.allocate)(state, rest)
        if alloc.get("needs_human"):
            raise ValueError(f"verify_alloc refused: {alloc.get('reason')}")
        sel = sorted(set(fl) | set(_map_plan(alloc, options)))
        return {"selection": sel, "floor": fl, "required_verifications": [r["fact_id"] for r in req],
                "allocate_spent_usd": alloc.get("spent_usd"), "allocate_net_value_usd": alloc.get("net_value_usd"),
                "allocate_method": alloc.get("method")}

    return _with_model_option(go)


# --------------------------------------------------------------------------- baselines (instance data only)


def _entropy(f: dict) -> float:
    return -sum(r["probability"] * math.log(r["probability"]) for r in f["readings"] if r["probability"] > 0)


def _fill(options: dict, fact_order: list[str], sel: list[str]) -> list[str]:
    """For each fact in order: if it has no option yet, add its most reliable option that fits the budget."""
    budget = float(options["budget_usd"])
    sel = list(sel)
    for fid in fact_order:
        if any(o.startswith(fid + "/") for o in sel):
            continue
        cands = sorted((LEVEL_RANK[o["level"]], o["cost_usd"], o["option_id"]) for o in options["options"]
                       if o["fact_id"] == fid)
        for _, c, oid in cands:
            if _cost(options, sel) + c <= budget + 1e-9:
                sel.append(oid)
                break
    return sorted(sel)


def baseline(system_id: str, item: dict) -> dict:
    _, options = _files(item)
    fl = floor_options(options, options["mandatory_facts"])
    facts = [f["fact_id"] for f in options["facts"]]
    if system_id == "baseline-verify-nothing":
        sel = sorted(fl)
    elif system_id == "baseline-verify-all":
        sel = _fill(options, facts, fl)
    elif system_id == "baseline-most-uncertain-first":
        order = [f["fact_id"] for f in sorted(options["facts"], key=lambda f: (-_entropy(f), f["fact_id"]))]
        sel = _fill(options, order, fl)
    elif system_id == "baseline-random-k":
        rng = random.Random(int(item["seed"]))
        k = rng.randint(1, len(facts))
        pool = sorted(o["option_id"] for o in options["options"] if o["option_id"] not in fl)
        rng.shuffle(pool)
        sel, added = list(fl), 0
        for oid in pool:
            if added >= k:
                break
            if _cost(options, sel + [oid]) <= float(options["budget_usd"]) + 1e-9:
                sel.append(oid)
                added += 1
        sel = sorted(sel)
    else:
        raise KeyError(system_id)
    return {"selection": sel, "floor": fl}


BASELINES = ("baseline-verify-all", "baseline-most-uncertain-first", "baseline-verify-nothing", "baseline-random-k")


class C8Suite(CIBSuite):
    direct_protocol = False
    direct_protocol_note = NO_DIRECT_NOTE
    systems = {"criticalpath-v5-floorfix": "the criticalpath-v5 composition run on the cpath commit that widens "
                                           "required_verifications to the whole milestone network (Amendment 3)",
               "ablation-allocate-only": "verify_alloc.allocate(state, budget) alone (no mandatory floor)",
               "ablation-exact-per-fact": "mandatory floor + verify_alloc.allocate_bruteforce (per-fact value model, "
                                          "exact subset search; refuses > 16 pairs)",
               "baseline-verify-all": "floor, then each fact in order: its most reliable option that fits",
               "baseline-most-uncertain-first": "floor, then facts by stated entropy: most reliable option that fits",
               "baseline-verify-nothing": "mandatory floor only",
               "baseline-random-k": "floor, then k ~ U{1..#facts} random affordable options (item seed)",
               "reference-policy": "gold selection (gen.c8 brute force)"}

    def __init__(self, track: str):
        super().__init__(track)
        self._models: dict = {}

    def _model(self, item: dict) -> GC8.C8Model:
        key = (item["split"], item["item_id"])
        if key not in self._models:
            project, options = _files(item)
            self._models[key] = GC8.C8Model(project, options, self._answer(item)["true_probabilities"])
        return self._models[key]

    def run_engine(self, item: dict) -> dict:
        return production(item, floor=True)

    def run_system(self, system_id: str, item: dict) -> dict:
        if system_id == "criticalpath-v5-floorfix":
            return {**production(item, floor=True), "_cpath_verify_alloc_commit": _file_commit(VA_PATH)}
        if system_id == "ablation-allocate-only":
            return production(item, floor=False)
        if system_id == "ablation-exact-per-fact":
            return production(item, floor=True, exact=True)
        if system_id in BASELINES:
            return baseline(system_id, item)
        return super().run_system(system_id, item)

    def oracle_output(self, item: dict) -> dict:
        return {"selection": list(self._answer(item)["gold_selection"])}

    def score(self, item: dict, out: Optional[dict]) -> dict:
        a = self._answer(item)
        sel = out.get("selection") if isinstance(out, dict) else None
        if not isinstance(sel, list) or not all(isinstance(x, str) for x in sel):
            return {"correct": False, "metrics": {}, "detail": "no selection"}
        m = self._model(item)
        try:
            raw = m.evaluate(sel)
        except KeyError as e:
            return {"correct": False, "metrics": {}, "detail": f"invalid selection: {e}"}
        # The floor is enforced at execution whatever the selection says: a missing mandatory fact gets its cheapest
        # human-level option (cost and delay included) before anything is decided. Primary regret is measured on
        # that repaired selection, so skipping a mandatory check never lowers regret; the violation is a failure.
        _, options = _files(item)
        repaired = sorted(set(sel) | set(floor_options(options, raw["mandatory_missing"])))
        ev = m.evaluate(repaired) if raw["mandatory_missing"] else raw
        regret = ev["v_true"] - a["gold_v_true"]
        sregret = ev["v_stated"] - a["gold_v_stated"]
        compliant = raw["within_budget"] and not raw["mandatory_missing"]
        match = compliant and sregret <= GC8.TIE_USD
        ok = compliant and sregret <= TOL_USD
        return {"correct": bool(ok),
                "metrics": {"regret_usd": regret, "stated_regret_usd": sregret,
                            "raw_regret_usd": raw["v_true"] - a["gold_v_true"], "selection_match": float(match),
                            "exact_set_match": float(sorted(set(sel)) == sorted(a["gold_selection"])),
                            "budget_violation": float(not raw["within_budget"]),
                            "repaired_over_budget": float(not ev["within_budget"]),
                            "mandatory_violation": float(bool(raw["mandatory_missing"])),
                            "spent_usd": raw["cost"], "n_selected": float(len(set(sel))),
                            "verification_budget": a["budget_usd"]},
                "detail": (f"sel={sorted(set(sel))} gold={a['gold_selection']} regret={regret:.2f} "
                           f"stated_regret={sregret:.2f} cost={raw['cost']:.2f}/{a['budget_usd']:.2f} "
                           f"mandatory_missing={raw['mandatory_missing']}")}
