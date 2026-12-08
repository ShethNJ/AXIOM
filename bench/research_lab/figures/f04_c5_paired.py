"""F04: C5 per-item view. Regret ECDFs, sorted paired per-item differences (comparator - Axiom), and the held-out
items where Axiom loses the most (representative failure cases)."""
from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D

from bench.research_lab import common as C
from bench.research_lab import style as S

FIG_ID = "F04"
SLUG = "c5_paired"
TITLE = "C5 per-item regret: ECDFs, paired differences and worst Axiom items (modeled $)"
SUITE = "cib-c5"
SPLIT = "heldout"
REF = "criticalpath-v5"
ECDF_SERIES = ["criticalpath-v5", "baseline-greedy-one-step", "ablation-no-voi", "baseline-act-now"]
PAIRED = ["baseline-greedy-one-step", "policy-two-step"]
LINTHRESH = 10.0   # symlog: linear within +-$10
TOP_K = 5
LINESTYLES = ["-", (0, (4, 1.5)), (0, (1.2, 1.2)), (0, (5, 1.5, 1.2, 1.5))]


def _usd(x: float, sign: bool = False) -> str:
    if sign:
        return f"−${abs(x):,.0f}" if x < 0 else f"+${x:,.0f}"
    return f"−${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"


def _sym_fmt(x, _):
    if x == 0:
        return "$0"
    if abs(x) >= 1000:
        return ("−" if x < 0 else "") + f"${abs(x) / 1000:,.0f}k"
    return _usd(x)


def build(fd: C.FigureData):
    plt.rcParams["text.parse_math"] = False
    recs, runs = {}, {}
    for m in sorted(set(ECDF_SERIES + PAIRED + ["reference-policy"])):
        row = C.cib_row(fd, SUITE, SPLIT, m)
        recs[m] = {r["item_id"]: r for r in C.cib_records(fd, SUITE, SPLIT, m)}
        runs[m] = row["runs"]
    reg = {m: {i: float(r["metrics"]["regret_usd"]) for i, r in d.items()} for m, d in recs.items()}
    clusters = {i: C.cluster_of(r) for i, r in recs[REF].items()}
    ax_reg = reg[REF]
    n = len(ax_reg)

    # ---- (a) ECDF rows: one per item per series
    for m in ECDF_SERIES:
        for i, v in sorted(reg[m].items()):
            fd.add("A ECDF", C.label(m), i, "regret_usd", v, n=n, unit="modeled $", split=C.SPLIT[SPLIT],
                   source_ids=runs[m])
    # ---- (b) paired differences
    paired = {}
    for m in PAIRED:
        d = C.paired_bootstrap(reg[m], ax_reg, clusters)
        mc = C.mcnemar_exact({i: recs[REF][i]["verdict"] == "pass" for i in recs[REF]},
                             {i: r["verdict"] == "pass" for i, r in recs[m].items()})
        paired[m] = (d, mc)
        src = sorted(set(runs[m]) | set(runs[REF]))
        for i in d["items"]:
            fd.add("B paired difference", f"{C.label(m)} − Axiom", i, "regret_diff_usd", reg[m][i] - ax_reg[i],
                   n=d["n"], unit="modeled $", split=C.SPLIT[SPLIT], source_ids=src)
        fd.add("B paired difference", f"{C.label(m)} − Axiom", "mean", "mean_regret_diff_usd", d["mean"],
               ci_lo=d["lo"], ci_hi=d["hi"], n=d["n"], unit="modeled $ per item", split=C.SPLIT[SPLIT],
               ci_method=C.CI_BOOT_PAIRED, source_ids=src)
        for k in ("b", "c", "p"):
            fd.add("B paired difference", f"Axiom vs {C.label(m)}", "fully correct", f"mcnemar_{k}", mc[k], n=mc["n"],
                   unit="items" if k != "p" else "p-value", split=C.SPLIT[SPLIT], ci_method=C.CI_MCNEMAR,
                   source_ids=src)
    # ---- (c) top-K Axiom items
    top = sorted(ax_reg, key=lambda i: (-ax_reg[i], i))[:TOP_K]
    total = sum(ax_reg.values())
    for i in top:
        for m in (REF, "baseline-greedy-one-step", "reference-policy"):
            fd.add("C worst Axiom items", C.label(m), i, "regret_usd", reg[m][i], n=1, unit="modeled $",
                   split=C.SPLIT[SPLIT], source_ids=runs[m])

    # ---- facts
    g, gmc = paired["baseline-greedy-one-step"]
    t, tmc = paired["policy-two-step"]
    nz = sum(1 for v in ax_reg.values() if v == 0)
    gz = sum(1 for v in reg["baseline-greedy-one-step"].values() if v == 0)
    worse = sum(1 for i in g["items"] if reg["baseline-greedy-one-step"][i] > ax_reg[i])
    better = sum(1 for i in g["items"] if reg["baseline-greedy-one-step"][i] < ax_reg[i])
    top_share = sum(ax_reg[i] for i in top) / total if total else float("nan")
    excl = "excludes 0" if (g["lo"] > 0 or g["hi"] < 0) else "includes 0"
    fd.facts.update(
        n=str(n), axiom_zero=f"{nz}/{n}", greedy_zero=f"{gz}/{n}",
        greedy_diff=f"{_usd(g['mean'], True)} [{_usd(g['lo'], True)}, {_usd(g['hi'], True)}]", greedy_excl=excl,
        greedy_mc=f"b = {gmc['b']}, c = {gmc['c']}, p = {gmc['p']:.2g}", greedy_worse=str(worse),
        greedy_better=str(better),
        two_diff=f"{_usd(t['mean'], True)} [{_usd(t['lo'], True)}, {_usd(t['hi'], True)}]",
        two_mc=f"b = {tmc['b']}, c = {tmc['c']}, p = {tmc['p']:.2g}",
        top_items=", ".join(top), top_share=f"{100 * top_share:.0f} %", top1=top[0],
        top1_share=f"{100 * ax_reg[top[0]] / total:.0f} %", top1_ax=_usd(ax_reg[top[0]]),
        top1_greedy=_usd(reg["baseline-greedy-one-step"][top[0]]), linthresh=_usd(LINTHRESH))

    verdict = "no detectable difference" if excl == "includes 0" else "a detectable difference"
    title = (f"Axiom has zero regret on {nz}/{n} held-out C5 items, but its edge over greedy one-step,"
             + chr(10) + f"{_usd(g['mean'], True)} per item, has a 95 % CI that {excl} ({verdict})")
    sub = (f"Per-item regret (modeled $, mean over 200 common-random-number worlds per item), held-out n = {n}. "
           f"(A) empirical CDF of per-item regret, raw values, no smoothing; symlog x axis, linear within "
           f"±{_usd(LINTHRESH)}. (B) per-item paired difference comparator − Axiom, sorted; positive = comparator "
           f"loses more; mean with paired cluster bootstrap 95 % CI (B = 10,000) and exact McNemar on fully correct. "
           f"(C) the {TOP_K} items with the largest Axiom regret. Source: C5 held-out records of the run ids in "
           f"results/runs/_report_floorfix/summary.json.")
    foot = (f"{top[0]} alone is {fd.facts['top1_share']} of Axiom's total held-out regret ({fd.facts['top1_ax']} vs "
            f"greedy {fd.facts['top1_greedy']}). Greedy one-step is fully correct less often (McNemar "
            f"{fd.facts['greedy_mc']}) but its mean regret is not detectably higher. The two-step policy equals "
            f"Axiom on every item. Synthetic worlds; regret can be negative on misspecified-prior items.")
    H = 6.4
    fig, top_f, bottom_f = S.new_figure(S.DOUBLE_COL, H, title, sub, foot, legend_row=False)
    gs = fig.add_gridspec(2, 2, left=0.085, right=0.975, top=top_f - 0.12 / H, bottom=bottom_f + 0.42 / H,
                          hspace=0.62, wspace=0.34, height_ratios=[1.25, 1.0])
    gs_c = fig.add_gridspec(2, 1, left=0.235, right=0.975, top=top_f - 0.12 / H, bottom=bottom_f + 0.42 / H,
                            hspace=0.62, height_ratios=[1.25, 1.0])

    # (A) ECDF
    ax = fig.add_subplot(gs[0, 0])
    S.grid_y(ax)
    S.grid_x(ax)
    comp = 0
    for m, ls in zip(ECDF_SERIES, LINESTYLES):
        v = np.sort(np.array(list(reg[m].values())))
        y = np.arange(1, len(v) + 1) / len(v)
        is_ax = m == REF
        c = S.AXIOM if is_ax else S.GREYS[comp % 3]
        if not is_ax:
            comp += 1
        ax.step(np.concatenate([[v[0]], v]), np.concatenate([[0], y]), where="post", color=c,
                lw=1.6 if is_ax else 1.1, ls=ls, zorder=3 if is_ax else 2, label=C.label(m))
    ax.set_xscale("symlog", linthresh=LINTHRESH)
    lo_all = min(min(r.values()) for m, r in reg.items() if m in ECDF_SERIES)
    hi_all = max(max(r.values()) for m, r in reg.items() if m in ECDF_SERIES)
    ax.set_xlim(min(lo_all * 1.5, -LINTHRESH), hi_all * 1.6)
    ticks = [t for t in (-1000, -100, -10, 0, 10, 100, 1000, 10000) if lo_all * 1.5 <= t <= hi_all * 1.6]
    ax.set_xticks(ticks)
    ax.xaxis.set_major_formatter(_sym_fmt)
    ax.xaxis.set_minor_locator(plt.NullLocator())
    ax.set_ylim(0, 1.02)
    ax.yaxis.set_major_formatter(lambda y, _: f"{100 * y:.0f}%")
    ax.set_xlabel("per-item regret, modeled $ (symlog)")
    ax.set_ylabel("share of items with regret ≤ x")
    ax.set_title("A  Regret distribution (ECDF)", fontsize=7.8, pad=12)
    S.split_badge(ax, C.SPLIT[SPLIT], x=1.0, y=1.01)
    ax.legend(loc="lower right", fontsize=6.0, handlelength=2.4, borderaxespad=0.3)

    # (B) sorted paired differences
    bx = fig.add_subplot(gs[0, 1])
    S.grid_y(bx)
    bx.axhline(0, color=S.WHISKER, lw=0.7, zorder=1)
    for k, m in enumerate(PAIRED):
        d, mc = paired[m]
        diffs = np.sort(np.array([reg[m][i] - ax_reg[i] for i in d["items"]]))
        xs = np.arange(1, len(diffs) + 1)
        bx.plot(xs, diffs, ls="none", marker=S.MARKERS[k + 1], ms=2.6 if k == 0 else 2.2,
                mfc=S.GREYS[k] if k == 0 else S.SURFACE, mec=S.GREYS[k], mew=0.5, zorder=3 - k,
                label=f"{C.label(m)} − Axiom")
    stats = []
    for m in PAIRED:
        d, mc = paired[m]
        short = C.label(m).replace("Baseline: ", "").replace(" policy", "")
        short = short[0].upper() + short[1:]
        stats.append(f"{short} − Axiom: mean {_usd(d['mean'], True)} [{_usd(d['lo'], True)}, "
                     f"{_usd(d['hi'], True)}]" + chr(10) + f"   McNemar b = {mc['b']}, c = {mc['c']}, "
                     f"p = {mc['p']:.2g}")
    bx.text(0.98, 0.05, chr(10).join(stats), transform=bx.transAxes, ha="right", va="bottom", fontsize=5.6,
            color=S.TEXT, linespacing=1.35, bbox=dict(boxstyle="round,pad=0.3", fc=S.SURFACE, ec=S.GRID))
    bx.set_yscale("symlog", linthresh=LINTHRESH)
    yt = [t for t in (-1000, -100, -10, 0, 10, 100, 1000, 10000)]
    allv = [reg[m][i] - ax_reg[i] for m in PAIRED for i in paired[m][0]["items"]]
    bx.set_ylim(min(min(allv) * 1.8, -LINTHRESH * 3), max(allv) * 40)
    bx.set_yticks([t for t in yt if bx.get_ylim()[0] <= t <= max(allv) * 2])
    bx.yaxis.set_major_formatter(_sym_fmt)
    bx.yaxis.set_minor_locator(plt.NullLocator())
    bx.set_xlim(0, n + 1)
    bx.set_xlabel("held-out items, sorted by difference")
    bx.set_ylabel("comparator − Axiom, modeled $ (symlog)")
    bx.set_title("B  Paired per-item differences", fontsize=7.8, pad=12)
    S.split_badge(bx, C.SPLIT[SPLIT], x=1.0, y=1.01)
    bx.legend(loc="upper left", fontsize=6.0, handletextpad=0.3, borderaxespad=0.3, markerscale=1.6)

    # (C) top-K worst Axiom items
    cx = fig.add_subplot(gs_c[1, 0])
    S.grid_x(cx)
    systems = [(REF, "axiom", 0), ("baseline-greedy-one-step", "comp", 1), ("reference-policy", "oracle", 0)]
    offs = {REF: -0.18, "baseline-greedy-one-step": 0.0, "reference-policy": 0.18}
    for k, i in enumerate(top):
        for m, kind, idx in systems:
            S.point(cx, reg[m][i], k + offs[m], kind=kind, i=idx, ms=4.8)
        cx.annotate(_usd(reg[REF][i]), (reg[REF][i], k - 0.18), xytext=(-5, 0), textcoords="offset points", ha="right",
                    va="center", fontsize=6.2, color=S.TEXT, fontweight="bold")
    labels = []
    for i in top:
        tags = [t.replace("-optimal", "") for t in recs[REF][i]["tags"] if t.endswith("-optimal")]
        flags = [t for t in recs[REF][i]["tags"] if t in ("misspecified-prior", "shifted-correlation",
                                                         "unresolvable-uncertainty")]
        labels.append(f"{i}\noptimal first action: {', '.join(tags) or '—'}"
                      + (f"\n{', '.join(flags)}" if flags else ""))
    cx.set_yticks(range(len(top)))
    cx.set_yticklabels(labels, fontsize=5.8, linespacing=1.15)
    cx.tick_params(axis="y", length=0)
    cx.set_ylim(len(top) - 0.5, -0.55)
    xmax = max(max(reg[m][i] for i in top) for m, _, _ in systems)
    xmin = min(min(reg[m][i] for i in top) for m, _, _ in systems)
    cx.set_xscale("symlog", linthresh=LINTHRESH)
    cx.set_xlim(min(0, xmin * 1.5) - 2, xmax * 2.2)
    cx.set_xticks([t for t in (0, 10, 100, 1000, 10000) if t <= xmax * 2.2])
    cx.xaxis.set_major_formatter(_sym_fmt)
    cx.xaxis.set_minor_locator(plt.NullLocator())
    cx.set_xlabel(f"per-item regret, modeled $ (symlog, linear within ±{_usd(LINTHRESH)})")
    cx.set_title(f"C  The {TOP_K} held-out items with the largest Axiom regret ({fd.facts['top_share']} of Axiom's "
                 f"total)", fontsize=7.8, pad=12)
    S.split_badge(cx, C.SPLIT[SPLIT], x=1.0, y=1.01)
    handles = [Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=5, label="Axiom"),
               Line2D([], [], marker=S.MARKERS[1], color=S.GREYS[1], mec=S.SURFACE, ls="none", ms=5,
                      label=C.label("baseline-greedy-one-step")),
               Line2D([], [], marker="o", mfc="none", mec=S.ORACLE_EDGE, ls="none", ms=5,
                      label="Reference policy ($0 by construction)")]
    cx.legend(handles=handles, loc="center", fontsize=6.0, borderaxespad=0.3, bbox_to_anchor=(0.37, 0.5))
    fd.notes.append("ECDF and paired-difference panels plot every per-item value; symlog axes are linear within "
                    f"+-{LINTHRESH} modeled $.")
    return fig


DOC = {
    "question": "Where does Axiom's C5 regret come from item by item, and is it detectably lower than the independent "
                "greedy one-step baseline?",
    "metrics": "Per-item `metrics.regret_usd` (modeled $, mean over 200 common-random-number worlds per item); paired "
               "difference comparator − Axiom per item; fully correct (`verdict == pass`).",
    "n": "Held-out n = {n} items for every series.",
    "method": "Raw per-item ECDFs (no smoothing). Paired cluster bootstrap 95 % CI by source_instance (B = 10,000, "
              "seed 20261208) of the mean per-item difference; exact two-sided McNemar on fully correct "
              "(b = Axiom only correct). Symlog axes are linear within ±{linthresh}.",
    "interpretation": "Axiom's regret is exactly $0 on {axiom_zero} held-out items (greedy one-step: {greedy_zero}). "
                      "Greedy minus Axiom is {greedy_diff}; the CI {greedy_excl}, so on mean regret there is no "
                      "detectable advantage for Axiom over the independent greedy baseline (H2 not supported against "
                      "this comparator), although greedy is fully correct less often (McNemar {greedy_mc}); greedy "
                      "loses more on {greedy_worse} items and less on {greedy_better}. The largest Axiom losses are "
                      "{top_items} ({top_share} of the total); {top1} alone is {top1_share} ({top1_ax} vs greedy "
                      "{top1_greedy}). The two-step policy equals Axiom on every item: {two_diff}, McNemar {two_mc}.",
    "limitations": "Synthetic worlds; modeled $. Mean regret is fragile because a single item dominates. The policy "
                   "receives benchmark-computed posterior marginals (SCI-16). No multiplicity correction (SCI-13).",
}
