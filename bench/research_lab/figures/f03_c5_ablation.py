"""F03: C5 architectural ablation. Paired regret differences regret(ablation) - regret(Axiom) and paired McNemar on
fully correct, for removing value of information, option reservations, and two-step lookahead."""
from __future__ import annotations

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from bench.research_lab import common as C
from bench.research_lab import style as S

FIG_ID = "F03"
SLUG = "c5_ablation"
TITLE = "C5 architectural ablation: paired regret and fully-correct differences vs Axiom"
SUITE = "cib-c5"
SPLIT = "heldout"
REF = "criticalpath-v5"
SLICE = "reservation-available"   # preregistered H3 slice (bench/report.py REGRET_SLICES)
ABLATIONS = [("ablation-no-voi", "Remove value of information"),
             ("ablation-no-reservations", "Remove option reservations"),
             ("ablation-one-step", "Remove two-step lookahead")]


def _usd(x: float) -> str:
    return f"−${abs(x):,.0f}" if x < 0 else f"+${x:,.0f}"


def build(fd: C.FigureData):
    plt.rcParams["text.parse_math"] = False
    ref_row = C.cib_row(fd, SUITE, SPLIT, REF)
    ref = {r["item_id"]: r for r in C.cib_records(fd, SUITE, SPLIT, REF)}
    res = []
    for m, name in ABLATIONS:
        row = C.cib_row(fd, SUITE, SPLIT, m)
        recs = {r["item_id"]: r for r in C.cib_records(fd, SUITE, SPLIT, m)}
        clusters = {i: C.cluster_of(r) for i, r in recs.items()}
        src = sorted(set(row["runs"]) | set(ref_row["runs"]))
        out = {"m": m, "name": name, "src": src}
        for tag in (None, SLICE):
            a = {i: float(r["metrics"]["regret_usd"]) for i, r in recs.items() if tag is None or tag in r["tags"]}
            b = {i: float(ref[i]["metrics"]["regret_usd"]) for i in a if i in ref}
            d = C.paired_bootstrap(a, b, clusters)
            out["all" if tag is None else "slice"] = d
            fd.add("A regret difference", f"{C.label(m)} − Axiom", "all items" if tag is None else f"tag {tag}",
                   "paired_regret_diff_usd", d["mean"], ci_lo=d["lo"], ci_hi=d["hi"], n=d["n"],
                   unit="modeled $ per item", split=C.SPLIT[SPLIT], ci_method=C.CI_BOOT_PAIRED, source_ids=src)
        mc = C.mcnemar_exact({i: ref[i]["verdict"] == "pass" for i in ref},
                             {i: r["verdict"] == "pass" for i, r in recs.items()})
        out["mc"] = mc
        for k in ("b", "c", "p"):
            fd.add("B fully correct (paired)", f"Axiom vs {C.label(m)}", "Axiom only correct" if k == "b" else (
                "ablation only correct" if k == "c" else "exact McNemar"), f"mcnemar_{k}", mc[k], n=mc["n"],
                unit="items" if k != "p" else "p-value", split=C.SPLIT[SPLIT], ci_method=C.CI_MCNEMAR,
                source_ids=src)
        res.append(out)

    # facts
    f = {}
    for o, key in zip(res, ("voi", "res", "one")):
        d, s = o["all"], o["slice"]
        f[f"{key}_diff"] = f"{_usd(d['mean'])} [{_usd(d['lo'])}, {_usd(d['hi'])}]"
        f[f"{key}_slice"] = f"{_usd(s['mean'])} [{_usd(s['lo'])}, {_usd(s['hi'])}] (n = {s['n']})"
        f[f"{key}_mc"] = f"b = {o['mc']['b']}, c = {o['mc']['c']}, p = {o['mc']['p']:.2g}"
        f[f"{key}_excl"] = "excludes 0" if (d["lo"] > 0 or d["hi"] < 0) else "includes 0"
    f["n"] = str(res[0]["all"]["n"])
    f["n_slice"] = str(res[0]["slice"]["n"])
    fd.facts.update(f)
    v, r_, o1 = (x["all"] for x in res)
    title = (f"Removing VOI or reservations costs {_usd(v['mean'])} and {_usd(r_['mean'])} of C5 regret per item;"
             + chr(10) + f"removing the two-step lookahead costs {_usd(o1['mean'])}")
    sub = (f"Paired per-item differences on the same held-out items (n = {f['n']}; preregistered slice "
           f"'{SLICE}' n = {f['n_slice']}). (A) regret(ablation) − regret(Axiom), modeled $; positive = the ablation "
           f"loses more money; paired cluster bootstrap 95 % CI (B = 10,000). (B) items fully correct (regret ≤ $1, "
           f"no illegal action) for Axiom only vs the ablation only, exact two-sided McNemar. Deterministic policies "
           f"on structured input. Source: C5 held-out records of the run ids in results/runs/_report_floorfix/"
           f"summary.json.")
    foot = ("Multiplicity is not corrected (≥ 20 preregistered confirmatory tests, SCI-13); the lookahead effect is "
            "suggestive only. The no-VOI ablation hides questions from the same production rule; it is not 'ask "
            "everything' (baseline-chase-all, F02). C5 hands the policy benchmark-computed posterior marginals (SCI-16).")
    H = 3.7
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, H, title, sub, foot, legend_row=True)
    gs = fig.add_gridspec(1, 2, left=0.215, right=0.975, top=top, bottom=bottom + 0.40 / H, wspace=0.38,
                          width_ratios=[1.25, 1.0])
    # panel A
    ax = fig.add_subplot(gs[0, 0])
    S.grid_x(ax)
    ax.axvline(0, color=S.WHISKER, lw=0.7, zorder=1)
    hi = max(max(o["all"]["hi"], o["slice"]["hi"]) for o in res)
    lo = min(min(o["all"]["lo"], o["slice"]["lo"]) for o in res)
    for k, o in enumerate(res):
        d, s = o["all"], o["slice"]
        S.point(ax, d["mean"], k - 0.13, d["lo"], d["hi"], kind="comp", i=k)
        S.point(ax, s["mean"], k + 0.17, s["lo"], s["hi"], kind="comp", i=k, filled=False, ms=4.2)
        ax.annotate(_usd(d["mean"]), (d["hi"], k - 0.13), xytext=(4, 0), textcoords="offset points", va="center",
                    fontsize=6.3, color=S.TEXT)
    ax.set_yticks(range(len(res)))
    ax.set_yticklabels([o["name"] for o in res], fontsize=6.8)
    ax.tick_params(axis="y", length=0)
    ax.set_ylim(len(res) - 0.5, -0.6)
    ax.set_xlim(min(lo, 0) - 0.06 * (hi - lo), hi + 0.22 * (hi - lo))
    ax.xaxis.set_major_formatter(lambda x, _: _usd(x) if x else "$0")
    ax.set_xlabel("regret(ablation) − regret(Axiom), modeled $ per item")
    ax.set_title("A  Paired regret difference", fontsize=7.8, pad=12)
    S.split_badge(ax, C.SPLIT[SPLIT], x=1.0, y=1.01)
    # panel B: mirrored counts of discordant pairs
    bx = fig.add_subplot(gs[0, 1])
    S.grid_x(bx)
    mx = max(max(o["mc"]["b"], o["mc"]["c"]) for o in res)
    for k, o in enumerate(res):
        b, c, p = o["mc"]["b"], o["mc"]["c"], o["mc"]["p"]
        bx.barh(k - 0.08, b, height=0.38, color=S.AXIOM, edgecolor=S.SURFACE, linewidth=0.8, zorder=2)
        bx.barh(k - 0.08, -c, height=0.38, color=S.GREY_2, edgecolor=S.SURFACE, linewidth=0.8, zorder=2)
        bx.text(b + mx * 0.03, k - 0.08, f"{b}", va="center", fontsize=6.4, color=S.TEXT)
        bx.text(-c - mx * 0.03, k - 0.08, f"{c}", va="center", ha="right", fontsize=6.4, color=S.TEXT)
        bx.text(mx * 0.02, k + 0.36, f"exact McNemar p = {p:.2g}", va="center", ha="left", fontsize=5.9, color=S.TEXT_2)
    bx.axvline(0, color=S.WHISKER, lw=0.7, zorder=3)
    bx.set_yticks(range(len(res)))
    bx.set_yticklabels([])
    bx.tick_params(axis="y", length=0)
    bx.set_ylim(len(res) - 0.4, -0.75)
    bx.set_xlim(-mx * 0.35, mx * 1.3)
    bx.xaxis.set_major_formatter(lambda x, _: f"{abs(x):.0f}")
    bx.set_xlabel("discordant items")
    bx.set_title("B  Fully correct, paired", fontsize=7.8, pad=12)
    bx.text(0, -0.52, "ablation only ◂ ", ha="right", va="center", fontsize=5.9, color=S.TEXT_2)
    bx.text(0, -0.52, " ▸ Axiom only", ha="left", va="center", fontsize=5.9, color=S.TEXT_2)
    S.split_badge(bx, C.SPLIT[SPLIT], x=1.0, y=1.01)
    handles = [Line2D([], [], marker="o", color=S.GREY_1, mec=S.SURFACE, ls="none", ms=5,
                      label=f"all items (n = {f['n']})"),
               Line2D([], [], marker="o", mfc=S.SURFACE, mec=S.GREY_1, ls="none", ms=4.5,
                      label=f"slice {SLICE} (n = {f['n_slice']})"),
               Line2D([], [], color=S.WHISKER, lw=0.8, label="95 % CI"),
               Patch(fc=S.AXIOM, ec="none", label="Axiom only correct"),
               Patch(fc=S.GREY_2, ec="none", label="ablation only correct")]
    S.legend_row(fig, handles)
    fd.notes.append("Differences are ablation minus Axiom on shared held-out items; slice = items tagged "
                    f"'{SLICE}' (preregistered H3 slice).")
    return fig


DOC = {
    "question": "Which of Axiom's decision mechanisms matter on C5: value-of-information questions, option "
                "reservations, or the two-step lookahead?",
    "metrics": "Per item, regret(ablation) − regret(Axiom) in modeled $ (`metrics.regret_usd`, each item's mean over "
               "200 common-random-number worlds), averaged over shared items; and fully correct "
               "(`verdict == pass`: regret ≤ $1, no illegal action, no policy error) as a paired binary outcome.",
    "n": "Held-out n = {n} items per comparison; preregistered slice 'reservation-available' n = {n_slice}.",
    "method": "Paired cluster bootstrap 95 % CI by source_instance (B = 10,000, seed 20261208) on per-item regret "
              "differences; exact two-sided McNemar on fully correct (b = Axiom only correct, c = ablation only "
              "correct). These are the preregistered H2/H3 comparisons (PREREGISTRATION v2.4); no other test.",
    "interpretation": "Removing value of information costs {voi_diff} per item (CI {voi_excl}; slice {voi_slice}); "
                      "McNemar {voi_mc}. Removing option reservations costs {res_diff} (CI {res_excl}; slice "
                      "{res_slice}); McNemar {res_mc}, so H3 is supported on this synthetic track. Removing the "
                      "two-step lookahead costs {one_diff} (CI {one_excl}); McNemar {one_mc}: a small effect, "
                      "suggestive only without a multiplicity correction.",
    "limitations": "Synthetic worlds and modeled $. No correction for multiplicity across the preregistered tests "
                   "(SCI-13). The policy receives benchmark-computed posterior marginals (SCI-16). The comparisons are "
                   "ablations of the same production rule, not independent systems.",
}
