"""F07: C4 calibration of the claimed P(on time) against the exact P and against one realised world (held-out)."""
from __future__ import annotations

import numpy as np
from matplotlib.lines import Line2D

from bench.research_lab import common as C
from bench.research_lab import style as S

FIG_ID = "F07"
SLUG = "c4_calibration"
TITLE = "C4 calibration: claimed vs exact P(on time), reliability diagram and Brier score (held-out)"

SUITE, SPLIT = "cib-c4", "heldout"
SYSTEMS = [("criticalpath-v5", "Axiom", "axiom"), ("criticalpath-v3", "v3 (no stochastic layer)", "comp"),
           ("oracle", "Oracle (exact enumeration)", "oracle")]
N_BINS = 10


def esc(text: str) -> str:
    return text  # style.apply sets text.parse_math = False, so "$" is literal


def _bins(p: np.ndarray, y: np.ndarray, ids: list) -> list[dict]:
    """Ten equal-width bins of claimed P: [lo, hi), last bin closed (bench/report.py reliability_bins)."""
    out = []
    for i in range(N_BINS):
        lo, hi = i / N_BINS, (i + 1) / N_BINS
        m = (p >= lo) & ((p < hi) if i < N_BINS - 1 else (p <= hi))
        if m.any():
            k = int(y[m].sum())
            n = int(m.sum())
            out.append(dict(lo=lo, hi=hi, n=n, k=k, mean_p=float(p[m].mean()), freq=k / n, w=C.wilson(k, n)))
    return out


def collect(fd: C.FigureData) -> dict:
    out = {}
    sp = C.SPLIT[SPLIT]
    for m, lab, kind in SYSTEMS:
        recs = C.cib_records(fd, SUITE, SPLIT, m)
        runs = C.cib_row(fd, SUITE, SPLIT, m)["runs"]
        acc = [r for r in recs if all(isinstance((r.get("metrics") or {}).get(k), (int, float))
                                      for k in ("p_pred", "p_exact", "realised"))]
        ids = [r["item_id"] for r in acc]
        p = np.array([r["metrics"]["p_pred"] for r in acc], float)
        e = np.array([r["metrics"]["p_exact"] for r in acc], float)
        y = np.array([r["metrics"]["realised"] for r in acc], float)
        bins = _bins(p, y, ids)
        brier = float(np.mean((p - y) ** 2))
        brier_exact = float(np.mean((e - y) ** 2))
        mae = float(np.mean(np.abs(p - e)))
        out[m] = dict(label=lab, kind=kind, n_all=len(recs), n=len(acc), p=p, e=e, y=y, ids=ids, bins=bins,
                      brier=brier, brier_exact=brier_exact, mae=mae, runs=runs)
        if m != "oracle":
            for i, pi, ei in zip(ids, p, e):
                fd.add("A claimed vs exact", lab, i, "claimed_p", pi, n=1, unit="probability", split=sp,
                       source_ids=runs)
                fd.add("A claimed vs exact", lab, i, "exact_p", ei, n=1, unit="probability", split=sp,
                       source_ids=runs)
        for b in bins:
            xb = f"[{b['lo']:.1f},{b['hi']:.1f}{']' if b['hi'] >= 1 else ')'}"
            fd.add("C reliability", lab, xb, "bin_mean_claimed_p", b["mean_p"], n=b["n"], unit="probability",
                   split=sp, source_ids=runs)
            fd.add("C reliability", lab, xb, "bin_observed_on_time_share", b["freq"], ci_lo=b["w"][0],
                   ci_hi=b["w"][1], n=b["n"], unit="share of items", split=sp, ci_method=C.CI_WILSON,
                   source_ids=runs)
        fd.add("scores", lab, "accepted plans", "brier_claimed_vs_realised", brier, n=len(acc),
               unit="Brier score", split=sp, source_ids=runs)
        fd.add("scores", lab, "accepted plans", "mae_claimed_vs_exact", mae, n=len(acc), unit="probability",
               split=sp, source_ids=runs)
    return out


def build(fd: C.FigureData):
    d = collect(fd)
    ax5, v3, orc = d["criticalpath-v5"], d["criticalpath-v3"], d["oracle"]
    fd.facts.update(
        n_ax=str(ax5["n"]), n_ax_all=str(ax5["n_all"]), n_v3=str(v3["n"]), n_or=str(orc["n"]),
        brier_ax=f"{ax5['brier']:.4f}", brier_v3=f"{v3['brier']:.4f}", brier_or=f"{orc['brier']:.4f}",
        brier_ax_exact=f"{ax5['brier_exact']:.4f}",
        mae_ax=f"{ax5['mae']:.4f}", mae_v3=f"{v3['mae']:.3f}",
        real_ax=f"{ax5['y'].mean():.3f}", real_v3=f"{v3['y'].mean():.3f}",
        pmin_ax=f"{ax5['p'].min():.3f}", emin_v3=f"{v3['e'].min():.3f}",
        v3_claim=", ".join(sorted({f"{x:g}" for x in v3["p"]})),
    )
    title = (f"Axiom's claimed P(on time) is within {ax5['mae']:.4f} of the exact P on average; v3 claims "
             f"certainty on every plan and misses by {v3['mae']:.2f}")
    sub = (f"CIB C4 risk-aware recovery, held-out ({ax5['n_all']} items). Only items with an accepted plan carry a "
           f"claimed P, so the subsets differ: Axiom n = {ax5['n']}, v3 n = {v3['n']}, oracle n = {orc['n']} "
           "(SCI-17: most items are generated so that the nominal plan fails, and v3 claims P = 1 by design). "
           "Exact P = enumeration under the stated model; realised = one seeded world per item. Engine rows on the "
           "structured instance, $0. Source: results/runs/<run>/records.jsonl, metrics p_pred, p_exact, realised.")
    foot = ("Reliability bins: ten equal-width bins of claimed P, [lo, hi), last bin closed; observed share on time "
            "with Wilson 95 % CI; bin n printed. Probabilities are modelled under synthetic assumptions "
            "(PRIORS.md), not real-world forecasts. No smoothing.")
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, 4.25, esc(title), esc(sub), esc(foot), legend_row=True)
    gs = fig.add_gridspec(1, 3, left=0.075, right=0.985, top=top, bottom=bottom + 0.075, wspace=0.34)
    sp_label = C.SPLIT[SPLIT]

    # A: full range scatter
    ax = fig.add_subplot(gs[0, 0])
    S.grid_x(ax)
    S.grid_y(ax)
    ax.plot([0, 1], [0, 1], color=S.GREY_3, lw=0.7, ls=(0, (3, 2)), zorder=1)
    ax.plot(v3["p"], v3["e"], marker="s", ms=3.2, mfc=S.GREY_2, mec=S.SURFACE, mew=0.3, ls="none", alpha=0.75,
            zorder=2)
    ax.plot(ax5["p"], ax5["e"], marker="o", ms=3.4, mfc=S.AXIOM, mec=S.SURFACE, mew=0.4, ls="none", zorder=3)
    ax.set_xlim(-0.02, 1.03)
    ax.set_ylim(-0.02, 1.03)
    ax.set_xlabel("claimed P(on time)", fontsize=6.8)
    ax.set_ylabel("exact P(on time) of the chosen plan", fontsize=6.8)
    ax.set_title("A  claimed vs exact P", fontsize=7.8, pad=4)
    ax.text(0.03, 0.97, f"v3: claims P = 1 on all {v3['n']}\nexact P down to {v3['e'].min():.2f}",
            transform=ax.transAxes, va="top", fontsize=6.0, color=S.TEXT_2)
    ax.set_aspect("equal", adjustable="box")

    # B: zoom on Axiom
    ax = fig.add_subplot(gs[0, 1])
    S.grid_x(ax)
    S.grid_y(ax)
    lo = min(ax5["p"].min(), ax5["e"].min()) - 0.01
    ax.plot([lo, 1.005], [lo, 1.005], color=S.GREY_3, lw=0.7, ls=(0, (3, 2)), zorder=1)
    ax.plot(ax5["p"], ax5["e"], marker="o", ms=3.6, mfc=S.AXIOM, mec=S.SURFACE, mew=0.4, ls="none", zorder=3)
    ax.set_xlim(lo, 1.005)
    ax.set_ylim(lo, 1.005)
    ax.set_xlabel("claimed P(on time)", fontsize=6.8)
    ax.set_ylabel("exact P(on time)", fontsize=6.8)
    ax.set_title(f"B  Axiom only, zoomed (n = {ax5['n']})", fontsize=7.8, pad=4)
    ax.text(0.97, 0.04, f"mean |claimed − exact| = {ax5['mae']:.4f}", transform=ax.transAxes, ha="right",
            va="bottom", fontsize=6.0, color=S.TEXT_2)
    ax.set_aspect("equal", adjustable="box")

    # C: reliability diagram
    ax = fig.add_subplot(gs[0, 2])
    S.grid_x(ax)
    S.grid_y(ax)
    ax.plot([0, 1], [0, 1], color=S.GREY_3, lw=0.7, ls=(0, (3, 2)), zorder=1)
    offs = {"criticalpath-v5": 0.0, "criticalpath-v3": 0.012, "oracle": -0.012}
    for m in ("criticalpath-v3", "oracle", "criticalpath-v5"):
        v = d[m]
        for b in v["bins"]:
            x = b["mean_p"] + offs[m]
            ax.plot([x, x], b["w"], color=S.WHISKER, lw=0.7, zorder=2)
            if v["kind"] == "axiom":
                ax.plot([x], [b["freq"]], marker="o", ms=4.6, mfc=S.AXIOM, mec=S.SURFACE, mew=0.6, ls="none",
                        zorder=4)
            elif v["kind"] == "oracle":
                ax.scatter([x], [b["freq"]], s=24, facecolors="none", edgecolors=S.ORACLE_EDGE, linewidths=0.9,
                           linestyles=(0, (1.6, 1.1)), zorder=3)
            else:
                ax.plot([x], [b["freq"]], marker="s", ms=4.0, mfc=S.GREY_2, mec=S.SURFACE, mew=0.6, ls="none",
                        zorder=3)
    # bin n for Axiom (the series the panel is about)
    for b in ax5["bins"]:
        ax.text(b["mean_p"], b["w"][0] - 0.012, f"n={b['n']}", ha="center", va="top", fontsize=5.6,
                color=S.TEXT_2)
    vb = v3["bins"][0]
    ax.text(vb["mean_p"] - 0.022, vb["freq"], f"v3 n={vb['n']}", ha="right", va="center", fontsize=5.6,
            color=S.TEXT_2)
    lo_c = min(min(b["w"][0] for b in v["bins"]) for v in d.values()) - 0.05
    lo_c = max(0.0, np.floor(lo_c * 10) / 10)
    ax.set_xlim(lo_c, 1.03)
    ax.set_ylim(lo_c, 1.03)
    ax.set_xlabel("claimed P (bin mean)", fontsize=6.8)
    ax.set_ylabel("observed share on time (one world per item)", fontsize=6.8)
    ax.set_title("C  reliability diagram (zoomed)", fontsize=7.8, pad=4)
    ax.text(0.03, 0.03, "Brier, claimed vs realised (own subset)\n"
            f"Axiom {ax5['brier']:.4f} · oracle {orc['brier']:.4f} · v3 {v3['brier']:.4f}", transform=ax.transAxes,
            va="bottom", fontsize=5.9, color=S.TEXT_2)
    ax.set_aspect("equal", adjustable="box")
    fig.text(0.985, fig.legend_y, sp_label, ha="right", va="top", fontsize=6.4, color=S.TEXT_2,
             bbox=dict(boxstyle="round,pad=0.25", fc="#f5f5f4", ec="none"))
    S.legend_row(fig, [
        Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=5, label=f"Axiom (n = {ax5['n']})"),
        Line2D([], [], marker="s", color=S.GREY_2, mec=S.SURFACE, ls="none", ms=4.5,
               label=f"v3, no stochastic layer (n = {v3['n']})"),
        Line2D([], [], marker="o", mfc="none", mec=S.ORACLE_EDGE, ls="none", ms=5,
               label=f"oracle (n = {orc['n']})"),
        Line2D([], [], color=S.GREY_3, lw=0.7, ls=(0, (3, 2)), label="perfect agreement"),
        Line2D([], [], color=S.WHISKER, lw=0.8, label="Wilson 95 % CI")])
    fd.notes.append("Accepted-plan subset = records whose metrics carry p_pred, p_exact and realised.")
    fd.notes.append("Oracle shown only in the reliability panel (its claimed P equals the exact P by construction).")
    return fig


DOC = {
    "question": "When Axiom accepts a chance-constrained recovery plan, is the probability it claims (a one-sided "
                "validated Monte Carlo estimate) close to the exact probability, and calibrated against outcomes?",
    "metrics": "Claimed P = metrics.p_pred; exact P = metrics.p_exact (exact enumeration under the stated model); "
               "realised = 1 if the plan was on time in one seeded world. MAE = mean |claimed − exact|. Brier = mean "
               "(claimed − realised)². Unit: probability.",
    "n": "Held-out C4, {n_ax_all} items; accepted-plan subsets: Axiom {n_ax}, v3 {n_v3}, oracle {n_or}.",
    "method": "Raw per-item scatter (no smoothing); reliability diagram with ten equal-width bins of claimed P and a "
              "Wilson 95 % interval on the observed on-time share in each bin; Brier and MAE as plain means. No test.",
    "interpretation": "Axiom's claimed P is within {mae_ax} of the exact P on average (claims range from {pmin_ax}); "
                      "its Brier score {brier_ax} equals the oracle's {brier_or} on its own subset (with exact P "
                      "in place of the claim it would be {brier_ax_exact}). v3 claims P = {v3_claim} for every plan; "
                      "the exact P of its plans goes down to {emin_v3} (MAE {mae_v3}, Brier {brier_v3}; realised "
                      "share {real_v3}).",
    "limitations": "Subsets differ by system (SCI-17): most C4 items are generated so that the nominal plan fails, "
                   "so v3's miscalibration restates the design — a sanity demonstration, not a contest. Realised "
                   "outcomes are one world per item, so bins are coarse; almost all of Axiom's claims fall in the "
                   "top bins. Probabilities are modelled (synthetic priors), not forecasts.",
}
