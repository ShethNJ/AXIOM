"""Static snapshots of I1-I3 for the paper (PNG 300 dpi, SVG with text as text, PDF) + one-row-per-number CSVs.

They are drawn ONLY from the exported JSON (web/public/research/interactive/*.json), which in turn holds only engine
outputs, so the static and interactive views show the same numbers. Style follows RESEARCH_LAB_BRIEF §5: Axiom amber
#d97706 for the engine's answer, neutral greys for context, CI/LCB whiskers in #44403c, one y-axis, DejaVu Sans
8 pt (Inter is not installed), sentence-case titles whose numbers are formatted from the data.
"""
from __future__ import annotations

from pathlib import Path

from bench.research_lab.interactive import common

AMBER = "#d97706"
GREY = {"dark": "#57534e", "mid": "#78716c", "light": "#a8a29e", "pale": "#d6d3d1"}
WHISKER = "#44403c"
INK, INK_MUTED, GRID = "#1c1917", "#57534e", "#e7e5e4"
# I2 action classes: categorical colours validated all-pairs with dataviz/scripts/validate_palette.js (amber, blue,
# aqua; light and dark), greys for "act now" / "do nothing" distinguished by lightness; every cell also carries a
# text glyph (secondary encoding), and the CSV/table holds every value.
CLASS_STYLE = {
    "reserve+ask": (AMBER, "R"), "ask": ("#257de0", "Q"), "ask + commit now": ("#257de0", "Q+"),
    "act now": (GREY["mid"], "A"), "do nothing": (GREY["pale"], "0"), "wait": ("#00b894", "W"),
    "wait + commit now": ("#00b894", "W+"), "reserve+wait": ("#00b894", "RW"),
}


def _mpl():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 8, "axes.titlesize": 9, "axes.labelsize": 8,
        "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7, "axes.edgecolor": GREY["pale"],
        "axes.linewidth": 0.6, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.5, "grid.linestyle": "-",
        "axes.spines.top": False, "axes.spines.right": False, "xtick.color": INK_MUTED, "ytick.color": INK_MUTED,
        "axes.labelcolor": INK, "text.color": INK, "svg.fonttype": "none", "pdf.fonttype": 42,
        "axes.axisbelow": True, "text.parse_math": False,
    })
    return plt


def _usd(v: float) -> str:
    return f"${v:,.0f}"


def _save(fig, stem: str, meta: dict) -> list[str]:
    common.FIG_OUT.mkdir(parents=True, exist_ok=True)
    desc = f"figure {meta['figure_id']}; git {meta['git_commit']}; sources {meta['sources']}"
    out = []
    for ext, md in (("png", {"Title": meta["title"], "Description": desc, "Software": "matplotlib"}),
                    ("svg", {"Title": meta["title"], "Description": desc}),
                    ("pdf", {"Title": meta["title"], "Subject": desc, "Keywords": meta["figure_id"]})):
        p = common.FIG_OUT / f"{stem}.{ext}"
        fig.savefig(p, dpi=300 if ext == "png" else None, metadata=md, bbox_inches="tight")
        out.append(common.rel(p))
    return out


def _row(fid, panel, series, x, metric, value, unit, source, ci_lo=None, ci_hi=None, n=None, ci_method=None):
    return {"figure_id": fid, "panel": panel, "series": series, "x": x, "metric": metric, "value": value,
            "ci_lo": ci_lo, "ci_hi": ci_hi, "n": n, "unit": unit, "split": common.SPLIT, "ci_method": ci_method,
            "source_ids": source}


# --------------------------------------------------------------------------- I1


def frontier_figure(d: dict, json_rel: str, target: float | None = None) -> dict:
    plt = _mpl()
    fid = "I1"
    tf = d.get("target_fact") or {}
    target = target if target is not None else tf.get("minimum")
    trow = next((t for t in d["targets"] if target is not None and abs(t["target"] - target) < 1e-9), None)
    subsets = d["subsets"]
    by_key = {s["key"]: s for s in subsets}
    el = next((e for e in d["expected_loss"] if e.get("is_contract_fact") and not e.get("needs_human")), None)
    det = by_key.get((d.get("deterministic_plan") or {}).get("key"))
    rows: list[dict] = []
    src = f"{json_rel}"

    fig, ax = plt.subplots(figsize=(7.2, 3.6))
    dom = [s for s in subsets if s["dominated"]]
    nd = [s for s in subsets if not s["dominated"]]
    ax.scatter([s["cost_usd"] for s in dom], [s["search"]["p_on_time"] for s in dom], s=10, facecolors="none",
               edgecolors=GREY["light"], linewidths=0.6, label=f"dominated lever set (n = {len(dom)})", zorder=2)
    fr = d["frontier"]
    xs, ys = [], []
    for i, p in enumerate(fr):
        if i:
            xs.append(p["cost_usd"])
            ys.append(fr[i - 1]["p_on_time"])
        xs.append(p["cost_usd"])
        ys.append(p["p_on_time"])
    ax.plot(xs, ys, color=AMBER, lw=1.2, zorder=3, drawstyle="default")
    ax.scatter([s["cost_usd"] for s in nd], [s["search"]["p_on_time"] for s in nd], s=16, color=AMBER,
               edgecolors="white", linewidths=0.6, zorder=4, label=f"Pareto frontier (n = {len(nd)} sets)")
    for s in subsets:
        for metric, v in (("cost_usd", s["cost_usd"]), ("p_on_time_search", s["search"]["p_on_time"])):
            ci = s["search"]["p_on_time_ci95"] if metric == "p_on_time_search" else [None, None]
            rows.append(_row(fid, "frontier", "dominated" if s["dominated"] else "frontier", s["key"], metric, v,
                             "modeled $" if metric == "cost_usd" else "probability", f"{src}#subsets[{s['key']}]",
                             ci[0], ci[1], s["search"]["n"], None if ci[0] is None else "Wilson 95% (search sample)"))
    if target is not None:
        ax.axhline(target, color=INK_MUTED, lw=0.8, zorder=1)
        ax.text(0, target + 0.012, f"owner's target {target:.0%} ({tf.get('fact_id', 'slider')})",
                fontsize=7, color=INK_MUTED, va="bottom")
        rows.append(_row(fid, "frontier", "target", "", "reliability_target", target, "probability",
                         f"{src}#target_fact ({tf.get('fact_id')})"))
    if trow:
        lines = [f"Claims at the {target:.0%} target (fresh samples):"]
        for c in trow["claims"]:
            v = c["validation"]
            ok = c["verdict"] == "accepted"
            ax.plot([c["cost_usd"]] * 2, [v["lcb"], v["p_hat"]], color=WHISKER, lw=1.0, zorder=5)
            ax.plot([c["cost_usd"] - 600, c["cost_usd"] + 600], [v["lcb"]] * 2, color=WHISKER, lw=1.0, zorder=5)
            ax.scatter([c["cost_usd"]], [v["p_hat"]], s=36, marker="D", zorder=6,
                       facecolors=AMBER if ok else "white", edgecolors=WHISKER, linewidths=0.9)
            ax.annotate(str(c["rank"]), (c["cost_usd"], v["p_hat"]), xytext=(0, 6), textcoords="offset points",
                        ha="center", fontsize=6.5, fontweight="bold")
            lines.append(f"{c['rank']}. {_usd(c['cost_usd'])}: {c['verdict']}")
            lines.append(f"    {v['p_hat']:.1%} on time, one-sided LCB {v['lcb']:.1%}, n = {v['n']:,}")
            for metric, val in (("p_on_time_validated", v["p_hat"]), ("p_on_time_lcb", v["lcb"])):
                rows.append(_row(fid, f"target {target:.2f}", c["verdict"], c["key"], metric, val, "probability",
                                 f"{src}#targets[{target}].claims[{c['rank']}]", None, None, v["n"],
                                 f"one-sided Wilson lower bound, alpha {v['alpha']:.4f} (Bonferroni k={v['k']}), "
                                 f"fresh stream {v['stream']}" if metric == "p_on_time_lcb" else None))
        ax.text(0.995, 0.15, chr(10).join(lines), transform=ax.transAxes, ha="right", va="bottom", ma="left", fontsize=6.3,
                color=INK, bbox={"boxstyle": "square,pad=0.4", "fc": "white", "ec": GREY["pale"], "lw": 0.5})
    if det:
        r = det["report"]
        ax.scatter([det["cost_usd"]], [r["p_on_time"]], s=40, facecolors="white", edgecolors=GREY["dark"],
                   linewidths=1.1, zorder=6)
        ax.errorbar([det["cost_usd"]], [r["p_on_time"]], yerr=[[r["p_on_time"] - r["p_on_time_ci95"][0]],
                                                                 [r["p_on_time_ci95"][1] - r["p_on_time"]]],
                    fmt="none", ecolor=WHISKER, elinewidth=0.9, capsize=2, zorder=5)
        ax.annotate(f"on time on paper: {_usd(det['cost_usd'])}\nmodeled {r['p_on_time']:.1%} on time",
                    (det["cost_usd"], r["p_on_time"]), xytext=(8, -22), textcoords="offset points", fontsize=6.5)
        rows.append(_row(fid, "frontier", "deterministic recovery", det["key"], "p_on_time_report", r["p_on_time"],
                         "probability", f"{src}#subsets[{det['key']}].report", r["p_on_time_ci95"][0],
                         r["p_on_time_ci95"][1], r["n"], "Wilson 95% (fresh report stream 1000)"))
    if el:
        v = el["validation"]
        ax.scatter([el["cost_usd"]], [v["p_on_time"]], s=46, marker="s", facecolors="white", edgecolors=AMBER,
                   linewidths=1.3, zorder=6)
        ax.annotate(f"min expected loss at {_usd(el['usd_per_day'])}/day:\n{_usd(el['cost_usd'])} + E[delay loss] "
                    f"= {_usd(v['expected_loss_usd'])}", (el["cost_usd"], v["p_on_time"]), xytext=(8, 4),
                    textcoords="offset points", fontsize=6.5)
        rows.append(_row(fid, "frontier", "expected-loss optimum", el["key"], "expected_total_loss_usd",
                         v["expected_loss_usd"], "modeled $", f"{src}#expected_loss[{el['usd_per_day']}]",
                         None, None, v["n"], None))
        rows.append(_row(fid, "frontier", "expected-loss optimum", el["key"], "p_on_time_validation", v["p_on_time"],
                         "probability", f"{src}#expected_loss[{el['usd_per_day']}]", None, None, v["n"], None))
    ax.set_xlabel("Cost of the lever set bought today (modeled $, synthetic)")
    ax.set_ylabel("P(Hall 2 energized on time) (modeled)")
    ax.xaxis.set_major_formatter(lambda v, _: f"${v / 1000:.0f}k")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_ylim(-0.02, 1.02)
    acc = next((c for c in (trow or {}).get("claims", []) if c["verdict"] == "accepted"), None)
    title = (f"Meeting the {target:.0%} target takes {_usd(acc['cost_usd'])} of levers, not the "
             f"{_usd(det['cost_usd'])} plan that is on time on paper" if acc and det else
             "Cost-reliability frontier of the recovery levers")
    ax.set_title(title, loc="left", fontsize=9, fontweight="bold", pad=26)
    sv = subsets[0]["search"]["n"]
    ax.text(0, 1.015, f"Axiom risk engine (criticalpath-v5), Project Alpha (synthetic). {len(subsets)} lever sets, "
            f"P(on time) on {sv:,} search samples (dots, frontier); diamonds = the engine's validated claims, whisker "
            "to the one-sided" + chr(10) + "Wilson lower bound; open circle = deterministic recovery on fresh report samples with "
            "Wilson 95% CI; square = min cost + E[delay loss]. All $ modeled.",
            transform=ax.transAxes, fontsize=6.3, color=INK_MUTED, va="bottom")
    ax.legend(loc="lower right", frameon=False)
    meta = {"figure_id": fid, "title": title, "git_commit": d["provenance"]["git_commit"], "sources": json_rel}
    files = _save(fig, "I1_frontier", meta)
    plt.close(fig)
    csv = common.write_csv(rows, common.DATA_OUT / "I1_frontier.csv")
    return {"id": fid, "title": title, "files": files, "data_csv": common.rel(csv), "n_rows": len(rows)}


# --------------------------------------------------------------------------- I2


def decision_figure(d: dict, json_rel: str) -> dict:
    plt = _mpl()
    from matplotlib.patches import Rectangle

    fid = "I2"
    sweeps = d["sweeps"]
    rows: list[dict] = []
    ncols = max(len(s["facet"]["values"]) for s in sweeps)
    fig, axes = plt.subplots(len(sweeps), ncols, figsize=(7.2, 2.5 * len(sweeps)), squeeze=False)
    used = set()
    for si, sw in enumerate(sweeps):
        xs, ys, fs = sw["x"]["values"], sw["y"]["values"], sw["facet"]["values"]
        for fi in range(ncols):
            ax = axes[si][fi]
            if fi >= len(fs):
                ax.axis("off")
                continue
            ax.grid(False)
            for c in (c for c in sw["cells"] if c["f"] == fi):
                col, glyph = CLASS_STYLE.get(c["class"], (GREY["dark"], "?"))
                used.add(c["class"])
                ax.add_patch(Rectangle((c["xi"] + 0.04, c["yi"] + 0.04), 0.92, 0.92, color=col, lw=0))
                ax.text(c["xi"] + 0.5, c["yi"] + 0.5, glyph, ha="center", va="center", fontsize=4.5,
                        color="white" if c["class"] in ("reserve+ask", "act now", "ask", "ask + commit now") else INK)
                xv, yv = xs[c["xi"]], ys[c["yi"]]
                rows.append(_row(fid, f"{sw['id']}|{sw['facet']['param']}={fs[fi]}", c["class"],
                                 f"{sw['x']['param']}={xv};{sw['y']['param']}={yv}",
                                 "expected_total_cost_of_chosen_action", c["value"], "modeled $",
                                 f"{json_rel}#sweeps[{sw['id']}].cells[f={fi},x={c['xi']},y={c['yi']}]"))
            bx, by, bf = sw["x"].get("base_value"), sw["y"].get("base_value"), sw["facet"].get("base_value")
            if bf is not None and fs[fi] == bf and bx in xs and by in ys:
                ax.add_patch(Rectangle((xs.index(bx), ys.index(by)), 1, 1, fill=False, ec=INK, lw=1.2))
            ax.set_xlim(0, len(xs))
            ax.set_ylim(0, len(ys))
            step_x = max(1, len(xs) // 4)
            step_y = max(1, len(ys) // 4)
            ax.set_xticks([i + 0.5 for i in range(0, len(xs), step_x)])
            ax.set_xticklabels([_fmt(xs[i], sw["x"]["unit"]) for i in range(0, len(xs), step_x)])
            ax.set_yticks([i + 0.5 for i in range(0, len(ys), step_y)])
            ax.set_yticklabels([_fmt(ys[i], sw["y"]["unit"]) for i in range(0, len(ys), step_y)] if fi == 0 else [])
            ax.tick_params(length=0)
            for sp in ax.spines.values():
                sp.set_visible(False)
            ax.set_title((f"{sw['facet']['label']}: " if fi == 0 else "") + _fmt(fs[fi], sw["facet"]["unit"]),
                         fontsize=7, loc="left")
            ax.set_xlabel(sw["x"]["label"], fontsize=6.5)
            if fi == 0:
                ax.set_ylabel(sw["y"]["label"], fontsize=6.5)
    from matplotlib.patches import Patch

    handles = [Patch(color=CLASS_STYLE[k][0], label=f"{CLASS_STYLE[k][1]} = {k}") for k in d["classes"] if k in used]
    handles.append(Patch(fill=False, ec=INK, label="project's own parameters"))
    fig.legend(handles=handles, loc="lower center", ncol=min(len(handles), 6), frameon=False, fontsize=6.5,
               bbox_to_anchor=(0.5, -0.02))
    b = d["baseline"]
    title = (f"At the project's own parameters Axiom chooses {b['class']} ({_usd(b['value'])} expected, "
             f"{_usd(b['saving_vs_act'])} below acting now)")
    fig.suptitle(title, x=0.01, y=0.995, ha="left", fontsize=9, fontweight="bold")
    fig.text(0.01, 0.925, f"Axiom decision engine (criticalpath-v5): one voi.rank_questions call per cell ("
             f"belief: {b['belief']}), Project Alpha (synthetic). Cell = the engine's chosen "
             "action; letters repeat the colour.\nGrid axes are ordinal (cells are grid points, not to scale). "
             "All $ are modeled values.", fontsize=6.3, color=INK_MUTED, va="bottom")
    fig.tight_layout(rect=(0, 0.05, 1, 0.91))
    meta = {"figure_id": fid, "title": title, "git_commit": d["provenance"]["git_commit"], "sources": json_rel}
    files = _save(fig, "I2_decision_map", meta)
    plt.close(fig)
    csv = common.write_csv(rows, common.DATA_OUT / "I2_decision_map.csv")
    return {"id": fid, "title": title, "files": files, "data_csv": common.rel(csv), "n_rows": len(rows)}


def _fmt(v, unit: str) -> str:
    if unit == "usd":
        return f"${v / 1000:.0f}k" if v >= 1000 else f"${v:.0f}"
    if unit == "prob":
        return f"{v:.0%}"
    if unit == "day":
        return f"day {v}"
    return f"{v}"


# --------------------------------------------------------------------------- I3

MARKER_STYLE = {  # kind/subkind -> (marker, facecolor, edgecolor, size)
    ("zero_impact", "never"): ("o", "white", GREY["dark"], 26),
    ("zero_impact", "alone"): ("o", "white", GREY["light"], 22),
    ("recovery", "recover"): ("^", GREY["dark"], GREY["dark"], 24),
    ("recovery", "risk"): ("^", AMBER, WHISKER, 26),
    ("information", "ask"): ("s", "white", AMBER, 20),
    ("information", "answer"): ("s", AMBER, AMBER, 20),
    ("information", "reserve"): ("P", AMBER, AMBER, 26),
    ("information", "expiry"): ("|", INK, INK, 40),
    ("information", "dont_chase"): ("x", GREY["mid"], GREY["mid"], 20),
}
MARKER_LABEL = {
    ("zero_impact", "never"): "zero-impact lever (never helps)",
    ("zero_impact", "alone"): "zero-impact alone (helps combined)",
    ("recovery", "recover"): "cheapest certified recovery lever",
    ("recovery", "risk"): "lever of the cheapest plan validated at the reliability target",
    ("information", "ask"): "ask question today",
    ("information", "answer"): "answer expected",
    ("information", "reserve"): "hold (reservation) executes",
    ("information", "expiry"): "last day to buy a lever",
    ("information", "dont_chase"): "question not worth asking",
}


def timeline_figure(d: dict, json_rel: str) -> dict:
    plt = _mpl()
    fid = "I3"
    rows_data = d["rows"]
    chain = set(d["chain_activities"])
    marked = {m["activity_id"] for m in d["markers"] if m["kind"] != "binding"}
    shown = [r for r in rows_data if r["activity_id"] in chain or r["activity_id"] in marked]
    shown = sorted(shown, key=lambda r: (r["es"], r["ef"], r["activity_id"]))
    idx = {r["activity_id"]: i for i, r in enumerate(shown)}
    req = d["project"]["required_day"]
    csv_rows: list[dict] = []
    fig, ax = plt.subplots(figsize=(7.2, 0.28 * len(shown) + 1.4))
    ax.grid(axis="y", visible=False)
    for r in shown:
        y = idx[r["activity_id"]]
        on = r["activity_id"] in chain
        ax.barh(y, r["ef"] - r["es"], left=r["es"], height=0.42, color=AMBER if on else GREY["pale"], zorder=2)
        if r["total_float"] > 0:
            ax.plot([r["ef"], r["lf"]], [y, y], color=WHISKER, lw=0.6, zorder=1)
        for metric in ("es", "ef", "total_float"):
            csv_rows.append(_row(fid, "timeline", "binding chain" if on else "activity", r["activity_id"], metric,
                                 r[metric], "days" if metric == "total_float" else "project day",
                                 f"{json_rel}#rows[{r['activity_id']}] (diagnose.result.schedule)"))
    ax.axvline(req, color=INK, lw=1.0, zorder=1)
    ax.text(req + 0.6, len(shown) - 0.4, f"required day {req}", fontsize=6.5, va="top")
    ax.set_xlim(-3, max(max(r["lf"], r["ef"]) for r in shown) + 4)
    ax.axvline(d["project"]["today"], color=INK_MUTED, lw=0.6, zorder=1)
    used = set()
    for m in d["markers"]:
        if m["kind"] == "binding" or m["activity_id"] not in idx or m.get("day") is None:
            continue
        key = (m["kind"], m["subkind"])
        mk, fc, ec, s = MARKER_STYLE.get(key, ("o", "white", INK, 16))
        if mk in ("|", "x"):
            fc = ec
        off = {"recover": -0.24, "risk": 0.24}.get(m.get("plan"), 0.0)
        if mk in ("|", "x"):
            ax.scatter([m["day"]], [idx[m["activity_id"]] + off], marker=mk, s=s, c=fc, linewidths=0.9, zorder=5)
        else:
            ax.scatter([m["day"]], [idx[m["activity_id"]] + off], marker=mk, s=s, facecolors=fc, edgecolors=ec,
                       linewidths=0.8, zorder=5)
        used.add(key)
        csv_rows.append(_row(fid, "timeline", f"{m['kind']}:{m['subkind']}", m["activity_id"], "marker_day",
                             m["day"], "project day", f"{json_rel}#markers[{m['id']}] ({m['source']})"))
    ax.set_yticks(range(len(shown)))
    ax.set_yticklabels([r["activity_id"] for r in shown], fontsize=6.5)
    ax.invert_yaxis()
    ax.set_xlabel(f"Project day (day 0 = {d['project']['day0_date']}), nominal earliest schedule")
    for sp in ("left",):
        ax.spines[sp].set_visible(False)
    ax.tick_params(axis="y", length=0)
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    handles = [Patch(color=AMBER, label="binding chain (infeasibility certificate)"),
               Patch(color=GREY["pale"], label="other activity")]
    for key in MARKER_STYLE:
        if key in used:
            mk, fc, ec, s = MARKER_STYLE[key]
            label = MARKER_LABEL[key]
            if key == ("recovery", "risk"):
                rp = next((p for p in d["plans"] if p["id"] == "risk"), None)
                lcb = rp.get("p_on_time_lcb") if rp else None
                label = (f"lever of the cheapest plan with validated LCB {lcb:.1%} (modeled)" if lcb is not None
                         else label)
            handles.append(Line2D([], [], marker=mk, ls="none", markerfacecolor=fc, markeredgecolor=ec,
                                  color=ec, markersize=5, label=label))
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.14), ncol=3, frameon=False, fontsize=6.2)
    ms = d["milestone"]
    title = (f"Hall 2 finishes on day {ms['earliest_day']} against day {req}: a {ms['slip_days']}-day slip set by "
             f"the {len(chain)}-activity switchgear chain")
    ax.set_title(title, loc="left", fontsize=9, fontweight="bold", pad=24)
    ax.text(0, 1.01, "Axiom (criticalpath-v5) diagnose, recover, risk and ask analyzers on Project Alpha (synthetic). "
            "Rows: the binding chain and every activity with a marker;" + chr(10) + "markers sit at the end of the "
            "activity they act on. Each marker's evidence (fact id, document, quote) is in the JSON and the "
            "interactive view.",
            transform=ax.transAxes, fontsize=6.2, color=INK_MUTED, va="bottom")
    meta = {"figure_id": fid, "title": title, "git_commit": d["provenance"]["git_commit"], "sources": json_rel}
    files = _save(fig, "I3_timeline", meta)
    plt.close(fig)
    csv = common.write_csv(csv_rows, common.DATA_OUT / "I3_timeline.csv")
    return {"id": fid, "title": title, "files": files, "data_csv": common.rel(csv), "n_rows": len(csv_rows)}


def render_all(paths: dict[str, Path]) -> list[dict]:
    import json

    out = []
    fns = {"I1": frontier_figure, "I2": decision_figure, "I3": timeline_figure}
    for fid, p in paths.items():
        d = json.loads(p.read_text(encoding="utf-8"))
        out.append(fns[fid](d, common.rel(p)))
    return out
