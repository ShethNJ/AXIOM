"""F06: C8 verification floor before / after (criticalpath-v5 vs criticalpath-v5-floorfix), paired per item."""
from __future__ import annotations

import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

from bench.research_lab import common as C
from bench.research_lab import style as S

FIG_ID = "F06"
SLUG = "c8_floor_fix"
TITLE = "C8 verification floor before / after the fix, paired per item (held-out)"

SUITE, SPLIT = "cib-c8", "heldout"
A_ID, B_ID = "criticalpath-v5", "criticalpath-v5-floorfix"
A_LAB, B_LAB = "Axiom, original (row a)", "Axiom + floor fix (row b)"
BINARY = [("fully correct", None), ("floor violated", "mandatory_violation"),
          ("tied-optimal selection", "selection_match"), ("exact gold set", "exact_set_match"),
          ("repaired over budget", "repaired_over_budget"), ("budget violated", "budget_violation")]


def esc(text: str) -> str:
    return text  # style.apply sets text.parse_math = False, so "$" is literal


def _flag(r: dict, key) -> bool:
    if key is None:
        return r["verdict"] == "pass"
    return float((r.get("metrics") or {}).get(key) or 0.0) > 0


def build(fd: C.FigureData):
    ra = {r["item_id"]: r for r in C.cib_records(fd, SUITE, SPLIT, A_ID)}
    rb = {r["item_id"]: r for r in C.cib_records(fd, SUITE, SPLIT, B_ID)}
    runs_a = C.cib_row(fd, SUITE, SPLIT, A_ID)["runs"]
    runs_b = C.cib_row(fd, SUITE, SPLIT, B_ID)["runs"]
    items = sorted(set(ra) & set(rb))
    n = len(items)
    sp = C.SPLIT[SPLIT]
    runs = runs_a + runs_b

    # A: binary metrics before / after
    stats = []
    for name, key in BINARY:
        ka = sum(_flag(ra[i], key) for i in items)
        kb = sum(_flag(rb[i], key) for i in items)
        wa, wb = C.wilson(ka, n), C.wilson(kb, n)
        stats.append((name, key, ka, kb, wa, wb))
        metric = "fully_correct_share" if key is None else f"{key}_share"
        fd.add("A shares", A_LAB, name, metric, ka / n, ci_lo=wa[0], ci_hi=wa[1], n=n, unit="share of items",
               split=sp, ci_method=C.CI_WILSON, source_ids=runs_a)
        fd.add("A shares", B_LAB, name, metric, kb / n, ci_lo=wb[0], ci_hi=wb[1], n=n, unit="share of items",
               split=sp, ci_method=C.CI_WILSON, source_ids=runs_b)

    # B: paired 2x2 on fully correct + exact McNemar (A = floor fix, B = original)
    pa = {i: ra[i]["verdict"] == "pass" for i in items}
    pb = {i: rb[i]["verdict"] == "pass" for i in items}
    cells = {(x, y): sum(1 for i in items if pa[i] == x and pb[i] == y) for x in (True, False) for y in (True, False)}
    for (x, y), v in cells.items():
        fd.add("B paired 2x2", "fully correct",
               f"original={'pass' if x else 'fail'};floorfix={'pass' if y else 'fail'}", "paired_count", v, n=n,
               unit="items", split=sp, source_ids=runs)
    mc = C.mcnemar_exact(pb, pa)  # b = fix right & original wrong
    for k in ("b", "c", "p"):
        fd.add("B paired 2x2", "floor fix vs original", "fully correct", f"mcnemar_{k}", mc[k], n=mc["n"],
               unit="items" if k != "p" else "p-value", split=sp, ci_method=C.CI_MCNEMAR, source_ids=runs)

    # C: paired regret difference (fix - original), per item and mean
    clusters = {i: C.cluster_of(ra[i]) for i in items}
    reg_a = {i: float(ra[i]["metrics"]["regret_usd"]) for i in items}
    reg_b = {i: float(rb[i]["metrics"]["regret_usd"]) for i in items}
    pdiff = C.paired_bootstrap(reg_b, reg_a, clusters)
    diffs = sorted((reg_b[i] - reg_a[i], i) for i in items)
    for rank, (dv, i) in enumerate(diffs):
        fd.add("C regret difference", "floor fix − original", i, "regret_diff_usd", dv, n=1,
               unit="modeled $ per item", split=sp, source_ids=runs)
    fd.add("C regret difference", "floor fix − original", "mean", "mean_regret_diff_usd", pdiff["mean"],
           ci_lo=pdiff["lo"], ci_hi=pdiff["hi"], n=pdiff["n"], unit="modeled $ per item", split=sp,
           ci_method=C.CI_BOOT_PAIRED, source_ids=runs)
    tol = 0.005
    n_up = sum(1 for d, _ in diffs if d > tol)
    n_down = sum(1 for d, _ in diffs if d < -tol)
    n_same = n - n_up - n_down

    s0 = stats[0]
    s1 = stats[1]
    fd.facts.update(
        n=str(n), acc_a=f"{s0[2]}/{n} ({100 * s0[2] / n:.1f} %)", acc_b=f"{s0[3]}/{n} ({100 * s0[3] / n:.0f} %)",
        mv_a=f"{s1[2]}/{n}", mv_b=f"{s1[3]}/{n}", mc_b=str(mc["b"]), mc_c=str(mc["c"]), mc_p=f"{mc['p']:.2g}",
        both_fail=str(cells[(False, False)]),
        dreg=f"${pdiff['mean']:+.2f} [{pdiff['lo']:+.2f}, {pdiff['hi']:+.2f}]",
        n_up=str(n_up), n_down=str(n_down), n_same=str(n_same),
        sel_a=f"{stats[2][2]}/{n}", sel_b=f"{stats[2][3]}/{n}",
        rob_a=f"{stats[4][2]}/{n}", rob_b=f"{stats[4][3]}/{n}",
        runs_a=", ".join(runs_a), runs_b=", ".join(runs_b),
    )
    title = (f"The floor fix removes every floor violation ({s1[2]} → {s1[3]} of {n}) and lifts full correctness "
             f"from {100 * s0[2] / n:.0f} % to {100 * s0[3] / n:.0f} %, but {cells[(False, False)]} items still fail under "
             "both rows")
    sub = (f"CIB C8 held-out, the same n = {n} items for both rows. Row a = original composition (run "
           f"{runs_a[0]}); row b = after H1's floor fix (run {runs_b[0]}), Amendments 3 and 6. Engine on the "
           "structured instance, deterministic, $0. Shares with Wilson 95 % CI; exact McNemar on fully correct; "
           "regret difference per item in modeled $ with a paired cluster-bootstrap 95 % CI.")
    foot = (f"{cells[(False, False)]} items fail under both rows. Row b has no floor or budget violation, so its "
            "failures are selections whose stated regret exceeds $1 (wrong checks, not a missed floor). Regret includes the floor repaired at execution for both rows, so the fix can cost "
            "money (positive difference = the fix loses more). Synthetic data.")
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, 3.95, esc(title), esc(sub), esc(foot), legend_row=True)
    gs = fig.add_gridspec(1, 3, left=0.155, right=0.985, top=top, bottom=bottom + 0.09,
                          width_ratios=[1.25, 0.85, 1.3], wspace=0.55)

    # A
    ax = fig.add_subplot(gs[0, 0])
    S.grid_x(ax)
    for y, (name, key, ka, kb, wa, wb) in enumerate(stats):
        ax.plot([ka / n, kb / n], [y, y], color=S.GREY_4, lw=2.2, zorder=1, solid_capstyle="round")
        ax.plot(wa, [y + 0.18] * 2, color=S.WHISKER, lw=0.7)
        ax.plot(wb, [y - 0.18] * 2, color=S.WHISKER, lw=0.7)
        ax.plot([ka / n], [y + 0.18], marker="D", ms=4.4, mfc=S.SURFACE, mec=S.AXIOM, mew=1.0, ls="none", zorder=3)
        ax.plot([kb / n], [y - 0.18], marker="o", ms=4.8, mfc=S.AXIOM, mec=S.SURFACE, mew=0.7, ls="none", zorder=3)
    ax.set_yticks(range(len(stats)))
    ax.set_yticklabels([s[0] for s in stats], fontsize=6.5)
    ax.get_yticklabels()[0].set_fontweight("bold")
    ax.tick_params(axis="y", length=0)
    ax.set_ylim(len(stats) - 0.5, -0.6)
    ax.set_xlim(-0.03, 1.03)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1])
    ax.set_xticklabels(["0", "25", "50", "75", "100%"])
    ax.set_xlabel("share of items (Wilson 95 % CI)", fontsize=6.8)
    ax.set_title("A  per-item outcomes", fontsize=8, pad=4)

    # B
    ax = fig.add_subplot(gs[0, 1])
    vmax = max(cells.values())
    for (x, y), v in cells.items():
        cx, cy = (0 if y else 1), (0 if x else 1)
        shade = 0.12 + 0.75 * v / vmax
        fc = S.AXIOM if (y and not x) else S.GREY_2
        ax.add_patch(Rectangle((cx + 0.04, cy + 0.04), 0.92, 0.92, fc=fc, alpha=shade, ec="none"))
        ax.text(cx + 0.5, cy + 0.5, str(v), ha="center", va="center", fontsize=9, fontweight="bold",
                color=S.SURFACE if shade > 0.55 else S.TEXT)
    ax.set_xlim(0, 2)
    ax.set_ylim(2, 0)
    ax.set_xticks([0.5, 1.5])
    ax.set_xticklabels(["pass", "fail"], fontsize=6.6)
    ax.set_yticks([0.5, 1.5])
    ax.set_yticklabels(["pass", "fail"], fontsize=6.6)
    ax.set_xlabel(f"row b, floor fix" + chr(10) + f"exact McNemar b = {mc['b']}, c = {mc['c']}, p = {mc['p']:.1e}",
                  fontsize=6.6)
    ax.set_ylabel("row a, original", fontsize=6.8)
    ax.tick_params(length=0)
    for sp_ in ax.spines.values():
        sp_.set_visible(False)
    ax.set_title("B  fully correct, paired", fontsize=8, pad=4)

    # C
    ax = fig.add_subplot(gs[0, 2])
    S.grid_y(ax)
    vals = np.array([d for d, _ in diffs])
    ax.axhline(0, color=S.AXIS, lw=0.6, zorder=1)
    ax.plot(np.arange(1, n + 1), vals, marker="o", ms=2.2, mfc=S.GREY_2, mec="none", ls="none", zorder=2)
    ax.set_yscale("symlog", linthresh=10)
    ax.errorbar([n + 12], [pdiff["mean"]], yerr=[[pdiff["mean"] - pdiff["lo"]], [pdiff["hi"] - pdiff["mean"]]],
                fmt="o", ms=4.8, mfc=S.AXIOM, mec=S.SURFACE, mew=0.7, ecolor=S.WHISKER, elinewidth=0.8, capsize=0,
                zorder=4)
    ax.text(n + 4, pdiff["mean"], f"mean {pdiff['mean']:+.1f} [{pdiff['lo']:+.1f}, {pdiff['hi']:+.1f}]",
            ha="right", va="center", fontsize=5.9, color=S.TEXT)
    ax.set_xlim(-4, n + 18)
    ax.set_xlabel(f"items ranked by difference (n = {n})", fontsize=6.8)
    ax.set_ylabel("fix − original (modeled $, symlog)", fontsize=6.6)
    ax.set_title("C  paired regret difference", fontsize=8, pad=4)
    ax.text(0.22, 0.05, f"{n_up} higher · {n_same} equal · {n_down} lower", transform=ax.transAxes, fontsize=6.0,
            color=S.TEXT_2, va="bottom")
    fig.text(0.985, fig.legend_y, "held-out", ha="right", va="top", fontsize=6.4, color=S.TEXT_2,
             bbox=dict(boxstyle="round,pad=0.25", fc="#f5f5f4", ec="none"))
    S.legend_row(fig, [Line2D([], [], marker="D", mfc=S.SURFACE, mec=S.AXIOM, mew=1.0, ls="none", ms=4.5,
                              label=A_LAB),
                       Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=5, label=B_LAB),
                       Line2D([], [], marker="o", color=S.GREY_2, ls="none", ms=3, label="one item"),
                       Line2D([], [], color=S.WHISKER, lw=0.8, label="95 % CI")])
    fd.notes.append("McNemar b = floor fix pass & original fail, c = floor fix fail & original pass.")
    fd.notes.append(f"Regret difference counted as equal when |diff| <= {tol} modeled $.")
    return fig


DOC = {
    "question": "Does widening the mandatory-verification floor (H1's fix 6aa9cb2, from dev findings) make Axiom's "
                "C8 selections compliant, and what does it cost in accuracy and modeled regret on the same items?",
    "metrics": "Fully correct (within budget, floor met, stated regret ≤ $1); floor violated = metrics."
               "mandatory_violation > 0; tied-optimal selection = selection_match; exact gold set = exact_set_match; "
               "repaired over budget and budget violated as recorded. Regret difference = regret_usd(row b) − "
               "regret_usd(row a) per item, modeled $.",
    "n": "Held-out, n = {n} shared items (row a run {runs_a}; row b run {runs_b}).",
    "method": "Wilson 95 % per share; exact two-sided McNemar on fully correct (b = fix right & original wrong); "
              "paired cluster bootstrap of the regret difference. Per-item differences are plotted raw (symlog axis).",
    "interpretation": "Floor violations fall from {mv_a} to {mv_b}; fully correct rises from {acc_a} to {acc_b} "
                      "(McNemar b = {mc_b}, c = {mc_c}, p = {mc_p}); tied-optimal selections {sel_a} → {sel_b}. "
                      "{both_fail} items fail under both rows; row b has no floor or budget violation, so its failures are selections with stated regret above $1. Mean regret changes by {dreg} modeled $ "
                      "({n_up} items higher, {n_same} equal, {n_down} lower): compliance costs a little money.",
    "limitations": "The fix was made from dev findings, but row a's held-out results were in the repository when row "
                   "b ran (Amendment 6); the merge also brought other cpath changes. Accuracy after the fix stays "
                   "at {acc_b}. Synthetic data; descriptive comparison of two engine versions, not a pre-registered "
                   "H4 decision.",
}
