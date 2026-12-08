"""F10: SCHEDBench gap distributions (ECDF), per-item runtime and quality vs latency on the 80 diagnostic items."""
from __future__ import annotations

import numpy as np
from matplotlib.lines import Line2D

from bench.research_lab import common as C
from bench.research_lab import style as S
from bench.research_lab.figures import _sched as K

FIG_ID = "F10"
SLUG = "sched_distributions"
TITLE = "SCHEDBench gap and runtime distributions per system, 80 diagnostic items"

# fixed per-system encoding (never by rank)
SYS = [
    ("e2e", "Axiom (CP-SAT, 5 s)", dict(color=S.AXIOM, ls="-", marker="o")),
    ("legacy", "Legacy engine", dict(color=S.GREY_1, ls=(0, (4, 2)), marker="s")),
    ("agy-gemini-4-neon-medium", "Gemini 4 Neon medium (AGY)", dict(color=S.GREY_2, ls="-", marker="D")),
    ("cc-claude-opus-5-5-medium", "Opus 5.5 medium (Claude Code)", dict(color=S.GREY_1, ls=(0, (1, 1.4)),
                                                                        marker="^")),
    ("agy-claude-opus-5-5-medium", "Opus 5.5 medium (AGY)", dict(color=S.GREY_2, ls=(0, (5, 1.5, 1, 1.5)),
                                                                 marker="v")),
    ("codex-gpt-6.2-sol-medium", "GPT-6.2-Sol medium (Codex)", dict(color=S.GREY_3, ls=(0, (2, 2)), marker="P")),
]
TICKLAB = {"e2e": "Axiom (5 s)", "legacy": "Legacy engine", "agy-gemini-4-neon-medium": "Gemini Neon (AGY)",
            "cc-claude-opus-5-5-medium": "Opus (Claude Code)", "agy-claude-opus-5-5-medium": "Opus (AGY)",
            "codex-gpt-6.2-sol-medium": "GPT-Sol (Codex)"}
LINTHRESH = 1.0  # symlog linear range in % (gap can be 0 or negative on lossy RCPSP-SM texts)


def _per_system(data: dict) -> dict:
    """key -> {item: (gap or None, latency_s or None, status)}"""
    out = {}
    for key in ("e2e", "legacy"):
        out[key] = {i: (r["gap"] if r.get("feasible") else None, r.get("wall_s"), "ok")
                    for i, r in data[key].items()}
    for tag in K.TAGS:
        recs = data["models"][tag]
        out[tag] = {i: (K.model_gap(r), r.get("latency_s") if r["status"] not in ("quota_exhausted",) else None,
                        r["status"]) for i, r in recs.items()}
    return out


def _src(key: str) -> str:
    return {"e2e": K.DIAG_E2E, "legacy": K.DIAG_LEG}.get(key) or K.tag_source(key)


def _split(key: str) -> str:
    return C.SPLIT["diagnostic"] if key in ("e2e", "legacy") else C.SPLIT["heldout"]


def build(fd: C.FigureData):
    data = K.diagnostic(fd)
    fam = data["family"]
    per = _per_system(data)
    facts = {}
    height = 7.6
    title_bits = []
    for f in K.FAMILIES:
        ge = [100 * per["e2e"][i][0] for i in fam if fam[i] == f and per["e2e"][i][0] is not None]
        title_bits.append(f"{f} {np.median(ge):.1f} %")
    lat_e2e = np.median([per["e2e"][i][1] for i in fam])
    model_meds = []
    for tag in K.TAGS:
        lat = [per[tag][i][1] for i in per[tag] if per[tag][i][1] is not None
               and per[tag][i][2] not in ("quota_exhausted",)]
        if lat:
            model_meds.append(float(np.median(lat)))
    jg = {}
    for key, _, _ in SYS:
        g = [100 * per[key][i][0] for i in fam if fam[i] == "JSPLib" and i in per[key] and per[key][i][0] is not None]
        if len(g) >= 5:
            jg[key] = float(np.median(g))
    best_model = min((k for k in jg if k not in ("e2e", "legacy")), key=lambda k: jg[k])
    title = (f"Axiom answers in a median {lat_e2e:.1f} s per item, the model rows in {min(model_meds) / 60:.0f}-"
             f"{max(model_meds) / 60:.0f} min; on JSPLib its median feasible gap is {jg['e2e']:.1f} % vs "
             f"{jg[best_model]:.1f} % for the best model row")
    fd.facts["best_model_jsp"] = f"{TICKLAB[best_model]} {jg[best_model]:.1f} %"
    fd.facts["lat_all_e2e"] = f"{lat_e2e:.1f} s"
    sub = ("80 old P2 items = SCHEDBench v2 diagnostic split (engine rows: items exposed during development; model "
           "rows: vendor-CLI agent harnesses, medium effort, the P2 held-out sample for them). Gap = (makespan − BKS)"
           "/BKS on feasible outputs only, symmetric-log axis (linear within ±1 %). Runtime = engine wall clock "
           "(wall_s) or CLI wrapper latency (latency_s) of items that returned. Raw per-item values, no smoothing.")
    foot = ("The Claude Code row has no per-item latency in its records (latency_s is null; the run ledger holds only "
            "aggregates), so it appears in the gap panels but not in the runtime or scatter panels. Timed-out and "
            "classifier-stopped items have no latency and no gap and are not plotted (counts in the CSV / F08). "
            "Negative gaps are RCPSP-SM text-rendering artifacts (F08).")
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, height, title, sub, foot, legend_row=True)
    gs = fig.add_gridspec(3, 2, left=0.15, right=0.985, top=top - 0.2 / height, bottom=bottom + 0.25 / height, hspace=0.62,
                          wspace=0.12, height_ratios=[1.0, 0.95, 1.1])
    axes = {}
    for j, f in enumerate(K.FAMILIES):
        items = sorted(i for i in fam if fam[i] == f)
        # ---- A: ECDF of gap
        ax = fig.add_subplot(gs[0, j])
        S.grid_x(ax)
        for key, lab, st in SYS:
            g = sorted(100 * per[key][i][0] for i in items if i in per[key] and per[key][i][0] is not None)
            for i in items:
                if i in per[key] and per[key][i][0] is not None:
                    fd.add(f"A gap ECDF {f}", lab, i, "gap", per[key][i][0], n=1, unit="fraction of BKS",
                           split=_split(key), source_ids=[_src(key)])
            fd.add(f"A gap ECDF {f}", lab, "feasible", "n_feasible_outputs", len(g), n=len(items), unit="items",
                   split=_split(key), source_ids=[_src(key)])
            facts[(key, f)] = len(g)
            if not g:
                continue
            y = np.arange(1, len(g) + 1) / len(g)
            ax.step(np.r_[g[0], g], np.r_[0, y], where="post", color=st["color"], ls=st["ls"],
                    lw=1.6 if key == "e2e" else 1.1, zorder=3 if key == "e2e" else 2)
            ax.plot([g[-1]], [1.0], marker=st["marker"], ms=3.6, color=st["color"], mec=S.SURFACE, mew=0.5,
                    ls="none", zorder=4)
        ax.axvline(100 * C.GAP_THRESHOLD, color=S.WHISKER, lw=0.6, ls=(0, (3, 2)))
        ax.set_xscale("symlog", linthresh=LINTHRESH)
        ax.set_xlim(-15, 400)
        ax.set_xticks([-10, -1, 0, 1, 5, 20, 100, 300])
        ax.set_xticklabels(["−10", "−1", "0", "1", "5", "20", "100", "300"])
        ax.set_ylim(0, 1.03)
        ax.set_xlabel("Gap to BKS on feasible outputs (%)")
        if j == 0:
            ax.set_ylabel("Share of feasible outputs ≤ x")
        else:
            ax.set_yticklabels([])
        ax.set_title(f"A  {f}: gap ECDF, feasible outputs", fontsize=7.6, pad=4)
        axes[("A", f)] = ax

        # ---- B: runtime strip
        axb = fig.add_subplot(gs[1, j])
        S.grid_x(axb)
        rows = [k for k, _, _ in SYS]
        for r, (key, lab, st) in enumerate(SYS):
            lat = [(i, per[key][i][1]) for i in items if i in per[key] and per[key][i][1] is not None
                   and per[key][i][2] not in ("quota_exhausted",)]
            for i, v in lat:
                fd.add(f"B runtime {f}", lab, i, "runtime_s", v, n=1, unit="s", split=_split(key),
                       source_ids=[_src(key)])
            if not lat:
                axb.text(1.0, r, "no per-item latency recorded" if key.startswith("cc-") else "no returned items",
                         fontsize=5.8, style="italic", color=S.TEXT_2, va="center")
                continue
            v = np.array([x for _, x in lat])
            jitter = (np.arange(len(v)) % 5 - 2) * 0.07
            axb.scatter(v, r + jitter, s=9, marker=st["marker"], facecolor=st["color"], edgecolor=S.SURFACE,
                        linewidths=0.3, zorder=3)
            med = float(np.median(v))
            axb.plot([med, med], [r - 0.32, r + 0.32], color=S.WHISKER, lw=1.0, zorder=4)
            fd.add(f"B runtime {f}", lab, "median", "median_runtime_s", med, n=len(v), unit="s", split=_split(key),
                   source_ids=[_src(key)])
            facts[("lat", key, f)] = (med, len(v))
        axb.set_xscale("log")
        axb.set_xlim(0.01, 2000)
        axb.set_ylim(len(rows) - 0.4, -0.6)
        axb.set_yticks(range(len(rows)))
        if j == 0:
            axb.set_yticklabels([TICKLAB[k] for k, _, _ in SYS], fontsize=6.2)
            axb.get_yticklabels()[0].set_fontweight("bold")
        else:
            axb.set_yticklabels([])
        axb.tick_params(axis="y", length=0)
        axb.set_xlabel("Runtime per item (s, log); | = median")
        axb.set_title(f"B  {f}: runtime per item", fontsize=7.6, pad=4)

        # ---- C: quality vs latency
        axc = fig.add_subplot(gs[2, j])
        S.grid_x(axc)
        S.grid_y(axc)
        for key, lab, st in SYS:
            pts = [(per[key][i][1], 100 * per[key][i][0]) for i in items if i in per[key]
                   and per[key][i][0] is not None and per[key][i][1] is not None]
            if not pts:
                continue
            x, y = zip(*pts)
            axc.scatter(x, y, s=12 if key == "e2e" else 10, marker=st["marker"], facecolor=st["color"],
                        edgecolor=S.SURFACE, linewidths=0.3, zorder=3 if key == "e2e" else 2, alpha=0.95)
        axc.axhline(100 * C.GAP_THRESHOLD, color=S.WHISKER, lw=0.6, ls=(0, (3, 2)))
        axc.set_xscale("log")
        axc.set_yscale("symlog", linthresh=LINTHRESH)
        axc.set_xlim(0.01, 2000)
        axc.set_ylim(-15, 400)
        axc.set_yticks([-10, 0, 5, 20, 100, 300])
        axc.set_yticklabels(["−10", "0", "5", "20", "100", "300"])
        axc.set_xlabel("Runtime per item (s, log)")
        if j == 0:
            axc.set_ylabel("Gap to BKS (%)")
        else:
            axc.set_yticklabels([])
        axc.set_title(f"C  {f}: gap vs runtime per item", fontsize=7.6, pad=4)
    handles = [Line2D([], [], color=st["color"], ls=st["ls"], marker=st["marker"], ms=3.6, mec=S.SURFACE,
                      lw=1.6 if k == "e2e" else 1.1, label=lab) for k, lab, st in SYS]
    S.legend_row(fig, handles, ncol=3)
    # facts
    def med(key, f):
        v = facts.get(("lat", key, f))
        return f"{v[0]:.1f} s (n={v[1]})" if v else "n/a"

    fd.facts.update(
        med_gap=", ".join(title_bits),
        lat_e2e=f"JSPLib {med('e2e', 'JSPLib')}, RCPSP-SM {med('e2e', 'RCPSP-SM')}",
        lat_leg=f"JSPLib {med('legacy', 'JSPLib')}, RCPSP-SM {med('legacy', 'RCPSP-SM')}",
        lat_gem=f"JSPLib {med('agy-gemini-4-neon-medium', 'JSPLib')}, RCPSP-SM "
                f"{med('agy-gemini-4-neon-medium', 'RCPSP-SM')}",
        lat_agy=f"JSPLib {med('agy-claude-opus-5-5-medium', 'JSPLib')}, RCPSP-SM "
                f"{med('agy-claude-opus-5-5-medium', 'RCPSP-SM')}",
        nfeas="; ".join(f"{lab}: JSPLib {facts[(k, 'JSPLib')]}, RCPSP-SM {facts[(k, 'RCPSP-SM')]}"
                        for k, lab, _ in SYS),
    )
    return fig


DOC = {
    "question": "Beyond the 5 % pass mark, how far from the best-known solution are the schedules each system "
                "returns, and how long does each system take per item?",
    "metrics": "Gap = (makespan − BKS)/BKS on feasible outputs only (fraction; plotted in %, symmetric-log axis with "
               "a linear range of ±1 %). Runtime: engine `wall_s` (includes parsing and the 5 s solver budget) or "
               "the CLI wrapper's `latency_s` for model rows, in seconds. Unit per CSV row.",
    "n": "Feasible outputs per system and family: {nfeas}. Runtime n per system as in the CSV (`median_runtime_s` "
         "rows carry n).",
    "method": "Raw per-item ECDFs and strip plots; medians are plain sample medians. No interval and no test "
              "(engine rows are diagnostic and the rows differ in protocol).",
    "interpretation": "Axiom's median gap on its feasible outputs is {med_gap}. Median runtime: Axiom {lat_e2e}; "
                      "legacy {lat_leg}; Gemini 4 Neon medium {lat_gem}; Opus 5.5 medium via Antigravity {lat_agy}. "
                      "The ECDFs show where the 5 % pass mark cuts each distribution: the model rows' feasible "
                      "answers have long right tails.",
    "limitations": "Diagnostic items for the engine (exposed during development). The ECDF of a row covers only its "
                   "feasible outputs, so rows with many invalid or missing answers (F08) look better here than "
                   "their pass rate. The Claude Code row has no per-item latency (records' latency_s is null; the "
                   "ledger holds only aggregates, which are not turned into item values). Timed-out items have no "
                   "latency and are not plotted. Engine wall clock is on one 16-core machine with 8 workers; model "
                   "latency includes vendor queueing.",
}
