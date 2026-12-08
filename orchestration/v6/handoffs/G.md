# Worker G handoff (completed by H1)

The Codex worker G stopped at the ChatGPT usage limit. H1 committed its work as a snapshot (`445f3d4`) and finished
the remaining items itself on 2026-12-08.

## Delivered by G

`bench/v6_eval/` contains the matched-system runner and its supporting pieces:
- the C5 and C7 adapters;
- prompts;
- the item and run budgets, and the authorization gate (`CPATH_EVAL_AUTHORIZED_BUDGET_USD`);
- the Docker Python sandbox;
- records, report and statistics: Wilson intervals, exact McNemar and the family-cluster bootstrap (B = 10000,
  seed 20261208).

`docs/v6/EVALUATION.md` documents it, and `tests/test_v6_eval.py` tests it.

## Finished by H1

1. A new system, `v6-d` (protocol arm S6-d, `cpath.v6.c7agent:V6Agent`, `uses_model=False`), runs in
   `--mode live` with no model authorization and is labelled `deterministic`. The model-using `v6` and `v6-no-voc`
   rows remain `pending: no authorization`.
2. On C5, every v6 system is reported as `not_attempted` ("v6 C5 track not implemented at freeze"), ahead of the
   authorization gate.
3. C7 dev was run for v5 and v6-d through this harness (`results/v6/c7-dev-v5-v6d/`):
   - v6-d: 30/30 complete, mean regret 558 USD;
   - v5: 0/30, mean regret 57,908 USD;
   - 0 unauthorized, duplicate or lost effects.

   These numbers are identical to `bench.c7.run` on the same split.
4. Tests:
   - `test_v6_deterministic_arm_needs_no_authorization_and_c5_is_not_attempted` is new.
   - v6-d is excluded from the `c7-fake` diagnostic parametrization. That toy protocol is built for the scripted
     systems, and v6-d is scored on real C7 instead.

## Not done

- The S1, S2, S3, S5 and S6 model arms are not run. They need a user-authorized model budget and provider.
- The primary contrast (S6 vs S3) is pending.
