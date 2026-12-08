# Runtime model configuration

Axiom's runtime language model (the model the product calls while running missions) is configured separately from
any model used to develop it. The default is **Claude Opus 5.5 at medium reasoning effort**. The configuration lives
only on the server, in environment variables. Keys are never sent to the frontend, logged or written to the
mission store.

Code: `cpath/v6/runtime_model.py` (configuration, availability, mission requester), `cpath/v6/models.py` (router:
budgets, retries, cache, ledger), `cpath/v6/providers/http.py` (Anthropic and Cline adapters), `bench/models.yaml`
(model table and prices).

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `CPATH_RUNTIME_MODEL` | `claude-opus-5-5` | Model name: a key of `bench/models.yaml` `router.models`, or `vendor:model` |
| `CPATH_RUNTIME_PROVIDER` | `auto` | `auto` (the first provider with a key: Anthropic, then Cline), `anthropic`, `cline` or `offline` |
| `CPATH_RUNTIME_EFFORT` | `medium` | Reasoning effort: `low`, `medium`, `high`, `xhigh` or `max` (an invalid value falls back to `medium`) |
| `CPATH_MISSION_MODEL_BUDGET_USD` | `0` | Per-mission model budget when a request does not give one |
| `CPATH_LLM_PROCESS_BUDGET_USD` | `0` | Global (process-wide) model spend cap |
| `ANTHROPIC_API_KEY` | – | Anthropic API key |
| `ANTHROPIC_BASE_URL` | `https://api.anthropic.com` | Optional endpoint override (https only; no credentials, query or fragment) |
| `CLINE_API_KEY` | – | Cline API key |
| `CPATH_CLINE_BASE_URL` | `https://api.cline.bot/api/v1` | Optional Cline endpoint override (same rules) |
| `CPATH_CLINE_EFFORT_PARAM` | unset | `reasoning`: send `reasoning: {effort}` to Cline (see the limitation below) |
| `REPLAY=1` | – | Serve recorded replies only; no network |

`GET /api/v6/runtime` reports the selected provider, the route, whether effort is supported, which keys are present
(true or false only), the budgets, the mode (`live`, `replay` or `deterministic`) and the reason when no live call is
possible.

## Providers

**Anthropic (Messages API).**
- Model id: `claude-opus-5-5`.
- Effort is sent as `output_config.effort`. JSON output uses `output_config.format` (`json_schema`) when the schema
  is closed.
- The reply's `model` field is recorded as `served_model`.
- Without the `anthropic` SDK installed, the adapter streams over raw HTTPS.

**Cline (OpenAI-compatible Chat Completions).**
- Call: `POST {base}/chat/completions` with `Authorization: Bearer <CLINE_API_KEY>`.
- Requests are non-streaming: `stream: false` plus the `X-Response-Format: openai` header, which returns the standard
  top-level OpenAI shape. Cline's `stream` defaults to `true`. A legacy `{success, data}` envelope is unwrapped, and
  an error body is a refusal.
- An HTTP 500 "empty response content" (the model produced no answer, e.g. its reasoning used the whole output
  limit) is not retried, because the same request reproduces it.
- Model id: `anthropic/claude-opus-5.5`, router name `cline:anthropic/claude-opus-5.5`.
- The reply's `model` is recorded as `served_model`, and `usage.cost` as the provider-reported cost.
- **Limitation:** Cline's documented request schema (docs.cline.bot, checked 2026-12-08) has no reasoning-effort
  field.
  - By default Axiom does not send effort through Cline. The reply records `effort_applied: false`, and
    `/api/v6/runtime` says the provider default effort applies.
  - `CPATH_CLINE_EFFORT_PARAM=reasoning` sends an OpenRouter-style `reasoning: {"effort": ...}` field. Whether Cline
    honors it is unverified; replies then record `effort_applied: true`, meaning only that it was sent.
- Axiom never silently substitutes another model. If `CPATH_RUNTIME_PROVIDER=cline` is set without a Cline key,
  nothing is called and missions run deterministically.

**Offline / deterministic.** With no key, `CPATH_RUNTIME_PROVIDER=offline`, or zero budgets, the conductor uses the
rules interpreter and the deterministic engines. The trace says so, and mission `mode` is `deterministic`.

**Replay.** `REPLAY=1` serves recorded replies (mode `replay`); a missing recording is a refusal, not a live call.

## Budgets, accounting and safety

- **When a live call is allowed.** It needs a key and positive per-call, per-mission and global budgets.
- **Worst-case reservation.** Before sending, the router reserves the worst case: up to 60,000 billable input
  tokens at the list input rate, plus `max_tokens` at the output rate. A call whose worst case exceeds any remaining
  budget is refused before anything is sent.
  - Example: one Opus 5.5 call with up to 4,096 output tokens reserves about $0.32 (60k × $4/M + 4,096 × $20/M).
- **Recording.** Each attempt is written to the ledger: requested model, served model, provider, tokens, the cost
  computed from `bench/models.yaml` prices, and the provider-reported cost when given.
  - Mission views show `model_usd` and `model_budget_usd`.
  - `ModelReply` carries `provider`, `requested_model`, `served_model`, `effort` and `effort_applied`.
- **Retries, timeouts and cancellation.** Retries are bounded. Only retryable errors (HTTP 408/429/5xx, transport)
  are retried. Timeouts are per call (`timeout_s`), and cancellation is checked between stream chunks.
- **Caching.** Identical requests are cached and replayed with mode `cache`.
- **Untrusted output.** Model output is never trusted.
  - Contracts proposed by the model are validated independently: schema, supported capabilities, evidence spans,
    permissions and authorized budget.
  - Claims proposed by the model are refused unless each quote is an exact document span. They are compared with
    the rules reader and never applied on their own.
  - The model cannot grant approvals.

## Live-test route: MiniMax M2.5 via Cline (not a production default)

`cline:minimax/minimax-m2.5` is used for the initial live integration tests only. It is in no tier, and selecting
it takes both variables:
- `CPATH_RUNTIME_PROVIDER=cline`
- `CPATH_RUNTIME_MODEL=cline:minimax/minimax-m2.5`

Route settings, MiniMax only:
- **`reasoning_headroom_tokens: 8192`.** MiniMax M2.5 reasons by default, and its reasoning counts toward
  `max_tokens`. One interpretation needed 3,917 reasoning + 392 answer tokens. The headroom is added to `max_tokens`
  on the wire, to the worst-case reservation and to the billing ceiling.
- **`min_timeout_s: 240`.** One interpretation took 42–113 s.
- **No reasoning effort is sent.**

Results, spend and the defects found: `results/v6/live-minimax-m2.5/README.md`.

## Prices (bench/models.yaml)

| Route | Input / output / cached input / cache write (USD per 1M tokens) | Source |
| --- | --- | --- |
| `claude-opus-5-5` | 4 / 20 / 0.2 / 8 | Anthropic API reference cached 2026-11-03 (RUNS_README §6) |
| `cline:anthropic/claude-opus-5.5` | 4 / 20 / 0.2 / 8 (conservative bound) | Cline reports the actual charge in `usage.cost` |
| `cline:minimax/minimax-m2.5` (test route) | 0.30 / 1.20 / 0.06 / – (reservation bound 2×) | OpenRouter listing, 2026-12-08; Cline's reported `usage.cost` matched it exactly |

## Live test status

- **Claude Opus 5.5 (the production default): not run.** No Anthropic key or Opus budget has been authorized.
- **MiniMax M2.5 via Cline: run on 2026-12-08** under an authorized $0.50 cap.
  - Five end-to-end missions, all five correct and live LLM successes in the final run, after nine defects found by
    earlier live runs were fixed.
  - $0.110 provider-reported spend; $0.406 router upper bound.
  - Record: `results/v6/live-minimax-m2.5/`.

The mocked-transport tests (`tests/test_v6_runtime_model.py`) also cover:
- request shape and medium effort;
- served-model recording;
- the Cline effort limitation;
- provider-reported cost;
- endpoint validation;
- refusal before sending when a budget is missing or too small.

To run a minimal live check after authorizing a budget:

```
set ANTHROPIC_API_KEY=...            (or CLINE_API_KEY=... and CPATH_RUNTIME_PROVIDER=cline)
set CPATH_LLM_PROCESS_BUDGET_USD=1
set CPATH_MISSION_MODEL_BUDGET_USD=0.50
python -m cpath.cli serve            then GET /api/v6/runtime and create a mission
```

The mission trace and the ledger record the served model id and the reported cost.
