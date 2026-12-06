"""Uniform harness entry points for the public suites (for bench/run.py, owned by wK).

    items(suite, split="eval") -> list[dict]   each: {"id", "prompt", "gold", "meta"}
    score(suite, item, response) -> dict       each: {"correct": bool, ...suite-specific fields}

suite: "p1" (TCP), "p2" (SCHEDBench, JSPLib family only), "p3" (Natural Plan calendar).
split: "eval" (seeded held-out subset), "dev" (everything else), "all".
Scoring is the official function where one exists (P3), our documented scorer otherwise (P1, P2).
"""
from __future__ import annotations

from . import natural_plan, np_official_eval, schedbench, tcp

SUITES = ("p1", "p2", "p3")


def _pick(ev: list, dev: list, split: str) -> list:
    return {"eval": ev, "dev": dev, "all": ev + dev}[split]


def items(suite: str, split: str = "eval") -> list[dict]:
    if suite == "p1":
        out = []
        for kind in ("short", "long"):
            ev, dev = tcp.split(tcp.load(kind))
            for r in _pick(ev, dev, split):
                prompt = "\n".join(r["dialogue"]) + "\n\nQuestion: " + r["question"]
                out.append({"id": r["uid"], "prompt": prompt, "gold": r["answer"], "meta": {"kind": kind}})
        return out
    if suite == "p2":
        rows = [r for r in schedbench.load() if r["source_family"] == "JSPLib"]
        ev_ids = set(schedbench.seeded_subset([r["instance_id"] for r in rows], schedbench.N_EVAL_JSP,
                                              schedbench.SEED))
        ev = [r for r in rows if r["instance_id"] in ev_ids]
        dev = [r for r in rows if r["instance_id"] not in ev_ids]
        return [{"id": f"schedbench-{r['instance_id']}", "prompt": r["problem_text"] + "\n\n" + r["prompt_text"],
                 "gold": r["bks"], "meta": {"source_instance": r["source_instance"], "difficulty": r["difficulty"],
                                            "problem_text": r["problem_text"]}}
                for r in _pick(ev, dev, split)]
    if suite == "p3":
        data = natural_plan.load()
        ev, dev = natural_plan.split(data)
        return [{"id": k, "prompt": data[k]["prompt_5shot"], "gold": data[k]["golden_plan"],
                 "meta": {"num_people": int(data[k]["num_people"]), "num_days": int(data[k]["num_days"])}}
                for k in _pick(ev, dev, split)]
    raise ValueError(f"unknown suite {suite!r}")


def score(suite: str, item: dict, response: str) -> dict:
    if suite == "p1":
        return {"correct": tcp.score_answer(response, item["gold"], item["meta"]["kind"])}
    if suite == "p2":
        try:
            inst = schedbench.parse_jsp(item["meta"]["problem_text"])
        except schedbench.ParseError as exc:  # our parser failed: cannot score, never silently pass
            return {"correct": False, "feasible": None, "reason": f"checker_parse_failure: {exc}"}
        ok, ms, why = schedbench.check_jsp(inst, response)
        g = schedbench.gap(ms, item["gold"]) if ok else None
        return {"correct": bool(ok and g is not None and g <= 0.05), "feasible": ok, "makespan": ms,
                "gap": g, "reason": why}
    if suite == "p3":
        return {"correct": np_official_eval.compute_solve_rate([response], [item["gold"]]) == 1.0}
    raise ValueError(f"unknown suite {suite!r}")
