# Research Lab brief (H1, 2026-12-08). Binding for wRL-VIZ, wRL-STAT, wRL-INT, wRL-FE

Goal: a publication-quality Research Lab for **Axiom** (the CriticalPath engine; harness model id `criticalpath-v5`,
SCHEDBench v2 row `e2e`). The figures must explain Axiom's **mathematical and economic** contributions (chance
constraints, value of information, option reservations, verification budgets, persistent memory, CP-SAT scheduling
with proved bounds), not just accuracy. Every figure must survive a hostile reviewer.

Read first: `BENCHMARKS.md`, `results/RUNS_README.md`, `results/runs_ledger.json`, `bench/PREREGISTRATION.md`,
`bench/public/SCHEDBENCH_V2_PROTOCOL.md`, `results/cli_runs/PLAN.md`, `LIMITATIONS.md`, and the dataviz skill
(`C:\Users\Namya\AppData\Local\Temp\claude\bundled-skills\2.1.335\9dafba7fccf8548778a5bb739d7036b0\dataviz\SKILL.md`
and its `references/*.md`; run `scripts/validate_palette.js` on any palette you introduce).

## 1. Non-negotiable rules (from the user, verbatim intent)

1. Load every number from the underlying records (`results/runs/*/records.jsonl`, `results/schedbench_v2/**`,
   `results/cli_runs/**`, `results/public/*.json`, `results/runs_ledger.json`). **Never hardcode a plotted number.**
   Constants allowed only for: thresholds defined in a protocol (e.g. gap <= 5 %), bootstrap seeds, prices (from
   `results/runs_ledger.json` / RUNS_README section 6).
2. Every figure states: n, metric definition, unit, split, source ids (run ids / file paths), and uncertainty where
   supported (Wilson 95 % for proportions; cluster bootstrap 95 % by `source_instance` for means; exact McNemar for
   paired binary; paired bootstrap for paired differences).
3. Split labels are mandatory and visible: **held-out**, **diagnostic (items exposed during development)**, **dev**.
   A comparison on exposed items is never called a clean held-out win.
4. Model **API-equivalent cost** is never shown as money spent; actual spend was $0 (subscription quota). Label it.
5. Synthetic financial outcomes (CIB regret in $, C8 regret, risk-engine expected loss, demo project $) are
   **modeled values**: say "modeled $" in axis titles.
6. Negative results and limitations stay: e.g. C8 floor fix still 54 % accuracy; C6 accuracy tie (both 100/100);
   CIB C1/C3 ceiling; Opus/Gemini beat or tie Axiom on P1/P3; legacy JSPLib 7/40; RCPSP-SM below-BKS artifacts;
   model rows are vendor-CLI harnesses with quota stops.
7. Deterministic engine evaluations (structured input, $0) are visually and textually separated from end-to-end
   agent evaluations (text in, model in the loop). Never put them on one bar chart without a divider and labels.
8. Never synthesise item-level distributions from aggregates. If item-level data does not exist, the panel says so.
9. Pending / not-run rows (e.g. `pending: no credentials`) are shown as "not run", never as zero.

## 2. Figure list (IDs are shared by all agents; static = wRL-VIZ unless noted)

| ID | Title | Data |
| --- | --- | --- |
| F01 | CIB capability coverage, C1–C8, Wilson 95 % | `_report_floorfix/summary.json` + records; held-out and dev separately; baselines/ablations/oracle |
| F02 | C5 economic regret across all policies, cluster-bootstrap 95 % CI (modeled $) | C5 held-out records, every policy |
| F03 | C5 architectural ablation: remove VOI / option reservations / deeper planning (one-step) | C5 records; paired deltas vs Axiom |
| F04 | C5 paired per-item regret differences, regret ECDFs, representative failure cases | C5 records (per item) |
| F05 | C8 verification-policy comparison + accuracy-vs-regret Pareto scatter | C8 held-out records |
| F06 | C8 verification floor before/after (paired per item) | `criticalpath-v5` vs `criticalpath-v5-floorfix` |
| F07 | C4 calibration: predicted vs reference probability (reliability diagram, Brier) | C4 held-out records |
| F08 | SCHEDBench outcome stacks: near-optimal (feasible ∧ gap<=5 %) / feasible-suboptimal / invalid / no answer (timeout, classifier stop) / not attempted (quota) | old-80 = v2 diagnostic: e2e, legacy, all 4 model rows |
| F09 | SCHEDBench clean 44-item JSPLib paired comparison (e2e vs legacy), McNemar exact, paired gap CI | `results/schedbench_v2/heldout/*` first 100, primary set per protocol |
| F10 | SCHEDBench optimality-gap distributions, runtime distributions, quality-vs-latency scatter | v2 records + model rows' latency |
| F11 | Natural Plan, TCP, SCHEDBench comparison with input/protocol distinctions | `results/public/*.json`, `results/cli_runs/**` |
| F12 | C6 persistent-memory comparison (accuracy and latency; the accuracy tie is stated) | C6 held-out records |
| F13 | API-equivalent cost vs accuracy (model rows; Axiom $0 local compute); actual spend $0 | `results/runs_ledger.json` + cli records |
| F14 | SCHEDBench optimality certificates: proved lower bound vs makespan, proved-optimal share | v2 records (`bound`, `objective`, `proved_optimal`) |
| F15+ | Your additions that show the idea better (agents propose; H1 approves). Ideas: VOI decomposition (value of asking vs acting) per C5 item; regret-vs-complexity curves; chance-constraint validation (out-of-sample reliability vs target) from the risk engine; anytime/first-solution curves if `first_solution_s` exists. |
| I1 | Interactive cost-reliability Pareto frontier from the **actual** risk engine (`cpath.engine.chance`) — wRL-INT |
| I2 | Interactive ask/reserve/act/wait decision-boundary heatmaps from the **actual** decision engine (`cpath.engine.voi` / `policies`) — wRL-INT |
| I3 | Evidence-linked project timeline: binding constraints, zero-impact interventions, recovery actions (demo project, real engine outputs, every marker links to its evidence quote/id) — wRL-INT |

## 3. Data contract between agents

Each static figure F## writes, under `results/research_lab/`:
- `figures/F##_<slug>.{png,svg,pdf}` (PNG at 300 dpi; SVG with text as text; PDF vector; embedded metadata:
  figure id, git commit, source ids).
- `data/F##_<slug>.csv`: **one row per plotted number**, long format, columns exactly:
  `figure_id, panel, series, x, metric, value, ci_lo, ci_hi, n, unit, split, ci_method, source_ids`
  (`source_ids` = `;`-joined run ids or relative file paths; empty `ci_*` when no interval is supported).
- `manifest.json`: list of `{id, title, files, data_csv, script, sources: [{path, sha256}], split_labels, notes,
  git_commit, generated_at}`.

wRL-STAT recomputes **every row** of every `data/*.csv` independently from the raw records (its own code; must not
import wRL-VIZ code) and writes `results/research_lab/VALIDATION.md` + `validation.json` (row-level pass/fail,
tolerance 1e-9 for counts and 1e-6 relative for means; CI bounds within bootstrap Monte-Carlo tolerance stated
explicitly, or recomputed with the same seed and method spec in §4). H1 merges nothing that fails.

## 4. Statistical method spec (both wRL-VIZ and wRL-STAT implement exactly this)

- Proportions: Wilson score 95 %, z = 1.959963984540054.
- Means of per-item metrics: cluster bootstrap over `source_instance` (fall back to `item_id` if absent), B = 10,000,
  percentile interval, `numpy.random.default_rng(20261208)`, resample clusters with replacement, statistic = mean
  over all items in the resampled clusters.
- Paired differences (A − B on shared items): same cluster bootstrap on per-item differences.
- Paired binary: exact two-sided McNemar (binomial on discordant pairs), report b, c, p.
- ECDFs and distributions: raw per-item values, no smoothing unless labelled (no KDE on n < 30).
- Report n with every estimate. No p-hacking: only the tests listed per figure in FIGURES.md.

## 5. Visual style (one system across static and interactive)

- Axiom highlight = `--chart-accent #d97706` (amber; brand accent). Comparison systems = neutral greys
  (`#78716c`, `#a8a29e`, `#57534e`, `#d6d3d1`) distinguished by marker shape / texture, never by hue.
  Oracle / reference policy = dashed outline, no fill. Status colours only for status (good/warning/critical) with
  icon or label. Dark-mode variant for interactive only.
- Typography: one sans family (Inter if available, else DejaVu Sans), 8–9 pt in print, sentence-case titles that
  state the finding (any number in a title is formatted from the data, never typed), subtitle with n, split, metric, source.
- Thin marks, recessive grid, one y-axis per chart, direct labels on <= 4 series, legend otherwise, CI whiskers in
  `#44403c`. Follow dataviz anti-patterns. Paper sizes: single column 3.5 in, double 7.2 in.
- Naming: "Axiom" in figures, with "(criticalpath-v5)" in the caption once. Note: the demo project contains a
  subcontractor called "Axiom Controls" — in I3 keep the demo name unchanged and avoid ambiguity in captions.

## 6. Ownership (edit only your files; commit on your own branch; H1 merges)

| Agent | Worktree / branch | Owns |
| --- | --- | --- |
| wRL-VIZ (visualization design) | `C:/dev/wt/research-figs`, `w/research-figs` (from master) | `bench/research_lab/figures/**`, `bench/research_lab/style.py`, `bench/research_lab/common.py`, `results/research_lab/figures/**`, `results/research_lab/data/**`, `results/research_lab/manifest.json`, `FIGURES.md`, `tests/test_research_figures.py`, `Makefile` target `figures` (append only) |
| wRL-STAT (statistical validation) | `C:/dev/wt/research-stats`, `w/research-stats` (from master) | `bench/research_lab/validate/**`, `results/research_lab/VALIDATION.md`, `results/research_lab/validation.json`, `tests/test_research_validate.py`, `review/STATS_VALIDATION.md` |
| wRL-INT (interactive math viz) | `C:/dev/wt/research-int`, `w/research-int` (from w/research-lab) | `bench/research_lab/interactive/**` (exporters that call the real engines + static snapshots I1–I3 in the same style), `web/public/research/interactive/**`, `web/src/pages/research/lab/interactive/**`, `tests/test_research_interactive.py`, `web/src/pages/research/lab/interactive/*.test.tsx` |
| wRL-FE (frontend integration) | `C:/dev/wt/research-lab`, `w/research-lab` | `web/src/pages/research/**` except `lab/interactive/**`, `web/public/research/figures/**`, `web/public/research/manifest.json`, router/nav entries for Research Lab, `web/tests/**` and `web/e2e/**` for research |

Contract edits (engine code, schemas, scorers, benchmark data) are forbidden: request via H1.
Gate before handing back: `OPENBLAS_NUM_THREADS=1 C:/dev/cp-venv/Scripts/python.exe check.py` GREEN (pytest
`--basetemp` inside your worktree if temp permissions fail); web: `npm run typecheck`, `npm run lint`, `npm test`.
Never print credentials, never push, never contact external services beyond reading local files.
