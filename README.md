# Axiom (CriticalPath): decision intelligence for construction projects

## Live deployed website: [axiom-uo7h.onrender.com](https://axiom-uo7h.onrender.com/)

**Try it now in your browser, with nothing to install and no API key needed.** Open
[**Try it yourself**](https://axiom-uo7h.onrender.com/try), pick a suggested objective, and watch the pipeline run.
When Axiom asks for approval, you are the reviewer: type the plan code and approve. Your session is private to your
browser, the project is synthetic and every action is simulated (see [Public demo mode](#public-demo-mode-hosted-deployments-eg-render)).
The free hosting tier sleeps when idle, so the first load can take up to a minute.

## SCHEDBench: 59/80 for Axiom, 1.7× the best frontier model

![SCHEDBench scheduling: Axiom (CP-SAT, 5 s) 59/80, Gemini 3 Neon 34/80, Claude Opus 5.5 28/80, Axiom v6 engine 26/80](assets/schedbench.svg)

| System | Feasible and within 5% of optimal (of 80) |
| --- | --- |
| **Axiom (CP-SAT, 5 s)** | **59/80 (74%)** |
| Gemini 3 Neon | 34/80 (43%) |
| Claude Opus 5.5 | 28/80 (35%) |
| Axiom v6 engine | 26/80 (33%) |

<sub>Diagnostic run: the 80 items were visible during development; the models answered directly, without tools.</sub>

Kaya AI Grand Challenge, Track 01. **All project data is synthetic (Project Alpha); every action is simulated.**

A supplier is late. Axiom tells you whether the deadline actually moves, what the cheapest reliable fix costs,
whether a question is worth asking first, and it acts only after a person approves the exact plan.

- **A model reads.** A language model (default **DeepSeek V4.1 Flash via the Cline API**) turns your sentence into a
  typed goal contract (deadline, budget, confidence target). Every value is checked against your words, and
  disagreements become questions.
- **Maths decides.** Specialist engines do the reasoning: temporal constraints (STN) find what binds the date,
  CP-SAT optimises schedules, Monte Carlo risk prices reliability, and value-of-information decides whether to ask.
- **Checks and people gate actions.** An independent verifier issues certificates, and consequential steps wait for
  a human approval bound to the plan hash. New evidence voids the approval and Axiom replans.

## Install and start

Needs Python 3.11+ and (only to rebuild the UI) Node.js 20+. The release zip already contains the built UI in
`web/dist`.

```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1      # macOS/Linux: source .venv/bin/activate
pip install fastapi uvicorn pydantic numpy scipy ortools networkx pyyaml mcp   # or: python tasks.py setup
python -m cpath.cli serve --port 8765
```

Open http://127.0.0.1:8765. The server prints a **one-time login token**; paste it in the UI when it asks for your
approval. Rebuild the UI only if you change it: `cd web; npm ci; npm run build`.

## Configuration (server-side only; keys never reach the browser)

| Variable | Default | Meaning |
| --- | --- | --- |
| `CLINE_API_KEY` | – | enables live model calls through the Cline API |
| `CPATH_RUNTIME_MODEL` | `cline:deepseek/deepseek-v4.1-flash` | also `cline:minimax/minimax-m2.5` (tested) or `claude-opus-5-5` (higher capability; Anthropic key or Cline) |
| `ANTHROPIC_API_KEY` | – | Opus 5.5 directly from Anthropic |
| `CPATH_MISSION_MODEL_BUDGET_USD` | `0` | per-mission model budget; must be > 0 for live calls (e.g. `0.05`) |
| `CPATH_LLM_PROCESS_BUDGET_USD` | `0` | hard cap for the whole server process (e.g. `0.50`) |
| `REPLAY=1` | – | serve recorded model replies from `cache/llm` only: no network, no spend |

Without a key or budget, missions run deterministically (rules interpreter), and the UI labels them that way.

```powershell
# live (DeepSeek V4.1 Flash via Cline)
$env:CLINE_API_KEY="<your key>"; $env:CPATH_MISSION_MODEL_BUDGET_USD="0.05"; $env:CPATH_LLM_PROCESS_BUDGET_USD="0.50"
python -m cpath.cli serve --port 8765
# presentation mode: recorded DeepSeek replies, reliable offline
$env:REPLAY="1"; $env:CPATH_MISSION_MODEL_BUDGET_USD="0.05"; $env:CPATH_LLM_PROCESS_BUDGET_USD="0.05"
python -m cpath.cli serve --port 8765
```

With no backend at all, open `/try?replay=1` to watch the recorded runs. These are real API responses, labelled
"Recorded run".

## Public demo mode (hosted deployments, e.g. Render)

On a hosted server, visitors cannot read the terminal where the one-time login token is printed. Set
`AXIOM_PUBLIC_DEMO=1` (the `Dockerfile` sets it by default) and any visitor can approve **simulated** actions in the
browser, under these rules:

- **Isolation.** Each browser gets its own anonymous demo session (HttpOnly, SameSite=Strict cookie, `Secure` over
  https; CSRF header on every write; expires after 2 hours). A visitor sees and acts on only the missions it created;
  any other mission answers 404.
- **Synthetic and simulated only.** A demo mission always uses the synthetic demo project and the server's runtime
  model; project path, model and budget sent by the browser are ignored. Execution is simulated: nothing is sent to
  anyone, and the demo session approves only simulated actions.
- **The approval rules do not change.** The visitor still types the plan code (first characters of the current plan
  hash). The server checks it, signs the approval with its own secret, binds it to that plan hash, and enforces
  expiry. Certificates still verify independently. Agents, documents and events still cannot approve. Demo approvals
  are recorded as `public demo visitor <id>`.
- **Production approvals keep the token.** Demo sessions are refused on the production job approval and dispatch
  routes (`/api/jobs/{id}/approve`, `/advance`). The operator's one-time token, printed in the server log, and the
  CLI's `X-Human-Token` keep full authority. No endpoint ever returns a token, a session id or a key.
- **Rate limits and spend caps.** Limits apply per client address (the proxy's `X-Forwarded-For` hop) and per
  server. Each demo mission's model budget is capped, and the router enforces `CPATH_LLM_PROCESS_BUDGET_USD` for the
  whole process. Once a budget is used up, missions fall back to the deterministic interpreter, and the UI labels
  them that way.

| Variable | Default | Meaning |
| --- | --- | --- |
| `AXIOM_PUBLIC_DEMO` | off (`1` in the Dockerfile) | enable token-less demo visitor sessions |
| `AXIOM_DEMO_MISSION_BUDGET_USD` | `0.08` | cap on each demo mission's model budget (the server default applies if lower) |
| `AXIOM_DEMO_MISSIONS_PER_IP` | `6` | demo missions per client address per 10 minutes |
| `AXIOM_DEMO_MISSIONS_PER_HOUR` | `60` | demo missions per hour for the whole server |
| `AXIOM_DEMO_SESSIONS_PER_IP` | `10` | new demo sessions per client address per hour |
| `AXIOM_DEMO_WRITES_PER_IP` | `240` | POST/DELETE requests per client address per 10 minutes |

**Render setup.** Create a Web Service from this repository; Render builds the `Dockerfile` and redeploys on every
push to `main`. Under *Environment*, set `CLINE_API_KEY` as a secret (never in the repo), then optionally
`CPATH_RUNTIME_MODEL`, `CPATH_MISSION_MODEL_BUDGET_USD` and `CPATH_LLM_PROCESS_BUDGET_USD`. Values set there override the
Dockerfile defaults. The process cap and the rate limits live in memory, so a restart or redeploy resets them. Set a
spending limit on the Cline key itself as the hard ceiling. To turn the demo off, set `AXIOM_PUBLIC_DEMO=0`.

## Demo (3 minutes)

1. **Home**: drag the supplier delay and watch whether the deadline moves. Play the recorded mission walkthrough.
2. **Try it yourself** (chat): pick **"Hit a deadline with 90% confidence"**. You watch, step by step: the project
   loads, the model reads the objective, the specialists are composed, the **math engine** finds a $59,500 plan
   with a validated ≥ 94.4% chance of finishing on time, then the checks pass. Axiom stops for **your approval**:
   paste the login token (on the hosted public demo you are already a demo reviewer, so no token is needed), type
   the 8-character plan code and approve. The result shows the cost–reliability
   frontier, the schedule moving from day 102 to day 87, and the chosen actions.
3. Pick **"Chase every overdue submittal"**: 9 drafts, one approval, 9 messages in the simulated outbox.
4. Type your own objective, e.g. *"Hall 2 energization by day 95 at 99% certainty; we can spend up to $80k."*
   Axiom answers that this is not achievable as stated and gives the minimal relaxation: one more day, or 96.4%.
5. **How it works**: the system map, benchmarks against frontier models, live model tests and limitations.
   The advanced mission workspace (`/missions`) adds event injection, replanning, the evidence graph and certificates.

## Results (every number is read from a committed file)

**Against frontier models, same held-out items** (`results/cli_runs/summary*.json`; models ran through vendor CLIs):

| Benchmark | Axiom engine | GPT-6.2 | Gemini 4 Neon | Claude Opus 5.5 |
| --- | --- | --- | --- | --- |
| SCHEDBench scheduling (n = 80, feasible ∧ gap ≤ 5%) | 26/80 (v5 rule; CP-SAT 59/80 diagnostic*) | 4/6 (quota) | 34/80 | 28/80 |
| Natural Plan calendar (n = 30, official) | 28/30, no LLM | 6/30 (format; 28 normalised) | 27/30 | 28/30 |
| TCP temporal QA (n = 30) | 21/30 (gold structure, not comparable) | 1/30 | 19/30 | 23/30 |
| CIB C1 diagnosis / C3 recovery (n = 20 each) | 20/20, 20/20 | 20/20, 20/20 | 20/20, 20/20 | 20/20, 20/20 |
| P2 JSPLib, deterministic pipeline (n = 40, our checker) | 7/40 (17.5%) feasible ∧ gap ≤ 5%; mean gap 27.9% | – | – | – |

\*The CP-SAT items were visible during development. On 44 never-seen JSPLib instances, CP-SAT scores 27/44.
The engine **ties** the models on accuracy. What it adds is $0 cost, millisecond answers, determinism and checkable certificates.

**Against simpler strategies** (CIB, held-out): recovery 200/200 versus 161/200 for greedy lever selection; the
value-of-information policy lowers modeled regret against the no-VOI and one-step ablations. The CI against the
greedy one-step baseline includes zero. Simulated workflow completion is 60/60 using an evaluation bridge.
Details: `results/runs/_report/leaderboard.md`, `BENCHMARKS.md`, `LIMITATIONS.md`.

**Runtime model integration tests** (five end-to-end development missions each; integration tests, not a benchmark):

| Model (via Cline) | Live successes | Outcomes correct | Cost | Record |
| --- | --- | --- | --- | --- |
| DeepSeek V4.1 Flash (default) | 3/5 | 5/5 | ≈ $0.003 per mission | `results/v6/live-deepseek-v4.1-flash/` |
| MiniMax M2.5 | 5/5 | 5/5 | ≈ $0.008 per mission | `results/v6/live-minimax-m2.5/` |

The two DeepSeek missions that did not count used the deterministic fallback, labelled as such. In one, the
document read hit the model's output limit. In the other, the $0.50 authorized test budget was exhausted. A
mission counts as a live success only if no step fell back to rules. Total spend for all live tests: $0.12
provider-reported, against a conservative upper bound of $0.49.

## MCP server (for Amber or any agent)

`python -m cpath.mcp_server` (stdio). Example client: `python examples/mcp_client.py`.

<!-- generated:registry begin (python tasks.py docs) -->

| MCP tool | What it does |
| --- | --- |
| `ask` | Decide whether to act now, ask a question first (optionally reserving an expiring option), or wait for a scheduled update: values each question by how much it lowers expected cost (net value of information), and lists who is not worth chasing and why. |
| `compile_job` | Compile a natural-language job into a typed JobProgram, or say why a human is needed. |
| `compliance` | Check every quotation / spec sheet of a package against the specification requirements (SpecCompliance or the project's spec facts). |
| `conductor` | Run a composite job: each sub-job (quote selection, recovery, chasing, window coordination, monitoring) is routed to its engine or specialist and every constraint is checked independently. |
| `counterfactuals` | What each recovery lever would gain on its own (zero-impact levers proven, with certificates), from the `recover` analyzer's lever effects. |
| `diagnose` | Compute each milestone's earliest finish, days late, binding (critical) chain and per-activity float, with a machine-checkable certificate (negative cycle if late, schedule if on time) and a minimum-relaxation certificate. |
| `do_job` | Run any construction job described in plain English, end to end: compile it to typed constraints, route it to the right engine, check every constraint independently, and return one JSON envelope. |
| `evidence` | Compile the project's documents into cited claims (dates, durations, statuses, Incoterms, money, PO numbers) and maintain the truth per subject: current value per role, best estimate vs contractual commitment, conflicts, ambiguous dates with readings, stale and retracted claims, and agreement with the project's recorded facts. |
| `get_job_status` | A job's saved status, plan hash, and what (if anything) awaits a human approval. |
| `ingest_document` | Ingest one document (schemas.Document JSON: doc_id, kind, sender, sent_day, subject, text). |
| `job_log` | Every step the job took, every event it saw, every message it sent, and its saved state. |
| `list_actions` | Every step a job took (its durable action log). |
| `logistics` | Coordinate delivery and installation windows and shared equipment (e.g. |
| `mission_create` | Create a mission from a construction objective. |
| `mission_inject_event` | Submit a supported environment event. |
| `mission_request_approval` | Show the conductor's pending requests so a human can act through the CLI or local UI. |
| `mission_status` | Read a mission's durable status, trace, decision and pending human requests. |
| `mission_step` | Advance a mission by one iteration, respecting the mission's authorization gate. |
| `monitor` | Evaluate typed triggers (P(on time), float, expected days late, cost to target) on the current project state; when one fires, re-plan and report that approvals of the old plan are void. |
| `plan_recovery` | Cheapest certified lever set that restores the required date (alias of the `recover` analyzer). |
| `procurement` | Select the cheapest technically compliant quotation for a package that can be ordered today, fits the budget and keeps the milestones on time (optionally with a modelled reliability target). |
| `rank_questions` | Act / ask / reserve / wait: which questions are worth asking before acting (the `ask` analyzer). |
| `recover` | For a late milestone, measure what each recovery lever gains (proving zero-impact ones) and find the cheapest lever set that restores the required date, with a checkable schedule certificate and a certificate that every cheaper lever combination fails. |
| `replay` | Re-run a job's recorded event log into a fresh store and diff the action logs (faithful = no unexplained differences). |
| `request_approval` | Ask a human to approve the job's current plan. |
| `risk` | Modeled schedule risk under the stated duration distributions: P(on time) with a 95% lower bound, P50/P90 finish days and expected days late per milestone; the cheapest lever set whose modeled P(on time) meets a target (validated on independent samples); the cost-vs-reliability frontier; and the minimum expected-loss lever set when a delay cost is known. |
| `run_chase_job` | Run or resume a 'chase overdue submittals' job. |
| `run_job` | Run any construction job described in plain English, durably. |
| `verify` | Decision-critical verification: for every fact with more than one possible reading (ambiguous dates, uncertain durations, shared risk factors), the value in dollars of knowing which reading is true (EVPI against today's plan), the verification ladder (code check, second-model re-read, ask a stakeholder) with each method's net value after its cost and delay, the facts that cannot change today's decision (skipped), and the mandatory-verification floor. |
| `verify_certificate` | Independently re-check any certificate returned by diagnose/recover (infeasible, feasible, zero_impact, min_relaxation, optimal_over_candidates) against the project's raw data. |
| `verify_constraints` | Independently check a result against EVERY constraint of the compiled job (each primitive's registered checker; a primitive without a checker fails). |

| Registry | Registered now |
| --- | --- |
| Analyzers (each is also an MCP tool) | `ask` (needs questions), `compliance`, `conductor`, `diagnose`, `evidence`, `logistics`, `monitor`, `procurement`, `recover` (needs levers), `risk` (needs durations.outcomes), `verify` |
| Primitive checkers | `approval_required`, `budget`, `buffer`, `contact_policy`, `deadline`, `delay_cost`, `probability`, `resource_capacity`, `scope`, `spec_compliance`, `trigger`, `window` |
| Card panels (in order) | Status, Why, Spend, Risk, Act, Ask, Reserve, Verify |
| Event kinds | `email_received`, `submittal_reply`, `approval_given`, `approval_revoked`, `tool_failed`, `restart`, `day_advanced`, `approval_requested`, `document_ingested` |
| Bench suites | `cib-c1`, `cib-c2`, `cib-c3`, `cib-c4`, `cib-c5`, `cib-c6`, `cib-c7`, `cib-c8`, `p1`, `p2`, `p3` |

<!-- generated:registry end -->

## Tests

```powershell
python -m pytest -q                                  # backend (about 5,800 tests)
cd web; npm run typecheck; npm test; npm run build; npm run e2e; npm run e2e:replay
```

## Limitations

- Synthetic data and simulated execution only: no real supplier is contacted and no order is placed.
- Probabilities are modeled under stated duration distributions. They are estimates, not forecasts.
- Model comparisons use 20–80 items through agent CLIs (about ±17 points at n = 30), and the serving model was not
  observed.
- Axiom supports a finite set of goal types. Anything else stops with a reason instead of guessing.
- Live model tests are development missions, not a held-out evaluation.

## Repository map

Further documentation: [ARCHITECTURE.md](ARCHITECTURE.md) · [CONTRACT.md](CONTRACT.md) · [INTERFACES.md](INTERFACES.md) · [DEMO_SPEC.md](DEMO_SPEC.md) · [BENCHMARKS.md](BENCHMARKS.md) · [LIMITATIONS.md](LIMITATIONS.md) · [RESEARCH.md](RESEARCH.md) · [VIDEO_SCRIPT.md](VIDEO_SCRIPT.md) · [STATUS.md](STATUS.md) · [orchestration/PLAN.md](orchestration/PLAN.md) · [examples/mcp_client.py](examples/mcp_client.py) · [examples/mcp_config.json](examples/mcp_config.json) · [tasks.py](tasks.py) · [Makefile](Makefile)


`cpath/` engines, mission conductor, API (`api.py`), MCP server (`mcp_server.py`) · `web/` React UI ·
`bench/` benchmarks and model routes (`bench/models.yaml`) · `results/` committed evaluation records ·
`cache/llm/` recorded model replies for replay · `tests/` backend tests.
