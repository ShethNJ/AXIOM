## F07: C4 calibration: claimed vs exact P(on time), reliability diagram and Brier score (held-out)

![F07](results/research_lab/figures/F07_c4_calibration.png)

Files: `results/research_lab/figures/F07_c4_calibration.png`, `results/research_lab/figures/F07_c4_calibration.svg`, `results/research_lab/figures/F07_c4_calibration.pdf`; data `results/research_lab/data/F07_c4_calibration.csv` (520 rows); script `bench/research_lab/figures/f07_c4_calibration.py`.

**Research question.** When Axiom accepts a chance-constrained recovery plan, is the probability it claims (a one-sided validated Monte Carlo estimate) close to the exact probability, and calibrated against outcomes?

**Data source.** `results/runs/20261206T171056Z-cib-c4-heldout-run-92554c/records.jsonl`; `results/runs/_report_floorfix/summary.json`.

**Source ids (as in the CSV).** `20261206T171056Z-cib-c4-heldout-run-92554c`

**Metrics and units.** Claimed P = metrics.p_pred; exact P = metrics.p_exact (exact enumeration under the stated model); realised = 1 if the plan was on time in one seeded world. MAE = mean |claimed − exact|. Brier = mean (claimed − realised)². Unit: probability.

**n and split.** Held-out C4, 150 items; accepted-plan subsets: Axiom 102, v3 150, oracle 105. Split labels used: *held-out*.

**Statistical method.** Raw per-item scatter (no smoothing); reliability diagram with ten equal-width bins of claimed P and a Wilson 95 % interval on the observed on-time share in each bin; Brier and MAE as plain means. No test.

**Interpretation.** Axiom's claimed P is within 0.0013 of the exact P on average (claims range from 0.809); its Brier score 0.0364 equals the oracle's 0.0364 on its own subset (with exact P in place of the claim it would be 0.0366). v3 claims P = 1 for every plan; the exact P of its plans goes down to 0.073 (MAE 0.456, Brier 0.4333; realised share 0.567).

**Limitations.** Subsets differ by system (SCI-17): most C4 items are generated so that the nominal plan fails, so v3's miscalibration restates the design — a sanity demonstration, not a contest. Realised outcomes are one world per item, so bins are coarse; almost all of Axiom's claims fall in the top bins. Probabilities are modelled (synthetic priors), not forecasts.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F07`
