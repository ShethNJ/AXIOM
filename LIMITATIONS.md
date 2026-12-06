# Limitations

This file lists what this build does not do, and what its numbers do and do not mean. Each item points to where the limit
sits in the code, so it can be checked. Updated for master 9b5f6a7, after the independent scientific review
(`research/reviews/SCIENTIFIC_REVIEW.md`); the findings still open are listed at the end.

## Data

- **All data is synthetic.** Project Alpha (Hall 2 energization) is not a real project. Everything in it was
  written by the team: companies, people, emails, the submittal log, durations, distributions, lever offers,
  prices, question costs and reliabilities. See [DATA.md](DATA.md) and [PRIORS.md](PRIORS.md). Results on Alpha
  show the system behaves as designed on a designed case. They are not evidence of performance on real projects.
- **No document extraction on the demo path.** Facts and their quote spans are prepared in advance by
  `demo/build_project_alpha.py`. The code checks that every quote is an exact substring of its document: all 271
  SourceRefs pass `quote_ok` in `--verify`. It does not check that a fact was read correctly from arbitrary
  emails or PDFs.
- **The "days, not minutes" vendor email is scripted** (`cpath/demo.py: scene_email`) and labelled synthetic.

## Act 1 shows no model mistake on Alpha

- The recorded general-model answer (`demo/act1_cached.json`, method in `demo/act1_samples/METHOD.md`) recommends
  the same $13,000 plan that CriticalPath certifies. All 3 fresh Claude Opus 5.5 samples did so, and all 3 rejected
  the $40,000 UPS air freight. **We do not claim that models make the "$40k mistake".** On this small, fully stated
  instance, the model did not.
- What the act shows is what the answer lacks: a checkable certificate, the modelled P(on time) of that plan
  (0.32 modelled, 0.325 exact), and the cheapest plan that meets the owner's 90% target ($59,500, lower bound
  0.944).
- **Method deviations, disclosed in METHOD.md:**
  - The samples were run as Claude Code subagents, so a harness system prompt was present, plus one no-tools guard
    line. It was not a bare chat.
  - Only one vendor was sampled; there is no ChatGPT or Gemini sample.
- **The larger-instance test has now run, and the answer on that sample is also "no".** On 20 CIB C3 held-out items,
  GPT-6.2-Astra (xhigh, Codex CLI), Gemini 4 Neon (xhigh, Antigravity CLI) and Claude Opus 5.5 (Claude Code
  subagents) each scored 20/20, with zero-impact F1 = 1.000 and plan-verified 20/20 (`results/cli_runs/summary.json`
  and the `score` fields of `results/cli_runs/*/cib-c3/*.json`). C3 is at ceiling for every system, so it does not
  show that models make the zero-impact mistake, and it does not show that they never do on harder text (distractor
  emails, superseded dates, many more activities). That harder variant is not built.

## Scheduling model and scale

- **Deterministic core.** `diagnose` and `recover` cover:
  - nominal durations;
  - finish-to-start precedences with lags;
  - release dates;
  - milestone deadlines, in whole calendar days.

  They do not model calendars or working days, or start-to-start and finish-to-finish links. Alternative modes are
  refused, not approximated.
- **Certificates prove claims about the stated network, not about the world.** "7 days late" means that no schedule
  satisfies the stated constraints with less slip. If an input duration is wrong, the certificate is still valid
  and the conclusion is still wrong.
- **Size limits are hard: past them the answer is `needs_human`, never a heuristic.** No CP-SAT or MIP solver is
  available in this environment.
  - **More than 16 candidate levers**: `cpath/engine/optimize.py` (`MAX_ENUM_LEVERS = 16`) returns
    `unsupported_scale`. The chance-constrained search has the same exhaustive cap (`chance.MAX_LEVERS = 16`).
    That search keeps the finish tensor in memory only up to 12 levers (`TENSOR_MAX_LEVERS`), and judge mode
    (`chance.recompute`) needs the tensor, so it is limited to 12. Branch-and-bound reaches 20 levers, and only when
    every lever is monotone (`MAX_BNB_LEVERS`).
  - **More than 8 activities competing for a shared resource**: `cpath/engine/scheduler.py`
    (`max_contending = 8`) returns `unsupported_scale`, because it searches every priority order exhaustively. The
    resulting reliability is that of *this sequencing policy* (a partial-order schedule fixed on the P50 scenario),
    not of an adaptive policy.
  - **The risk sampler refuses some inputs with a reason** (`stochastic.unsupported`). Activities with
    alternative modes, shared resources or booking windows are refused, never silently ignored.
  - **The value-of-information engine enumerates joint scenarios exactly**, up to 4,096 scenarios
    (`voi.MAX_SCENARIOS`), and raises an error past that.
- **Lever effects are fixed day reductions** on one activity, or an earlier release date. The only interactions
  modelled are exclusions and prerequisites.

## Uncertainty

- **Probabilities are modelled, not forecast.** The following are industry-informed synthetic assumptions
  (PRIORS.md), not fitted to data:
  - duration distributions;
  - shared latent factors (switchgear vendor congestion, winter route);
  - question reliabilities;
  - the delay cost.

  P(on time) is a Monte Carlo estimate under those assumptions, reported with an interval and a one-sided lower
  bound. It is not a calibrated real-world probability.
- **Chance-constrained recovery uses sample average approximation.** A plan is searched on one sample set, then
  accepted only if a one-sided lower bound on fresh validation samples clears the target (Bonferroni over at most 3
  candidates). That is a statistical statement under the model, not a guarantee.
- **Questions are decided by a one-step rule with a two-step override, not by full sequential planning.** The
  engine (`cpath/engine/voi.py`) compares act, ask, reserve+ask, wait and reserve+wait over the joint belief. For up
  to 3 information sources it also looks two steps ahead, and the decision follows the two-step value when that is
  cheaper by more than a cent. Past 3 sources there is no lookahead. The earlier findings are fixed, and
  `tests/test_simulator.py` asserts it:
  - **F4 (fixed).** On the `greedy_trap` case, where two weak sources are worth more together, production now pays
    the expectimax $28,700, not $30,000.
  - **F5 (fixed).** The minimal reserve-and-wait case now costs the expectimax optimum of $6,100, not $14,000.
- **On C5 held-out the policy is not better than an independent greedy baseline.** Regret(`baseline-greedy-one-step`)
  − regret(v5) = +$135.4 [−$107.8, +$302.7] (`results/runs/_report/leaderboard.md`), so H2 is not supported
  against that comparator. v5's mean regret, $133.7, is driven by one item: `c5-heldout-0093` contributes 70% of
  the total, and the median is $0.
- **The ask/reserve dollar figures on Alpha are checked for internal consistency only.** `--verify` checks
  $48,620.09, $56,273.75 and $7,653.66 against each other. The match with the exact expectimax value is a STATUS
  log entry (22:05), not a test.
- **The demo's property 11 is only partly met.** The `verify` analyzer values each fact by decision impact (EVPI):
  on Alpha 5 facts can change today's decision and the ambiguous "03/04" (D-BUSWAY-02) is skipped with EVPI $0.
  But no *ambiguous-reading* fact flips the decision, and C8 (decision-aware verification under a budget, H4) is not
  run. See DEMO_SPEC.md.

## Benchmarks

- **Model rows exist, run through vendor CLIs, and they tie the engine.** `results/cli_runs/summary.json` (protocol
  in `results/cli_runs/PLAN.md`, amendments 1–5) scores GPT-6.2-Astra (xhigh, Codex CLI), Gemini 4 Neon (xhigh,
  Antigravity CLI) and Claude Opus 5.5 (Claude Code subagents) on held-out samples of P3 (n = 30), P1 (n = 30),
  CIB C1 (n = 20) and CIB C3 (n = 20). There is no detectable difference from the engine on P3, C1 or C3. On P3 the
  engine ties the models; that is not an accuracy win. The README Results section has the table and its caveats.
  - These are agent harnesses with vendor system prompts, not bare API calls. Model ids are as *requested*; the
    serving model was not observed. Costs are subscription quota, so there are no $ figures.
  - The API-key rows in `bench/models.yaml` (direct LLM, LLM + sandbox, LLM-compiled jobs, lightweight model +
    CriticalPath for H6) remain **pending**: placeholder ids, null or estimated prices (`id_verified: false`).
  - **SCHEDBench (P2) model rows at medium effort are pending** (Amendment 4): 9/80 (Claude Opus 5.5 via
    Antigravity), 5/80 (Gemini 4 Neon) and 6/80 plus 6 quota-stopped (GPT-6.2-Sol) records are committed, none is
    scored, and Codex is paused on its usage limit (Amendment 5).
- **CIB C1 and C3 cannot separate systems.** Every engine, oracle and model row is at or near 100%, and 20-item
  samples cannot detect less than about ±17 points. The engine rows read structured input; models read rendered
  text. The valid H1 evidence is C3 against `ablation-greedy-levers`: −19.5 pp [−25.0, −14.5], McNemar p = 1.17e-9.
- **H5 is untestable as designed.** On C6, `ablation-no-persistent-memory` equals v5 (99/100 each, p = 1), because
  the idempotency keys persist in the mailbox. C6 measures conformance with our own gold (which has a disclosed
  defect, Amendment 2). An ablation that removes the mechanism (no idempotency keys, or send-then-persist) is not
  built.
- **SCHEDBench JSPLib feasibility is trivial.** 40/40 feasible says nothing about quality; the quality metrics on
  the same items are joint feasible ∧ gap ≤ 5% = 7/40 (17.5%) and mean gap 27.9% [23.4, 32.4]. The checkers are
  ours, not the paper's verifier.
- **Multiplicity is not corrected.** The preregistration defines at least 20 confirmatory tests with no correction
  and no designated primary. Small effects (for example the −two-step regret difference, +$37.9 [+3.9, +82.0]) are
  suggestive only.
- **SCHEDBench RCPSP-SM text can be under-specified.** The released problem text can leave out precedence arcs:
  - One multi-successor sentence template in the SCHEDBench data generator names only the first successor.
  - 381 of 400 instances contain at least one such line, and 27 of 400 text-feasible schedules have a makespan
    below the best-known solution, which is impossible for the source instance on j30.
  - We therefore report text feasibility and a conservative "verified" feasibility: text-feasible *and* not
    flagged.
  - The original PSPLIB files could not be fetched (the download URL returned 404 on 6 Dec 2026), so the source
    instances were not checked directly. See BENCHMARKS.md.
- **DIVA was not run.** Its environments and scorer run on CPU. Its published DIVA and LLM-baseline numbers,
  however, need open-weight LLMs served with vLLM on GPUs, and no stored LLM outputs are shipped. None of that was
  available. A "DIVA-style" regret on our own worlds is specified in BENCHMARKS.md but not implemented, and it would
  not be DIVA's benchmark.
- **DynaSchedBench was not run.** Its official evaluator is in a package (`dsbx`) we could not install in this
  environment. Re-implementing their event simulator would not be their official metric code. BENCHMARKS.md lists
  the steps to do it properly.

## Language and models

- **The default job compiler is rule-based** (`cpath/ir/compile.py`). It covers the phrasings listed in its
  docstring. Any other wording returns `needs_human` with the reason, so it will refuse some reasonable
  paraphrases.
- **No LLM is called on the demo path.** No provider is wired in `cpath/llm.py`. Every `Envelope.usage` in the demo
  is empty, and the card says "no model calls in this run". The cost, latency, cache and replay plumbing is built,
  but no model has been run through it end to end in this build. (The benchmark model rows above went through vendor
  CLIs, `bench/cli_models.py`, not through `cpath/llm.py`.)
- **"Independent" means an independent implementation, not an independent model family.** The certificate checker,
  the primitive checkers and the `gen/` oracle are separate code. `check.py` enforces that the checker does not
  import the solver and that `gen/` does not import `cpath`. The development agents that wrote most of this code
  are from the same model family, so their errors may be correlated. Separate implementations reduce shared bugs;
  they are not a formal proof of correctness.

## Runtime

- **No real email is sent.** The outbox writes to a file mailbox (`MailboxTransport`). The approval, idempotency
  and restart guarantees are tested against that mock transport and simulated kills. They have not been tested
  against a real mail server or a power loss.
- **Approvals.** The MCP server has no approval tool: agents can only `request_approval`. A human approves through
  the CLI (`python -m cpath.cli approve <job_store> <plan_hash>`, typing the hash prefix), through the local web UI
  (one-time login token printed by `python -m cpath.cli serve` → HttpOnly session cookie + CSRF token + typed
  plan-hash prefix), or through the local API with `X-Human-Token`. These channels prove possession of a local
  secret, not *who* the person is: there are no user accounts and no role-based authorization. `--yes` on the CLI
  exists for tests and the scripted demo and is recorded as a simulated human. An API approval only records; sending
  happens on `POST /api/jobs/{id}/advance`, after re-validation against the current plan hash.
- **Local files.** Job stores live in `var/jobs/<id>/`. The SQLite store refuses a commit when another runner has
  moved the job on (optimistic concurrency); it has not been tested under real concurrent load.

## Open findings from the independent scientific review

`research/reviews/SCIENTIFIC_REVIEW.md` (21 findings). Ids are the review's. The documentation fixes for SCI-1, 2, 6,
7, 8, 9, 14, 15 and 21 are in this build; the items below are not fixed.

| Finding | What is wrong | Status |
| --- | --- | --- |
| SCI-3 TCP scorer | Our P1 extractor reads only ISO stamps and the prompt states no answer format, so a correct written date scores as wrong. | **Open.** Disclosed next to every P1 model row; headline unchanged; date-aware column shown as post hoc. Needs a pre-registered amendment (answer format in the prompt, or the date-aware extractor as primary) and a re-run. |
| SCI-4 Claude comparability | The Claude row was batched, had file access on a machine holding held-out answers, has self-reported tool use, no latency, and an effort label ("high") that was hard-coded rather than observed. | **Open.** Disclosed on the row. Fix: re-run through the Antigravity transport, one fresh session per item. |
| SCI-5 tags in sealed manifests | Answer-derived case-mix tags reach the item dict passed to systems, and are committed per item in the sealed held-out manifests. No current system reads them, so no score is contaminated. Seals give integrity, not secrecy: "held-out" means "not used for development", and the generator and seeds are public. | **Open** (strict xfail). |
| SCI-10 superseded runs | The report keeps the latest record per item and does not list superseded held-out runs; two C6 re-runs are not in Amendment 2. Results are identical across the duplicates. | **Open** (strict xfail). |
| SCI-11 run provenance | One held-out run has no `manifest.json`; three dev runs lack a commit; the dirty check ignores untracked files. | **Open** (strict xfail). |
| SCI-12 typed times | Hand-typed times in `results/cli_runs/PLAN.md` disagree with git; the commit *order* is correct (plan before calls, each amendment before the calls it governs). | **Open.** Use commit hashes as the timestamps. |
| SCI-13 multiplicity | ≥ 20 confirmatory tests, no correction, no primary comparison. | **Open** for the analysis; disclosed above and in README. |
| SCI-16 posteriors handed to the policy | C5 passes the production policy posterior marginals computed by the benchmark (`gen/simulator.py: public_view`), so C5 does not test CriticalPath's own belief updating, and the marginal view drops correlations the reference policy uses. | **Open**, disclosed here. |
| SCI-17 C4 by design | 85% of C4 held-out items are generated so that nominal plans fail, and v3 claims P = 1 by design, so v5 − v3 on C4 restates the design. Calibration rows use different item subsets. | **Open.** Presented as a sanity demonstration only. |
| SCI-18 held-out hygiene | P1–P3 parsers and held-out results first appear in the same commits (dev-only rule writing cannot be audited); 40 CIB held-out items have been sent to third-party CLIs and are no longer clean. | **Open.** |
| SCI-19 model identity | CLI rows record the requested model id and effort, not the served one; the medium-effort SCHEDBench rows are fragments. | **Open.** Rows labelled "requested id"; SCHEDBench rows reported as pending. |
| SCI-20 engine labelling | In `results/cli_runs/summary.json` the C1/C3/P3 engine rows are not labelled "structured input" / "template parser". | **Open** in the JSON (strict xfail); the docs label them. |
| SCI-2 / SCI-7 design | C1/C3 need harder text to separate systems; C6 needs an ablation that removes the dedup mechanism. | **Open** (design); docs scoped. |
| SCI-21 sourcing | The Wood Mackenzie lead-time figures have no source in the repo. | Removed from the deck ("[source needed]"); still quoted as a scale anchor in DATA.md and PRIORS.md without a URL. |
