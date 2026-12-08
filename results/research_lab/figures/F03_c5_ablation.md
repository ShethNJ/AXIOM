## F03: C5 architectural ablation: paired regret and fully-correct differences vs Axiom

![F03](results/research_lab/figures/F03_c5_ablation.png)

Files: `results/research_lab/figures/F03_c5_ablation.png`, `results/research_lab/figures/F03_c5_ablation.svg`, `results/research_lab/figures/F03_c5_ablation.pdf`; data `results/research_lab/data/F03_c5_ablation.csv` (15 rows); script `bench/research_lab/figures/f03_c5_ablation.py`.

**Research question.** Which of Axiom's decision mechanisms matter on C5: value-of-information questions, option reservations, or the two-step lookahead?

**Data source.** `results/runs/20261206T171415Z-cib-c5-heldout-run-8e3376/records.jsonl`; `results/runs/20261206T171415Z-cib-c5-heldout-run-a45263/records.jsonl`; `results/runs/20261206T171415Z-cib-c5-heldout-run-d47a44/records.jsonl`; `results/runs/20261206T171415Z-cib-c5-heldout-run-f473ba/records.jsonl`; `results/runs/20261206T173608Z-cib-c5-heldout-run-2227f2/records.jsonl`; `results/runs/_report_floorfix/summary.json`.

**Source ids (as in the CSV).** `20261206T171415Z-cib-c5-heldout-run-8e3376`, `20261206T171415Z-cib-c5-heldout-run-a45263`, `20261206T171415Z-cib-c5-heldout-run-d47a44`, `20261206T171415Z-cib-c5-heldout-run-f473ba`, `20261206T173608Z-cib-c5-heldout-run-2227f2`

**Metrics and units.** Per item, regret(ablation) − regret(Axiom) in modeled $ (`metrics.regret_usd`, each item's mean over 200 common-random-number worlds), averaged over shared items; and fully correct (`verdict == pass`: regret ≤ $1, no illegal action, no policy error) as a paired binary outcome.

**n and split.** Held-out n = 150 items per comparison; preregistered slice 'reservation-available' n = 133. Split labels used: *held-out*.

**Statistical method.** Paired cluster bootstrap 95 % CI by source_instance (B = 10,000, seed 20261208) on per-item regret differences; exact two-sided McNemar on fully correct (b = Axiom only correct, c = ablation only correct). These are the preregistered H2/H3 comparisons (PREREGISTRATION v2.4); no other test.

**Interpretation.** Removing value of information costs +$354 [+$162, +$578] per item (CI excludes 0; slice +$399 [+$190, +$655] (n = 133)); McNemar b = 32, c = 0, p = 4.7e-10. Removing option reservations costs +$362 [+$155, +$607] (CI excludes 0; slice +$408 [+$172, +$684] (n = 133)); McNemar b = 23, c = 0, p = 2.4e-07, so H3 is supported on this synthetic track. Removing the two-step lookahead costs +$38 [+$3, +$86] (CI excludes 0); McNemar b = 4, c = 0, p = 0.12: a small effect, suggestive only without a multiplicity correction.

**Limitations.** Synthetic worlds and modeled $. No correction for multiplicity across the preregistered tests (SCI-13). The policy receives benchmark-computed posterior marginals (SCI-16). The comparisons are ablations of the same production rule, not independent systems.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F03`
