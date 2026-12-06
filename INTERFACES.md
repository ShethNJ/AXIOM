# INTERFACES

Frozen by H1 at 21:00 IST on 2026-12-06. wL-docs updated it for wave 2c from the code at 9b600b9. **If this file and
the code disagree, the code wins.** Signatures below are copied from the code. The contract is `cpath/schemas.py` +
`cpath/registry.py`, at `SCHEMA_VERSION = 2`. This file fixes the **conventions** that the modules share. Changing a
convention needs H1. [CONTRACT.md](CONTRACT.md) explains the models in plain English.

## Data conventions (ProjectState)

- **Day numbers**: integers. Day 0 = `day0_date`; `state.today` is the decision day.
- **Duration uncertainty (V1)**:
  - `Activity.duration.outcomes` = the possible actual durations (days); `probs` has the same length and sums to 1.
  - `nominal_days` = the deterministic value used by diagnose and recover. It must be one of the outcomes.
  - `factors` = names of shared latent factors (KICKOFF_v5 §3).
- **Factor facts.** A factor is a fact whose `value` has `"kind": "factor"`. `cpath.engine.stochastic` accepts
  two shapes:
  - binary: `{"kind": "factor", "name": str, "p_active": p, "shift": {activity_id: days_added_when_active}}`
  - k-state: `{"kind": "factor", "name": str, "states": [{"p": p_0, "shift": {...}}, {"p": p_1, "shift": {...}}, ...]}`

  In state s, `shift[activity]` days are added to that activity's duration. Internally a binary factor is the
  2-state factor [active (p), inactive (1 − p)], so state index 0 = active, and active ⇔ V < p_active under common
  random numbers. Item outcomes are independent of each other and of the factors; a factor acts as an additive
  shift. Malformed factors are reported by `stochastic.unsupported(state)`, and the caller must then return
  `needs_human`. Project Alpha uses binary factors only (`F-FACTOR-NB-CONGESTION`, `F-FACTOR-ROUTE-WINTER`).
- **Delay cost**: a fact with `value = {"kind": "delay_cost", "milestone": id, "usd_per_day": float}` plus the
  optional `"cap_usd": float` and `"steps": [[days_late, extra_usd], ...]`. Its quote is the exact
  liquidated-damages text (Alpha: `F-CONTRACT-LD`).
  - The loss is `chance.DelayLoss`, computed on `late = max(0, finish − required)`:
    `L = min(cap_usd, usd_per_day * late + sum(usd for (days, usd) in steps if late >= days))`.
  - A step fires once lateness reaches `days` (which must be ≥ 1). L is non-decreasing in `late`.
  - `chance.make_delay_loss(value)` accepts a number (the rate), a dict, or a `DelayLoss`, and validates it.
  - A job's `DelayCost` primitive carries a rate only and overrides the fact entirely
    (`chance.delay_loss_from(state, job, milestone)`).
  - No delay cost known → `needs_human`.
- **Reliability target**: a `Probability` primitive in the job. Otherwise a fact with
  `value = {"kind": "reliability_target", "milestone": id, "minimum": float}` (Alpha: `F-OWNER-RELIABILITY`).
- **Scheduled updates (V2)**: a fact with `value = {"kind": "scheduled_update", "day": int, "latent": activity_id,
  "reliability": optional matrix, "name": optional}`. It feeds Q_wait in `voi`.
- **Questions (V2)**:
  - `Question.latent` = the activity id whose own duration outcome the answer reveals.
  - `reliability[i][j]` = P(answer says outcome j | true outcome i) over that activity's outcomes; `None` =
    perfectly reliable.
  - Asked on day t, the answer arrives on day `t + delay_days`.
  - An answer is a pair `(question_id, answer_index)` (`belief.Answer = tuple[str, int]`).
- **Levers over time (V2)**:
  - Price on day t = the cost of the last `cost_schedule` entry with `from_day <= t`, else `cost_usd`. This is
    implemented separately in `optimize.lever_price`, `stochastic.price_at`, `voi.price` and `checker.price_on`.
  - A lever can be bought on day t iff `valid_until_day is None or t <= valid_until_day`.
  - A `reservation` bought on day t costs `reservation.cost_usd` (sunk, not credited). It keeps the lever buyable
    until `t + reservation.hold_days`, at the price of the day the lever is finally bought.
  - `excludes` lists mutually exclusive levers. Contract-v2 `prerequisites` must be in the same set, and
    `mode_of` allows at most one lever per group.

## Contract v2 (2026-12-06 21:35 IST, additive; SCHEMA_VERSION = 2)

New optional fields and classes (see `cpath/schemas.py` and PLAN.md §3):
- `Document`: `version`, `effective_day`, `thread_id`, `supersedes`, `quoted_spans`, and new kinds.
- `Fact`: `subject`, `attribute`, `effective_day`, `doc_version`, `mandatory_verification`,
  `verification[VerificationRecord]`.
- `Precedence.max_lag_days`.
- `Activity`: `resources`, `windows`, `modes[Mode]`.
- `Lever`: `prerequisites`, `mode_of`, `monotone`, `effects`.
- `Quote`; `ProjectState`: `quotes`, `belief_version`.
- Primitives `SpecCompliance` and `Window`.
- Objectives `select_quote`, `coordinate_windows`, `monitor`, `composite`; `JobProgram.sub_jobs`.
- `Envelope`: `assumptions`, `optimality_scope`, `specialist_calls`.
- `Certificate.kind` gains `min_relaxation` and `optimal_over_candidates` (see Certificates below).

A module that meets a v2 field it does not support (modes, max lags, ...) returns `needs_human` with the reason.

## Registries and routing

- **Plugin packages** (`registry.PLUGIN_PACKAGES`): `cpath.analyzers`, `cpath.checkers`, `cpath.specialists`,
  `cpath.ui.panels`, `bench.suites`. `load_plugins()` imports every module in them.
- **Analyzers** today:
  - `diagnose` (needs nothing);
  - `recover` (needs `levers`);
  - `risk` (needs `durations.outcomes`);
  - `ask` (needs `questions`).
  - Every analyzer returns the `Envelope`, and every displayed number must be in `Envelope.result`.
- **Checkers** today: `approval_required`, `budget`, `buffer`, `contact_policy`, `deadline`, `delay_cost`,
  `probability`, `scope`. A primitive without a checker is a failed check in `dispatch.check_all`.
- **Panels** today (order): Status 10, Why 20, Spend 30, Risk 35, Act 40, Ask 40, Reserve 41. Ask and Reserve
  both render from the `ask` analyzer.
- **Dispatch routes** (`cpath/dispatch.py`, H1):

  | Objective | Route |
  | --- | --- |
  | `diagnose_only` | diagnose |
  | `min_cost` | recover |
  | `chase` | the chase job |
  | `max_p_on_time`, `min_expected_loss` | analyzer `risk` |
  | `rank_risks` | analyzer `ask` |

  An analyzer that is not installed → `needs_human`.
- **Bench suites.** `bench/suites/` holds two import shims, so `load_plugins()` registers the suites:
  - `bench/suites/cib.py` imports `bench.construction.suite`, which calls
    `registry.register_suite(CIBSuite("c1"))` and `("c3")` (names `cib-c1`, `cib-c3`);
  - `bench/suites/public.py` imports `bench.public.suite_registry` (suites `p1`, `p2`, `p3`).
  - A suite has `name` and `run() -> list[Verdict]` (`registry.Suite`).
- **Independence:** `gen/` and `bench/oracle*` never import `cpath`. `cpath/engine/checker.py` does not import the
  solver (`stn`, `optimize`, ...). `check.py` enforces both.

## Module APIs (owners in OWNERSHIP.md)

### `cpath.engine.stochastic` (V1 sampler)

- `sample(state, n, seed, lever_ids=(), stream=0) -> SampleSet`.
  - Common random numbers: the uniforms depend only on (seed, stream, n) and the uncertainty structure, never on
    the lever set.
  - `SampleSet.finish[milestone_id] -> np.ndarray[int]`; `SampleSet.on_time(milestone_id, required_day)` treats a
    max-lag violation as a failure.
- `draw(state, n, seed, stream=0) -> Draws` gives base durations (factor shifts included, levers not applied) and
  `outcome_idx`, `factor_state`, `binary_factors`. `Draws.factors_active` is the wave-1 view: binary factors only.
- `evaluate(state, draws, lever_ids=(), net=None) -> SampleSet`.
- `enumerate_exact(state, cap=EXACT_CAP) -> Draws | None` enumerates every scenario with probability weights
  (`EXACT_CAP = 59049`).
- `unsupported(state, job=None) -> list[str]`. A non-empty list means the caller must return `needs_human`.
- `forward(state, durations, lever_ids=())` and `finish_days(state, durations, lever_ids=())`.
- `milestone_stats(finish, required_day, weights=None, kind=None, violated=None, loss=None) -> dict`.
- Sample kinds: `"mc"` (Wilson intervals and lower bounds allowed); `"exact"`; `"exploration"` (importance
  weighted: point estimates only, **never** an interval or lower bound).
- `factor_models(state) -> list[dict]`: normalised binary and k-state factors, sorted by name. Each entry is
  `{name, states: [{"p", "shift"}], binary: bool, fact_id}`.
- `factor_facts(state) -> list[dict]`: the STABLE wave-1 shape `{name, p_active, shift, fact_id}`. For a k-state
  factor, `p_active` is None, `shift` is the per-activity worst case (an upper bound only), and the entry carries
  `states` and `k_state: True`.
- `own_outcome_index(state, draws, activity_id) -> np.ndarray` (STABLE): per sample or scenario, the index into
  `activity.duration.outcomes` of the activity's **own** outcome, before any factor shift. It works on `Draws` (MC
  or exact) and on `SampleSet`s made from them. It raises `ValueError` if the activity has no outcomes or the
  samples carry no outcome index.

### `cpath.engine.belief` (posterior after answers)

STABLE API. The exact posterior changes only the asked activities' outcome distributions:
`p_post(i) ∝ p(i) * prod reliability[i][j]`.

- `likelihood(state, answers, outcome_idx) -> np.ndarray`
- `posterior_weights(state, draws, answers) -> np.ndarray`: normalised weights over the same samples, with no
  re-simulation. For exact draws it includes the prior weights.
- `posterior_probs(state, answers) -> dict[activity_id, list[float]]` and
  `posterior_state(state, answers) -> ProjectState` (both exact).
- `posterior(state, answers, n, seed, lever_ids=(), stream=0, min_ess=MIN_ESS) -> SampleSet` (`MIN_ESS = 500`).
  - Importance reweighting: `.weights` sums to 1, `.ess`, and `.kind == .label == "exploration"`.
  - If ESS < `min_ess`, it resamples from `posterior_state` (stream `RESAMPLE_STREAM + stream`): then
    `.resampled = True`, `.weights = None`, `.kind = "mc"`, `.label = "modeled (posterior)"`.
- `revalidate(state, answers, lever_ids, milestone, minimum, n=10000, seed=0, stream=VALID_STREAM, z=...) -> dict`
  is the only way to state a posterior reliability claim: fresh, unweighted samples with a one-sided Wilson
  lower bound.
- Invalid answers raise `ValueError`, which callers turn into `needs_human`.

### `cpath.engine.chance` (V1 chance-constrained recovery)

- `min_cost_for_reliability(state, milestone, minimum, n_search=2000, n_valid=10000, seed=0, job=None,
  max_usd=None, max_claims=3, alpha=0.05, required_day=None, method="auto") -> dict`.
  - Search on one shared CRN set (stream 0); candidates are ordered by (cost, #levers, ids).
  - The first k = min(max_claims, #candidates) are fixed before any validation. Each is validated on its own fresh
    set of `n_valid` samples with a one-sided Wilson lower bound at α/k (Bonferroni; k = 3 ⇒ z = 2.128).
  - The cheapest candidate with LCB ≥ target is accepted. A candidate with search point estimate ≥ target but
    LCB < target is reported **not accepted**.
  - Search method by number of levers:

    | Levers | Method |
    | --- | --- |
    | ≤ `TENSOR_MAX_LEVERS` = 12 | in-memory finish tensor over every subset |
    | ≤ `MAX_BNB_LEVERS` = 20, all monotone, no max lags | exact branch-and-bound (proof in the module docstring) |
    | ≤ `MAX_LEVERS` = 16 otherwise | exhaustive streaming |
    | anything larger | `needs_human` |
- `min_expected_loss(state, milestone, usd_per_day=None, n_search=2000, n_valid=10000, seed=0, job=None,
  max_usd=None, required_day=None, method="auto", loss=None) -> dict`: argmin of cost + E[delay loss].
  `usd_per_day` may be a number, a dict (rate/cap/steps) or a `DelayLoss`; `loss` is an alias. The result is
  re-estimated on a fresh set.
- `frontier(state, milestone, n_search=2000, seed=0, job=None, max_usd=None, required_day=None) -> list[dict]`:
  the cheapest set at each modelled reliability level. Exhaustive only; `[]` if unsupported or larger.
- **Judge mode:** `recompute(state, target=None, levers_on=(), delay_cost=None, milestone=None,
  required_day=None, n_search=2000, n_valid=10000, seed=0, max_usd=None, validate=True) -> dict`.
  - Runs on the cached finish tensor; the search set is not re-simulated.
  - Returns `selected` (the toggled lever set's stats), `chance` (if `target` is given; `validate=False` returns
    search estimates only, labelled not validated), `expected_loss` (if a delay cost is known), `frontier`,
    `tensor_cache_hit` and `elapsed_ms`.
  - At most 12 available levers, else `needs_human`.
- All probabilities are **modelled** under the stated synthetic distributions. They are the reliability of a
  **fixed** lever set bought today, not of an adaptive policy.

### `cpath.engine.voi` (V2)

- `rank_questions(state, milestone, delay_cost_usd_per_day, today=None, required_day=None, max_usd=None,
  events=None, horizon=None, two_step=True, approval_latency_days=0, committed=(), spent_usd=0.0, n_mc=None,
  seed=0) -> dict`.
  - Production engine: act / ask / reserve+ask / wait under the **joint** belief over every uncertain duration and
    factor. Exact enumeration up to `EXACT_CAP = 20000` scenarios, else CRN Monte Carlo.
  - Lever subsets are enumerated exactly up to `MAX_LEVERS = 8` relevant levers; more are truncated, and this is
    stated in `assumptions`.
  - The recommended decision is one-step, overridden by the two-step lookahead (for ≤ 3 information sources) when
    that is cheaper by more than `TWO_STEP_MARGIN` ($0.01). With the reserve+wait option this fixed findings F4 and F5
    (`tests/test_simulator.py`).
  - The `ask` analyzer passes `approval_latency_days = APPROVAL_LATENCY_DAYS = 1`; the engine default is 0.
- `rank_questions_one_latent(...)` is the wave-1 reference path (one latent at a time through `stn`), kept for
  cross-checks.
- Don't-chase reason codes: `no_flip`, `too_late`, `costs_more`, each with the number behind it.

### Deterministic engine (`stn`, `optimize`, `counterfactual`, `certs`, `scheduler`)

- `optimize.optimize(state, deadlines, budget_usd=None, day=None) -> dict`.
  - Exact over every subset of the levers buyable on `day`. Gains are re-solved, never summed.
  - A subset is valid iff it respects `excludes`, is closed under `prerequisites`, and has at most one lever per
    `mode_of` group.
  - Feasible = valid, within budget, and **every** deadline met jointly. The objective is minimum price, with ties
    broken by (larger minimum slack, fewer levers, sorted ids).
  - At most `MAX_ENUM_LEVERS = 16` candidates; more → status `"unsupported_scale"` (no CP-SAT here, and never a
    greedy answer).
  - `optimize.optimality_certificate(state, res)` builds the optimality certificate.
- `counterfactual.analyze(table, milestone_id, chosen_mask=None)` works over every subset (≤ 16 levers).
  - Flags per lever: `zero_alone`, `zero_impact` (it never helps, for any valid S), `complementary`, `substitutes`.
  - It also reports leave-one-out and pairwise interaction.
  - `analyze_direct(state, levers, milestone_id, chosen=None)` covers singles and pairs only; there `zero_impact`
    is None.
- `scheduler.sequence(state, capacities, milestone_ids=None, max_contending=8, reliability_samples=2000, seed=0)
  -> dict` builds resource-feasible sequencing as a partial-order schedule.
  - It is exact over priority orders for the P50 scenario. Reliability is that of this fixed sequencing policy (a
    lower bound on an adaptive one).
  - More than 8 contending activities → `"unsupported_scale"`.
  - Modes, capacity windows and max lags → `"unsupported"`.
- `certs` builders (solver side): `tight_cycle`, `feasible_schedule`, `inherent_contradiction`, `relaxation`,
  `zero_impact`, `conflicts(state, deadlines=None, k=5)`. Every builder produces something `checker.verify_any`
  accepts.

### Certificates and the independent checker (`cpath.engine.checker`)

- `verify_certificate(cert, state, lever_ids=None, milestone_id=None) -> Verdict` handles `schemas.Certificate`.
- `verify_any(cert_or_dict, state) -> Verdict` handles every kind, as a model or a dict. A malformed certificate is
  a failed verification, never an exception.

| Kind | Model | What it proves |
| --- | --- | --- |
| `infeasible` | `Certificate` | A closed chain of data-implied constraints sums to < 0. With the claim tag `{inherent}`, the cycle has no deadline edge. |
| `feasible` | `Certificate` | A schedule satisfies every network constraint and the stated deadline(s). |
| `zero_impact` | `Certificate` | Lever set L leaves the milestone's earliest finish unchanged. |
| `min_relaxation` | `checker.RelaxationCertificate {claim, deadlines, delta, cycle, schedule, levers}` | A tight cycle of weight exactly −delta shows delta − 1 is infeasible. A schedule meeting every deadline + delta shows delta is feasible. So delta is the minimum relaxation. |
| `optimal_over_candidates` | `checker.OptimalityCertificate {claim, day, candidates, excluded, deadlines, budget_usd, chosen, chosen_cost_usd, chosen_finish, n_subsets, preceding: [SubsetRecord]}` | The chosen subset is feasible. Every subset ordered before it is listed with a failure reason (`deadline`, `budget`, `excludes`, `prerequisite`, `mode`, `tie_break`, `contradiction`), and each is re-checked. The claim covers only the 2^K subsets of the K candidates. |

Claim tags: `{levers: A, B}`, `{milestone: M}`, `{inherent}`. The checker derives everything itself: a
longest-path fixpoint, its own lever application, its own prices and its own subset enumeration.

### Analyzer result keys (Project Alpha, code at 9b600b9)

- **diagnose**: `milestones`, `schedule` (`DiagnoseResult`), plus:
  - `relaxation` ({milestone: min_relaxation certificate});
  - `joint_relaxation` (one min_relaxation certificate for all deadlines relaxed together; d* = max Δ*_m);
  - `conflicts` (up to 5 edge-disjoint negative cycles: witnesses, not Δ*);
  - `unconstrained` (activities with no path to any deadline);
  - `inherent_contradiction`, only when the network has no schedule even without deadlines. Δ* and the schedule
    are then empty and `needs_human` is set.
- **recover**: `milestone_id`, `slip_days`, `effects`, `best_plan`, `infeasible_reason` (`RecoverResult`), plus
  `status`, `deadlines`, `budget_usd`, `notes`, `decision_day`, `candidates`, `excluded_levers`, `prices`
  ({lever: price on the decision day}), `n_subsets`, `n_valid`, `n_feasible`, `optimality` (the
  optimal_over_candidates certificate), `optimality_scope`, `counterfactuals` ({milestone: counterfactual
  analysis}), `plan_finish`, `plan_slack`, `best_reachable`, `cheapest_ignoring_budget` and
  `contradictory_levers`.
- **Default deadlines changed.** Without a `Deadline` primitive, recover now requires **every milestone to meet its
  required day together**. Each is tightened by any `Buffer` on it to (required day − buffer days). With
  `Deadline`s, all of them apply jointly; several on one milestone → the tightest. The "primary" milestone
  (`milestone_id`, `effects`, `slip_days`) is the first job deadline, else the first late milestone, else the
  first milestone.
- **risk**:
  - `milestone_id`, `milestone_name`, `required_day`, `minimum`, `target_source`;
  - `nominal`, `nominal_exact`, `milestones`, `scenario_count`;
  - `deterministic_plan`, `best_plan`, `chance`, `frontier`, `search`, `fixed_policy`, `policy_note`;
  - `delay_loss`, `delay_cost_source`, `delay_cost_usd_per_day`, `expected_loss`;
  - `demo_properties` (keys `"9"`, `"12"`), `max_lag_note`, `notes`, `label`.
  - Plan stats carry `p_on_time`, `p_on_time_ci95`, `p_on_time_lcb`, `p50_day`, `p90_day` (with CIs) and expected
    days late and loss.
- **ask**:
  - `milestone_id`, `milestone`, `required_day`, `today`, `horizon_day`;
  - `act`, `ask`, `wait`, `decision` (`choice`, `question_id`, `reserve`, `lever_ids_now`, `executes_day`, `value`,
    `saving_vs_act`), `dont_chase`, `comparison`, `expiring`;
  - `two_step`, `pairs`, `sequential`;
  - `belief` (`exact`, `method`, `scenarios`, `low_ess`), `best_plan`, `levers_considered`, `assumptions`;
  - `delay_cost_usd_per_day`, `delay_cost_source`, `approval_latency_days`;
  - `budget_usd`, `spent_usd`, `remaining_budget_usd`, `committed`.

### Job runtime (`cpath.runtime`)

`run_job(state, program, events, store_dir=None, floats_fn=None, crash_after_step=None, *,
crash_before_persist=None, transport=None) -> Envelope` runs the chase job. The approval paths are being changed by
wG-runtime (finding F-1); see `cpath/runtime/` on master for the current API.
