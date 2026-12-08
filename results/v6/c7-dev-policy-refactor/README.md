# C7 dev: shared production policy refactor check (dev only, diagnostic)

- What changed: the C7 adapter's two decision rules (reserve-before-signal hold-fee rule; exact minimum-loss route)
  moved into `cpath/v6/policy.py`, which the specialist registry also exposes (`policy.reserve_rule`,
  `policy.route_choice`). `cpath/v6/c7bridge.py` now calls them.
- Check: `python -m bench.c7.run --split dev --agent cpath.v6.c7agent:V6Agent` run before and after the refactor
  on the same 30 dev items. All 30 item records are identical after removing wall-clock fields
  (0 differing records). Aggregate after: objective complete 30/30, mean modeled regret 558.33 USD,
  0 unauthorized / duplicate / lost effects (`report.json`), the same as the recorded `c7-dev-v5-v6d` v6-d arm.
- Split: **dev** (exposed during development). This is not held-out evidence. The frozen held-out result
  (`c7-heldout-frozen-v1`, 60/60) describes the system at its freeze commit and was not re-run; the protocol runs
  held-out once, and any new held-out claim needs a newly generated sealed set.
- No model was called (actual spend 0).
