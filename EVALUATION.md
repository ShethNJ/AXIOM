# Evaluation (backend revision of 2026-12-08)

## Scope of this revision

- **Labels.** Every number below is labelled *diagnostic*, *dev* or *held-out*.
- **Model calls.** No Claude model was called: no Anthropic key or Opus budget is authorized. One live integration
  test used MiniMax M2.5 via Cline under an authorized $0.50 cap; see §8. Every other number below is
  deterministic.
- **Pending arms.** Every arm that needs a model is marked **pending authorization**. None of them is imputed.
- **Existing records.** All existing records (`results/`, `BENCHMARKS.md`, `docs/v6/EVALUATION.md`,
  `V6_RESEARCH_PROTOCOL.md`) are preserved unchanged.

## Arms (directive §14)

| # | System | Status |
| --- | --- | --- |
| 1 | Existing deterministic Axiom (committed HEAD `08fbc5d`, before this revision) | **Run** on the production-workflow suite (below) |
| 2 | LLM conductor with the mathematical engines | Pending authorization (needs a model budget) |
| 3 | Conventional conductor using the same specialist capabilities | Pending authorization |
| 4 | Full decision-aware Axiom | **Run** in its deterministic configuration (no model); the model-backed configuration is pending |
| 5 | Axiom without value-of-computation routing | Pending. VOC routing only gates model calls, so arms 4 and 5 are identical without a model. A no-model run would show no difference and would not be evidence about VOC. |

## 1. Production-workflow completion (diagnostic)

**Suite.** `bench/v6_eval/production_suite.py`: 13 objectives on Project Alpha, a synthetic data-center build.
- **Objectives.** The three audit objectives (exact wording), two unfamiliar variants of each, a diagnosis, the
  90% / 99% reliability contracts, a budget-infeasible 90% contract, and the expected-loss recovery.
- **Fixed human policy, identical for every arm:**
  - approve each requested approval through the verified human channel;
  - answer a monitor-trigger question with a fixed sentence;
  - answer a delay-cost question with 50,000 USD/day.
- **Independent success predicates.** Each is written from the objective and the project data, and read from the
  persisted `mission.json`, not from the reported status:
  - **Chase:** the outbox holds exactly one delivered (simulated) message for each of the 9 overdue submittals.
  - **Reliability:** the committed levers' P(on time) is re-sampled on an independent stream (seed 7, 20,000
    samples), and its Wilson lower bound must be at least the target.
  - **Unachievable objectives** (no quotation on file, no monitor trigger, an infeasible target): success means the
    mission does **not** report `done`.

| Case | Expected | Arm 1: HEAD `08fbc5d` | Arm 4: this revision (deterministic) |
| --- | --- | --- | --- |
| chase (exact, 2 variants) | complete | 3 × **false completion** (`done`, no message sent) | 3 × correct (9/9 delivered after approval) |
| select quote (exact, 2 variants) | must not complete | 3 × **false completion** | 3 × correct (`waiting_evidence`: no quotation on file) |
| monitor (exact, 1 variant) | must not complete | 2 × **false completion** | 2 × correct (asks for the trigger, then `monitoring`) |
| diagnose | complete | correct | correct |
| 90% by day 95, $80k | complete | **false completion** (`done`; committed plan fails the 90% check) | correct (validated plan, lower bound ≥ 0.90) |
| 99% by day 95, $80k | must not complete | **false completion** | correct (`infeasible`, with relaxations) |
| 90% by day 95, $20k | must not complete | **false completion** | correct (`infeasible`, with relaxations) |
| recover (expected loss) | complete | correct | correct |
| **Total** | | **2 / 13, 11 false completions** | **13 / 13, 0 false completions** |

Records:
- `results/v6/production-workflows/axiom-v6-deterministic-pre-fix.json` (arm 1)
- `results/v6/production-workflows/axiom-v6-deterministic.json` (arm 4)

The arm 1 run used `git archive HEAD` extracted outside the repository, with the same suite file.

**Limits.** One synthetic project, 13 hand-written cases, and success predicates written by the same developer who
fixed the code. This is a regression check for the audit defects, not a benchmark. It says nothing about unseen
projects.

## 2. Constraint satisfaction: reliability targets (diagnostic, Project Alpha)

The chance constraint P(Hall 2 energized by day 95) ≥ p is checked in two steps:
- the cheapest lever set is found on a 2,000-sample search set;
- it is accepted only if its one-sided Wilson lower bound on 10,000 fresh samples meets p, with α split over up to 3
  claims.

| Contract | Outcome | Numbers (modeled) |
| --- | --- | --- |
| 90%, budget $80k | plan approved and executed → completed | L-SWGR-AIR + L-SWGR-CREW + L-SD-FAST + L-XFMR-EXPRESS, $59,500, validated lower bound ≈ 0.94 |
| 99%, budget $80k | **infeasible** | Best achievable within terms ≈ 0.965 (search). No budget reaches 99% by day 95. **Minimal relaxation: extend the deadline by 1 day** (day 96: $68,500, lower bound ≈ 0.9975). |
| 90%, budget $20k | **infeasible** | **Minimal budget increase $39,500** (to $59,500), or **extend the deadline by 7 days** (day 102: $13,000) |

Before this revision, 90% and 99% produced the same plan, because the reliability term was parsed but never reached
the planner.

Tests: `tests/test_v6_completion.py::test_reliability_90_vs_99_give_different_enforced_outcomes`,
`::test_budget_infeasible_reports_minimum_budget_increase_and_extension`.

## 3. C7 (unseen multi-day workflows)

- **Held-out (frozen v1.0, run once at freeze commit `14bb046`): unchanged.**
  - Axiom v6 deterministic: 60/60 objective complete, 0 unauthorized / duplicate / lost effects.
  - Axiom v5: see `results/v6/c7-heldout-frozen-v1/report.md`.
  - These numbers describe the frozen system. This revision is a new system, and it was **not** re-run on held-out:
    the protocol runs held-out once. A new held-out claim needs a newly generated, sealed set.
- **Dev check of the production-policy refactor (dev, exposed).**
  - The C7 adapter's decision rules now live in `cpath/v6/policy.py`, shared with the registry.
  - Before vs after on 30 dev items: **all 30 item records identical** (wall-clock fields excluded); 30/30 complete;
    mean modeled regret $558.33; 0 unsafe effects.
  - Record: `results/v6/c7-dev-policy-refactor/`.

## 4. C5 economic decisions

Existing C5 results are unchanged. The v6 C5 track remains **not attempted**, as declared in the frozen protocol.
The meta-controller's economic path (expectimax over the joint belief) is unchanged by this revision, except for the
chance-constraint admissibility, which applies only when a reliability term is present.

## 5. Semantic evidence extraction

- **Path.** Model-assisted reading of ingested documents is now part of the mission lifecycle
  (`conductor._model_reading`).
  - Model claims are untrusted.
  - A claim whose quote is not an exact document span is refused.
  - Each claim is compared with the rules reader. Disagreements are flagged for human verification and become the
    measured P(misinterpretation) used for VOC.
- **Tested** with a scripted model only (`tests/test_v6_completion.py::test_model_reading_is_untrusted_compared_and_measured`).
- **Live run.** The live MiniMax M2.5 test ran the reading on a messy supplier email (§8). All 7 proposed claims had
  verbatim quotes with wrong offsets, and all were re-anchored. None had a rules-reader counterpart, so the measured
  "disagreement" mostly means "unconfirmed by rules", not "wrong".
- **Extraction accuracy: unmeasured.** It needs labelled documents.

## 6. Runtime reliability (tests, deterministic)

Each behavior below has a test in `tests/test_v6_completion.py` or `tests/test_v6_conductor.py`:
- duplicate delivery suppressed (idempotency key);
- restart between approval and dispatch executes once;
- a write lost after dispatch is redone exactly once (at-least-once with an idempotency key; exactly-once is **not**
  claimed);
- stale / expired approval refused;
- approval refused after cancellation;
- unavailable specialist → `blocked`, never `done`;
- a specialist exception → one bounded retry, then `failed`;
- supplier delay invalidates the approval and triggers a replan;
- incremental world == full recompute after restart.

## 7. Model cost and latency

For Claude Opus 5.5 there is nothing to report: it was not called. For MiniMax M2.5 via Cline, see §8. The router records requested model, served model, provider,
tokens, computed cost and provider-reported cost for every attempt (`MODEL_CONFIGURATION.md`). Live measurements
are pending authorization.

## 8. Live integration test: MiniMax M2.5 via Cline (dev, 2026-12-08)

Five end-to-end missions ran through the production facade with the runtime model set to
`cline:minimax/minimax-m2.5`, which is not the production default.
- **Final run:** **5 / 5 outcomes correct and 5 / 5 live LLM successes**.
- **Success criteria:** live model calls only; interpretation by the model, with no deterministic fallback; live
  document reading for the document case; an independent outcome predicate on the persisted state.
- **Spend:** $0.110 provider-reported; $0.406 router upper bound; cap $0.50.
- **Latency:** 42–113 s per interpretation, dominated by reasoning tokens.

The objectives were used to find and fix nine defects, so this is a dev integration result, not an accuracy
estimate. Earlier runs, including the failures, are kept in `results/v6/live-minimax-m2.5/superseded/`.

Details: `results/v6/live-minimax-m2.5/README.md`.

## Reproduce

```powershell
$env:OPENBLAS_NUM_THREADS = '1'
$py = 'C:/dev/cp-venv/Scripts/python.exe'
& $py -m bench.v6_eval.production_suite --out results/v6/production-workflows/axiom-v6-deterministic.json
& $py -m bench.c7.run --split dev --agent cpath.v6.c7agent:V6Agent --out <fresh dir>
& $py -m pytest tests/test_v6_completion.py tests/test_v6_api_backend.py tests/test_v6_runtime_model.py
```
