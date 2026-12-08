"""F08: SCHEDBench outcome stacks on the old 80 items (= v2 diagnostic split), engine rows and vendor-CLI model rows."""
from __future__ import annotations

from collections import Counter

from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from matplotlib.transforms import blended_transform_factory as blend

from bench.research_lab import common as C
from bench.research_lab import style as S
from bench.research_lab.figures import _sched as K

FIG_ID = "F08"
SLUG = "sched_outcomes"
TITLE = "SCHEDBench outcomes per system on the 80 diagnostic items, per family"

GAP = 0.22  # surface gap between segments, in items


def _rows(data: dict) -> list[tuple]:
    """(key, label, kind, outcome per item id, split label, source id)."""
    rows = []
    for sysname in ("e2e", "legacy"):
        recs = data[sysname]
        rows.append((sysname, K.ENGINE_LABEL[sysname], "axiom" if sysname == "e2e" else "engine",
                     {i: C.v2_outcome(r) for i, r in recs.items()}, C.SPLIT["diagnostic"],
                     K.DIAG_E2E if sysname == "e2e" else K.DIAG_LEG))
    for tag in K.TAGS:
        recs = data["models"][tag]
        rows.append((tag, K.SHORT[tag], "model", {i: C.p2_outcome(recs.get(i)) for i in data["family"]},
                     C.SPLIT["heldout"], K.tag_source(tag)))
    return rows


def _below_bks(data: dict) -> dict:
    out = {}
    for sysname in ("e2e", "legacy"):
        out[sysname] = sorted(i for i, r in data[sysname].items() if r.get("feasible") and r.get("below_bks"))
    for tag in K.TAGS:
        out[tag] = sorted(i for i, r in data["models"][tag].items()
                          if K.model_gap(r) is not None and K.model_gap(r) < 0)
    return out


def build(fd: C.FigureData):
    data = K.diagnostic(fd)
    rows = _rows(data)
    below = _below_bks(data)
    fam = data["family"]
    counts = {}
    for key, lab, kind, outc, split, src in rows:
        for f in K.FAMILIES:
            items = [i for i in fam if fam[i] == f]
            c = Counter(outc[i] for i in items)
            counts[(key, f)] = c
            for o in K.OUTCOMES:
                fd.add(f, lab, o, f"count_{o}", c.get(o, 0), n=len(items), unit="items", split=split,
                       source_ids=[src])
            nb = sum(1 for i in below[key] if fam[i] == f)
            fd.add(f, lab, "below_bks", "count_feasible_below_bks", nb, n=len(items), unit="items", split=split,
                   source_ids=[src])

    # facts
    def near(key, f):
        return counts[(key, f)].get("near_optimal", 0)

    nj = sum(1 for i in fam if fam[i] == "JSPLib")
    nr = sum(1 for i in fam if fam[i] == "RCPSP-SM")
    best = {f: max(K.TAGS, key=lambda t: near(t, f)) for f in K.FAMILIES}
    fd.facts.update(
        axiom_j=f"{near('e2e', 'JSPLib')}/{nj}", axiom_r=f"{near('e2e', 'RCPSP-SM')}/{nr}",
        legacy_j=f"{near('legacy', 'JSPLib')}/{nj}", legacy_r=f"{near('legacy', 'RCPSP-SM')}/{nr}",
        best_j=f"{K.SHORT[best['JSPLib']]} {near(best['JSPLib'], 'JSPLib')}/{nj}",
        best_r=f"{K.SHORT[best['RCPSP-SM']]} {near(best['RCPSP-SM'], 'RCPSP-SM')}/{nr}",
        n_items=str(len(fam)), n_j=str(nj), n_r=str(nr),
        coverage="; ".join(f"{K.SHORT[t]}: {a} records, {b} never sent" for t, (a, b) in data["coverage"].items()),
        below="; ".join(f"{(K.ENGINE_LABEL.get(k) or K.SHORT.get(k))}: {', '.join(v) if v else 'none'}"
                        for k, v in below.items()),
        not_att="; ".join(f"{K.SHORT[t]} {sum(counts[(t, f)].get('not_attempted', 0) for f in K.FAMILIES)}"
                          for t in K.TAGS),
        no_ans="; ".join(f"{K.SHORT[t]} {sum(counts[(t, f)].get('no_answer', 0) for f in K.FAMILIES)}"
                         for t in K.TAGS),
    )

    title = (f"Axiom is near-optimal on {near('e2e', 'JSPLib')}/{nj} JSPLib and {near('e2e', 'RCPSP-SM')}/{nr} "
             f"RCPSP-SM items it was developed on;"
             + chr(10) + f"the best model row reaches {near(best['JSPLib'], 'JSPLib')}/{nj} "
             f"and {near(best['RCPSP-SM'], 'RCPSP-SM')}/{nr}")
    sub = ("Outcome of every item for each system on the 80 old P2 items (40 JSPLib + 40 RCPSP-SM), which are the "
           "SCHEDBench v2 diagnostic split: visible during engine development, so the engine rows are diagnostic, "
           "not held-out. Near-optimal = feasible under our checker and gap to the best-known solution ≤ 5 %. "
           "Families are never pooled. Sources: results/schedbench_v2/diagnostic/*.jsonl, "
           "results/cli_runs/<tag>/p2/*.json.")
    ids = sorted({i for v in below.values() for i in v}, key=lambda x: int(x.split("-")[1]))
    short_below = (", ".join(f"{('Axiom' if k == 'e2e' else 'legacy') if k in K.ENGINE_LABEL else K.SHORT[k]} {len(v)}"
                             for k, v in below.items()) + " (items " + ", ".join(i.split("-")[1] for i in ids) + ")")
    foot = ("Model rows are vendor-CLI agent harnesses at medium effort (results/cli_runs/PLAN.md amendments 4-7), "
            "requested model ids, one attempt per item; quota stops and never-sent items are not attempted, not "
            "failures. RCPSP-SM 'feasible' means feasible for the text, which can omit precedence arcs; feasible "
            "makespans below the best-known solution (text-rendering artifacts, counted as near-optimal by the "
            "scorer): " + short_below + ".")
    height = 4.6
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, height, title, sub, foot, legend_row=True)
    gs = fig.add_gridspec(1, 2, left=0.255, right=0.985, top=top - 0.2 / height, bottom=bottom + 0.36 / height,
                          wspace=0.08)
    ypos = {}
    y = 0.0
    group_y = {}
    for idx, r in enumerate(rows):
        if idx == 0:
            group_y["engine"] = y
            y += 0.9
        if idx == 2:
            group_y["model"] = y + 0.25
            y += 1.15
        ypos[r[0]] = y
        y += 1.0
    ymax = y - 0.4
    for j, f in enumerate(K.FAMILIES):
        ax = fig.add_subplot(gs[j])
        n_f = sum(1 for i in fam if fam[i] == f)
        for key, lab, kind, outc, split, src in rows:
            left = 0.0
            yy = ypos[key]
            for o in K.OUTCOMES:
                w = counts[(key, f)].get(o, 0)
                if w == 0:
                    continue
                x0, ww = left + GAP / 2, w - GAP
                h = 0.62
                if o == "near_optimal":
                    fc = S.AXIOM if kind == "axiom" else S.OUTCOME[o]
                    ax.add_patch(Rectangle((x0, yy - h / 2), ww, h, fc=fc, ec="none", zorder=2))
                elif o in ("feasible_suboptimal", "invalid"):
                    ax.add_patch(Rectangle((x0, yy - h / 2), ww, h, fc=S.OUTCOME[o], ec="none", zorder=2))
                elif o == "no_answer":
                    ax.add_patch(Rectangle((x0, yy - h / 2), ww, h, fc=S.SURFACE, ec=S.WHISKER, lw=0.0,
                                           hatch="//////", zorder=2))
                else:
                    ax.add_patch(Rectangle((x0, yy - h / 2), ww, h, fc="none", ec=S.GREY_2, lw=0.6,
                                           ls=(0, (2, 1.5)), zorder=2))
                if w >= 3 and o != "not_attempted":
                    dark = o == "near_optimal"
                    ax.text(left + w / 2, yy, str(w), ha="center", va="center", fontsize=5.8,
                            color=S.SURFACE if dark else S.TEXT, zorder=3,
                            bbox=None if o != "no_answer" else dict(boxstyle="square,pad=0.2", fc=S.SURFACE,
                                                                   ec="none"))
                elif w >= 3:
                    ax.text(left + w / 2, yy, str(w), ha="center", va="center", fontsize=5.8, color=S.TEXT_2,
                            zorder=3)
                left += w
        ax.set_xlim(0, n_f)
        ax.set_ylim(ymax, -0.6)
        ax.set_xticks(range(0, n_f + 1, 10))
        ax.set_xlabel(f"{f} items (n={n_f})")
        S.grid_x(ax)
        ax.axhline((ypos["legacy"] + group_y["model"]) / 2 + 0.05, color=S.AXIS, lw=0.6, zorder=1)
        ax.spines["left"].set_visible(False)
        ax.tick_params(axis="y", length=0)
        ax.set_title(f, fontsize=8, pad=4)
        if j == 0:
            ax.set_yticks([ypos[r[0]] for r in rows])
            ax.set_yticklabels([r[1] for r in rows], fontsize=6.6)
            for t, r in zip(ax.get_yticklabels(), rows):
                if r[2] == "axiom":
                    t.set_fontweight("bold")
                    t.set_color(S.TEXT)
            fig.text(0.255, group_y["engine"], "Deterministic engine, text in, $0 · diagnostic (items exposed during "
                    "development)", transform=blend(fig.transFigure, ax.transData), ha="left", va="center",
                    fontsize=6.0, color=S.TEXT_2, style="italic", zorder=10)
            fig.text(0.255, group_y["model"], "End-to-end model rows, text in, vendor CLI · these items were the P2 "
                    "held-out sample for the models", transform=blend(fig.transFigure, ax.transData), ha="left",
                    va="center", fontsize=6.0, color=S.TEXT_2, style="italic", zorder=10)
        else:
            ax.set_yticks([])
    handles = [Patch(fc=S.AXIOM, ec="none", label="near-optimal, Axiom"),
               Patch(fc=S.OUTCOME["near_optimal"], ec="none", label="near-optimal (gap ≤ 5 %)"),
               Patch(fc=S.OUTCOME["feasible_suboptimal"], ec="none", label="feasible, gap > 5 %"),
               Patch(fc=S.OUTCOME["invalid"], ec="none", label="invalid answer"),
               Patch(fc=S.SURFACE, ec=S.WHISKER, lw=0.0, hatch="//////", label="no answer (timeout / stop)"),
               Patch(fc="none", ec=S.GREY_2, lw=0.6, ls=(0, (2, 1.5)), label="not attempted (quota)")]
    S.legend_row(fig, handles, ncol=3)
    fd.notes.append("Item universe = the 80 records of results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl; every "
                    "results/cli_runs/<tag>/p2 record maps into it (checked in code). Coverage: "
                    + fd.facts["coverage"] + ".")
    fd.notes.append("Outcome classes: common.v2_outcome (engine) and common.p2_outcome (model rows).")
    return fig


DOC = {
    "question": "On the same 80 SCHEDBench items, how often does each system return a near-optimal schedule, a "
                "feasible but worse one, an invalid one, no answer, or no attempt at all?",
    "metrics": "Count of items per outcome class, per benchmark family. Near-optimal = feasible under our checker and "
               "gap (makespan − BKS)/BKS ≤ 5 % (the scorer's `correct`; engine `joint`). Feasible-suboptimal = "
               "feasible, gap > 5 %. Invalid = an answer was returned but it is infeasible or unparseable. No answer "
               "= timeout (900 s) or classifier stop (`status` timeout / error). Not attempted = vendor quota stop or "
               "never sent (PLAN.md amendments 5-6). Unit: items.",
    "n": "{n_items} items ({n_j} JSPLib + {n_r} RCPSP-SM) for every row. Model-row coverage: {coverage}.",
    "method": "Counts only; no interval and no test (the rows differ in protocol and the engine rows are "
              "diagnostic). Wilson intervals for the near-optimal share are in RUNS_README section 3.1.",
    "interpretation": "Axiom (5 s CP-SAT) is near-optimal on {axiom_j} JSPLib and {axiom_r} RCPSP-SM items; the "
                      "legacy one-pass engine on {legacy_j} and {legacy_r}. Best model rows: JSPLib {best_j}; "
                      "RCPSP-SM {best_r}. Because these items were visible during engine development, this is a "
                      "diagnostic comparison, not a held-out win (the held-out test is F09). Not attempted per row: "
                      "{not_att}. No answer per row: {no_ans}.",
    "limitations": "Engine rows are diagnostic (items exposed during development). Model rows are vendor-CLI agent "
                   "harnesses at medium effort with requested (not observed) model ids; two rows are incomplete "
                   "because of quota and are not comparable to the full rows. Our checker is not the paper's "
                   "verifier. RCPSP-SM feasibility is for the text, and below-BKS makespans are rendering "
                   "artifacts counted as near-optimal by the scorer: {below}.",
}
