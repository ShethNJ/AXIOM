## F08: SCHEDBench outcomes per system on the 80 diagnostic items, per family

![F08](results/research_lab/figures/F08_sched_outcomes.png)

Files: `results/research_lab/figures/F08_sched_outcomes.png`, `results/research_lab/figures/F08_sched_outcomes.svg`, `results/research_lab/figures/F08_sched_outcomes.pdf`; data `results/research_lab/data/F08_sched_outcomes.csv` (72 rows); script `bench/research_lab/figures/f08_sched_outcomes.py`.

**Research question.** On the same 80 SCHEDBench items, how often does each system return a near-optimal schedule, a feasible but worse one, an invalid one, no answer, or no attempt at all?

**Data source.** `results/cli_runs/agy-claude-opus-5-5-medium/p2/` (80 files); `results/cli_runs/agy-gemini-4-neon-medium/p2/` (80 files); `results/cli_runs/cc-claude-opus-5-5-medium/p2/` (80 files); `results/cli_runs/codex-gpt-6.2-sol-medium/p2/` (12 files); `results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl`; `results/schedbench_v2/diagnostic/legacy_bNone_w8_s0.jsonl`.

**Source ids (as in the CSV).** `results/cli_runs/agy-claude-opus-5-5-medium/p2`, `results/cli_runs/agy-gemini-4-neon-medium/p2`, `results/cli_runs/cc-claude-opus-5-5-medium/p2`, `results/cli_runs/codex-gpt-6.2-sol-medium/p2`, `results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl`, `results/schedbench_v2/diagnostic/legacy_bNone_w8_s0.jsonl`

**Metrics and units.** Count of items per outcome class, per benchmark family. Near-optimal = feasible under our checker and gap (makespan − BKS)/BKS ≤ 5 % (the scorer's `correct`; engine `joint`). Feasible-suboptimal = feasible, gap > 5 %. Invalid = an answer was returned but it is infeasible or unparseable. No answer = timeout (900 s) or classifier stop (`status` timeout / error). Not attempted = vendor quota stop or never sent (PLAN.md amendments 5-6). Unit: items.

**n and split.** 80 items (40 JSPLib + 40 RCPSP-SM) for every row. Model-row coverage: Gemini 4 Neon medium (Antigravity): 80 records, 0 never sent; Opus 5.5 medium (Claude Code): 80 records, 0 never sent; Opus 5.5 medium (Antigravity): 80 records, 0 never sent; GPT-6.2-Sol medium (Codex): 12 records, 68 never sent. Split labels used: *diagnostic (items exposed during development)*, *held-out*.

**Statistical method.** Counts only; no interval and no test (the rows differ in protocol and the engine rows are diagnostic). Wilson intervals for the near-optimal share are in RUNS_README section 3.1.

**Interpretation.** Axiom (5 s CP-SAT) is near-optimal on 25/40 JSPLib and 34/40 RCPSP-SM items; the legacy one-pass engine on 7/40 and 19/40. Best model rows: JSPLib Gemini 4 Neon medium (Antigravity) 6/40; RCPSP-SM Gemini 4 Neon medium (Antigravity) 28/40. Because these items were visible during engine development, this is a diagnostic comparison, not a held-out win (the held-out test is F09). Not attempted per row: Gemini 4 Neon medium (Antigravity) 0; Opus 5.5 medium (Claude Code) 0; Opus 5.5 medium (Antigravity) 32; GPT-6.2-Sol medium (Codex) 74. No answer per row: Gemini 4 Neon medium (Antigravity) 1; Opus 5.5 medium (Claude Code) 12; Opus 5.5 medium (Antigravity) 8; GPT-6.2-Sol medium (Codex) 0.

**Limitations.** Engine rows are diagnostic (items exposed during development). Model rows are vendor-CLI agent harnesses at medium effort with requested (not observed) model ids; two rows are incomplete because of quota and are not comparable to the full rows. Our checker is not the paper's verifier. RCPSP-SM feasibility is for the text, and below-BKS makespans are rendering artifacts counted as near-optimal by the scorer: Axiom (CP-SAT, 5 s): schedbench-1024, schedbench-1050, schedbench-388; Legacy engine (one-pass heuristic): schedbench-1024, schedbench-388; Gemini 4 Neon medium (Antigravity): schedbench-1024, schedbench-1050, schedbench-388; Opus 5.5 medium (Claude Code): schedbench-1024, schedbench-1050, schedbench-388; Opus 5.5 medium (Antigravity): schedbench-1024, schedbench-1050; GPT-6.2-Sol medium (Codex): schedbench-1024.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F08`
