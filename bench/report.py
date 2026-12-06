"""Tables, intervals and charts generated ONLY from saved run records (results/runs/*/records.jsonl).

  python -m bench.report [--runs-dir results/runs] [--out results/runs/_report] [--reference criticalpath-v5]

Statistics (preregistered in bench/PREREGISTRATION.md):
  * binary success rate: Wilson 95% interval (unweighted, one item = one trial)
  * paired accuracy difference vs the reference system: paired bootstrap over shared items (B=2000, seed 0)
  * clustered bootstrap by `source_instance` (B=2000, seed 0): for CIB every item is its own source instance, so
    it equals the ordinary bootstrap; it matters for suites with several renderings of one instance (SCHEDBench)
Models with no scored records are shown as pending with their status, never as 0%.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = ROOT / "results" / "runs"
B = 2000
SEED = 0


# --------------------------------------------------------------------------- statistics


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def paired_bootstrap(a, b, n_boot: int = B, seed: int = SEED) -> dict:
    """Mean(a - b) with a percentile 95% interval; a, b aligned per item."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) == 0:
        return {"diff": float("nan"), "lo": float("nan"), "hi": float("nan"), "n": 0}
    d = a - b
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(d), size=(n_boot, len(d)))
    boots = d[idx].mean(axis=1)
    return {"diff": float(d.mean()), "lo": float(np.percentile(boots, 2.5)), "hi": float(np.percentile(boots, 97.5)),
            "n": int(len(d))}


def clustered_bootstrap(values, clusters, n_boot: int = B, seed: int = SEED) -> dict:
    """Mean of `values` with a 95% interval resampling whole clusters (source instances) with replacement."""
    values = np.asarray(values, float)
    if len(values) == 0:
        return {"mean": float("nan"), "lo": float("nan"), "hi": float("nan"), "n_clusters": 0}
    groups: dict = defaultdict(list)
    for v, c in zip(values, clusters):
        groups[c].append(v)
    sums = np.array([sum(g) for g in groups.values()])
    cnts = np.array([len(g) for g in groups.values()])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(sums), size=(n_boot, len(sums)))
    boots = sums[idx].sum(axis=1) / cnts[idx].sum(axis=1)
    return {"mean": float(values.mean()), "lo": float(np.percentile(boots, 2.5)),
            "hi": float(np.percentile(boots, 97.5)), "n_clusters": int(len(sums))}


# --------------------------------------------------------------------------- loading


def load_records(runs_dir: Path = RUNS_DIR) -> list[dict]:
    """Latest record per (suite, split, model, item); a scored record always beats a pending/refused one."""
    best: dict[tuple, dict] = {}
    for f in sorted(Path(runs_dir).glob("*/records.jsonl")):
        if f.parent.name.startswith("_"):
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            key = (r["suite"], r["split"], r["model_id"], r["item_id"])
            rank = (r.get("verdict") is not None, r["run_id"])
            if key not in best or rank >= best[key][0]:
                best[key] = (rank, r)
    return [r for _, r in best.values()]


def summarise(records: list[dict], reference: str = "criticalpath-v5") -> list[dict]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in records:
        groups[(r["suite"], r["split"], r["model_id"])].append(r)
    rows = []
    for (suite, split, model), rs in sorted(groups.items()):
        scored = [r for r in rs if r.get("verdict") is not None]
        statuses: dict[str, int] = defaultdict(int)
        for r in rs:
            statuses[r["status"]] += 1
        row = {"suite": suite, "split": split, "model_id": model, "kind": rs[0].get("kind"),
               "n_items": len(rs), "n_scored": len(scored), "statuses": dict(statuses),
               "dataset_version": rs[0].get("dataset_version"), "runs": sorted({r["run_id"] for r in rs}),
               "git_commits": sorted({r.get("git_commit", "") for r in rs})}
        if scored:
            k = sum(r["verdict"] == "pass" for r in scored)
            lo, hi = wilson(k, len(scored))
            cb = clustered_bootstrap([r["verdict"] == "pass" for r in scored], [r["source_instance"] for r in scored])
            metrics: dict[str, list] = defaultdict(list)
            for r in scored:
                for m, v in (r.get("metrics") or {}).items():
                    metrics[m].append(v)
            costs = [r.get("cost_usd") for r in scored]
            lat = [r["latency_ms"] for r in scored if r.get("latency_ms") is not None]
            row.update({"status": "scored", "n_pass": k, "accuracy": k / len(scored), "wilson_lo": lo,
                        "wilson_hi": hi, "cluster_lo": cb["lo"], "cluster_hi": cb["hi"],
                        "metric_means": {m: float(np.mean(v)) for m, v in metrics.items()},
                        "cost_usd_total": None if any(c is None for c in costs) else float(sum(costs)),
                        "cost_estimated": any(r.get("cost_estimated") for r in scored),
                        "latency_ms_mean": float(np.mean(lat)) if lat else None,
                        "failed_runs": sum(r["status"] == "error" for r in scored)})
        else:
            row["status"] = ", ".join(sorted(statuses))
        rows.append(row)
    # paired differences vs the reference system on shared items
    by = {(r["suite"], r["split"], r["model_id"], r["item_id"]): r for r in records if r.get("verdict") is not None}
    for row in rows:
        if row["status"] != "scored" or row["model_id"] == reference:
            continue
        a, b = [], []
        for (s, sp, m, it), r in by.items():
            if (s, sp, m) == (row["suite"], row["split"], row["model_id"]) and (s, sp, reference, it) in by:
                a.append(r["verdict"] == "pass")
                b.append(by[(s, sp, reference, it)]["verdict"] == "pass")
        if a:
            row["diff_vs_reference"] = {"reference": reference, **paired_bootstrap(a, b)}
    return rows


# --------------------------------------------------------------------------- output


def _pct(x) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.1f}%"


def markdown(rows: list[dict]) -> str:
    out = ["# Benchmark leaderboard (generated by bench/report.py from saved records only)", "",
           "Wilson 95% intervals (unweighted binary). Paired bootstrap difference vs criticalpath-v5 on shared "
           "items. Pending rows are not scores. Costs are estimates (tokens x models.yaml price) unless marked "
           "otherwise. criticalpath-v5 reads the structured instance (project.json), not the documents.", ""]
    for (suite, split) in sorted({(r["suite"], r["split"]) for r in rows}):
        out += [f"## {suite} ({split})", "",
                "| model | status | n | accuracy | Wilson 95% | cluster-bootstrap 95% | other metrics | "
                "diff vs criticalpath-v5 [95%] | cost USD | mean latency ms |",
                "|---|---|---|---|---|---|---|---|---|---|"]
        for r in [x for x in rows if (x["suite"], x["split"]) == (suite, split)]:
            if r["status"] != "scored":
                out.append(f"| {r['model_id']} | {r['status']} | {r['n_items']} | pending | | | | | | |")
                continue
            mm = ", ".join(f"{k}={v:.3f}" for k, v in sorted(r["metric_means"].items()))
            d = r.get("diff_vs_reference")
            ds = f"{100 * d['diff']:+.1f} pp [{100 * d['lo']:+.1f}, {100 * d['hi']:+.1f}]" if d else ""
            cost = "unknown" if r["cost_usd_total"] is None else (
                f"{r['cost_usd_total']:.4f}" + (" (est.)" if r["cost_estimated"] else ""))
            lat = "" if r["latency_ms_mean"] is None else f"{r['latency_ms_mean']:.1f}"
            out.append(f"| {r['model_id']} | scored | {r['n_scored']} | {_pct(r['accuracy'])} "
                       f"({r['n_pass']}/{r['n_scored']}) | [{_pct(r['wilson_lo'])}, {_pct(r['wilson_hi'])}] | "
                       f"[{_pct(r['cluster_lo'])}, {_pct(r['cluster_hi'])}] | {mm} | {ds} | {cost} | {lat} |")
        out.append("")
    return "\n".join(out)


INK, INK2, GRID, BAR = "#191919", "#666666", "#e6e6e6", "#257de0"  # reference palette, light mode


def charts(rows: list[dict], out: Path) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    paths = []
    for (suite, split) in sorted({(r["suite"], r["split"]) for r in rows}):
        rs = [x for x in rows if (x["suite"], x["split"]) == (suite, split)]
        fig, ax = plt.subplots(figsize=(7.5, 0.45 * len(rs) + 1.4), dpi=150)
        for i, r in enumerate(rs):
            y = len(rs) - 1 - i
            if r["status"] == "scored":
                ax.barh(y, r["accuracy"], height=0.55, color=BAR, edgecolor="white", linewidth=2)
                ax.errorbar(r["accuracy"], y, xerr=[[r["accuracy"] - r["wilson_lo"]], [r["wilson_hi"] - r["accuracy"]]],
                            fmt="none", ecolor=INK, elinewidth=1.2, capsize=3)
                ax.text(min(r["wilson_hi"], 1.0) + 0.02, y, f"{100 * r['accuracy']:.0f}% (n={r['n_scored']})",
                        va="center", fontsize=8, color=INK)
            else:
                ax.text(0.01, y, r["status"], va="center", fontsize=8, color=INK2, style="italic")
        ax.set_yticks(range(len(rs)), [r["model_id"] for r in reversed(rs)], fontsize=8, color=INK)
        ax.set_xlim(0, 1.25)
        ax.set_ylim(-0.6, len(rs) - 0.2)
        ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0], ["0%", "25%", "50%", "75%", "100%"], fontsize=8, color=INK2)
        ax.grid(axis="x", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        ax.tick_params(length=0)
        ax.set_title(f"{suite} ({split}): items fully correct, Wilson 95% interval", fontsize=9, color=INK, loc="left")
        fig.tight_layout()
        p = out / f"accuracy_{suite}_{split}.png"
        fig.savefig(p)
        plt.close(fig)
        paths.append(p)
    pts = [r for r in rows if r["status"] == "scored" and r["cost_usd_total"] is not None and r["n_scored"]]
    fig, ax = plt.subplots(figsize=(6.5, 4), dpi=150)
    for r in pts:
        cpi = r["cost_usd_total"] / r["n_scored"]
        ax.scatter([cpi], [r["accuracy"]], s=36, color=BAR, edgecolor="white", linewidth=2, zorder=3)
        ax.annotate(f"{r['model_id']} ({r['suite']})", (cpi, r["accuracy"]), textcoords="offset points",
                    xytext=(6, 4), fontsize=7, color=INK)
    pend = sorted({r["model_id"] for r in rows if r["status"] != "scored"})
    if pend:
        ax.text(0.01, 0.02, "pending (not plotted): " + ", ".join(pend), transform=ax.transAxes, fontsize=6.5,
                color=INK2, style="italic", wrap=True)
    ax.set_xlabel("cost per item, USD (estimated)", fontsize=8, color=INK2)
    ax.set_ylabel("accuracy", fontsize=8, color=INK2)
    ax.set_ylim(-0.05, 1.1)
    ax.grid(color=GRID, linewidth=0.8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.set_title("Cost against accuracy (scored rows only)", fontsize=9, color=INK, loc="left")
    fig.tight_layout()
    p = out / "cost_vs_accuracy.png"
    fig.savefig(p)
    plt.close(fig)
    paths.append(p)
    return paths


def main(argv=None) -> list[dict]:
    ap = argparse.ArgumentParser(description="Build the leaderboard from saved run records.")
    ap.add_argument("--runs-dir", default=str(RUNS_DIR))
    ap.add_argument("--out", default=str(RUNS_DIR / "_report"))
    ap.add_argument("--reference", default="criticalpath-v5")
    ap.add_argument("--no-charts", action="store_true")
    a = ap.parse_args(argv)
    rows = summarise(load_records(Path(a.runs_dir)), a.reference)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "leaderboard.md").write_text(markdown(rows), encoding="utf-8", newline="\n")
    (out / "summary.json").write_text(json.dumps(rows, indent=1), encoding="utf-8", newline="\n")
    if not a.no_charts:
        charts(rows, out)
    print(markdown(rows))
    return rows


if __name__ == "__main__":
    main()
