"""F09: SCHEDBench v2 held-out primary test: 44 unexposed JSPLib items among the first 100, e2e vs legacy (paired)."""
from __future__ import annotations

from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.transforms import blended_transform_factory as blend

from bench.research_lab import common as C
from bench.research_lab import style as S
from bench.research_lab.figures import _sched as K

FIG_ID = "F09"
SLUG = "sched_primary"
TITLE = "SCHEDBench v2 held-out primary test: Axiom vs legacy on 44 unexposed JSPLib items"

SRC = [K.HELD_E2E, K.HELD_LEG]


def _subsets(h: dict) -> dict:
    e2e = h["e2e"]
    j_all = [i for i in h["order"] if e2e[i]["source_family"] == "JSPLib"]
    j_prim = [i for i in j_all if not e2e[i]["exposed_to_engine_dev"]]
    rc = [i for i in h["order"] if e2e[i]["source_family"] == "RCPSP-SM"]
    return {"primary": j_prim, "jsp_all": j_all, "rcpsp": rc}


def _paired(h: dict, items: list) -> dict:
    e2e, leg = h["e2e"], h["legacy"]
    a = {i: bool(e2e[i]["joint"]) for i in items}
    b = {i: bool(leg[i]["joint"]) for i in items}
    mc = C.mcnemar_exact(a, b)
    both = [i for i in items if e2e[i]["feasible"] and leg[i]["feasible"]]
    ga = {i: e2e[i]["gap"] for i in both}
    gb = {i: leg[i]["gap"] for i in both}
    diff = C.paired_bootstrap(ga, gb, {})
    cells = {"both": sum(a[i] and b[i] for i in items), "e2e_only": sum(a[i] and not b[i] for i in items),
             "legacy_only": sum((not a[i]) and b[i] for i in items),
             "neither": sum((not a[i]) and not b[i] for i in items)}
    return {"mc": mc, "diff": diff, "cells": cells, "k_e2e": sum(a.values()), "k_leg": sum(b.values()),
            "n": len(items), "n_both_feasible": len(both)}


def build(fd: C.FigureData):
    h = K.heldout_first100(fd)
    summ = fd.read_json(C.V2 / "heldout" / "summary_first100_b5_s0.json")
    sub = _subsets(h)
    res = {k: _paired(h, v) for k, v in sub.items()}
    split = C.SPLIT["heldout"]
    labels = {"primary": "JSPLib, 44 unexposed (PRIMARY)", "jsp_all": "JSPLib, all incl. exposed (secondary)",
              "rcpsp": "RCPSP-SM, text-feasible (descriptive)"}
    for key, r in res.items():
        lab = labels[key].replace("44", str(r["n"]))
        labels[key] = lab
        for cell, v in r["cells"].items():
            fd.add("A paired joint" if key == "primary" else "C secondary", lab, cell, f"count_joint_{cell}", v,
                   n=r["n"], unit="items", split=split, source_ids=SRC)
        for sysname, k in (("Axiom", r["k_e2e"]), ("Legacy engine", r["k_leg"])):
            lo, hi = C.wilson(k, r["n"])
            fd.add("A paired joint" if key == "primary" else "C secondary", f"{lab} | {sysname}", "joint",
                   "joint_share", k / r["n"], ci_lo=lo, ci_hi=hi, n=r["n"], unit="share of items", split=split,
                   ci_method=C.CI_WILSON, source_ids=SRC)
        for m in ("b", "c", "p"):
            fd.add("A paired joint" if key == "primary" else "C secondary", lab, "Axiom vs legacy", f"mcnemar_{m}",
                   r["mc"][m], n=r["n"], unit="items" if m != "p" else "p-value", split=split,
                   ci_method=C.CI_MCNEMAR, source_ids=SRC)
        d = r["diff"]
        fd.add("C gap difference", lab, "Axiom - legacy", "mean_paired_gap_difference", d["mean"], ci_lo=d["lo"],
               ci_hi=d["hi"], n=d["n"], unit="fraction of BKS (gap points)", split=split,
               ci_method=C.CI_BOOT_PAIRED + " (cluster = item_id: one rendering per source instance)",
               source_ids=SRC)
    # per-item gaps (panel B)
    prim = sub["primary"]
    order = sorted(prim, key=lambda i: (h["e2e"][i]["gap"], h["legacy"][i]["gap"]))
    for i in order:
        fd.add("B per-item gap", "Axiom", i, "gap", h["e2e"][i]["gap"], n=1, unit="fraction of BKS", split=split,
               source_ids=[K.HELD_E2E])
        fd.add("B per-item gap", "Legacy engine", i, "gap", h["legacy"][i]["gap"], n=1, unit="fraction of BKS",
               split=split, source_ids=[K.HELD_LEG])

    p = res["primary"]
    prim_s = summ["JSPLib"]["primary_unexposed"]["paired_vs_legacy"]
    fam_ci = prim_s["gap_diff"]["cluster_bootstrap95_by_family"]
    rc_art = summ["RCPSP-SM"].get("artifacts", {})
    fd.facts.update(
        k_e2e=f"{p['k_e2e']}/{p['n']}", k_leg=f"{p['k_leg']}/{p['n']}", b=str(p["mc"]["b"]), c=str(p["mc"]["c"]),
        p=f"{p['mc']['p']:.2e}", diff=f"{100 * p['diff']['mean']:.1f}",
        diff_ci=f"[{100 * p['diff']['lo']:.1f}, {100 * p['diff']['hi']:.1f}]",
        fam_ci=f"[{100 * fam_ci[0]:.1f}, {100 * fam_ci[1]:.1f}]",
        summ_p=f"{prim_s['joint']['mcnemar_exact_p']:.2e}",
        n_j=str(res["jsp_all"]["n"]), k_j=f"{res['jsp_all']['k_e2e']}/{res['jsp_all']['n']}",
        kl_j=f"{res['jsp_all']['k_leg']}/{res['jsp_all']['n']}",
        n_r=str(res["rcpsp"]["n"]), k_r=f"{res['rcpsp']['k_e2e']}/{res['rcpsp']['n']}",
        kl_r=f"{res['rcpsp']['k_leg']}/{res['rcpsp']['n']}",
        rc_below=", ".join(rc_art.get("below_bks", [])) or "none",
        rc_below_opt=", ".join(rc_art.get("below_proven_optimal", [])) or "none",
        n_exposed=str(res["jsp_all"]["n"] - p["n"]),
        n_runorder=str(len(h["order"])),
        diff_j=f"{100 * res['jsp_all']['diff']['mean']:.1f}", diff_r=f"{100 * res['rcpsp']['diff']['mean']:.1f}",
    )
    fd.notes.append(f"Protocol primary gap-difference CI (family-clustered bootstrap, B=2000, seed 0) read from "
                    f"summary_first100_b5_s0.json: {fd.facts['fam_ci']} (percentage points); not plotted.")

    title = (f"On 44 unexposed held-out JSPLib items Axiom is near-optimal on {p['k_e2e']}/{p['n']} vs "
             f"{p['k_leg']}/{p['n']} for the legacy engine (exact McNemar p = {p['mc']['p']:.1e})")
    title = title.replace("44 unexposed", f"{p['n']} unexposed")
    subt = ("SCHEDBench v2 held-out split, primary configuration (5 s, 8 workers, seed 0), first 100 records in run "
            "order (protocol Amendment 3); primary set = JSPLib items not exposed during engine development "
            "(Amendment 1.6). Same items, same checker for both systems; both read the problem text (deterministic, "
            "$0). Near-optimal = feasible and gap to BKS ≤ 5 %. Source: results/schedbench_v2/heldout/*.jsonl.")
    foot = ("Secondary rows are descriptive (protocol A1.7): the full JSPLib set includes items exposed during "
            "development; RCPSP-SM feasibility is for the text, and makespans below BKS are rendering artifacts "
            f"(below BKS: {fd.facts['rc_below']}; below a proven optimum: {fd.facts['rc_below_opt']}). Protocol's "
            f"primary CI (family-clustered, B = 2000, seed 0): {fd.facts['fam_ci']} points.")
    height = 5.6
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, height, title, subt, foot, legend_row=True)
    gs = fig.add_gridspec(2, 2, left=0.13, right=0.985, top=top - 0.16 / height, bottom=bottom + 0.3 / height,
                          width_ratios=[1.0, 1.15], height_ratios=[1.0, 1.0], wspace=0.42, hspace=0.75)

    # ---- A: 2x2
    ax = fig.add_subplot(gs[0, 0])
    cells = p["cells"]
    grid = {(1, 1): ("both", cells["both"]), (1, 0): ("legacy_only", cells["legacy_only"]),
            (0, 1): ("e2e_only", cells["e2e_only"]), (0, 0): ("neither", cells["neither"])}
    for (lj, ej), (name, v) in grid.items():
        fc = S.AXIOM_LIGHT if name == "e2e_only" else ("#f5f5f4" if name in ("both", "legacy_only") else S.SURFACE)
        ax.add_patch(Rectangle((ej + 0.03, lj + 0.03), 0.94, 0.94, fc=fc, ec=S.GRID, lw=0.6))
        ax.text(ej + 0.5, lj + 0.56, str(v), ha="center", va="center", fontsize=11, fontweight="bold", color=S.TEXT)
        sub_lab = {"both": "both near-optimal", "legacy_only": "legacy only (c)", "e2e_only": "Axiom only (b)",
                   "neither": "neither"}[name]
        ax.text(ej + 0.5, lj + 0.25, sub_lab, ha="center", va="center", fontsize=6.0, color=S.TEXT_2)
    ax.set_xlim(0, 2)
    ax.set_ylim(0, 2)
    ax.set_xticks([0.5, 1.5])
    ax.set_xticklabels(["not near-opt.", "near-optimal"])
    ax.set_yticks([0.5, 1.5])
    ax.set_yticklabels(["Legacy:\nnot near-opt.", "Legacy:\nnear-optimal"])
    ax.set_xlabel("Axiom (CP-SAT, 5 s)")
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.tick_params(length=0)
    ax.set_title(f"A  Paired outcome · held-out primary set (n={p['n']})", fontsize=7.8, pad=14)
    ax.text(0.0, 1.015, f"exact McNemar b = {p['mc']['b']}, c = {p['mc']['c']}, p = {p['mc']['p']:.1e}",
            transform=ax.transAxes, fontsize=6.3, color=S.TEXT_2, va="bottom")

    # ---- B: dumbbell
    axb = fig.add_subplot(gs[:, 1])
    S.grid_x(axb)
    for y, i in enumerate(order):
        ge, gl = 100 * h["e2e"][i]["gap"], 100 * h["legacy"][i]["gap"]
        axb.plot([ge, gl], [y, y], color=S.GREY_4, lw=1.0, zorder=1)
        axb.plot([gl], [y], marker="s", ms=3.4, mfc=S.GREY_2, mec=S.SURFACE, mew=0.4, ls="none", zorder=2)
        axb.plot([ge], [y], marker="o", ms=3.8, mfc=S.AXIOM, mec=S.SURFACE, mew=0.4, ls="none", zorder=3)
    axb.axvline(100 * C.GAP_THRESHOLD, color=S.WHISKER, lw=0.7, ls=(0, (3, 2)), zorder=1)
    axb.text(100 * C.GAP_THRESHOLD + 0.6, -1.4, "5 % threshold", fontsize=6.0, color=S.TEXT_2, va="center")
    axb.set_ylim(len(order) - 0.3, -2.2)
    axb.set_yticks([])
    axb.spines["left"].set_visible(False)
    axb.set_xlim(left=-1)
    axb.set_xlabel("Gap to BKS (%), one row per item, sorted by Axiom gap")
    axb.set_title(f"B  Per-item gap · held-out primary set (n={p['n']})", fontsize=7.8, pad=4)

    # ---- C: mean paired gap difference
    axc = fig.add_subplot(gs[1, 0])
    S.grid_x(axc)
    keys = ["primary", "jsp_all", "rcpsp"]
    for y, k in enumerate(keys):
        d = res[k]["diff"]
        S.point(axc, 100 * d["mean"], y, 100 * d["lo"], 100 * d["hi"], kind="axiom" if k == "primary" else "comp",
                i=y - 1, filled=(k == "primary"))
    axc.axvline(0, color=S.AXIS, lw=0.7)
    for y, k in enumerate(keys):
        axc.text(0.01, y - 0.36, f"{labels[k]}: near-optimal {res[k]['k_e2e']}/{res[k]['n']} vs "
                 f"{res[k]['k_leg']}/{res[k]['n']}", transform=blend(axc.transAxes, axc.transData), fontsize=6.0,
                 color=S.TEXT if k == "primary" else S.TEXT_2, fontweight="bold" if k == "primary" else "normal",
                 va="center", ha="left", bbox=dict(boxstyle="square,pad=0.1", fc=S.SURFACE, ec="none"), zorder=5)
    axc.set_yticks([])
    axc.spines["left"].set_visible(False)
    axc.set_ylim(len(keys) - 0.45, -0.75)
    axc.set_xlabel("Mean paired gap difference, Axiom − legacy (points)")
    axc.set_title("C  Mean paired gap difference · held-out", fontsize=7.8, pad=4)
    handles = [Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=5, label="Axiom (CP-SAT, 5 s)"),
               Line2D([], [], marker="s", color=S.GREY_2, mec=S.SURFACE, ls="none", ms=4.5,
                      label="Legacy engine (one-pass heuristic)"),
               Line2D([], [], color=S.WHISKER, lw=0.8, label="95 % CI (B = 10,000, seed 20261208)"),
               Line2D([], [], marker="o", mfc=S.SURFACE, mec=S.GREY_1, ls="none", ms=4.5,
                      label="secondary / descriptive (not a test)")]
    S.legend_row(fig, handles)
    return fig


DOC = {
    "question": "On fresh held-out SCHEDBench items, does Axiom's CP-SAT engine (5 s) produce near-optimal JSPLib "
                "schedules more often than the legacy one-pass heuristic on the same items (pre-registered primary "
                "test, protocol A1.7 with Amendment 3)?",
    "metrics": "Near-optimal (`joint`) = feasible under our checker and gap (makespan − BKS)/BKS ≤ 5 %; gap per item "
               "as a fraction of BKS (plotted in %); paired gap difference = mean over items where both are feasible "
               "of gap(Axiom) − gap(legacy), in percentage points.",
    "n": "Primary: the {k_e2e} split denominator, i.e. the unexposed JSPLib items among the first {n_runorder} "
         "held-out records in run order. Secondary: all {n_j} JSPLib items (including {n_exposed} exposed to the "
         "engine during development) and {n_r} RCPSP-SM items.",
    "method": "Exact two-sided McNemar on the paired near-optimal indicator (b = Axiom only, c = legacy only). "
              "Wilson 95 % for each share (CSV). Paired gap difference with the brief's cluster bootstrap (cluster = "
              "item id; v2 records carry no source_instance and each source instance has one rendering), B = 10,000, "
              "seed 20261208. The protocol's own primary interval is family-clustered (B = 2000, seed 0) and is "
              "quoted from summary_first100_b5_s0.json, not recomputed: {fam_ci} points.",
    "interpretation": "Axiom is near-optimal on {k_e2e} primary items vs {k_leg} for legacy (b = {b}, c = {c}, exact "
                      "McNemar p = {p}; the protocol summary reports p = {summ_p}). The mean paired gap difference "
                      "is {diff} points {diff_ci}; both this interval and the protocol's family-clustered one lie "
                      "below 0, so the pre-registered H1 rule is met on this reduced sample. Secondary, descriptive: "
                      "all JSPLib {k_j} vs {kl_j} (difference {diff_j} points); RCPSP-SM {k_r} vs {kl_r} (difference "
                      "{diff_r} points).",
    "limitations": "Reduced sample: 44 of the 110 planned primary items (Amendment 3: run stopped at the user's "
                   "request; items after the first 100 are not analysed). Our checker, not the paper's verifier. The "
                   "held-out split is fresh for the engine, not for the parsers. RCPSP-SM rows are descriptive and "
                   "text-feasible only; below-BKS items: {rc_below} (below a proven optimum: {rc_below_opt}). "
                   "Budgets 1/30/60 s and seeds 1-2 were not run.",
}
