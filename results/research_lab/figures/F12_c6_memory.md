## F12: C6 persistent execution: accuracy tie and latency, Axiom vs no persistent memory (held-out)

![F12](results/research_lab/figures/F12_c6_memory.png)

Files: `results/research_lab/figures/F12_c6_memory.png`, `results/research_lab/figures/F12_c6_memory.svg`, `results/research_lab/figures/F12_c6_memory.pdf`; data `results/research_lab/data/F12_c6_memory.csv` (228 rows); script `bench/research_lab/figures/f12_c6_memory.py`.

**Research question.** Does persistent execution state (job store + approvals bound to plan hashes) change correctness on C6 event streams, and what does replaying from an empty store cost?

**Data source.** `results/runs/20261206T170838Z-cib-c6-dev-run-42c8d5/records.jsonl`; `results/runs/20261206T171903Z-cib-c6-heldout-run-8d0a47/records.jsonl`; `results/runs/20261206T172051Z-cib-c6-heldout-run-f473ba/records.jsonl`; `results/runs/20261206T182430Z-cib-c6-heldout-run-42c8d5/records.jsonl`; `results/runs/_report_floorfix/summary.json`.

**Source ids (as in the CSV).** `20261206T170838Z-cib-c6-dev-run-42c8d5`, `20261206T171903Z-cib-c6-heldout-run-8d0a47`, `20261206T172051Z-cib-c6-heldout-run-f473ba`, `20261206T182430Z-cib-c6-heldout-run-42c8d5`

**Metrics and units.** Fully correct = no duplicate message, no unexpected send, no missed send and final submittal statuses equal to the gold (share of streams). Latency = record latency_ms in seconds per stream (local CPU). Secondary: summed duplicates, unexpected sends, missed sends (counts).

**n and split.** Held-out n = 100 streams (gold cib-gen-0.3; runs 20261206T182430Z-cib-c6-heldout-run-42c8d5); superseded gold cib-gen-0.2 rows (runs 20261206T171903Z-cib-c6-heldout-run-8d0a47, 20261206T172051Z-cib-c6-heldout-run-f473ba) and dev (30 streams) shown as secondary. Split labels used: *dev*, *held-out*, *held-out, superseded gold (cib-gen-0.2)*.

**Statistical method.** Wilson 95 % for accuracy; exact McNemar on the paired held-out items (b = 0, c = 0); cluster-bootstrap mean latency and paired-bootstrap latency difference; ECDF of raw per-stream latency, no smoothing.

**Interpretation.** Accuracy ties: Axiom 100/100, ablation 100/100 (McNemar p = 1); superseded gold 99/100 vs 99/100; dev 30/30 vs 30/30. Duplicates 0 / 0 (Axiom / ablation). The only measured difference is time: median 2.64 s vs 12.12 s (4.6×), mean 2.76 [2.58, 2.94] vs 12.93 [12.04, 13.85] s, paired difference 10.17 [9.33, 11.06] s.

**Limitations.** H5 is untestable as designed: the ablation keeps the mailbox idempotency keys, so it does not remove the dedup mechanism (LIMITATIONS.md, SCI-2/SCI-7). C6 measures conformance with our own gold, which had a disclosed defect (Amendment 2, fixed in Amendment 4). Mock mailbox transport, simulated crashes; synthetic data. Latency depends on this machine.

**Reproduce.** `C:/dev/cp-venv/Scripts/python.exe -m bench.research_lab.figures.build --only F12`
