# R-math review: STN, recovery, stochastic / chance, VOI, checkers

Reviewer: R-math, a fresh Claude Opus 5.5 session that wrote none of this code. Same vendor as the authors:
this review is an independent implementation and session, not a different model.
Reviewed: master `508209e`. The engine, analyzers and checkers are unchanged since the engine wave-2 merge
`4f03b47`. I started on `ff41d25`; the findings that wave 2 fixed are listed in a separate section below.
Tests: `tests/review/test_review_math.py`. Each open finding is an `xfail(strict=True)` test that fails on
production at the intended assertion. I confirmed this with `--runxfail`. When a finding is fixed, its test
XPASSes and turns the gate red; remove the marker at that point. Gate: `python check.py` is **GREEN**
(337 passed, 2 skipped, 22 xfailed; 20 of the xfails are this file's).

Severity rule applied:
- **critical**: a number or decision shown on the demo can be wrong, or the production pipeline emits a
  certificate that verifies a false claim.
- **major**: wrong on reachable inputs, or a checker that would pass a wrong result. A checker that trusts a
  solver-reported number counts here.
- **minor**: wording, edge cases, or fail-closed false alarms.

**No open finding is critical**, and none changes a Project Alpha demo number: Alpha has one milestone, 7 levers,
no caps or max lags, and the job texts compile to the contract day. All demo-verify properties (99/99) pass.

## Open findings

| id | sev | module | claim | counterexample | expected vs actual | suggested fix | test |
|---|---|---|---|---|---|---|---|
| R-MATH-1 | major | analyzers/risk.py (+ checkers) | The chance-constrained plan meets the job's reliability target | Job = Deadline(M, day 8) + Probability(M, 0.9); contract day 10; X ∈ {6, 9} at p = .5; E (-3 d, $1,000) | Expected: buy E, because P(X ≤ 8) is 0.5 without levers and 1.0 with E. Actual: "no levers, P = 100 %", computed against day 10. The deadline check (nominal finish 6 ≤ 8) and the probability check both pass | Use the job Deadline day as `required_day` in `chance.*` and `frontier` (the APIs already accept it). Put the day in the result and make `check_probability` compare it with the job | `test_r1_risk_ignores_job_deadline_day` |
| R-MATH-2 | major | engine/chance.py `min_expected_loss`, `_search_tensor`; engine/voi.py `Joint` | Expected loss treats a max-lag violation as a failure | A (5 d) → B (release 10) with lag 0 and max lag 0; A → C (1 d); M = C, required day 6, $1,000/day. The STN puts C's finish at day 11 | Expected: loss ≥ $5,000 (or needs_human). Actual: P(on time) = 0, but the expected delay loss is $0 (chance) and Q_act is $0 (VOI). Both use the ASAP finish of a schedule that violates the max lag | When a sample violates a max lag, either use the least feasible schedule's finish for the loss or refuse. VOI calls `finish_days`, which drops the `violated` mask | `test_r2_expected_loss_ignores_max_lag_violation`, `test_r2_voi_ignores_max_lag` |
| R-MATH-3 | major | engine/voi.py | VOI respects lever v2 fields | (a) L (-10 d, $1k) has prerequisite P ($20k). (b) L targets unrelated B, with `effects` [(X, 10)] | (a) Expected Q_act $21,000 for {P, L}; actual $1,000 for {L}, which ignores the prerequisite. (b) Expected $1,000 for {L}; actual $50,000, because `relevant_levers` filters on `target` only and drops L | Enforce prerequisites in `Joint.compat`, as `optimize._problems` does. Compute relevance from `stn.lever_effects` | `test_r3_voi_ignores_prerequisites`, `test_r3_voi_drops_lever_acting_through_effects` |
| R-MATH-4 | major | engine/voi.py, analyzers/ask.py | The delay loss in VOI honours cap_usd and steps (INTERFACES v1) | X ∈ {10, 20} at p = .5, required day 10, $1k/day with a $2k cap; E (-10 d) costs $3k | Expected Q_act $1,000 (do nothing). Actual $3,000 (buy E): the cap is dropped. The risk engine handles this correctly | Pass `chance.DelayLoss` into `Joint` and use it for `L[A, s]` | `test_r4_ask_act_value_ignores_cap` |
| R-MATH-5 | major | engine/voi.py `make_joint` | VOI's "act" option is the cheapest lever set | 11 relevant levers: U0..U9 (-1 d, $3k each) and E (-10 d, $5k). X ∈ {10, 20}, $10k/day | Expected Q_act $5,000 with {E}. Actual $30,000 with all ten U's: only the 10 cheapest levers are enumerated. The truncation appears only in `assumptions`; the decision is not flagged needs_human | Return needs_human (`unsupported_scale`) when levers are truncated, or enumerate 11 or more (2^11 × scenarios is small here). Never drop levers by price | `test_r5_voi_drops_expensive_decisive_lever` |
| R-MATH-6 | major | engine/checker.py `verify_relaxation` (and the same pattern in `verify_optimality`) | min_relaxation certificate proves Δ* for the milestone | Network with Δ* = 6 against the required day 5. Certificate {deadlines: {M: 11}, delta: 0, claim "No relaxation needed for M"} | Expected: rejected. Actual: passes. The verifier only checks that `deadlines` names milestones, never that the days are the state's required days (or the job's). `optimal_over_candidates` also trusts its own `deadlines`; recover's feasible certificate ties the chosen plan to the state, but cheaper subsets are judged against the stated days | Compare `deadlines` with the state's required days, or with explicit job days passed to the verifier. Echo the deadline in the claim tag | `test_r6_relaxation_certificate_deadlines_not_tied_to_state` |
| R-MATH-7 | major | checkers/schedule_checks.py `check_deadline`, checkers/composite_checks.py `check_buffer` | The checkers confirm that the plan meets the deadline or buffer | A 10 d, required day 8. The plan dict reports `new_earliest_day` 5 (buffer case: 9) | Expected: fail, because the re-derived finish is day 10. Actual: pass. Both read the solver's number. With R-MATH-1 this is how a wrong risk answer gets past dispatch | Re-derive the finish from the state plus `lever_ids` with the checker's own `_Net` forward pass (checker.py already has it) | `test_r7_check_deadline_trusts_reported_finish`, `test_r7_check_buffer_trusts_reported_finish` |
| R-MATH-8 | major | checkers/risk_checks.py `check_probability` | Bonferroni is applied over the claims displayed | 3 claims are displayed; the accepted claim has 9,050/10,000 at z = 1.645 (alpha 0.05) | Expected: reject, because at z_{0.05/3} = 2.128 the LCB is 0.89858 < 0.90 (arithmetic in the test docstring). Actual: pass (LCB 0.90012). The checker only requires z ≥ 1.645 | Require `alpha <= 0.05 / len(plan["claims"])` (or `k_claims`) and z = Φ⁻¹(1 − alpha) | `test_r8_checker_does_not_enforce_bonferroni` |
| R-MATH-9 | minor | engine/checker.py `infeasible` | The infeasibility certificate supports the stated chain and day count | A (10 d) and B (8 d) both precede C; required day 5. The cycle runs via B (total −4), with the claim "B → C needs 9 days" | Expected: reject, because the binding chain is A → C, 11 days. Actual: pass. Any negative cycle verifies, and the claim text is never re-derived. Δ* itself is now certified by `min_relaxation`, so this is only claim wording | Parse the chain and day count from a tag and check `total == required − own EF` | `test_r9_non_tight_cycle_with_false_claim_verifies` |
| R-MATH-10 | minor | engine/checker.py `feasible` | A feasible plan certificate proves an executable plan | Levers L1 and L2 exclude each other, and L2 expired on day −5. The certificate uses both | Expected: reject. Actual: pass. Admissibility is checked only by the optimality certificate, so a standalone feasible certificate (for example over MCP) can certify an unbuyable plan. The stated cost is not checked either | Check excludes, prerequisites, mode, expiry on `state.today`, and price for `{levers: …}` | `test_r10_feasible_certificate_ignores_excludes_and_expiry` |
| R-MATH-11 | minor | analyzers/recover.py + checker `feasible` | A job may relax the contract date | Contract day 8; job asks for day 9; L (-1 d, $5) reaches day 9 | Expected: plan {L} accepted. Actual: needs_human with "deadline 9 … looser than state" (a false alarm, fail-closed) | Let the verifier take the job's deadlines and say in the claim that they are the job's, not the contract's | `test_r11_later_job_deadline_false_needs_human` |
| R-MATH-12 | minor | engine/chance.py | Lower bounds come from fresh samples; validation sets are never reused after re-tuning | (a) The "unreachable" message shows `wilson_lower` on the search set, the same set used to pick `best`. (b) Two calls with targets 0.75 and 0.70 validate rank i on the same (seed, stream 1+i) | (a) The bound is optimistic once exclusions or a budget make the selection non-trivial. (b) Re-tuning the target in judge mode re-uses validation samples already seen | (a) Validate `best_achievable` on a fresh stream, or drop the bound. (b) Derive the validation stream from a per-call counter or a hash of (target, required_day, candidates) | `test_r12_unreachable_bound_uses_selection_sample`, `test_r12_validation_streams_reused_across_targets` |
| R-MATH-13 | minor | analyzers/recover.py `lever_effect` / `add_synergy` | The reason text for a zero-gain lever | A (10 d) and B (8 d) precede C; required day 15. LA: A −5 d; LB: B −5 d | LB alone gains 0 and the pair gains 5 against LA's 2. The counterfactual table flags LB `complementary`, but the displayed reason says it "cannot move M". Synergy is only searched for levers with float ≤ 0 and only among the plan's levers | Build the reason from `counterfactual.analyze` (complementary_with) | `test_r13_positive_float_synergy_missed` |
| R-MATH-14 | minor | engine/voi.py `outcome_index` | Imperfect answers use exact Bayes | X outcomes [10, 10, 20], probs [.3, .3, .4], with an asymmetric reliability matrix | Expected value if free and instant: $4,200 (by hand and brute force). Actual: $8,400. Duplicate outcome values all map to index 0 | Use `stochastic.own_outcome_index` (from `Draws.outcome_idx`), or reject duplicate outcomes in `unsupported()` | `test_r14_duplicate_outcomes_break_bayes` |
| R-MATH-15 | minor | checkers/composite_checks.py `check_delay_cost` | The engine used the job's delay cost | The result says $20,000/day, but its expected loss was computed at $1/day | Expected: reject. Actual: pass. The checker compares the rate the engine reports, not the losses | Recompute one expected-loss figure from the reported days-late distribution, or compare `expected_loss.usd_per_day` / `delay_loss` with the job | `test_r15_check_delay_cost_trusts_reported_rate` |
| R-MATH-16 | minor | engine/stn.py `joint_relaxation_search` / `_relax_upper` | Joint d* is found by binary search | A → B with lag −60 and max lag −50, so EF(A) = 50; required day 10 | Expected: Δ* = 40. Actual: `InherentContradiction("no deadline relaxation is consistent")` is raised from diagnose. The upper bound (Σd + Σ positive lags + max release) ignores the push of a negative max lag | Add Σ max(0, −max_lag) to the bound, or bound by EF from `compute_schedule` | `test_r16_negative_max_lag_breaks_joint_relaxation_bound` |

## Found on ff41d25, fixed by the engine wave-2 merge (verified; kept as regression guards)

| was | what | guard test |
|---|---|---|
| critical | `Precedence.max_lag_days` was ignored by the STN, diagnose and the checker, so a contradictory network got a verified "feasible" certificate | `test_fixed_max_lag_contradiction_is_inherent`, `test_fixed_checker_rejects_max_lag_violation`, `test_fixed_sampler_counts_max_lag_violation_as_failure` |
| major | Lever `prerequisites`, `mode_of` and `effects` were ignored by recover | `test_fixed_v2_lever_fields_in_recover` |
| major | Activity `modes` and `windows` were not refused | `test_fixed_modes_and_windows_fail_closed` |
| major | recover silently used only the first 16 levers (a $10 solution as the 17th lever reported "impossible") | `test_fixed_recover_over_16_levers_fails_closed` (now `unsupported_scale`) |
| major | recover restored only the first late milestone | `test_fixed_recover_restores_every_late_milestone` |
| major | Delay-loss cap and steps were dropped by the risk engine | `test_fixed_risk_expected_loss_honours_cap` |
| major | `check_budget` priced levers at `cost_usd`, not the price on day t | `test_fixed_check_budget_uses_price_on_day` |
| major | Δ* minimality was not certified (no min_relaxation) | `test_ok_min_relaxation_certificate_is_tight_and_minimal` |
| minor | Negative lags (leads) were refused as "maximum-lag" | `test_fixed_negative_lag_is_supported_by_sampler` |

## Confirmed correct (tricky cases, passing tests)

- **Difference-constraint direction and Δ\***. Hypothesis, 300 random DAGs with up to 7 activities, releases
  (including negative ones), leads and lags, and a milestone on any activity. diagnose's `slip_days` equals the
  brute-force minimum integer relaxation, found with my own Bellman-Ford consistency check. The infeasibility
  cycle is tight (total = −Δ\*). ES ≤ LS + Δ\*. The min_relaxation certificate verifies; `delta − 1` and
  `delta + 1` are rejected. Test: `test_ok_delta_star_is_min_relaxation_and_cycle_is_tight`.
- **Bellman-Ford with a virtual source** finds a negative cycle that cannot be reached from Z (F-3).
  `d* = max_m Δ*_m` is correct for upper-bound deadlines, because the earliest schedule is the least solution;
  I checked the argument by hand. The ES/LS formulas with max lags (`−d0(v,Z)`, `min_m R_m + d0(m.f, v.s)`)
  are correct as long as no max lag is negative (see R-MATH-16 for that case).
- **Sampler = STN per sample**. Each of 60 samples × 4 lever sets is re-solved by the deterministic STN, with a
  factor shift, a release advanced below day 0, shortening past zero, and both a lead and a lag. Every finish
  day agrees.
- **Exact enumeration with a shared factor**: P(on time) and E[days late] match a hand enumeration over
  (factor, A, B).
- **Wilson / Bonferroni in chance**: z = Φ⁻¹(1 − 0.05/k), where k is the number of claims validated and
  displayed. Each claim gets its own fresh stream, distinct from the search stream. The stated LCB equals a
  one-sided Wilson bound recomputed from scratch, on unweighted samples. Weighted (posterior) estimates carry
  no interval (`milestone_stats(kind="exploration")`). `belief.posterior_state` is the exact posterior, because
  priors over outcome indices are independent.
- **The branch-and-bound proof** in chance.py is sound: levers only lower event times, prices are ≥ 0, and B&B
  is disabled with max lags or `monotone=False`. The prerequisite check at the leaves keeps the bound a
  relaxation.
- **VOI reservation accounting**, with a 1-day approval latency and a price rise on the answer day. Q_act is
  $14,000. Reserve+ask is $8,600 = 1,000 + 2,000 + 0.4 × 14,000, with the hold counted once. With the price
  rising to $16,000 from day 3, it is $9,400: the price is the one on the day of purchase, as INTERFACES
  requires. Ask alone is $41,000.
- **Imperfect-answer Bayes in VOI**: Hypothesis, 40 random 3×3 reliability matrices and priors.
  `value_if_free_and_instant` equals the brute-force Bayes value (for distinct outcome values; see R-MATH-14).
- I checked by reading, and the existing tests cover it: sunk committed levers are applied and never charged
  again, and the remaining budget binds every branch. Commit-before-answer is only offered for levers that
  expire or get dearer, and deferring is never worse otherwise (I checked the argument). The finite horizon
  locks the plan after `horizon_day`. Two-step ≤ one-step, and expectimax ≤ two-step (tests/test_voi.py).
- **Optimality certificate** (`verify_optimality`): it re-derives prices on the day, availability, excludes,
  prerequisites and mode groups. It re-solves every subset that costs no more than the chosen one with its own
  forward pass. The scope wording ("cheapest among the 2^K subsets of these K levers on day d") matches what is
  searched.

## Not checked or out of scope

- `cpath/engine/scheduler.py` (resource partial-order schedules, B5) and `checker.verify_sequence`. I did not
  review them. The claim "lower bound on an adaptive policy" is unverified here.
- gen/oracle.py, gen/expectimax.py and gen/simulator.py were read only as far as needed. I relied on
  tests/test_oracle.py for oracle agreement and did not duplicate it.
- LCB coverage ≥ 95 % by simulation (plan D acceptance), and the MC-vs-exact 3-SE acceptance, were not re-run.
- VOI modelling assumption: a lever's effect does not depend on the day it is bought. It is stated in
  `assumptions`, but it lets a "shorten X" lever bought after X has started still count in full, which is
  optimistic. I did not count it as a defect because it is disclosed. The default horizon is the required day,
  which partly hides the effect.
- The judge-mode `recompute` timing (< 2 s) and the tensor-cache invalidation key were read, not stress-tested.
  The key covers activities, precedences, factors, levers with today's price and availability, timing and
  sampling. Required days are deliberately left out, and that is correct because F does not depend on them.
- Runtime, the evidence compiler, the IR compiler and the UI are outside R-math scope. I did check that the rule
  compiler only ever produces Deadline.day equal to the contract day minus any buffer. That is why R-MATH-1 is
  not reachable from the demo's job texts, only from typed JobPrograms (API or MCP).
