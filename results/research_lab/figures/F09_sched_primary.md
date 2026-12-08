## F09: SCHEDBench v2 held-out primary test: Axiom vs legacy on 44 unexposed JSPLib items

![F09](results/research_lab/figures/F09_sched_primary.png)

Files: `results/research_lab/figures/F09_sched_primary.png`, `results/research_lab/figures/F09_sched_primary.svg`, `results/research_lab/figures/F09_sched_primary.pdf`; data `results/research_lab/data/F09_sched_primary.csv` (118 rows); script `bench/research_lab/figures/f09_sched_primary.py`.

**Research question.** On fresh held-out SCHEDBench items, does Axiom's CP-SAT engine (5 s) produce near-optimal JSPLib schedules more often than the legacy one-pass heuristic on the same items (pre-registered primary test, protocol A1.7 with Amendment 3)?

**Data source.** `results/schedbench_v2/heldout/e2e_b5.0_w8_s0.jsonl`; `results/schedbench_v2/heldout/legacy_bNone_w8_s0.jsonl`; `results/schedbench_v2/heldout/summary_first100_b5_s0.json`.

**Source ids (as in the CSV).** `results/schedbench_v2/heldout/e2e_b5.0_w8_s0.jsonl`, `results/schedbench_v2/heldout/legacy_bNone_w8_s0.jsonl`

**Metrics and units.** Near-optimal (`joint`) = feasible under our checker and gap (makespan − BKS)/BKS ≤ 5 %; gap per item as a fraction of BKS (plotted in %); paired gap difference = mean over items where both are feasible of gap(Axiom) − gap(legacy), in percentage points.

**n and split.** Primary: the 27/44 split denominator, i.e. the unexposed JSPLib items among the first 100 held-out records in run order. Secondary: all 51 JSPLib items (including 7 exposed to the engine during development) and 49 RCPSP-SM items. Split labels used: *held-out*.

**Statistical method.** Exact two-sided McNemar on the paired near-optimal indicator (b = Axiom only, c = legacy only). Wilson 95 % for each share (CSV). Paired gap difference with the brief's cluster bootstrap (cluster = item id; v2 records carry no source_instance and each source instance has one rendering), B = 10,000, seed 20261208. The protocol's own primary interval is family-clustered (B = 2000, seed 0) and is quoted from summary_first100_b5_s0.json, not recomputed: [-24.5, -17.7] points.

**Interpretation.** Axiom is near-optimal on 27/44 primary items vs 2/44 for legacy (b = 25, c = 0, exact McNemar p = 5.96e-08; the protocol summary reports p = 5.96e-08). The mean paired gap difference is -21.8 points [-23.7, -19.7]; both this interval and the protocol's family-clustered one lie below 0, so the pre-registered H1 rule is met on this reduced sample. Secondary, descriptive: all JSPLib 28/51 vs 2/51 (difference -22.0 points); RCPSP-SM 41/49 vs 29/49 (difference -4.9 points).

**Limitations.** Reduced sample: 44 of the 110 planned primary items (Amendment 3: run stopped at the user's request; items after the first 100 are not analysed). Our checker, not the paper's verifier. The held-out split is fresh for the engine, not for the parsers. RCPSP-SM rows are descriptive and text-feasible only; below-BKS items: schedbench-28, schedbench-127, schedbench-330, schedbench-417, schedbench-430 (below a proven optimum: schedbench-127, schedbench-417). Budgets 1/30/60 s and seeds 1-2 were not run.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F09`
