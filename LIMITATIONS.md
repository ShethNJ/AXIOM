# Limitations

This file lists what this build does not do, and what its numbers do and do not mean. Each item points to where the limit
sits in the code, so it can be checked. Updated for master 06387bc.

## Data

- **All data is synthetic.** Project Alpha (Hall 2 energization) is not a real project. Everything in it was
  written by the team: companies, people, emails, the submittal log, durations, distributions, lever offers,
  prices, question costs and reliabilities. See [DATA.md](DATA.md) and [PRIORS.md](PRIORS.md). Results on Alpha
  show the system behaves as designed on a designed case. They are not evidence of performance on real projects.
- **No document extraction on the demo path.** Facts and their quote spans are prepared in advance by
  `demo/build_project_alpha.py`. The code checks that every quote is an exact substring of its document: all 254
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
- Whether models make the zero-impact mistake on larger or messier instances is an open empirical question (CIB C3
  with model baselines). Those runs are pending API keys.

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
- **Questions are decided with a one-step lookahead.** The engine compares act, ask and wait over the joint belief.
  It does not plan sequences of questions, and two open findings follow from that. Both are kept as strict xfails
  in `tests/test_simulator.py` and stay open until wE-voi fixes them:
  - **F4.** With complementary questions, two weak sources are worth more together than either alone, and one-step
    lookahead cannot see that. On the `greedy_trap` case, production pays $30,000 against $28,700 for the exact
    expectimax policy. A two-step rule would be needed.
  - **F5.** The wait option has no "reserve, then wait for a free scheduled update" choice. On the minimal case,
    production pays $14,000 against an expectimax optimum of $6,100.

  On Project Alpha the production decision does match the expectimax optimum ($48,620.09, STATUS 22:05).
- **The demo's property 11 is pending wF/wC.** Property 11 needs one ambiguous fact that flips the decision and at
  least 10 that do not. The only ambiguous fact in the data ("03/04" in D-BUSWAY-02) cannot flip the Hall 2
  decision, so decision-critical verification is not demonstrated yet. See DEMO_SPEC.md.

## Benchmarks

- **No model baselines have been run.** No model API keys were available, so every model row (direct LLM,
  LLM + sandbox, LLM-compiled jobs) is **pending keys**:
  - `bench/models.yaml` has placeholder ids and null prices for the non-Anthropic models;
  - the Claude prices there are cached estimates (`id_verified: false`).

  No comparison with models is claimed until a committed run exists.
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
  but no model has been run through it end to end in this build.
- **"Independent" means an independent implementation, not an independent model family.** The certificate checker,
  the primitive checkers and the `gen/` oracle are separate code. `check.py` enforces that the checker does not
  import the solver and that `gen/` does not import `cpath`. The development agents that wrote most of this code
  are from the same model family, so their errors may be correlated. Separate implementations reduce shared bugs;
  they are not a formal proof of correctness.

## Runtime

- **No real email is sent.** The outbox writes to a file mailbox (`MailboxTransport`). The approval, idempotency
  and restart guarantees are tested against that mock transport and simulated kills. They have not been tested
  against a real mail server or a power loss.
- **Approvals.** Agents cannot approve. Over MCP they can only `request_approval`, which records a request and returns the plan hash and the actions awaiting approval. A human approves with `python -m cpath.cli approve <job_store> <plan_hash>` (or the local web UI). The CLI and local UI do not authenticate the person; there is no sign-in or authorization layer.
- **Single process, local files.** There is no concurrency control for two processes running the same job.
