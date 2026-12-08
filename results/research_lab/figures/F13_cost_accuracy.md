## F13: API-equivalent cost vs accuracy (actual spend $0)

![F13](results/research_lab/figures/F13_cost_accuracy.png)

Files: `results/research_lab/figures/F13_cost_accuracy.png`, `results/research_lab/figures/F13_cost_accuracy.svg`, `results/research_lab/figures/F13_cost_accuracy.pdf`; data `results/research_lab/data/F13_cost_accuracy.csv` (42 rows); script `bench/research_lab/figures/f13_cost_accuracy.py`.

**Research question.** What would the model rows cost at API list prices for the accuracy they reach, next to Axiom's local-CPU runs?

**Data source.** `results/runs_ledger.json`; `results/cli_runs/sample.json`; `results/cli_runs/agy-claude-opus-5-5-medium/p2/` (80 files); `results/cli_runs/agy-gemini-4-neon-medium/p2/` (80 files); `results/cli_runs/agy/cib-c1/` (20 files); `results/cli_runs/agy/cib-c3/` (20 files); `results/cli_runs/agy/p1/` (30 files); `results/cli_runs/agy/p3/` (30 files); `results/cli_runs/cc-claude-opus-5-5-medium/p2/` (80 files); `results/cli_runs/claude/cib-c1/` (20 files); `results/cli_runs/claude/cib-c3/` (20 files); `results/cli_runs/claude/p1/` (30 files); `results/cli_runs/claude/p3/` (30 files); `results/cli_runs/codex-gpt-6.2-sol-medium/p2/` (12 files); `results/cli_runs/codex/cib-c1/` (20 files); `results/cli_runs/codex/cib-c3/` (20 files); `results/cli_runs/codex/p1/` (30 files); `results/cli_runs/codex/p3/` (30 files); `results/public/natural_plan_calendar_parser_solver.json`; `results/public/tcp_gold_structure_diagnostic.json`; `results/runs/20261206T170831Z-cib-c1-heldout-run-92554c/records.jsonl`; `results/runs/20261206T170935Z-cib-c3-heldout-run-d6930b/records.jsonl`; `results/runs/_report_floorfix/summary.json`; `results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl`.

**Source ids (as in the CSV).** `20261206T170831Z-cib-c1-heldout-run-92554c`, `20261206T170935Z-cib-c3-heldout-run-d6930b`, `results/cli_runs/agy-claude-opus-5-5-medium/p2`, `results/cli_runs/agy-gemini-4-neon-medium/p2`, `results/cli_runs/agy/cib-c1`, `results/cli_runs/agy/cib-c3`, `results/cli_runs/agy/p1`, `results/cli_runs/agy/p3`, `results/cli_runs/cc-claude-opus-5-5-medium/p2`, `results/cli_runs/claude/cib-c1`, `results/cli_runs/claude/cib-c3`, `results/cli_runs/claude/p1`, `results/cli_runs/claude/p3`, `results/cli_runs/codex-gpt-6.2-sol-medium/p2`, `results/cli_runs/codex/cib-c1`, `results/cli_runs/codex/cib-c3`, `results/cli_runs/codex/p1`, `results/cli_runs/codex/p3`, `results/public/natural_plan_calendar_parser_solver.json`, `results/public/tcp_gold_structure_diagnostic.json`, `results/runs_ledger.json`, `results/schedbench_v2/diagnostic/e2e`

**Metrics and units.** y: share of attempted items correct (official / pre-registered scorer per suite). x: API-equivalent USD per attempted item = ledger cost (tokens × public list price, RUNS_README section 6) / attempted items. API-equivalent cost is not money spent: actual spend was $0.

**n and split.** P3 and P1 30 items, CIB C1 and C3 20 items (held-out samples, sample.json); P2 80 items (diagnostic split), model rows counted on attempted items. Split labels used: *diagnostic (items exposed during development)*, *held-out*.

**Statistical method.** Wilson score 95 % for shares; costs are point values (measured or allocated, as labelled in the CSV unit). No tests.

**Interpretation.** Model rows range from $0.023 to $1.26 API-equivalent per attempted item (total $233.55 for the rows shown); none of it was spent. Accuracy and cost are not ordered: on P1/P3 cheap rows tie or beat expensive ones, and on C1/C3 every row is at ceiling.

**Limitations.** Third-party prices for non-Anthropic models; Claude cache-write price uncertain (5 min used); Opus batched costs are allocated; timed-out P2 items without usage records are excluded (cost is a lower bound); agent-harness overhead inflates input tokens. Axiom C1/C3 and P1 rows read structured input, so they are not like-for-like accuracy comparisons.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F13`
