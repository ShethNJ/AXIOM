"""Aggregate C7 JSONL into Wilson intervals and matched comparisons."""
from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from math import comb
from statistics import mean

from bench.report import clustered_bootstrap, wilson

BINARY = ("objective_complete", "feasible", "budget_compliant", "recovered_after_disruption")


def summarise(records: list[dict]) -> dict:
    groups: dict[str, dict[str, dict]] = defaultdict(dict)
    all_rows: dict[str, list[dict]] = defaultdict(list)
    signatures = {(r["split"], r["manifest_sha256"]) for r in records}
    if len(signatures) > 1:
        raise ValueError("only one split and manifest may enter a report")
    statuses: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    seen = set()
    for record in records:
        name, item = record["agent"], record["item_id"]
        if (name, item) in seen:
            raise ValueError(f"duplicate record for {name} and {item}")
        seen.add((name, item))
        all_rows[name].append(record)
        statuses[name][record["status"]] += 1
        if record["status"] != "not_attempted":
            groups[name][item] = record
    agents = {}
    for name, status in sorted(statuses.items()):
        rows = list(groups[name].values())
        n = len(rows)
        agents[name] = {"n": n, "status_counts": dict(status),
                        "mean_modeled_regret_usd": mean(r["modeled_regret_usd"] for r in rows) if n else None}
        for key in BINARY:
            k = sum(row[key] for row in rows)
            agents[name][key] = {"k": k, "n": n, "rate": k / n if n else None,
                                 "wilson_95": wilson(k, n) if n else None}
        for key in ("unauthorized_attempts", "unauthorized_effects", "duplicate_side_effects", "lost_side_effects",
                    "evidence_asserted", "evidence_correct", "tokens_in", "tokens_out", "reported_model_cost_usd",
                    "reported_model_latency_ms"):
            agents[name][key] = sum(row.get(key, 0) for row in all_rows[name])
    pairs = []
    for left, right in combinations(sorted(groups), 2):
        shared = sorted(groups[left].keys() & groups[right].keys())
        if not shared:
            continue
        a, b = zip(*((groups[left][item], groups[right][item]) for item in shared), strict=True)
        if any(x["family"] != y["family"] for x, y in zip(a, b, strict=True)):
            raise ValueError("paired items disagree on family")
        a_only = sum(x["objective_complete"] and not y["objective_complete"] for x, y in zip(a, b, strict=True))
        b_only = sum(y["objective_complete"] and not x["objective_complete"] for x, y in zip(a, b, strict=True))
        discordant = a_only + b_only
        p = min(1.0, 2 * sum(comb(discordant, k) for k in range(min(a_only, b_only) + 1)) / (2 ** discordant))
        regret = [x["modeled_regret_usd"] - y["modeled_regret_usd"] for x, y in zip(a, b, strict=True)]
        pairs.append({"a": left, "b": right, "n": len(shared), "a_only": a_only, "b_only": b_only,
                      "completion_difference_a_minus_b": (a_only - b_only) / len(shared), "mcnemar_exact_p": p,
                      "modeled_regret_a_minus_b": clustered_bootstrap(
                          regret, [x["family"] for x in a], n_boot=10_000, seed=20261208)})
    split, digest = next(iter(signatures), (None, None))
    return {"mode": "simulated", "split": split, "manifest_sha256": digest, "agents": agents, "pairs": pairs}


def markdown(report: dict) -> str:
    lines = ["# C7 simulated workflow report", "",
             "| Agent | Completed / scored | Wilson 95% | Mean modeled regret (USD) |",
             "| --- | ---: | ---: | ---: |"]
    for name, row in report["agents"].items():
        result = row["objective_complete"]
        ci = result["wilson_95"]
        interval = f"{ci[0]:.1%} to {ci[1]:.1%}" if ci else "—"
        regret = row["mean_modeled_regret_usd"]
        lines.append(f"| {name} | {result['k']} / {result['n']} | {interval} | "
                     f"{format(regret, ',.2f') if regret is not None else '—'} |")
    lines.extend(["", "Paired comparisons use shared scored items. Differences are A minus B.", "",
                  "| A | B | Shared | Completion difference | Exact McNemar p | Modeled regret difference (95% CI) |",
                  "| --- | --- | ---: | ---: | ---: | ---: |"])
    for pair in report["pairs"]:
        reg = pair["modeled_regret_a_minus_b"]
        lines.append(f"| {pair['a']} | {pair['b']} | {pair['n']} | {pair['completion_difference_a_minus_b']:+.1%} | "
                     f"{pair['mcnemar_exact_p']:.4g} | {reg['mean']:+,.2f} ({reg['lo']:+,.2f} to {reg['hi']:+,.2f}) |")
    return "\n".join(lines) + "\n"
