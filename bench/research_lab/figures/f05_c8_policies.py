"""F05: C8 verification-policy comparison (held-out): modeled $ regret, accuracy, floor violations, Pareto view."""
from __future__ import annotations

from matplotlib.lines import Line2D

from bench.research_lab import common as C
from bench.research_lab import style as S

FIG_ID = "F05"
SLUG = "c8_policies"
TITLE = "C8 verification policies: modeled $ regret, accuracy and floor compliance (held-out)"

SUITE = "cib-c8"
SPLIT = "heldout"
# fixed display order; comparators keep their marker index across panels
ORDER = ["criticalpath-v5-floorfix", "criticalpath-v5", "ablation-exact-per-fact", "ablation-allocate-only",
         "baseline-random-k", "baseline-most-uncertain-first", "baseline-verify-all", "baseline-verify-nothing",
         "reference-policy"]
SHORT = {"criticalpath-v5-floorfix": "Axiom + floor fix (row b)", "criticalpath-v5": "Axiom, original (row a)"}


def esc(text: str) -> str:
    """Escape $ so matplotlib does not read modeled-dollar text as mathtext."""
    return text  # style.apply sets text.parse_math = False, so "$" is literal


def _label(m: str) -> str:
    return SHORT.get(m, C.label(m))


def _kind(m: str) -> str:
    return "axiom" if m in C.AXIOM_IDS else ("oracle" if m in C.ORACLE_IDS else "comp")


def _marker(m: str, comp_index: dict) -> tuple[str, str, str]:
    """(marker, face, edge) for one system, consistent across panels."""
    if m == "criticalpath-v5-floorfix":
        return "o", S.AXIOM, S.SURFACE
    if m == "criticalpath-v5":
        return "D", S.SURFACE, S.AXIOM          # open amber diamond: the superseded composition
    if m in C.ORACLE_IDS:
        return "o", "none", S.ORACLE_EDGE
    i = comp_index[m]
    c = S.GREYS[i % len(S.GREYS)]
    return S.MARKERS[(i + 1) % len(S.MARKERS)], c, S.SURFACE


def _draw(ax, x, y, m, comp_index, lo=None, hi=None, orient="h", ms=4.8):
    if lo is not None and hi is not None:
        if orient == "h":
            ax.plot([lo, hi], [y, y], color=S.WHISKER, lw=0.8, zorder=2, solid_capstyle="butt")
        else:
            ax.plot([x, x], [lo, hi], color=S.WHISKER, lw=0.8, zorder=2, solid_capstyle="butt")
    mk, face, edge = _marker(m, comp_index)
    if m in C.ORACLE_IDS:
        ax.scatter([x], [y], s=(ms * 1.15) ** 2, marker="o", facecolors="none", edgecolors=S.ORACLE_EDGE,
                   linewidths=0.9, linestyles=(0, (1.6, 1.1)), zorder=4)
        return
    mew = 1.0 if face == S.SURFACE else 0.7
    ax.plot([x], [y], marker=mk, ms=ms, mfc=face, mec=edge, mew=mew, ls="none",
            zorder=6 if m in C.AXIOM_IDS else 4)


def collect(fd: C.FigureData) -> dict:
    out = {}
    for row in C.cib_rows(fd, SUITE, SPLIT):
        m = row["model_id"]
        if row["status"] != "scored":
            fd.add_not_run("all", C.label(m), row["status"], row["n_items"], C.SPLIT[SPLIT], row["runs"])
            continue
        recs = C.cib_records(fd, SUITE, SPLIT, m)
        runs = row["runs"]
        k = sum(r["verdict"] == "pass" for r in recs)
        n = len(recs)
        lo, hi = C.wilson(k, n)
        reg = [(r["metrics"]["regret_usd"], C.cluster_of(r)) for r in recs
               if isinstance((r.get("metrics") or {}).get("regret_usd"), (int, float))]
        rb = C.cluster_bootstrap([v for v, _ in reg], [c for _, c in reg])
        mv = [(r["metrics"]["mandatory_violation"]) for r in recs
              if isinstance((r.get("metrics") or {}).get("mandatory_violation"), (int, float))]
        mvk = int(sum(1 for v in mv if v > 0))
        mlo, mhi = C.wilson(mvk, len(mv))
        refused = n - len(reg)
        out[m] = dict(k=k, n=n, lo=lo, hi=hi, reg=rb, mvk=mvk, mvn=len(mv), mlo=mlo, mhi=mhi, runs=runs,
                      refused=refused)
        sp = C.SPLIT[SPLIT]
        fd.add("A regret", _label(m), m, "mean_regret_usd", rb["mean"], ci_lo=rb["lo"], ci_hi=rb["hi"], n=rb["n"],
               unit="modeled $ per item", split=sp, ci_method=C.CI_BOOT, source_ids=runs)
        fd.add("B accuracy", _label(m), m, "fully_correct_share", k / n, ci_lo=lo, ci_hi=hi, n=n,
               unit="share of items", split=sp, ci_method=C.CI_WILSON, source_ids=runs)
        fd.add("C floor violations", _label(m), m, "mandatory_violation_share", mvk / len(mv), ci_lo=mlo,
               ci_hi=mhi, n=len(mv), unit="share of items", split=sp, ci_method=C.CI_WILSON, source_ids=runs)
        fd.add("D pareto", _label(m), m, "pareto_x_mean_regret_usd", rb["mean"], ci_lo=rb["lo"], ci_hi=rb["hi"],
               n=rb["n"], unit="modeled $ per item", split=sp, ci_method=C.CI_BOOT, source_ids=runs)
        fd.add("D pareto", _label(m), m, "pareto_y_fully_correct_share", k / n, ci_lo=lo, ci_hi=hi, n=n,
               unit="share of items", split=sp, ci_method=C.CI_WILSON, source_ids=runs)
    return out


def build(fd: C.FigureData):
    d = collect(fd)
    models = [m for m in ORDER if m in d] + sorted(m for m in d if m not in ORDER)
    comp_index = {}
    for m in models:
        if _kind(m) == "comp":
            comp_index[m] = len(comp_index)
    fx, ax_ = d["criticalpath-v5-floorfix"], d["criticalpath-v5"]
    base = {m: v for m, v in d.items() if m.startswith("baseline")}
    bmin = min(v["reg"]["mean"] for v in base.values())
    bmax = max(v["reg"]["mean"] for v in base.values())
    fd.facts.update(
        fix_acc=f"{fx['k']}/{fx['n']} ({100 * fx['k'] / fx['n']:.0f} %)",
        a_acc=f"{ax_['k']}/{ax_['n']} ({100 * ax_['k'] / ax_['n']:.1f} %)",
        fix_reg=f"${fx['reg']['mean']:.2f} [{fx['reg']['lo']:.2f}, {fx['reg']['hi']:.2f}]",
        a_reg=f"${ax_['reg']['mean']:.2f} [{ax_['reg']['lo']:.2f}, {ax_['reg']['hi']:.2f}]",
        a_mv=f"{ax_['mvk']}/{ax_['mvn']}", fix_mv=f"{fx['mvk']}/{fx['mvn']}",
        base_range=f"${bmin:.0f}–${bmax:.0f}",
        vn_acc=f"{d['baseline-verify-nothing']['k']}/{d['baseline-verify-nothing']['n']}",
        vn_reg=f"${d['baseline-verify-nothing']['reg']['mean']:.2f}",
        epf_refused=str(d["ablation-exact-per-fact"]["refused"]),
        epf_reg=f"${d['ablation-exact-per-fact']['reg']['mean']:.2f}",
        ao_reg=f"${d['ablation-allocate-only']['reg']['mean']:.2f}",
        ao_mv=f"{d['ablation-allocate-only']['mvk']}/{d['ablation-allocate-only']['mvn']}",
        n=str(fx["n"]),
    )
    title = (f"With the floor fix Axiom skips no mandatory check and loses ${fx['reg']['mean']:.0f} per item "
             f"(baselines {fd.facts['base_range']}), yet is fully correct on only "
             f"{100 * fx['k'] / fx['n']:.0f} % of items")
    sub = (f"CIB C8, decision-critical verification under a budget; held-out, n = {fx['n']} items. Regret = expected "
           "loss of the selection (floor enforced at execution) minus the gold's, in modeled $ (synthetic worlds); "
           "mean with cluster-bootstrap 95 % CI. Fully correct = within budget, floor met, stated regret ≤ $1 "
           "(Wilson 95 %). Whiskers = 95 % CI. Floor violation = a mandatory fact left without a human-level check. Deterministic engine "
           "rows on the structured instance, $0. Source: results/runs/<run>/records.jsonl for the run ids in "
           "results/runs/_report_floorfix/summary.json.")
    foot = (f"Ablation: exact per-fact refused {fd.facts['epf_refused']} items (more than 16 fact-method pairs); they "
            "count as failures for accuracy and have no regret, so its regret n is smaller. Direct models: n/a (no "
            "C8 protocol), not run. Dev split (n = 30) not plotted; the floor fix was written from dev findings "
            "before any C8 held-out run (Amendment 6).")
    height = 6.3
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, height, esc(title), esc(sub), esc(foot))
    nrow = len(models)
    split_y = top - (top - bottom) * 0.47
    gs = fig.add_gridspec(1, 3, left=0.215, right=0.985, top=top, bottom=split_y + 0.035, wspace=0.12)
    axes = [fig.add_subplot(gs[0, i]) for i in range(3)]
    specs = [("mean regret (modeled $ per item)", "reg"), ("fully correct (share)", "acc"),
             ("floor violated (share)", "mv")]
    for j, (ax, (xl, key)) in enumerate(zip(axes, specs)):
        S.grid_x(ax)
        for yi, m in enumerate(models):
            v = d[m]
            if key == "reg":
                _draw(ax, v["reg"]["mean"], yi, m, comp_index, v["reg"]["lo"], v["reg"]["hi"])
                note = f"n={v['reg']['n']}" if v["refused"] else ""
                if note:
                    ax.text(v["reg"]["hi"] + 8, yi, note + f" ({v['refused']} refused)", va="center",
                            fontsize=5.6, color=S.TEXT_2)
            elif key == "acc":
                _draw(ax, v["k"] / v["n"], yi, m, comp_index, v["lo"], v["hi"])
            else:
                _draw(ax, v["mvk"] / v["mvn"], yi, m, comp_index, v["mlo"], v["mhi"])
        ax.set_ylim(nrow - 0.4, -0.6)
        ax.set_yticks(range(nrow))
        ax.tick_params(axis="y", length=0)
        if j == 0:
            ax.set_yticklabels([_label(m) for m in models], fontsize=6.4)
            for t, m in zip(ax.get_yticklabels(), models):
                if m in C.AXIOM_IDS:
                    t.set_color(S.TEXT)
                    t.set_fontweight("bold")
            ax.set_xlim(-12, max(v["reg"]["hi"] for v in d.values()) * 1.08)
        else:
            ax.set_yticklabels([])
            ax.set_xlim(-0.03, 1.03)
            ax.set_xticks([0, 0.25, 0.5, 0.75, 1])
            ax.set_xticklabels(["0", "25", "50", "75", "100%"])
        ax.set_xlabel(xl, fontsize=6.8)
        ax.set_title("ABC"[j], loc="left", fontsize=8, pad=3)
    axes[0].text(1.0, 1.02, "held-out", transform=axes[2].transAxes, ha="right", va="bottom", fontsize=6.3,
                 color=S.TEXT_2, bbox=dict(boxstyle="round,pad=0.25", fc="#f5f5f4", ec="none"))

    # D: Pareto view
    axd = fig.add_axes([0.215, bottom + 0.045, 0.50, split_y - bottom - 0.10])
    S.grid_x(axd)
    S.grid_y(axd)
    for m in models:
        v = d[m]
        axd.plot([v["reg"]["lo"], v["reg"]["hi"]], [v["k"] / v["n"]] * 2, color=S.WHISKER, lw=0.7, zorder=2,
                 alpha=0.8)
        axd.plot([v["reg"]["mean"]] * 2, [v["lo"], v["hi"]], color=S.WHISKER, lw=0.7, zorder=2, alpha=0.8)
        _draw(axd, v["reg"]["mean"], v["k"] / v["n"], m, comp_index, ms=5.4)
    for m, dx, dy, ha in (("criticalpath-v5-floorfix", 0, 0.13, "center"), ("criticalpath-v5", 30, 0.22, "left"),
                          ("reference-policy", 12, 0.0, "left")):
        v = d[m]
        lead = dict(arrowstyle="-", color=S.GREY_3, lw=0.5, shrinkA=1, shrinkB=3) if m == "criticalpath-v5" else None
        axd.annotate(_label(m), (v["reg"]["mean"], v["k"] / v["n"]),
                     xytext=(v["reg"]["mean"] + dx, v["k"] / v["n"] + dy), fontsize=6.2, color=S.TEXT, ha=ha,
                     va="center", arrowprops=lead)
    axd.set_xlim(-15, max(v["reg"]["hi"] for v in d.values()) * 1.05)
    axd.set_ylim(-0.03, 1.05)
    axd.set_yticks([0, 0.25, 0.5, 0.75, 1])
    axd.set_yticklabels(["0", "25", "50", "75", "100%"])
    axd.set_xlabel("mean regret (modeled $ per item, cluster-bootstrap 95 % CI) — lower is better", fontsize=6.8)
    axd.set_ylabel("fully correct (Wilson 95 % CI)", fontsize=6.8)
    axd.set_title("D  accuracy vs modeled regret (better = top left)", loc="left", fontsize=8, pad=3)
    # legend for comparators (marker = system)
    handles = []
    for m in models:
        mk, face, edge = _marker(m, comp_index)
        if m in C.ORACLE_IDS:
            handles.append(Line2D([], [], marker="o", mfc="none", mec=S.ORACLE_EDGE, ls="none", ms=5,
                                  label=_label(m) + " (gold)"))
        else:
            handles.append(Line2D([], [], marker=mk, mfc=face, mec=edge if face != S.SURFACE else edge,
                                  mew=1.0 if face == S.SURFACE else 0.6, ls="none", ms=5, label=_label(m)))
    handles.append(Line2D([], [], color=S.WHISKER, lw=0.8, label="95 % CI"))
    fig.legend(handles=handles, loc="center left", bbox_to_anchor=(0.745, bottom + (split_y - bottom) / 2),
               fontsize=6.2, frameon=False, labelspacing=0.55, handletextpad=0.4)
    fd.notes.append("Regret mean excludes items with no regret_usd (ablation-exact-per-fact refusals); accuracy and "
                    "floor-violation shares keep every item with the metric present.")
    fd.notes.append("Dev split not plotted; direct-model row is n/a (metric=not_run).")
    return fig


DOC = {
    "question": "Under a fixed verification budget, does Axiom's decision-aware allocation (with and without the "
                "mandatory-verification floor fix) pick checks that lose less modeled money than heuristic policies, "
                "and how often is its selection fully correct?",
    "metrics": "regret_usd = E_true[loss(selection with floor enforced at execution)] − E_true[loss(gold)], modeled $ "
               "per item (synthetic worlds). Fully correct = within budget, floor met, stated regret ≤ $1 (share of "
               "items). Floor violated = metrics.mandatory_violation > 0 (share of items). PREREGISTRATION "
               "Amendment 3, A3.4.",
    "n": "Held-out, n = {n} items per policy (same items for every row); ablation-exact-per-fact has "
         "{epf_refused} refusals with no regret.",
    "method": "Mean regret with the cluster bootstrap (clusters = source_instance = item); Wilson 95 % for the two "
              "shares. Descriptive only: the pre-registered paired H4 test is not re-run here (F06 covers the paired "
              "floor-fix comparison).",
    "interpretation": "Axiom + floor fix: fully correct {fix_acc}, mean regret {fix_reg}, floor violations "
                      "{fix_mv}. The original composition (row a): fully correct {a_acc}, regret {a_reg}, floor "
                      "violations {a_mv} — it mostly fails on compliance, not on money. Baselines lose "
                      "{base_range} per item on average; verify-nothing is fully correct on {vn_acc} items but "
                      "loses {vn_reg}. The floor costs money: allocate-only (no floor) has regret {ao_reg} with "
                      "floor violations {ao_mv}, and exact per-fact search {epf_reg}.",
    "limitations": "Accuracy after the floor fix is still only {fix_acc}: per-fact valuation misses joint-information "
                   "interactions that the gold enumerates. Synthetic data; the gold and the policies share the "
                   "stated model (misspecified items excepted). The floor fix was made from dev findings after row "
                   "(a)'s held-out result existed in the repository (Amendment 6). No direct-model row (n/a).",
}
