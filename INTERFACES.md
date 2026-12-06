# INTERFACES (frozen by H1, 2026-12-06 21:00 IST)

The contract is `cpath/schemas.py` + `cpath/registry.py` (frozen since b85ceca). This file fixes the
**conventions** the Phase-B modules share. Changing anything here needs H1.

## Data conventions (ProjectState)
- **Day numbers**: integers, day 0 = `day0_date`; `state.today` is the decision day.
- **Duration uncertainty (V1)**: `Activity.duration.outcomes` = possible actual durations (days),
  `probs` the same length summing to 1, `nominal_days` = the deterministic value used by diagnose/recover
  (must be one of the outcomes). `factors` = names of shared latent factors (see KICKOFF_v5 §3);
  factor definitions live in facts with `value = {"kind": "factor", "name": str, "p_active": float,
  "shift": {activity_id: days_added_when_active}}`.
- **Delay cost**: a fact with `value = {"kind": "delay_cost", "milestone": id, "usd_per_day": float}`
  (contract liquidated damages, exact quote). A `DelayCost` primitive in the job overrides it.
  Loss L = usd_per_day * max(0, finish_day - required_day). No delay cost known -> needs_human.
- **Reliability target**: a `Probability` primitive in the job; default for the demo is a fact with
  `value = {"kind": "reliability_target", "milestone": id, "minimum": float}`.
- **Questions (V2)**: `Question.latent` = an activity id whose duration outcome the answer reveals.
  `reliability[i][j]` = P(answer says outcome j | true outcome i) over that activity's outcomes;
  `None` = perfectly reliable. Asked on day t, the answer arrives on day `t + delay_days`.
- **Levers over time (V2)**: price on day t = cost of the last `cost_schedule` entry with from_day <= t
  (else `cost_usd`). A lever can be bought on day t iff `valid_until_day is None or t <= valid_until_day`.
  A `reservation` bought on day t costs `reservation.cost_usd` (sunk, not credited) and keeps the lever
  buyable until `t + reservation.hold_days` at the price of the day it is finally bought.
  `excludes`: mutually exclusive levers.

## Module APIs (owners in OWNERSHIP.md)
- `cpath.engine.stochastic`: `sample(state, n, seed, lever_ids=()) -> SampleSet` (common random numbers:
  same seed => same underlying draws for every lever set); `SampleSet.finish[milestone_id] -> np.ndarray[int]`.
- `cpath.engine.chance`: `min_cost_for_reliability(state, milestone, minimum, n_search=2000,
  n_valid=10000, seed=0) -> dict` and `frontier(state, milestone, ...) -> list[dict]`.
- `cpath.engine.voi`: `rank_questions(state, milestone, delay_cost_usd_per_day, today=None) -> dict`
  with keys `act`, `ask` (per question: Q_ask, net_value, best A0/R), `wait`, `decision`, `dont_chase`
  (reason codes no_flip | too_late | costs_more with the number behind each).
- Analyzers register via `registry.register_analyzer`: `risk` (needs durations.outcomes), `ask` (needs questions).
- Panels register via `registry.register_panel`: `Risk` (STATUS P50/P90/P(on time) + frontier), `Ask`, `Reserve`.
- Every analyzer returns the `Envelope`; every displayed number must be in `Envelope.result`.
- `gen/` and `bench/oracle*` never import `cpath` (checked by check.py).

## Contract v2 (2026-12-06 21:35 IST, additive; SCHEMA_VERSION = 2)
New optional fields/classes (see cpath/schemas.py, PLAN.md §3): Document.version/effective_day/thread_id/
supersedes/quoted_spans and new kinds; Fact.subject/attribute/effective_day/doc_version/mandatory_verification/
verification[VerificationRecord]; Precedence.max_lag_days; Activity.resources/windows/modes[Mode];
Lever.prerequisites/mode_of/monotone/effects; Quote; ProjectState.quotes/belief_version; primitives
SpecCompliance, Window; objectives select_quote/coordinate_windows/monitor/composite; JobProgram.sub_jobs;
Envelope.assumptions/optimality_scope/specialist_calls.
- **Scheduled updates (V2)**: fact `value = {"kind": "scheduled_update", "day": int, "latent": activity_id,
  "reliability": optional matrix, "name": optional}` (accepted from wE-voi).
- **Delay loss (V1)**: delay_cost fact may add optional `"cap_usd"` and `"steps": [[days_late, extra_usd], ...]`.
- A module that does not support a v2 field it encounters (e.g. modes, max lags) returns needs_human with the reason.
