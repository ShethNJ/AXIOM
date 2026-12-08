## F05: C8 verification policies: modeled $ regret, accuracy and floor compliance (held-out)

![F05](results/research_lab/figures/F05_c8_policies.png)

Files: `results/research_lab/figures/F05_c8_policies.png`, `results/research_lab/figures/F05_c8_policies.svg`, `results/research_lab/figures/F05_c8_policies.pdf`; data `results/research_lab/data/F05_c8_policies.csv` (46 rows); script `bench/research_lab/figures/f05_c8_policies.py`.

**Research question.** Under a fixed verification budget, does Axiom's decision-aware allocation (with and without the mandatory-verification floor fix) pick checks that lose less modeled money than heuristic policies, and how often is its selection fully correct?

**Data source.** `results/runs/20261206T182212Z-cib-c8-heldout-run-e202f7/records.jsonl`; `results/runs/20261206T185128Z-cib-c8-heldout-run-2a9199/records.jsonl`; `results/runs/_report_floorfix/summary.json`.

**Source ids (as in the CSV).** `20261206T182212Z-cib-c8-heldout-run-e202f7`, `20261206T185128Z-cib-c8-heldout-run-2a9199`

**Metrics and units.** regret_usd = E_true[loss(selection with floor enforced at execution)] − E_true[loss(gold)], modeled $ per item (synthetic worlds). Fully correct = within budget, floor met, stated regret ≤ $1 (share of items). Floor violated = metrics.mandatory_violation > 0 (share of items). PREREGISTRATION Amendment 3, A3.4.

**n and split.** Held-out, n = 150 items per policy (same items for every row); ablation-exact-per-fact has 7 refusals with no regret. Split labels used: *held-out*.

**Statistical method.** Mean regret with the cluster bootstrap (clusters = source_instance = item); Wilson 95 % for the two shares. Descriptive only: the pre-registered paired H4 test is not re-run here (F06 covers the paired floor-fix comparison).

**Interpretation.** Axiom + floor fix: fully correct 81/150 (54 %), mean regret $68.92 [42.92, 102.09], floor violations 0/150. The original composition (row a): fully correct 14/150 (9.3 %), regret $60.24 [34.93, 92.79], floor violations 110/150 — it mostly fails on compliance, not on money. Baselines lose $224–$289 per item on average; verify-nothing is fully correct on 70/150 items but loses $289.09. The floor costs money: allocate-only (no floor) has regret $57.70 with floor violations 113/150, and exact per-fact search $45.88.

**Limitations.** Accuracy after the floor fix is still only 81/150 (54 %): per-fact valuation misses joint-information interactions that the gold enumerates. Synthetic data; the gold and the policies share the stated model (misspecified items excepted). The floor fix was made from dev findings after row (a)'s held-out result existed in the repository (Amendment 6). No direct-model row (n/a).

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F05`
