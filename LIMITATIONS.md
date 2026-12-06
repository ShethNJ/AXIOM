# Limitations

What this build does not do, and what its numbers do and do not mean. Each item says where the limit sits in the
code. Items about modules still in progress (risk, ask, benchmarks) describe their design in
[KICKOFF_v5](KICKOFF_v5_Amber_CriticalPath.md) and [INTERFACES.md](INTERFACES.md). They do not report results.

## Data

- **All data is synthetic.** Project Alpha (Hall 2 energization) and its companies, people, emails, submittal log,
  durations, lever offers and prices were written by the team. They are not from a real project. See
  [DATA.md](DATA.md) and [PRIORS.md](PRIORS.md). Results on Project Alpha show the system behaves as designed on a
  designed case. They are not evidence of performance on real projects.
- **No document extraction in this build.** Facts and their quote spans are prepared in advance
  (`demo/build_project_alpha.py`). The code checks that every quote is an exact substring of its document. It does
  not check that the fact was read correctly from arbitrary emails or PDFs.
- **The "days, not minutes" vendor email is scripted** (`cpath/demo.py: scene_email`) and labelled synthetic.

## Scheduling model

- **Deterministic engine.** `diagnose` and `recover` use one nominal duration per activity, finish-to-start
  precedences with lags, release dates and milestone deadlines, all in whole calendar days. They do not model
  resource limits, calendars or working days, start-to-start or finish-to-finish links, or alternative modes.
- **Certificates prove claims about the stated network, not about the world.** "7 days late" means that no schedule
  satisfies the stated constraints with fewer than 7 days of slip. If an input duration is wrong, the certificate is
  still valid and the conclusion still wrong.
- **Lever effects are modelled as fixed day reductions** on one activity (`shorten`) or an earlier release date
  (`advance_release`). Interactions beyond mutual exclusion (`excludes`) are not modelled.
- **Exact lever search is capped.** `recover` enumerates every compatible subset of at most 16 available levers
  (`MAX_ENUM_LEVERS`). Past that it only considers the first 16, so "cheapest" holds only within that set.

## Uncertainty (modules in progress)

- **Probabilities are modelled, not forecast.** Duration distributions, shared latent factors and question
  reliabilities are industry-informed synthetic assumptions (PRIORS.md), not fitted to data. Any P(on time) is a
  Monte Carlo estimate under those assumptions, reported with an interval. It is not a calibrated real-world
  probability.
- **Value of information uses an approximation that resolves one latent at a time.** The `ask` design scores each
  question by revealing one activity's duration outcome (`Question.latent`) and looking one step ahead (act / ask /
  wait). It does not optimise sequences or combinations of questions jointly. Complementary questions, whose joint
  value exceeds the sum of their parts, can therefore be undervalued. Greedy value of information is not optimal in
  general.
- **Chance-constrained recovery uses sample average approximation.** A plan is accepted on a one-sided lower bound
  from fresh validation samples. That is a statistical statement under the model, not a guarantee.

## Language and models

- **The job compiler is rule-based** (`cpath/ir/compile.py`). It covers the listed phrasings: chase overdue
  submittals (with a lateness condition such as "more than a week late"); order a package by a date within a
  budget; recover a milestone (cheapest way to finish on time, optionally within a budget); and diagnose what is
  late or why. Other wordings return `needs_human` with the reason. It will refuse some reasonable paraphrases.
- **No LLM is called on the demo path.** `cpath/llm.py` has no provider wired. Every `Envelope.usage` in the demo is
  empty, and the card says "no model calls in this run". The model-related parts of the README checklist (cost,
  latency, cache, replay) are built, but no model has been exercised end to end in this build.
- **No model baselines have been run.** Comparisons against direct LLM answers and against a model-plus-sandbox
  baseline need API keys, and none were used. No benchmark result is claimed until a committed run exists.
- **The act-1 "general model" answer is pending.** `demo/act1_cached.json` holds a placeholder (`status: PENDING`).
  It must be filled with a real, unedited reply. It is never written by us.
- **"Independent" means an independent implementation, not an independent model family.** The certificate checker
  and primitive checkers are separate code that does not import the solver, enforced by `check.py`. The
  development agents that wrote much of the solver and the checkers come from the same model family, so their
  errors may be correlated. The benchmark ground-truth oracle (`gen/`) is barred from importing `cpath`
  (`check.py`). KICKOFF_v5 asks for it to come from a different vendor's model, but this file does not claim that
  it did: check `gen/` and BENCHMARKS.md for who actually wrote it. Separate implementations reduce shared bugs.
  They are not a formal proof of correctness.

## Runtime

- **No real email is sent.** The outbox writes to a file mailbox (`MailboxTransport`). The approval, idempotency and
  restart guarantees are tested against that mock transport and simulated kills (`CrashForTest`). They have not
  been tested against a real mail server or a power loss.
- **Approvals are recorded events, not authenticated identities.** `approved_by` is a string. There is no sign-in
  or authorization layer.
- **Single process, local files.** The job store is a directory on local disk. There is no concurrency control for
  two processes running the same job at once.
