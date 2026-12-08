## F06: C8 verification floor before / after the fix, paired per item (held-out)

![F06](results/research_lab/figures/F06_c8_floor_fix.png)

Files: `results/research_lab/figures/F06_c8_floor_fix.png`, `results/research_lab/figures/F06_c8_floor_fix.svg`, `results/research_lab/figures/F06_c8_floor_fix.pdf`; data `results/research_lab/data/F06_c8_floor_fix.csv` (170 rows); script `bench/research_lab/figures/f06_c8_floor.py`.

**Research question.** Does widening the mandatory-verification floor (H1's fix 6aa9cb2, from dev findings) make Axiom's C8 selections compliant, and what does it cost in accuracy and modeled regret on the same items?

**Data source.** `results/runs/20261206T182212Z-cib-c8-heldout-run-e202f7/records.jsonl`; `results/runs/20261206T185128Z-cib-c8-heldout-run-2a9199/records.jsonl`; `results/runs/_report_floorfix/summary.json`.

**Source ids (as in the CSV).** `20261206T182212Z-cib-c8-heldout-run-e202f7`, `20261206T185128Z-cib-c8-heldout-run-2a9199`

**Metrics and units.** Fully correct (within budget, floor met, stated regret ≤ $1); floor violated = metrics.mandatory_violation > 0; tied-optimal selection = selection_match; exact gold set = exact_set_match; repaired over budget and budget violated as recorded. Regret difference = regret_usd(row b) − regret_usd(row a) per item, modeled $.

**n and split.** Held-out, n = 150 shared items (row a run 20261206T182212Z-cib-c8-heldout-run-e202f7; row b run 20261206T185128Z-cib-c8-heldout-run-2a9199). Split labels used: *held-out*.

**Statistical method.** Wilson 95 % per share; exact two-sided McNemar on fully correct (b = fix right & original wrong); paired cluster bootstrap of the regret difference. Per-item differences are plotted raw (symlog axis).

**Interpretation.** Floor violations fall from 110/150 to 0/150; fully correct rises from 14/150 (9.3 %) to 81/150 (54 %) (McNemar b = 67, c = 0, p = 1.4e-20); tied-optimal selections 14/150 → 67/150. 69 items fail under both rows; row b has no floor or budget violation, so its failures are selections with stated regret above $1. Mean regret changes by $+8.69 [+2.15, +17.69] modeled $ (14 items higher, 131 equal, 5 lower): compliance costs a little money.

**Limitations.** The fix was made from dev findings, but row a's held-out results were in the repository when row b ran (Amendment 6); the merge also brought other cpath changes. Accuracy after the fix stays at 81/150 (54 %). Synthetic data; descriptive comparison of two engine versions, not a pre-registered H4 decision.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F06`
