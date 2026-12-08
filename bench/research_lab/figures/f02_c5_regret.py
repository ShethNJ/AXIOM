"""F02: C5 economic regret (modeled $) across every scored policy, cluster-bootstrap 95 % CI, held-out and dev."""
from __future__ import annotations

import numpy as np
from matplotlib.lines import Line2D

from bench.research_lab import common as C
from bench.research_lab import style as S

FIG_ID = "F02"
SLUG = "c5_regret"
TITLE = "C5 economic regret across all policies (modeled $, cluster-bootstrap 95 %)"
SUITE = "cib-c5"


def _kind(m: str) -> str:
    return "axiom" if m in C.AXIOM_IDS else ("oracle" if m in C.ORACLE_IDS else "comp")


def collect(fd: C.FigureData) -> dict:
    """split -> model -> dict(ci, values, records, runs)."""
    out: dict = {}
    for split in ("heldout", "dev"):
        out[split] = {}
        for row in C.cib_rows(fd, SUITE, split):
            m = row["model_id"]
            if row["status"] != "scored":
                fd.add_not_run(split, C.label(m), row["status"], row["n_items"], C.SPLIT[split], row["runs"])
                continue
            recs = C.cib_records(fd, SUITE, split, m)
            vals = [float(r["metrics"]["regret_usd"]) for r in recs]
            ci = C.cluster_bootstrap(vals, [C.cluster_of(r) for r in recs])
            out[split][m] = {"ci": ci, "vals": vals, "recs": recs, "runs": row["runs"]}
            fd.add(split, C.label(m), m, "mean_regret_usd", ci["mean"], ci_lo=ci["lo"], ci_hi=ci["hi"], n=ci["n"],
                   unit="modeled $ per item", split=C.SPLIT[split], ci_method=C.CI_BOOT, source_ids=row["runs"])
    return out


def build(fd: C.FigureData):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator

    plt.rcParams["text.parse_math"] = False  # literal "$" in labels (modeled dollars), no mathtext
    data = collect(fd)
    ho = data["heldout"]
    order = sorted(ho, key=lambda m: (ho[m]["ci"]["mean"], C.label(m)))
    # facts
    ax_ci = ho["criticalpath-v5"]["ci"]
    vals = ho["criticalpath-v5"]["vals"]
    recs = ho["criticalpath-v5"]["recs"]
    total = sum(vals)
    top = max(recs, key=lambda r: r["metrics"]["regret_usd"])
    share = top["metrics"]["regret_usd"] / total if total else float("nan")
    g = ho["baseline-greedy-one-step"]["ci"]
    v3 = ho["criticalpath-v3"]["ci"]
    dev_ax = data["dev"]["criticalpath-v5"]["ci"]
    fd.facts.update(
        axiom_mean=f"${ax_ci['mean']:,.0f}", axiom_ci=f"[${ax_ci['lo']:,.0f}, ${ax_ci['hi']:,.0f}]",
        axiom_median=f"${np.median(vals):,.0f}", top_item=top["item_id"], top_share=f"{100 * share:.0f} %",
        n_zero=f"{sum(1 for v in vals if v == 0)}/{len(vals)}",
        greedy_mean=f"${g['mean']:,.0f}", greedy_ci=f"[${g['lo']:,.0f}, ${g['hi']:,.0f}]",
        v3_mean=f"${v3['mean']:,.0f}", dev_axiom=f"${dev_ax['mean']:,.2f}", n_ho=str(ax_ci["n"]),
        n_dev=str(dev_ax["n"]), n_policies=str(len(order)))
    two = ho.get("policy-two-step")
    same = two is not None and all(abs(a - b) < 1e-9 for a, b in zip(
        [r["metrics"]["regret_usd"] for r in two["recs"]], vals))
    fd.facts["two_step_note"] = ("Axiom and the two-step policy have identical per-item regret on held-out"
                                 if same else "Axiom and the two-step policy differ on held-out")

    non_ref = {m: ho[m]["ci"]["mean"] for m in ho if m not in C.ORACLE_IDS}
    lowest = abs(non_ref["criticalpath-v5"] - min(non_ref.values())) < 1e-9
    rank = "has the lowest mean" if lowest else "does not have the lowest mean"
    tie = " (tied with the two-step policy)" if same else ""
    title = (f"Axiom{tie} {rank} C5 regret, {fd.facts['axiom_mean']} per item, but one item "
             f"({top['item_id']}) is {fd.facts['top_share']} of it and the median is {fd.facts['axiom_median']}")
    sub = (f"Mean decision regret per item = mean over 200 common-random-number worlds of loss(policy) − "
           f"loss(exact expectimax reference), in modeled $ (synthetic worlds). Marker = mean; whisker = cluster "
           f"bootstrap 95 % CI by source_instance (B = 10,000). Held-out n = {ax_ci['n']}, dev n = {dev_ax['n']}. "
           f"Rows sorted by held-out mean. Deterministic policies on structured input, $0. "
           f"Source: results/runs/<run>/records.jsonl of the run ids in results/runs/_report_floorfix/summary.json.")
    foot = (f"Axiom median regret is {fd.facts['axiom_median']} ({fd.facts['n_zero']} held-out items at exactly $0). "
            f"Regret can be negative on misspecified-prior items (the reference is optimal under the agent's model, "
            f"not the truth). {fd.facts['two_step_note']}. Direct-model rows: n/a (no direct-model protocol for C5).")
    fig, top_f, bottom_f = S.new_figure(S.DOUBLE_COL, 4.6, title, sub, foot, legend_row=True)
    gs = fig.add_gridspec(1, 2, left=0.235, right=0.975, top=top_f, bottom=bottom_f + 0.42 / 4.6, wspace=0.12,
                          width_ratios=[1.0, 1.0])
    ys = {m: i for i, m in enumerate(order)}
    comp_idx = {}
    for m in order:
        if _kind(m) == "comp":
            comp_idx[m] = len(comp_idx)
    for j, split in enumerate(("heldout", "dev")):
        ax = fig.add_subplot(gs[0, j])
        S.grid_x(ax)
        ax.axvline(0, color=S.ORACLE_EDGE, lw=0.7, ls=(0, (2.5, 2)), zorder=1)
        hi_max = 0.0
        for m in order:
            d = data[split].get(m)
            if d is None:
                continue
            ci = d["ci"]
            hi_max = max(hi_max, ci["hi"])
            S.point(ax, ci["mean"], ys[m], ci["lo"], ci["hi"], kind=_kind(m), i=comp_idx.get(m, 0))
            if m == "criticalpath-v5":
                ax.annotate(f"${ci['mean']:,.0f}" if ci["mean"] >= 10 else f"${ci['mean']:,.2f}",
                            (ci["hi"], ys[m]), xytext=(4, 0), textcoords="offset points", va="center",
                            fontsize=6.4, color=S.TEXT, fontweight="bold")
        ax.set_ylim(len(order) - 0.4, -0.6)
        ax.set_yticks(range(len(order)))
        if j == 0:
            ax.set_yticklabels([C.label(m) for m in order], fontsize=6.6)
            for t, m in zip(ax.get_yticklabels(), order):
                if m in C.AXIOM_IDS:
                    t.set_fontweight("bold")
                    t.set_color(S.TEXT)
        else:
            ax.set_yticklabels([])
        ax.tick_params(axis="y", length=0)
        ax.set_xlim(-0.04 * hi_max - 300, hi_max * 1.06)
        ax.xaxis.set_major_locator(MaxNLocator(5))
        ax.xaxis.set_major_formatter(lambda x, _: f"${x:,.0f}")
        ax.set_xlabel("mean regret per item (modeled $)")
        n = next(iter(data[split].values()))["ci"]["n"]
        ax.set_title(f"{'Held-out' if split == 'heldout' else 'Dev'} (n = {n})", fontsize=7.8, pad=12)
        S.split_badge(ax, C.SPLIT[split], x=1.0, y=1.01)
    handles = [Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=5, label="Axiom"),
               Line2D([], [], marker="s", color=S.GREY_2, mec=S.SURFACE, ls="none", ms=5,
                      label="comparator (marker = system)"),
               Line2D([], [], marker="o", mfc="none", mec=S.ORACLE_EDGE, ls="none", ms=5,
                      label="reference / oracle (regret $0 by construction)"),
               Line2D([], [], color=S.WHISKER, lw=0.8, label="cluster bootstrap 95 % CI")]
    S.legend_row(fig, handles)
    fd.notes.append("Per-item regret = metrics.regret_usd (mean over the item's 200 common-random-number worlds).")
    return fig


DOC = {
    "question": "How much money (modeled $) does each C5 policy lose against the exact expectimax reference when it "
                "decides when to act, ask, reserve or wait?",
    "metrics": "Per-item `metrics.regret_usd` = mean over the item's 200 common-random-number worlds of loss(policy) − "
               "loss(expectimax reference), averaged over items. Unit: modeled $ per item (synthetic worlds).",
    "n": "Held-out n = {n_ho} items per policy, dev n = {n_dev}; {n_policies} scored policies.",
    "method": "Cluster bootstrap 95 % CI by source_instance (each CIB item is its own instance), B = 10,000, seed "
              "20261208. No test on this figure (paired comparisons are F03/F04).",
    "interpretation": "Axiom's held-out mean regret is {axiom_mean} {axiom_ci}; its median is {axiom_median} and "
                      "{n_zero} items have zero regret. One item, {top_item}, contributes {top_share} of Axiom's "
                      "total regret, so the mean is fragile. The independent greedy one-step baseline is at "
                      "{greedy_mean} {greedy_ci}: the intervals overlap (the paired test is in F03/F04). The "
                      "deterministic v3 policy loses {v3_mean}. On dev Axiom's mean is {dev_axiom}. {two_step_note}.",
    "limitations": "Synthetic worlds and modeled dollars. C5 passes the policy posterior marginals computed by the "
                   "benchmark (SCI-16), so it does not test Axiom's own belief updating. Regret can be negative on "
                   "misspecified-prior items. The held-out mean is dominated by a single item.",
}
