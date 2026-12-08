# Worker D handoff (completed by H1)

The Codex worker D stopped at the ChatGPT usage limit. H1 committed its work as a snapshot (`ca50ebd`) and finished
the remaining items itself on 2026-12-08.

## Delivered

- Providers live under `cpath/v6/providers/` (accounting, cli, http, structured). Model routing and budgets are in
  `cpath/v6/models.py`. `cpath.llm.request(ModelRequest) -> ModelReply` is the single typed entry point;
  `cpath.llm.request_evaluation` is the explicit opt-in entry for benchmark CLI providers.
- `cpath/v6/specialists.py` holds the `Registry` of typed specialists: deterministic analyzers and engines, plus
  four LLM specialists. Each has input and output schemas, permissions, effects, a consequential flag and an
  evidence requirement. `stats(name)` returns estimates measured from the call ledger (cost, p50/p90 latency,
  success rate); it reports `n` and is empty when nothing has been measured.

## Finished by H1

- `find(capability)` resolves every capability name in `cpath.v6.contracts.INTENTS`, including
  `min_expected_loss_recovery`, `value_of_information` and `chase_overdue` (the `conductor` analyzer, which
  refuses chase sub-jobs outside the authorized runtime).
- `cpath.v6.interpret.default_requester()` is `cpath.llm.request`. With no provider configured, at any budget,
  the call returns `ok=False` and accounts 0 USD. Test:
  `tests/test_v6_specialists.py::test_registry_resolves_every_contract_capability_and_model_path_fails_closed`.

## Not done / limits

- No provider credentials exist on this machine. No model has been called live, and every model specialist and
  LLM benchmark arm stays unexercised until the user authorizes a provider and a budget.
- Subscription CLIs are not treated as API access. They are reachable only through `request_evaluation`, and only
  where their terms permit.
