# C7 held-out, frozen protocol v1.0 (run once)

- Split: C7 held-out, 60 simulated workflows, manifest `449348297e76…52b5` (seal verified before scoring).
- Freeze commit: `14bb046` (V6_RESEARCH_PROTOCOL.md v1.0). Scorer: `gen/c7` at that commit. Mode: simulated;
  no model was called by any arm (actual spend 0).
- Arms: Axiom v6 deterministic (`cpath.v6.c7agent:V6Agent`), Axiom v5 (`RulesAgent`), sanity probes do-nothing and
  act-immediately (not matched systems).
- Files: `report.json` / `report.md` (aggregates, Wilson 95 %, exact McNemar, family-cluster bootstrap) and
  `records_redacted.jsonl` (one row per item and arm; outcome, safety and evidence counts, regret). The full item
  records and agent workspaces contain realized held-out branches and stay with the controller
  (`C:/dev/c7-controller/results/c7-heldout-frozen-v1`) because the pending LLM arms still have to be scored on
  this split.
- Not run (pending a user-authorized model budget): systems 1, 2, 3, 5 and model-backed 6, including the
  pre-declared primary contrast (v6 vs the conventional LLM conductor). They are not imputed.
