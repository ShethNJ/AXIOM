"""Shared loading, statistics and output helpers for the Research Lab static figures (wRL-VIZ).

Every plotted number is computed here or in a figure module from the raw records; nothing is typed in. Every file a
figure reads goes through `FigureData.read_*`, which records its path and sha256 for the manifest.

Statistical method spec (orchestration/RESEARCH_LAB_BRIEF.md section 4), implemented exactly:
- proportions: Wilson score 95 %, z = 1.959963984540054;
- means of per-item metrics: cluster bootstrap over `source_instance` (fallback `item_id`), B = 10,000, percentile
  interval (numpy.percentile, linear), a fresh `numpy.random.default_rng(20261208)` per interval; clusters sorted by
  str(id); `idx = rng.integers(0, K, size=(B, K))`; statistic = sum of resampled cluster sums / sum of resampled
  cluster sizes (= mean over all items in the resampled clusters);
- paired differences: the same bootstrap on per-item differences (A - B on shared items);
- paired binary: exact two-sided McNemar, p = min(1, 2 * BinomCDF(min(b, c); b + c, 0.5)), p = 1 when b + c = 0.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT_ROOT = ROOT / "results" / "research_lab"
RUNS = ROOT / "results" / "runs"
REPORT = RUNS / "_report_floorfix" / "summary.json"
V2 = ROOT / "results" / "schedbench_v2"
CLI = ROOT / "results" / "cli_runs"
PUBLIC = ROOT / "results" / "public"
LEDGER = ROOT / "results" / "runs_ledger.json"

B = 10_000
SEED = 20261208
Z95 = 1.959963984540054
GAP_THRESHOLD = 0.05      # SCHEDBench "joint" = feasible and gap <= 5 % (KICKOFF_v5 pre-registered metric)
V2_HELDOUT_ANALYSED = 100  # SCHEDBench v2 protocol Amendment 3: first 100 e2e records in run order

CSV_COLUMNS = ["figure_id", "panel", "series", "x", "metric", "value", "ci_lo", "ci_hi", "n", "unit", "split",
               "ci_method", "source_ids"]

SPLIT = {
    "heldout": "held-out",
    "dev": "dev",
    "diagnostic": "diagnostic (items exposed during development)",
}
CI_WILSON = "Wilson score 95% (z=1.959963984540054)"
CI_BOOT = "cluster bootstrap 95% by source_instance, B=10000, seed 20261208, percentile"
CI_BOOT_PAIRED = "paired cluster bootstrap 95% by source_instance (A-B per item), B=10000, seed 20261208, percentile"
CI_MCNEMAR = "exact two-sided McNemar (binomial on discordant pairs)"

# Display names. "Axiom" is the CriticalPath engine (harness model id criticalpath-v5).
CIB_LABEL = {
    "criticalpath-v5": "Axiom",
    "criticalpath-v5-floorfix": "Axiom + floor fix",
    "criticalpath-v3": "v3 (no stochastic layer)",
    "oracle": "Oracle",
    "reference-policy": "Reference policy",
    "ablation-no-voi": "Ablation: no VOI",
    "ablation-no-reservations": "Ablation: no reservations",
    "ablation-one-step": "Ablation: one-step",
    "ablation-greedy-levers": "Ablation: greedy levers",
    "ablation-no-persistent-memory": "Ablation: no persistent memory",
    "ablation-allocate-only": "Ablation: allocate only",
    "ablation-exact-per-fact": "Ablation: exact per-fact",
    "policy-two-step": "Two-step policy",
    "baseline-act-now": "Baseline: act now",
    "baseline-chase-all": "Baseline: chase all",
    "baseline-critical-path-first": "Baseline: critical path first",
    "baseline-greedy-one-step": "Baseline: greedy one-step",
    "baseline-most-uncertain-first": "Baseline: most uncertain first",
    "baseline-latest-mention": "Baseline: latest mention",
    "baseline-latest-unquoted": "Baseline: latest unquoted",
    "baseline-random-k": "Baseline: random k",
    "baseline-verify-all": "Baseline: verify all",
    "baseline-verify-nothing": "Baseline: verify nothing",
    "claude-opus-5-5": "Claude Opus 5.5 (API)",
    "claude-haiku-5-5": "Claude Haiku 5.5 (API)",
    "claude-haiku-5-5+sandbox": "Claude Haiku 5.5 + sandbox",
    "gpt-frontier": "GPT frontier (API)",
    "gpt-light": "GPT light (API)",
    "gemini-frontier": "Gemini frontier (API)",
    "gemini-light": "Gemini light (API)",
}
AXIOM_IDS = {"criticalpath-v5", "criticalpath-v5-floorfix"}
ORACLE_IDS = {"oracle", "reference-policy"}

# SCHEDBench P2 model rows (results/cli_runs/<tag>/p2), medium effort, vendor CLIs (PLAN.md amendments 4-7).
P2_TAGS = {
    "agy-gemini-4-neon-medium": "Gemini 4 Neon medium (Antigravity CLI)",
    "cc-claude-opus-5-5-medium": "Claude Opus 5.5 medium (Claude Code)",
    "agy-claude-opus-5-5-medium": "Claude Opus 5.5 medium (Antigravity CLI)",
    "codex-gpt-6.2-sol-medium": "GPT-6.2-Sol medium (Codex CLI)",
}
# P1 / P3 / CIB C1 / C3 model rows (results/cli_runs/<vendor>/<suite>), PLAN.md amendments 1-3.
CLI_VENDORS = {
    "codex": "GPT-6.2-Astra xhigh (Codex CLI)",
    "agy": "Gemini 4 Neon xhigh (Antigravity CLI)",
    "claude": "Claude Opus 5.5 (Claude Code, batched)",
}


def rel(path: Path) -> str:
    return Path(path).resolve().relative_to(ROOT).as_posix()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_commit() -> str:
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                               capture_output=True, text=True, check=True).stdout.strip()
        return head + ("+dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


# --------------------------------------------------------------------------- statistics


def wilson(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    z = Z95
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def cluster_bootstrap(values: Iterable[float], clusters: Iterable[Any]) -> dict:
    """Mean with the brief's cluster-bootstrap 95 % percentile interval (B = 10,000, seed 20261208)."""
    values = np.asarray(list(values), float)
    clusters = list(clusters)
    if len(values) == 0:
        return {"mean": float("nan"), "lo": float("nan"), "hi": float("nan"), "n": 0, "k": 0}
    groups: dict = defaultdict(list)
    for v, c in zip(values, clusters):
        groups[c].append(v)
    keys = sorted(groups, key=str)
    sums = np.array([sum(groups[k]) for k in keys], float)
    cnts = np.array([len(groups[k]) for k in keys], float)
    rng = np.random.default_rng(SEED)
    idx = rng.integers(0, len(keys), size=(B, len(keys)))
    boots = sums[idx].sum(axis=1) / cnts[idx].sum(axis=1)
    return {"mean": float(values.mean()), "lo": float(np.percentile(boots, 2.5)),
            "hi": float(np.percentile(boots, 97.5)), "n": int(len(values)), "k": int(len(keys))}


def paired_bootstrap(a: dict, b: dict, clusters: dict) -> dict:
    """a, b: item_id -> value. Mean of (a - b) over shared items with the cluster bootstrap."""
    shared = sorted(set(a) & set(b))
    d = [a[i] - b[i] for i in shared]
    out = cluster_bootstrap(d, [clusters.get(i, i) for i in shared])
    out["items"] = shared
    return out


def mcnemar_exact(a: dict, b: dict) -> dict:
    """a, b: item_id -> bool. b_ = A right & B wrong, c_ = A wrong & B right (shared items)."""
    from scipy import stats

    shared = sorted(set(a) & set(b))
    bb = sum(1 for i in shared if a[i] and not b[i])
    cc = sum(1 for i in shared if (not a[i]) and b[i])
    n = bb + cc
    p = 1.0 if n == 0 else min(1.0, 2.0 * float(stats.binom.cdf(min(bb, cc), n, 0.5)))
    return {"b": bb, "c": cc, "p": p, "n": len(shared)}


# --------------------------------------------------------------------------- figure data collector


@dataclass
class FigureData:
    figure_id: str
    slug: str
    title: str = ""
    rows: list = field(default_factory=list)
    sources: dict = field(default_factory=dict)   # relative path -> sha256
    facts: dict = field(default_factory=dict)     # values quoted in FIGURES.md, all computed
    notes: list = field(default_factory=list)
    split_labels: set = field(default_factory=set)

    # ---- sources
    def touch(self, path: Path) -> Path:
        path = Path(path)
        self.sources[rel(path)] = sha256_file(path)
        return path

    def read_json(self, path: Path):
        return json.loads(self.touch(path).read_text(encoding="utf-8"))

    def read_jsonl(self, path: Path) -> list[dict]:
        text = self.touch(path).read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    # ---- rows
    def add(self, panel: str, series: str, x: Any, metric: str, value: Optional[float], *, ci_lo=None, ci_hi=None,
            n: Optional[int] = None, unit: str = "", split: str = "", ci_method: str = "",
            source_ids: Iterable[str] | str = "") -> None:
        if split:
            self.split_labels.add(split)
        if not isinstance(source_ids, str):
            source_ids = ";".join(sorted(set(source_ids)))
        self.rows.append({
            "figure_id": self.figure_id, "panel": panel, "series": series, "x": "" if x is None else str(x),
            "metric": metric, "value": _fmt(value), "ci_lo": _fmt(ci_lo), "ci_hi": _fmt(ci_hi),
            "n": "" if n is None else str(int(n)), "unit": unit, "split": split, "ci_method": ci_method,
            "source_ids": source_ids,
        })

    def add_not_run(self, panel: str, series: str, status: str, n: Optional[int], split: str,
                    source_ids: Iterable[str] | str) -> None:
        """A pending / n/a row: shown as 'not run', value empty (never zero). x carries the recorded status."""
        self.add(panel, series, status, "not_run", None, n=n, split=split, source_ids=source_ids)

    def write_csv(self, out_root: Path) -> Path:
        path = out_root / "data" / f"{self.figure_id}_{self.slug}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CSV_COLUMNS, lineterminator="\n")
            w.writeheader()
            for r in self.rows:
                w.writerow(r)
        return path


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (bool, np.bool_)):
        return "1" if v else "0"
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    v = float(v)
    if math.isnan(v):
        return ""
    return repr(v)


# --------------------------------------------------------------------------- CIB (results/runs)


def _is_scored(r: dict) -> bool:
    return r.get("verdict") in ("pass", "fail")


def cib_summary(fd: FigureData) -> list[dict]:
    return fd.read_json(REPORT)


def cib_row(fd: FigureData, suite: str, split: str, model_id: str) -> dict:
    rows = [r for r in cib_summary(fd) if r["suite"] == suite and r["split"] == split and r["model_id"] == model_id]
    if len(rows) != 1:
        raise KeyError((suite, split, model_id, len(rows)))
    return rows[0]


def cib_rows(fd: FigureData, suite: str, split: str) -> list[dict]:
    return [r for r in cib_summary(fd) if r["suite"] == suite and r["split"] == split]


def cib_records(fd: FigureData, suite: str, split: str, model_id: str) -> list[dict]:
    """Item records for one report row: exactly the run ids the report used (summary.json 'runs'), latest record per
    item (a scored record beats a pending one, then the later run id), as bench/report.py load_records does."""
    row = cib_row(fd, suite, split, model_id)
    best: dict[str, tuple] = {}
    for run in row["runs"]:
        for r in fd.read_jsonl(RUNS / run / "records.jsonl"):
            if r["model_id"] != model_id or r["suite"] != suite or r["split"] != split.split(" ")[0]:
                continue
            rank = (_is_scored(r), r["run_id"])
            if r["item_id"] not in best or rank >= best[r["item_id"]][0]:
                best[r["item_id"]] = (rank, r)
    out = [best[k][1] for k in sorted(best)]
    if len(out) != row["n_items"]:
        raise ValueError(f"{suite}/{split}/{model_id}: {len(out)} records, report says {row['n_items']}")
    return out


def cluster_of(r: dict) -> str:
    return r.get("source_instance") or r["item_id"]


def label(model_id: str) -> str:
    return CIB_LABEL.get(model_id, model_id)


# --------------------------------------------------------------------------- SCHEDBench v2 + P2 model rows


def v2_records(fd: FigureData, split: str, system: str) -> list[dict]:
    """split 'heldout' | 'diagnostic'; system 'e2e' | 'legacy'. Held-out e2e: the first 100 records in run order
    (protocol Amendment 3); held-out legacy: all 240 (pair it to the analysed e2e items yourself)."""
    name = "e2e_b5.0_w8_s0.jsonl" if system == "e2e" else "legacy_bNone_w8_s0.jsonl"
    recs = fd.read_jsonl(V2 / split / name)
    if split == "heldout" and system == "e2e":
        recs = recs[:V2_HELDOUT_ANALYSED]
    return recs


def p2_model_records(fd: FigureData, tag: str) -> dict[str, dict]:
    out = {}
    for f in sorted((CLI / tag / "p2").glob("*.json")):
        r = fd.read_json(f)
        out[r["item_id"]] = r
    return out


def p2_outcome(r: Optional[dict]) -> str:
    """Outcome class of one P2 model record (None = never sent).
    near_optimal: scored correct (feasible and gap <= 5 %); feasible_suboptimal: feasible, gap > 5 %;
    invalid: an answer was returned but it is infeasible / unparseable; no_answer: timeout or error (classifier stop);
    not_attempted: vendor quota stop or never sent (PLAN.md amendments 5-6: not attempted, not a failure)."""
    if r is None or r["status"] == "quota_exhausted":
        return "not_attempted"
    if r["status"] in ("timeout", "error"):
        return "no_answer"
    sc = r.get("score") or {}
    if sc.get("correct"):
        return "near_optimal"
    if (sc.get("metrics") or {}).get("feasible"):
        return "feasible_suboptimal"
    return "invalid"


def v2_outcome(r: dict) -> str:
    if r.get("joint"):
        return "near_optimal"
    if r.get("feasible"):
        return "feasible_suboptimal"
    return "invalid" if r.get("parsed") else "invalid"


def cli_suite_records(fd: FigureData, vendor: str, suite: str) -> dict[str, dict]:
    out = {}
    for f in sorted((CLI / vendor / suite).glob("*.json")):
        r = fd.read_json(f)
        out[r["item_id"]] = r
    return out
