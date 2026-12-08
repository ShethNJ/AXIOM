## F11: Natural Plan, TCP and SCHEDBench: engine pipelines vs model rows

![F11](results/research_lab/figures/F11_public_benchmarks.png)

Files: `results/research_lab/figures/F11_public_benchmarks.png`, `results/research_lab/figures/F11_public_benchmarks.svg`, `results/research_lab/figures/F11_public_benchmarks.pdf`; data `results/research_lab/data/F11_public_benchmarks.csv` (26 rows); script `bench/research_lab/figures/f11_public_benchmarks.py`.

**Research question.** How do Axiom's deterministic pipelines compare with frontier models answering end to end on the public benchmarks, and which differences are protocol rather than capability?

**Data source.** `results/cli_runs/sample.json`; `results/cli_runs/summary.json`; `results/cli_runs/agy-claude-opus-5-5-medium/p2/` (80 files); `results/cli_runs/agy-gemini-4-neon-medium/p2/` (80 files); `results/cli_runs/agy/p1/` (30 files); `results/cli_runs/agy/p3/` (30 files); `results/cli_runs/cc-claude-opus-5-5-medium/p2/` (80 files); `results/cli_runs/claude/p1/` (30 files); `results/cli_runs/claude/p3/` (30 files); `results/cli_runs/codex-gpt-6.2-sol-medium/p2/` (12 files); `results/cli_runs/codex/p1/` (30 files); `results/cli_runs/codex/p3/` (30 files); `results/public/natural_plan_calendar_parser_solver.json`; `results/public/tcp_gold_structure_diagnostic.json`; `results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl`; `results/schedbench_v2/diagnostic/legacy_bNone_w8_s0.jsonl`.

**Source ids (as in the CSV).** `results/cli_runs/agy-claude-opus-5-5-medium/p2`, `results/cli_runs/agy-gemini-4-neon-medium/p2`, `results/cli_runs/agy/p1`, `results/cli_runs/agy/p3`, `results/cli_runs/cc-claude-opus-5-5-medium/p2`, `results/cli_runs/claude/p1`, `results/cli_runs/claude/p3`, `results/cli_runs/codex-gpt-6.2-sol-medium/p2`, `results/cli_runs/codex/p1`, `results/cli_runs/codex/p3`, `results/cli_runs/summary.json`, `results/public/natural_plan_calendar_parser_solver.json`, `results/public/tcp_gold_structure_diagnostic.json`, `results/schedbench_v2/diagnostic/e2e`, `results/schedbench_v2/diagnostic/legacy`

**Metrics and units.** Share of items correct (official / pre-registered scorer). P3: official exact match of the slot. P1: our ISO-stamp extractor (SCI-3). P2: joint = feasible under our checker and gap to BKS <= 5 %. Unit: share of items.

**n and split.** P3 and P1: 30 held-out items each (sample.json); the Axiom pipelines are also shown on all their held-out items. P2: the 80 old P2 items (SCHEDBench v2 diagnostic split); model rows count attempted items only. Split labels used: *diagnostic (items exposed during development)*, *held-out*.

**Statistical method.** Wilson score 95 % per row. No tests: the samples (n = 30) cannot detect differences below about ±17 points.

**Interpretation.** On P3 the best model row (Claude Opus 5.5 (Claude Code, batched) 28/30) ties or beats the template parser (28/30); on P1 Claude Opus 5.5 (Claude Code, batched) 23/30 is above the gold-structure diagnostic (21/30), which is not an end-to-end score. On SCHEDBench Axiom's e2e engine gets 59/80 against Gemini 4 Neon medium (Antigravity CLI) 34/80, but those items were exposed during engine development: a diagnostic, not a held-out win (the held-out comparison is F09).

**Limitations.** Model rows are vendor-CLI agent harnesses with requested (not observed) model ids; the Claude P1/P3 row was batched with file access (SCI-4); two P2 model rows stopped on quota. The P1 engine row is a gold-structure upper bound. Our P1 extractor and P2 checker are not the papers' official verifiers. Post hoc scores were defined after seeing results.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F11`
