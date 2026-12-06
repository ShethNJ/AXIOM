"""Registers the public suites p1 (TCP), p2 (SCHEDBench), p3 (Natural Plan calendar) with
`cpath.registry.register_suite`, using the same item/score contract as bench/construction/suite.py,
so that `bench/run.py` can run them:

  items(split, limit)   split "dev" -> our dev split, "heldout" -> the seeded held-out subset
  visible_inputs(item)  (docs, question) for direct models (see the note on the JSON wrapper below)
  direct_prompt(item) / parse_direct(text)   preferred hooks: the OFFICIAL prompt unchanged + raw-text parsing
                        (bench/run.py does not call these yet; the needed change is in BENCHMARKS.md)
  run_engine(item)      deterministic pipeline (model id "criticalpath-v5"; kind "engine")
  oracle_output(item)   gold answer (p2 has no gold schedule, only a best-known objective: raises)
  score(item, out)      {"correct", "metrics", "detail"}; None / malformed output = failure
  dataset_version(split), run()

What "engine" means per suite (stated in every record's detail):
  p1  exhaustive solver on the dataset's GOLD structured fields (diagnostic; no dialogue extraction)
  p2  rule-based text parser + deterministic heuristic (JSP: Giffler-Thompson MWKR; RCPSP: serial SGS)
  p3  rule-based parser of the official prompt + earliest-slot interval solver
These deterministic solvers live in bench/public/, not in cpath/engine.
"""
from __future__ import annotations

import hashlib
import json
from typing import Optional

from cpath import registry
from cpath.schemas import Verdict

from . import common, natural_plan, np_official_eval, schedbench, tcp

_SPLIT = {"dev": "dev", "heldout": "eval", "eval": "eval", "all": "all"}

JSON_NOTE = ("\n\nEnd your reply with a JSON object on its own line of the form {\"answer\": \"<your final answer>\"}"
             " where the answer is written exactly in the format the task asks for.")


def _h(ids: list[str]) -> str:
    return hashlib.sha256("\n".join(ids).encode()).hexdigest()[:12]


class _PublicSuite:
    name = ""
    revision = ""
    _cache: dict

    def __init__(self) -> None:
        self._cache = {}

    # -- subclasses provide: _rows(split) -> list[(item_id, source_instance, row)]
    def _rows(self, split: str) -> list[tuple[str, str, dict]]:
        raise NotImplementedError

    def _get(self, split: str):
        split = _SPLIT[split]
        if split not in self._cache:
            self._cache[split] = self._rows(split)
        return self._cache[split]

    def dataset_version(self, split: str = "dev") -> str:
        ids = [i for i, _, _ in self._get(split)]
        return f"{self.revision[:12]}:{_SPLIT[split]}:{len(ids)}:{_h(ids)}"

    def items(self, split: str = "dev", limit: Optional[int] = None) -> list[dict]:
        rows = self._get(split)[: limit or None]
        return [{"item_id": i, "split": split, "seed": common_seed(self.name), "source_instance": src, "_row": r}
                for i, src, r in rows]

    def visible_inputs(self, item: dict) -> tuple[list[tuple[str, str]], str]:
        """Fallback for bench/run.py's current direct path: the official prompt as one document, plus a
        one-line instruction to end with a JSON answer (baseline.parse_answer reads the last JSON object).
        This wrapper is NOT the official protocol; prefer direct_prompt/parse_direct."""
        return [("task.txt", self.direct_prompt(item))], "Solve the task above." + JSON_NOTE

    def direct_prompt(self, item: dict) -> str:
        raise NotImplementedError

    def parse_direct(self, text: str) -> dict:
        return {"answer": text}

    def run(self) -> list[Verdict]:
        out = []
        for it in self.items("dev"):
            s = self.score(it, self.run_engine(it))
            out.append(Verdict(check=f"{self.name}:{it['item_id']}", passed=s["correct"], detail=s["detail"]))
        return out


def common_seed(name: str) -> int:
    return {"p1": tcp.SEED, "p2": schedbench.SEED, "p3": natural_plan.SEED}.get(name, 0)


def _answer_text(out) -> Optional[str]:
    if not isinstance(out, dict):
        return None
    a = out.get("answer", out.get("response", out.get("schedule")))
    return a if isinstance(a, str) else None


# ----------------------------------------------------------------------------- p1 TCP
class TCPSuite(_PublicSuite):
    name = "p1"
    revision = common.TCP_SHA

    def _rows(self, split):
        out = []
        for kind in ("short", "long"):
            ev, dev = tcp.split(tcp.load(kind))
            rows = {"eval": ev, "dev": dev, "all": ev + dev}[split]
            out += [(r["uid"], r["uid"], r) for r in rows]
        return out

    def direct_prompt(self, item):
        r = item["_row"]
        return "\n".join(r["dialogue"]) + "\n\nQuestion: " + r["question"]

    def run_engine(self, item):
        r = item["_row"]
        ans = tcp.structure_answer(r)
        return {"answer": ans, "_mode": "gold-structure diagnostic", "_engine_checks_passed": ans is not None}

    def oracle_output(self, item):
        return {"answer": item["_row"]["answer"]}

    def score(self, item, out):
        r = item["_row"]
        a = _answer_text(out)
        if a is None:
            return {"correct": False, "metrics": {"exact": 0.0}, "detail": "no parseable answer"}
        ok = tcp.score_answer(a, r["answer"], r["kind"])
        return {"correct": ok, "metrics": {"exact": float(ok)},
                "detail": f"{r['kind']} gold={r['answer']} scorer=ours(stamp exact match; paper metric=accuracy)"}


# ----------------------------------------------------------------------------- p2 SCHEDBench
class SchedBenchSuite(_PublicSuite):
    name = "p2"
    oracle_available = False  # no gold schedule is published; harness rows for "oracle" are errors, not a ceiling
    revision = common.SCHEDBENCH_SHA
    FAMILIES = schedbench.SUPPORTED_FAMILIES

    def _rows(self, split):
        rows = [r for r in schedbench.load() if r["source_family"] in self.FAMILIES]
        ev_ids = schedbench.eval_ids(rows)
        pick = {"eval": [r for r in rows if r["instance_id"] in ev_ids],
                "dev": [r for r in rows if r["instance_id"] not in ev_ids], "all": rows}[split]
        return [(f"schedbench-{r['instance_id']}", r["source_instance"], r) for r in pick]

    def direct_prompt(self, item):
        r = item["_row"]
        return r["problem_text"] + "\n\n" + r["prompt_text"]

    def parse_direct(self, text):
        return {"schedule": text}

    def run_engine(self, item):
        r = item["_row"]
        try:
            resp = schedbench.solve_text(r["source_family"], r["problem_text"])
        except schedbench.ParseError as exc:
            return {"schedule": None, "_mode": "parser+heuristic", "_parse_failure": str(exc),
                    "_engine_checks_passed": False}
        return {"schedule": resp, "_mode": "parser+heuristic", "_engine_checks_passed": True}

    def oracle_output(self, item):
        raise NotImplementedError("SCHEDBench ships only the best-known objective (bks), no gold schedule")

    def score(self, item, out):
        r = item["_row"]
        sched = _answer_text(out)
        if sched is None:
            return {"correct": False, "metrics": {"feasible": 0.0}, "detail": "no schedule"}
        res = schedbench.score_text(r["source_family"], r["problem_text"], sched, r["bks"])
        m = {"feasible": float(res["feasible"])}
        if res["gap"] is not None:
            m["gap"] = res["gap"]
        return {"correct": res["joint"], "metrics": m,
                "detail": f"{r['source_family']} bks={r['bks']} makespan={res['makespan']} {res['reason']} "
                          "(checker=ours; correct = feasible and gap<=5%)"}


# ----------------------------------------------------------------------------- p3 Natural Plan
class NaturalPlanSuite(_PublicSuite):
    name = "p3"
    revision = common.NATURAL_PLAN_SHA

    def _rows(self, split):
        data = natural_plan.load()
        ev, dev = natural_plan.split(data)
        keys = {"eval": ev, "dev": dev, "all": ev + dev}[split]
        return [(k, k, dict(data[k], id=k)) for k in keys]

    def direct_prompt(self, item):
        return item["_row"]["prompt_5shot"]  # official inference prompt, unchanged

    def run_engine(self, item):
        resp, why = natural_plan.answer(item["_row"]["prompt_5shot"])
        return {"answer": resp, "_mode": "parser+interval solver", "_failure": why,
                "_engine_checks_passed": why is None}

    def oracle_output(self, item):
        return {"answer": item["_row"]["golden_plan"]}

    def score(self, item, out):
        a = _answer_text(out)
        if a is None:
            return {"correct": False, "metrics": {"solved": 0.0}, "detail": "no parseable answer"}
        ok = np_official_eval.compute_solve_rate([a], [item["_row"]["golden_plan"]]) == 1.0
        return {"correct": ok, "metrics": {"solved": float(ok)},
                "detail": f"official compute_solve_rate; gold={item['_row']['golden_plan'].strip()}"}


SUITE_P1 = registry.register_suite(TCPSuite())
SUITE_P2 = registry.register_suite(SchedBenchSuite())
SUITE_P3 = registry.register_suite(NaturalPlanSuite())
