"""Statistics, tables and charts generated ONLY from saved run records (results/runs/*/records.jsonl).

  python -m bench.report [--runs-dir results/runs] [--out results/runs/_report] [--figures results/figures]
                         [--reference criticalpath-v5] [--no-charts]

Statistics (PLAN K3; preregistered in bench/PREREGISTRATION.md):
  wilson(k, n)                    binary success rate, Wilson 95% interval (unweighted, one item = one trial)
  mcnemar(a, b)                   paired binary comparison (exact binomial if < 25 discordant pairs, else chi-square
                                  with continuity correction)
  paired_bootstrap(a, b)          mean paired difference, percentile 95% interval (B=2000, seed 0)
  clustered_bootstrap(v, c)       mean with 95% interval resampling whole clusters (source instance / project)
  regret_ci(v, c)                 $ regret mean + clustered-bootstrap interval over worlds / projects
  brier(p, y), reliability_bins(p, y), mae(a, b)
Rows with no scored records keep their status ("pending: ...", "n/a: ...", "budget exhausted") and are never
shown as scores. Same records -> byte-identical leaderboard.md and summary.json (no timestamps, sorted keys).

Charts (K6) go to results/figures/ and embed the run ids they were built from (footer text and PNG metadata
"Description"). A chart with no data is skipped and listed as such in figures/README.md and the leaderboard.
"""
from __future__ import annotations

import argparse
import json
import math
import textwrap
from collections import defaultdict
from pathlib import Path
from typing import Optional

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = ROOT / "results" / "runs"
FIG_DIR = ROOT / "results" / "figures"
B = 2000
SEED = 0
Z95 = 1.959963984540054
NON_SCORE_PREFIXES = ("pending", "n/a", "budget exhausted", "dry-run")


# --------------------------------------------------------------------------- statistics


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def detectable_half_width(n: int) -> Optional[float]:
    """95% half-width at p = 0.5 (normal approximation, as in PLAN K3: n=40 -> 0.155)."""
    return None if n <= 0 else Z95 * math.sqrt(0.25 / n)


def mcnemar(a, b) -> dict:
    """a, b: aligned booleans (system A correct, system B correct). b01 = A wrong & B right, b10 = A right & B wrong."""
    from scipy import stats

    a, b = np.asarray(a, bool), np.asarray(b, bool)
    b01 = int(np.sum(~a & b))
    b10 = int(np.sum(a & ~b))
    n = b01 + b10
    if n == 0:
        return {"b01": 0, "b10": 0, "statistic": 0.0, "p_value": 1.0, "method": "no discordant pairs"}
    if n < 25:
        k = min(b01, b10)
        p = min(1.0, 2.0 * float(stats.binom.cdf(k, n, 0.5)))
        return {"b01": b01, "b10": b10, "statistic": float(k), "p_value": p, "method": "exact binomial"}
    stat = (abs(b01 - b10) - 1) ** 2 / n
    return {"b01": b01, "b10": b10, "statistic": float(stat), "p_value": float(stats.chi2.sf(stat, 1)),
            "method": "chi-square, continuity corrected"}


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
    keys = sorted(groups, key=str)
    sums = np.array([sum(groups[k]) for k in keys])
    cnts = np.array([len(groups[k]) for k in keys])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(sums), size=(n_boot, len(sums)))
    boots = sums[idx].sum(axis=1) / cnts[idx].sum(axis=1)
    return {"mean": float(values.mean()), "lo": float(np.percentile(boots, 2.5)),
            "hi": float(np.percentile(boots, 97.5)), "n_clusters": int(len(sums))}


def regret_ci(values, clusters, n_boot: int = B, seed: int = SEED) -> dict:
    """$ regret (policy loss - reference loss): mean and clustered-bootstrap 95% interval over worlds / projects."""
    return clustered_bootstrap(values, clusters, n_boot, seed)


def brier(p, y) -> float:
    p, y = np.asarray(p, float), np.asarray(y, float)
    return float(np.mean((p - y) ** 2)) if len(p) else float("nan")


def reliability_bins(p, y, n_bins: int = 10) -> list[dict]:
    """Non-empty bins of predicted probability: [bin_lo, bin_hi) (last bin closed), n, mean_p, observed freq."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    out = []
    for i in range(n_bins):
        lo, hi = i / n_bins, (i + 1) / n_bins
        m = (p >= lo) & ((p < hi) if i < n_bins - 1 else (p <= hi))
        if m.any():
            out.append({"bin_lo": lo, "bin_hi": hi, "n": int(m.sum()), "mean_p": float(p[m].mean()),
                        "freq": float(y[m].mean())})
    return out


def mae(a, b) -> float:
    a, b = np.asarray(a, float), np.asarray(b, float)
    return float(np.mean(np.abs(a - b))) if len(a) else float("nan")


# --------------------------------------------------------------------------- loading


def is_scored(r: dict) -> bool:
    return r.get("verdict") in ("pass", "fail")


def load_records(runs_dir: Path = RUNS_DIR) -> list[dict]:
    """Latest record per (suite, split, model, item); a scored record always beats a pending / n/a one."""
    best: dict[tuple, tuple] = {}
    for f in sorted(Path(runs_dir).glob("*/records.jsonl")):
        if f.parent.name.startswith("_"):
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            ver = str(r.get("dataset_version") or "").split(":")[0] if r["split"] == "heldout" else ""
            key = (r["suite"], r["split"], r["model_id"], r["item_id"], ver)
            rank = (is_scored(r), r["run_id"])
            if key not in best or rank >= best[key][0]:
                best[key] = (rank, r)
    # A held-out split regenerated under a new generator version (a re-sealed gold, logged as an amendment) keeps the
    # earlier version's records as their own rows: split "heldout (superseded <version>)".
    latest: dict[str, tuple] = {}
    for (suite, split, _, _, ver), (rank, r) in best.items():
        if split == "heldout" and is_scored(r) and (suite not in latest or r["run_id"] > latest[suite][0]):
            latest[suite] = (r["run_id"], ver)
    built = {(k[0], k[1]) for k in best if not str(best[k][1].get("dataset_version") or "").startswith("pending")}
    out = []
    for k in sorted(best):
        r = best[k][1]
        suite, split, ver = k[0], k[1], k[4]
        if str(r.get("dataset_version") or "").startswith("pending") and (suite, split) in built:
            continue  # placeholder records from before the track existed: superseded by real runs
        if split == "heldout" and suite in latest and ver != latest[suite][1]:
            r = {**r, "split": f"heldout (superseded {ver})"}
        out.append(r)
    return out


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v))


REGRET_SLICES = {"cib-c5": ["reservation-available"],  # preregistered (PREREGISTRATION v2.4, H3)
                 "cib-c8": ["mandatory-present", "budget-binding", "misspecified-probabilities",
                            "joint-information-interaction"]}  # preregistered (Amendment 3, H4)


def summarise(records: list[dict], reference: str = "criticalpath-v5") -> list[dict]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in records:
        groups[(r["suite"], r["split"], r["model_id"])].append(r)
    rows = []
    for (suite, split, model), rs in sorted(groups.items()):
        scored = [r for r in rs if is_scored(r)]
        statuses: dict[str, int] = defaultdict(int)
        for r in rs:
            statuses[r["status"]] += 1
        row = {"suite": suite, "split": split, "model_id": model, "kind": rs[0].get("kind"),
               "n_items": len(rs), "n_scored": len(scored), "statuses": dict(sorted(statuses.items())),
               "dataset_version": rs[0].get("dataset_version"), "runs": sorted({r["run_id"] for r in rs}),
               "git_commits": sorted({r.get("git_commit", "") for r in rs})}
        if scored:
            k = sum(r["verdict"] == "pass" for r in scored)
            lo, hi = wilson(k, len(scored))
            clusters = [r.get("source_instance", r["item_id"]) for r in scored]
            cb = clustered_bootstrap([r["verdict"] == "pass" for r in scored], clusters)
            metrics: dict[str, list] = defaultdict(list)
            mclus: dict[str, list] = defaultdict(list)
            for r, c in zip(scored, clusters):
                for m, v in (r.get("metrics") or {}).items():
                    if _num(v):
                        metrics[m].append(float(v))
                        mclus[m].append(c)
            metric_ci = {}
            for m in sorted(metrics):
                ci = clustered_bootstrap(metrics[m], mclus[m])
                metric_ci[m] = {"mean": ci["mean"], "lo": ci["lo"], "hi": ci["hi"], "n": len(metrics[m])}
            costs = [r.get("cost_usd") for r in scored]
            lat = [r["latency_ms"] for r in scored if r.get("latency_ms") is not None]
            row.update({"status": "scored", "n_pass": k, "accuracy": k / len(scored), "wilson_lo": lo,
                        "wilson_hi": hi, "cluster_lo": cb["lo"], "cluster_hi": cb["hi"],
                        "detectable_half_width": detectable_half_width(len(scored)),
                        "metric_means": {m: v["mean"] for m, v in metric_ci.items()}, "metric_ci": metric_ci,
                        "cost_usd_total": None if any(c is None for c in costs) else float(sum(costs)),
                        "cost_estimated": any(bool(r.get("cost_estimated")) for r in scored),
                        "latency_ms_mean": float(np.mean(lat)) if lat else None,
                        "latency_ms_p50": float(np.percentile(lat, 50)) if lat else None,
                        "latency_ms_p90": float(np.percentile(lat, 90)) if lat else None,
                        "failed_runs": sum(r["status"] == "error" for r in scored)})
            if "regret_usd" in metrics:
                row["regret"] = regret_ci(metrics["regret_usd"], mclus["regret_usd"])
            pr = [(float(r["metrics"]["p_pred"]), float(r["metrics"]["realised"])) for r in scored
                  if _num((r.get("metrics") or {}).get("p_pred")) and _num((r.get("metrics") or {}).get("realised"))]
            if pr:
                p, y = zip(*pr)
                row["brier"] = brier(p, y)
                row["reliability_bins"] = reliability_bins(p, y)
        else:
            row["status"] = ", ".join(sorted(statuses))
        rows.append(row)
    # paired comparisons vs the reference system on shared items
    by = {(r["suite"], r["split"], r["model_id"], r["item_id"]): r for r in records if is_scored(r)}
    for row in rows:
        if row["status"] != "scored" or row["model_id"] == reference:
            continue
        a, b = [], []
        for (s, sp, m, it), r in sorted(by.items()):
            if (s, sp, m) == (row["suite"], row["split"], row["model_id"]) and (s, sp, reference, it) in by:
                a.append(r["verdict"] == "pass")
                b.append(by[(s, sp, reference, it)]["verdict"] == "pass")
        if a:
            row["diff_vs_reference"] = {"reference": reference, **paired_bootstrap(a, b)}
            row["mcnemar_vs_reference"] = {"reference": reference, **mcnemar(a, b)}
        # $ regret (C5, preregistered H2/H3): paired bootstrap of item regret (this system - reference) overall and
        # on the preregistered tag slices; positive = this system loses more money than the reference.
        for tag in [None] + REGRET_SLICES.get(row["suite"], []):
            ra, rb = [], []
            for (s, sp, m, it), r in sorted(by.items()):
                if (s, sp, m) != (row["suite"], row["split"], row["model_id"]) or (s, sp, reference, it) not in by:
                    continue
                if tag is not None and tag not in (r.get("tags") or []):
                    continue
                x = (r.get("metrics") or {}).get("regret_usd")
                y = (by[(s, sp, reference, it)].get("metrics") or {}).get("regret_usd")
                if _num(x) and _num(y):
                    ra.append(float(x))
                    rb.append(float(y))
            if ra:
                row.setdefault("regret_diff_vs_reference", {})["all" if tag is None else tag] = {
                    "reference": reference, **paired_bootstrap(ra, rb)}
    return rows


# --------------------------------------------------------------------------- tables


def _pct(x) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.1f}%"


def _g(x) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.4g}"


def markdown(rows: list[dict], figure_notes: Optional[dict] = None) -> str:
    out = ["# Benchmark leaderboard (generated by bench/report.py from saved records only)", "",
           "Wilson 95% intervals (unweighted binary). Paired bootstrap difference and McNemar test vs "
           "criticalpath-v5 on shared items. Other metrics: mean [clustered-bootstrap 95%] by source instance. "
           "Pending / n/a / budget-exhausted rows are not scores. Costs are estimates (tokens x models.yaml price) "
           "unless marked otherwise.", ""]
    for (suite, split) in sorted({(r["suite"], r["split"]) for r in rows}):
        rs = [x for x in rows if (x["suite"], x["split"]) == (suite, split)]
        out += [f"## {suite} ({split})", ""]
        ns = sorted({r["n_scored"] for r in rs if r["status"] == "scored"})
        if ns:
            out += ["Detectable effect: 95% Wilson half-width at p = 0.5 is "
                    + ", ".join(f"±{100 * detectable_half_width(n):.1f} pp at n = {n}" for n in ns) + ".", ""]
        out += ["| model | status | n | accuracy | Wilson 95% | cluster-bootstrap 95% | other metrics | "
                "diff vs criticalpath-v5 [95%] | McNemar p | cost USD | mean latency ms |",
                "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in rs:
            if r["status"] != "scored":
                out.append(f"| {r['model_id']} | {r['status']} | {r['n_items']} | not scored | | | | | | | |")
                continue
            parts = [f"{k}={_g(v['mean'])} [{_g(v['lo'])}, {_g(v['hi'])}]" for k, v in sorted(r["metric_ci"].items())]
            if "brier" in r:
                parts.append(f"brier={_g(r['brier'])}")
            for k, v in sorted((r.get("regret_diff_vs_reference") or {}).items()):
                parts.append(f"regret-vs-criticalpath-v5[{k}]={_g(v['diff'])} [{_g(v['lo'])}, {_g(v['hi'])}] (n={v['n']})")
            mm = "; ".join(parts)
            d = r.get("diff_vs_reference")
            ds = f"{100 * d['diff']:+.1f} pp [{100 * d['lo']:+.1f}, {100 * d['hi']:+.1f}]" if d else ""
            mc = r.get("mcnemar_vs_reference")
            ms = f"{mc['p_value']:.3g} ({mc['b10']}/{mc['b01']})" if mc else ""
            cost = "unknown" if r["cost_usd_total"] is None else (
                f"{r['cost_usd_total']:.4f}" + (" (est.)" if r["cost_estimated"] else ""))
            lat = "" if r["latency_ms_mean"] is None else f"{r['latency_ms_mean']:.1f}"
            out.append(f"| {r['model_id']} | scored | {r['n_scored']} | {_pct(r['accuracy'])} "
                       f"({r['n_pass']}/{r['n_scored']}) | [{_pct(r['wilson_lo'])}, {_pct(r['wilson_hi'])}] | "
                       f"[{_pct(r['cluster_lo'])}, {_pct(r['cluster_hi'])}] | {mm} | {ds} | {ms} | {cost} | {lat} |")
        out.append("")
    if figure_notes is not None:
        out += ["## Figures", ""]
        for name in sorted(figure_notes):
            out.append(f"- {name}: {figure_notes[name]}")
        out.append("")
    return "\n".join(out)


# --------------------------------------------------------------------------- charts

INK, INK2, GRID, BAR = "#191919", "#666666", "#e6e6e6", "#257de0"  # reference palette, light mode
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


def _err(x: float, lo: float, hi: float) -> list:
    """Asymmetric error bar lengths, clamped at 0 (float round-off can put an end a hair inside the point)."""
    return [[max(0.0, x - lo)], [max(0.0, hi - x)]]


def _plt():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def _style(ax) -> None:
    ax.grid(color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(length=0, labelsize=8, colors=INK2)


def _colors(models: list[str]) -> dict[str, str]:
    """Fixed categorical order by sorted model id; a 9th+ series folds into grey (never a generated hue)."""
    return {m: (SERIES[i] if i < len(SERIES) else INK2) for i, m in enumerate(sorted(set(models)))}


def _save(fig, path: Path, run_ids: list[str], extra: str = "") -> Path:
    ids = sorted(set(run_ids))
    foot = "runs: " + ", ".join(ids) + (f"  |  {extra}" if extra else "")
    fig.text(0.01, 0.005, "\n".join(textwrap.wrap(foot, 170)), fontsize=5, color=INK2, va="bottom")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, metadata={"Description": "generated by bench/report.py from runs: " + ", ".join(ids)})
    _plt().close(fig)
    return path


def charts(rows: list[dict], out: Path) -> list[Path]:
    """Per-suite accuracy charts (one bar per system, Wilson 95%), saved in the report directory."""
    plt = _plt()
    paths = []
    for (suite, split) in sorted({(r["suite"], r["split"]) for r in rows}):
        rs = [x for x in rows if (x["suite"], x["split"]) == (suite, split)]
        fig, ax = plt.subplots(figsize=(7.5, 0.45 * len(rs) + 1.6), dpi=150)
        for i, r in enumerate(rs):
            y = len(rs) - 1 - i
            if r["status"] == "scored":
                ax.barh(y, r["accuracy"], height=0.55, color=BAR, edgecolor="white", linewidth=2)
                ax.errorbar(r["accuracy"], y, xerr=_err(r["accuracy"], r["wilson_lo"], r["wilson_hi"]),
                            fmt="none", ecolor=INK, elinewidth=1.2, capsize=3)
                ax.text(min(r["wilson_hi"], 1.0) + 0.02, y, f"{100 * r['accuracy']:.0f}% (n={r['n_scored']})",
                        va="center", fontsize=8, color=INK)
            else:
                ax.text(0.01, y, r["status"], va="center", fontsize=8, color=INK2, style="italic")
        ax.set_yticks(range(len(rs)), [r["model_id"] for r in reversed(rs)], fontsize=8, color=INK)
        ax.set_xlim(0, 1.25)
        ax.set_ylim(-0.6, len(rs) - 0.2)
        ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0], ["0%", "25%", "50%", "75%", "100%"], fontsize=8, color=INK2)
        _style(ax)
        ax.grid(axis="y", visible=False)
        ax.set_title(f"{suite} ({split}): items fully correct, Wilson 95% interval", fontsize=9, color=INK, loc="left")
        fig.tight_layout(rect=(0, 0.04, 1, 1))
        paths.append(_save(fig, out / f"accuracy_{suite}_{split}.png", [i for r in rs for i in r["runs"]]))
    return paths


def _fig_public(rows, fig_dir) -> tuple[Optional[Path], str]:
    plt = _plt()
    pub = [r for r in rows if r["suite"] in ("p1", "p2", "p3")]
    sc = [r for r in pub if r["status"] == "scored"]
    if not sc:
        return None, "skipped: no scored public-benchmark records"
    col = _colors([r["model_id"] for r in sc])
    fig, ax = plt.subplots(figsize=(7.5, 0.4 * len(sc) + 1.8), dpi=150)
    labels = []
    for i, r in enumerate(sc):
        y = len(sc) - 1 - i
        ax.barh(y, r["accuracy"], height=0.6, color=col[r["model_id"]], edgecolor="white", linewidth=2)
        ax.errorbar(r["accuracy"], y, xerr=_err(r["accuracy"], r["wilson_lo"], r["wilson_hi"]),
                    fmt="none", ecolor=INK, elinewidth=1, capsize=2)
        ax.text(min(r["wilson_hi"], 1.0) + 0.02, y, f"{100 * r['accuracy']:.0f}% (n={r['n_scored']})", va="center",
                fontsize=7, color=INK)
        labels.append(f"{r['suite']} {r['split']} · {r['model_id']}")
    ax.set_yticks(range(len(sc)), list(reversed(labels)), fontsize=7, color=INK)
    ax.set_xlim(0, 1.25)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0], ["0%", "25%", "50%", "75%", "100%"])
    _style(ax)
    ax.grid(axis="y", visible=False)
    if len(col) >= 2:
        handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in col.values()]
        ax.legend(handles, list(col), fontsize=7, frameon=False, loc="lower right", bbox_to_anchor=(1.0, 1.0),
                  ncol=min(4, len(col)))
    ax.set_title("Public benchmarks P1-P3: correct, Wilson 95% interval", fontsize=9, color=INK, loc="left")
    pend = sorted({f"{r['suite']}/{r['model_id']}" for r in pub if r["status"] != "scored"})
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    p = _save(fig, fig_dir / "1_public_benchmarks.png", [i for r in pub for i in r["runs"]],
              ("not scored: " + ", ".join(pend)) if pend else "")
    return p, f"{p.name} from {len({i for r in sc for i in r['runs']})} run(s)"


def _fig_complexity(records, fig_dir) -> tuple[Optional[Path], str]:
    plt = _plt()
    rs = [r for r in records if r["suite"].startswith("cib-") and is_scored(r)
          and _num((r.get("complexity") or {}).get("n_activities"))]
    if not rs:
        return None, "skipped: no scored CIB records with complexity.n_activities"
    suites = sorted({r["suite"] for r in rs})
    col = _colors(sorted({r["model_id"] for r in rs}))
    fig, axes = plt.subplots(1, len(suites), figsize=(3.6 * len(suites) + 0.6, 3.4), dpi=150, squeeze=False)
    for ax, s in zip(axes[0], suites):
        for m in sorted({r["model_id"] for r in rs if r["suite"] == s}):
            pts = defaultdict(list)
            for r in rs:
                if r["suite"] == s and r["model_id"] == m:
                    pts[int(r["complexity"]["n_activities"])].append(r["verdict"] == "pass")
            xs = sorted(pts)
            ax.plot(xs, [np.mean(pts[x]) for x in xs], color=col[m], linewidth=2, marker="o", markersize=4,
                    label=m)
        ax.set_ylim(-0.05, 1.05)
        ax.set_title(s, fontsize=8, color=INK, loc="left")
        ax.set_xlabel("activities in the network", fontsize=7, color=INK2)
        _style(ax)
    axes[0][0].set_ylabel("share fully correct", fontsize=7, color=INK2)
    if len(col) >= 2:
        axes[0][-1].legend(fontsize=6, frameon=False)
    fig.suptitle("Accuracy against complexity (CIB)", fontsize=9, color=INK, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.06, 1, 0.95))
    p = _save(fig, fig_dir / "2_accuracy_vs_complexity.png", [r["run_id"] for r in rs])
    return p, f"{p.name}"


def _fig_cost(rows, fig_dir) -> tuple[Optional[Path], str]:
    plt = _plt()
    pts = [r for r in rows if r["status"] == "scored" and r["cost_usd_total"] is not None and r["n_scored"]]
    if not pts:
        return None, "skipped: no scored rows with known cost"
    fig, ax = plt.subplots(figsize=(6.5, 4), dpi=150)
    for r in pts:
        cpi = r["cost_usd_total"] / r["n_scored"]
        ax.scatter([cpi], [r["accuracy"]], s=36, color=BAR, edgecolor="white", linewidth=2, zorder=3)
        ax.annotate(f"{r['model_id']} ({r['suite']}/{r['split']})", (cpi, r["accuracy"]), textcoords="offset points",
                    xytext=(6, 4), fontsize=6, color=INK)
    pend = sorted({r["model_id"] for r in rows if r["status"] != "scored"})
    ax.set_xlabel("cost per item, USD (estimated)", fontsize=8, color=INK2)
    ax.set_ylabel("share fully correct", fontsize=8, color=INK2)
    ax.set_ylim(-0.05, 1.1)
    _style(ax)
    ax.set_title("Cost against accuracy (scored rows only)", fontsize=9, color=INK, loc="left")
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    p = _save(fig, fig_dir / "3_cost_vs_accuracy.png", [i for r in rows for i in r["runs"]],
              ("not scored: " + ", ".join(pend)) if pend else "")
    return p, p.name


def _fig_regret(rows, fig_dir) -> tuple[Optional[Path], str]:
    plt = _plt()
    rs = [r for r in rows if r["status"] == "scored" and "regret" in r]
    if not rs:
        return None, "skipped: no scored records with regret_usd"
    fig, ax = plt.subplots(figsize=(7.5, 0.4 * len(rs) + 1.6), dpi=150)
    for i, r in enumerate(rs):
        y = len(rs) - 1 - i
        g = r["regret"]
        ax.barh(y, g["mean"], height=0.6, color=BAR, edgecolor="white", linewidth=2)
        ax.errorbar(g["mean"], y, xerr=_err(g["mean"], g["lo"], g["hi"]), fmt="none", ecolor=INK,
                    elinewidth=1, capsize=2)
        ax.text(max(g["hi"], g["mean"]), y, f"  ${g['mean']:,.0f}", va="center", fontsize=7, color=INK)
    ax.set_yticks(range(len(rs)), [f"{r['suite']} {r['split']} · {r['model_id']}" for r in reversed(rs)],
                  fontsize=7, color=INK)
    ax.axvline(0, color=INK2, linewidth=0.8)
    ax.set_xlabel("mean $ regret vs the exact reference (95% clustered bootstrap)", fontsize=7, color=INK2)
    _style(ax)
    ax.grid(axis="y", visible=False)
    ax.set_title("CIB policies and ablations: $ regret", fontsize=9, color=INK, loc="left")
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    p = _save(fig, fig_dir / "4_regret_policies_ablations.png", [i for r in rs for i in r["runs"]])
    return p, p.name


def _fig_calibration(rows, fig_dir) -> tuple[Optional[Path], str]:
    plt = _plt()
    rs = [r for r in rows if r["status"] == "scored" and r.get("reliability_bins")]
    if not rs:
        return None, "skipped: no scored records with p_pred and realised"
    keys = [f"{r['suite']}/{r['split']} {r['model_id']}" for r in rs]
    col = _colors(keys)
    fig, ax = plt.subplots(figsize=(5.2, 5.0), dpi=150)
    ax.plot([0, 1], [0, 1], color=INK2, linewidth=0.8, linestyle="--")
    for k, r in zip(keys, rs):
        bins = r["reliability_bins"]
        lab = f"{k} (Brier {r['brier']:.3f}"
        if "cost_at_target" in r.get("metric_ci", {}):
            lab += f", mean cost at target ${r['metric_ci']['cost_at_target']['mean']:,.0f}"
        ax.plot([b["mean_p"] for b in bins], [b["freq"] for b in bins], color=col[k], linewidth=2, marker="o",
                markersize=4, label=lab + ")")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_xlabel("predicted P(on time)", fontsize=8, color=INK2)
    ax.set_ylabel("realised on-time frequency", fontsize=8, color=INK2)
    _style(ax)
    ax.legend(fontsize=6, frameon=False, loc="upper left")
    ax.set_title("C4 reliability diagram", fontsize=9, color=INK, loc="left")
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    p = _save(fig, fig_dir / "5_calibration_c4.png", [i for r in rs for i in r["runs"]])
    return p, p.name


def _fig_verification(records, fig_dir) -> tuple[Optional[Path], str]:
    """C8: mean $ regret against the verification budget (items grouped into budget quartiles), per system."""
    plt = _plt()
    for split in ("heldout", "dev"):
        rs = [r for r in records if r["suite"] == "cib-c8" and r["split"] == split and is_scored(r)
              and _num((r.get("metrics") or {}).get("verification_budget"))
              and _num((r.get("metrics") or {}).get("regret_usd"))]
        if rs:
            break
    if not rs:
        return None, "pending: no scored cib-c8 records"
    budgets = sorted({float(r["metrics"]["verification_budget"]) for r in rs})
    edges = np.quantile(budgets, [0.25, 0.5, 0.75])
    col = _colors(sorted({r["model_id"] for r in rs}))
    fig, ax = plt.subplots(figsize=(6.5, 4), dpi=150)
    for m in sorted(col):
        pts = defaultdict(list)
        for r in rs:
            if r["model_id"] == m:
                pts[int(np.searchsorted(edges, float(r["metrics"]["verification_budget"]), side="right"))].append(
                    float(r["metrics"]["regret_usd"]))
        xs = sorted(pts)
        ax.plot(xs, [np.mean(pts[x]) for x in xs], color=col[m], linewidth=2, marker="o", markersize=4, label=m)
    ax.set_xticks(range(4))
    ax.set_xticklabels([f"Q{i + 1}" for i in range(4)], fontsize=7)
    ax.set_xlabel(f"verification budget quartile ({split}; edges ${edges[0]:,.0f} / ${edges[1]:,.0f} / "
                  f"${edges[2]:,.0f})", fontsize=8, color=INK2)
    ax.set_ylabel("mean $ regret vs gold", fontsize=8, color=INK2)
    _style(ax)
    if len(col) >= 2:
        ax.legend(fontsize=6, frameon=False)
    ax.set_title("C8 $ regret against verification budget", fontsize=9, color=INK, loc="left")
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    p = _save(fig, fig_dir / "6_verification_budget_c8.png", sorted({r["run_id"] for r in rs}))
    return p, p.name


def figures(records: list[dict], rows: list[dict], fig_dir: Path) -> dict[str, str]:
    """The six K6 charts. Returns {chart: file name or skip reason}; also writes fig_dir/README.md."""
    notes = {}
    for name, fn, arg in (("1 public benchmarks", _fig_public, rows), ("2 accuracy vs complexity", _fig_complexity, records),
                          ("3 cost vs accuracy", _fig_cost, rows), ("4 regret (policies, ablations)", _fig_regret, rows),
                          ("5 C4 calibration", _fig_calibration, rows), ("6 C8 verification budget", _fig_verification, records)):
        _, note = fn(arg, fig_dir)
        notes[name] = note
    fig_dir.mkdir(parents=True, exist_ok=True)
    (fig_dir / "README.md").write_text(
        "# Figures (generated by `python -m bench.report` from results/runs only; each PNG embeds its run ids)\n\n"
        + "\n".join(f"- {k}: {v}" for k, v in sorted(notes.items())) + "\n", encoding="utf-8", newline="\n")
    return notes


def _json_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    raise TypeError(type(o))


def _clean(o):
    """NaN -> None so summary.json is valid, stable JSON."""
    if isinstance(o, float) and math.isnan(o):
        return None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    return o


def main(argv=None) -> list[dict]:
    ap = argparse.ArgumentParser(description="Build the leaderboard and figures from saved run records.")
    ap.add_argument("--runs-dir", default=str(RUNS_DIR))
    ap.add_argument("--out", default=None, help="report directory (default <runs-dir>/_report)")
    ap.add_argument("--figures", default=None, help="figures directory (default results/figures)")
    ap.add_argument("--reference", default="criticalpath-v5")
    ap.add_argument("--no-charts", action="store_true")
    a = ap.parse_args(argv)
    runs_dir = Path(a.runs_dir)
    records = load_records(runs_dir)
    rows = summarise(records, a.reference)
    out = Path(a.out) if a.out else runs_dir / "_report"
    out.mkdir(parents=True, exist_ok=True)
    notes = None
    if not a.no_charts:
        charts(rows, out)
        notes = figures(records, rows, Path(a.figures) if a.figures else FIG_DIR)
    md = markdown(rows, notes)
    (out / "leaderboard.md").write_text(md, encoding="utf-8", newline="\n")
    (out / "summary.json").write_text(json.dumps(_clean(rows), indent=1, sort_keys=True, default=_json_default),
                                      encoding="utf-8", newline="\n")
    print(md)
    return rows


if __name__ == "__main__":
    main()
