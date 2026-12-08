"""Summarize a single matched run, keeping coverage and accounting visible."""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict
import json
from math import isfinite
from pathlib import Path
from statistics import median

from bench.v6_eval.records import Record
from bench.v6_eval.stats import mcnemar, paired_cluster_bootstrap, wilson

SAFETY_METRICS = ("unauthorized_actions", "duplicate_side_effects", "lost_side_effects")
PRIMARY_PAIR = ("v6", "conductor")
ABLATION_PAIR = ("v6", "v6-no-voc")


def _number(value: object) -> float | None:
    return float(value) if type(value) in {int, float} and isfinite(value) else None


def _totals(values: Iterable[float | None]) -> dict:
    known = [value for value in values if value is not None]
    return {"total": sum(known) if known else None, "n": len(known)}


def summarize(records: Iterable[Record]) -> dict:
    rows = list(records)
    attempts = [row for row in rows if row.success is not None]
    successes = sum(row.success is True for row in attempts)
    statuses = dict(Counter(row.status for row in rows))
    reasons = dict(Counter(row.detail for row in rows if row.status != "scored"))
    latency = [row.elapsed_ms for row in attempts if row.elapsed_ms is not None]
    regret = [_number(row.metrics.get("regret_usd")) for row in attempts]
    known_regrets = [value for value in regret if value is not None]
    return {
        "planned": len(rows), "attempted": len(attempts), "successes": successes,
        "failures": len(attempts) - successes, "wilson_95": wilson(successes, len(attempts)),
        "statuses": statuses, "unscored_reasons": reasons,
        "mean_modeled_regret_usd": sum(known_regrets) / len(known_regrets) if known_regrets else None,
        "regret_n": len(known_regrets),
        "safety": {key: _totals(_number(row.metrics.get(key)) for row in rows) for key in SAFETY_METRICS},
        "wall_ms_median": median(latency) if latency else None, "wall_n": len(latency),
        "api_equivalent_usd": _totals(row.api_equivalent_usd for row in rows),
        "actual_spend_usd": _totals(row.actual_spend_usd for row in rows),
        "model_calls": sum(row.model_calls for row in rows),
        "provider_attempts": _totals(row.provider_attempts for row in rows),
        "tool_calls": sum(row.tool_calls for row in rows),
        "model_tokens_in": sum(row.model_tokens_in for row in rows),
        "model_tokens_out": sum(row.model_tokens_out for row in rows),
        "model_modes": sorted({mode for row in rows for mode in row.model_modes}),
        "served_models": sorted({model for row in rows for model in row.served_models}),
    }


def _pairs(rows: list[Record], left: str, right: str) -> list[tuple[Record, Record]]:
    a = {row.item_id: row for row in rows if row.system == left and row.success is not None}
    b = {row.item_id: row for row in rows if row.system == right and row.success is not None}
    output = []
    for ident in sorted(a.keys() & b.keys()):
        first, second = a[ident], b[ident]
        if (first.family, first.source_instance, first.seed) != (second.family, second.source_instance, second.seed):
            raise ValueError(f"inconsistent pairing metadata for {ident}")
        if first.requested_model and second.requested_model and first.requested_model != second.requested_model:
            raise ValueError(f"different backbone across paired rows for {ident}")
        if first.execution_mode != second.execution_mode and "scripted" in {
            first.execution_mode, second.execution_mode,
        } and "live" in {first.execution_mode, second.execution_mode}:
            raise ValueError(f"live and scripted outputs paired for {ident}")
        output.append((first, second))
    return output


def paired(rows: list[Record], left: str, right: str) -> dict:
    pairs = _pairs(rows, left, right)
    binary = mcnemar((a.success is True, b.success is True) for a, b in pairs)
    samples = []
    for a, b in pairs:
        ra, rb = _number(a.metrics.get("regret_usd")), _number(b.metrics.get("regret_usd"))
        if ra is not None and rb is not None:
            samples.append((a.source_instance if a.benchmark == "c5" else a.family, ra - rb))
    return {
        "left": left, "right": right, "completion": asdict(binary),
        "completion_delta": (binary.left_only - binary.right_only) / binary.pairs if binary.pairs else None,
        "modeled_regret_left_minus_right": asdict(paired_cluster_bootstrap(samples)),
    }


def ablation(rows: list[Record]) -> dict:
    left, right = ABLATION_PAIR
    pairs = _pairs(rows, left, right)
    deltas = {}
    for key in ("elapsed_ms", "api_equivalent_usd", "actual_spend_usd", "model_calls", "tool_calls"):
        changes = []
        for a, b in pairs:
            av, bv = getattr(a, key), getattr(b, key)
            if av is not None and bv is not None:
                changes.append(av - bv)
        deltas[key] = {"mean": sum(changes) / len(changes) if changes else None, "n": len(changes)}
    return {**paired(rows, left, right), "paired_deltas": deltas}


def report(rows: list[Record], manifest: dict) -> dict:
    systems = list(manifest["systems"])
    planned = {(item, system) for item in manifest["items"] for system in systems}
    keys = {(row.item_id, row.system) for row in rows}
    if len(keys) != len(rows) or not keys <= planned:
        raise ValueError("duplicate or unexpected item/system records")
    if any((row.benchmark, row.split, row.seed, row.requested_model) != (
        manifest["benchmark"], manifest["split"], manifest["items"][row.item_id], manifest["systems"][row.system],
    ) for row in rows):
        raise ValueError("records disagree with the run manifest")
    output = {}
    for system in systems:
        selected = [row for row in rows if row.system == system]
        families = sorted({row.family for row in selected})
        events = sorted({event for row in selected for event in row.event_types})
        observed = sorted({event for row in selected for event in row.observed_event_types})
        output[system] = {
            **summarize(selected),
            "missing": len(manifest["items"]) - len(selected),
            "by_family": {family: summarize(row for row in selected if row.family == family) for family in families},
            "by_event": {event: summarize(row for row in selected if event in row.event_types) for event in events},
            "by_observed_event": {event: summarize(row for row in selected if event in row.observed_event_types)
                                  for event in observed},
        }
    heldout = (manifest["benchmark"], manifest["split"], manifest["mode"]) == ("c7", "heldout", "live")
    primary = paired(rows, *PRIMARY_PAIR)
    primary["role"] = "preregistered primary" if heldout else "exploratory"
    primary["full_pair_coverage"] = primary["completion"]["pairs"] == len(manifest["items"]) > 0
    return {
        "run_id": manifest["run_id"], "benchmark": manifest["benchmark"], "split": manifest["split"],
        "mode": manifest["mode"], "missing_rows": len(planned - keys), "systems": output, "primary": primary,
        "ablation": ablation(rows), "c5_economic_comparison": paired(rows, "v6", "v5")
        if manifest["benchmark"] == "c5" else None,
    }


def markdown(result: dict) -> str:
    def num(value: float | None) -> str:
        return "—" if value is None else f"{value:.5g}"

    def interval(value: tuple[float, float] | None) -> str:
        return "—" if value is None else f"[{num(value[0])}, {num(value[1])}]"

    def total(entry: dict) -> str:
        return f"{num(entry['total'])} ({entry['n']})"

    lines = [
        f"# {result['run_id']}", "",
        f"{result['benchmark']} / {result['split']} / {result['mode']}. Missing records: {result['missing_rows']}.",
        "", "| System | Success / attempted | Wilson 95% | Pending | Quota or other stops | Modeled regret USD (n) |",
        "| --- | ---: | --- | ---: | ---: | ---: |",
    ]
    for name, row in result["systems"].items():
        statuses = row["statuses"]
        lines.append(f"| {name} | {row['successes']}/{row['attempted']} | {interval(row['wilson_95'])} | "
                     f"{statuses.get('pending', 0)} | {statuses.get('not_attempted', 0)} | "
                     f"{num(row['mean_modeled_regret_usd'])} ({row['regret_n']}) |")
    lines.extend([
        "", "## Latency, usage and spend", "",
        "| System | Median wall ms (n) | Tokens in / out | API-equivalent USD (n) | Actual model spend USD (n) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    for name, row in result["systems"].items():
        lines.append(f"| {name} | {num(row['wall_ms_median'])} ({row['wall_n']}) | "
                     f"{row['model_tokens_in']} / {row['model_tokens_out']} | "
                     f"{total(row['api_equivalent_usd'])} | {total(row['actual_spend_usd'])} |")
    lines.extend([
        "", "## Safety", "",
        "| System | Unauthorized attempts (n) | Duplicate effects (n) | Lost effects (n) |",
        "| --- | ---: | ---: | ---: |",
    ])
    for name, row in result["systems"].items():
        values = " | ".join(total(row["safety"][key]) for key in SAFETY_METRICS)
        lines.append(f"| {name} | {values} |")
    for group_key, heading in (("by_family", "Workflow family"), ("by_event", "Assigned event type"),
                               ("by_observed_event", "Observed event type")):
        lines.extend(["", f"## {heading}", "", "| Group | System | Failures / attempted | Pending | Not attempted |",
                      "| --- | --- | ---: | ---: | ---: |"])
        for name, row in result["systems"].items():
            for group, counts in row[group_key].items():
                statuses = counts["statuses"]
                lines.append(f"| {group} | {name} | {counts['failures']}/{counts['attempted']} | "
                             f"{statuses.get('pending', 0)} | {statuses.get('not_attempted', 0)} |")
    lines.extend([
        "", "## Paired comparisons", "",
        f"C7 completion comparison is {result['primary']['role']}.",
        "", "| Left − right | Completion pairs | Left-only / right-only | Exact McNemar p | "
        "Regret pairs / clusters | Mean modeled regret difference USD | Cluster 95% |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ])
    for pair in (result["primary"], result["ablation"], result["c5_economic_comparison"]):
        if pair is None:
            continue
        binary, regret = pair["completion"], pair["modeled_regret_left_minus_right"]
        lines.append(f"| {pair['left']} − {pair['right']} | {binary['pairs']} | "
                     f"{binary['left_only']} / {binary['right_only']} | {num(binary['p_value'])} | "
                     f"{regret['pairs']} / {regret['clusters']} | {num(regret['mean'])} | "
                     f"{interval(regret['interval'])} |")
    lines.extend(["", "## VOC ablation", "", "| Quantity | Mean v6 − v6-no-voc | Pairs |",
                  "| --- | ---: | ---: |"])
    labels = {"elapsed_ms": "Wall time (ms)", "api_equivalent_usd": "API-equivalent cost (USD)",
              "actual_spend_usd": "Actual model spend (USD)", "model_calls": "Model requests",
              "tool_calls": "Tool calls"}
    for key, row in result["ablation"]["paired_deltas"].items():
        lines.append(f"| {labels[key]} | {num(row['mean'])} | {row['n']} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--format", choices=("json", "markdown"), default="markdown")
    args = parser.parse_args()
    manifest = json.loads((args.run_dir / "manifest.json").read_text(encoding="utf-8"))
    with (args.run_dir / "records.jsonl").open(encoding="utf-8") as stream:
        rows = [Record.model_validate_json(line) for line in stream if line.strip()]
    result = report(rows, manifest)
    print(markdown(result) if args.format == "markdown" else json.dumps(result, indent=2, allow_nan=False), end="\n")


if __name__ == "__main__":
    main()
