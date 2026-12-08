## F16: SCHEDBench gap vs instance size: Axiom vs legacy engine

![F16](results/research_lab/figures/F16_sched_size.png)

Files: `results/research_lab/figures/F16_sched_size.png`, `results/research_lab/figures/F16_sched_size.svg`, `results/research_lab/figures/F16_sched_size.pdf`; data `results/research_lab/data/F16_sched_size.csv` (328 rows); script `bench/research_lab/figures/f16_sched_size.py`.

**Research question.** Does Axiom's advantage over the legacy engine depend on instance size, and where does the 5 s CP-SAT budget start to fall short of near-optimal?

**Data source.** `results/public/schedbench_jsp_parser_dispatch.json`; `results/public/schedbench_rcpsp_sm_parser_sgs.json`; `results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl`; `results/schedbench_v2/diagnostic/legacy_bNone_w8_s0.jsonl`; `results/schedbench_v2/heldout/e2e_b5.0_w8_s0.jsonl`; `results/schedbench_v2/heldout/legacy_bNone_w8_s0.jsonl`.

**Source ids (as in the CSV).** `results/public`, `results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl`, `results/schedbench_v2/diagnostic/legacy_bNone_w8_s0.jsonl`, `results/schedbench_v2/heldout/e2e_b5.0_w8_s0.jsonl`, `results/schedbench_v2/heldout/legacy_bNone_w8_s0.jsonl`

**Metrics and units.** Gap = (makespan − BKS)/BKS per item (plotted in %); near-optimal = feasible and gap ≤ 5 %. JSPLib size = jobs × machines from results/public/schedbench_jsp_parser_dispatch.json `size`; RCPSP-SM class j30/j60/j90/j120 from the v2 `family` field, checked against the public `source_instance` prefix.

**n and split.** Held-out first 100 (Amendment 3; JSPLib and RCPSP-SM counts per class printed under panel B) and the 80 diagnostic items; legacy paired on the same items. Split labels used: *diagnostic (items exposed during development)*, *held-out*.

**Statistical method.** Raw per-item paired points (A). Near-optimal share per size class with Wilson score 95 % intervals (B). The JSPLib class edges (200 and 400 operations) are fixed category definitions. No trend test.

**Interpretation.** Held-out near-optimal by JSPLib size class: ≤ 200 ops: Axiom 12/13 vs legacy 0/13; 201–400 ops: Axiom 11/17 vs legacy 0/17; > 400 ops: Axiom 5/21 vs legacy 2/21. Median gap: ≤ 200 ops: Axiom 0.0 % vs legacy 21.8 %; 201–400 ops: Axiom 4.1 % vs legacy 28.0 %; > 400 ops: Axiom 9.8 % vs legacy 34.1 %. RCPSP-SM: j30: Axiom 12/12 vs legacy 9/12; j60: Axiom 11/11 vs legacy 9/11; j90: Axiom 11/11 vs legacy 10/11; j120: Axiom 7/15 vs legacy 1/15; median gap j30: Axiom 0.0 % vs legacy 0.8 %; j60: Axiom 0.0 % vs legacy 0.0 %; j90: Axiom 0.0 % vs legacy 0.0 %; j120: Axiom 5.4 % vs legacy 16.7 %. Axiom median gap at or below legacy in every class: holds.

**Limitations.** Classes are small (about 10–20 items each), so the Wilson intervals overlap between neighbouring classes; size is confounded with benchmark source (e.g. dmu and ta dominate the largest JSPLib class). One budget (5 s) only. Diagnostic items were exposed during engine development.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F16`
