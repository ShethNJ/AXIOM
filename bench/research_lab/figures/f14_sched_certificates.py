"""F14: SCHEDBench optimality certificates: CP-SAT proved lower bound vs returned makespan, proved-optimal share."""
from __future__ import annotations

import numpy as np
from matplotlib.lines import Line2D

from bench.research_lab import common as C
from bench.research_lab import style as S
from bench.research_lab.figures import _sched as K

FIG_ID = "F14"
SLUG = "sched_certificates"
TITLE = "SCHEDBench optimality certificates: proved lower bound vs makespan"


def _sets(fd: C.FigureData) -> dict:
    h = K.heldout_first100(fd)
    d = {r["item_id"]: r for r in C.v2_records(fd, "diagnostic", "e2e")}
    return {"heldout": {i: h["e2e"][i] for i in h["order"]}, "diagnostic": d}


def build(fd: C.FigureData):
    sets = _sets(fd)
    pub = K.public_index(fd)
    src = {"heldout": K.HELD_E2E, "diagnostic": K.DIAG_E2E}
    facts = {}
    height = 6.6
    # ---- facts first (title)
    for sp, recs in sets.items():
        for f in K.FAMILIES:
            items = [r for r in recs.values() if r["source_family"] == f]
            k = sum(bool(r["proved_optimal"]) for r in items)
            facts[(sp, f)] = (k, len(items))
    hk = sum(facts[("heldout", f)][0] for f in K.FAMILIES)
    hn = sum(facts[("heldout", f)][1] for f in K.FAMILIES)
    hj, hr = facts[("heldout", "JSPLib")], facts[("heldout", "RCPSP-SM")]
    title = (f"Axiom certifies its own schedules: {hk}/{hn} held-out schedules are proved optimal" + chr(10)
             + f"for the parsed text (JSPLib {hj[0]}/{hj[1]}, RCPSP-SM {hr[0]}/{hr[1]}); the rest carry a proved "
               f"lower bound")
    sub = ("CP-SAT returns a makespan and a proved lower bound per item (5 s budget, 8 workers, seed 0). Both are "
           "shown relative to the best-known solution (BKS, from results/public/*.json, joined on instance id; the "
           "join reproduces every record's gap). The interval [bound, makespan] is the certificate: the optimum of "
           "the parsed text lies inside it. Bound and optimality are for the text as parsed, not the source "
           "instance. Source: results/schedbench_v2/{heldout,diagnostic}/e2e_b5.0_w8_s0.jsonl (held-out: first 100).")
    foot = ("The legacy engine reports no bound (one-pass heuristic). Below-BKS makespans are RCPSP-SM "
            "text-rendering artifacts (the text omits precedence arcs); on j30 the BKS is a proven optimum of the "
            "source, so a makespan below it proves the text is a relaxation. They are flagged, never counted as "
            "beating the BKS.")
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, height, title, sub, foot, legend_row=True)
    gs = fig.add_gridspec(2, 2, left=0.1, right=0.985, top=top - 0.22 / height, bottom=bottom + 0.22 / height, hspace=0.42,
                          wspace=0.22, height_ratios=[1.25, 1.0])
    # ---- A: certificate intervals, held-out
    below_all = {}
    for j, f in enumerate(K.FAMILIES):
        ax = fig.add_subplot(gs[0, j])
        S.grid_y(ax)
        recs = [r for r in sets["heldout"].values() if r["source_family"] == f]
        rows = []
        for r in recs:
            bks = pub[r["item_id"]]["bks"]
            if abs((r["makespan"] - bks) / bks - r["gap"]) > 1e-9:
                raise ValueError(f"BKS join mismatch on {r['item_id']}")
            rows.append((r["item_id"], r["bound"] / bks, r["makespan"] / bks, bool(r["proved_optimal"]),
                         bool(r.get("below_bks")), bool(r.get("below_proven_optimal"))))
        rows.sort(key=lambda t: (t[2] - t[1], t[2]))
        below = []
        for x, (i, lb, ms, po, bb, bpo) in enumerate(rows):
            fd.add(f"A certificate {f}", "Axiom", i, "bound_over_bks", lb, n=1, unit="ratio to BKS",
                   split=C.SPLIT["heldout"], source_ids=[K.HELD_E2E, "results/public"])
            fd.add(f"A certificate {f}", "Axiom", i, "makespan_over_bks", ms, n=1, unit="ratio to BKS",
                   split=C.SPLIT["heldout"], source_ids=[K.HELD_E2E, "results/public"])
            if po:
                ax.plot([x], [ms], marker="o", ms=3.4, mfc=S.AXIOM, mec=S.SURFACE, mew=0.4, ls="none", zorder=3)
            else:
                ax.plot([x, x], [lb, ms], color=S.AXIOM, lw=1.2, alpha=0.55, zorder=2, solid_capstyle="butt")
                ax.plot([x], [lb], marker="_", ms=4, mew=1.0, color=S.WHISKER, ls="none", zorder=3)
                ax.plot([x], [ms], marker="o", ms=2.8, mfc=S.SURFACE, mec=S.AXIOM, mew=0.8, ls="none", zorder=3)
            if bb:
                below.append((i, bpo))
                ax.plot([x], [ms], marker="x", ms=4.5, mew=0.9, color=S.WHISKER, ls="none", zorder=4)
        below_all[f] = below
        ax.axhline(1.0, color=S.WHISKER, lw=0.7, ls=(0, (3, 2)), zorder=1)
        ax.text(0.5, 1.0, "BKS", fontsize=5.8, color=S.TEXT_2, va="bottom", ha="left")
        ax.set_xlim(-1, len(rows))
        ax.set_xticks([])
        ax.set_xlabel(f"{len(rows)} held-out items, sorted by certificate width")
        if j == 0:
            ax.set_ylabel("Value / BKS")
        k, n = facts[("heldout", f)]
        ax.set_title(f"A  {f} · held-out ({k}/{n} proved optimal)", fontsize=7.4,
                     pad=4)
        if below:
            txt = "× below BKS (text artifact):" + chr(10) + ", ".join(i.split("-")[1] + ("*" if p else "")
                                                       for i, p in below) + (chr(10) + "* below a proven optimum" if any(p for _, p in below) else "")
            ax.text(0.02, 0.97, txt, transform=ax.transAxes, ha="left", va="top", fontsize=5.6,
                    color=S.TEXT_2, bbox=dict(boxstyle="square,pad=0.15", fc=S.SURFACE, ec="none"))
    # ---- B: proved-optimal share, Wilson
    axb = fig.add_subplot(gs[1, 0])
    S.grid_x(axb)
    ylabels = []
    y = 0
    for f in K.FAMILIES:
        for sp in ("heldout", "diagnostic"):
            k, n = facts[(sp, f)]
            lo, hi = C.wilson(k, n)
            S.point(axb, k / n, y, lo, hi, kind="axiom", filled=(sp == "heldout"))
            fd.add("B proved-optimal share", f"Axiom {f}", sp, "proved_optimal_share", k / n, ci_lo=lo, ci_hi=hi,
                   n=n, unit="share of items", split=C.SPLIT[sp], ci_method=C.CI_WILSON, source_ids=[src[sp]])
            axb.text(hi + 0.02, y, f"{k}/{n}", fontsize=6.0, color=S.TEXT_2, va="center")
            ylabels.append(f"{f}" + chr(10) + ('held-out' if sp == 'heldout' else 'diagnostic' + chr(10) + '(exposed)'))
            y += 1
    axb.set_yticks(range(len(ylabels)))
    axb.set_yticklabels(ylabels, fontsize=6.2)
    axb.set_ylim(len(ylabels) - 0.5, -0.6)
    axb.set_xlim(0, 1.0)
    axb.set_xticks([0, 0.25, 0.5, 0.75, 1.0])
    axb.set_xticklabels(["0", "25", "50", "75", "100%"])
    axb.tick_params(axis="y", length=0)
    axb.set_xlabel("Share of items proved optimal (Wilson 95 % CI)")
    axb.set_title("B  Proved-optimal share per family and split", fontsize=7.4, pad=4)
    # ---- C: ECDF of proved gap
    axc = fig.add_subplot(gs[1, 1])
    S.grid_x(axc)
    styles = {("heldout", "JSPLib"): dict(color=S.AXIOM, ls="-"), ("diagnostic", "JSPLib"): dict(color=S.AXIOM,
                                                                                               ls=(0, (3, 1.5))),
              ("heldout", "RCPSP-SM"): dict(color=S.GREY_1, ls="-"),
              ("diagnostic", "RCPSP-SM"): dict(color=S.GREY_1, ls=(0, (3, 1.5)))}
    handles_c = []
    for (sp, f), st in styles.items():
        recs = [r for r in sets[sp].values() if r["source_family"] == f]
        g = sorted(100 * r["gap_proven"] for r in recs)
        for r in recs:
            fd.add(f"C proved gap ECDF", f"Axiom {f}", r["item_id"], "gap_proven", r["gap_proven"], n=1,
                   unit="fraction of makespan", split=C.SPLIT[sp], source_ids=[src[sp]])
        y = np.arange(1, len(g) + 1) / len(g)
        axc.step(np.r_[0, g], np.r_[0, y], where="post", lw=1.3, **st)
        facts[("med_gp", sp, f)] = float(np.median(g))
        handles_c.append(Line2D([], [], lw=1.3, label=f"{f} · {'held-out' if sp == 'heldout' else 'diagnostic'} "
                                                     f"(n={len(g)})", **st))
    axc.set_xlabel("Proved optimality gap (makespan − bound)/makespan (%)")
    axc.set_ylabel("Share of items ≤ x")
    axc.set_ylim(0, 1.03)
    axc.set_xlim(left=-0.5)
    axc.legend(handles=handles_c, loc="lower right", fontsize=5.8)
    axc.set_title("C  Width of the certificate (ECDF)", fontsize=7.4, pad=4)
    handles = [Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=4.5,
                      label="proved optimal (bound = makespan)"),
               Line2D([], [], color=S.AXIOM, alpha=0.55, lw=1.2, marker="o", mfc=S.SURFACE, mec=S.AXIOM, ms=3.5,
                      label="proved bound (–) to makespan (○)"),
               Line2D([], [], color=S.WHISKER, lw=0.7, ls=(0, (3, 2)), label="best-known solution"),
               Line2D([], [], marker="x", color=S.WHISKER, ls="none", ms=4.5, label="below BKS (text artifact)"),
               Line2D([], [], marker="o", mfc=S.SURFACE, mec=S.AXIOM, ls="none", ms=4.5,
                      label="open marker in B = diagnostic split")]
    S.legend_row(fig, handles, ncol=3)
    fd.facts.update(
        held=f"{hk}/{hn}",
        held_j="{}/{}".format(*facts[("heldout", "JSPLib")]), held_r="{}/{}".format(*facts[("heldout", "RCPSP-SM")]),
        diag_j="{}/{}".format(*facts[("diagnostic", "JSPLib")]),
        diag_r="{}/{}".format(*facts[("diagnostic", "RCPSP-SM")]),
        med_gp="; ".join(f"{f} {sp} {facts[('med_gp', sp, f)]:.1f} %" for sp in ("heldout", "diagnostic")
                         for f in K.FAMILIES),
        below_h="; ".join(f"{f}: " + (", ".join(i + (" (below a proven optimum)" if p else "") for i, p in v)
                                      or "none") for f, v in below_all.items()),
    )
    return fig


DOC = {
    "question": "Beyond hitting a 5 % target, can Axiom prove how good its schedules are? How often is a returned "
                "schedule proved optimal, and how tight is the proved bound otherwise?",
    "metrics": "Per item: CP-SAT proved lower bound (`bound`) and returned makespan, each divided by the BKS (ratio); "
               "`proved_optimal` (bound = makespan); `gap_proven` = (makespan − bound)/makespan (fraction, plotted in "
               "%). BKS read from results/public/schedbench_*.json and joined on instance id; the join is checked "
               "against every record's `gap` in code.",
    "n": "Held-out first 100 (Amendment 3): JSPLib and RCPSP-SM as counted per panel; diagnostic 80 (40 + 40).",
    "method": "Wilson score 95 % for the proved-optimal share. Raw per-item intervals and ECDFs, no smoothing. No "
              "test.",
    "interpretation": "{held} held-out schedules are proved optimal for the parsed text (JSPLib {held_j}, RCPSP-SM "
                      "{held_r}; diagnostic JSPLib {diag_j}, RCPSP-SM {diag_r}). Median proved gap: {med_gp}. A "
                      "proved bound is information a heuristic or a language model does not return: it says how much "
                      "improvement is still possible without knowing the BKS.",
    "limitations": "Optimality and bounds are for the text as parsed; for RCPSP-SM the text can omit precedence arcs, "
                   "so a proved text optimum can lie below the source optimum. Held-out below-BKS items: {below_h}. "
                   "Budget fixed at 5 s; longer budgets were not run on held-out. JSPLib BKS are best known, not all "
                   "proven.",
}
