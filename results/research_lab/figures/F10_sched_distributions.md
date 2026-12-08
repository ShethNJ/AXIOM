## F10: SCHEDBench gap and runtime distributions per system, 80 diagnostic items

![F10](results/research_lab/figures/F10_sched_distributions.png)

Files: `results/research_lab/figures/F10_sched_distributions.png`, `results/research_lab/figures/F10_sched_distributions.svg`, `results/research_lab/figures/F10_sched_distributions.pdf`; data `results/research_lab/data/F10_sched_distributions.csv` (614 rows); script `bench/research_lab/figures/f10_sched_distributions.py`.

**Research question.** Beyond the 5 % pass mark, how far from the best-known solution are the schedules each system returns, and how long does each system take per item?

**Data source.** `results/cli_runs/agy-claude-opus-5-5-medium/p2/` (80 files); `results/cli_runs/agy-gemini-4-neon-medium/p2/` (80 files); `results/cli_runs/cc-claude-opus-5-5-medium/p2/` (80 files); `results/cli_runs/codex-gpt-6.2-sol-medium/p2/` (12 files); `results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl`; `results/schedbench_v2/diagnostic/legacy_bNone_w8_s0.jsonl`.

**Source ids (as in the CSV).** `results/cli_runs/agy-claude-opus-5-5-medium/p2`, `results/cli_runs/agy-gemini-4-neon-medium/p2`, `results/cli_runs/cc-claude-opus-5-5-medium/p2`, `results/cli_runs/codex-gpt-6.2-sol-medium/p2`, `results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl`, `results/schedbench_v2/diagnostic/legacy_bNone_w8_s0.jsonl`

**Metrics and units.** Gap = (makespan − BKS)/BKS on feasible outputs only (fraction; plotted in %, symmetric-log axis with a linear range of ±1 %). Runtime: engine `wall_s` (includes parsing and the 5 s solver budget) or the CLI wrapper's `latency_s` for model rows, in seconds. Unit per CSV row.

**n and split.** Feasible outputs per system and family: Axiom (CP-SAT, 5 s): JSPLib 40, RCPSP-SM 40; Legacy engine: JSPLib 40, RCPSP-SM 40; Gemini 4 Neon medium (AGY): JSPLib 39, RCPSP-SM 37; Opus 5.5 medium (Claude Code): JSPLib 19, RCPSP-SM 29; Opus 5.5 medium (AGY): JSPLib 6, RCPSP-SM 13; GPT-6.2-Sol medium (Codex): JSPLib 0, RCPSP-SM 4. Runtime n per system as in the CSV (`median_runtime_s` rows carry n). Split labels used: *diagnostic (items exposed during development)*, *held-out*.

**Statistical method.** Raw per-item ECDFs and strip plots; medians are plain sample medians. No interval and no test (engine rows are diagnostic and the rows differ in protocol).

**Interpretation.** Axiom's median gap on its feasible outputs is JSPLib 3.5 %, RCPSP-SM 0.0 %. Median runtime: Axiom JSPLib 5.1 s (n=40), RCPSP-SM 0.7 s (n=40); legacy JSPLib 0.0 s (n=40), RCPSP-SM 0.4 s (n=40); Gemini 4 Neon medium JSPLib 337.9 s (n=40), RCPSP-SM 318.4 s (n=39); Opus 5.5 medium via Antigravity JSPLib 281.0 s (n=24), RCPSP-SM 245.3 s (n=16). The ECDFs show where the 5 % pass mark cuts each distribution: the model rows' feasible answers have long right tails.

**Limitations.** Diagnostic items for the engine (exposed during development). The ECDF of a row covers only its feasible outputs, so rows with many invalid or missing answers (F08) look better here than their pass rate. The Claude Code row has no per-item latency (records' latency_s is null; the ledger holds only aggregates, which are not turned into item values). Timed-out items have no latency and are not plotted. Engine wall clock is on one 16-core machine with 8 workers; model latency includes vendor queueing.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F10`
