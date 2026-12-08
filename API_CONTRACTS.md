# Backend API contracts (v6 missions, math, scenario, research)

- **Server.** A local FastAPI server, `python -m cpath.cli serve`, on 127.0.0.1:8765.
- **Schema.** OpenAPI at `/api/openapi.json`, docs at `/api/docs`.
- **Human endpoints.** These need a human session: the `cp_human_session` cookie from `POST /api/session` with the
  one-time login token printed by `serve`, plus the `X-CSRF` header. The CLI uses `X-Human-Token` instead. Without a
  session they return 401; with a wrong CSRF header or token, 403.
- **Compatibility.** Every endpoint that existed before this revision keeps its path and fields. New fields are
  additive.

Common error codes:
- `400`: invalid input.
- `403`: not authorized. An approval that is stale, expired, invalidated or for a cancelled mission also returns 403.
- `404`: unknown mission, session or specialist.
- `409`: a plan-hash or concurrency conflict.
- `422`: an out-of-range parameter.
- `503`: the facade is unavailable.

## Mission lifecycle

| Method & path | Body / query | Returns |
| --- | --- | --- |
| `POST /api/v6/missions` | `{objective, project_path?, model_budget_usd?, interpreter_model?}` | `MissionView` |
| `GET /api/v6/missions` | – | `MissionView[]` |
| `GET /api/v6/missions/{id}` | – | `MissionView` |
| `POST /api/v6/missions/{id}/step` | – | `MissionView` (one loop iteration) |
| `POST /api/v6/missions/{id}/run` | `{max_steps?: 1..1000}` | `MissionView` (until it blocks or rests) |
| `POST /api/v6/missions/{id}/events` | `{kind, payload}` (environment events only) | `MissionView` |
| `POST /api/v6/missions/{id}/clarify` **(human)** | `{ambiguity_id, answer}` | `MissionView` |
| `POST /api/v6/missions/{id}/approvals/{approval_id}` **(human)** | `{plan_hash_prefix}` (≥ 8 hex chars) | `MissionView` |
| `POST /api/v6/missions/{id}/cancel` **(human)** | `{reason?}` | `MissionView` (state `cancelled`) |
| `GET /api/v6/missions/{id}/world` | – | World graph `{version, nodes[], edges[]}` |
| `GET /api/v6/missions/{id}/decision` | – | Latest `DecisionRecord` + `scores` |
| `POST /api/v6/verify_certificate` | `{mission_id, certificate}` | Verdict (below) |

**Mission defaults.** When `model_budget_usd` or `interpreter_model` is omitted, the server's runtime defaults apply
(`MODEL_CONFIGURATION.md`). With no key configured, the mission is deterministic (`mode: "deterministic"`,
`model_budget_usd: 0`).

**Event kinds.** `document_ingested {document}`, `supplier_delay {activity, days}` (`days` is the activity's new total duration, not an increment), `option_expired {lever_id}`,
`tool_failed {tool, times}`, `restart {}`, `day_advanced {days}`, `question_answered {question_id, answer}`. Events
are untrusted environment data and never authorization.

### MissionView (additive fields in bold)

`mission_id, status, mode, day, contract, world_version, trace[], pending_approvals[], next_actions[], last_decision,
certificates[], spend{model_usd, model_budget_usd, modeled_project_usd, project_spend_label, execution}, reason,`
**`state, goals[], contract_enforcement, infeasibility`**

- **`state`** is the canonical lifecycle value: `running`, `awaiting_clarification`, `awaiting_approval`,
  `awaiting_external_evidence`, `monitoring`, `blocked`, `infeasible`, `failed`, `completed` or `cancelled`.
  - It maps from `status`:
    - `interpreting` / `planning` / `executing` → `running`
    - `needs_clarification` → `awaiting_clarification`
    - `waiting_approval` → `awaiting_approval`
    - `waiting_event` / `waiting_evidence` → `awaiting_external_evidence`
    - `monitoring` → `monitoring`
    - `needs_human` → `blocked`
    - `infeasible`, `failed`, `cancelled` → the same name
    - `done` → `completed`
  - `status` gained `waiting_evidence`, `infeasible` and `cancelled`.
- **`goals[]`** has one entry per goal: `{goal_id, objective, description, capabilities, state, reason, evidence[],
  steps[], completion, alert}`.
  - `state` is the goal state, evaluated on results: `completed`, `monitoring`, `awaiting_clarification`,
    `awaiting_approval`, `awaiting_evidence`, `blocked`, `failed`, `infeasible`, `cancelled`, `running` or `pending`.
  - Each entry of `steps[]` is `{id, capability, specialist, status, ok, attempts, latency_ms, error, output_hash,
    started_at, finished_at}`.
  - **`completed` only when the goal's completion predicate holds on the specialist outputs and the persisted
    world state.**
- **`contract_enforcement`** is `{terms: [{term_id, kind, params, source, how, status}], reliability: {...}}`.
  - Terms with no enforcing engine say `"not enforced"`.
- **`infeasibility`**, when `state == "infeasible"`, is `{reason, status, target, milestone, required_day,
  budget_cap_usd, best_achievable, relaxations: {budget{min_increase_usd, needed_usd, plan},
  deadline{min_extension_days, new_required_day, plan}, max_reliability_within_terms{...}}}`.
- **`TraceStep`** gained **`ts`** (ISO-8601 UTC).
- The `select` step's `detail.value_table` lists every candidate action with:
  - expected loss, cost, latency, VOI / VOC (each with its source);
  - admissibility and its reasons;
  - `result_class`.

### Certificate verdict

`{check: "action_certificate", passed, detail, checks: {integrity[], authorization[], math[]}, checkers{...}}`.

- **`integrity`**: the content hash, and that this mission issued the certificate.
- **`authorization`**: the human HMAC signature, bound to the same plan hash and consumed at dispatch.
- **`math`**: each claim in `certificate.justification.math.claims` recomputed by independent engines:
  - `stn_projection`, with STN longest paths;
  - `chance_validation`, re-sampled with the stochastic engine on the recorded seed and stream, with a fresh Wilson
    bound.
  - `passed: null` means "not rechecked: the planning state changed since issuance". It never means passed.

## Execution events

| Method & path | Returns |
| --- | --- |
| `GET /api/v6/missions/{id}/events?after=<seq>` | `{mission_id, events: [Event]}` |
| `GET /api/v6/missions/{id}/events/stream?after=<seq>&timeout_s=1..3600` | `text/event-stream` |

- **Event** fields: `{seq, ts, mission_id, day, phase, actor, summary, decision_id, latency_ms, goal, goal_state,
  capabilities: [{id, capability, specialist, status, attempts, latency_ms, started_at, finished_at}],
  model_calls}`.
  - The last event also carries `mission_status` and `mission_state`.
  - Events are recorded trace steps only: no synthetic progress, no model reasoning, no prompts, no credentials.
- **SSE frames:**
  - one `id: <seq>`, `event: step`, `data: <Event JSON>` frame per step;
  - `: keepalive` comments every ~15 s;
  - `event: end`, with `{mission_id, status}` or `{reason: "timeout"}`, when the mission rests (`done`, `failed`,
    `infeasible`, `cancelled`) or at the timeout.
- **Resume.** Use `?after=` or the `Last-Event-ID` header.
- **Cost of streaming.** The stream only reads; it never steps a mission. Drive it with `/run`, `/step` or
  `/events`.

## Workflows and specialists

| Method & path | Returns |
| --- | --- |
| `GET /api/v6/workflows?objective=` | `{workflows: {objective: [CapabilityContract]}}` |
| `GET /api/v6/specialists` | `{specialists: [{spec, stats}]}` (measured cost / latency / success) |
| `POST /api/v6/specialists/{name}/invoke` | `{inputs, mission_id?, project_path?}` → `SpecialistResult` |

- **CapabilityContract** fields: `{id, capability, objective, specialist, inputs, outputs, input_schema,
  output_schema, preconditions, depends_on, effects, evidence_required, permissions, read_only, cost_usd,
  latency_ms, success_rate, completion, on_failure, max_retries}`.
- **Direct invocation** is limited to read/compute specialists (403 otherwise). It runs on a mission's planning state
  or a public fixture, with schema, precondition and permission checks.

## Interactive mathematics (all GET; `session=<scenario id>` optional)

Every response has:
- `label: "modeled"`;
- `units`;
- `assumptions[]`;
- `ranges` (the accepted parameter limits);
- `result_class`: `proven_optimal` (exact for the stated model), `validated_feasible` (a chance claim with a one-sided
  bound), `estimated` (Monte Carlo), `heuristic`, or `infeasible`.

| Path | Parameters | Result |
| --- | --- | --- |
| `/api/v6/math/schedule` | `levers=a,b` | Before / after STN schedules, milestone finishes, moved activities |
| `/api/v6/math/graph` | `milestone?` | Nodes, edges, critical path |
| `/api/v6/math/propagate` | `activity, delay_days 1..365, milestone?` | Delay propagation, float absorbed |
| `/api/v6/math/recovery` | `milestone?, required_day?, budget_usd?` | Exact minimum-cost lever subset + solver stats |
| `/api/v6/math/frontier` | `milestone?, required_day?, budget_usd?, n_search 200..20000` | Pareto cost vs P(on time) |
| `/api/v6/math/distribution` | `levers, milestone?, n_search` | Completion-day histogram, P(on time), p10 / p50 / p90 |
| `/api/v6/math/decision` | `delay_cost_usd_per_day, day?, budget_usd?` | Act / ask / reserve-then-ask / wait / do nothing |
| `/api/v6/math/voi` | `delay_cost_usd_per_day, day?` | Questions ranked by net VOI |
| `/api/v6/math/verification` | `budget_usd?` | Verification ranking (greedy, heuristic) |
| `/api/v6/math/counterfactuals` | `milestone?, levers?` | Single / pair / leave-one-out effects |
| `/api/v6/math/infeasibility` | `required_day?, p 0.5..0.999?, budget_usd?` | STN minimal relaxation + conflict; chance relaxations |
| `/api/v6/math/sweep` | `parameter=reliability\|deadline\|delay_cost\|budget, values=v1,v2,..` (2–41) | One row per value |
| `/api/v6/math/solver_stats` | – | Engine cache counters |
| `/api/v6/decision/sweep` | `param_x, param_y, fixed, n` | Controller decision heatmap (existing) |

## Flagship scenario (Project Alpha, synthetic)

| Method & path | Body | Returns |
| --- | --- | --- |
| `GET /api/v6/scenario` | – | Milestones, activities, levers, questions |
| `POST /api/v6/scenario/sessions` | – | `{session_id, modifications, ...}` |
| `GET /api/v6/scenario/sessions/{sid}` | – | Session view |
| `POST /api/v6/scenario/sessions/{sid}/modify` | `{modifications: [{kind, ...}]}` | Session view |
| `POST /api/v6/scenario/sessions/{sid}/reset` | – | Session view (back to Project Alpha) |

- **Modification kinds:**
  - `activity_duration {activity, days}`
  - `lever_cost {lever, usd}`
  - `remove_lever {lever}`
  - `required_day {milestone, day}`
  - `today {day}`
- **Session behavior.** Sessions are in memory, isolated from each other and from the project files, and capped at
  64 (the least recently used session is evicted).

## Research, architecture, runtime

| Path | Returns |
| --- | --- |
| `GET /api/v6/research` | Protocol, arms with status (live arms "pending authorization"), labelled runs (dev / held-out / diagnostic), the frozen C7 held-out summary, integrity notes |
| `GET /api/v6/architecture` | Loop phases, mission states, components, specialists, workflows, runtime-model availability, boundaries |
| `GET /api/v6/runtime` | Runtime model availability (no key values) |
| `GET /api/benchmarks`, `GET /api/limitations` | Existing committed records |
