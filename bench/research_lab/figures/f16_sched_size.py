"""F16: SCHEDBench gap vs instance size, Axiom (CP-SAT, 5 s) vs the legacy one-pass heuristic, paired per item."""
from __future__ import annotations

import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from bench.research_lab import common as C
from bench.research_lab import style as S
from bench.research_lab.figures import _sched as K

FIG_ID = "F16"
SLUG = "sched_size"
TITLE = "SCHEDBench gap vs instance size: Axiom vs legacy engine"

# Size classes. JSPLib: operations = jobs x machines from the public record's `size` ("<jobs>x<machines>").
# The class edges are category definitions chosen to give three classes of similar held-out count.
JSP_BINS = [(0, 200, "≤ 200 ops"), (201, 400, "201–400 ops"), (401, 10 ** 9, "> 400 ops")]
RCP_CLASSES = ["j30", "j60", "j90", "j120"]
SPLIT_LABEL = {"heldout": "held-out (first 100)", "diagnostic": "diagnostic (exposed)"}


def _ops(size: str) -> int:
    j, m = size.lower().split("x")
    return int(j) * int(m)


def _jsp_class(ops: int) -> str:
    for lo, hi, lab in JSP_BINS:
        if lo <= ops <= hi:
            return lab
    raise ValueError(ops)


def _items(fd: C.FigureData) -> dict:
    """Per split: list of dicts (item, family, x size value, size class, e2e record, legacy record).
    Every item must join to a public record carrying the size field, and the RCPSP-SM v2 `family` must match the
    public `source_instance` prefix; otherwise the join is not clean and the figure refuses to build."""
    pub = K.public_index(fd)
    h = K.heldout_first100(fd)
    de = {r["item_id"]: r for r in C.v2_records(fd, "diagnostic", "e2e")}
    dl = {r["item_id"]: r for r in C.v2_records(fd, "diagnostic", "legacy")}
    if set(de) != set(dl):
        raise ValueError("diagnostic e2e / legacy item sets differ")
    out = {}
    for sp, (e2e, leg) in {"heldout": (h["e2e"], h["legacy"]), "diagnostic": (de, dl)}.items():
        rows = []
        for i, r in e2e.items():
            p = pub.get(i)
            if p is None:
                raise ValueError(f"{i}: no public record, size join not clean")
            if r["source_family"] == "JSPLib":
                if not p.get("size"):
                    raise ValueError(f"{i}: public record has no size")
                ops = _ops(p["size"])
                rows.append(dict(item=i, fam="JSPLib", x=ops, cls=_jsp_class(ops), size=p["size"], e=r, l=leg[i]))
            else:
                si = p.get("source_instance") or ""
                if not si.startswith(r["family"]) or r["family"] not in RCP_CLASSES:
                    raise ValueError(f"{i}: RCPSP-SM class mismatch ({r['family']} vs {si})")
                rows.append(dict(item=i, fam="RCPSP-SM", x=r["family"], cls=r["family"], size=si, e=r, l=leg[i]))
        out[sp] = rows
    return out


def build(fd: C.FigureData):
    data = _items(fd)
    src = {"heldout": [K.HELD_E2E, K.HELD_LEG, "results/public"], "diagnostic": [K.DIAG_E2E, K.DIAG_LEG,
                                                                                 "results/public"]}
    classes = {"JSPLib": [b[2] for b in JSP_BINS], "RCPSP-SM": RCP_CLASSES}
    # ---- near-optimal shares per class (facts + panel B)
    share = {}
    for sp, rows in data.items():
        for f in K.FAMILIES:
            for c in classes[f]:
                rs = [t for t in rows if t["fam"] == f and t["cls"] == c]
                for eng, key in (("e2e", "e"), ("legacy", "l")):
                    k = sum(bool(t[key]["joint"]) for t in rs)
                    share[(sp, f, c, eng)] = (k, len(rs))
    med = {}
    for f in K.FAMILIES:
        for c in classes[f]:
            for eng, key in (("e2e", "e"), ("legacy", "l")):
                g = [100 * t[key]["gap"] for t in data["heldout"] if t["fam"] == f and t["cls"] == c]
                med[(f, c, eng)] = float(np.median(g))

    def frac(t):
        return f"{t[0]}/{t[1]}"

    jf, jl = classes["JSPLib"][0], classes["JSPLib"][-1]
    rf, rl = RCP_CLASSES[0], RCP_CLASSES[-1]
    grows_j = med[("JSPLib", jl, "e2e")] > med[("JSPLib", jf, "e2e")]
    title = (f"Axiom's held-out JSPLib gap {'grows' if grows_j else 'does not grow'} with size (median "
             f"{med[('JSPLib', jf, 'e2e')]:.1f} % at {jf}, {med[('JSPLib', jl, 'e2e')]:.1f} % at {jl})"
             + chr(10) + "while its median gap is at or below the legacy engine's in every size class of both families")
    # verify the 'below legacy in every class' clause; reword if it does not hold
    every = all(med[(f, c, "e2e")] <= med[(f, c, "legacy")] for f in K.FAMILIES for c in classes[f])
    if not every:
        title = title.split(chr(10))[0] + chr(10) + "and its median gap is above the legacy engine's in at least one size class"
    sub = ("Each item paired: Axiom (CP-SAT, 5 s budget, 8 workers, seed 0) and the legacy one-pass heuristic on the "
           "same parsed text. Gap = (makespan − BKS)/BKS; every schedule here is feasible. JSPLib size = jobs × "
           "machines from the public record's `size`; RCPSP-SM size class j30–j120 = activities per project. "
           "Source: results/schedbench_v2/{heldout,diagnostic}/{e2e_b5.0,legacy_bNone}_w8_s0.jsonl joined to "
           "results/public/schedbench_*.json on instance id (all items join; RCPSP-SM class matches source_instance).")
    foot = ("Held-out = first 100 records in run order (Amendment 3), legacy paired on the same items. Diagnostic = "
            "the 80 items exposed during engine development. Negative gaps are RCPSP-SM text-rendering artifacts "
            "(the text omits precedence arcs). Size classes are descriptive: no trend test, items are not "
            "size-balanced across families.")
    height = 6.6
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, height, title, sub, foot, legend_row=True)
    gs = fig.add_gridspec(2, 2, left=0.085, right=0.985, top=top - 0.2 / height, bottom=bottom + 0.22 / height,
                          hspace=0.5, wspace=0.2, width_ratios=[1.35, 1.0])
    # ---- A: held-out scatter, paired
    rng_j = {c: k for k, c in enumerate(RCP_CLASSES)}
    for j, f in enumerate(K.FAMILIES):
        ax = fig.add_subplot(gs[0, j])
        S.grid_y(ax)
        rows = sorted((t for t in data["heldout"] if t["fam"] == f), key=lambda t: t["item"])
        n = len(rows)
        for q, t in enumerate(rows):
            if f == "JSPLib":
                xp = t["x"] * (1 + 0.035 * ((q % 5) - 2))  # small multiplicative offset: several items share a size
            else:
                xp = rng_j[t["x"]] + 0.07 * ((q % 7) - 3)
            ge, gl = 100 * t["e"]["gap"], 100 * t["l"]["gap"]
            ax.plot([xp, xp], [ge, gl], color=S.GREY_3, lw=0.6, zorder=1)
            ax.plot([xp], [gl], marker="s", ms=3.0, mfc=S.GREY_2, mec=S.SURFACE, mew=0.4, ls="none", zorder=2)
            ax.plot([xp], [ge], marker="o", ms=3.4, mfc=S.AXIOM, mec=S.SURFACE, mew=0.4, ls="none", zorder=3)
            for eng, key in (("Axiom", "e"), ("Legacy", "l")):
                fd.add(f"A gap vs size {f}", eng, t["item"], "gap", t[key]["gap"], n=1, unit="fraction of BKS",
                       split=C.SPLIT["heldout"], source_ids=src["heldout"])
            fd.add(f"A gap vs size {f}", "size", t["item"], "operations" if f == "JSPLib" else "size_class",
                   t["x"] if f == "JSPLib" else RCP_CLASSES.index(t["x"]), n=1,
                   unit="jobs x machines" if f == "JSPLib" else "index of j30,j60,j90,j120",
                   split=C.SPLIT["heldout"], source_ids=["results/public"])
        ax.axhline(C.GAP_THRESHOLD * 100, color=S.WHISKER, lw=0.7, ls=(0, (3, 2)), zorder=1)
        ax.axhline(0, color=S.AXIS, lw=0.6, zorder=1)
        if f == "JSPLib":
            ax.set_xscale("log")
            ax.set_xticks([50, 100, 200, 400, 1000])
            ax.set_xticklabels(["50", "100", "200", "400", "1000"])
            ax.minorticks_off()
            ax.set_xlabel("Operations (jobs × machines), log scale")
            for lo, hi, lab in JSP_BINS[:-1]:
                ax.axvline(hi + 0.5, color=S.GRID, lw=0.8, zorder=0)
        else:
            ax.set_xticks(range(len(RCP_CLASSES)))
            ax.set_xticklabels(RCP_CLASSES)
            ax.set_xlim(-0.5, len(RCP_CLASSES) - 0.5)
            ax.set_xlabel("Activities per project (PSPLIB class)")
            ax.axhspan(ax.get_ylim()[0], 0, color=S.GREY_4, alpha=0.35, zorder=0, lw=0)
            ax.text(0.98, 0.02, "below BKS: text artifact", transform=ax.transAxes, ha="right", va="bottom",
                    fontsize=5.8, color=S.TEXT_2)
        if j == 0:
            ax.set_ylabel("Gap to BKS (%)")
        ax.set_title(f"A  {f} · held-out gap per item (n={n})", fontsize=7.4, pad=4)
    # ---- B: near-optimal share per class, Wilson
    for j, f in enumerate(K.FAMILIES):
        ax = fig.add_subplot(gs[1, j])
        S.grid_y(ax)
        cl = classes[f]
        offs = {("heldout", "e2e"): -0.21, ("diagnostic", "e2e"): -0.07, ("heldout", "legacy"): 0.07,
                ("diagnostic", "legacy"): 0.21}
        for k, c in enumerate(cl):
            for (sp, eng), o in offs.items():
                kk, nn = share[(sp, f, c, eng)]
                if nn == 0:
                    continue
                lo, hi = C.wilson(kk, nn)
                S.point(ax, k + o, kk / nn, lo, hi, kind="axiom" if eng == "e2e" else "comp", i=1,
                        filled=(sp == "heldout"), ms=4.0, orient="v")
                fd.add(f"B near-optimal share by size {f}", K.ENGINE_LABEL[eng], c, "near_optimal_share", kk / nn,
                       ci_lo=lo, ci_hi=hi, n=nn, unit="share of items", split=C.SPLIT[sp],
                       ci_method=C.CI_WILSON, source_ids=src[sp])
            nh = share[("heldout", f, c, "e2e")][1]
            nd = share[("diagnostic", f, c, "e2e")][1]
            ax.text(k, -0.2, f"n={nh} / {nd}", ha="center", va="top", fontsize=5.6, color=S.TEXT_2)
        ax.set_xticks(range(len(cl)))
        ax.set_xticklabels(cl)
        ax.set_xlim(-0.5, len(cl) - 0.5)
        ax.set_ylim(-0.3, 1.04)
        ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
        ax.set_yticklabels(["0", "25", "50", "75", "100%"])
        ax.tick_params(axis="x", length=0)
        if j == 0:
            ax.set_ylabel("Near-optimal share (Wilson 95 %)")
        ax.set_title(f"B  {f} · near-optimal share by class", fontsize=7.4, pad=4)
    handles = [Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=4.5,
                      label=K.ENGINE_LABEL["e2e"]),
               Line2D([], [], marker="s", color=S.GREY_2, mec=S.SURFACE, ls="none", ms=4.2,
                      label=K.ENGINE_LABEL["legacy"]),
               Line2D([], [], color=S.GREY_3, lw=0.8, label="same item (A)"),
               Line2D([], [], color=S.WHISKER, lw=0.7, ls=(0, (3, 2)), label="5 % near-optimal threshold"),
               Line2D([], [], marker="o", mfc=S.SURFACE, mec=S.GREY_1, ls="none", ms=4.2,
                      label="open = diagnostic split (B); n = held-out / diagnostic"),
               Patch(fc=S.GREY_4, alpha=0.35, label="below BKS (artifact)")]
    S.legend_row(fig, handles, ncol=3)
    fd.facts.update(
        jsp_share="; ".join(f"{c}: Axiom {frac(share[('heldout', 'JSPLib', c, 'e2e')])} vs legacy "
                            f"{frac(share[('heldout', 'JSPLib', c, 'legacy')])}" for c in classes["JSPLib"]),
        rcp_share="; ".join(f"{c}: Axiom {frac(share[('heldout', 'RCPSP-SM', c, 'e2e')])} vs legacy "
                            f"{frac(share[('heldout', 'RCPSP-SM', c, 'legacy')])}" for c in RCP_CLASSES),
        med_jsp="; ".join(f"{c}: Axiom {med[('JSPLib', c, 'e2e')]:.1f} % vs legacy {med[('JSPLib', c, 'legacy')]:.1f} %"
                          for c in classes["JSPLib"]),
        med_rcp="; ".join(f"{c}: Axiom {med[('RCPSP-SM', c, 'e2e')]:.1f} % vs legacy "
                          f"{med[('RCPSP-SM', c, 'legacy')]:.1f} %" for c in RCP_CLASSES),
        every="holds" if every else "does not hold",
        rf=rf, rl=rl,
    )
    return fig


DOC = {
    "question": "Does Axiom's advantage over the legacy engine depend on instance size, and where does the 5 s "
                "CP-SAT budget start to fall short of near-optimal?",
    "metrics": "Gap = (makespan − BKS)/BKS per item (plotted in %); near-optimal = feasible and gap ≤ 5 %. JSPLib size "
               "= jobs × machines from results/public/schedbench_jsp_parser_dispatch.json `size`; RCPSP-SM class "
               "j30/j60/j90/j120 from the v2 `family` field, checked against the public `source_instance` prefix.",
    "n": "Held-out first 100 (Amendment 3; JSPLib and RCPSP-SM counts per class printed under panel B) and the 80 "
         "diagnostic items; legacy paired on the same items.",
    "method": "Raw per-item paired points (A). Near-optimal share per size class with Wilson score 95 % intervals "
              "(B). The JSPLib class edges (200 and 400 operations) are fixed category definitions. No trend test.",
    "interpretation": "Held-out near-optimal by JSPLib size class: {jsp_share}. Median gap: {med_jsp}. RCPSP-SM: "
                      "{rcp_share}; median gap {med_rcp}. Axiom median gap at or below legacy in every class: "
                      "{every}.",
    "limitations": "Classes are small (about 10–20 items each), so the Wilson intervals overlap between neighbouring "
                   "classes; size is confounded with benchmark source (e.g. dmu and ta dominate the largest JSPLib "
                   "class). One budget (5 s) only. Diagnostic items were exposed during engine development.",
}
