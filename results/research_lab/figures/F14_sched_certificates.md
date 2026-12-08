## F14: SCHEDBench optimality certificates: proved lower bound vs makespan

![F14](results/research_lab/figures/F14_sched_certificates.png)

Files: `results/research_lab/figures/F14_sched_certificates.png`, `results/research_lab/figures/F14_sched_certificates.svg`, `results/research_lab/figures/F14_sched_certificates.pdf`; data `results/research_lab/data/F14_sched_certificates.csv` (384 rows); script `bench/research_lab/figures/f14_sched_certificates.py`.

**Research question.** Beyond hitting a 5 % target, can Axiom prove how good its schedules are? How often is a returned schedule proved optimal, and how tight is the proved bound otherwise?

**Data source.** `results/public/schedbench_jsp_parser_dispatch.json`; `results/public/schedbench_rcpsp_sm_parser_sgs.json`; `results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl`; `results/schedbench_v2/heldout/e2e_b5.0_w8_s0.jsonl`; `results/schedbench_v2/heldout/legacy_bNone_w8_s0.jsonl`.

**Source ids (as in the CSV).** `results/public`, `results/schedbench_v2/diagnostic/e2e_b5.0_w8_s0.jsonl`, `results/schedbench_v2/heldout/e2e_b5.0_w8_s0.jsonl`

**Metrics and units.** Per item: CP-SAT proved lower bound (`bound`) and returned makespan, each divided by the BKS (ratio); `proved_optimal` (bound = makespan); `gap_proven` = (makespan − bound)/makespan (fraction, plotted in %). BKS read from results/public/schedbench_*.json and joined on instance id; the join is checked against every record's `gap` in code.

**n and split.** Held-out first 100 (Amendment 3): JSPLib and RCPSP-SM as counted per panel; diagnostic 80 (40 + 40). Split labels used: *diagnostic (items exposed during development)*, *held-out*.

**Statistical method.** Wilson score 95 % for the proved-optimal share. Raw per-item intervals and ECDFs, no smoothing. No test.

**Interpretation.** 49/100 held-out schedules are proved optimal for the parsed text (JSPLib 15/51, RCPSP-SM 34/49; diagnostic JSPLib 11/40, RCPSP-SM 31/40). Median proved gap: JSPLib heldout 11.4 %; RCPSP-SM heldout 0.0 %; JSPLib diagnostic 8.1 %; RCPSP-SM diagnostic 0.0 %. A proved bound is information a heuristic or a language model does not return: it says how much improvement is still possible without knowing the BKS.

**Limitations.** Optimality and bounds are for the text as parsed; for RCPSP-SM the text can omit precedence arcs, so a proved text optimum can lie below the source optimum. Held-out below-BKS items: JSPLib: none; RCPSP-SM: schedbench-28, schedbench-417 (below a proven optimum), schedbench-330, schedbench-127 (below a proven optimum), schedbench-430. Budget fixed at 5 s; longer budgets were not run on held-out. JSPLib BKS are best known, not all proven.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F14`
