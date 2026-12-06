# Amber CriticalPath v5: decision-aware recovery · kickoff (supersedes v4)

Use this together with **KICKOFF_v3_Amber_CriticalPath.md**. The v3 contract, certificates, runtime, demo rules and README map all still apply. v5 **replaces v4 completely**. It keeps v4's research layer, fixes the maths and benchmark problems found in review, adds one module (decision-critical verification), adds the official must-do items, and rebuilds the plan around the real dates.

> **Dates (checked 6 Dec, 20:00 IST)**
> - Round 1 closes **6 Dec 2026, 23:45 IST** (1:15 pm EST). Devpost, a saved copy of the official brief, Internshala and other teams' repos all give 6 Dec. No source mentions an 8 Dec extension.
> - Top 10 announced **12 Dec**. Finale, live in Mumbai, on **17 Dec**.
> - The plan follows from this. **Tonight: ship the Round 1 package (section 13, Phase A).** The research layer in v5 is the finale build. Anything finished before 23:45 goes into the submission.

---

## 0. What changed from v4, and why

| # | Change | Why | Source |
| --- | --- | --- | --- |
| 1 | Drop the "critical in ≥ 5 % of samples" lever filter. Use exact enumeration or branch-and-bound over all valid levers, and state what optimality covers. | The filter can remove the lever that protects a rare disruption, which is exactly the lever a 99 % target needs. Criticality also changes once other levers apply. | review, strengthened |
| 2 | A plan is accepted only if its **one-sided 95 % lower bound** is at or above the target. Each validation uses a fresh sample set and at most 3 candidates (Bonferroni). | A point estimate of 90.2 % does not show the modelled reliability is at least 90 %. | review, strengthened |
| 3 | Define the stochastic scheduling class exactly. Shared resources are handled through a partial-order schedule. Anything unsupported is refused, never ignored. | A forward pass cannot see crane conflicts, maximum lags or alternative modes. | review + own |
| 4 | Value of information becomes **act / ask / wait** with time-dependent lever prices, **reservations** and imperfect answers. | Waiting can cost the cheapest option even when other levers remain open. | review + own |
| 5 | Run a policy comparison in C5, including LLM policies. | Greedy value of information is not optimal. The comparison is the research result. | review + own |
| 6 | Priors are labelled "industry-informed synthetic assumptions", with misspecification tests. | A published average says nothing about variance or correlation. | review |
| 7 | **New module V4, decision-critical verification.** It reuses the value-of-information engine on extraction ambiguity. | One mechanism covers both kinds of uncertainty: what suppliers will do, and what the documents mean. | review idea, unified (own) |
| 8 | Triggers become typed and allowlisted. Every primitive gets an independent checker. Explicit user instructions are never overridden. | No `eval` of model text. Composed jobs must satisfy every constraint together. | review + own |
| 9 | Benchmark corrections. SCHEDBench is Findings of EMNLP 2026. TCP is from Cambridge, Oxford, LMU and Amazon, not MIT. Natural Plan stays, reframed as a cost benchmark. R-ConstraintBench is dropped because no public data was found. DynaSchedBench is optional. | Checked against papers and project pages. | verified |
| 10 | Section 2 adds the official "every entry must" list: MCP server, JSON, sources, confidence with hand-off, models with cost and latency, video ≤ 5 min, deck of 8–10 slides. | These come straight from the brief, and judges look for them in both rounds. | verified (copy of brief) |
| 11 | The demo uses **Kaya's own example jobs** word for word. | Judges recognise their own problem. | verified + own |
| 12 | Remove "hold features back for Round 2". | Official text says Round 2 takes agents "further, closer to how Amber works". It does not mention rewarding improvement. | verified |
| 13 | Statistics fixes: Brier score against realised outcomes, estimation error against exact enumeration, confidence intervals clustered by instance, feasibility and quality reported together. | Brier against exact probabilities is the wrong tool. Correlated renderings inflate confidence. | review + own |

---

## 1. The idea

**One line:** CriticalPath decides what to learn, what to spend and when to act, and proves why.

**Pitch:** "Most tools tell you what's late. CriticalPath tells you which late items matter, which question is worth asking, and which fix is worth paying for, and it proves each answer."

**Three contributions** (headline order for the deck and report):

1. **Proof-carrying recovery (v3).** Certificates show why a date binds and why a fix works, or why it gains 0 days.
2. **Decision-aware information acquisition (V2).** It asks only questions whose answers can change the plan, and only while the option is still open.
3. **Decision-critical verification (V4).** Checking effort goes to the extracted facts that can change the decision, not to all 500 of them.

**Unifying idea:** every uncertain input is a latent variable, whether it is a supplier's lead time or the model's reading of "03/04". One engine decides which latent variables to resolve, what that costs, and which deadline the answer must beat.

**What is new, stated honestly:**
- The algorithms are established: temporal networks, chance-constrained probabilistic temporal problems, Monte Carlo with common random numbers, value of information, partial-order schedules.
- Compiling language to a solver is not new either. SDDL (arXiv 2608.18409) compiles natural-language scheduling problems to a solver DSL and evaluates on SCHEDBench, so **never claim "first NL→solver".**
- On choosing which extracted facts to verify by **decision impact**, our search found only confidence-based selection, such as FaStfact, and selective fact-checking. Write "we did not find prior work that…" until a proper literature review is done, never "first".

**Why it fits Kaya:**

| Kaya's own example (official brief) | What CriticalPath adds |
| --- | --- |
| 1.1 "Chase every submittal more than a week late", update the log, "report which ones put the schedule at risk" | Schedule risk per submittal from float and P(on time); which chases can change the plan |
| 1.2 "Get the 480 V switchgear package for Project Alpha ordered by 2027-03-15 within budget X" | A `JobProgram` with `Deadline` + `Budget`, solved and certified |
| 1.3 Work over days with failing tools, stops and restarts, "never the same thing twice" | The v3 runtime: outbox, approvals bound to the plan hash, crash/restart tests |

---

## 2. Official "every entry must" checklist (judges check this in both rounds)

| Requirement (from the brief) | How we meet it | Owner |
| --- | --- | --- |
| Callable by another agent: "run as an MCP server" | `cpath/mcp_server.py` exposes `diagnose`, `recover`, `rank_questions`, `verify_certificate`, `run_job` | H1 |
| Structured output (e.g. JSON) | Every tool returns a pydantic model; a JSON schema is published in `schemas/` | H1 |
| Sources for every answer | Each fact carries `doc_id` and character span. **A quote must be an exact substring of its source; code checks this.** | extraction |
| Confidence score, with hand-off to a human when unsure | P(on time) with an interval; extraction confidence; compiler agreement; `needs_human` with a reason | all |
| Never make things up | Unverifiable quote → rejected. Unsupported constraint → refused. Every number can be recomputed. | all |
| README with simple setup | One command; `REPLAY=1` offline | W-F |
| Name the AI models used, with rough cost and response time per run | `bench/models.yaml` plus a per-run ledger, as a table in the README | W-E |
| Ask a human before anything that can't be undone | Approvals bound to the plan hash; a new email invalidates them | runtime |
| Log every action and every specialist call | Append-only event log | runtime |
| Keep its own job state and resume after restart | Persisted job state; kill-at-every-step test | runtime |
| Data: "public sources, or sample data you prepare yourselves, and explain how you got it" | `DATA.md` and `PRIORS.md`: generator, seeds, published anchors | W-C |
| Deliverables: repo + README, **video ≤ 5 min**, **deck of 8–10 slides**, team names and affiliations, division | Phase A checklist (section 13) | you |

---

## 3. Uncertainty model, shared by every v5 module

**Latent variables**
- Discrete factors: congestion per vendor and disruption per route, each with 2–3 states.
- Item durations have 3–5 outcomes and are conditionally independent given the factors: P(d_i | f).
- Exact enumeration covers factors *and* items. Cap it at about 3¹⁰ ≈ 59k scenarios.

**Priors** (industry-informed synthetic assumptions)
- Anchor averages come from Wood Mackenzie's Q2 2025 survey: switchgear about 44 weeks, power transformers about 128 weeks, generator step-up transformers about 144 weeks.
- Variance, skew and correlation are **our assumptions**. Label them in `PRIORS.md`.
- Never call them fitted forecasts.

**Sampling**
- Search: one shared set with common random numbers, S_opt = 2,000.
- Validation: a **fresh** independent set of 10,000 for each candidate validated.
- Small instances: exact enumeration.

**Supported stochastic class (exact per sample)**
- Each event time is a **monotone non-decreasing function** of its predecessors' times. Allowed functions:
  - `max` over predecessors;
  - `+ duration`;
  - "not before" release dates;
  - "next booking window", which snaps to the next window start (`np.searchsorted`).
- Deadlines are checked afterwards.
- One vectorised numpy forward pass per sample is exact for this class.
- Lever effects are monotone sample by sample, which section 4 relies on.

**Outside that class: never silently ignored**

| Constraint | Handling | What the number means |
| --- | --- | --- |
| Mutually exclusive levers | Invalid lever sets are skipped | exact |
| Shared resource (a crane) | CP-SAT chooses a resource-feasible order on the P50 scenario. That order becomes precedence arcs (a partial-order schedule), and V1 evaluates the resulting policy. | reliability of *this sequencing policy*, a lower bound on an adaptive policy |
| Maximum lag between activities | Checked per sample on the as-soon-as-possible schedule; a violation counts as failure | reliability of the as-soon-as-possible policy (conservative) |
| Alternative modes or anything else | `unsupported_combination` → `needs_human`, with the reason | none, it is refused |

**Fast reweighting (enables recompute in under 2 seconds)**
- Compute the finish-time tensor `F[lever_set, sample]` once.
- Any posterior after an answer is a **weight vector over the same samples**. Weights come from the likelihood P(answer | latents), so no resampling is needed.
- Report the effective sample size. If it falls below 500, redraw samples from the posterior.

**What we may claim**
- "The certificate proves feasibility for the stated constraints."
- "The modelled probability is a statistical estimate under the stated synthetic distributions, with a 95 % interval."
- Never call a probability a guarantee or a forecast.

## 4. V1: risk-aware recovery (`cpath/stochastic.py`, `cpath/chance.py`)

**Outputs**
- P(on time) per milestone with a two-sided 95 % interval and the **one-sided 95 % lower bound**.
- P50 and P90 dates with order-statistic intervals.
- Expected days late.

**Objectives**
- Minimise lever cost subject to P(on time) ≥ 1 − α, accepted on the lower bound.
- Minimise expected loss = lever cost + delay loss. Delay loss is piecewise linear: a daily rate, caps and liquidated-damages steps.

**Search, exact over the candidate set**
1. Candidates are every lever valid now. There is **no criticality filter**. Budget limits and mutual exclusions prune lever sets.
2. **Monotonicity:** levers only shorten durations, advance windows or add capacity. On the shared samples, each sample's finish time is therefore non-increasing as levers are added. This gives:
   - **An infeasibility certificate in one evaluation.** If *all* levers together miss the target, then nothing can meet it. The UI says: "No combination of available levers reaches 90 %. All of them together reach 84 % (lower bound 83.2 %)."
   - **Exact branch-and-bound.** For a partial set S:
     - an upper bound on P is S plus every remaining lever;
     - a lower bound on loss is cost(S) + the delay loss with every remaining lever applied.
     - Prune a branch on either bound.
   - Up to 12 levers, simply batch all 4,096 subsets along an extra array axis.
   - A lever with side effects is flagged non-monotone. It gets enumeration only, with no pruning.
3. **Select with a margin:** choose the cheapest set whose lower bound on the search set meets the target. Its point estimate then sits above the target, so it is likely to pass validation.
4. **Validate:**
   - Use a fresh set of 10,000 samples.
   - Accept if the one-sided Wilson lower bound is at or above the target. With z = 1.645 and k candidates, use z_{α/k}; for k = 3, z ≈ 2.13.
   - If it fails, validate the next candidate in cost order on a *new* fresh set, up to k = 3.
   - Never re-tune on a used validation set.
   - Report every attempt.
5. **Optimality wording:** "Cheapest lever set meeting the target on the sample-average problem, exact over the stated candidate set. Its modelled reliability is validated on independent samples with a one-sided 95 % bound." Never say "globally optimal" or "guaranteed". If the search was heuristic, write "within the retained candidate set".

**Displays**
- Side by side: the "deterministically feasible" plan and the "reliable at target" plan.
- The **cost-versus-reliability frontier** (chart 5).

## 5. V2: decision-aware information acquisition (`cpath/voi.py`)

**Questions**
- A question q yields a signal y about one latent variable. It has:
  - a cost;
  - a response delay τ_q;
  - an owner role;
  - a **reliability matrix** P(y | latent).
- Example: a vendor email reply is cheap, takes 2 days and is about 85 % reliable. A factory witness inspection costs about $3k, takes 5 days and is about 99 % reliable. Both are synthetic assumptions, stated in `PRIORS.md`.

**Levers depend on time**
- Each lever has a price over time c_l(t) and a `valid_until` day.
- **Reservations** are optional: pay r now to keep lever l open until t + h, for example a freight-slot hold.

**Decision rule (one-step lookahead in production)**

At time t with belief b, the agent picks the cheapest of three choices. Here A is a lever set, R a set of reservations, and L the delay loss.

```
Q_act(b,t)       = min_A [ c_A(t) + E_b[L | A] ]
Q_ask(b,t,q,A₀,R) = C(q) + c_{A₀}(t) + c_R
                   + E_y[ min_{A ⊇ A₀, A ∈ avail(t+τ_q, R)} ( c_{A∖A₀}(t+τ_q) + E_{b|y}[L | A] ) ]
Q_wait(b,t)      = E_events[ V(b', t+Δ) ]          # scheduled updates only
V(b,t)           = min{ Q_act, min_{q,A₀,R} Q_ask, Q_wait }
net value of q   = Q_act − min_{A₀,R} Q_ask(·,q,·,·)     # "net EVSI"; >0 ⇒ worth asking
```

In words, asking can be combined with committing some levers now (A₀) and buying reservations. Each posterior is computed by reweighting samples (section 3), so the whole ranking takes milliseconds.

**Worked example**

The first four rows were checked by hand. The reservation row is our own extension.

| Choice | Expected cost |
| --- | --- |
| P(expedite needed) = 0.4; expedite $14k; miss $100k | — |
| Expedite now | $14,000 |
| Do nothing | 0.4 × $100k = $40,000 |
| Ask ($1k, answer arrives before the lever expires), then decide | $1k + 0.4 × $14k = **$6,600**, so the question's net value is **$7,400** |
| The slot expires *before* the answer, so asking alone is useless | $1k + $40k = $41,000, so expedite now ($14k) |
| Same, but a **$2k slot hold** keeps the lever open | $1k + $2k + 0.4 × $14k = **$8,600**, saving $5,400 against expediting now |

The demo's real numbers come from the generated project, not from this table.

**Don't-chase list.** Each item shows its reason code and the number behind it:
- `no_flip`: no answer changes the best lever set, because slack absorbs it.
- `too_late`: the answer arrives after every lever it could change expires, and no reservation is worth buying.
- `costs_more`: the question costs more than it could save.

**Job integration (CHASE)**
- Explicit instructions are obeyed. "Chase every submittal more than a week late" compiles to `ContactPolicy(all_overdue)`, so we chase all of them, with approvals.
- The report then says which put the schedule at risk and which could not change the plan, and it **recommends** `voi_positive_only` for next time.
- **Never override the user silently.**
- Metrics: contacts made, contacts that changed the plan, contacts avoided under the recommended policy.

**Policy comparison** (the C5 research result)

| Policy | Description |
| --- | --- |
| chase-all | Contact every overdue item |
| most-uncertain-first | Widest distribution first |
| critical-path-first | Currently critical items first |
| greedy net-VOI | Our default (one step) |
| two-step lookahead | Pairs of questions (complementary questions) |
| LLM-direct (frontier, cheap) | The model chooses act/ask/wait from the same observations |
| LLM + sandbox | The model plus OR-Tools and networkx, up to 15 steps |
| exact expectimax | Reference policy with the same information, actions and timing (small instances) |
| hindsight oracle | Lower bound only, reported separately |

## 6. V4 (new): decision-critical verification (`cpath/verify_alloc.py`)

**Ambiguity.** Extraction emits, for every fact, a primary reading plus *alternative readings*, each with its source span. Alternatives come from rules first and the model second. Examples:
- "03/04": 3 April or 4 March. This is a real risk between a US vendor and an Indian site.
- "ships wk 32": ISO week, ex-works or on site.
- "approved as noted": approved, or revise and resubmit.
- An Incoterm that moves the delivery point.

**Decision impact of a fact f**
- Re-solve with each alternative reading, using the cached sample tensor.
- impact(f) = P(alternative) × the change in the decision. A change in the decision means any of these:
  - the lever set changes;
  - the ask list changes;
  - Δ* changes;
  - P(on time) moves by more than the tolerance.

**Verification ladder**
1. **Free (code):** the quote is an exact substring; the date parses consistently with the document's locale and the sender's other emails.
2. **Cheap:** a second model **from a different vendor** re-reads the span.
3. **Costly:** ask the sender or a human, which is a V2 question with a cost and a delay.

The budget is spent by the same net-value rule as V2.

**UI.** A Verify panel lists, for example, "2 facts can change today's decision: both verified. 41 ambiguous facts can't: skipped (list)."

**Experiment (C8).** Under a **fixed verification budget**, compare:
- uniform;
- random;
- model-confidence-only (FaStfact-style);
- decision-aware.

Metrics: end-to-end decision accuracy and $ regret against budget (chart 6). The hypothesis: decision-aware verification improves end-to-end accuracy and economic outcome under a fixed inference budget.

**Also used on the job itself.** Two different vendors' models compile the job text. The canonical `JobProgram`s must match, or the agent asks one clarifying question, or sets `needs_human`.

## 7. V3: typed job language (`cpath/ir.py`)

**Primitives**
- Same as v4: Deadline, Probability, Budget, Buffer, DelayCost, ResourceCapacity, ApprovalRequired, ContactPolicy, Scope.
- `Trigger` is now **typed**:

```python
class Trigger(BaseModel):
    type: Literal["trigger"]
    metric: Literal["p_on_time", "float_days", "expected_days_late", "cost_to_target"]
    milestone: str
    op: Literal["<", "<=", ">", ">="]
    threshold: float
```

It is evaluated by an allowlisted evaluator. **No `eval` of model output, ever.**

**Composition means one problem, not separate calls**
1. Deterministic constraints, `Budget`, lever exclusions and `Scope` define the feasible lever sets (CP-SAT or enumeration).
2. `ResourceCapacity` becomes partial-order-schedule arcs (section 3).
3. `Probability` and `DelayCost` go to V1 over those sets.
4. `ContactPolicy` goes to V2.
5. `Trigger`s go to the runtime monitor.

**Compositional verification**
- Every primitive type has an independent `check(plan, evidence) -> Verdict`, written without importing the solver.
- A plan is accepted only if **every** check passes.
- The output JSON lists a verdict per primitive.
- Unsupported combinations return `needs_human` with the reason.

**Failure handling.** A type-check failure goes back to the compiler once, with the error. A second failure sets `needs_human`.

---

## 8. Benchmarks: protocol committed before any final run (`bench/PREREGISTRATION.md`)

### Public (all checked)

| ID | Benchmark | Subset | Metrics | Notes |
| --- | --- | --- | --- | --- |
| P1 | **TCP**: Ding et al., EMNLP 2025 (Cambridge, Oxford, LMU, Amazon); HF `Beanbagdzf/TCP` | 100 seeded (50 short, 50 long) | exact answer; extraction accuracy; solver on gold structure | Check the licence on the dataset card. The paper names asynchronous scheduling and time zones as failure modes. |
| P2 | **SCHEDBench**: Sharma & Sharma, Findings of EMNLP 2026; 1,132 instances; HF `SCHEDBench/SCHEDBench` | JSP + single-mode RCPSP + multi-mode RCPSP, about 120 **source instances with all their renderings** | feasibility; gap on feasible solutions; **joint** "feasible ∧ gap ≤ 5 %"; failures count as failures | Confidence intervals **clustered by source instance**. The project page reports frontier feasibility far from the ceiling (best 55.9 %); check against the paper. Cite SDDL (arXiv 2608.18409) as prior LLM+DSL work on it. |
| P3 | **Natural Plan**, calendar scheduling (DeepMind, 2024) | 100, **run whatever the pilot shows** | official evaluator + **cost and latency** | A 2025 study reports reasoning models solving calendar scheduling. Present it as "a cheap model plus CriticalPath matches frontier accuracy at a fraction of the cost", not as an accuracy gain. |
| P4 (optional) | **DynaSchedBench** (ICML 2026), dynamic flexible job shop with an event simulator and LLM-agent CLI | only if the adapter takes under a day | its own metrics | The dynamic setting suits contribution 2. Its paper found LLM agents rarely beat dispatching heuristics. |

**Cut:** R-ConstraintBench (no public dataset found, only a leaderboard), GAIA2 and SentinelBench.

**Be clear about what each benchmark shows.** P1–P3 validate the *deterministic* engine. Decision-making under uncertainty is validated only by CIB tracks C4, C5 and C8. Never present a P-benchmark gain as evidence for V1, V2 or V4.

### Custom: ConstructionIntervene-Bench (CIB)

- Generated by `gen/generator.py` with fixed seeds.
- Ground truth comes from `gen/oracle.py`, which is written by a **different vendor** and must not import `cpath/`. `make check` enforces this.
- **Development and test generator configurations are split.** Test seeds are sealed in the preregistration commit.

| ID | Track | Generated | Baseline subset | Metrics |
| --- | --- | --- | --- | --- |
| C1 | Temporal diagnosis | 200 | 60 | feasibility accuracy, Δ* exact, binding-chain F1 |
| C2 | Contradictory evidence | 200 | 60 | date roles (required/committed/forecast/actual) correct; Δ* exact |
| C3 | Deterministic recovery | 200 | 60 | oracle-verified feasibility, cost gap, zero-impact F1 |
| C4 | Risk-aware recovery | 150 | 40 | **estimation error** against exact enumeration (MAE); **calibration** against realised outcomes (Brier + reliability diagram); cost at target against the exact optimum; acceptance rate under the lower-bound rule |
| C5 | Information acquisition (dynamic, partially observable) | 150 small, exactly solvable | 40 | **$ regret** against exact expectimax, policy comparison (section 5), contacts made/avoided; worlds with **misspecified priors and shifted correlations** |
| C6 | Dynamic execution | 100 streams | 15 | duplicates (0), stale approvals executed (0), final state correct |
| C7 | Composed unseen jobs | 60 + **Kaya's 3 official example jobs, verbatim and paraphrased** | 60 | `JobProgram` exact or equivalent; every primitive check passes; end result correct |
| C8 | Decision-critical verification | 150 with injected ambiguities | 40 | decision accuracy and $ regret against verification budget, for 4 allocation policies |

**C5 simulator**
- The agent sees events and chooses ask, act, wait or request approval.
- An independent simulator reveals outcomes, which stay hidden until their event occurs.
- Every policy runs on the **same** sampled worlds.
- Regret = E[loss(policy)] − E[loss(reference)], with the reference given the same information, actions and timing.
- Disclose that CriticalPath samples while the reference enumerates exactly.

### Running many models: one harness

```
bench/run.py --suite {p1,p2,p3,c1..c8} --system {direct,sandbox,cpath} --model <alias> [--n N --seed S]
bench/report.py   → tables with CIs, the 6 charts, leaderboard.md, leaderboard page in the demo
```

- `bench/models.yaml` holds each model's vendor, API model ID, price per million tokens and reasoning effort.
  - Claude: `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`.
  - OpenAI and Google: **copy the IDs from the vendor docs on the day; don't guess.**
- Cache key = hash(prompt, model, params). Cached responses are committed, so every table replays offline.
- A ledger records cost, tokens and latency per run. That covers the official "rough cost and response time per run".
- **Billing:** Claude Max, ChatGPT Plus and Gemini Ultra power the *coding agents*. Benchmark calls need **API keys billed separately**. Budget about $25–70: cheap models about $1–3 each, frontier models with high reasoning $20–60 in total. Cap effort and instance counts.

| System | Purpose |
| --- | --- |
| Frontier models from 3 vendors, used directly at high reasoning | strongest direct baselines (P1, P2, C1, C3, C4, C5, C8 subsets) |
| Cheap model from each vendor, used directly | matched-model baseline |
| **Cheap model + Python sandbox (OR-Tools, networkx), up to 15 steps, same documents** | **the baseline that matters most** |
| CriticalPath v3 (deterministic) | isolates V1, V2 and V4 |
| CriticalPath v5 × 2–3 model families | the full system; shows the gain holds across vendors |
| Exact reference / hindsight oracle | optimum / lower bound |

**Ablations (CIB):** remove each in turn:
- solver;
- authority rules;
- stochastic layer;
- value of information (use chase-all instead);
- reservations;
- decision-critical verification (use uniform instead);
- branch-and-bound (use greedy instead);
- persistent memory;
- approval invalidation.

**Statistics**

| Metric | Method |
| --- | --- |
| Binary success rate | Wilson interval |
| Paired accuracy difference | McNemar or paired bootstrap |
| $ regret / loss | paired bootstrap over **projects** |
| SCHEDBench | bootstrap clustered by source instance |
| Probability estimation | MAE against exact enumeration |
| Calibration | Brier + reliability diagram against realised outcomes |
| Robustness | held-out generator configurations, unseen phrasings, misspecified priors, shifted correlations, larger projects |

**Threats to validity, stated in the report and README**
- Home advantage on CIB. Mitigated by an independent oracle from another vendor, held-out configurations, the same tools and documents for baselines, and a public generator.
- Synthetic priors.
- Monte Carlo versus exact enumeration.
- Small baseline subsets: say what difference each subset size can detect.

**Rules**
- Keep every planned result, including losses.
- No number appears on a slide or in the README before its run is committed.
- The preregistration commit hash is quoted in the report.

---

## 9. The demo: built so it cannot fail

**Rules**
1. **Every number on screen is computed** from the demo project. `make demo-verify` re-derives each displayed number and asserts it is equal.
2. Act 1's "general model" answer is a **real cached output** with the model name and date, and the prompt is in the repo. We never write it.
3. **Offline by default.** `REPLAY=1` uses cached LLM calls, and the live laptop works in airplane mode.
4. **Judge controls stay in tested ranges.** The risk target is 50–99 %, plus lever on/off and the delay-cost slider. CI tests the whole control grid, so no state crashes live. Recompute takes under 2 seconds because of reweighting.
5. **Backups:** a local MP4, static screenshots and a printed one-page flow. A hosted version is optional; the brief doesn't require one.
6. **Rehearse** three full runs on the finale laptop, including one with the network off.

**Story.** "Project Alpha, Hall 2 energization, 480 V switchgear." The project name and the 480 V switchgear package come from Kaya's 1.2 example. All the data is synthetic and labelled as such.

**Screen.** One Decision Card per milestone:

| Panel | Shows |
| --- | --- |
| Status | required date vs P50/P90; P(on time) with interval and lower bound; Δ* |
| Why | certificate chain with email quotes; verify button |
| Ask | net value of each question in $; reservation offers; the don't-chase list greyed out with reason codes |
| Spend | deterministic plan vs reliable-at-target plan; frontier; counterfactual table with ZERO-IMPACT badges; "not accepted: lower bound below target" where it applies |
| Verify | decision-critical facts with their status; skipped facts with reasons |
| Act | drafts per owner; approvals bound to the plan hash; outbox; event log |

**Six acts (video ≤ 5:00, target 4:30; the same flow live in Mumbai)**

| Time | Act | The moment |
| --- | --- | --- |
| 0:00–0:35 | **The $40k mistake** | A real cached frontier-model answer recommends expediting. CriticalPath shows it gains 0 days and certifies why. |
| 0:35–1:15 | **Kaya's job, word for word** | "Chase every submittal more than a week late." It chases all of them, as told, with approvals, and reports that *k* put the schedule at risk and the rest can't change the plan, with reasons. |
| 1:15–2:15 | **Ask before you spend** | UPS shipping is ±10 days uncertain, but slack absorbs it: don't chase. One switchgear question is worth $X, but the freight slot expires before the answer, so it **holds the slot for $Y and asks**. The draft goes out after approval. |
| 2:15–3:00 | **Answer arrives, then a risk-aware plan** | The deterministic plan is feasible but only P % likely. The cheapest plan whose lower bound clears 90 % costs $W. The judge moves the target and it recomputes in under 2 seconds. |
| 3:00–3:40 | **Days, not minutes** | A new vendor email says "03/04". That ambiguity is decision-critical, so it is verified while 41 others are skipped. The approval is invalidated because the plan hash changed. Kill and restart: no duplicate email. |
| 3:40–4:30 | **Evidence** | Public benchmarks, CIB regret against the exact reference, the verification-budget curve, cost per run, and the MCP tools Amber can call. |

**The demo project must satisfy** the 6 v3 properties **plus** the following, all verified by the solver in `make demo-verify`:
- (7) A high-variance item whose net question value is 0, because slack absorbs it.
- (8) A low-variance item whose question has net value > 0, because the answer flips the lever choice before the lever expires.
- (9) The deterministically feasible plan has P(on time) < 70 %, and the cheapest plan with lower bound ≥ 90 % is a different plan.
- (10) A question whose answer arrives after its lever expires, where hold plus ask beats acting now.
- (11) One ambiguous fact that flips the decision, and at least 10 that don't.
- (12) One candidate whose point estimate is at or above target but whose lower bound is below it, shown as "not accepted".

## 10. Six charts for the deck and report

1. Public benchmarks: CriticalPath against direct models and the model+sandbox baseline, with intervals.
2. Accuracy against complexity: documents, constraints, contradictions.
3. Cost against accuracy: a cheap model plus CriticalPath against frontier models (P3 belongs here).
4. Ablations on CIB: regret and accuracy.
5. Recovery cost against target reliability: the efficient frontier for the demo project.
6. **Decision accuracy against verification budget:** 4 allocation policies (C8).

## 11. Grading map

The 40/30/20/10 weights come from another team's README. The saved copy of the official brief does not show them. The official text does list the must-dos (section 2), and "Something a procurement manager would use tomorrow". Plan for judges testing with **their own realistic inputs**: that is what C7 and graceful `needs_human` cover.

| Criterion | Evidence judges will see | Make it land |
| --- | --- | --- |
| Accuracy (40 %) | Certified Δ* and binding chains; P1–P3 against direct and model+sandbox baselines; CIB regret against the exact reference; calibration plots; per-primitive checks on unseen jobs | Results table on the README's first screen, with intervals and committed run hashes |
| Customer value (30 %) | "$ not wasted" (zero-impact levers); "contacts that mattered / contacts avoided"; cost at 90 % reliability; slot-hold savings; Kaya's own 3 jobs solved | Put every claim in $ and days. Add one quote from a construction practitioner (with permission). |
| Trustworthiness (20 %) | Quotes checked by code; three certificates with an independent checker; probabilities with lower bounds; "not accepted" plans shown; decision-critical verification; approvals bound to the plan hash; explicit limits; never overriding instructions | A "How to check us" section and a verify button on every number |
| Build quality (10 %) | One command; `REPLAY=1`; MCP server; cost and latency per run; crash-at-every-step test; `make demo-verify` | A 60-second quick start that works on a fresh clone |

## 12. Submission README: the first screen

1. One-line pitch, a 30-second GIF, the video link.
2. "What it does for a procurement manager": three bullets with $ and days from the demo.
3. **Results table**, with committed runs only, intervals and the preregistration hash.
4. Quick start: one command, `REPLAY=1`, an MCP config snippet.
5. How to check us: certificates, quotes, intervals, approvals, limits.
6. **Models used, cost and latency per run** (required).
7. **Data provenance** (required): generator, seeds, published anchors, "synthetic".
8. Limits and what's next.

---

## 13. Plan and gates, rebuilt for the real dates

**Phase A: tonight. Submit by 23:15 IST; Devpost closes 23:45.** The detailed build plan and the plug-in skeleton are in **TONIGHT_Phase_A.md**. The table below is the short version.

| By (IST) | Do |
| --- | --- |
| 20:15 → 20:45 | Pick a branch (wrap existing v3, or build the slice). Freeze the plug-in contract. |
| 20:45 → 22:00 | Build in parallel; merge every 30 min. **Feature freeze at 22:00.** |
| 22:00 → 22:30 | README (section 12, with only results actually run, otherwise "in progress"; models, cost, latency; data provenance). Deck finalised. Fresh-clone test with `REPLAY=1`. |
| 22:30 → 22:50 | Record the video (≤ 5 min) from `REPLAY=1`. |
| 22:50 | **Save a complete draft on Devpost:** track, challenge, division, repo, video, deck, all team names and affiliations. |
| 23:15 | Final submit. Don't touch it after that. |

Phase A rule: **no invented numbers.** A missing result says "in progress". A wrong number costs more Trustworthiness than a missing one costs Accuracy.

**Phase B: 7–11 Dec (start straight away; don't wait for the Top 10 list)**

| Day | Work | Gate |
| --- | --- | --- |
| 7 Dec | V1 (reweighting tensor, branch-and-bound, lower-bound acceptance); C5 simulator and exact reference (Gemini); model+sandbox baseline; `bench/run.py` + `models.yaml` | the demo properties (7)–(9) verify |
| 8 Dec | V2 with reservations and imperfect answers; C4, C5; P2 adapter | the C5 policy table runs end to end |
| 9 Dec | V4 decision-critical verification; C8; V3 typed language and compositional checks; C7 with Kaya's jobs | (10)–(12) verify; **commit the preregistration** |
| 10 Dec | Full runs (P1–P3, C1–C8, ablations) | every chart comes from committed runs |
| 11 Dec | Technical report (6 pages); README update; review by a different vendor ("write failing tests, don't fix") | — |

**Phase C: 12–16 Dec (if Top 10). "Closer to how Amber works."**
- An orchestrator agent calls the CriticalPath MCP tools, showing the 1.2 conductor pattern.
- A realism check with one construction person.
- Hardening the live demo and rehearsing three times.
- Optional P4 (DynaSchedBench) and two-step lookahead at scale.

**Finale: 17 Dec, live in Mumbai.**

**Next-steps list** (only genuinely unfinished work, nothing finished and held back): Bayesian vendor reliability with partial pooling once real history exists; a study with 5 practitioners; voice or glasses capture; a larger C5.

## 14. Workers (at most 7 at once)

**Model settings for every session:** Claude Code uses **Opus 5.5 at high effort**, Gemini CLI uses **Neon at extra high**, and Codex uses **GPT-6.2 at extra high**. "Claude Code", "Gemini" and "Codex" below always mean these settings.

| Phase | Worker | Tool | Owns |
| --- | --- | --- | --- |
| A | H1 | Claude Code | MCP wrapper, JSON schemas, merges, `make check` |
| A | W-F | Claude Code | README, replay, video capture |
| A | W-C | Gemini | deck, `DATA.md`, `PRIORS.md` |
| B | W-B2 | Claude Code | `stochastic.py`, `chance.py` (tensor, reweighting, branch-and-bound, lower bound) |
| B | W-I | Claude Code (separate session) | `voi.py` (act/ask/wait, reservations, imperfect answers) |
| B | W-I-ref | **Gemini** | C5 simulator + exact expectimax reference (no `cpath` import) |
| B | W-V | Gemini | `verify_alloc.py`, ambiguity rules, C8 generator |
| B | W-C2 | Gemini | `ir.py` compiler, typed triggers, per-primitive checkers, C7 |
| B | W-F2 | Codex | model+sandbox baseline, `bench/run.py`, ledger |
| B | W-H | Codex | P2 SCHEDBench adapter (clustered CIs, joint metric) |
| B–C | Reviewer | the vendor that did *not* write the module (GPT for Claude's maths, Claude for Gemini's) | "write failing tests, don't fix" on V1, V2, V3 and V4 |

**Rules carried over from v3:** frozen contract, one worktree per worker, `make check` gate, 45-minute integration ticks, `STATUS.md`. Schemas for V1–V4 enter `schemas.py` at one integration tick only, through H1. Keep the repo **outside OneDrive**.

## 15. Claims ledger

| Say | Never say |
| --- | --- |
| "certificate proves feasibility for the stated constraints" | "guaranteed on time" |
| "modelled P(on time) 91 % (one-sided 95 % lower bound 90.3 %) under stated synthetic distributions" | "91 % chance in reality", "forecast" |
| "cheapest plan meeting the target on the sample problem, exact over the candidate set" | "globally optimal" (unless exact enumeration was used, and then still "under the model") |
| "reliability of this sequencing policy (lower bound)" | a reliability that ignored a constraint |
| "we did not find prior work that…" | "first", "novel" (before a literature review) |
| "in our runs (commit abc123), on N items, with interval" | any number without a committed run |

## 16. Prior work to cite (check exact references before the report)

- Simple temporal networks with uncertainty and dynamic controllability (Morris, Muscettola, Vidal).
- Chance-constrained probabilistic simple temporal problems (Fang, Yu, Williams, AAAI 2014).
- Partial-order schedules and precedence-constraint posting (Policella, Cesta, Oddi, Smith).
- Value of information and expected value of sample information (Raiffa & Schlaifer; Howard).
- Sample-average approximation for chance constraints (Luedtke & Ahmed; Pagnoncelli et al.).
- TCP (EMNLP 2025); SCHEDBench (Findings of EMNLP 2026); SDDL (arXiv 2608.18409); Natural Plan (2024); R-ConstraintBench (arXiv 2508.15204); DynaSchedBench (ICML 2026).
- Selective verification: FaStfact (arXiv 2510.12839); calibrated selective fact-checking (arXiv 2607.18240).
