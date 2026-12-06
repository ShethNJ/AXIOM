# Amber CriticalPath v4 — decision-aware recovery · kickoff addendum

Use together with **KICKOFF_v3_Amber_CriticalPath.md**. Everything in v3 stays in force: the contract, certificates, runtime, demo rules and README map. This file adds the v4 research layer, the benchmark protocol and a tiered plan for 6–8 December.

**Deadline caution:** the public Devpost page still showed 6 Dec, 23:45 IST when last checked. Treat 8 Dec as real only once the Devpost portal itself shows it. Keep a complete Tier-0 submission saved on Devpost at all times.

---

## 1. The idea in one line

**CriticalPath decides what to learn, what to spend and when to act, and proves why.**

- **v3 answered:** what binds the date, and what is the cheapest certified fix.
- **v4 adds:** given uncertain lead times, which question is worth asking, which fix is worth paying for, and at what on-time probability.

**Pitch:** "Most procurement tools tell you what's late. CriticalPath tells you which supplier to call, which fix is worth the money, and proves it."

**What is new, stated honestly:** the algorithms are established (temporal networks, Monte Carlo with common random numbers, chance constraints, value of information). The contribution is putting them inside a language-driven, restart-safe agent that runs over days on construction evidence. Prior work already connects language models to scheduling solvers. For example, a SCHEDBench follow-up paper uses a formal DSL with a solver, so cite it, and don't claim "first NL→solver".

## 2. One uncertainty model, shared by every v4 module

- **Discrete, correlated durations.** Each uncertain duration has 3–5 outcomes with probabilities, e.g. fabrication in {8, 10, 13} weeks with {0.5, 0.35, 0.15}. Correlation comes from shared latent factors: a factory-congestion factor per vendor and a port-disruption factor per route. Each factor shifts every duration it touches.
- **Grounded priors.** Set the ranges from published lead-time reports. For example, Wood Mackenzie's Q2 2025 survey has switchgear averaging 44 weeks and power transformers 128 weeks. Cite sources in `PRIORS.md` and mark everything as synthetic project data.
- **Sampling.**
  - One fixed sample set (S = 2,000) with **common random numbers** is shared by every intervention comparison.
  - An **independent** sample set (S = 10,000) is used only for final validation numbers.
  - Every probability is reported with a 95% interval.
- **Fast evaluation.** The lifecycle network is acyclic, so compute each sample's longest path as a vectorised numpy forward pass over the sample axis. "Not before" windows become `max(…)` inside the pass. Deadlines are checked afterwards. The exact Bellman–Ford engine stays in charge of deterministic certificates.
- **Exactness on small instances.** With at most 8 uncertain items × 3 outcomes (6,561 scenarios), enumerate exactly. The reference policy in the benchmark uses this.

**What we may claim:** "the certificate proves feasibility for the stated constraints"; "the probability is a statistical estimate under the stated distributions, with a 95% interval". Never call a probability a guarantee.

## 3. Module V1 — risk-aware recovery (`cpath/stochastic.py`, `cpath/chance.py`)

- **Outputs.** P(on time) per milestone with an interval, P50 and P90 energization dates, and expected days late.
- **Objectives.** Two job objectives, both expressible in the intermediate representation (section 5):
  - minimise lever cost subject to P(on time) ≥ 1 − α;
  - minimise expected total loss = lever cost + delay cost per day × expected days late.
- **Search.**
  1. Pre-filter levers to those on any path that is critical in at least 5% of samples. Cap at 8 levers, so at most 256 subsets.
  2. Evaluate every subset on the shared common-random-number samples.
  3. Validate the winner on the independent sample set.
- **Two plan types, shown side by side:** "deterministically feasible" and "reliable at 90%". The gap between them is a key demo moment.

## 4. Module V2 — decision-aware information acquisition (`cpath/voi.py`)

- **Questions.** Each question `q` reveals one latent outcome, for example "Has the breaker section entered factory test?" It has a cost (contact effort, or the cost of an inspection), a response delay in days, and an owner role.
- **Value of the question.**
  - EVSI(q) = expected loss of the best decision now − expected loss after deciding with q's answer − cost(q).
  - Answer outcomes come from the shared samples, partitioned by q's latent.
  - **Timing matters.** If the answer arrives after the deadline of every lever it could change (from the lever's `valid_until_day`), then EVSI = 0. This is realistic, and it is the most common reason a question is worthless.
- **Output.** A ranked "ask" list in dollars, plus a **don't-chase list**: items whose answer cannot change the decision, however uncertain they are.
- **Job integration.** The CHASE_OVERDUE job becomes "contact only suppliers whose replies could change the plan". Report contacts made and contacts avoided.
- **Greedy is enough.** A myopic, one-question-at-a-time policy is the default. Re-run it after each answer arrives as an event.

## 5. Module V3 — typed job language (`cpath/ir.py`, replaces the job enum)

```python
from typing import Literal, Optional, Union
from pydantic import BaseModel, Field

class Deadline(BaseModel):          type: Literal["deadline"];          milestone: str; day: int
class Probability(BaseModel):       type: Literal["probability"];       milestone: str; minimum: float
class Budget(BaseModel):            type: Literal["budget"];            max_usd: float
class Buffer(BaseModel):            type: Literal["buffer"];            milestone: str; days: int
class DelayCost(BaseModel):         type: Literal["delay_cost"];        milestone: str; usd_per_day: float
class ResourceCapacity(BaseModel):  type: Literal["resource_capacity"]; resource: str; capacity: int; windows: list[tuple[int,int]] = []
class ApprovalRequired(BaseModel):  type: Literal["approval_required"]; action_kind: str
class Trigger(BaseModel):           type: Literal["trigger"];           condition: str  # e.g. "p_on_time(ENERGIZE-H2) < 0.8"
class ContactPolicy(BaseModel):     type: Literal["contact_policy"];    rule: Literal["voi_positive_only", "all_overdue", "none"]; overdue_days: Optional[int] = None
class Scope(BaseModel):             type: Literal["scope"];             packages: list[str] = []; halls: list[str] = []

Primitive = Union[Deadline, Probability, Budget, Buffer, DelayCost, ResourceCapacity,
                  ApprovalRequired, Trigger, ContactPolicy, Scope]

class JobProgram(BaseModel):
    job_id: str
    raw_text: str
    objective: Literal["min_cost", "min_expected_loss", "max_p_on_time", "diagnose_only", "rank_risks"]
    constraints: list[Primitive] = Field(default_factory=list)   # discriminated by "type"
```

- **Pipeline:** an LLM compiles the job to a `JobProgram` (JSON schema), then a type checker validates it, then the dispatcher builds the solver call from the primitives, then the verifier checks the result, then the runtime monitors the `Trigger`s.
- **Inside the dispatcher:**
  - Deterministic primitives go to the STN.
  - `ResourceCapacity` goes to the CP-SAT layer.
  - `Probability` and `DelayCost` go to V1.
  - `ContactPolicy` goes to V2.
- **Failure handling.** Anything the type checker rejects goes back to the compiler once, with the error. If it still fails, set `needs_human` with the error.
- **Track 01 generality claim:** composed jobs, not a lookup of fixed handlers. Test it on held-out jobs (section 6, C7).

## 6. Benchmarks — protocol, committed before any final run (`bench/PREREGISTRATION.md`)

**Public:**

| ID | Benchmark | Subset | Metric | Notes |
| --- | --- | --- | --- | --- |
| P1 | TCP (EMNLP 2025, MIT) | 100 (50 short / 50 long), seeded | exact completion date | also report solver-on-gold-structure (validates semantics) and extraction accuracy |
| P2 | SCHEDBench (1,132 instances) | single-mode RCPSP + multi-mode RCPSP + JSP, about 120 seeded | feasibility rate, optimality gap on feasible outputs | closest public test of construction-style scheduling; cite prior LLM+DSL results on it honestly |
| P3 | Natural Plan, calendar scheduling | 100 | official evaluator | **pilot-gated:** keep only if the strongest direct model scores below 95% on a 20-item pilot |

- **Cut:** GAIA2 and SentinelBench. Integration would take most of a day, they are off-domain, and Track 01 generality is better shown by C6 and C7.
- **Optional:** R-ConstraintBench (RCPSP in a data-center-migration setting), if its data is available.

**Custom: ConstructionIntervene-Bench (CIB).** Generated by `gen/generator.py` with fixed seeds. Ground truth comes from `gen/oracle.py`, which is independent and must not import `cpath/`.

| ID | Track | Generated | Baseline subset | Metric |
| --- | --- | --- | --- | --- |
| C1 | Temporal diagnosis | 200 | 60 | feasibility accuracy, Δ* exact, binding-chain F1 |
| C2 | Contradictory evidence | 200 | 60 | required, committed, forecast and actual dates assigned correctly; Δ* exact |
| C3 | Deterministic recovery | 200 | 60 | oracle-verified feasibility, cost gap to optimum, zero-impact detection F1 |
| C4 | Risk-aware recovery | 150 | 40 | P(on time) calibration against the exact enumeration (Brier score); cost at target reliability against the exact optimum |
| C5 | Information acquisition (dynamic) | 150 small, exactly solvable | 40 | **decision regret in $** against the exact expectimax reference policy; contacts made and contacts avoided |
| C6 | Dynamic execution | 100 streams | 15 | duplicates (0), stale approvals executed (0), final state correct |
| C7 | Composed unseen jobs | 60 | 60 | JobProgram exact or equivalent; end result correct |

- **C5 is the research centrepiece.** It runs as a partially observable simulation over days: the agent sees events, chooses investigate, act or wait, and an independent simulator reveals outcomes. Regret = the agent's realised expected loss − the reference policy's loss under the same information. Report a hindsight oracle separately, as a lower bound only. Disclose that CriticalPath approximates by sampling while the reference enumerates exactly.
- **Evaluation sizes.** CriticalPath runs on every generated item, which is cheap. LLM baselines run on stratified held-out subsets (the "Baseline subset" column above), which keeps API cost to tens of dollars.

**Systems:**

| System | Purpose |
| --- | --- |
| Frontier GPT, Claude and Gemini, high reasoning, used directly | strongest direct baselines (P1, P2, C1, C3, C4, C5 subsets; budget-gated) |
| Cheap model used directly (Haiku 5.5 / GPT-5.4 nano or mini / Flash-Lite) | matched-model baseline |
| **Cheap model + Python sandbox with OR-Tools and networkx** (an agent loop with tools, up to 15 steps) | **the baseline that matters most**: is our architecture better than "LLM plus a solver"? |
| CriticalPath v3 (deterministic) | isolates the value of V1 and V2 |
| CriticalPath v4 with two model families | the full system; shows the gain holds across model families |
| Reference policy / oracle | optimum or lower bound |

**Ablations (CIB):** remove each of these in turn: the solver, the authority rules, the stochastic layer, value of information, global search (use a greedy search instead), persistent memory, and approval invalidation.

**Statistics:**
- **Binary metrics:** paired comparisons with Wilson or McNemar intervals.
- **Dollar metrics:** paired bootstrap over **projects**, not over individual events.
- **Out-of-distribution test:** larger projects, unseen phrasings, and shifted correlations.

**Rules:**
- Keep every planned result in the report, including losses.
- No result appears on a slide before its run is committed.

**Cost estimate.** Cheap models, about $1–3 each for all their subsets. Frontier models with high reasoning, about $20–60 in total; reasoning tokens dominate, so cap the effort and the instance count.

## 7. The demo — six acts, every number computed (cache plus replay, works offline)

**Screen: one Decision Card per milestone.**

| Panel | Shows |
| --- | --- |
| Status | required vs P50/P90, P(on time) with its interval, Δ* |
| Why | the certificate chain with email quotes, and a verify button |
| Ask | value-of-information ranking in $; the don't-chase list greyed out, each with its reason ("answer arrives after the freight booking deadline") |
| Spend | deterministic plan vs 90%-reliable plan; counterfactual table with ZERO-IMPACT badges |
| Act | drafts per owner; approvals with plan hash; outbox |

**The six acts (4:30 video; the same flow live in Mumbai):**

1. **The $40k mistake.** The general model (cached answer) recommends expediting. CriticalPath shows it gains 0 days and certifies why.
2. **Diagnosis.** The certificate chain with quotes, and the verify button.
3. **Ask before you spend.** The UPS shipping date is ±10 days uncertain: don't chase, because slack absorbs it. One question to the switchgear vendor is worth $X. The draft goes out after approval.
4. **Answer arrives, then a risk-aware plan.** The deterministic plan is feasible but only P% likely. The 90% plan is shown with its cost.
5. **Adaptation.** The judge moves the risk target, removes a lever or changes the delay cost, and it recomputes in under 2 seconds. A new email invalidates the approval. Kill and restart: no duplicate delivery.
6. **Evidence.** Public benchmarks, CIB regret, the ablation chart, and cost per run.

**Generator requirement:** the demo project must satisfy the 6 v3 properties **plus**:
- (7) one high-variance item with value of information = 0, because slack absorbs it;
- (8) one low-variance item with value of information > 0, because its answer flips the lever choice before the lever expires;
- (9) the deterministically feasible plan has P(on time) below 70%, while the cheapest 90% plan differs from it.

The solver verifies all of these.

## 8. Five charts for the deck and report

1. Public benchmarks: CriticalPath against direct models and against the model+sandbox baseline.
2. Accuracy against complexity (number of documents, constraints and contradictions).
3. Cost against accuracy: a cheap model plus CriticalPath against frontier models.
4. Ablations on CIB (regret and accuracy).
5. Recovery cost against target reliability: the efficient frontier for the demo project.

## 9. Tiered plan and gates

| Tier | Contents | Done by | Gate |
| --- | --- | --- | --- |
| **T0** | All of v3: engine, certificates, counterfactuals, runtime, outbox, approval invalidation, demo replay; P1 TCP; C1, C3, C6; README; video v1 | **6 Dec, 23:00** — submit on Devpost | if 6 Dec is the real deadline, stop here |
| **T1** | V1 risk-aware recovery, V2 value of information, C4, C5, demo acts 3–4, the model+sandbox baseline | 7 Dec, 16:00 | if V2 isn't solid by 14:00, keep V1 and demo V2 on the scripted project only |
| **T2** | V3 typed job language, C7, C2, P2 SCHEDBench, ablations, preregistration committed, then full runs | 7 Dec, 23:00 | freeze the protocol before full runs |
| **T3** | Hosted judge mode, technical report (6 pages), P3 if it passes the pilot, a realism check by one construction person, OOD runs | 8 Dec, 14:00 | — |
| **Final** | Re-record the video from the final build; fresh-clone test with `REPLAY=1`; submit | 8 Dec, at least 6 h before the confirmed deadline | — |

**Hold back for Round 2 on purpose** (it weights improvement): Bayesian vendor reliability with partial pooling, the human evaluation with 5 practitioners, glasses or voice capture, R-ConstraintBench, and a larger C5. List them in the README as the Round 2 plan.

## 10. Workers (at most 7 concurrent; stage the rest)

| Stage | Worker | Tool | Owns |
| --- | --- | --- | --- |
| T0 | W-A … W-G | as in v3 | as in v3 |
| T1 | W-B2 | Claude Code | `stochastic.py`, `chance.py` (vectorised forward pass, common random numbers, intervals) |
| T1 | W-I | Claude Code | `voi.py` + C5 reference policy (exact expectimax), written by a **different** session than the agent's `voi.py`, or the oracle goes to Gemini |
| T1 | W-F2 | Codex | model+sandbox baseline agent (subprocess sandbox, step cap, same cache) |
| T2 | W-C2 | Gemini | `ir.py` compiler + type checker + dispatcher; C7 job set |
| T2 | W-H | Codex | SCHEDBench adapter (feasibility checker + optimality gap from reference solutions) |
| T2–T3 | Reviewer | a different vendor from each module's author | the math in V1, V2 and V3: "write failing tests, don't fix" |
| T3 | W-G2 | Claude or GPT | hosted judge mode; report figures |

**Rules carried over from v3:** frozen contract, worktrees, `make check` gate, 45-minute integration ticks, `STATUS.md`. V1, V2 and V3 schemas are added to `schemas.py` by H1 at one integration tick only.

## 11. Grading map

| Criterion | Evidence judges will see |
| --- | --- |
| Accuracy (40%) | Certified Δ* and chains; TCP and SCHEDBench against direct models and the model+sandbox baseline; CIB regret against the exact reference; calibration |
| Customer value (30%) | "$ not wasted" (zero-impact levers), "contacts avoided" (value of information), cost at 90% reliability; the CHASE job is Kaya's own example |
| Trustworthiness (20%) | Quotes, authority rules, three certificates with an independent checker, probabilities with intervals, approvals bound to the plan hash, explicit limits |
| Build quality (10%) | One command, offline replay, hosted judge mode, cost and latency per run, a test suite with a crash-at-every-step test |
