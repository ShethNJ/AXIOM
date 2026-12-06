# CriticalPath

**Most tools tell you what's late. CriticalPath tells you which late items matter, which question is worth asking,
which fix is worth paying for, and proves each answer.**

<!-- 30-second GIF and video link go here (VIDEO_SCRIPT.md) -->

## What it does for a procurement manager

Every number below comes from the demo project: Project Alpha, Hall 2 energization, **synthetic data**.
`python -m cpath.demo --verify` recomputes all of them (105/105 checks pass at master 06387bc).

- **Proves why the date slips.** Hall 2 is **7 days late**: the earliest date is 19 March 2027 and the required
  date is 12 March 2027. The proof is a 13-edge negative cycle with total −7. Every edge quotes the email it came
  from, and an independent checker re-verifies it.
- **Finds the cheapest fix that works, and says which spend is wasted.**
  - The cheapest certified recovery costs **$13,000**: expedited review of the shop drawings and of the
    coordination study, plus a second install crew. It restores 12 March 2027. An optimality certificate checks
    all 128 subsets of the 7 levers.
  - Air-freighting the UPS costs $40,000 and gains **0 days** (ZERO-IMPACT, certified): the UPS chain has 30 days
    of float.
- **Gives the odds, not just a plan.** Under the stated (synthetic) uncertainty, the $13,000 plan lands on time
  with modelled probability **0.32** (the exact value is 0.325). The cheapest plan that meets the owner's 90%
  target costs **$59,500**, with a validated one-sided lower bound of 0.944.
- **Asks before it spends.**
  - Chasing the UPS ship date cannot change the plan (`no_flip`).
  - The transformer witness test is worth asking for. The express offer ends before the answer arrives, so the
    recommendation is to **hold the offer and ask**: $48,620.09 expected, against $56,273.75 for acting now.
- **Does Kaya's job as told.** "Chase every submittal more than a week late" chases all **7**, and each email
  goes out only after approval of that exact plan. It flags the **3** that put energization at risk. The other 4
  cannot change the plan, and it says so as a recommendation only.
- **Act 1, honestly.** We asked a general model (Claude Opus 5.5, 3 fresh samples) the same question. All three
  picked the same $13,000 plan, so we do not claim it makes a mistake. What its answer lacks is the certificate,
  the odds and the 90% plan. See `demo/act1_samples/METHOD.md`.

## Results

Public benchmarks are in [BENCHMARKS.md](BENCHMARKS.md). These rows are held-out subsets from a **deterministic
pipeline with no LLM ($0)**:

| Benchmark (held-out, seed 0) | n | Result | 95% interval |
| --- | --- | --- | --- |
| P3 Natural Plan, calendar scheduling (official metric) | 100 | 96 solved (96.0%) | Wilson [90.2%, 98.4%] |
| P2 SCHEDBench JSPLib: feasible | 40 | 40/40 (100%) | Wilson [91.2%, 100%] |
| P2 SCHEDBench RCPSP-SM: conservative verified feasibility | 40 | 1/40 (2.5%) | [0.4%, 12.9%] |

- RCPSP-SM is reported conservatively because the released text can omit precedence arcs (BENCHMARKS.md,
  LIMITATIONS.md).
- P1 (TCP) has diagnostic results only.
- **Model baselines are pending API keys.** No model comparison is claimed.
- The custom benchmark (CIB) runs through `bench/run.py`. Its protocol is in `bench/PREREGISTRATION.md`.

## Quick start

Requires Python 3.11+. These commands were run on Windows for this README.

```powershell
python tasks.py setup           # creates .venv; pip install -e .[dev], else the declared dependencies (see below)
.venv\Scripts\Activate.ps1
python -m cpath.demo            # writes out\decision_card.html
start out\decision_card.html
python tasks.py check           # the gate: plugins, independence rules, pytest, demo verification -> CHECK GREEN
```

`pip install -e .[dev]` currently fails on a fresh clone: pyproject.toml has no package-discovery setting, so
setuptools finds several top-level folders. `tasks.py setup` then installs the dependencies pyproject.toml declares.
That is enough, because every command runs from the repo root. Measured: setup about 4 minutes, then
`python tasks.py check` -> CHECK GREEN in the fresh venv.

On macOS/Linux, run the same `python tasks.py ...` commands, activate with `source .venv/bin/activate`, open the
card with `open` (or `xdg-open`), and use `make <target>` if you prefer make.

| Command | What it does |
| --- | --- |
| `python -m cpath.demo --verify` | asserts every DEMO_SPEC number, including the ones on screen; runs the stale-approval scene with a kill after every step; exit 0/1 |
| `python -m cpath.demo --scene days --crash-at 9` | step by step: the plan is approved; a vendor email (scripted, synthetic) changes the plan before anything is sent, so the approval goes stale; the new plan is approved; the process is killed after step 9 and resumes; the outbox ends with 7 messages, 0 duplicates |
| `python examples/mcp_client.py` | spawns the MCP server over stdio, as another agent would, and calls its tools (below) |
| `python tasks.py bench-smoke` then `python tasks.py report` | 3 CIB-C1 items through the benchmark harness, CriticalPath + oracle, no model calls (output in `var/`) |
| `python tasks.py list` | every target (`setup check demo demo-verify mcp mcp-client bench-smoke report docs`) |

The demo path makes no model calls, so it runs offline. With `REPLAY=1`, any model call is served from
`cache/llm/` only; a cache miss is an error, never a live call.

### MCP server (for Amber or any agent)

```bash
python -m cpath.mcp_server      # stdio transport
```

Every analyzer in the registry becomes a tool automatically. Every tool returns the same JSON envelope: `result`,
`sources`, `confidence`, `needs_human` + `reason`, `checks`, `usage` (see [CONTRACT.md](CONTRACT.md)).

The block below is generated from the code by `python tasks.py docs`. `tests/test_docs.py` fails if it is stale.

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

**Approvals over MCP:** Agents cannot approve. Over MCP they can only `request_approval`, which records a request and returns the plan hash and the actions awaiting approval. A human approves with `python -m cpath.cli approve <job_store> <plan_hash>` (or the local web UI). (From the `request_approval` docstring; `[H1: review wording]`.)

**Proof that another agent can call it:** [`examples/mcp_client.py`](examples/mcp_client.py) uses the official
`mcp` client SDK. It spawns the server over stdio, lists the tools, and calls `diagnose`, `recover` and
`do_job("Why is Hall 2 late?")`. It then hands the returned certificate to `verify_certificate`, which passes, and a
forged copy with one edge changed, which is rejected. `tests/test_examples.py` runs this inside the gate.

**Host config:** [`examples/mcp_config.json`](examples/mcp_config.json) is a ready-made `mcpServers` entry for
Claude Desktop or Claude Code. Replace `REPO_PATH` with your checkout path.

## How to check us

- **Quotes are checked by code.** Every source is a `doc_id`, a character span and a quote.
  `cpath.project.quote_ok` requires the quote to equal the document text at that span. `--verify` checks every
  SourceRef (254 on Alpha at 06387bc).
- **Independent certificate checker.** `cpath/engine/checker.py` re-verifies every certificate from the raw project
  data, and it does not import the solver (`check.py` enforces this). The certificates are:
  - negative cycle (late), feasible schedule (recovery), zero-impact lever;
  - minimum relaxation (how many days must give);
  - optimality over the candidate lever sets.
- **An independent oracle.** `gen/` does not import `cpath`. It recomputes Δ*, the cheapest recovery and the exact
  P(on time), and `--verify` compares them.
- **Probabilities with lower bounds.** A plan is accepted only if its one-sided lower bound, on fresh validation
  samples, clears the target. Plans that miss it are shown as "not accepted".
- **Approvals bound to the plan hash.** Nothing is sent without
  an approval for the current plan hash. When an email changes the plan, older approvals become stale: they are
  reported and never used.
- **Kill/restart test.** Job state is saved after every step, and emails go through a two-phase outbox with
  idempotency keys. `--verify` kills the job after every step and checks that no email is duplicated.
- **Never overrides an explicit instruction, and hands off when unsure.** `needs_human: true` comes with a reason
  for any of these:
  - an unknown job or a missing value;
  - a failed check;
  - an input outside the supported scale;
  - a plan that cannot meet the date.

## Kaya's requirements

| Requirement | How CriticalPath meets it |
| --- | --- |
| Callable by another agent (MCP) | `python -m cpath.mcp_server`; tools generated from the registry; `examples/mcp_client.py` |
| Structured output (JSON) | One pydantic `Envelope` for every analyzer, MCP tool and job ([CONTRACT.md](CONTRACT.md)) |
| Sources for every answer | `SourceRef` (doc id, span, exact quote) on every fact and constraint, checked by code |
| Confidence + hand-off to a human | `confidence` on every envelope; `needs_human` with a `reason` |
| Models used, cost and latency | No LLM calls on the demo path. Every model call goes through `cpath/llm.py`, which caches it and logs model, tokens, cost and latency in `Envelope.usage`. Model benchmark rows are pending keys (`bench/models.yaml`). |
| Ask before anything that can't be undone | Emails need a human approval bound to the current plan hash; agents can only request it (`request_approval`), a human approves via `python -m cpath.cli approve` |
| Log every action | Append-only event log and action log per job (`--store DIR` to keep them) |
| Keep its own state, resume after restart | Job state saved after every step; kill/restart test (`--crash-at`, and the sweep in `--verify`) |

## Data provenance

All data is **synthetic**. Project Alpha's companies, people, emails, submittal log, distributions and prices are
fictional; the team prepared them. See [DATA.md](DATA.md) for how the data was built and how to rebuild it,
[PRIORS.md](PRIORS.md) for the uncertainty assumptions, and [DEMO_SPEC.md](DEMO_SPEC.md) for the numbers and
properties `--verify` checks.

## Documentation

| File | Contents |
| --- | --- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | stable core + plug-in registries; data flow; runtime; MCP |
| [CONTRACT.md](CONTRACT.md) | the Envelope and the schemas, in plain words |
| [INTERFACES.md](INTERFACES.md) | conventions and module APIs (engine, belief, chance, voi, certificates, suites) |
| [DEMO_SPEC.md](DEMO_SPEC.md) | the demo project and every expected number and property |
| [BENCHMARKS.md](BENCHMARKS.md) | public benchmarks: what ran, what is pending |
| [LIMITATIONS.md](LIMITATIONS.md) | what this build does not do, and what its numbers do not mean |
| [RESEARCH.md](RESEARCH.md) | related work (verified citations); what is established, ours, or unverified |
| [VIDEO_SCRIPT.md](VIDEO_SCRIPT.md) | the ≤ 5-minute video, scene by scene |
| [orchestration/PLAN.md](orchestration/PLAN.md), [STATUS.md](STATUS.md) | build plan and build log |
| [examples/](examples/), [tasks.py](tasks.py), [Makefile](Makefile) | MCP client + config; task runner |

## Limits (summary)

- Synthetic data. There is no document extraction on the demo path.
- Probabilities are modelled under stated synthetic assumptions, not forecast.
- Exact search only: more than 16 levers, or more than 8 activities competing for one resource, returns
  `needs_human`.
- Question choice uses a one-step lookahead, with two open findings (F4, F5).
- The job compiler is rule-based.
- No model has been run.

The full list is in [LIMITATIONS.md](LIMITATIONS.md).

## Team

[names, affiliations]
