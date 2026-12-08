"""F15: Where C5 regret comes from. Mean regret (modeled $) of Axiom, the greedy one-step baseline and the no-VOI
ablation by preregistered case-mix tag and by instance complexity, cluster-bootstrap 95 % CI."""
from __future__ import annotations

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

from bench.research_lab import common as C
from bench.research_lab import style as S

FIG_ID = "F15"
SLUG = "c5_slices"
TITLE = "C5 regret by case-mix slice and instance complexity (modeled $)"
SUITE = "cib-c5"
SPLIT = "heldout"
SYSTEMS = [("criticalpath-v5", "axiom", 0), ("baseline-greedy-one-step", "comp", 1), ("ablation-no-voi", "comp", 2)]
TAGS = ["misspecified-prior", "reservation-available", "greedy-info-acquisition-suboptimal",
        "unresolvable-uncertainty", "shifted-correlation"]
COMPLEXITY = [("n_questions", "questions"), ("n_levers", "levers"), ("n_epochs", "decision epochs")]
OFFS = [-0.22, 0.0, 0.22]


def _usd(x: float) -> str:
    return f"−${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"


def build(fd: C.FigureData):
    plt.rcParams["text.parse_math"] = False
    recs, runs = {}, {}
    for m, _, _ in SYSTEMS:
        recs[m] = C.cib_records(fd, SUITE, SPLIT, m)
        runs[m] = C.cib_row(fd, SUITE, SPLIT, m)["runs"]
    ax_items = {r["item_id"]: r for r in recs["criticalpath-v5"]}

    # Slices are defined on the Axiom records' tags / complexity (identical across systems: same items).
    def slice_rows(panel: str, groups: list[tuple[str, callable]]):
        out = []
        for name, pred in groups:
            ids = {i for i, r in ax_items.items() if pred(r)}
            row = {"name": name, "n": len(ids), "est": {}}
            for m, _, _ in SYSTEMS:
                rr = [r for r in recs[m] if r["item_id"] in ids]
                ci = C.cluster_bootstrap([float(r["metrics"]["regret_usd"]) for r in rr], [C.cluster_of(r) for r in rr])
                row["est"][m] = ci
                fd.add(panel, C.label(m), name, "mean_regret_usd", ci["mean"], ci_lo=ci["lo"], ci_hi=ci["hi"],
                       n=ci["n"], unit="modeled $ per item", split=C.SPLIT[SPLIT], ci_method=C.CI_BOOT,
                       source_ids=runs[m])
            out.append(row)
        return out

    tag_groups = [("all items", lambda r: True)] + [(t, (lambda t: lambda r: t in r["tags"])(t)) for t in TAGS]
    rows_a = slice_rows("A case-mix tag", tag_groups)
    cx_groups = []
    for key, name in COMPLEXITY:
        for v in sorted({r["complexity"][key] for r in ax_items.values()}):
            cx_groups.append((f"{v} {name}", (lambda key, v: lambda r: r["complexity"][key] == v)(key, v)))
    rows_b = slice_rows("B complexity", cx_groups)

    # facts
    ax_tag = max(rows_a[1:], key=lambda r: r["est"]["criticalpath-v5"]["mean"])
    gr_tag = max(rows_a[1:], key=lambda r: r["est"]["baseline-greedy-one-step"]["mean"])
    ax_all = rows_a[0]["est"]["criticalpath-v5"]
    worst_item = max(recs["criticalpath-v5"], key=lambda r: r["metrics"]["regret_usd"])
    in_tags = [t for t in TAGS if t in worst_item["tags"]]
    fd.facts.update(
        n=str(rows_a[0]["n"]), ax_tag=ax_tag["name"], ax_tag_n=str(ax_tag["n"]),
        ax_tag_mean=_usd(ax_tag["est"]["criticalpath-v5"]["mean"]),
        ax_tag_ci=f"[{_usd(ax_tag['est']['criticalpath-v5']['lo'])}, {_usd(ax_tag['est']['criticalpath-v5']['hi'])}]",
        gr_tag=gr_tag["name"], gr_tag_n=str(gr_tag["n"]),
        gr_tag_mean=_usd(gr_tag["est"]["baseline-greedy-one-step"]["mean"]),
        ax_gr_on_gr_tag=_usd(gr_tag["est"]["criticalpath-v5"]["mean"]),
        ax_all=_usd(ax_all["mean"]), worst_item=worst_item["item_id"], worst_tags=", ".join(in_tags) or "none",
        slice_ns="; ".join(f"{r['name']} {r['n']}" for r in rows_a[1:]),
        cx_ns="; ".join(f"{r['name']} {r['n']}" for r in rows_b))

    if ax_tag["name"] == gr_tag["name"]:
        title = (f"Axiom's highest C5 slice regret, {fd.facts['ax_tag_mean']} per item, is on '{ax_tag['name']}'"
                 + chr(10) + f"items (n = {ax_tag['n']}), where greedy one-step loses {fd.facts['gr_tag_mean']}: a slice "
                 f"defined by greedy's own losses")
    else:
        title = (f"Axiom's highest C5 slice regret, {fd.facts['ax_tag_mean']} per item, is on '{ax_tag['name']}'"
                 + chr(10) + f"(n = {ax_tag['n']}); greedy one-step loses most on '{gr_tag['name']}'")
    sub = (f"Mean per-item regret (modeled $; each item's mean over 200 common-random-number worlds) on held-out "
           f"subsets, n = {rows_a[0]['n']} items in all. (A) preregistered case-mix tags, computed from the hidden "
           f"answers and used only for slicing (an item can carry several). (B) instance size. Whiskers: cluster "
           f"bootstrap 95 % CI by source_instance (B = 10,000). Descriptive only: no test. Source: C5 held-out records "
           f"of the run ids in results/runs/_report_floorfix/summary.json.")
    foot = (f"The tag 'greedy-info-acquisition-suboptimal' is defined by the greedy baseline losing money against "
            f"expectimax, so that slice favours every other policy by construction. {worst_item['item_id']} (Axiom's "
            f"largest regret) carries the tags: {fd.facts['worst_tags']}; slice means that contain it are dominated by "
            f"it. Small slices (n < 30) have wide intervals.")
    n_rows = len(rows_a) + len(rows_b)
    H = 2.3 + 0.24 * max(len(rows_a), len(rows_b)) + 0.9
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, H, title, sub, foot, legend_row=True)
    gs = fig.add_gridspec(1, 2, left=0.245, right=0.975, top=top - 0.10 / H, bottom=bottom + 0.42 / H,
                          wspace=0.62)
    del n_rows
    for j, (rows, ttl) in enumerate(((rows_a, "A  By preregistered case-mix tag"),
                                     (rows_b, "B  By instance complexity"))):
        ax = fig.add_subplot(gs[0, j])
        S.grid_x(ax)
        ax.axvline(0, color=S.ORACLE_EDGE, lw=0.7, ls=(0, (2.5, 2)), zorder=1)
        for k, r in enumerate(rows):
            for (m, kind, idx), off in zip(SYSTEMS, OFFS):
                ci = r["est"][m]
                S.point(ax, ci["mean"], k + off, ci["lo"], ci["hi"], kind=kind, i=idx, ms=4.2)
        ax.set_yticks(range(len(rows)))
        ax.set_yticklabels([f"{r['name']}" + (chr(10) if j == 0 else " ") + f"(n = {r['n']})" for r in rows],
                           fontsize=6.3, linespacing=1.15)
        ax.tick_params(axis="y", length=0)
        ax.set_ylim(len(rows) - 0.5, -0.6)
        if j == 1:
            # separators between the complexity groups
            pos = 0
            for key, _ in COMPLEXITY[:-1]:
                pos += len({rr["complexity"][key] for rr in ax_items.values()})
                ax.axhline(pos - 0.5, color=S.GRID, lw=0.8)
        ax.xaxis.set_major_formatter(lambda x, _: _usd(x) if x else "$0")
        ax.set_xlabel("mean regret per item (modeled $)")
        ax.set_title(ttl, fontsize=7.8, pad=12)
        S.split_badge(ax, C.SPLIT[SPLIT], x=1.0, y=1.01)
    handles = [Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=5, label="Axiom"),
               Line2D([], [], marker=S.MARKERS[1], color=S.GREYS[1], mec=S.SURFACE, ls="none", ms=5,
                      label=C.label("baseline-greedy-one-step")),
               Line2D([], [], marker=S.MARKERS[2], color=S.GREYS[2], mec=S.SURFACE, ls="none", ms=5,
                      label=C.label("ablation-no-voi")),
               Line2D([], [], color=S.WHISKER, lw=0.8, label="cluster bootstrap 95 % CI")]
    S.legend_row(fig, handles)
    fd.notes.append("Slices use the case-mix tags and complexity fields of the Axiom records; all three systems are "
                    "scored on the same held-out items.")
    return fig


DOC = {
    "question": "On which kinds of C5 items does Axiom lose money, and does its advantage over the greedy baseline and "
                "the no-VOI ablation depend on the case mix or instance size?",
    "metrics": "Mean of per-item `metrics.regret_usd` (modeled $) within each slice. Slices: preregistered case-mix "
               "tags (computed from hidden answers, used only for slicing) and the `complexity` fields n_questions, "
               "n_levers, n_epochs.",
    "n": "Held-out n = {n} items in all; per tag: {slice_ns}; per complexity level: {cx_ns}.",
    "method": "Cluster bootstrap 95 % CI by source_instance (B = 10,000, seed 20261208) per system and slice. "
              "Descriptive: no hypothesis test (only the reservation-available slice is preregistered for a paired "
              "test, shown in F03).",
    "interpretation": "Axiom's highest slice mean is '{ax_tag}' ({ax_tag_mean} {ax_tag_ci}, n = {ax_tag_n}); its "
                      "largest single loss, {worst_item}, carries the tags {worst_tags}. Greedy one-step loses most on "
                      "'{gr_tag}' ({gr_tag_mean}, n = {gr_tag_n}; Axiom {ax_gr_on_gr_tag} there), which is the slice "
                      "defined by greedy's own losses. Over all items Axiom's mean is {ax_all}.",
    "limitations": "Slices overlap and are small; intervals are wide and no comparison between slices is tested. The "
                   "greedy-info-acquisition-suboptimal tag is defined by the greedy baseline's loss, so it favours "
                   "other policies by construction. Synthetic worlds, modeled $. SCI-16 (posterior marginals provided "
                   "by the benchmark) applies.",
}
