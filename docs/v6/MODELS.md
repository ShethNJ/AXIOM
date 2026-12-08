# v6 model access and specialist discovery

Use `cpath.llm.request(ModelRequest(...))` for model calls. The existing `cpath.llm.call(prompt, model, **params)` retains its tuple return value, legacy cache key and `CacheMiss` on replay misses. The typed call returns `ModelReply(ok=False, error=...)` on refusal or failure. New transports can be registered through `llm.register_transport()` at startup.

## Providers

| Provider | Authentication and settings |
| --- | --- |
| Anthropic Messages | `ANTHROPIC_API_KEY` |
| OpenAI Responses | `OPENAI_API_KEY`. Set a model's `api` to `chat` for Chat Completions. |
| Gemini Developer API | `GEMINI_API_KEY` or `GOOGLE_API_KEY`. Use a model that supports `thinkingBudget`. |
| Local OpenAI-compatible Chat Completions | `CPATH_LOCAL_OPENAI_URL` including the API base path such as `/v1`, and optional `CPATH_LOCAL_API_KEY`. Plain HTTP is accepted on loopback. |
| Scripted | Register an instance of `ScriptedProvider` in a test or set `CPATH_ALLOW_SCRIPTED_PROVIDER=1` and explicitly select `scripted`. The flag returns a fixed `{"scripted":true}` fixture. |

The adapters use installed official SDKs when available and `urllib` otherwise. The router validates structured replies locally and makes one corrective attempt when validation fails. Set `native_json` to `false` in a model entry for endpoints that need JSON instructions in the prompt. Anthropic also uses the prompt for schemas with open object properties. JSON Schema references must resolve within the supplied schema. Without `jsonschema`, the built-in subset accepts the object, array, primitive, composition and validation keywords used by the specialist payloads.

The router uses `router.purpose_tiers` and `router.tiers` in `bench/models.yaml` when `ModelRequest.model` is empty. An explicit name selects that model or a configured alias for that model. Alias entries take `vendor` and optional `model`, the exact provider ID. A `local:<model-id>` request can address a privately hosted, unmetered endpoint. Use a priced configuration for an endpoint that forwards requests to a billed service.

Set `CPATH_LLM_CONFIG` to the path of a trusted JSON file containing optional `models`, `purpose_tiers` and `tiers` objects. This overlays the corresponding router entries. A model entry replaces the entry with the same name. For metered APIs, each live model needs `vendor`, `price_in`, `price_out`, a `price_source` with date, and `max_input_tokens` covering all billable input, including schema overhead. Configure `max_input_rate` and `max_output_rate` if any reachable billing tier exceeds the standard rates. Optional `price_cached_in` and `price_cache_write` record API-equivalent cache prices.

The checked-in rates preserve the Anthropic reference cached on 2026-11-03 and subscription CLI estimates in the benchmark run ledger. The configured API model IDs, context ceilings and applicable rates require operator verification before live use. The router refuses metered calls without a billing ceiling and numeric prices. See [the model table](../../bench/models.yaml) and [the run ledger price sources](../../results/RUNS_README.md#6-prices-used).

## Budgets and cancellation

- `CPATH_LLM_PROCESS_BUDGET_USD` is the cumulative ceiling for one process. It defaults to zero.
- `ModelRequest.budget_usd` caps one request, including transport retries and the structured-output repair. It defaults to zero.
- Use `with llm.model_context(mission_id, authority.model_budget_usd, cancel_event):` around calls for a mission. The stable ID lets the router enforce a cumulative mission budget across restarts and processes sharing `var/llm_ledger/`. Supply a `threading.Event` to cancel the request. The specialist registry binds the same context when trusted `ctx` supplies a mission ID.

Each metered API attempt reserves the maximum billable input at the configured upper input rate plus the requested output limit at the upper output rate. Gemini reserves its separate thinking allowance as well. Missing usage and ambiguous transport failures retain the reservation. The SQLite budget journal also retains reservations if a process exits before settlement. Cache hits, replay and scripted responses consume no inference budget.

`timeout_s` covers the request and its retries. Cancellation stops new attempts and is checked during streamed Anthropic and OpenAI Responses calls. A server may finish or bill a request it already received, even after the client returns from timeout or cancellation.

## Replay and usage records

`REPLAY=1` limits both entry points to `cache/llm/`. The typed cache keys include the selected provider and model, prompt, schema and generation settings. Compatible old entries and newly generated entries share the usage fields. Typed cache hits are checked against the current output schema. `ModelReply.mode` identifies `live`, `cache`, `replay` or `scripted` output. Scripted and evaluation CLI replies are excluded from the product cache.

`var/llm_ledger/*.jsonl` holds append-only records. Filter `kind=model` and group `event=attempt` rows by `call_id` for provider timing, reported input/output, cached and reasoning tokens, API-equivalent cost, and budget debits. `event=request` gives one final result and the end-to-end latency per request. Missing provider usage and unknown API-equivalent cost appear as null in attempt records. The frozen `ModelUsage` type uses numeric fields, so the router supplies a retained upper reservation in `cost_usd` when metered cost is unknown. `llm.stats()` summarizes modes, successes, attempts and accounted spend. The ledger omits prompts and replies. The replay cache contains reply text and should be handled as project data.

## Subscription CLI evaluation

Set `CPATH_ALLOW_CLI_PROVIDERS=1` and call `llm.request_evaluation()` with an explicit `codex-cli:<model-id>`, `claude-code:<model-id>` or `antigravity:<model-id>`. The adapters look for `codex`, `claude` and `agy` on `PATH`, respectively. Use them only with an authorized evaluation subscription. The product call rejects those names even with the flag enabled.

The CLI runs use the respective sandbox or tool restrictions and a temporary working directory. The flag and positive budgets are required to start. Subscription quota and CLI token limits are controlled by the CLI. The attempt ledger marks these calls `evaluation_only` and reports API-equivalent cost where both usage and prices were available.

## Specialist registry

Instantiate `cpath.v6.specialists.Registry()` and call `specs()`, `get(name)` or `find(capability)` for discovery. The schemas returned by those methods describe the input and output. `invoke(name, inputs, ctx)` requires an `Authority` instance from trusted orchestration code. Supply `state` in `inputs` or `ctx` for project specialists. Prefer passing a stable `mission_id` and a cancellation event in `ctx` for model specialists. Those specialists require `invoke_model` in `Authority.autonomous`.

Legacy analyzer invocations return their full `Envelope` in `SpecialistResult.output`. Model specialist output carries `mode` and validated `data`. Extracted model claims retain untrusted status and need independent evidence checks. A draft is inert. The composite analyzer's chase sub-jobs must go through the authorized runtime.

`Registry.stats(name)` uses attempted specialist observations in the same ledger. Cost excludes cache hits and observations with unknown reported model cost. Latency uses the median for p50 and the nearest-rank percentile for p90. Each estimate gives its sample count in `n` and uses `source="unknown"` until observations are available.
