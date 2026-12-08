# CriticalPath

**Most tools tell you what's late. CriticalPath tells you which late items matter, which question is worth asking,
which fix is worth paying for, and proves each answer.**

<!-- 30-second GIF and video link go here (VIDEO_SCRIPT.md) -->

## What it does for a procurement manager

Every number below comes from the demo project: Project Alpha, Hall 2 energization, **synthetic data**.
`python -m cpath.demo --verify` recomputes all of them (115/115 checks pass at master 9b5f6a7).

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
  picked the same $13,000 plan and rejected the $40,000 air freight, so we do not claim it makes a mistake. The
  $40,000 offer is a trap that CriticalPath *proves* is worthless; the model's answer agrees with the proof but
  carries no certificate, no odds and no 90% plan. See `demo/act1_samples/METHOD.md`.

## Results

Every number in this section is read from a committed file, named next to it. CriticalPath is a proposed
enhancement to Kaya's Amber, evaluated on public benchmarks and on our own synthetic benchmark (CIB); none of this
is real project data.

### Frontier models and the engine on the same held-out items

Source: `results/cli_runs/summary.json` (commit 3fc280e). Protocol: `results/cli_runs/PLAN.md` with amendments 1–5.
Items: `results/cli_runs/sample.json` (held-out split, sorted by sha256(item_id), first N, never re-drawn). Each item
was attempted once. Brackets are Wilson 95% intervals.

| Suite (held-out sample) | n | criticalpath-v5 | GPT-6.2-Astra, xhigh (Codex CLI) | Gemini 4 Neon, xhigh (Antigravity CLI) | Claude Opus 5.5 (Claude Code subagents, see caveats) |
| --- | --- | --- | --- | --- | --- |
| P3 Natural Plan calendar, official scorer | 30 | 28/30 (93.3%) [78.7, 98.2], template parser, no LLM | official 6/30 (20.0%) [9.5, 37.3]; post-hoc format-normalised 28/30 (93.3%) | 27/30 (90.0%) [74.4, 96.5]; post hoc 27/30 | 28/30 (93.3%) [78.7, 98.2]; post hoc 28/30 |
| P1 TCP, our pre-registered extractor | 30 | 21/30 (70.0%) [52.1, 83.3], gold-structure diagnostic, **not end-to-end** | 1/30 (3.3%) [0.6, 16.7]; post-hoc date-aware 12/30 (40.0%) [24.6, 57.7] | 19/30 (63.3%) [45.5, 78.1]; post hoc 20/30 (66.7%) | 23/30 (76.7%) [59.1, 88.2]; post hoc 25/30 (83.3%) [66.4, 92.7] |
| CIB C1 temporal diagnosis | 20 | 20/20 [83.9, 100], structured input | 20/20 | 20/20 | 20/20 |
| CIB C3 deterministic recovery | 20 | 20/20 [83.9, 100], structured input | 20/20 | 20/20 | 20/20 |

The oracle row on the same items is 30/30 (P3), 30/30 (P1), 20/20 (C1) and 20/20 (C3). "Official" / pre-registered
scores are the headline. "Post hoc" columns come from Amendment 3, which was written after seeing results; they are
diagnostics, applied identically to every model row.

What this shows, and what it does not:
- **No detectable difference between the engine and frontier models on P3, C1 or C3.** At n = 20–30 the Wilson
  half-width is about ±17 points. On P3 the engine **ties** the models (28/30 against 28/30, 27/30 and 28/30 post
  hoc); that is not an accuracy win. What the engine adds there is $0 cost, about 0.1 ms per item and determinism.
- **C1 and C3 are at ceiling for every system**, so they cannot separate systems. On C3 all three models also have
  zero-impact F1 = 1.000 and plan-verified 20/20 (the `score` fields of `results/cli_runs/*/cib-c3/*.json`;
  4 of the 20 items have no feasible recovery). The engine rows read the structured `project.json`, while the
  models read rendered text. The engine rows are a correctness check against an independent brute-force gold,
  not a capability comparison.
- **The P1 engine row is not comparable to the model rows.** It reads the dataset's gold structured fields and skips
  extraction from the dialogue.
- **Our TCP extractor under-credits answers written as dates** (open, SCI-3). It reads only `YYYY-MM-DD[ HH:MM]`
  stamps, and the prompt states no answer format, so "Wednesday, December 21, 2011" scores as wrong. GPT-6.2-Astra's
  1/30 is mostly this scorer artefact, not its TCP accuracy. The headline stays the pre-registered extractor; the
  date-aware column is shown next to it.
- **P3 official vs post hoc for GPT-6.2-Astra** (6/30 vs 28/30) is format: it wrote "Monday, 9:30–10:00." without
  the official "Here is the proposed time:" prefix, which the official parser requires.
- **Protocol caveats.**
  - These are agent harnesses, not bare API calls: each carries its vendor's system prompt plus one no-tools guard
    line.
  - Model ids are the ids *requested*; the model that actually served each call was not observed.
  - Cost is subscription quota, so there are no $ figures.
  - **The Claude row is not like-for-like** (SCI-4, open). It ran as batches of 7–25 items per session, with file
    access on a machine that holds the held-out answers (Amendment 1). Its tool use is self-reported (2–4 per
    record; `items_with_tool_use: 0` in the summary counts only answer-file events). Its records say effort "high",
    but that value is hard-coded and the plan says "session default", so treat the effort as unverified. No
    latency was recorded.
- **Pending: SCHEDBench (P2) model rows at medium effort** (Amendment 4). As committed, these partial records exist:
  - Claude Opus 5.5 via Antigravity: 9/80;
  - Gemini 4 Neon: 5/80;
  - GPT-6.2-Sol: 6/80, plus 6 items stopped by the Codex usage limit (Amendment 5).

  Codex is paused on quota; Gemini and Opus are partial. Nothing is scored, `summary_schedbench.json` does not exist
  yet, and no claim is made.

### Custom benchmark (CIB): engine against ablations and baselines, held-out

Source: `results/runs/_report/leaderboard.md`, generated by `bench/report.py` from `results/runs/*/records.jsonl`.
Decision rules: `bench/PREREGISTRATION.md` v2.4. Differences are paired by item, with bootstrap 95% CIs.

| Hypothesis | Comparison (held-out) | Result | Verdict |
| --- | --- | --- | --- |
| H1 formal temporal reasoning | C3: `criticalpath-v5` vs `ablation-greedy-levers` (n = 200) | 200/200 vs 161/200; −19.5 pp [−25.0, −14.5], McNemar p = 1.17e-9 | **supported against the ablation**. Against models: no detectable difference (ceiling, above) |
| H2 time-sensitive questions reduce regret | C5, regret(comparator) − regret(v5), n = 150 | `ablation-no-voi` +$353.8 [+168.1, +595.9]; `ablation-one-step` +$37.9 [+3.9, +82.0]; `baseline-greedy-one-step` +$135.4 [−107.8, +302.7] | **supported against −VOI and the one-step ablation; NOT supported against the greedy-one-step baseline** (CI includes 0) |
| H3 reservations | C5, `reservation-available` slice (n = 133): `ablation-no-reservations` − v5 | +$408.0 [+169.9, +695.2] | **supported on that slice** |
| H5 persistent execution | C6: v5 vs `ablation-no-persistent-memory` (n = 100) | 99/100 vs 99/100, +0.0 pp, McNemar p = 1 | **untestable as designed**: the ablation equals v5 |
| H4, H6 | — | not run | — |

Read these with care:
- **One item dominates C5 held-out regret.** v5's mean regret is $133.7 [20.9, 332.2] and its median is $0.
  Item `c5-heldout-0093` contributes $14,140.5 of the $20,057 total (70%); without it the mean is $39.7. Recomputed
  from the latest v5 record per item in `results/runs/*/records.jsonl`. On that item v5's first action is optimal
  and its later actions lose the money. The dev figure ($0.50) is not a performance claim.
- **The −two-step effect is suggestive only.** Its McNemar test on optimal first action is p = 0.125 (0/4), and it
  does not survive a multiplicity correction (below).
- **Production-heuristic baselines are partly straw men.** `chase-all`, `most-uncertain-first` and
  `critical-path-first` never reserve and always ask before acting. Their large losses (regret $1,968–$2,581 above
  v5) are partly by construction, so the independent comparator that matters is `baseline-greedy-one-step`.
- **H5:** idempotency keys persist in the mailbox (the "outside world"), so replaying from an empty store cannot
  duplicate anything. C6 (99/100) is conformance against our own gold, whose only v5 "failure" is a disclosed gold
  defect (Amendment 2). The restart guarantees rest on the demo's kill-after-every-step test, not on C6.
- **C4** (v5 against the deterministic v3, which claims P = 1 by design) is a sanity demonstration: 85% of held-out
  C4 items are generated so that the nominal plan fails.
- **Multiplicity.** The preregistration defines at least 20 confirmatory tests, with no correction and no designated
  primary comparison (review finding SCI-13). Treat only the large effects (H1 vs the greedy ablation; H2 vs −VOI;
  H3) as firm. The review reports a Bonferroni-10 interval of [−$2.2, +$101.4] for the −two-step difference.
- The "cluster-bootstrap" column for CIB in the leaderboard is a plain item bootstrap (one item per cluster).

### Public benchmarks, deterministic pipeline (no LLM, $0)

Source: `results/public/*.json`; details in [BENCHMARKS.md](BENCHMARKS.md).

| Benchmark (held-out, seed 0) | n | Result | 95% interval |
| --- | --- | --- | --- |
| P3 Natural Plan, calendar scheduling (official metric) | 100 | 96 solved (96.0%) | Wilson [90.2%, 98.4%] |
| P2 SCHEDBench JSPLib (our checker, not the official verifier): joint feasible ∧ gap ≤ 5% | 40 | 7/40 (17.5%); mean gap 27.9%; feasible 40/40 | joint [8.7%, 31.9%]; mean gap [23.4%, 32.4%] |
| P2 SCHEDBench RCPSP-SM: conservative verified feasibility | 40 | 1/40 (2.5%) | [0.4%, 12.9%] |

- JSPLib feasibility is trivial for a parse → dispatch pipeline. Quality is the joint metric KICKOFF preregistered,
  and a one-pass heuristic is about 28% above the best known solution.
- RCPSP-SM is reported conservatively because the released text can omit precedence arcs (BENCHMARKS.md,
  LIMITATIONS.md).
- P3 rules were written on dev items. That is a process claim: the parser and the held-out results first appear in
  the same commits, so it cannot be audited (SCI-18). The held-out score (96%) is above dev (93.1%).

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

### Local web UI (control tower)

```powershell
cd web; npm install; npm run build; cd ..   # builds web/dist (needs Node.js)
python -m cpath.cli serve                   # API + built UI on http://127.0.0.1:8765, prints a one-time login token
```

- The server binds to 127.0.0.1 only. `serve` prints a **one-time human login token**. Entering it in the UI opens a
  human session (HttpOnly cookie plus a CSRF token). Approving a plan in the UI also requires typing the first 8
  characters of its plan hash.
- **Replay mode:** open the UI with `?replay=1` to read the recorded fixtures in `web/public/replay/` instead of a
  live server (recording date and commit are shown in the badge). Replay mode cannot approve anything.
- The API contract is in the `cpath/api.py` docstring; the OpenAPI schema is served at `/api/openapi.json`.
- Status at master 9b5f6a7: the API, `serve` and the replay fixtures (`web/public/replay/`) are on master; the UI
  source (`web/package.json`, `web/src/`) is still on the UI branches (`w/ui-shell`, `w/ui-pages`, `w/ui-test`), so
  the `npm` step works only once those are merged. Without `web/dist`, `serve` runs the API alone.

### Runtime model and clean release

- Missions run deterministically unless a model key and budgets are set. See [MODEL_CONFIGURATION.md](MODEL_CONFIGURATION.md)
  (`ANTHROPIC_API_KEY` or `CLINE_API_KEY`, `CPATH_MISSION_MODEL_BUDGET_USD`, `CPATH_LLM_PROCESS_BUDGET_USD`).
  `GET /api/v6/runtime` shows which mode applies.
- To build a shareable archive without local state, credentials, traces or held-out answers:
  `python -m cpath.release --out criticalpath-release.zip`. The human approval token is generated fresh on each
  installation's first run.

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

**Approvals over MCP:** the MCP server has no approval tool. Agents can only call `request_approval`, which records
a request and returns the plan hash and the actions awaiting approval. A human approves through one of three
channels:
- the CLI, `python -m cpath.cli approve <job_store> <plan_hash>`, which shows the plan and asks for the first 8
  characters of the hash;
- the local web UI, with a human session (one-time login token → HttpOnly cookie + CSRF token) and the typed
  plan-hash prefix;
- the local API with the `X-Human-Token` header (the secret in `var/human_token`, which no endpoint or tool returns).

Each human approval is signed with that local secret, and MCP-driven runs ignore unsigned approvals.
Through the API (web session or `X-Human-Token`), approving only *records* the approval; nothing is sent until a
human calls `POST /api/jobs/{id}/advance`, which re-validates every approval against the current plan hash just
before sending (evidence that arrived after the approval re-plans and invalidates it).

**Proof that another agent can call it:** [`examples/mcp_client.py`](examples/mcp_client.py) uses the official
`mcp` client SDK. It spawns the server over stdio, lists the tools, and calls `diagnose`, `recover` and
`do_job("Why is Hall 2 late?")`. It then hands the returned certificate to `verify_certificate`, which passes, and a
forged copy with one edge changed, which is rejected. `tests/test_examples.py` runs this inside the gate.

**Host config:** [`examples/mcp_config.json`](examples/mcp_config.json) is a ready-made `mcpServers` entry for
Claude Desktop or Claude Code. Replace `REPO_PATH` with your checkout path.

## How to check us

- **Quotes are checked by code.** Every source is a `doc_id`, a character span and a quote.
  `cpath.project.quote_ok` requires the quote to equal the document text at that span. `--verify` checks every
  SourceRef (271 on Alpha at 9b5f6a7).
- **Independent certificate checker.** `cpath/engine/checker.py` re-verifies every certificate from the raw project
  data, and it does not import the solver (`check.py` enforces this). The certificates are:
  - negative cycle (late), feasible schedule (recovery), zero-impact lever;
  - minimum relaxation (how many days must give);
  - optimality over the candidate lever sets.
- **An independent oracle, for some numbers.** `gen/` does not import `cpath`. It recomputes Δ*, the cheapest
  recovery and the exact P(on time) of two plans, and `--verify` compares them: **3 of the 115 checks** are these
  oracle cross-checks. The other checks recompute numbers from the source data with the engine, the independent
  certificate checker or internal consistency rules. The ask/reserve dollar figures ($48,620.09, $56,273.75) are
  checked for internal consistency only.
- **Probabilities with lower bounds.** A plan is accepted only if its one-sided lower bound, on fresh validation
  samples, clears the target. Plans that miss it are shown as "not accepted".
- **Approvals bound to the plan hash.** Nothing is sent without
  an approval for the current plan hash. When an email changes the plan, older approvals become stale: they are
  reported and never used.
- **Kill/restart test.** Each step commits the job state, its action and any outbox intent in one SQLite
  transaction. Before every send the outbox marks the message `dispatched` and re-checks that the approval still
  matches the current plan. A restart re-sends with the same idempotency key, and the simulated mail provider
  refuses duplicates. `--verify` kills the job after every step and checks that no email is duplicated. This is an
  exactly-once *effect* in the simulated mailbox; a real provider must deduplicate on a key for the same guarantee.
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
| Models used, cost and latency | No LLM calls on the demo path. Every model call goes through `cpath/llm.py`, which caches it and logs model, tokens, cost and latency in `Envelope.usage`. Benchmark model rows were run through vendor CLIs (GPT-6.2-Astra, Gemini 4 Neon, Claude Opus 5.5; see Results), on subscription quota, so they have no $ cost. API-key rows in `bench/models.yaml` are still pending. |
| Ask before anything that can't be undone | Emails need a human approval bound to the current plan hash; agents can only request it (`request_approval`); a human approves via the CLI, the local web UI session, or `X-Human-Token` |
| Log every action | Append-only event log and action log per job (`--store DIR` to keep them) |
| Keep its own state, resume after restart | Job stores in `var/jobs/<id>/` (SQLite, one transaction per step); kill/restart test (`--crash-at`, and the sweep in `--verify`) |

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
| [BENCHMARKS.md](BENCHMARKS.md) | public benchmarks and model rows: what ran, what is pending |
| [LIMITATIONS.md](LIMITATIONS.md) | what this build does not do, and what its numbers do not mean |
| [RESEARCH.md](RESEARCH.md) | related work (verified citations); what is established, ours, or unverified |
| [VIDEO_SCRIPT.md](VIDEO_SCRIPT.md) | the ≤ 5-minute video, scene by scene |
| [orchestration/PLAN.md](orchestration/PLAN.md), [STATUS.md](STATUS.md) | build plan and build log |
| [BACKEND_STATUS.md](BACKEND_STATUS.md) | v6 backend: each audit finding (fixed / partial / unresolved) with evidence; the 15 demonstrations mapped to tests |
| [API_CONTRACTS.md](API_CONTRACTS.md) | v6 mission, events (SSE), math, scenario, research and runtime endpoints |
| [MODEL_CONFIGURATION.md](MODEL_CONFIGURATION.md) | runtime model (Claude Opus 5.5, medium effort), providers, budgets, the Cline effort limitation |
| [EVALUATION.md](EVALUATION.md) | v6 evaluation arms, production-workflow suite, reliability contracts; live arms pending |
| [examples/](examples/), [tasks.py](tasks.py), [Makefile](Makefile) | MCP client + config; task runner |

## Limits (summary)

- Synthetic data. There is no document extraction on the demo path.
- Probabilities are modelled under stated synthetic assumptions, not forecast.
- Exact search only: more than 16 levers, or more than 8 activities competing for one resource, returns
  `needs_human`.
- Question choice uses a one-step rule with a two-step override for up to 3 information sources; F4 and F5 are
  fixed. On C5 held-out it is not better than the greedy-one-step baseline (CI includes 0).
- The job compiler is rule-based.
- Frontier models tie the engine on every comparable benchmark sample (P3, C1, C3); see Results.
- Open review findings are listed in LIMITATIONS.md.

The full list is in [LIMITATIONS.md](LIMITATIONS.md).

## Team

[names, affiliations]
