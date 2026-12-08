"""F12: C6 persistent execution: accuracy (tie) and per-item latency, Axiom vs the no-persistent-memory ablation."""
from __future__ import annotations

import numpy as np
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedFormatter, FixedLocator, NullFormatter
from matplotlib.transforms import blended_transform_factory

from bench.research_lab import common as C
from bench.research_lab import style as S

FIG_ID = "F12"
SLUG = "c6_memory"
TITLE = "C6 persistent execution: accuracy tie and latency, Axiom vs no persistent memory (held-out)"

SUITE = "cib-c6"
A_ID, B_ID = "criticalpath-v5", "ablation-no-persistent-memory"
SUPERSEDED = "heldout (superseded cib-gen-0.2)"
SUPERSEDED_LABEL = "held-out, superseded gold (cib-gen-0.2)"
COUNTS = [("duplicates", "duplicates"), ("unexpected_sends", "unexpected sends"),
          ("missed_sends", "missed sends")]


def esc(text: str) -> str:
    return text  # style.apply sets text.parse_math = False, so "$" is literal


def _acc(fd, split, m, split_label, panel):
    recs = C.cib_records(fd, SUITE, split, m)
    runs = C.cib_row(fd, SUITE, split, m)["runs"]
    k = sum(r["verdict"] == "pass" for r in recs)
    n = len(recs)
    lo, hi = C.wilson(k, n)
    fd.add(panel, C.label(m), split_label, "fully_correct_share", k / n, ci_lo=lo, ci_hi=hi, n=n,
           unit="share of items", split=split_label, ci_method=C.CI_WILSON, source_ids=runs)
    return dict(k=k, n=n, lo=lo, hi=hi, recs=recs, runs=runs)


def build(fd: C.FigureData):
    held = C.SPLIT["heldout"]
    rows = {}
    for m in (A_ID, B_ID, "reference-policy", "oracle"):
        rows[("heldout", m)] = _acc(fd, "heldout", m, held, "A accuracy")
    for m in (A_ID, B_ID):
        rows[(SUPERSEDED, m)] = _acc(fd, SUPERSEDED, m, SUPERSEDED_LABEL, "A accuracy")
        rows[("dev", m)] = _acc(fd, "dev", m, C.SPLIT["dev"], "A accuracy")
    for row in C.cib_rows(fd, SUITE, "heldout"):
        if row["status"] != "scored":
            fd.add_not_run("A accuracy", C.label(row["model_id"]), row["status"], row["n_items"], held, row["runs"])
    a, b = rows[("heldout", A_ID)], rows[("heldout", B_ID)]
    ra = {r["item_id"]: r for r in a["recs"]}
    rb = {r["item_id"]: r for r in b["recs"]}
    items = sorted(set(ra) & set(rb))
    runs = sorted(set(a["runs"]) | set(b["runs"]))
    mc = C.mcnemar_exact({i: ra[i]["verdict"] == "pass" for i in items}, {i: rb[i]["verdict"] == "pass" for i in items})
    for k in ("b", "c", "p"):
        fd.add("A accuracy", "Axiom vs no persistent memory", "fully correct", f"mcnemar_{k}", mc[k], n=mc["n"],
               unit="items" if k != "p" else "p-value", split=held, ci_method=C.CI_MCNEMAR, source_ids=runs)

    # B: latency per item (s), raw ECDF + cluster-bootstrap means + paired difference
    lat = {}
    for m, recs in ((A_ID, ra), (B_ID, rb)):
        vals = {i: recs[i]["latency_ms"] / 1000.0 for i in items}
        cb = C.cluster_bootstrap([vals[i] for i in items], [C.cluster_of(recs[i]) for i in items])
        lat[m] = dict(vals=vals, cb=cb, med=float(np.median(list(vals.values()))))
        src = a["runs"] if m == A_ID else b["runs"]
        for i in items:
            fd.add("B latency", C.label(m), i, "latency_s", vals[i], n=1, unit="s per item", split=held,
                   source_ids=src)
        fd.add("B latency", C.label(m), "mean", "mean_latency_s", cb["mean"], ci_lo=cb["lo"], ci_hi=cb["hi"],
               n=cb["n"], unit="s per item", split=held, ci_method=C.CI_BOOT, source_ids=src)
        fd.add("B latency", C.label(m), "median", "median_latency_s", lat[m]["med"], n=cb["n"], unit="s per item",
               split=held, source_ids=src)
    pdiff = C.paired_bootstrap(lat[B_ID]["vals"], lat[A_ID]["vals"], {i: C.cluster_of(ra[i]) for i in items})
    fd.add("B latency", "no persistent memory − Axiom", "mean", "mean_latency_diff_s", pdiff["mean"],
           ci_lo=pdiff["lo"], ci_hi=pdiff["hi"], n=pdiff["n"], unit="s per item", split=held,
           ci_method=C.CI_BOOT_PAIRED, source_ids=runs)

    # C: secondary counts (sum over items)
    counts = {}
    for m, recs in ((A_ID, ra), (B_ID, rb)):
        for key, lab in COUNTS:
            tot = float(sum(float((recs[i].get("metrics") or {}).get(key) or 0.0) for i in items))
            counts[(m, key)] = tot
            fd.add("C execution errors", C.label(m), lab, f"total_{key}", tot, n=len(items), unit="count over items",
                   split=held, source_ids=a["runs"] if m == A_ID else b["runs"])

    ratio = lat[B_ID]["med"] / lat[A_ID]["med"]
    sa, sb = rows[(SUPERSEDED, A_ID)], rows[(SUPERSEDED, B_ID)]
    fd.facts.update(
        n=str(len(items)), acc_a=f"{a['k']}/{a['n']}", acc_b=f"{b['k']}/{b['n']}", mc_b=str(mc["b"]),
        mc_c=str(mc["c"]), mc_p=f"{mc['p']:.3g}", med_a=f"{lat[A_ID]['med']:.2f}", med_b=f"{lat[B_ID]['med']:.2f}",
        mean_a=f"{lat[A_ID]['cb']['mean']:.2f} [{lat[A_ID]['cb']['lo']:.2f}, {lat[A_ID]['cb']['hi']:.2f}]",
        mean_b=f"{lat[B_ID]['cb']['mean']:.2f} [{lat[B_ID]['cb']['lo']:.2f}, {lat[B_ID]['cb']['hi']:.2f}]",
        dlat=f"{pdiff['mean']:.2f} [{pdiff['lo']:.2f}, {pdiff['hi']:.2f}]", ratio=f"{ratio:.1f}",
        sup_a=f"{sa['k']}/{sa['n']}", sup_b=f"{sb['k']}/{sb['n']}",
        dev_a=f"{rows[('dev', A_ID)]['k']}/{rows[('dev', A_ID)]['n']}",
        dev_b=f"{rows[('dev', B_ID)]['k']}/{rows[('dev', B_ID)]['n']}",
        dup=f"{counts[(A_ID, 'duplicates')]:.0f} / {counts[(B_ID, 'duplicates')]:.0f}",
        runs=", ".join(runs), runs_sup=", ".join(sorted(set(sa["runs"]) | set(sb["runs"]))),
    )
    title = (f"Accuracy ties ({a['k']}/{a['n']} vs {b['k']}/{b['n']}, McNemar p = {mc['p']:.3g}): no correctness "
             f"credit for{chr(10)}persistent memory; it only cuts median latency "
             f"{ratio:.1f}× ({lat[A_ID]['med']:.1f} s vs {lat[B_ID]['med']:.1f} s)")
    sub = (f"CIB C6 execution resilience (event streams with crashes, transport failures, duplicates, stale "
           f"approvals); held-out n = {len(items)} streams, gold cib-gen-0.3 (Amendment 4), run {runs[0]}. Fully "
           "correct = no duplicate, no unexpected or missed send, final statuses equal the gold (Wilson 95 %). "
           "Latency = wall clock per stream (local CPU, $0); mean with cluster-bootstrap 95 % CI.")
    foot = ("H5 is untestable as designed (LIMITATIONS.md): the ablation replays from an empty job store but the "
            "mailbox idempotency keys still persist outside it, so it does not remove the dedup mechanism; a "
            "no-idempotency or send-then-persist ablation is not built. C6 measures conformance with our own gold. "
            f"Superseded gold cib-gen-0.2 (Amendment 2 defect): Axiom {sa['k']}/{sa['n']}, ablation "
            f"{sb['k']}/{sb['n']}. Direct models: n/a (no C6 protocol).")
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, 4.05, esc(title), esc(sub), esc(foot), legend_row=True)
    gs = fig.add_gridspec(1, 3, left=0.175, right=0.975, top=top, bottom=bottom + 0.125,
                          width_ratios=[0.95, 1.3, 1.05], wspace=0.40)

    # A
    ax = fig.add_subplot(gs[0, 0])
    S.grid_x(ax)
    ylab = []
    entries = [(("heldout", A_ID), "Axiom", "axiom", True), (("heldout", B_ID), "Ablation", "comp", True),
               (("heldout", "reference-policy"), "Reference", "oracle", True),
               ((SUPERSEDED, A_ID), "Axiom", "axiom", False), ((SUPERSEDED, B_ID), "Ablation", "comp", False),
               (("dev", A_ID), "Axiom", "axiom", False), (("dev", B_ID), "Ablation", "comp", False)]
    ys = [0, 1, 2, 3.6, 4.6, 6.2, 7.2]
    for y, (key, lab, kind, filled) in zip(ys, entries):
        v = rows[key]
        S.point(ax, v["k"] / v["n"], y, v["lo"], v["hi"], kind=kind, i=0, filled=filled)
        ax.text(1.013, y, f"{v['k']}/{v['n']}", va="center", ha="left", fontsize=5.8, color=S.TEXT_2)
        ylab.append(lab)
    head_tr = blended_transform_factory(fig.transFigure, ax.transData)
    for y0, txt in ((-0.75, "held-out"), (2.85, "held-out, superseded gold"), (5.45, "dev")):
        ax.text(0.10 / S.DOUBLE_COL, y0, txt, transform=head_tr, ha="left", va="center", fontsize=6.0,
                color=S.TEXT_2, style="italic")
    ax.set_yticks(ys)
    ax.set_yticklabels(ylab, fontsize=6.4)
    ax.get_yticklabels()[0].set_fontweight("bold")
    ax.tick_params(axis="y", length=0)
    ax.set_ylim(7.7, -1.2)
    ax.set_xlim(0.85, 1.085)
    ax.set_xticks([0.9, 0.95, 1.0])
    ax.set_xticklabels(["90", "95", "100%"])
    ax.set_xlabel("fully correct (Wilson 95 % CI)" + chr(10) +
                  f"exact McNemar (held-out):" + chr(10) + f"b = {mc['b']}, c = {mc['c']}, p = {mc['p']:.3g}", fontsize=6.4)
    ax.set_title("A  accuracy", fontsize=7.8, pad=6, loc="left")

    # B: ECDF of latency
    ax = fig.add_subplot(gs[0, 1])
    S.grid_x(ax)
    S.grid_y(ax)
    for m, kind in ((B_ID, "comp"), (A_ID, "axiom")):
        v = np.sort(np.array(list(lat[m]["vals"].values())))
        yv = np.arange(1, len(v) + 1) / len(v)
        col = S.AXIOM if kind == "axiom" else S.GREY_1
        ax.step(v, yv, where="post", color=col, lw=1.4 if kind == "axiom" else 1.1,
                ls="-" if kind == "axiom" else (0, (4, 1.5)))
        cb = lat[m]["cb"]
        yy = 1.08 if kind == "axiom" else 1.16
        ax.plot([cb["lo"], cb["hi"]], [yy, yy], color=S.WHISKER, lw=0.8)
        ax.plot([cb["mean"]], [yy], marker="o" if kind == "axiom" else "s", ms=4.2, mfc=col, mec=S.SURFACE,
                mew=0.6, ls="none")
        ax.text(cb["lo"] / 1.1, yy, f"mean {cb['mean']:.1f} s", va="center", ha="right", fontsize=5.8,
                color=S.TEXT_2)
    ax.set_xscale("log")
    ticks = [1, 2, 5, 10, 20, 40]
    ax.set_xlim(1.0, 40)
    ax.xaxis.set_major_locator(FixedLocator(ticks))
    ax.xaxis.set_major_formatter(FixedFormatter([str(t) for t in ticks]))
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.set_ylim(0, 1.22)
    ax.set_yticks([0, 0.25, 0.5, 0.75, 1])
    ax.set_yticklabels(["0", "25", "50", "75", "100%"])
    ax.set_xlabel("wall clock per stream (s, log scale)" + chr(10) +
                  "paired mean difference," + chr(10) + f"ablation − Axiom: +{pdiff['mean']:.1f} s "
                  f"[{pdiff['lo']:.1f}, {pdiff['hi']:.1f}]", fontsize=6.4)
    ax.set_ylabel("share of streams finished within x", fontsize=6.6)
    ax.set_title("B  latency per stream (ECDF)", fontsize=7.8, pad=6, loc="left")

    # C: counts table
    ax = fig.add_subplot(gs[0, 2])
    ax.axis("off")
    ax.set_title("C  error counts (sum)", fontsize=7.8, pad=6, loc="left")
    cols = (0.60, 0.88)
    ax.text(cols[0], 0.92, "Axiom", ha="center", fontsize=6.4, fontweight="bold", color=S.TEXT,
            transform=ax.transAxes)
    ax.text(cols[1], 0.92, "Ablation", ha="center", fontsize=6.4, color=S.TEXT_2, transform=ax.transAxes)
    for j, (key, lab) in enumerate(COUNTS):
        y = 0.78 - j * 0.14
        ax.text(0.0, y, lab, ha="left", va="center", fontsize=6.3, color=S.TEXT_2, transform=ax.transAxes)
        ax.text(cols[0], y, f"{counts[(A_ID, key)]:.0f}", ha="center", va="center", fontsize=6.8, color=S.TEXT,
                transform=ax.transAxes)
        ax.text(cols[1], y, f"{counts[(B_ID, key)]:.0f}", ha="center", va="center", fontsize=6.8, color=S.TEXT,
                transform=ax.transAxes)
    ax.text(0.0, 0.30, f"over {len(items)} held-out streams;{chr(10)}both rows also match the{chr(10)}"
            "gold final statuses", ha="left", va="top", fontsize=5.9, color=S.TEXT_2, transform=ax.transAxes)

    fig.text(0.985, fig.legend_y, held, ha="right", va="top", fontsize=6.4, color=S.TEXT_2,
             bbox=dict(boxstyle="round,pad=0.25", fc="#f5f5f4", ec="none"))
    S.legend_row(fig, [
        Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="-", lw=1.4, ms=5, label="Axiom"),
        Line2D([], [], marker="o", color=S.GREY_1, mec=S.SURFACE, ls=(0, (4, 1.5)), lw=1.1, ms=5,
               label="Ablation: no persistent memory"),
        Line2D([], [], marker="o", mfc="none", mec=S.ORACLE_EDGE, ls="none", ms=5, label="reference policy"),
        Line2D([], [], marker="o", mfc=S.SURFACE, mec=S.GREY_2, ls="none", ms=4.5,
               label="open = superseded gold / dev"),
        Line2D([], [], color=S.WHISKER, lw=0.8, label="95 % CI")])
    fd.notes.append("Latency = record latency_ms / 1000. Paired difference = ablation − Axiom per stream.")
    fd.notes.append("Superseded cib-gen-0.2 held-out rows are from the report rows 'heldout (superseded cib-gen-0.2)'.")
    return fig


DOC = {
    "question": "Does persistent execution state (job store + approvals bound to plan hashes) change correctness on "
                "C6 event streams, and what does replaying from an empty store cost?",
    "metrics": "Fully correct = no duplicate message, no unexpected send, no missed send and final submittal "
               "statuses equal to the gold (share of streams). Latency = record latency_ms in seconds per stream "
               "(local CPU). Secondary: summed duplicates, unexpected sends, missed sends (counts).",
    "n": "Held-out n = {n} streams (gold cib-gen-0.3; runs {runs}); superseded gold cib-gen-0.2 rows (runs "
         "{runs_sup}) and dev (30 streams) shown as secondary.",
    "method": "Wilson 95 % for accuracy; exact McNemar on the paired held-out items (b = {mc_b}, c = {mc_c}); "
              "cluster-bootstrap mean latency and paired-bootstrap latency difference; ECDF of raw per-stream "
              "latency, no smoothing.",
    "interpretation": "Accuracy ties: Axiom {acc_a}, ablation {acc_b} (McNemar p = {mc_p}); superseded gold "
                      "{sup_a} vs {sup_b}; dev {dev_a} vs {dev_b}. Duplicates {dup} (Axiom / ablation). The only "
                      "measured difference is time: median {med_a} s vs {med_b} s ({ratio}×), mean {mean_a} vs "
                      "{mean_b} s, paired difference {dlat} s.",
    "limitations": "H5 is untestable as designed: the ablation keeps the mailbox idempotency keys, so it does not "
                   "remove the dedup mechanism (LIMITATIONS.md, SCI-2/SCI-7). C6 measures conformance with our own "
                   "gold, which had a disclosed defect (Amendment 2, fixed in Amendment 4). Mock mailbox transport, "
                   "simulated crashes; synthetic data. Latency depends on this machine.",
}
