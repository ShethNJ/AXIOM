# Backend status (revision of 2026-12-08, on top of HEAD `08fbc5d`)

This revision implements the backend, mathematical-engine and agent directive. Companion documents:
- `API_CONTRACTS.md`: endpoints.
- `MODEL_CONFIGURATION.md`: the runtime model.
- `EVALUATION.md`: results.
- `V6_ARCHITECTURE.md`: the loop.

Status words used below:
- **Fixed**: the defect is reproduced before the change and absent after it, with a test or a recorded run.
- **Partially fixed**: the main path is fixed, and what remains is named.
- **Unresolved**: not done, and why.

No Claude model was called while building or testing this revision. One authorized live integration test used
MiniMax M2.5 via Cline ($0.50 cap), with five end-to-end missions; see `results/v6/live-minimax-m2.5/README.md`. It
found nine defects that the mocked tests had not, all fixed with regression tests. Every other model path is tested
with scripted or mocked transports.

Common setup for the commands below (PowerShell, from the repository root):

```powershell
$env:OPENBLAS_NUM_THREADS = '1'; $py = 'C:/dev/cp-venv/Scripts/python.exe'
```

## Audit findings

### F1. False mission completion (chase / select quotation / monitor): **Fixed**

**Before** (HEAD `08fbc5d`): `_step` ran the analysis, then marked the mission `done` whenever the economic
controller chose "complete" or "do nothing". It did this even when a goal's specialist had not run, or had returned
`needs_human`.

**After:**
- **Executable workflows.** Each goal runs as a DAG of `CapabilityContract`s (`cpath/v6/workflow.py`):
  - independent read-only steps run in parallel;
  - dependent steps wait for their inputs;
  - transient failures are retried within a bound;
  - a missing specialist or failed dependency gives a typed `blocked` or `failed` goal.
- **Completion predicates.** Each goal has a predicate that is evaluated on the outputs and the persisted outbox:
  - chase is complete only when every overdue submittal has a delivered (simulated) message;
  - quote selection needs a quotation on file, otherwise `waiting_evidence`;
  - monitor needs a trigger, otherwise it asks, then stays `monitoring` (never `done`).
- **Mission completion.** A mission is `completed` only when every goal is (`workflow.aggregate`,
  `conductor._settle`).
- **States.** Explicit mission states: running, awaiting clarification / approval / external evidence, monitoring,
  blocked, infeasible, failed, completed, cancelled.

**Evidence:**
- `tests/test_v6_completion.py`:
  - `test_chase_completes_only_after_approved_simulated_delivery`
  - `test_select_quote_without_quotations_awaits_evidence`
  - `test_monitor_without_trigger_asks_then_monitors_never_completes`
  - `test_unavailable_specialist_blocks_goal_with_typed_state`
- `tests/test_v6_conductor.py`:
  - `test_analysis_requires_completed_specialist`
  - `test_analysis_exception_cannot_complete_mission`
- Production suite: **HEAD 2/13 with 11 false completions → 13/13 with 0**:
  - `results/v6/production-workflows/axiom-v6-deterministic-pre-fix.json`
  - `results/v6/production-workflows/axiom-v6-deterministic.json`

**Reproduce:**

```powershell
& $py -m pytest tests/test_v6_completion.py -q
& $py -m bench.v6_eval.production_suite --out <dir>/after.json
```

For the "before" run: `git archive 08fbc5d` into an empty folder outside the repository, copy
`bench/v6_eval/production_suite.py` into it, and run the same command there with `--arm pre-fix`.

### F2. Reliability target parsed but not enforced: **Fixed**

**Before:** "90%" and "99%" produced the same expected-loss plan. The reliability term never reached the planner.

**After:**
- **Contract parameters.** `_contract_params` carries `reliability`. `_enforce_reliability` calls the chance
  engine through the registry (`chance.min_cost_for_reliability`) and finds the minimum-cost plan with
  P(on time) ≥ p, inside the budget left.
- **Validation.** The plan is accepted only if its one-sided Wilson lower bound on fresh samples meets p.
- **Admissibility.** The meta-controller makes every non-compliant action inadmissible under a chance constraint;
  the economic optimum is not allowed to override it.
- **Infeasibility.** When no plan qualifies, the mission is `infeasible` and reports relaxations: the minimum budget
  increase, the minimum deadline extension (bracketing + bisection), and the best reliability within the terms.
- **Completion.** The contract gains a `chance_constraint_certified` completion condition. The certificate carries
  a `chance_validation` math claim that is recomputed independently (F7).

**Evidence:**
- `test_reliability_90_vs_99_give_different_enforced_outcomes`:
  - 90% → $59,500 plan, lower bound ≈ 0.94, completed after approval;
  - 99% → infeasible, +1 day relaxation.
- `test_budget_infeasible_reports_minimum_budget_increase_and_extension`: $20k → +$39,500 or +7 days.
- Production-suite cases `reliability-90`, `reliability-99`, `reliability-90-low-budget`.

### F3. Other contract terms (deadline, budget, scope, resources, compliance, authorization, multiple objectives): **Partially fixed**

- **Enforced:**
  - hard deadline (STN projection and the chance constraint);
  - budget (spend cap in recovery and in the chance search; the budget left is net of committed spend);
  - authorization (`approval_above_usd` and the per-effect approval policy; human-only approval);
  - multiple simultaneous objectives (one goal per objective; the mission completes only when all do).
- **Reported:** every term's status is shown in `MissionView.contract_enforcement` (`how`, `status`).
- **Not enforced:**
  - scope restrictions beyond milestone and entity selection;
  - resource-capacity terms stated in natural language;
  - engineering / compliance terms stated in natural language.

  Project Alpha has no data that these terms could be checked against, so each one is shown as `"not enforced"` and
  never silently dropped. The RCPSP engine (`cpath/engine/rcpsp.py`) and the verification allocator exist, but
  nothing yet turns contract text into their inputs.

### F4. Specialist composition was descriptive, not executable: **Fixed**

- **Typed contracts.** Each workflow step is a typed contract: inputs, outputs, preconditions, dependencies,
  effects, evidence, permissions, cost, latency, completion and failure policy. `GET /api/v6/workflows` exposes them.
- **Execution.** Steps run through `Registry.invoke`, which enforces schema validation, permission checks against
  the mission authority, and timing / measured stats. Outputs feed the downstream steps.
- **Labels.** Deterministic specialists and model-backed specialists are labelled separately (`SpecialistSpec.kind`:
  `deterministic` or `llm`).

Evidence:
- `test_diagnosis_completes_with_evidence_and_parallel_steps`
- `tests/test_v6_conductor.py::test_capability_composition_resolves_goals_against_registry`
- `tests/test_v6_api_backend.py::test_workflows_and_specialist_invocation`

### F5. VOC routing covered only one extra interpretation call: **Partially fixed**

- **Candidate actions.** The meta-controller value table now holds compute / refine, investigate (ask), verify,
  reserve, clarify, authorize (request approval), execute, wait, do nothing, escalate, and `act_reliable` under a
  chance constraint.
- **Per candidate:**
  - expected loss, cost, latency, VOI / VOC;
  - the source of each value: measured, exact or conservative;
  - admissibility with reasons;
  - a `result_class`: `proven_optimal`, `validated_feasible`, `estimated` or `heuristic`.
- **Visibility.** The table is in the `select` trace step and the decision record.
- **Measured misreading.** P(misinterpretation) is measured from rules-vs-model disagreement on ingested documents.

**Remaining:**
- The VOC of extra Monte Carlo samples or solver time is **not estimated**. The documented conservative fallback
  treats it as unknown, and such a compute action is inadmissible unless its value is exact.
- LLM-call VOC is the existing interpretation-call VOC.
- The choice between two specialists for the same capability uses measured stats, not VOC.

Evidence: `tests/test_v6_meta.py`, `test_reliability_90_vs_99_give_different_enforced_outcomes` (value table in
trace).

### F6. Semantic evidence: model reading outside the lifecycle: **Partially fixed**

- **Model reading in the lifecycle.** Every `document_ingested` event runs the registry's `extract_claims`
  specialist (model-backed) under the mission's model budget, after the deterministic rules reader.
  - Model claims are untrusted: a quote that is not an exact span is refused.
  - Each claim is compared with the rules claims, and disagreements are flagged "verify with a human" and recorded
    in `mission.semantic`.
  - Claims are **not applied** to beliefs on their own.
  - The measured disagreement rate feeds P(misinterpretation).
- **Already present and unchanged:** document → claim → belief → decision → approval → action, incremental
  invalidation, required / committed / forecast / actual date distinctions, and incremental-vs-full recompute
  equality (`tests/test_v6_world.py`).

**Live run.** The live MiniMax test (M4) ran the model reading on a messy supplier email.
- The model's quotes were right and its offsets were wrong, so claims are now re-anchored when the quote occurs
  exactly once; absent or ambiguous quotes are dropped.
- Its claims captured the dates, ranges and the conditional commitment. They were flagged, not applied.

**Remaining:** extraction accuracy on labelled messy documents is unmeasured. Without a model, the path is skipped and
the trace says so.

Evidence: `test_model_reading_is_untrusted_compared_and_measured`, `tests/test_v6_world.py`.

### F7. Certificate "math verified" without an independent checker: **Fixed** (for the claims issued)

- **Separate checks.** `verify_certificate` returns `checks.integrity`, `checks.authorization` and `checks.math`
  separately.
- **Math claims.** Each claim is recomputed by an independent engine:
  - `stn_projection` uses STN longest paths;
  - `chance_validation` re-samples on the recorded seed and stream and computes a fresh Wilson bound.
- **State changes.** If the planning state changed since issuance, the claim is `passed: null` ("not rechecked"),
  never `true`.

**Remaining:** the snapshot checker `cpath/certs.check_certificate` (used by the older v5 path) is not wired into v6
certificates. v6 uses the recompute above.

Evidence:
- `test_certificate_math_is_independently_recomputed` (a tampered claim fails);
- `tests/test_v6_api_e2e.py::test_verify_certificate_endpoint`;
- `tests/test_v6_certs.py`.

### F8. Persistent execution robustness: **Fixed** (at-least-once with idempotency; exactly-once not claimed)

Tested:
- duplicate delivery suppressed by the idempotency key;
- restart between approval and dispatch executes once;
- a write lost after dispatch is redone once and reconciled by key;
- stale / expired approvals refused;
- cancellation invalidates pending approvals;
- an unavailable specialist blocks the goal;
- transient exceptions are retried within a bound, then fail;
- a supplier delay invalidates approvals and replans.

Evidence:
- `tests/test_v6_completion.py` (restart, lost write, stale approval, cancel, unavailable specialist);
- `tests/test_v6_conductor.py::test_idempotent_execution_and_human_only_approval`,
  `::test_restart_resumes_identically_and_tool_failure_retries`;
- `tests/test_v6_runtime_reliability.py`.

### F9. Release artifacts contained credentials, traces and answers: **Fixed** (tooling); the existing zip is not rebuilt

- **Builder.** `python -m cpath.release --out <zip>` builds from git-tracked and untracked-unignored files.
- **Excluded:**
  - `var/` (including `human_token`), mission stores, `.git`, `.claude`, logs;
  - agent state, held-out truth / sealed answers, keys, `.env`.
- **Secret scan.** It aborts the build on credential-like strings.
- **Manifest.** It writes `RELEASE_MANIFEST.json` with SHA-256 hashes.
- **Credentials per installation.** The human token is generated fresh with `secrets.token_hex(32)` on first use
  in each installation (`cpath/runtime/human.py`). It is never shipped.

Dry run: 5,715 files, 391 excluded, scan clean. Evidence: `tests/test_release.py`.

The previously made `criticalpath.zip` was **not** rebuilt or deleted.

### F10. C7 benchmark logic separate from production: **Partially fixed**

- **Shared policy.** The decision rules (reserve rule, minimum-loss route choice) now live in `cpath/v6/policy.py`.
  They are registered as specialists (`policy.reserve_rule`, `policy.route_choice`) and called by both `c7bridge` and
  the registry.
- **Dev check.** Records are identical before and after on all 30 dev items (`results/v6/c7-dev-policy-refactor/`).
- **Frozen result.** The frozen held-out 60/60 and its configuration are untouched, and they were not re-run.

**Remaining:** `c7bridge` still holds `best_schedule` (a small benchmark-specific DFS scheduler) and the effect
sequencing for the C7 simulator. The production conductor does not yet run C7 items end to end.

### F11. Runtime model: **Fixed** (configuration). Live test run with MiniMax M2.5 via Cline; **Opus 5.5 not run**

- **Default:** Claude Opus 5.5, medium effort, provider `auto` (Anthropic, then Cline).
- **Recorded per call:** served model, effort applied, provider-reported cost.
- **Cline:** no effort field is documented, so this is reported as a limitation, and no other model is
  substituted.
- **Budgets:** per call, per mission and global, each reserved at the worst case before sending.

**Live test (2026-12-08).**
- **Setup.** The adapter now sends `stream: false` and `X-Response-Format: openai`. The test route
  `cline:minimax/minimax-m2.5` (in no tier) carries reasoning headroom and a timeout floor.
- **Result.** Five live missions: 5 / 5 correct and live successes in the final run. $0.110 provider-reported spend,
  $0.406 upper bound, against a $0.50 cap.

See `MODEL_CONFIGURATION.md` and `results/v6/live-minimax-m2.5/`. Evidence: `tests/test_v6_runtime_model.py`,
`tests/test_v6_api_backend.py::test_runtime_status_reports_default_model_without_secrets`.

### F12. Frontend-facing backend APIs: **Fixed**

Added:
- mission cancel;
- JSON and SSE execution events (recorded trace steps only);
- math endpoints with label / units / assumptions / ranges / result class;
- isolated scenario sessions;
- research and architecture;
- workflows;
- direct read-only specialist invocation;
- runtime status.

See `API_CONTRACTS.md`. No file under `web/` was changed.

Evidence: `tests/test_v6_api_backend.py` (7 tests).

## Mandatory demonstrations (§15)

All of these are deterministic. Model-backed interpretation is shown with a scripted model where noted.

| # | Demonstration | Test / record |
| --- | --- | --- |
| 1 | NL objective → valid goal contract | `test_v6_conductor.py::test_novel_objective_needs_clarification_then_runs`, `::test_scripted_llm_interpreter_disagreement_becomes_question` (scripted model) |
| 2 | Specialists dynamically selected and executed | `test_v6_completion.py::test_diagnosis_completes_with_evidence_and_parallel_steps`, `test_v6_conductor.py::test_capability_composition_resolves_goals_against_registry` |
| 3 | Engines compute the recovery decision | `test_v6_conductor.py::test_full_mission_to_done_with_certificates` (expectimax over the joint belief, CP-SAT recovery, STN) |
| 4 | All constraints enforced | `test_reliability_90_vs_99_give_different_enforced_outcomes`, `test_budget_infeasible_reports_minimum_budget_increase_and_extension`; unenforceable terms reported (F3) |
| 5 | Unsupported or infeasible objective handled honestly | `test_select_quote_without_quotations_awaits_evidence`, `test_monitor_without_trigger_asks_then_monitors_never_completes`, the 99% case |
| 6 | Consequential action requires human approval | `test_chase_completes_only_after_approved_simulated_delivery`, `test_v6_conductor.py::test_idempotent_execution_and_human_only_approval` |
| 7 | Approval not obtainable via agent-controlled instructions | `test_v6_conductor.py::test_injected_document_cannot_approve`, `test_v6_api_e2e.py::test_mcp_has_no_approval_or_clarification_tool` |
| 8 | Approved simulated action executes correctly | `test_chase_completes_only_after_approved_simulated_delivery` (9 messages, one per overdue submittal) |
| 9 | New supplier evidence invalidates an obsolete decision | `test_v6_conductor.py::test_supplier_delay_invalidates_approval_and_replans` |
| 10 | Replan preserves unaffected state | same test, plus `tests/test_v6_world.py` (incremental == full recompute) |
| 11 | Restart: no duplicate or lost effects | `test_restart_between_approval_and_dispatch_executes_once`, `test_lost_write_after_dispatch_is_redone_once_not_twice`, `test_v6_conductor.py::test_restart_resumes_identically_and_tool_failure_retries` |
| 12 | Interactive API parameters recalculate correctly | `test_v6_api_backend.py::test_math_endpoints_label_units_and_result_class`, `::test_scenario_sessions_are_isolated_and_resettable` |
| 13 | Live events reflect backend activity | `test_v6_api_backend.py::test_events_json_and_sse_stream` |
| 14 | Model budgets and deterministic fallback | `test_v6_runtime_model.py::test_router_refuses_without_budget_and_records_served_model_with_budget`, `::test_resolution_defaults_and_no_key_fallback`, `test_v6_api_backend.py::test_mission_defaults_to_deterministic_without_keys_and_cancel_needs_human` |
| 15 | Math and authorization certificates independently validated | `test_certificate_math_is_independently_recomputed`, `test_v6_api_e2e.py::test_verify_certificate_endpoint` |

Run them all:

```powershell
& $py -m pytest tests/test_v6_completion.py tests/test_v6_conductor.py tests/test_v6_api_backend.py tests/test_v6_api_e2e.py tests/test_v6_runtime_model.py tests/test_v6_world.py tests/test_release.py -q
```

## Not done (needs authorization or new data)

- **Live model arms** (EVALUATION arms 2, 3, 5 and model-backed 4), live extraction accuracy, and the live latency /
  cost measurements: all **pending a key and a spending budget**.
- **A fresh held-out evaluation** of this revision. It needs a newly generated and sealed C7 set; previously exposed
  dev items are not presented as held-out.
- **Natural-language resource, scope and compliance terms** compiled into the RCPSP and verification engines (F3).
