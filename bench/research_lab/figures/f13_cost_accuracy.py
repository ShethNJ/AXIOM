"""F13: API-equivalent cost per attempted item vs share correct, per suite (model rows; Axiom = $0 local CPU)."""
from __future__ import annotations

from matplotlib.lines import Line2D

from bench.research_lab import common as C
from bench.research_lab import style as S
from bench.research_lab.figures.f11_public_benchmarks import MODEL_MARK, SAMPLE

FIG_ID = "F13"
SLUG = "cost_accuracy"
TITLE = "API-equivalent cost vs accuracy (actual spend $0)"

SUITES = [("p3", "P3 Natural Plan", 30), ("p1", "P1 TCP", 30), ("cib-c1", "CIB C1", 20), ("cib-c3", "CIB C3", 20),
          ("p2", "P2 SCHEDBench", 80)]
SHORT = {"codex": "GPT-6.2-Astra xhigh", "agy": "Gemini 4 Neon xhigh", "claude": "Opus 5.5 (batched)",
         "agy-gemini-4-neon-medium": "Gemini 4 Neon med.", "cc-claude-opus-5-5-medium": "Opus 5.5 med. (CC)",
         "agy-claude-opus-5-5-medium": "Opus 5.5 med. (AGY)", "codex-gpt-6.2-sol-medium": "GPT-6.2-Sol med."}


def _axiom(fd: C.FigureData, suite: str) -> tuple[int, int, str, str, bool]:
    """(k, n, split label, source, end_to_end) for Axiom on the same items as the model rows."""
    if suite == "p2":
        recs = C.v2_records(fd, "diagnostic", "e2e")
        return sum(bool(r["joint"]) for r in recs), len(recs), C.SPLIT["diagnostic"], \
            "results/schedbench_v2/diagnostic/e2e", True
    ids = set(fd.read_json(SAMPLE)["items"][suite])
    if suite in ("p3", "p1"):
        name = "natural_plan_calendar_parser_solver.json" if suite == "p3" else "tcp_gold_structure_diagnostic.json"
        key = "id" if suite == "p3" else "uid"
        recs = [r for r in fd.read_json(C.PUBLIC / name)["records_eval"] if r[key] in ids]
        return sum(bool(r["correct"]) for r in recs), len(recs), C.SPLIT["heldout"], f"results/public/{name}", \
            suite == "p3"
    recs = [r for r in C.cib_records(fd, suite, "heldout", "criticalpath-v5") if r["item_id"] in ids]
    if len(recs) != len(ids):
        raise ValueError(f"{suite}: sample items missing from the report records")
    return sum(r["verdict"] == "pass" for r in recs), len(recs), C.SPLIT["heldout"], \
        ";".join(cib_runs(fd, suite)), False


def cib_runs(fd, suite):
    return C.cib_row(fd, suite, "heldout", "criticalpath-v5")["runs"]


def collect(fd: C.FigureData) -> dict:
    led = fd.read_json(C.LEDGER)
    out = {}
    for suite, _, _ in SUITES:
        rows = []
        if suite == "p2":
            universe = {r["item_id"] for r in C.v2_records(fd, "diagnostic", "e2e")}
            for tag in C.P2_TAGS:
                recs = C.p2_model_records(fd, tag)
                outs = [C.p2_outcome(recs.get(i)) for i in sorted(universe)]
                att = sum(o != "not_attempted" for o in outs)
                k = sum(o == "near_optimal" for o in outs)
                if tag == "cc-claude-opus-5-5-medium":
                    cost, basis = led["cc_p2"]["all"]["cost_5m"], "measured from transcripts, 5 min cache writes"
                else:
                    cost, basis = led["vendor_cli"][f"{tag}/p2"]["cost_usd"], "measured (CLI usage)"
                rows.append(dict(key=tag, k=k, n=att, cost=cost, basis=basis, src=f"results/cli_runs/{tag}/p2",
                                 split=C.SPLIT["diagnostic"]))
        else:
            for vendor in C.CLI_VENDORS:
                recs = C.cli_suite_records(fd, vendor, suite)
                k = sum(bool((r.get("score") or {}).get("correct")) for r in recs.values())
                if vendor == "claude":
                    cost = led["claude_batches"][f"suite:{suite}"]["cost_5m"]
                    basis = "allocated by item count from batch transcripts, 5 min cache writes"
                else:
                    cost, basis = led["vendor_cli"][f"{vendor}/{suite}"]["cost_usd"], "measured (CLI usage)"
                rows.append(dict(key=vendor, k=k, n=len(recs), cost=cost, basis=basis,
                                 src=f"results/cli_runs/{vendor}/{suite}", split=C.SPLIT["heldout"]))
        out[suite] = (_axiom(fd, suite), rows)
    return out


def build(fd: C.FigureData):
    data = collect(fd)
    per_item = []
    for suite, (ax_row, rows) in data.items():
        k, n, split, src, e2e = ax_row
        lo, hi = C.wilson(k, n)
        fd.add(suite, "Axiom" + ("" if e2e else " (structured / gold input)"), "criticalpath-v5", "correct_share",
               k / n, ci_lo=lo, ci_hi=hi, n=n, unit="share of items", split=split, ci_method=C.CI_WILSON,
               source_ids=src.split(";"))
        fd.add(suite, "Axiom", "criticalpath-v5", "api_equivalent_cost_per_item", 0.0, n=n, unit="USD (local CPU)",
               split=split, source_ids=src.split(";"))
        for r in rows:
            r["lo"], r["hi"] = C.wilson(r["k"], r["n"])
            r["cpi"] = r["cost"] / r["n"]
            per_item.append(r["cpi"])
            lab = C.P2_TAGS.get(r["key"]) or C.CLI_VENDORS[r["key"]]
            fd.add(suite, lab, r["key"], "correct_share", r["k"] / r["n"], ci_lo=r["lo"], ci_hi=r["hi"], n=r["n"],
                   unit="share of attempted items", split=r["split"], ci_method=C.CI_WILSON, source_ids=[r["src"]])
            fd.add(suite, lab, r["key"], "api_equivalent_cost_per_item", r["cpi"], n=r["n"],
                   unit="USD API-equivalent per attempted item (" + r["basis"] + ")", split=r["split"],
                   source_ids=["results/runs_ledger.json"])
    total = sum(r["cost"] for _, rows in data.values() for r in rows)
    fd.facts.update(min_cpi=f"${min(per_item):.3f}", max_cpi=f"${max(per_item):.2f}", total=f"${total:.2f}")
    title = (f"Model rows would cost {fd.facts['min_cpi']}–{fd.facts['max_cpi']} per item at API list prices; "
             "actual spend was $0 and Axiom runs on local CPU")
    sub = ("Share of attempted items correct (Wilson 95 % CI) against API-equivalent cost per attempted item (tokens × "
           "public list price, results/runs_ledger.json; log scale). No money was spent: every model row ran on "
           "subscription quota. Axiom ($0, local CPU) sits in the separate left strip of each panel.")
    foot = ("Opus P1/P3/C1/C3 costs are allocated by item count from batch transcripts; Claude cache writes priced at "
            "the 5 min rate (1 h rate is higher, RUNS_README section 6). P2 timeouts without usage records add "
            "estimated cost not shown here. P2 items are the diagnostic split (exposed during engine development); "
            "P2 n = attempted items (quota stops excluded). Axiom C1/C3 rows read structured input and the P1 row reads "
            "gold structure (open marker): not end-to-end. Same item samples as F11.")
    fig, top, bottom = S.new_figure(S.DOUBLE_COL, 3.85, title, sub, foot, legend_row=True)
    top -= 0.2 / 3.85
    ncol = len(SUITES)
    gs = fig.add_gridspec(1, ncol * 2, left=0.07, right=0.99, top=top, bottom=bottom + 0.12,
                          width_ratios=[0.2, 1] * ncol, wspace=0.08)
    xmin = min(per_item) / 2.5
    xmax = max(per_item) * 2.5
    for j, (suite, name, _) in enumerate(SUITES):
        (k, n, split, src, e2e), rows = data[suite]
        a0 = fig.add_subplot(gs[0, 2 * j])
        a1 = fig.add_subplot(gs[0, 2 * j + 1], sharey=a0)
        for a in (a0, a1):
            S.grid_y(a)
            a.set_ylim(-0.04, 1.06)
        lo, hi = C.wilson(k, n)
        S.point(a0, 0.5, k / n, lo, hi, kind="axiom", orient="v", filled=e2e)
        a0.set_xlim(0, 1)
        a0.set_xticks([0.5])
        a0.set_xticklabels(["$0"], fontsize=6.2)
        a0.spines["right"].set_visible(False)
        for r in rows:
            m, c = MODEL_MARK[r["key"]]
            a1.plot([r["cpi"]] * 2, [r["lo"], r["hi"]], color=S.WHISKER, lw=0.8, zorder=2)
            a1.plot([r["cpi"]], [r["k"] / r["n"]], marker=m, ms=4.8, mfc=c, mec=S.SURFACE, mew=0.7, ls="none",
                    zorder=3)
        a1.set_xscale("log")
        a1.set_xlim(xmin, xmax)
        a1.tick_params(axis="y", left=False, labelleft=False)
        a1.spines["left"].set_linestyle((0, (2, 2)))
        a1.set_xticks([0.1, 1.0])
        a1.set_xticklabels(["$0.10", "$1"])
        a1.minorticks_off()
        a1.tick_params(axis="x", labelsize=6.0)
        a1.set_title(name, fontsize=7.4, loc="left", x=-0.2, pad=12)
        a1.text(-0.2, 1.01, split.replace(" (items exposed during development)", " (exposed)"),
                transform=a1.transAxes, ha="left", va="bottom", fontsize=5.8, color=S.TEXT_2)
        if j == 0:
            a0.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
            a0.set_yticklabels(["0", "25", "50", "75", "100%"])
            a0.set_ylabel("share correct")
        else:
            a0.tick_params(axis="y", left=False, labelleft=False)
    fig.text(0.5, bottom + 0.01, "API-equivalent USD per attempted item (log scale; not money spent)", ha="center",
             va="bottom", fontsize=6.6, color=S.TEXT_2)
    handles = [Line2D([], [], marker="o", color=S.AXIOM, mec=S.SURFACE, ls="none", ms=5, label="Axiom ($0)"),
               Line2D([], [], marker="o", mfc=S.SURFACE, mec=S.AXIOM, ls="none", ms=5,
                      label="Axiom, structured / gold input")]
    seen = set()
    for key, (m, c) in MODEL_MARK.items():
        lab = SHORT[key]
        if lab in seen:
            continue
        seen.add(lab)
        handles.append(Line2D([], [], marker=m, color=c, mec=S.SURFACE, ls="none", ms=5, label=lab))
    S.legend_row(fig, handles, ncol=5)
    fd.notes.append("Cost per item = ledger cost / attempted items (records). Axiom cost is $0 (local CPU), drawn in a "
                    "separate strip, never on the log axis.")
    return fig


DOC = {
    "question": "What would the model rows cost at API list prices for the accuracy they reach, next to Axiom's "
                "local-CPU runs?",
    "metrics": "y: share of attempted items correct (official / pre-registered scorer per suite). x: API-equivalent "
               "USD per attempted item = ledger cost (tokens × public list price, RUNS_README section 6) / attempted "
               "items. API-equivalent cost is not money spent: actual spend was $0.",
    "n": "P3 and P1 30 items, CIB C1 and C3 20 items (held-out samples, sample.json); P2 80 items (diagnostic split), "
         "model rows counted on attempted items.",
    "method": "Wilson score 95 % for shares; costs are point values (measured or allocated, as labelled in the CSV "
              "unit). No tests.",
    "interpretation": "Model rows range from {min_cpi} to {max_cpi} API-equivalent per attempted item (total "
                      "{total} for the rows shown); none of it was spent. Accuracy and cost are not ordered: on "
                      "P1/P3 cheap rows tie or beat expensive ones, and on C1/C3 every row is at ceiling.",
    "limitations": "Third-party prices for non-Anthropic models; Claude cache-write price uncertain (5 min used); "
                   "Opus batched costs are allocated; timed-out P2 items without usage records are excluded (cost "
                   "is a lower bound); agent-harness overhead inflates input tokens. Axiom C1/C3 and P1 rows read "
                   "structured input, so they are not like-for-like accuracy comparisons.",
}
