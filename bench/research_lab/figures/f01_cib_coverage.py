"""F01: CIB capability coverage, C1-C8, share fully correct with Wilson 95 % intervals (held-out and dev)."""
from __future__ import annotations

from collections import defaultdict

from matplotlib.lines import Line2D

from bench.research_lab import common as C
from bench.research_lab import style as S

FIG_ID = "F01"
SLUG = "cib_coverage"
TITLE = "CIB capability coverage, C1-C8 (Wilson 95 %)"

TRACKS = [("cib-c1", "C1 temporal diagnosis"), ("cib-c2", "C2 conflicting evidence"),
          ("cib-c3", "C3 deterministic recovery"), ("cib-c4", "C4 risk-aware recovery"),
          ("cib-c5", "C5 act / ask / reserve / wait"), ("cib-c6", "C6 persistent execution"),
          ("cib-c8", "C8 verification budget")]
LEFT = ["cib-c1", "cib-c2", "cib-c3", "cib-c4"]
RIGHT = ["cib-c5", "cib-c6", "cib-c8"]


def order_key(m: str) -> tuple:
    if m in C.AXIOM_IDS:
        return (0, m)
    if m == "criticalpath-v3":
        return (1, m)
    if m.startswith("ablation"):
        return (2, m)
    if m.startswith("policy"):
        return (3, m)
    if m.startswith("baseline"):
        return (4, m)
    if m in C.ORACLE_IDS:
        return (6, m)
    return (5, m)


def collect(fd: C.FigureData):
    """Per track: scored systems with held-out / dev accuracy from item records, plus not-run rows."""
    out = {}
    for suite, _ in TRACKS + [("cib-c7", "")]:
        scored = defaultdict(dict)
        not_run = defaultdict(dict)
        for split in ("heldout", "dev"):
            for row in C.cib_rows(fd, suite, split):
                m = row["model_id"]
                if row["status"] != "scored":
                    not_run[m][split] = row
                    fd.add_not_run(suite, C.label(m), row["status"], row["n_items"], C.SPLIT[split], row["runs"])
                    continue
                recs = C.cib_records(fd, suite, split, m)
                k = sum(r["verdict"] == "pass" for r in recs)
                n = len(recs)
                lo, hi = C.wilson(k, n)
                scored[m][split] = (k, n, lo, hi, row["runs"])
                fd.add(suite, C.label(m), split, "fully_correct_share", k / n, ci_lo=lo, ci_hi=hi, n=n,
                       unit="share of items", split=C.SPLIT[split], ci_method=C.CI_WILSON, source_ids=row["runs"])
        out[suite] = (scored, not_run)
    return out


def _not_run_text(not_run: dict) -> str:
    by_status = defaultdict(list)
    for m, d in sorted(not_run.items(), key=lambda kv: order_key(kv[0])):
        st = sorted({r["status"] for r in d.values()})[0]
        by_status[st].append(C.label(m).replace(" (API)", ""))
    parts = [f"{st}: " + ", ".join(names) for st, names in sorted(by_status.items())]
    return "Not run — " + "; ".join(parts)


def _extra(not_run: dict) -> float:
    return 1.0 if not_run else 0.0


def not_run_note(data: dict) -> str:
    """Group the not-run rows of every track by (status, systems) for one note under the panels."""
    groups = defaultdict(list)
    for suite, _ in TRACKS:
        not_run = data[suite][1]
        by_status = defaultdict(list)
        for m, d in not_run.items():
            by_status[sorted({r["status"] for r in d.values()})[0]].append(m)
        for st, ms in by_status.items():
            key = (st, tuple(sorted(ms, key=order_key)))
            groups[key].append(suite.split("-")[1].upper())
    parts = []
    for (st, ms), tracks in sorted(groups.items(), key=lambda kv: kv[1]):
        names = ", ".join(C.label(m).replace(" (API)", "") for m in ms)
        parts.append(f"{'/'.join(tracks)} — {st}: {names}")
    return "Not run (never plotted as zero): " + "; ".join(parts) + "."


def _panel(ax, suite: str, title: str, scored: dict, not_run: dict) -> None:
    models = sorted(scored, key=order_key)
    y = 0
    ys = {}
    for m in models:
        ys[m] = y
        y += 1
    n_rows = len(models)
    S.grid_x(ax)
    ci = 0
    for m in models:
        kind = "axiom" if m in C.AXIOM_IDS else ("oracle" if m in C.ORACLE_IDS else "comp")
        yy = ys[m]
        if "heldout" in scored[m]:
            k, n, lo, hi, _ = scored[m]["heldout"]
            S.point(ax, k / n, yy, lo, hi, kind=kind, i=ci)
        if "dev" in scored[m]:
            k, n, lo, hi, _ = scored[m]["dev"]
            ax.plot([k / n], [yy + 0.3], marker="|", ms=4.5, mew=1.0,
                    color=S.AXIOM if kind == "axiom" else S.GREY_2, ls="none", zorder=2)
        if kind == "comp":
            ci += 1
    ax.set_yticks([ys[m] for m in models])
    ax.set_yticklabels([C.label(m) for m in models], fontsize=6.4)
    for t, m in zip(ax.get_yticklabels(), models):
        if m in C.AXIOM_IDS:
            t.set_color(S.TEXT)
            t.set_fontweight("bold")
    ax.set_xlim(-0.02, 1.02)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0])
    ax.set_xticklabels(["0", "25", "50", "75", "100%"])
    extra = _extra(not_run)
    if not_run:
        ax.text(0.0, n_rows - 0.05, f"{len(not_run)} API model row{'s' if len(not_run) > 1 else ''}: not run (see note below)", fontsize=5.8,
                color=S.TEXT_2, style="italic", va="center", ha="left")
    ax.set_ylim(n_rows - 0.5 + extra, -0.7)
    nh = {sp: next((v[1] for v in (scored[m].get(sp) for m in models) if v), None) for sp in ("heldout", "dev")}
    ax.set_title(f"{title}", fontsize=7.6, pad=9)
    ax.text(1.0, 1.005, f"held-out n={nh['heldout']} · dev n={nh['dev']}", transform=ax.transAxes, ha="right",
            va="bottom", fontsize=6.0, color=S.TEXT_2)
    ax.tick_params(axis="y", length=0)


def build(fd: C.FigureData):
    data = collect(fd)
    ax_rows = {}
    for suite in LEFT + RIGHT + ["cib-c7"]:
        scored, not_run = data[suite]
        ax_rows[suite] = max(len(scored), 1) + _extra(not_run) + 1.3
    # facts
    acc = {}
    for suite, _ in TRACKS:
        scored = data[suite][0]
        for m in C.AXIOM_IDS:
            if m in scored and "heldout" in scored[m]:
                k, n, lo, hi, _ = scored[m]["heldout"]
                acc[(suite, m)] = (k, n)
    ceiling = [s.split("-")[1].upper() for s, _ in TRACKS if acc.get((s, "criticalpath-v5"), (0, 1))[0] ==
               acc.get((s, "criticalpath-v5"), (0, 1))[1]]
    c8k, c8n = acc[("cib-c8", "criticalpath-v5-floorfix")]
    c8a, c8an = acc[("cib-c8", "criticalpath-v5")]
    c4k, c4n = acc[("cib-c4", "criticalpath-v5")]
    c5k, c5n = acc[("cib-c5", "criticalpath-v5")]
    fd.facts.update(ceiling=", ".join(ceiling), c8_fix=f"{c8k}/{c8n} ({100 * c8k / c8n:.0f} %)",
                    c8_before=f"{c8a}/{c8an} ({100 * c8a / c8an:.1f} %)", c4=f"{c4k}/{c4n} ({100 * c4k / c4n:.0f} %)",
                    c5=f"{c5k}/{c5n} ({100 * c5k / c5n:.0f} %)")
    c7 = data["cib-c7"][1]
    c7_status = sorted({r["status"] for d in c7.values() for r in d.values()})
    fd.facts["c7_status"] = "; ".join(c7_status)
    v3 = data["cib-c1"][0].get("criticalpath-v3", {}).get("heldout")
    fd.facts["n_tracks"] = str(len(TRACKS))

    title = (f"Axiom is at ceiling on {', '.join(ceiling)}; C8 verification reaches only "
             f"{100 * c8k / c8n:.0f} % even after the floor fix")
    sub = ("Share of items fully correct per CIB track (pre-registered primary metric): held-out as a marker with "
           "Wilson 95 % CI, dev as a tick. Engine rows read the structured instance (deterministic, no model call, "
           "$0). Synthetic data (ConstructionIntervene-Bench). Source: run ids in "
           "results/runs/_report_floorfix/summary.json; item records results/runs/<run>/records.jsonl.")
    foot = (not_run_note(data) + "\n" + "C7 (composed unseen jobs) is not run on any split: " + "; ".join(c7_status)
            + ". C6 held-out shows the cib-gen-0.3 re-seal (Amendment 4); the superseded cib-gen-0.2 rows are not "
            "plotted. "
            "C1/C3 are at ceiling for every engine row and cannot separate systems; C4 rows are scored on different "
            "accepted-plan subsets for calibration (SCI-17).")
    left_h = sum(ax_rows[s] for s in LEFT)
    right_h = sum(ax_rows[s] for s in RIGHT)
    unit = 0.152
    height = max(left_h, right_h) * unit + 1.75
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, height, title, sub, foot, legend_row=True)
    gs_l = fig.add_gridspec(len(LEFT), 1, left=0.215, right=0.475, top=top, bottom=bottom,
                            height_ratios=[ax_rows[s] for s in LEFT], hspace=0.62)
    gs_r = fig.add_gridspec(len(RIGHT), 1, left=0.715, right=0.972, top=top, bottom=bottom,
                            height_ratios=[ax_rows[s] for s in RIGHT], hspace=0.62)
    names = dict(TRACKS)
    for gs, suites in ((gs_l, LEFT), (gs_r, RIGHT)):
        for i, suite in enumerate(suites):
            ax = fig.add_subplot(gs[i])
            scored, not_run = data[suite]
            _panel(ax, suite, names[suite], scored, not_run)
    # legend
    handles = [Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=5, label="Axiom, held-out"),
               Line2D([], [], marker="o", color=S.GREY_1, mec=S.SURFACE, ls="none", ms=5,
                      label="comparator, held-out (marker = system)"),
               Line2D([], [], marker="o", mfc="none", mec=S.ORACLE_EDGE, ls="none", ms=5,
                      label="oracle / reference"),
               Line2D([], [], marker="|", color=S.GREY_2, ls="none", ms=6, mew=1.0, label="dev split"),
               Line2D([], [], color=S.WHISKER, lw=0.8, label="Wilson 95 % CI (held-out)")]
    S.legend_row(fig, handles)
    fd.notes.append("Accuracy recomputed from item records (verdict == 'pass') of exactly the runs listed in "
                    "results/runs/_report_floorfix/summary.json; latest record per item as bench/report.py.")
    fd.notes.append("Rows with status pending / n/a are metric=not_run with empty value.")
    return fig


DOC = {
    "question": "Which CIB capabilities does Axiom (criticalpath-v5) solve, against its ablations, baselines and the "
                "oracle, on held-out and dev items?",
    "metrics": "Share of items *fully correct* under each track's pre-registered primary metric "
               "(bench/PREREGISTRATION.md v2.3, Amendments 3 and 5). Unit: share of items (0-1; axis in %).",
    "n": "Held-out n per track as printed on each panel (C1 200, C2 200, C3 200, C4 150, C5 150, C6 100, C8 150 per the "
         "records); dev n likewise. Every count comes from the item records.",
    "method": "Wilson score 95 % interval per system and split. No test is run on this figure (the pre-registered "
              "paired tests are F03, F06, F12).",
    "interpretation": "Axiom is fully correct on every held-out item of {ceiling}. On C4 it reaches {c4} and on C5 "
                      "{c5}. On C8 the original composition scores {c8_before}; the floor fix lifts it to {c8_fix}, "
                      "which is still far from the reference. C7 is not scored ({c7_status}).",
    "limitations": "Engine rows read the structured instance, not text: this isolates the solver, not the product. "
                   "C1 and C3 are at ceiling for every engine row (no separation). Model API rows are pending (no "
                   "credentials) and are shown as not run, never as zero. All CIB data is synthetic. C4 scoring "
                   "restates the generator design for v3 (SCI-17). The C6 cib-gen-0.2 superseded held-out rows are "
                   "not plotted.",
}
