"""F11: Natural Plan (P3), TCP (P1) and SCHEDBench (P2): deterministic pipelines vs end-to-end model rows."""
from __future__ import annotations

from matplotlib.lines import Line2D

from bench.research_lab import common as C
from bench.research_lab import style as S

FIG_ID = "F11"
SLUG = "public_benchmarks"
TITLE = "Natural Plan, TCP and SCHEDBench: engine pipelines vs model rows"

# Model-row markers are fixed per model family across F11 and F13 (never by rank).
MODEL_MARK = {"codex": ("s", S.GREY_1), "agy": ("D", S.GREY_2), "claude": ("^", S.GREY_1),
              "agy-gemini-4-neon-medium": ("D", S.GREY_2), "cc-claude-opus-5-5-medium": ("^", S.GREY_1),
              "agy-claude-opus-5-5-medium": ("v", S.GREY_3), "codex-gpt-6.2-sol-medium": ("s", S.GREY_3)}
SUMMARY = C.CLI / "summary.json"
SAMPLE = C.CLI / "sample.json"


def _engine_sample(fd: C.FigureData, suite: str) -> tuple[int, int, int, int, str]:
    """Axiom deterministic pipeline on the model-row sample (30 items) and on its full held-out set."""
    ids = set(fd.read_json(SAMPLE)["items"][suite])
    if suite == "p3":
        path = C.PUBLIC / "natural_plan_calendar_parser_solver.json"
        recs = fd.read_json(path)["records_eval"]
        key = "id"
    else:
        path = C.PUBLIC / "tcp_gold_structure_diagnostic.json"
        recs = fd.read_json(path)["records_eval"]
        key = "uid"
    sub = [r for r in recs if r[key] in ids]
    if len(sub) != len(ids):
        raise ValueError(f"{suite}: {len(sub)} of {len(ids)} sample items found in {path}")
    return (sum(bool(r["correct"]) for r in sub), len(sub), sum(bool(r["correct"]) for r in recs), len(recs),
            C.rel(path))


def collect(fd: C.FigureData) -> dict:
    summ = fd.read_json(SUMMARY)
    panels = {}
    for suite, name in (("p3", "P3 Natural Plan calendar"), ("p1", "P1 TCP")):
        k, n, kall, nall, src = _engine_sample(fd, suite)
        eng_label = ("Axiom template parser + interval solver (no LLM)" if suite == "p3" else
                     "Axiom solver on gold structure (diagnostic)")
        rows = [dict(label=eng_label, k=k, n=n, kind="axiom", group="engine", src=[src], key="criticalpath-v5"),
                dict(label="  same pipeline, all held-out items", k=kall, n=nall, kind="axiom_ref", group="engine",
                     src=[src], key="criticalpath-v5-all")]
        o = summ[f"oracle/{suite}"]
        rows.append(dict(label="Oracle (gold answer)", k=o["correct"], n=o["n_attempted"], kind="oracle",
                         group="engine", src=[C.rel(SUMMARY)], key="oracle"))
        for vendor, vlabel in C.CLI_VENDORS.items():
            recs = C.cli_suite_records(fd, vendor, suite)
            kk = sum(bool((r.get("score") or {}).get("correct")) for r in recs.values())
            ph = summ[f"{vendor}/{suite}"].get("format_normalised_posthoc")
            rows.append(dict(label=vlabel, k=kk, n=len(recs), kind="model", group="model", vendor=vendor,
                             src=[f"results/cli_runs/{vendor}/{suite}"], key=vendor,
                             posthoc=(ph["correct"], len(recs)) if ph else None))
        panels[suite] = (name, rows, C.SPLIT["heldout"])
    # P2 SCHEDBench, old 80 = v2 diagnostic split
    rows = []
    for system, lab in (("e2e", "Axiom e2e: text -> parse -> CP-SAT (5 s)"), ("legacy", "Legacy one-pass heuristic")):
        recs = C.v2_records(fd, "diagnostic", system)
        rows.append(dict(label=lab, k=sum(bool(r["joint"]) for r in recs), n=len(recs),
                         kind="axiom" if system == "e2e" else "legacy", group="engine",
                         src=[f"results/schedbench_v2/diagnostic/{system}"], key=system))
    universe = {r["item_id"] for r in C.v2_records(fd, "diagnostic", "e2e")}
    for tag, tlabel in C.P2_TAGS.items():
        recs = C.p2_model_records(fd, tag)
        if not set(recs) <= universe:
            raise ValueError(f"{tag}: items outside the 80 diagnostic items")
        outs = [C.p2_outcome(recs.get(i)) for i in sorted(universe)]
        att = sum(o != "not_attempted" for o in outs)
        rows.append(dict(label=tlabel, k=sum(o == "near_optimal" for o in outs), n=att, kind="model",
                         group="model", vendor=tag, src=[f"results/cli_runs/{tag}/p2"], key=tag,
                         not_attempted=len(universe) - att))
    panels["p2"] = ("P2 SCHEDBench (JSPLib + RCPSP-SM), joint feasible and gap <= 5 %", rows, C.SPLIT["diagnostic"])
    return panels


def build(fd: C.FigureData):
    panels = collect(fd)
    for suite, (name, rows, split) in panels.items():
        for r in rows:
            lo, hi = C.wilson(r["k"], r["n"])
            r["lo"], r["hi"] = lo, hi
            sp = split if not (suite != "p2" and r["kind"] == "axiom_ref") else C.SPLIT["heldout"]
            fd.add(suite, r["label"].strip(), r["key"], "correct_share", r["k"] / r["n"], ci_lo=lo, ci_hi=hi,
                   n=r["n"], unit="share of items", split=sp, ci_method=C.CI_WILSON, source_ids=r["src"])
            if r.get("posthoc"):
                pk, pn = r["posthoc"]
                plo, phi = C.wilson(pk, pn)
                fd.add(suite, r["label"] + " (post hoc format-normalised)", r["key"], "correct_share_posthoc",
                       pk / pn, ci_lo=plo, ci_hi=phi, n=pn, unit="share of items", split=split,
                       ci_method=C.CI_WILSON, source_ids=[C.rel(SUMMARY)])
            if r.get("not_attempted"):
                fd.add(suite, r["label"], r["key"], "not_attempted_quota", r["not_attempted"], n=80,
                       unit="items", split=split, source_ids=r["src"])

    def acc(suite, key):
        r = next(x for x in panels[suite][1] if x["key"] == key)
        return r["k"], r["n"]

    best = {}
    for suite in ("p3", "p1"):
        mods = [x for x in panels[suite][1] if x["group"] == "model"]
        b = max(mods, key=lambda x: x["k"] / x["n"])
        best[suite] = b
    e3, e1, e2 = acc("p3", "criticalpath-v5"), acc("p1", "criticalpath-v5"), acc("p2", "e2e")
    m2 = max((x for x in panels["p2"][1] if x["group"] == "model" and x["n"] == 80), key=lambda x: x["k"])
    fd.facts.update(p3_engine=f"{e3[0]}/{e3[1]}", p1_engine=f"{e1[0]}/{e1[1]}", p2_engine=f"{e2[0]}/{e2[1]}",
                    p3_best=f"{best['p3']['label']} {best['p3']['k']}/{best['p3']['n']}",
                    p1_best=f"{best['p1']['label']} {best['p1']['k']}/{best['p1']['n']}",
                    p2_best=f"{m2['label']} {m2['k']}/{m2['n']}")
    title = (f"Models tie or beat Axiom on Natural Plan ({best['p3']['k']}/{best['p3']['n']} vs {e3[0]}/{e3[1]}) and "
             f"TCP ({best['p1']['k']}/{best['p1']['n']} vs {e1[0]}/{e1[1]}); on SCHEDBench Axiom leads "
             f"{e2[0]}/{e2[1]} vs {m2['k']}/{m2['n']} on exposed items")
    sub = ("Share of items correct, Wilson 95 % CI; open marker and 'ph' = post hoc format-normalised score (Amendment 3, "
           "diagnostic, applied to every model row). Rows above the divider are Axiom's deterministic pipelines "
           "(no LLM, $0); below it, frontier models read the official prompt text end to end through vendor CLIs "
           "(one attempt per item). P1/P3: held-out samples of 30 (results/cli_runs/sample.json); P2: the 80 old "
           "P2 items = SCHEDBench v2 diagnostic split, exposed during engine development.")
    foot = ("Input distinctions: P3 engine exploits the templated prompt text; the P1 engine row reads the dataset's "
            "gold structured fields (an upper-bound diagnostic, not comparable to model rows); our P1 extractor "
            "under-credits written dates (SCI-3). Claude P1/P3 row answered in batches with file access (SCI-4). "
            "P2 model rows are medium effort; Opus via Antigravity and GPT-6.2-Sol stopped on vendor quota: n = "
            "attempted items, quota-stopped items are not attempted (PLAN.md amendments 5-6). Sources: "
            "results/public/*.json, results/cli_runs/**, results/schedbench_v2/diagnostic/*.jsonl.")
    n_rows = [len(p[1]) for p in panels.values()]
    height = 1.95 + 0.215 * sum(n_rows) + 0.55 * len(panels)
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, height, title, sub, foot, legend_row=True)
    gs = fig.add_gridspec(len(panels), 1, left=0.37, right=0.84, top=top, bottom=bottom,
                          height_ratios=[n + 0.6 for n in n_rows], hspace=0.55)
    for i, (suite, (name, rows, split)) in enumerate(panels.items()):
        ax = fig.add_subplot(gs[i])
        S.grid_x(ax)
        n_eng = sum(r["group"] == "engine" for r in rows)
        ys = [j if j < n_eng else j + 0.55 for j in range(len(rows))]
        for y, r in zip(ys, rows):
            x = r["k"] / r["n"]
            if r["kind"] == "axiom":
                S.point(ax, x, y, r["lo"], r["hi"], kind="axiom")
            elif r["kind"] == "axiom_ref":
                S.point(ax, x, y, r["lo"], r["hi"], kind="axiom", filled=False)
            elif r["kind"] == "oracle":
                S.point(ax, x, y, kind="oracle")
            elif r["kind"] == "legacy":
                S.point(ax, x, y, r["lo"], r["hi"], kind="comp", i=0)
            else:
                m, c = MODEL_MARK[r["vendor"]]
                ax.plot([r["lo"], r["hi"]], [y, y], color=S.WHISKER, lw=0.8, zorder=2)
                ax.plot([x], [y], marker=m, ms=4.6, mfc=c, mec=S.SURFACE, mew=0.7, ls="none", zorder=3)
                if r.get("posthoc") and r["posthoc"][0] != r["k"]:
                    pk, pn = r["posthoc"]
                    ax.plot([pk / pn], [y], marker=m, ms=4.4, mfc=S.SURFACE, mec=c, mew=0.9, ls="none", zorder=4)
            txt = f"{r['k']}/{r['n']}"
            if r.get("posthoc") and r["posthoc"][0] != r["k"]:
                txt += f"  ph {r['posthoc'][0]}"
            if r.get("not_attempted"):
                txt += f"  +{r['not_attempted']} not attempted"
            ax.text(1.03, y, txt, transform=ax.get_yaxis_transform(), va="center", ha="left", fontsize=6.2,
                    color=S.TEXT_2)
        ax.axhline(n_eng - 0.5 + 0.2, color=S.AXIS, lw=0.7)
        ax.text(-0.01, n_eng + 0.05, "end-to-end model rows (text in) ", transform=ax.get_yaxis_transform(),
                ha="right", va="center", fontsize=5.6, color=S.TEXT_2, style="italic")
        ax.text(-0.01, -0.62, "engine pipelines ", transform=ax.get_yaxis_transform(), ha="right", va="bottom",
                fontsize=5.6, color=S.TEXT_2, style="italic")
        ax.set_yticks(ys)
        ax.set_yticklabels([r["label"] for r in rows], fontsize=6.3)
        for t, r in zip(ax.get_yticklabels(), rows):
            if r["kind"] == "axiom":
                t.set_color(S.TEXT)
                t.set_fontweight("bold")
        ax.tick_params(axis="y", length=0)
        ax.set_ylim(ys[-1] + 0.5, -0.9)
        ax.set_xlim(-0.02, 1.02)
        ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0])
        ax.set_xticklabels(["0", "25", "50", "75", "100%"])
        ax.set_title(name, fontsize=7.6, pad=10)
        ax.text(1.0, 1.01, split, transform=ax.transAxes, ha="right", va="bottom", fontsize=6.0, color=S.TEXT_2)
    handles = [Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=5, label="Axiom"),
               Line2D([], [], marker="o", mfc=S.SURFACE, mec=S.AXIOM, ls="none", ms=5,
                      label="Axiom, all held-out items"),
               Line2D([], [], marker="s", color=S.GREY_1, mec=S.SURFACE, ls="none", ms=5, label="GPT-6.2"),
               Line2D([], [], marker="D", color=S.GREY_2, mec=S.SURFACE, ls="none", ms=5, label="Gemini 4 Neon"),
               Line2D([], [], marker="^", color=S.GREY_1, mec=S.SURFACE, ls="none", ms=5, label="Claude Opus 5.5"),
               Line2D([], [], marker="s", mfc=S.SURFACE, mec=S.GREY_1, ls="none", ms=5, label="post hoc score"),
               Line2D([], [], marker="o", mfc=S.SURFACE, mec=S.ORACLE_EDGE, ls="none", ms=5, label="oracle")]
    S.legend_row(fig, handles)
    fd.notes.append("P1/P3 engine rows are the public pipeline records restricted to the 30 sample ids; post hoc "
                    "scores are aggregate counts from results/cli_runs/summary.json (no per-item post hoc field).")
    return fig


DOC = {
    "question": "How do Axiom's deterministic pipelines compare with frontier models answering end to end on the "
                "public benchmarks, and which differences are protocol rather than capability?",
    "metrics": "Share of items correct (official / pre-registered scorer). P3: official exact match of the slot. "
               "P1: our ISO-stamp extractor (SCI-3). P2: joint = feasible under our checker and gap to BKS <= 5 %. "
               "Unit: share of items.",
    "n": "P3 and P1: 30 held-out items each (sample.json); the Axiom pipelines are also shown on all their held-out "
         "items. P2: the 80 old P2 items (SCHEDBench v2 diagnostic split); model rows count attempted items only.",
    "method": "Wilson score 95 % per row. No tests: the samples (n = 30) cannot detect differences below about "
              "±17 points.",
    "interpretation": "On P3 the best model row ({p3_best}) ties or beats the template parser ({p3_engine}); on P1 "
                      "{p1_best} is above the gold-structure diagnostic ({p1_engine}), which is not an end-to-end "
                      "score. On SCHEDBench Axiom's e2e engine gets {p2_engine} against {p2_best}, but those items "
                      "were exposed during engine development: a diagnostic, not a held-out win (the held-out "
                      "comparison is F09).",
    "limitations": "Model rows are vendor-CLI agent harnesses with requested (not observed) model ids; the Claude "
                   "P1/P3 row was batched with file access (SCI-4); two P2 model rows stopped on quota. The P1 "
                   "engine row is a gold-structure upper bound. Our P1 extractor and P2 checker are not the "
                   "papers' official verifiers. Post hoc scores were defined after seeing results.",
}
