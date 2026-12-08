# Live integration test: MiniMax M2.5 via the Cline API (2026-12-08)

## Summary

- **Purpose.** This is the first live test of Axiom's runtime-model path: five end-to-end missions on Project Alpha
  (synthetic).
- **Model and route.** MiniMax M2.5 (`minimax/minimax-m2.5`) via Cline, route `cline:minimax/minimax-m2.5`.
- **Production default unchanged.** The default stays Claude Opus 5.5 at medium effort. The MiniMax route is in no
  tier and has to be selected explicitly:
  - `CPATH_RUNTIME_PROVIDER=cline`
  - `CPATH_RUNTIME_MODEL=cline:minimax/minimax-m2.5`
- **Label: dev.** The five objectives were used to find and fix the defects listed below, so this is an integration
  result, not an unbiased estimate of interpretation quality.

## Availability and pricing (checked 2026-12-08, before any call)

- **Availability.** `GET https://api.cline.bot/api/v1/models` lists `minimax/minimax-m2.5`. The list carries no
  prices.
- **Cline's documentation.** The models page lists it for "free experimentation" and gives no per-token price.
- **OpenRouter list price** for `minimax/minimax-m2.5`: $0.30 / M input, $1.20 / M output, $0.06 / M cached input,
  with a 65,536-token context.
- **Price actually charged.** Cline's reported `usage.cost` matched the OpenRouter prices exactly. Example: the
  smoke test (84 new input, 16 cached and 285 output tokens) cost $0.00036816.
- **Router bounds.** The route uses those prices, with reservation bounds at 2× (`max_input_rate` 0.6,
  `max_output_rate` 2.4).

## Request shape

The Cline adapter now sends `stream: false` and the `X-Response-Format: openai` header:
- Cline's `stream` defaults to `true`, so before this change a live call would have received Server-Sent Events and
  failed to parse.
- A legacy `{success, data}` envelope is unwrapped.
- An error body is a refusal.
- No reasoning-effort field is sent, because Cline documents none.

## Final run: 5 of 5 missions correct, 5 of 5 live LLM successes

A mission counts as a live LLM success only if all four hold:
1. Every model call it needed succeeded live, with a fresh cache, so no cached or replayed reply.
2. Objective interpretation used the model, with no deterministic fallback.
3. For the document case, the model reading ran live.
4. The outcome predicate holds on the persisted mission state.

| Mission | Covers | Status | Correct | Live | Model calls (attempts) | Tokens in / out (reasoning) | Provider cost | Model time | Wall time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M1 "Hall 2 has to be energized by day 95. I need at least 90% confidence…, spend cap is $80,000." | interpretation, chance-constrained optimization, certificate verification | done | yes | yes | 1 (2) | 2,270 / 9,283 (8,851) | $0.01129 | 135 s | 141 s |
| M2 "Please chase up every submittal that's overdue." | interpretation, specialist composition (overdue → drafts → approval → send) | done | yes | yes | 1 (1) | 1,099 / 3,806 (3,637) | $0.00464 | 50 s | 54 s |
| M3 "Hall 2 energization by day 95 at 99% certainty; we can spend up to $80k." | interpretation, infeasibility and minimal relaxation | infeasible | yes | yes | 1 (1) | 1,113 / 3,204 (2,966) | $0.00397 | 42 s | 49 s |
| M4 "Recover Hall 2 energization by day 95 at minimum expected cost; …" + messy supplier email + supplier delay | interpretation, document interpretation, replanning, verification | done | yes | yes | 3 (4) | 3,981 / 8,950 (7,505) | $0.01116 | 133 s | 139 s |
| M5 "Which late submittals are threatening Hall 2 energization, and how bad is it?" | interpretation, specialist composition (evidence + diagnosis) | done | yes | yes | 1 (1) | 1,108 / 6,582 (6,276) | $0.00797 | 104 s | 109 s |

Every reply recorded served model `minimax/minimax-m2.5`.

In M1 and M4, the first interpretation reply failed JSON or schema validation, and the router's single repair
attempt succeeded. Both attempts are counted above.

**Outcomes, checked independently of the reported status:**
- **M1.**
  - Committed L-SWGR-AIR, L-SWGR-CREW, L-SD-FAST and L-XFMR-EXPRESS ($59,500).
  - The P(on time) lower bound was re-sampled on a fresh stream and is at least 0.90.
  - Certificate checks passed: integrity, human-signed authorization, and math (`stn_projection`,
    `chance_validation`).
- **M2.** Nine simulated messages, one per overdue submittal, delivered after one human approval.
- **M3.** Infeasible. Best plan within the terms: lower bound 96.4% at $79,000. Minimal relaxation: extend the
  deadline by 1 day.
- **M4.**
  - **Model reading of the messy email.** It proposed 7 claims: build now 72 days, maybe 75, transit 12, "not
    committing in writing", core-and-coil caveat still applies.
    - All 7 quotes were verbatim document text with wrong offsets, so all 7 were re-anchored and none dropped.
    - None matched a rules-reader claim, so all 7 are flagged for human verification and not applied.
  - **Simulated delay.** The delay (XFMR-FAB now 72 days, up from 60) was read correctly by the model as "72 days".
  - **Replanning.**
    - The delay invalidated the pending approval; replaying it was refused.
    - Expected loss rose from about $55k to about $310k (modeled).
    - The new plan expedites the transformer and asks for a witness test (approved). After the answer it acts:
      L-SWGR-AIR and L-SD-FAST (approved).
  - **Certificates.** Both verified. The first certificate's math claim reports `passed: null` ("not rechecked: the
    planning state changed since issuance"). This is the designed behavior, not a pass.
- **M5.** Diagnosis completed with evidence.

**Advisory model questions.** M4 and M5 carried model-raised questions that don't block the mission, for example
"Is the deadline hard?" and "What are the submittal due dates?".

## Spend (cap $0.50, enforced by the router's ledger plus a harness-level cumulative cap)

| | USD |
| --- | --- |
| Provider-reported total (Cline `usage.cost`, every reply that carried usage, including diagnostics and superseded runs) | **0.1101** |
| Router-accounted upper bound (2× prices on reported tokens + worst case for 3 attempts without usage) | 0.4063 |
| Authorized cap | 0.50 |

The cap mechanism has two parts:
- **Per process.** The router's process budget is per process.
- **Across runs.** The harness gave each run `min(run budget, $0.50 − max(accounted, reported so far))`, so the cap
  held across every run.

Three attempts returned no usage, so their actual charge is unknown (bounded above):
- two HTTP 500 "empty response content" replies;
- one transport error.

## Defects found by the live runs and fixed (each has a regression test)

1. **No `stream: false` / `X-Response-Format`.** Cline defaults to streaming.
   - Fix: send both (`cpath/v6/providers/http.py`).
   - Test: `tests/test_v6_runtime_model.py::test_cline_request_reports_effort_limitation_and_provider_cost`.
2. **Reasoning exhausted `max_tokens`.**
   - Symptom: MiniMax M2.5 reasons by default, and reasoning counts toward `max_tokens`. With the interpreter's
     2,048-token limit, Cline returned HTTP 500 "empty response content" after 43 s. A direct diagnostic at 8,192
     needed 3,917 reasoning + 392 answer tokens and took 92 s.
   - Fix (route config, MiniMax only):
     - `reasoning_headroom_tokens: 8192` is added on the wire, to the reservation and to the billing ceiling;
     - `min_timeout_s: 240`.
   - Also: "empty response content" is no longer retried, since repeating the request reproduces it.
   - Tests: `::test_minimax_route_is_opt_in_with_reasoning_headroom_and_timeout_floor`,
     `::test_empty_content_500_is_not_retried`.
3. **Validation crashed on a malformed model term.** A deadline without `day` raised `KeyError`.
   - Fix: malformed terms are schema errors and are excluded from every computation (`contracts.validate`).
4. **"$80k" accepted as 80.** The stated-value check accepted the bare integer.
   - Fix: money terms take the money reading and reliability takes the percentage reading (`contracts.stated_values`).
   - Tests for 3 and 4: `tests/test_v6_completion.py::test_malformed_model_contract_terms_are_dropped_not_crashing`.
5. **Unit errors in model terms.** The model gave reliability as 90 instead of 0.9, and a milestone name instead of
   its id.
   - Fix: the interpretation prompt now states the units and that milestones are ids. The validator still refuses
     violations.
6. **Free-text goal objective.**
   - Symptom: "Achieve ENERGIZE-H2 by day 95…" became an internal `KeyError`.
   - Fix: unsupported model goal objectives are dropped and recorded. A goal with no workflow is `blocked`, never a
     crash.
7. **Model questions stalled missions.** The model asked for facts the project data determines (submittal due
   dates, the scope of the spend cap).
   - Fix: questions raised only by the model are advisory, and value disagreements still block. This is never less
     safe than the deterministic path, whose blocking questions are unchanged.
   - Test: `::test_model_questions_are_advisory_but_value_disagreements_block`.
8. **One wrong offset discarded the whole reading.** The model's quotes were right, but its character offsets were
   wrong, so the entire reading was refused.
   - Fix: a quote that occurs exactly once is re-anchored; an absent or ambiguous quote drops that claim; if no
     claim survives, the reading is refused.
   - Test: `tests/test_v6_specialists.py::test_claim_specialist_labels_scripted_and_checks_exact_source`.
9. **Test-design error (mine, not the system's).** A first M4 run injected `supplier_delay {XFMR-FAB, days: 12}`
   believing it to be "+12 days". `days` is the new total duration, so that run tested a speed-up.
   - The run is kept as `superseded/M4-run3-INVALID-event-was-speedup-12d.json`.
   - `API_CONTRACTS.md` now states the event's meaning.

## Run history (all runs kept)

| Order | Runs | Result | Files |
| --- | --- | --- | --- |
| Smoke | 1 request | ok, served `minimax/minimax-m2.5` | in `summary.json` |
| A | M1 (2,048-token limit) | interpretation fell back to rules (500 empty content ×2, then the call budget was exhausted) | `superseded/M1-run1-fallback-2048-tokens.json` |
| Diagnostics | 2 direct calls | 500 at 2,048; 200 at 8,192 | `summary.json` → `direct_diagnostic_calls` |
| B | M1, M2, M3, M5 (headroom fixed) | M1 live success; M2 stalled on a model question; M3 rejected ($80k read as 80); M5 crashed (KeyError) | `superseded/M1-run2-pre-prompt-fix-live-success.json`, `M2-run1-…`, `M3-run1-…` (M5 wrote no file) |
| C | all five (validator + prompt fixed) | M5 live success; M1, M2 stalled on model questions; M3 internal KeyError (free-text goal); M4 correct but document reading refused (offsets) | `superseded/*-run2.json` |
| D | all five (goal, span, advisory fixes) | M2, M3, M5 live successes; M1 transport error → rules fallback (not counted); M4 invalid event design | `superseded/M1-interpret-reliability-run3a-transport-error.json`, `superseded/M4-run3-INVALID-…` |
| E | M1 and M4 re-run | both live successes | `runs/` (final) |

## What this does and does not show

- **What it shows.**
  - The runtime-model path works live end to end through the production facade: router budgets, ledger, served-model
    recording, provider cost, interpretation, model reading in the mission lifecycle, and certificate verification.
  - The live runs found nine defects that mocked tests had not.
- **What it does not show.**
  - The quality of Claude Opus 5.5, the production default, which was not called.
  - Interpretation accuracy on unseen objectives: these five were used for fixing.
  - Extraction accuracy: model-vs-rules disagreement here mostly means "the rules reader has no comparable claim",
    so `semantic.disagree` overstates misreading.
- **Latency.** MiniMax M2.5 spends most of its time reasoning: 42–113 s per interpretation.

## Reproduce

Run from a separate folder holding the harness (not in this repository). It reads the key from a private file and
never prints it.

```
set CLINE_API_KEY=...                     (never commit it)
set CPATH_RUNTIME_PROVIDER=cline
set CPATH_RUNTIME_MODEL=cline:minimax/minimax-m2.5
set CPATH_LLM_PROCESS_BUDGET_USD=0.15     (per process; keep a cumulative cap across runs)
python -m cpath.cli serve                 then create a mission with model_budget_usd >= 0.12
```

Each call reserves about $0.061 (interpretation) or $0.066 (document reading) before sending, so a mission budget
below that is refused before anything is sent.
