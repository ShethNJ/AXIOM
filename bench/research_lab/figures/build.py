"""Build the Research Lab static figures F01-F14 (+ F15+) from raw records.

  python -m bench.research_lab.figures.build                 # every figure -> results/research_lab, FIGURES.md
  python -m bench.research_lab.figures.build --only F05      # one figure (comma-separated ids allowed)
  python -m bench.research_lab.figures.build --out <dir>     # write somewhere else (tests); FIGURES.md goes there too

Per figure: figures/F##_<slug>.{png,svg,pdf} (PNG 300 dpi, SVG text as text, PDF vector, metadata = figure id,
git commit, source ids), data/F##_<slug>.csv (one row per plotted number, brief section 3 columns), a manifest
entry with the sha256 of every file read, and a FIGURES.md section rendered from the module's DOC with computed facts.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import importlib
import json
from collections import defaultdict
from pathlib import Path

import matplotlib.pyplot as plt

from bench.research_lab import common, style

MODULES = [
    "f01_cib_coverage",
    "f02_c5_regret",
    "f03_c5_ablation",
    "f04_c5_paired",
    "f05_c8_policies",
    "f06_c8_floor",
    "f07_c4_calibration",
    "f08_sched_outcomes",
    "f09_sched_primary",
    "f10_sched_distributions",
    "f11_public_benchmarks",
    "f12_c6_memory",
    "f13_cost_accuracy",
    "f14_sched_certificates",
    "f15_c5_slices",
    "f16_sched_size",
]

REPRO = "C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only {id}"


def _load(name: str):
    return importlib.import_module(f"bench.research_lab.figures.{name}")


def available() -> dict[str, object]:
    out = {}
    for name in MODULES:
        try:
            mod = _load(name)
        except ModuleNotFoundError as e:
            if e.name == f"bench.research_lab.figures.{name}":
                continue
            raise
        out[mod.FIG_ID] = mod
    return out


def _source_summary(sources: dict) -> list[str]:
    """Group the sha-listed files for the doc: directories with many files are summarised by count."""
    by_dir = defaultdict(list)
    for p in sorted(sources):
        by_dir[str(Path(p).parent.as_posix())].append(p)
    lines = []
    for d, files in sorted(by_dir.items()):
        if len(files) > 3:
            lines.append(f"`{d}/` ({len(files)} files)")
        else:
            lines.extend(f"`{f}`" for f in files)
    return lines


def _run_ids(rows: list[dict]) -> list[str]:
    ids = set()
    for r in rows:
        for s in r["source_ids"].split(";"):
            if s:
                ids.add(s)
    return sorted(ids)


def render_doc(mod, fd: common.FigureData, files: list[str], csv_rel: str) -> str:
    doc = mod.DOC
    f = defaultdict(lambda: "?", fd.facts)

    def fmt(key: str) -> str:
        return doc.get(key, "").format_map(f).strip()

    src = _source_summary(fd.sources)
    ids = _run_ids(fd.rows)
    out = [f"## {mod.FIG_ID}: {fd.title}", "",
           f"![{mod.FIG_ID}]({files[0]})", "",
           f"Files: {', '.join(f'`{x}`' for x in files)}; data `{csv_rel}` ({len(fd.rows)} rows); "
           f"script `bench/research_lab/figures/{mod.__name__.rsplit('.', 1)[1]}.py`.", "",
           f"**Research question.** {fmt('question')}", "",
           "**Data source.** " + "; ".join(src) + ".", ""]
    if ids:
        out += ["**Source ids (as in the CSV).** " + ", ".join(f"`{i}`" for i in ids), ""]
    out += [f"**Metrics and units.** {fmt('metrics')}", "",
            f"**n and split.** {fmt('n')} Split labels used: " +
            ", ".join(f"*{s}*" for s in sorted(fd.split_labels)) + ".", "",
            f"**Statistical method.** {fmt('method')}", "",
            f"**Interpretation.** {fmt('interpretation')}", "",
            f"**Limitations.** {fmt('limitations')}", "",
            f"**Reproduce.** `{REPRO.format(id=mod.FIG_ID)}`", ""]
    return "\n".join(out)


def build_one(mod, out_root: Path, commit: str) -> dict:
    style.apply()
    fd = common.FigureData(mod.FIG_ID, mod.SLUG, mod.TITLE)
    fig = mod.build(fd)
    stem = f"{mod.FIG_ID}_{mod.SLUG}"
    fig_dir = out_root / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    ids = _run_ids(fd.rows)
    desc = f"{mod.FIG_ID} | git {commit} | sources: " + ", ".join(ids)
    files = []
    fig.savefig(fig_dir / f"{stem}.png", dpi=300, metadata={"Title": fd.title, "Description": desc,
                                                             "Software": "bench.research_lab"})
    fig.savefig(fig_dir / f"{stem}.svg", metadata={"Title": fd.title, "Description": desc, "Date": None,
                                                    "Identifier": mod.FIG_ID})
    fig.savefig(fig_dir / f"{stem}.pdf", metadata={"Title": fd.title, "Subject": desc, "Keywords": mod.FIG_ID,
                                                    "CreationDate": None, "ModDate": None})
    plt.close(fig)
    for ext in ("png", "svg", "pdf"):
        files.append(f"figures/{stem}.{ext}")
    csv_path = fd.write_csv(out_root)
    csv_rel = f"data/{csv_path.name}"
    doc_md = render_doc(mod, fd, [f"results/research_lab/{x}" for x in files], f"results/research_lab/{csv_rel}")
    (fig_dir / f"{stem}.md").write_text(doc_md, encoding="utf-8")
    return {
        "id": mod.FIG_ID,
        "title": fd.title,
        "files": files,
        "data_csv": csv_rel,
        "script": f"bench/research_lab/figures/{mod.__name__.rsplit('.', 1)[1]}.py",
        "sources": [{"path": p, "sha256": s} for p, s in sorted(fd.sources.items())],
        "split_labels": sorted(fd.split_labels),
        "notes": fd.notes,
        "n_rows": len(fd.rows),
        "git_commit": commit,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
    }


DOC_HEADER = """# Research Lab figures (static, wRL-VIZ)

Generated by `bench/research_lab/figures/build.py` from raw records; every number on a figure and in this file is
computed from the files listed per figure (sha256 in `results/research_lab/manifest.json`). Do not edit by hand:
re-run `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build`.

"Axiom" is the CriticalPath engine (harness model id `criticalpath-v5`; SCHEDBench v2 row `e2e`).

## Conventions shared by every figure

- **Data contract.** One CSV per figure, `results/research_lab/data/F##_<slug>.csv`, one row per plotted number, columns
  `figure_id, panel, series, x, metric, value, ci_lo, ci_hi, n, unit, split, ci_method, source_ids`. `x` is the
  category or item id the number is plotted at. Rows with `metric = not_run` are systems that were not run; their
  `value` is empty (never zero) and `x` holds the recorded status (e.g. `pending: no credentials`). Count rows carry
  `n` = the denominator. Rows with metric names starting `mcnemar_` hold the test outputs (b, c, p) shown on a panel.
- **Statistics** (brief section 4). Proportions: Wilson score 95 % (z = 1.959963984540054). Means of per-item metrics:
  cluster bootstrap over `source_instance` (fallback `item_id`), B = 10,000, percentile interval, a fresh
  `numpy.random.default_rng(20261208)` per interval, clusters sorted by `str(id)`, `idx = rng.integers(0, K,
  size=(B, K))`, statistic = sum of resampled cluster sums / sum of resampled cluster sizes, `numpy.percentile`
  (linear) at 2.5 and 97.5. Paired differences: the same bootstrap on per-item differences A − B over shared items.
  Paired binary: exact two-sided McNemar, p = min(1, 2·BinomCDF(min(b, c); b + c, ½)), b = A right & B wrong,
  c = A wrong & B right. ECDFs and scatter points are raw per-item values; no smoothing. Only the tests listed per
  figure are run.
- **Split labels** are printed on every panel: *held-out*, *diagnostic (items exposed during development)*, *dev*.
  A comparison on exposed items is never called a held-out result.
- **Money.** CIB regret and loss are **modeled $** (synthetic worlds). Model-row cost is **API-equivalent** (tokens ×
  public list price, `results/runs_ledger.json`); **actual spend was $0** (subscription quota). Axiom runs on local
  CPU ($0).
- **Deterministic engine vs end-to-end.** Engine rows that read structured input (CIB `project.json`, TCP gold
  structure) are labelled and separated by a divider from rows where a model reads text.
- **Style.** Emphasis form: Axiom is the only hue (amber `#d97706`); comparators are warm greys (`#57534e`,
  `#78716c`, `#a8a29e`, `#d6d3d1`) told apart by marker shape and direct labels; oracle / reference = dashed outline
  with no fill; CI whiskers `#44403c`; outcome stacks use an ordinal stone ramp (best = darkest) with hatch / dashed
  outline for "no answer" / "not attempted". Font: {font}.
- **Palette validation** (`dataviz/scripts/validate_palette.js`, light mode, white surface), run on
  `#d97706,#57534e,#78716c,#a8a29e`: lightness band PASS; CVD separation PASS (worst adjacent ΔE 10.8);
  chroma floor FAIL and normal-vision floor FAIL for the grey pairs (ΔE 10.9); contrast WARN for `#a8a29e` (2.52:1).
  These failures are expected for an emphasis palette: the greys are deliberately not a categorical identity
  channel. Identity among comparators is carried by marker shape and a direct label on every row, never by grey
  shade alone; the accent-vs-grey pair (`#d97706,#57534e`) passes CVD (ΔE 20.2), normal-vision (ΔE 26.6) and
  contrast. `#a8a29e` marks always carry a label (contrast relief).

"""


def write_docs(out_root: Path, path: Path) -> None:
    sections = sorted((out_root / "figures").glob("F*_*.md"), key=lambda p: (int(p.name[1:3]), p.name))
    body = DOC_HEADER.replace("{font}", style.font_family())
    body += "\n".join(p.read_text(encoding="utf-8") for p in sections)
    path.write_text(body, encoding="utf-8")


def main(argv=None) -> list[dict]:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", default="", help="comma-separated figure ids, e.g. F05,F06")
    ap.add_argument("--out", default=str(common.OUT_ROOT))
    ap.add_argument("--no-docs", action="store_true")
    args = ap.parse_args(argv)
    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    mods = available()
    want = [x.strip().upper() for x in args.only.split(",") if x.strip()] or sorted(mods)
    missing = [w for w in want if w not in mods]
    if missing:
        raise SystemExit(f"unknown figure id(s): {missing}; available {sorted(mods)}")
    commit = common.git_commit()
    man_path = out_root / "manifest.json"
    manifest = json.loads(man_path.read_text(encoding="utf-8")) if man_path.exists() else []
    by_id = {e["id"]: e for e in manifest}
    entries = []
    for fid in want:
        e = build_one(mods[fid], out_root, commit)
        by_id[fid] = e
        entries.append(e)
        print(f"{fid}: {len(e['sources'])} sources, {e['n_rows']} rows -> {', '.join(e['files'])}")
    manifest = [by_id[k] for k in sorted(by_id, key=lambda s: int(s[1:]))]
    man_path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if not args.no_docs:
        default = out_root.resolve() == common.OUT_ROOT.resolve()
        write_docs(out_root, common.ROOT / "FIGURES.md" if default else out_root / "FIGURES.md")
    return entries


if __name__ == "__main__":
    main()
