# CriticalPath contract (human-readable summary)

This file summarizes the code. If it disagrees with `cpath/schemas.py`, `cpath/registry.py`, `cpath/dispatch.py`
or `cpath/mcp_server.py`, the code is right and this file is out of date. It was updated by reading those files
at master 9b600b9 (MCP and approval sections: 9b5f6a7), `SCHEMA_VERSION = 2`. v2 is additive: every new field has a default, so v1 project files load
unchanged. Fields marked (v2) below are new in v2.

Contract rules (from the `schemas.py` docstring):
- Fields are only **added**, never renamed or removed. `SCHEMA_VERSION` is bumped when a field is added.
- Fields marked (V1) to (V4) are reserved for later modules and stay `None` or empty until those modules exist.
- Time is in **integer project days**. Day 0 is `ProjectState.day0_date`; `ProjectState.today` is the decision day.
- All models are pydantic v2 `BaseModel`s, so every object serializes to JSON with `.model_dump()` and
  validates with `.model_validate(...)`.

## 1. The Envelope: what every tool returns

Every analyzer, MCP tool and job returns one `Envelope`.

| Field | Type | Meaning |
| --- | --- | --- |
| `run_id` | str | 12-hex-character id of this run (`cpath.project.new_run_id`) |
| `analyzer` | str | who produced it: `diagnose`, `recover`, `dispatch`, `job:chase`, ... |
| `result` | dict | the payload, e.g. a `DiagnoseResult` or `RecoverResult` dumped to a dict. Every number a UI shows must come from here. |
| `sources` | list[`SourceRef`] | the evidence the answer rests on (document id, character span, exact quote) |
| `confidence` | float, default 1.0 | the analyzer's confidence; hand-offs use 0.0 |
| `needs_human` | bool, default false | true when the answer must not be acted on without a person |
| `reason` | str or null | why `needs_human` is true (or why the result is limited) |
| `checks` | list[`Verdict`] | independent checks that ran: `{check, passed, detail}` |
| `usage` | list[`ModelUsage`] | every model call made: `{model, tokens_in, tokens_out, cost_usd, latency_ms, cached}`; empty when no model was called (the demo path) |
| `assumptions` (v2) | list[str] | modelling assumptions the result depends on |
| `optimality_scope` (v2) | str | what an optimality claim covers, e.g. "exact over the 128 subsets of 7 levers valid on day 0" |
| `specialist_calls` (v2) | list[dict] | conductor log: specialist, input/output hash, latency_ms, model |

Exception: the MCP tool `verify_certificate` returns a bare `Verdict` (`{check, passed, detail}`), not an Envelope.

**Hand-off rule.** Errors are never raised to the caller. The MCP tool wrappers and `dispatch.do_job` catch failures
and return an Envelope with `needs_human: true`, `confidence: 0.0`, an empty or partial `result`, and the reason.
`dispatch.do_job` also sets `needs_human` when any constraint check fails.

## 2. Evidence

- **`SourceRef`** `{doc_id, start, end, quote}`. `quote` must equal `document.text[start:end]`;
  `cpath.project.quote_ok(state, src)` checks this.
- **`Document`** `{doc_id, kind, sender, sent_day, subject, text}`, plus (v2) `version`, `effective_day`,
  `thread_id`, `supersedes` (the doc_id it corrects) and `quoted_spans` (spans that quote earlier messages and are not
  new claims). `kind` is one of `email`, `submittal_log`, `schedule`, `po`, `note`, and (v2) `contract`,
  `shipping_notice`, `quote`, `spec_sheet`, `inspection_report`.
- **`Fact`** `{id, value, source, role, authority, confidence, alternatives}`, plus (v2) `subject`, `attribute`,
  `effective_day`, `doc_version`, `mandatory_verification` (engineering/legal fact: a human confirms it before
  consequential use) and `verification` (list of `VerificationRecord`). `role` is one of `required`, `committed`,
  `forecast`, `actual`, `other`. `alternatives` (V4) is a list of `Reading {value, probability, note}`.
- **`VerificationRecord`** (v2) `{level, verdict, by, day, cost_usd, note}`. `level` is `code`, `model`, `human` or
  `stakeholder`; `verdict` is `confirmed`, `refuted` or `unclear`.

## 3. The project (`ProjectState`)

`ProjectState {schema_version, project_id, name, day0_date, today, documents, facts, activities, precedences,
milestones, levers, submittals, questions}`, plus (v2) `quotes` and `belief_version` (bumped whenever the belief
changes; part of the plan hash). It has the lookup helpers `doc()`, `fact()`, `activity()`, `lever()`,
`milestone()` and `sources_for(fact_ids)`.

| Model | Fields | Meaning |
| --- | --- | --- |
| `Duration` | `nominal_days`; (V1) `outcomes`, `probs`, `factors` | deterministic duration, plus an optional discrete distribution and shared latent factors |
| `Activity` | `id, name, package, duration, release_day, fact_ids`; (v2) `resources`, `windows`, `modes` | `release_day` = "not before": start >= release_day. `resources` = resource -> units used while running; `windows` = booking-window start days (start snaps to the next one); `modes` = alternative execution modes (the risk sampler refuses them) |
| `Mode` (v2) | `id, duration, cost_usd, resources` | one alternative way to execute an activity |
| `Precedence` | `before, after, lag_days=0, fact_ids`; (v2) `max_lag_days` | `after.start >= before.finish + lag_days`, and (v2) `after.start - before.finish <= max_lag_days` |
| `Milestone` | `id, name, activity, required_day, fact_ids` | reached when `activity` finishes; required `finish <= required_day` |
| `Lever` | `id, name, kind, target, effect_days, cost_usd, owner_role, excludes, fact_ids`; (V2) `valid_until_day, cost_schedule, reservation`; (v2) `prerequisites, mode_of, monotone, effects` | `kind` is `shorten` (days off the target's duration) or `advance_release` (release moves earlier). `excludes` = levers it cannot be combined with; `prerequisites` = levers that must also be bought; `mode_of` = at most one lever per mode group; `monotone: false` = enumerated only, never pruned; `effects` = extra (activity, days) effects of the same kind |
| `Quote` (v2) | `id, vendor, package, price_usd, lead_time_days, valid_until_day, attributes, fact_ids` | a vendor quotation |
| `Reservation` (V2) | `cost_usd, hold_days` | pay now to keep a lever buyable longer |
| `Submittal` | `id, title, package, vendor, vendor_email, due_day, status, gates_activity, fact_ids` | `status` is `open`, `submitted`, `approved`, `approved_as_noted` or `revise_resubmit`; `gates_activity` cannot start until it is approved |
| `Question` (V2) | `id, latent, cost_usd, delay_days, owner_role, reliability` | a question whose answer reveals the outcome of activity `latent`, arriving `delay_days` later; `reliability[i][j]` = P(answer j given true outcome i), `None` = perfectly reliable |

Further data conventions (factor facts, delay-cost facts, reliability targets, lever prices over time) are fixed in
[INTERFACES.md](INTERFACES.md).

## 4. Analyzer results

**Distance-graph constraint.** `Constraint {kind, frm, to, weight, description, sources}` means
`t[to] - t[frm] <= weight`. Nodes are `Z` (day 0), `<activity>.s` and `<activity>.f`. `kind` is `duration`,
`precedence`, `release` or `deadline`.

**`Certificate {kind, claim, constraints, total, schedule}`**, five kinds. The last two carry extra fields and are
validated as `RelaxationCertificate` / `OptimalityCertificate` (defined in `cpath/engine/checker.py`).
`checker.verify_any(cert, state)` dispatches on `kind` and verifies any of the five:

| kind | What it asserts | How `cpath/engine/checker.py` re-checks it (without importing the solver) |
| --- | --- | --- |
| `infeasible` | `constraints` form a cycle whose weights sum to `total` < 0, so the stated network cannot meet the deadline | every edge weight must be implied by the raw project data; consecutive edges must chain; the sum must equal `total` and be negative; every quote must pass `quote_ok` |
| `feasible` | `schedule` (node -> day) satisfies every constraint of the network, with the levers named in the claim applied | every structural constraint and every stated deadline must hold in `schedule`; `Z` must be 0 |
| `zero_impact` | applying the levers in the claim does not move the milestone's earliest finish | recomputes the earliest finish with and without the levers |
| `min_relaxation` (v2) | the deadlines must be relaxed by exactly `delta` days: relaxing by `delta − 1` leaves a negative `cycle`, and `schedule` meets every deadline + `delta` | re-checks both halves (on Alpha: "relaxing by 6 leaves a cycle of weight -1; the schedule meets every deadline + 7") |
| `optimal_over_candidates` (v2) | the `chosen` lever set is the cheapest that meets the deadlines among all subsets of the stated `candidates` on `day` | re-checks every subset costing no more than the chosen one and confirms each fails (on Alpha: 128 subsets of 7 levers, 7 cheaper-or-equal ones fail) |

The MCP tool `verify_certificate` calls `verify_any`, so it accepts all five kinds (fixed on master in 13cce99).

The claim carries machine-readable tags `{levers: A, B}` and `{milestone: M}` that the checker reads.

| Model | Fields |
| --- | --- |
| `ScheduleRow` | `activity_id, name, es, ef, ls, lf, total_float` (float relative to milestone required days; negative = late) |
| `MilestoneStatus` | `milestone_id, required_day, earliest_day, slip_days` (Δ* = max(0, earliest − required)), `feasible, binding_chain, certificate`; (V1) `p_on_time, p_on_time_lcb` |
| `DiagnoseResult` | `milestones: [MilestoneStatus], schedule: [ScheduleRow]` |
| `LeverEffect` | `lever_id, name, cost_usd, days_gained, zero_impact, reason, certificate` |
| `RecoveryPlan` | `lever_ids, cost_usd, new_earliest_day, feasible, certificate` |
| `RecoverResult` | `milestone_id, slip_days, effects: [LeverEffect], best_plan, infeasible_reason` |

The analyzers add further keys to `result` beyond these models. `diagnose` adds `relaxation`, `joint_relaxation`,
`conflicts` and `unconstrained`. `recover` adds `optimality`, `optimality_scope`, `prices`, `counterfactuals` and more.
There are also the `risk` and `ask` analyzers. All of these are listed in [INTERFACES.md](INTERFACES.md).

## 5. Job language (`JobProgram`)

`JobProgram {job_id, raw_text, objective, constraints, confidence, compiler}`, plus (v2) `sub_jobs` (a composite
job's decomposition, depth 1). `objective` is one of `min_cost`, `min_expected_loss`, `max_p_on_time`,
`diagnose_only`, `rank_risks`, `chase`, and (v2) `select_quote`, `coordinate_windows`, `monitor`, `composite`.
`compiler` is `"rules"` or the id of the model that compiled it.

`constraints` is a list of **primitives**, discriminated by `type`:

| type | Fields | Checker registered today |
| --- | --- | --- |
| `deadline` | `milestone, day` | yes (`cpath/checkers/schedule_checks.py`) |
| `budget` | `max_usd` | yes (`schedule_checks.py`) |
| `contact_policy` | `rule` (`voi_positive_only`, `all_overdue`, `none`), `overdue_days` | yes (`policy_checks.py`) |
| `approval_required` | `action_kind` (e.g. `send_email`, `place_order`) | yes (`policy_checks.py`) |
| `scope` | `packages, halls` | yes (`policy_checks.py`) |
| `probability` (V1) | `milestone, minimum` | yes |
| `delay_cost` (V1) | `milestone, usd_per_day` | yes |
| `buffer` (V3) | `milestone, days` | yes |
| `resource_capacity` (V3) | `resource, capacity, windows` | not at master 9b600b9 |
| `trigger` (V3) | `metric` (`p_on_time`, `float_days`, `expected_days_late`, `cost_to_target`), `milestone, op` (`<`, `<=`, `>`, `>=`), `threshold` | not at master 9b600b9 |
| `spec_compliance` (v2) | `package, requirements: [SpecRequirement {attribute, op, value, unit, mandatory}]` | not at master 9b600b9 |
| `window` (v2) | `activity, earliest, latest` (the activity must start inside the window) | not at master 9b600b9 |

The checkers registered at master 9b600b9 are `approval_required`, `budget`, `buffer`, `contact_policy`,
`deadline`, `delay_cost`, `probability` and `scope`. README's generated block lists the live set.

A primitive without a registered checker is reported by `dispatch.check_all` as a **failed** check
("no checker registered for this constraint type"), so the job ends in `needs_human`. Triggers are typed data for an
allowlisted evaluator; nothing is passed to `eval`.

## 6. Runtime

| Model | Fields | Meaning |
| --- | --- | --- |
| `Event` | `seq, day, kind, payload` | `kind` must be registered in `registry.EVENT_KINDS` |
| `OutboxMessage` | `key, job_id, action_id, to, subject, body` | `key` is the idempotency key: sha256 over job id and action id; the transport refuses duplicates |
| `Approval` | `action_id, plan_hash, approved_by, day` | valid only for the plan hash it names |
| `JobState` | `job_id, program, status, step, plan_hash, data` | `status`: `pending`, `running`, `waiting_approval`, `waiting_event`, `done`, `needs_human` |

Registered event kinds: `email_received`, `submittal_reply`, `approval_given`, `approval_revoked`, `tool_failed`,
`restart`, `day_advanced`, `approval_requested`, `document_ingested`. Job stores live in `var/jobs/<job_id>/`.

## 7. Plug-in registries (`cpath/registry.py`)

A new capability is a new file plus one `register_*` call at import time. `load_plugins()` imports every module in
`cpath.analyzers`, `cpath.checkers`, `cpath.specialists` (v2; the package is not on master yet), `cpath.ui.panels`
and `bench.suites`.

| Registry | Register with | Contract |
| --- | --- | --- |
| `ANALYZERS` | `register_analyzer(obj)` | object with `name`, `description` (becomes the MCP tool description), `needs` (set of data needs) and `run(state, job=None) -> Envelope` |
| `CHECKERS` | `register_checker(primitive_type, fn)` | `fn(primitive, state, result_dict) -> Verdict`, written without importing the solver |
| `EVENT_KINDS` | `register_event_kind(kind, description)` | |
| `PANELS` | `register_panel(name, analyzer, render, order)` | `render(envelope, state) -> HTML fragment`; renders only if `analyzer` produced a result |
| `SUITES` | `register_suite(obj)` | the registry's Protocol is `name` and `run() -> list[Verdict]`. The registered suites (`cib-c1` … `cib-c8`, `p1`, `p2`, `p3`) follow the benchmark-harness contract (`items`, `run_engine`, `score`, ...) described in INTERFACES.md |

Data needs understood by `has_need`: `durations.outcomes`, `questions`, `facts.alternatives`, `levers`,
`submittals`. An analyzer runs only if the project has all its needs (`applicable_analyzers`).

## 8. Front door: `dispatch.do_job(text, state)`

1. `cpath.ir.compile.compile(text, state)` turns the text into a `JobProgram` (rule-based tonight).
   If it does not understand the text, it raises `NeedsHuman`, and `do_job` returns a hand-off Envelope.
2. `typecheck` and a milestone check: unknown project items -> hand-off.
3. Route by objective (`dispatch.ROUTES`):
   - `diagnose_only` -> the `diagnose` analyzer;
   - `min_cost` -> `recover`;
   - `chase` -> the chase job runner;
   - `max_p_on_time` and `min_expected_loss` -> `risk`;
   - `rank_risks` -> `ask`.

   Any other objective -> hand-off "not supported yet".
4. Run the checker of **every** primitive; append the verdicts to `checks`; add `program` to `result`.
5. Any failed verdict sets `needs_human` with the failing checks as the reason.

## 9. MCP tools (`python -m cpath.mcp_server`, stdio)

| Tool | Arguments | Returns |
| --- | --- | --- |
| one tool per registered analyzer (at 9b5f6a7: `ask`, `compliance`, `conductor`, `diagnose`, `evidence`, `logistics`, `monitor`, `procurement`, `recover`, `risk`, `verify`) | `project_path=""` (a `.json` inside the repo; empty = the demo project) | Envelope |
| `do_job` | `job_text`, `project_path=""` | Envelope (section 8) |
| `compile_job` | `text` | `JobProgram` dict, or a hand-off Envelope |
| `verify_certificate` | `certificate_json`, `project_path=""` | `Verdict` |
| `run_chase_job` | `job_text`, `events_json="[]"`, `job_store=""`, `project_path=""` | Envelope; job state persists in `var/jobs/<job_store>/` |
| `job_log` | `job_text`, `job_store=""` | `{job_store, state, actions, events, mailbox}` |
| `run_job` | `job_text`, `events_json="[]"`, `job_store=""`, `project_path=""` | Envelope; chase jobs on the resumable runtime, other jobs through `do_job` |
| `ingest_document` | `document_json`, `job_store=""`, `job_text=""`, `project_path=""`, `effective_day=None` | Envelope |
| `request_approval` | `job_text`, `job_store=""`, `project_path=""`, `note=""`, `requested_by="agent"` | Envelope with the plan hash and actions awaiting approval; it never approves |
| `get_job_status`, `list_actions`, `replay` | `job_store` | job status / action log / replay diff |
| `plan_recovery`, `rank_questions` | `project_path=""`, `job_text=""` | aliases of `recover` and `ask` |
| `counterfactuals` | `project_path=""`, `lever_ids_json="[]"` | per-lever effects from `recover` |
| `verify_constraints` | `job_text`, `result_json`, `project_path=""` | Envelope whose checks are one verdict per primitive |

There is no MCP tool that approves. Agents can only call `request_approval`, which records a request and returns the
plan hash and the actions awaiting approval. A human approves through the CLI
(`python -m cpath.cli approve <job_store> <plan_hash>`, typing the hash prefix), through the local API's human
session (one-time login token from `python -m cpath.cli serve` → HttpOnly cookie + CSRF token + typed plan-hash
prefix), or through the local API with `X-Human-Token`. An API approval only records; `POST /api/jobs/{id}/advance`
(same human auth) dispatches after re-validating against the current plan hash. The authoritative, generated tool list is in README.md
(`python tasks.py docs`).

`project_path` outside the repo is refused. `job_store` must be a simple name. Analyzers registered later appear as
tools with no change to the server. `examples/mcp_client.py` calls these tools over stdio as an outside agent would.
