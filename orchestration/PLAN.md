# Amber CriticalPath — Master Build Plan (full scope)

Owner: H1 (orchestrator, Claude Opus 5.5, effort high). Written 2026-12-06 21:15 IST after the time limit was lifted.
Sources: the master build directive (binding where it corrects v5), KICKOFF_v5 (supersedes v4), KICKOFF_v3
(foundation), DEMO_SPEC.md, INTERFACES.md, the code at commit `b47c12d`.

This plan is the single source of truth for **what** each worker builds, **in what order**, **against which
acceptance tests**. `orchestration/status.json` tracks **state**. `STATUS.md` is the human log.

---

## 0. Principles that decide every trade-off

1. **master is always submittable.** It passes `python check.py` (imports, independence rules, pytest,
   demo-verify) at every merge. Features land behind the plug-in registries, so an unfinished module is
   absent, not broken. Release tags: `r0-tier0` (now), `r1-<date>` at each verified checkpoint.
2. **No number without a run.** Every number in the README, deck, report, UI or video is produced by code
   from committed inputs and is re-derived by a test or by `demo-verify`. Missing results say
   "pending" or "in progress". Model baselines without credentials are "pending: no credentials".
3. **Claims ledger (v5 §15) is binding.** "Certificate proves feasibility for the stated constraints",
   "modelled probability under stated synthetic distributions", "exact over the stated candidate set".
   Never: "guaranteed", "forecast", "globally optimal", "first", "novel".
4. **Independent = independent implementation.** All development is Claude Opus 5.5 (user decision), so
   the oracle, reference policy and reviewers are independent *implementations and sessions*, not a
   different vendor. Say so in RESEARCH.md / LIMITATIONS.md.
5. **Adapt the directive's layout to the repo; never duplicate.** Mapping in §2.
6. **Fail closed.** Unsupported constraint, unknown primitive, missing checker, engine error, low
   ESS, unverifiable claim → `needs_human` with the reason. Never a silent default.
7. **Simulation only.** No real email, payment, supplier contact, repo publication or deployment
   without the user's explicit authorization for that specific action.

---

## 1. Current state (audited 21:00 IST, commit d1f379c → b47c12d)

| Area | State | Evidence |
| --- | --- | --- |
| STN engine, Bellman–Ford, CPM floats, binding chain, certificate checker (independent of solver) | done, verified on demo | tests/test_engine.py; DEMO_SPEC numbers reproduced |
| Deterministic recovery: exhaustive lever subsets, zero-impact + synergy reasons | done | Δ*=7, $13,000 plan, CS-FAST synergy |
| Runtime: JSONL event log + fsync, atomic snapshot, idempotent outbox, mailbox refuses duplicates, plan-hash approvals, stale-approval invalidation, kill-at-every-step | done (file-based, not SQLite) | tests/test_runtime.py, demo `--scene days` |
| Job compiler (rules) + typecheck + per-primitive checkers + dispatch | done; composable modifiers added 21:02 (probability, delay cost, buffer, ask) | tests/test_ir.py, test_dispatch.py, test_compose.py |
| MCP server (registry-generated tools) | done | tests/test_mcp.py |
| Decision Card UI (static HTML), demo runner with `--verify` 75/75 | done | `python -m cpath.demo --verify` |
| Synthetic Project Alpha, DATA/PRIORS, deck (Marp) | done (deterministic only) | tests/test_demo_data.py |
| V1 risk, V2 ask/reserve, uncertainty data, oracle, public bench, harness, docs | **in progress** (wave 1 workers) | worktrees C:/dev/wt/* |
| V4 verification, evidence compiler, SQLite runtime, specialists, web judge mode, CIB C2/C4–C8, DIVA, DynaSchedBench, report | not started | — |

### Audit findings that become tasks (fix before anything is called "done")
- **F-1 (critical, G1):** `cpath/runtime/mcp_tools.py` exposes `approve_job` as an MCP tool. Any agent
  can approve its own consequential action. Directive: *no agent-accessible tool may grant approval*.
  Fix: remove from MCP; approvals only through the human channel (CLI prompt / web UI with a local
  human session token not exposed over MCP); MCP gets `request_approval` (creates a pending request) only.
- **F-2 (major, A1):** Δ\* must not be read off an arbitrary negative cycle returned by Bellman–Ford.
  Verify the engine computes Δ\*_m = max(0, EF_m − R_m) from the deadline-free network (proof in §4.A)
  and that the certificate cycle is the *tightest* one (weight exactly −Δ\*). Oracle cross-check (wH) runs now.
- **F-3 (major, A2):** disconnected negative cycles (contradictory constraints not reachable from Z)
  must be detected: Bellman–Ford with a virtual source connected to every node with weight 0.
- **F-4 (major, G2):** runtime is fsync'd JSONL, directive requires SQLite transactions + transactional
  outbox. Migrate behind the same `Store` interface; the kill-at-every-step suite must pass unchanged on both.
- **F-5 (minor):** `Precedence` has no max-lag field, `Lever` has no prerequisites / modes / side-effect
  flag, `Document` has no version / effective time / thread. Schema v2 (§3).

---

## 2. Directive layout → repository layout (no duplicates)

| Directive path | Repository path (owner) |
| --- | --- |
| cpath/stn.py, cpath/certs.py | cpath/engine/stn.py, cpath/engine/checker.py (+ cpath/engine/certs.py for certificate builders) — A |
| cpath/scheduler.py, optimize.py, counterfactual.py | cpath/engine/scheduler.py (POS / resources, new), cpath/engine/optimize.py (new; recover.py becomes a thin analyzer over it), cpath/engine/counterfactual.py (new) — B |
| cpath/extract.py, truth.py | cpath/evidence/extract.py, cpath/evidence/truth.py (new package) — C |
| cpath/stochastic.py, chance.py, belief.py | cpath/engine/stochastic.py, chance.py, belief.py — D |
| cpath/voi.py | cpath/engine/voi.py — E |
| cpath/verify_alloc.py, ir.py, jobs.py, specialists.py | cpath/engine/verify_alloc.py; cpath/ir/compile.py (+ cpath/ir/llm_compile.py); cpath/runtime/jobs.py; cpath/specialists/*.py — F |
| cpath/runtime.py, approvals.py, outbox.py, mcp_server.py, api.py, cli.py | cpath/runtime/{store,sqlite_store,jobs,approvals,outbox,monitor}.py; cpath/mcp_server.py; cpath/api.py; cpath/cli.py — G (mcp_server.py stays H1's file; G proposes diffs) |
| gen/oracle.py, simulator.py, expectimax.py | same — H |
| gen/generator.py, bench/construction/ | same — I |
| bench/public/ | same — J |
| bench/run.py, report.py, baseline.py, sandbox_agent.py, models.yaml, PREREGISTRATION.md | same — K |
| web/, docs/demo/ | web/ (static, no build step), docs/demo/ — L |

---

## 3. Contract v2 (H1 only, one integration tick, after wave-1 merges)

Backward compatible: every new field optional with a default; `SCHEMA_VERSION = 2`; `load_project`
migrates v1 files; a test loads the v1 demo file and the v2 file.

```python
class Document:            # + version: int = 1; effective_day: Optional[int]; thread_id: Optional[str]
                           # + supersedes: Optional[str] (doc_id); quoted_spans: list[tuple[int,int]] = []
                           # kind += "contract", "shipping_notice", "quote", "spec_sheet", "inspection_report"
class Fact:                # + subject: str = ""  (e.g. "SWGR.delivery"); attribute: str = ""
                           # + effective_day: Optional[int]; doc_version: int = 1
                           # + mandatory_verification: bool = False  (engineering / legal facts)
                           # + verification: list[VerificationRecord] = []
class VerificationRecord:  # level: Literal["code","model","human","stakeholder"]; verdict; by; day; cost_usd
class Precedence:          # + max_lag_days: Optional[int] = None   (t_after.s - t_before.f <= max_lag)
class Activity:            # + resources: dict[str, int] = {}; windows: list[int] = []  (booking-window starts)
                           # + modes: list[Mode] = []  (alternative execution modes; V1 refuses them)
class Lever:               # + prerequisites: list[str] = []; mode_of: Optional[str] = None
                           # + monotone: bool = True  (False => enumeration only, no pruning)
                           # + effects: list[tuple[str, int]] = []  (extra (target, days) pairs)
class Quote:               # id, vendor, package, price_usd, lead_time_days, valid_until_day,
                           # attributes: dict[str, float|str], fact_ids
class SpecRequirement:     # attribute, op Literal["==","<=",">=","in"], value, unit, mandatory: bool
class SpecCompliance(Primitive):   type="spec_compliance"; package; requirements: list[SpecRequirement]
class Window(Primitive):           type="window"; activity; earliest: Optional[int]; latest: Optional[int]
JobProgram.objective += "select_quote", "coordinate_windows", "monitor", "composite"
JobProgram            # + sub_jobs: list[JobProgram] = []   (conductor decomposition, max depth 1)
ProjectState          # + quotes: list[Quote] = []; belief_version: int = 0
Envelope              # + assumptions: list[str] = []; optimality_scope: str = ""; specialist_calls: list[dict] = []
```
Plan hash (G) = sha256(canonical JSON of: program, lever set, action parameters, prices on the decision
day, the fact ids + values + doc versions the plan depends on, belief_version). Any change ⇒ new hash ⇒
pending approvals invalid.

---

## 4. Workstreams (full detail)

Every workstream: owned files are exclusive; tests are named; acceptance is executable; hand-off uses the
BRIEF format. "→" marks the dependency on another workstream.

### A. Formal temporal reasoning (engine audit + hardening) — files: cpath/engine/stn.py, checker.py, certs.py, tests/test_engine.py, tests/test_stn_props.py

Mathematics (to be stated in the module docstring and in the report):
- Variables t_v for v ∈ {Z, a.s, a.f}. Constraint t_j − t_i ≤ w ⇔ edge i→j weight w. Duration d:
  a.f − a.s ≤ d and a.s − a.f ≤ −d. Release r: Z − a.s ≤ −r. Precedence with lag ℓ: b.s − a.f ≥ ℓ ⇔
  a.f − b.s ≤ −ℓ. Max lag u: b.s − a.f ≤ u. Deadline R on milestone m: m.f − Z ≤ R.
- Consistent ⇔ no negative cycle. Earliest times = −dist(v→Z) … implement as: ES_v = −d(v, Z) in the
  distance graph (equivalently longest path from Z on the "≥" graph). LS_v = d(Z, v).
- **Δ\* (F-2).** Let G₀ be the network without m's deadline edge, assumed consistent. Adding edge m.f→Z
  with weight R+d creates a negative cycle iff R + d + d₀(Z, m.f) < 0, where d₀ is the shortest distance in
  G₀; −d₀(Z, m.f) = EF_m. Hence **Δ\*_m = max(0, EF_m − R_m)**, and the certificate is the shortest Z→m.f
  path in G₀ closed by the deadline edge: weight exactly R − EF_m = −Δ\*. Bellman–Ford's returned cycle
  is only *a* witness of infeasibility; never report its weight as Δ\*.
- **Several milestones.** Per-milestone Δ\*_m as above (each relaxation alone). Joint minimum uniform
  relaxation d\* (all deadlines R_m + d): consistency is monotone in d, so binary search on integers in
  [0, Σ durations] with a consistency check; report both. With max lags, G₀ itself can be inconsistent:
  then there is no Δ\* (no deadline relaxation helps) — return the deadline-free negative cycle as an
  "inherent contradiction" certificate.
- **Disconnected cycles (F-3).** Bellman–Ford from a virtual source s with 0-weight edges to all nodes.
- **Unbounded dates.** Activities with no path to a deadline have LS = +∞ ("unconstrained"), shown as such.

Tasks
- A1 Audit + fix Δ\* and certificate tightness; add `minimum_relaxation(state, milestone|None)`.
- A2 Virtual-source global feasibility; multiple independent conflicts: after finding one negative cycle,
  report up to k=5 edge-disjoint cycles (remove one edge of the found cycle that is not a duration edge, repeat).
- A3 Max lags (schema v2) in network_constraints, ES/LS, and the checker.
- A4 Certificate kinds: `infeasible` (cycle), `feasible` (schedule + every constraint satisfied, checked
  edge by edge), `min_relaxation` (tight cycle + feasible schedule at R+Δ\*: the pair proves minimality),
  `zero_impact` (lever set L: finish with L = finish without L, with the binding chain that does not
  contain any target of L), `optimal_over_candidates` (B4). Each with an independent verifier in checker.py.
- A5 Source linking: every constraint carries the SourceRefs of its facts; the checker re-validates
  quote == document.text[start:end].
- A6 Tests: hand-computed cases (3-node, release + lag, max-lag contradiction, two disconnected cycles,
  two milestones); Hypothesis property tests on random DAGs (≤ 12 activities): ES ≤ LS on feasible,
  float ≥ 0 iff deadline met, Δ\* equals brute-force minimal integer relaxation, certificate verifies;
  cross-check with gen/oracle.py on 200 seeded networks (→H).
Acceptance: all DEMO_SPEC numbers unchanged; property tests 500 examples green; oracle agreement 200/200.

### B. Deterministic recovery & counterfactuals — files: cpath/engine/optimize.py, counterfactual.py, scheduler.py, cpath/analyzers/recover.py (thin), tests/test_optimize.py

- B1 `optimize.enumerate(state, milestones, constraints)`: every valid subset of candidate levers
  (respect `valid_until_day ≥ today`, `excludes`, `prerequisites` (subset closed under prerequisites),
  `mode_of` (≤ 1 lever per mode group), Budget). Evaluate each subset exactly with the STN
  (non-additive by construction). ≤ 16 levers: full enumeration (65,536 STN solves; vectorise the
  longest-path pass with numpy over subsets). > 16: CP-SAT if available else needs_human
  (`unsupported_scale`) — never a greedy answer presented as optimal.
- B2 Objectives: min cost s.t. all deadlines (with Buffer: R − buffer); lexicographic tie-break
  (cost, then latest finish slack, then fewest levers); multi-milestone: all deadlines jointly.
- B3 Counterfactuals: single-lever gains, leave-one-out gains within the chosen plan, pairwise
  interaction I(a,b) = gain(a∪b) − gain(a) − gain(b); flags: `zero_alone`, `complementary`
  (I > 0), `substitutes` (I < 0), `zero_impact` (gain 0 in every subset it can join).
- B4 Optimality certificate `optimal_over_candidates`: list of every cheaper subset with the reason it
  fails (deadline: its finish day; budget; exclusion). Independent verifier re-solves each listed subset
  with the checker's own longest-path code. Wording: "cheapest among the N subsets of these K levers".
- B5 scheduler.py: resource capacities → partial-order schedule. P50 scenario, CP-SAT (or exhaustive
  ordering for ≤ 8 contending activities) picks a resource-feasible order; the order becomes precedence
  arcs; report "reliability of this sequencing policy (lower bound on an adaptive policy)". Windows
  ("next booking window") as monotone snap. Alternative modes: needs_human (v5 §3).
- B6 Tests: non-additivity case (two parallel branches), prerequisite closure, exclusions, expired
  lever, budget infeasible → needs_human with the cheapest-infeasible explanation, POS example by hand.
Acceptance: $13,000 plan and the 2-day-buffer plan ($22,000 → day 93) reproduced; oracle agreement (→H).

### C. Evidence compiler & truth maintenance — files: cpath/evidence/{extract,truth,authority,dates}.py, tests/test_evidence.py, tests/fixtures/evidence/*

- C1 `extract(doc) -> list[Claim]`: rule extractors first (dates, durations, statuses, Incoterms,
  amounts, lead times, PO numbers) with exact spans; optional model extractor through `cpath/llm.py`
  (cached, REPLAY-able) for prose; every claim: doc_id, version, char offsets, exact quote, sender role,
  effective_day, subject/attribute, value, role (required | committed | forecast | actual), readings
  with probabilities, extractor id.
- C2 Dates: ISO, "Mar 12", "12/03" vs "03/12" (locale prior from sender domain + sender's other mails
  → readings with probabilities, never a silent pick), ISO weeks ("wk 32"), relative ("in two weeks",
  "next Friday" anchored on sent_day), ranges, "ex-works" vs "on site" (Incoterm shifts the activity).
- C3 Threads: strip quoted text (`>` lines, "On … wrote:") so a quoted old date is not a new claim;
  `supersedes` and corrections ("correction:", "please disregard") retire earlier claims from the same sender.
- C4 Authority (fact-level): table per (subject type, role): required dates ← owner schedule/contract;
  committed ← PO acknowledgment / contract; forecast ← vendor's latest message; actual ← shipping notice,
  receiving record, inspection report. Truth maintenance per (subject, attribute, role) keeps the latest
  *effective* authoritative claim (by effective_day then version, not arrival order); a forecast never
  overwrites a commitment — both are kept; the schedule uses the best current estimate (actual > forecast
  > committed); contractual exposure uses the commitment.
- C5 Conflicts: same (subject, attribute, role) with incompatible values from equally authoritative
  sources → `conflict` record → V4 decides whether resolving it is worth it; unresolvable + decision-
  critical → needs_human.
- C6 Semantic checks beyond substring: the value parsed from the quote must equal the claim value;
  the quote must mention the subject (alias table); the role keyword must be present ("confirm",
  "estimate", "shipped", "required by").
- C7 Separate evaluation: extraction precision/recall/F1 on CIB C2 gold (→I) and on fixtures,
  independent of solver accuracy.
Acceptance: fixtures for each phenomenon (out-of-order, correction, quoted thread, ambiguous date,
relative date, stale, conflict) pass; Project Alpha facts regenerate identically from its documents.

### D. Stochastic scheduling & chance constraints — files: cpath/engine/{stochastic,chance,belief}.py, cpath/analyzers/risk.py, cpath/checkers/risk_checks.py, cpath/ui/panels/risk.py, tests/test_risk.py, tests/test_belief.py

Wave 1 (running): sampler with CRN, exact enumeration path, P(on time)/E[days late]/P50/P90, exhaustive
chance-constrained search, fresh-sample one-sided Wilson LCB with Bonferroni, frontier, risk panel.
Wave 2:
- D1 Factor model per v5 §3: factors with 2–3 states; durations conditionally independent given factors;
  exact enumeration up to ~59k joint scenarios (factors × items) else Monte Carlo.
- D2 Finish tensor F[lever_set, sample] computed once per (constraint interpretation hash, resource
  order hash, lever-definition hash, timing hash); cache keyed by that tuple; any change invalidates.
- D3 Belief & reweighting (belief.py): posterior after an answer = weights w_s ∝ P(answer | latents_s);
  ESS = (Σw)²/Σw²; ESS < 500 ⇒ resample from the posterior (exact conditional sampling of the asked
  latent, then the rest). Weighted estimates are for **interactive exploration only**, labelled as such;
  **no Wilson interval on weighted samples**; any accepted reliability claim is re-validated on fresh
  *unweighted posterior* samples (n=10,000).
- D4 Acceptance rule (fixed in PREREGISTRATION): one-sided Wilson LCB at α=0.05 with Bonferroni over the
  k ≤ 3 validated candidates (z = 2.128); a candidate whose point estimate ≥ target but LCB < target is
  shown as "not accepted" (demo property 12).
- D5 Expected-loss objective: cost + E[delay loss], delay loss piecewise linear (rate, cap, LD steps).
- D6 Supported class enforcement: max-lag per-sample check on the ASAP schedule (violation = failure,
  conservative); resources via B5 POS; modes / non-monotone levers without proof ⇒ enumeration only or
  needs_human. Branch-and-bound only for levers flagged monotone, with the proof in the docstring:
  on shared samples each sample's finish is non-increasing in the lever set (levers only shorten, advance
  or add capacity; max-lag violations can be *created* by shortening a predecessor, so B&B is disabled
  whenever max lags exist).
- D7 Fixed policy vs adaptive: label results "reliability of the fixed lever set chosen today"; V2 is the
  adaptive layer.
- D8 Judge-mode API: `recompute(state, target, levers_on, delay_cost)` < 2 s using the cached tensor.
Acceptance: MC within 3 SE of exact on 50 small cases; LCB coverage simulation (1,000 reps) ≥ 95%;
CRN variance reduction demonstrated; ESS fallback triggers in a test; demo properties 9 and 12 verify.

### E. Decision-aware information acquisition — files: cpath/engine/voi.py, cpath/analyzers/ask.py, cpath/ui/panels/ask.py, tests/test_voi.py, tests/test_voi_policies.py

Wave 1 (running): one-step Q_act/Q_ask(A₀,R)/Q_wait, imperfect answers, time-varying prices, expiry,
reservations, don't-chase codes, v5 worked example exact, Ask/Reserve panels.
Wave 2:
- E1 Use D's belief (weights over the shared tensor) instead of the one-latent-at-a-time approximation;
  keep the exact enumeration path for small problems and assert both agree there.
- E2 Two-step lookahead (pairs of questions; complementary questions) for ≤ 3 questions.
- E3 Finite horizon H, terminal loss, scheduled update events only; Q_wait uses the event calendar;
  committed expenditures are sunk (not re-counted); remaining budget enforced across steps; approval
  requirement adds approval latency (configurable, default 1 day) to every act.
- E4 Policies for C5 (v5 §5 table): chase-all, most-uncertain-first, critical-path-first, greedy net-VOI,
  two-step; same simulator interface as gen/simulator.py (→H).
- E5 CHASE integration in the runtime (→G): `ContactPolicy(all_overdue)` is obeyed; the report adds
  per-contact "could change the plan: yes/no (net value $x)", and recommends voi_positive_only with
  the contacts it would have avoided. Never overrides.
Acceptance: worked example exact; agrees with gen/expectimax on small random single-question instances
WITHOUT free scheduled updates (with free updates, reserve-and-wait can beat one-step: wH found a $400 case in
1/100) and reports the regret elsewhere (incl. the greedy trap, gap $1,300); demo properties 7, 8, 10.

### F. Decision-critical verification, job language, specialists — files: cpath/engine/verify_alloc.py, cpath/ir/{compile,llm_compile,evaluate}.py, cpath/specialists/{procurement,compliance,logistics,monitor}.py, cpath/checkers/{spec_checks,window_checks}.py, tests/test_verify_alloc.py, tests/test_ir_compose.py, tests/test_specialists.py

- F1 verify_alloc: for each fact f with readings r (probabilities p_r): decision a\*(r) = the plan chosen if r
  were true; **value of resolving f** = EVPI_f = Σ_r p_r [Loss_r(a\*(primary)) − Loss_r(a\*(r))] in $
  (economically consistent: same loss as V1/V2, not "did the lever set change"). For a verification method
  m with accuracy matrix, cost c_m, delay τ_m: net_m = EVSI_m − c_m − (delay cost of τ_m if it postpones a
  decision). Ladder: code (free: substring, parse consistency, locale consistency) → model re-read
  (cheap; a different model id when available; *agreement of two models is evidence, not proof*) →
  human / stakeholder (a V2 question). Spend the verification budget greedily by net value per $, then
  check the next step's value again (adaptive).
- F2 Mandatory floor: facts with `mandatory_verification` (submittal approval status, spec compliance,
  contract dates, safety) need ≥ code check + human confirmation before any consequential action that
  depends on them, regardless of EVPI.
- F3 Verify panel data: "k facts can change today's decision: status; n ambiguous facts cannot: skipped
  (list with EVPI = $0 or below threshold)". Demo property 11.
- F4 Job language: add SpecCompliance, Window, objectives select_quote / coordinate_windows / monitor /
  composite; composite jobs compile to sub-jobs (conductor pattern); typed Trigger evaluator
  (`ir/evaluate.py`: allowlisted metric × op × threshold; no eval); compiler failure → one retry with the
  error → needs_human. Optional LLM compiler (`llm_compile.py`) via cpath/llm.py with JSON-schema output,
  validated by pydantic + typecheck; two compilers (rules + model, or two models) must produce
  canonical-equal programs, else one clarifying question or needs_human.
- F5 Specialists (synthetic, disclosed): procurement (quotes: price, lead time, validity), compliance
  (spec sheets vs SpecRequirement), logistics (delivery/install windows, crane bookings), monitor
  (Trigger evaluation over runtime state). Each is a registered analyzer + MCP tool with a call log entry
  (specialist, input hash, output hash, latency, model=none or model id) in Envelope.specialist_calls.
- F6 Supported jobs (C7 + demo): protect a milestone under budget+risk; chase overdue submittals;
  coordinate delivery and installation windows; select a technically compliant quotation (cheapest
  compliant with lead time that keeps the milestone; non-compliant quotes listed with the failed
  requirement and its source); monitor an approved plan (Trigger → re-plan → approval invalidated);
  an unseen combination (e.g. "pick a compliant switchgear quote that keeps Hall 2 on time with 90%
  confidence under $X and chase the vendor if the submittal slips").
Acceptance: 60 composed C7 jobs + Kaya's 3 verbatim + 3 paraphrases each: program equivalence and
per-primitive verdicts; every primitive type has a checker (test enumerates the Primitive union).

### G. Persistent runtime, approvals, MCP, API, CLI — files: cpath/runtime/** (sqlite_store.py, monitor.py new), cpath/api.py, cpath/cli.py, tests/test_runtime*.py; diffs to cpath/mcp_server.py via H1

- G1 (critical F-1) Remove `approve_job` from MCP. Approval channels: `python -m cpath.cli approve
  <job> <plan_hash>` (interactive confirmation, prints the plan diff), and the web UI (local session
  token in a file readable only by the user, never sent over MCP). MCP: `request_approval` only.
- G2 SQLite store (WAL, `BEGIN IMMEDIATE` transactions): tables jobs, events (unique seq, unique
  external_id for duplicate detection), documents, claims, constraints, beliefs, plans, actions,
  approvals, outbox (intent → dispatched → acknowledged), tool_failures, retries. Same Store API; the
  existing JSONL store stays as an export/audit format.
- G3 Transactional outbox: the intent row is written in the same transaction as the plan/action that
  caused it; the dispatcher sends with the provider-side idempotency key; the mailbox (simulated
  provider) refuses duplicates by key; crash between provider acceptance and local ack ⇒ on restart the
  dispatcher re-sends, the provider answers "duplicate", the row is marked acknowledged. **Wording:**
  "exactly-once effect in the simulated mailbox via idempotency keys; real email providers differ".
- G4 Approval revalidation immediately before dispatch: recompute plan hash from current state; mismatch
  ⇒ action invalidated (status `obsolete`, reason), never sent; already-sent actions stay recorded and
  are reconciled (a follow-up action is proposed, nothing is "unsent").
- G5 Events: duplicate (same external_id) ignored with a log line; out-of-order (effective_day earlier
  than already-processed events) ⇒ re-plan from the event's effective day; tool failure ⇒ retry with
  exponential backoff (bounded), then needs_human; all logged.
- G6 Monitor loop: day_advanced events evaluate Triggers (F4) and scheduled update events (E3).
- G7 MCP tools (directive list): run_job, ingest_document, diagnose, plan_recovery, rank_questions,
  verify_constraints, verify_certificate, counterfactuals, list_actions, get_job_status, replay,
  request_approval. All return Envelope; generated from registries where possible.
- G8 api.py (FastAPI, local only, 127.0.0.1): read endpoints for the web UI + judge-mode recompute;
  approval endpoint requires the local human token. cli.py: run, status, approve, replay, ingest.
- G9 Tests: kill at every step × {JSONL, SQLite}; crash between provider accept and local ack; duplicate
  event; out-of-order event; tool failure + retry; stale approval; approval race (two approvals for
  different hashes); MCP has no approval-granting tool (test enumerates tools).
Acceptance: all of G9 green; demo `--scene days` unchanged in output; `replay` reproduces the action log.

### H. Independent oracle & simulator — files: gen/{oracle,expectimax,simulator}.py, tests/test_oracle.py, tests/test_simulator.py

Wave 1 (running): oracle (Δ\*, floats, cheapest subset, brute force), expectimax reference, cross-checks.
Wave 2:
- H1 simulator.py: worlds = sampled latent states (+ misspecified-prior and shifted-correlation variants);
  events revealed only when due; questions answer with their reliability matrix after their delay;
  offers expire; prices change by schedule; reservations hold; realised schedule computed by the
  oracle's own longest-path code; loss = lever spend + question spend + reservation spend + delay loss.
  Policy interface: `policy(observation) -> action`; observation never contains hidden state.
- H2 Expectimax over the same observation/action/timing model for small instances (≤ 3 questions,
  ≤ 4 levers, ≤ 3 outcomes per latent, horizon ≤ 6 decision epochs); hindsight oracle separately.
- H3 Exact P(on time) by enumeration for C4 MAE (no sampling).
Acceptance: hand cases (v5 example, reservation case, imperfect-answer case) exact; simulator
reproducible by seed; no import of cpath (check.py).

### I. ConstructionIntervene-Bench — files: gen/generator.py, gen/configs/{dev,heldout}.yaml, bench/construction/**, data/cib/** (instances), data/cib_answers/** (hidden), DATA.md, PRIORS.md (shared with C-data: I owns the CIB sections)

Tracks and sizes (scaled down only by a preregistered rule if compute requires):
C1 temporal diagnosis 200 · C2 contradictory evidence 200 · C3 deterministic recovery 200 · C4 risk-aware
150 · C5 information acquisition 150 (exactly solvable) · C6 execution resilience 100 streams · C7 composed
unseen jobs 60 + Kaya's 3 official jobs verbatim + paraphrases · C8 decision-critical verification 150.
Required case mix (each tagged so results can be sliced): act-now optimal, wait optimal, ask optimal,
reserve+ask optimal, no intervention needed, no feasible recovery, greedy info acquisition suboptimal,
misspecified prior, unresolvable uncertainty, jointly-useful low-impact levers, expensive zero-effect lever,
user instruction conflicts with the efficient policy. Rules: dev vs held-out generator configs differ in
structure (size, depth, factor structure, document styles); held-out seeds sealed in the preregistration
commit; answers stored outside agent-visible directories and never passed to any agent or tool; documents
rendered from varied templates + perturbations (typos, quoted threads, locale dates) so text agents are
tested, plus the structured JSON for "structured-input" runs (labelled).
Acceptance: generator deterministic by seed; oracle answers for every instance; leakage test (agent
input directory contains no answer field); case-mix counts reported.

### J. Public benchmarks — files: bench/public/**, BENCHMARKS.md, tests/test_public_bench.py, results/public/**

Wave 1 (running): TCP, Natural Plan calendar, SCHEDBench (verify + adapters + deterministic runs).
Wave 2: DIVA (official environments if runnable; else a clearly labelled "DIVA-style adaptation"
documented as such — never presented as the published baseline); DynaSchedBench if public and the
adapter is < 1 day; for every benchmark: official metric code unchanged, provenance/licence, item ids,
dataset revision hash, sample selection by seed (preregistered), failures retained.
What each shows (binding wording): P1–P3 validate the deterministic engine and the compile step;
uncertainty claims rest only on CIB C4/C5/C8.

### K. Evaluation infrastructure & science — files: bench/{run,report,baseline,sandbox_agent,providers}.py, bench/models.yaml, bench/PREREGISTRATION.md, results/runs/**, results/figures/**

Wave 1 (running): harness, providers (pending without keys), preregistration v1, report, CIB C1/C3 small.
Wave 2:
- K1 Systems: direct frontier (3 vendors, high reasoning), direct lightweight, model + sandbox (Python,
  OR-Tools, networkx; ≤ 15 tool steps; network-disabled container without host credentials or answers;
  if no container runtime exists the sandbox refuses and the row is "pending: no isolation"),
  CriticalPath v3 (deterministic), CriticalPath v5 × 2 model families, DIVA/adapted, reference policy.
- K2 Identical inputs across systems (same documents, objective, action space, tools where relevant).
- K3 Statistics per v5 §8 + directive: Wilson (unweighted binary), McNemar / paired bootstrap, clustered
  bootstrap (source instance / project), regret intervals over worlds, Brier + reliability diagrams,
  MAE vs exact, cost/latency distributions; detectable effects stated (95% Wilson half-width at p=0.5:
  n=40 ±0.155, n=60 ±0.127, n=150 ±0.080, n=200 ±0.069).
- K4 Budgets fixed before final runs: tokens per item, tool steps, timeouts, retries (1 on transport
  error only), $ cap per model; abort rule when the cap is hit (rows marked "budget exhausted").
- K5 Ablations (C-tracks): −solver, −authority, −stochastic, −VOI (chase-all), −reservations, −selective
  verification (uniform), −global optimisation (greedy), −persistent memory, −approval invalidation;
  priority H2/H3/H4.
- K6 Charts (v5 §10, six) generated only from results/runs; each chart file embeds the run ids.
Acceptance: dry run records every reproducibility field; offline replay of cached runs reproduces tables
byte-for-byte; no credential appears in any file (test greps results/ and logs).

### L. Product demo, web judge mode, presentation — files: web/**, docs/demo/**, deck/**, VIDEO_SCRIPT.md, README.md (with H1)

- L1 web/: static HTML+JS (no build), served by api.py; panels STATUS, WHY, ASK, RESERVE, SPEND, VERIFY,
  ACT, RESEARCH; every number fetched from the API; a "recorded" badge on anything replayed.
- L2 Judge mode: deadline slider, reliability target 50–99%, lever toggles, price edits, delay-cost
  slider, "inject evidence" (pick from prepared synthetic emails, incl. the 03/04 one), ambiguity reading
  switch, "kill & restart" button (runs the crash scene in a subprocess). CI test walks a control grid.
- L3 Offline replay: `REPLAY=1`, no network; recorded act-1 model answer shown with model id and date.
- L4 Video (≤ 5:00) and a longer judge walkthrough; deck 8–10 slides; report figures.
Acceptance: control-grid test green; demo-verify covers every displayed number of every panel.

### M. Research writing — files: RESEARCH.md, report/report.md (+ PDF), LIMITATIONS.md
Literature with verified citations (in progress, wL-docs); report structure per directive §13; every
number cites a run id; sections separate established algorithms / our engineering / proposed
contribution / supported findings / unverified hypotheses / limitations.

### R. Independent reviews (fresh sessions that did not write the code; write failing tests first)
- R-math: A, B, D, E, H (directive §9 list) → tests/review/test_review_math.py (xfail with finding id until fixed) + review/REVIEW_MATH.md.
- R-runtime: G (transactions, crash windows, duplicates, races, logs).
- R-science: I, J, K (leakage, fairness, hidden answers, statistics, cost accounting, claims).
- R-product: end-to-end with unseen jobs, MCP usability, fresh clone, offline.
Findings: critical / major / minor; every critical is fixed or listed as a blocker in STATUS.md.

---

## 5. Dependency graph and critical path

```
Contract v1 ─┬─ A(audit) ──┬─ B(optimize, POS) ─┬─ D2(tensor, B&B) ─┬─ E1(belief VOI) ─┬─ F1(V4) ─┐
             │             │                    │                   │                 │          │
             ├─ DATA2 ─────┴────────────────────┴─ demo props 7–12 ─┴─────────────────┴──────────┼─ L(web, judge) ─ video/deck
             ├─ D(wave1) ─┐                                                                       │
             ├─ E(wave1) ─┼─ Contract v2 (H1) ─┬─ C(evidence) ─ C2/C8 gen (I) ─┐                 │
             ├─ H(oracle) ┘                    ├─ F4/F5 (jobs, specialists) ─ C7 ─┤                 │
             ├─ G(SQLite, MCP fix) ────────────┴─ G6 monitor ───────────────────┼─ C6 ───────────┤
             ├─ K(harness) ─ PREREG v1 ─ I(CIB C1–C8) ─ H1 simulator ─ C5 ─────┴─ full runs ─ report
             └─ J(public) ─────────────────────────────────────────────────────────┘
```
Critical path: Contract v2 → C (evidence) → I (C2/C8 generation) → F1 (V4) → C8 runs → chart 6 → report.
Second: D2 → E1 → C5 runs (H2/H3 evidence). Start both immediately after wave 1.

---

## 6. Waves (dependency-driven; ≤ 7 concurrent writers)

| Wave | Workers (worktree) | Starts when | Integration checkpoint (H1) |
| --- | --- | --- | --- |
| 1 (running) | D risk, E voi, DATA2, H oracle, J public, K harness, docs | now | merge order DATA2 → D → E → H → K → J → docs; check GREEN after each; tag r1 |
| 2a | A audit (+F-2/F-3), G runtime (F-1 first), C evidence | first 3 wave-1 slots free | contract v2 tick (H1) before C/F start |
| 2b | D2 (tensor, belief, B&B), E2 (belief VOI, two-step, policies), H2 (simulator) | D, E, H hand off | demo properties 7–12 in demo-verify |
| 2c | F (V4 + job language + specialists), I (CIB C1–C8), J2 (DIVA, DynaSchedBench), K2 (systems, ablations) | v2 contract | PREREGISTRATION v2 committed (hash recorded) |
| 3 | R-math, R-runtime, R-science, R-product (read-mostly) + fixers | each module's first green hand-off | all criticals fixed or blockers |
| 4 | L (web judge mode), M (report), full benchmark runs (when keys exist) | v2 features green | fresh-clone test, REPLAY=1, tag release |

Reassignment rule: a finished worker gets the highest-priority unblocked task in §7 whose files it does
not conflict with; reviewers never review their own code.

## 7. Priority queue (next tasks, in order)
1. G1 remove agent-accessible approval (critical F-1).  2. A1–A2 Δ\* / disconnected cycles (F-2, F-3).
3. Merge wave 1 + demo properties 7–10.  4. Contract v2.  5. D2/D3/D4 + property 9, 12.  6. E1/E3.
7. C1–C6 evidence.  8. F1–F3 V4 + property 11.  9. G2–G9 SQLite/outbox/monitor/MCP tools.  10. H1–H3.
11. I all tracks + PREREGISTRATION v2.  12. F4–F6 + C7.  13. K1–K6.  14. J2.  15. L1–L4.  16. Reviews.  17. M.

## 8. Demo (8 acts; short video ≤ 5:00 uses acts 1, 2, 3/4, 5, 7, 8; judge mode has all)

| Act | Moment | Computed by | Verified property |
| --- | --- | --- | --- |
| 1 Same answer, no proof, no odds | RECORDED 2026-12-06: 3/3 fresh Claude Opus 5.5 samples recommend the certified $13,000 plan and reject the $40k UPS air freight (demo/act1_samples/). Do NOT claim a model mistake. Story: the model's plan is right on the stated numbers, but it gives no certificate and no odds; CriticalPath proves it, shows the $40k option is certified zero-impact, and shows the plan is only ~1 in 3 to land on time under the stated uncertainty | recover + zero_impact cert + risk | agreement computed in the Spend panel and tested (tests/test_ui.py); whether models make the zero-impact mistake at scale = CIB C3 with model baselines (pending keys) |
| 2 Diagnosis | binding chain with quotes; Δ\*=7; judge clicks verify | diagnose + checker | certificate verifies; quotes exact |
| 3 Ask before spending | UPS ±large but float +30 → don't chase (no_flip); switchgear question net +$X | voi | props 7, 8 |
| 4 Preserve the option | freight slot expires before the answer; act / accept risk / ask / reserve+ask table; picks minimum | voi with reservations | prop 10 |
| 5 Risk-aware recovery | deterministic plan 32% vs cheapest LCB ≥ 90% plan ($59,500); frontier; judge moves target to 91% → the $66,000 plan is shown "not accepted" (LCB < target) — no data change | risk (belief update, recompute) | props 9, 12 (12 via judge mode) |
| 6 Decision-critical verification | "03/04" email: decision-critical → verified; 41 others skipped | verify_alloc | prop 11 |
| 7 Autonomous execution | plan changes → approval invalidated → new approval → kill → restart → no duplicate | runtime | days scene + crash sweep |
| 8 Evidence | public benchmarks, CIB regret, ablations, cost/latency — committed runs only | report | every number has a run id |

## 9. Deliverables checklist (owner → acceptance)
README (H1+L) · ARCHITECTURE, CONTRACT, LIMITATIONS, RESEARCH (docs) · INTERFACES (H1) · DATA, PRIORS (C-data, I) ·
bench/PREREGISTRATION (K) · raw run records + tables + charts (K) · oracle (H) · tests (all) · MCP config +
client example (docs) · web judge mode + offline replay (L) · VIDEO_SCRIPT (docs/L) · deck 8–10 slides (L) ·
report 4–6 pages (M) · STATUS + status.json (H1) · tasks.py/Makefile: setup, check, demo, demo-verify, mcp,
bench-smoke, report (docs).

## 10. Needs the user (escalations; nothing else is asked)
1. Real act-1 model answer (paste demo/act1_prompt.md into a fresh chat; send answer, model, date).
2. API keys for benchmark baselines (env vars; never printed) and a $ cap; until then "pending".
3. A public GitHub repo URL + explicit go-ahead to push.
4. Team names, affiliations, division. 5. Recording the video. 6. A construction practitioner quote (optional).
7. Whether a hosted judge mode is wanted (deployment needs explicit authorization).

## 11. Risk register
| Risk | Mitigation |
| --- | --- |
| A wave-2 change breaks the demo | registries + demo-verify gate on every merge; tags to roll back |
| Contract v2 ripple | optional fields only; migration test; one tick |
| Benchmarks unavailable / licence | record honestly, do not substitute after seeing results |
| No credentials | full harness + pending rows; deterministic systems still measured |
| Home advantage on CIB | independent oracle, held-out configs, same inputs for baselines, public generator |
| Synthetic priors | labelled everywhere; misspecified-prior worlds in C5 |
| Same-family development | independent sessions + failing-test reviews; stated limitation |
| Windows / OneDrive file locks | repo and worktrees under C:/dev; pytest basetemp in repo |
