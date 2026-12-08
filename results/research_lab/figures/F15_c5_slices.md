## F15: C5 regret by case-mix slice and instance complexity (modeled $)

![F15](results/research_lab/figures/F15_c5_slices.png)

Files: `results/research_lab/figures/F15_c5_slices.png`, `results/research_lab/figures/F15_c5_slices.svg`, `results/research_lab/figures/F15_c5_slices.pdf`; data `results/research_lab/data/F15_c5_slices.csv` (42 rows); script `bench/research_lab/figures/f15_c5_slices.py`.

**Research question.** On which kinds of C5 items does Axiom lose money, and does its advantage over the greedy baseline and the no-VOI ablation depend on the case mix or instance size?

**Data source.** `results/runs/20261206T171415Z-cib-c5-heldout-run-a45263/records.jsonl`; `results/runs/20261206T171415Z-cib-c5-heldout-run-b242c8/records.jsonl`; `results/runs/20261206T171415Z-cib-c5-heldout-run-f473ba/records.jsonl`; `results/runs/20261206T173608Z-cib-c5-heldout-run-2227f2/records.jsonl`; `results/runs/_report_floorfix/summary.json`.

**Source ids (as in the CSV).** `20261206T171415Z-cib-c5-heldout-run-a45263`, `20261206T171415Z-cib-c5-heldout-run-b242c8`, `20261206T171415Z-cib-c5-heldout-run-f473ba`, `20261206T173608Z-cib-c5-heldout-run-2227f2`

**Metrics and units.** Mean of per-item `metrics.regret_usd` (modeled $) within each slice. Slices: preregistered case-mix tags (computed from hidden answers, used only for slicing) and the `complexity` fields n_questions, n_levers, n_epochs.

**n and split.** Held-out n = 150 items in all; per tag: misspecified-prior 44; reservation-available 133; greedy-info-acquisition-suboptimal 51; unresolvable-uncertainty 40; shifted-correlation 19; per complexity level: 2 questions 68; 3 questions 82; 2 levers 34; 3 levers 60; 4 levers 56; 4 decision epochs 57; 5 decision epochs 58; 6 decision epochs 35. Split labels used: *held-out*.

**Statistical method.** Cluster bootstrap 95 % CI by source_instance (B = 10,000, seed 20261208) per system and slice. Descriptive: no hypothesis test (only the reservation-available slice is preregistered for a paired test, shown in F03).

**Interpretation.** Axiom's highest slice mean is 'greedy-info-acquisition-suboptimal' ($393 [$63, $990], n = 51); its largest single loss, c5-heldout-0093, carries the tags reservation-available, greedy-info-acquisition-suboptimal, unresolvable-uncertainty. Greedy one-step loses most on 'greedy-info-acquisition-suboptimal' ($792, n = 51; Axiom $393 there), which is the slice defined by greedy's own losses. Over all items Axiom's mean is $134.

**Limitations.** Slices overlap and are small; intervals are wide and no comparison between slices is tested. The greedy-info-acquisition-suboptimal tag is defined by the greedy baseline's loss, so it favours other policies by construction. Synthetic worlds, modeled $. SCI-16 (posterior marginals provided by the benchmark) applies.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F15`
