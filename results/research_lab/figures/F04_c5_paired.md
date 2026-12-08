## F04: C5 per-item regret: ECDFs, paired differences and worst Axiom items (modeled $)

![F04](results/research_lab/figures/F04_c5_paired.png)

Files: `results/research_lab/figures/F04_c5_paired.png`, `results/research_lab/figures/F04_c5_paired.svg`, `results/research_lab/figures/F04_c5_paired.pdf`; data `results/research_lab/data/F04_c5_paired.csv` (923 rows); script `bench/research_lab/figures/f04_c5_paired.py`.

**Research question.** Where does Axiom's C5 regret come from item by item, and is it detectably lower than the independent greedy one-step baseline?

**Data source.** `results/runs/20261206T171415Z-cib-c5-heldout-run-a45263/records.jsonl`; `results/runs/20261206T171415Z-cib-c5-heldout-run-b242c8/records.jsonl`; `results/runs/20261206T171415Z-cib-c5-heldout-run-d63833/records.jsonl`; `results/runs/20261206T171415Z-cib-c5-heldout-run-dea2ef/records.jsonl`; `results/runs/20261206T171415Z-cib-c5-heldout-run-e0ec1f/records.jsonl`; `results/runs/20261206T171415Z-cib-c5-heldout-run-f473ba/records.jsonl`; `results/runs/20261206T173608Z-cib-c5-heldout-run-2227f2/records.jsonl`; `results/runs/_report_floorfix/summary.json`.

**Source ids (as in the CSV).** `20261206T171415Z-cib-c5-heldout-run-a45263`, `20261206T171415Z-cib-c5-heldout-run-b242c8`, `20261206T171415Z-cib-c5-heldout-run-d63833`, `20261206T171415Z-cib-c5-heldout-run-dea2ef`, `20261206T171415Z-cib-c5-heldout-run-e0ec1f`, `20261206T171415Z-cib-c5-heldout-run-f473ba`, `20261206T173608Z-cib-c5-heldout-run-2227f2`

**Metrics and units.** Per-item `metrics.regret_usd` (modeled $, mean over 200 common-random-number worlds per item); paired difference comparator − Axiom per item; fully correct (`verdict == pass`).

**n and split.** Held-out n = 150 items for every series. Split labels used: *held-out*.

**Statistical method.** Raw per-item ECDFs (no smoothing). Paired cluster bootstrap 95 % CI by source_instance (B = 10,000, seed 20261208) of the mean per-item difference; exact two-sided McNemar on fully correct (b = Axiom only correct). Symlog axes are linear within ±$10.

**Interpretation.** Axiom's regret is exactly $0 on 136/150 held-out items (greedy one-step: 99/150). Greedy minus Axiom is +$135 [−$105, +$312]; the CI includes 0, so on mean regret there is no detectable advantage for Axiom over the independent greedy baseline (H2 not supported against this comparator), although greedy is fully correct less often (McNemar b = 37, c = 0, p = 1.5e-11); greedy loses more on 41 items and less on 2. The largest Axiom losses are c5-heldout-0093, c5-heldout-0037, c5-heldout-0028, c5-heldout-0062, c5-heldout-0007 (88 % of the total); c5-heldout-0093 alone is 71 % ($14,140 vs greedy $153). The two-step policy equals Axiom on every item: +$0 [+$0, +$0], McNemar b = 0, c = 0, p = 1.

**Limitations.** Synthetic worlds; modeled $. Mean regret is fragile because a single item dominates. The policy receives benchmark-computed posterior marginals (SCI-16). No multiplicity correction (SCI-13).

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F04`
