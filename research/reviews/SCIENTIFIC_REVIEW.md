# Scientific review: Amber CriticalPath (Kaya AI Grand Challenge, Track 01)

Reviewer: wR-sci (Claude Opus 5.5, high effort). I did not build any of the code reviewed here.
Reviewed tree: `master` 8e76e12 (worktree `w/review-sci`). Date: 2026-12-06.
Tests: `tests/test_review_sci_findings.py`. 10 strict xfails each demonstrate one finding and flip to XPASS (gate
red) when it is fixed. 4 plain tests pin properties I checked and found sound.

Method. I ran code and read files for every finding below; nothing is inferred from names. The main commands were:
- `python -m bench.report --runs-dir results/runs --out <tmp>`, then a diff against the committed `_report`;
- per-record analysis of `results/runs/*/records.jsonl` and `results/cli_runs/**`;
- `git log --format='%h %ci %s'` on the preregistration, the plan and the seals, compared with the run manifests'
  `git_commit` / `started_utc` and the CLI records' `started` stamps;
- `python -m cpath.demo --verify`;
- recomputing the P3 official solve rate from `results/public/*.json`.

No network was used. What I could **not** verify is listed at the end.

## Summary

| Severity | Count | Ids |
| --- | --- | --- |
| critical | 1 | SCI-1 |
| major | 8 | SCI-2 … SCI-9 |
| minor | 12 | SCI-10 … SCI-21 |

The core engine results are sound: exact agreement with an independent brute-force gold on 500 CIB C1/C3 items,
reproducible reports, and preregistration commits that precede the held-out runs. The problems are in what the
results are taken to mean, and in documents that no longer match the committed evidence. The largest problem:
the committed model runs show frontier LLMs tying the engine on every comparable track, and every public document
still says no model has been run.

---

## Critical

### SCI-1: Committed model results are denied by the docs and left unreported, and they cut against the pitch

**Evidence**
- `results/cli_runs/summary.json` (commit 3fc280e) holds scored rows for GPT-6.2-Astra (Codex CLI), Gemini 4 Neon
  (Antigravity CLI) and Claude Opus 5.5 (Claude Code subagents): 100 held-out items each, across P3, P1, C1 and C3.
- Four documents still say no model has run:
  - `README.md:50` "Model baselines are pending API keys. No model comparison is claimed." and `README.md:215`
    "No model has been run.";
  - `LIMITATIONS.md:95` "No model baselines have been run.";
  - `BENCHMARKS.md:5` "No model API keys were available, so no LLM was called.";
  - `RESEARCH.md:158` lists "certified recovery beats direct LLM answers" as an untested hypothesis.
- What the committed rows show (n per cell = 20 for C1/C3 and 30 for P3):

  | Suite | criticalpath-v5 | GPT-6.2-Astra | Gemini 4 Neon | Claude Opus 5.5 |
  | --- | --- | --- | --- | --- |
  | CIB C1 held-out | 20/20 | 20/20 | 20/20 | 20/20 |
  | CIB C3 held-out | 20/20 | 20/20 | 20/20 | 20/20 |
  | P3 Natural Plan | 28/30 | 6/30 official (28/30 post-hoc format fix) | 27/30 | 28/30 |

  On C3 all three models also score **zero-impact F1 = 1.000** and plan-verified 20/20 (computed from the `score`
  fields of `results/cli_runs/*/cib-c3/*.json`). That is the "says which spend is wasted" capability in
  `README.md:16-21`.
- `LIMITATIONS.md:31-32` and `demo/act1_samples/METHOD.md` defer "whether models make the zero-impact mistake on
  larger instances" to CIB C3 with model baselines. Those runs now exist, and the answer on the sample is "no".

**Why it matters.** A judge who opens `results/` finds model runs that the README denies, and those runs show no
advantage over frontier models on the tracks where a comparison exists. Leaving out results that cut against the
pitch is the single most damaging thing a reviewer can find. PREREGISTRATION §7 ("Every planned result is kept and
reported, including losses") requires reporting them.

**Fix**
- Remove the denials.
- Add the `summary.json` table to README/BENCHMARKS with each row's protocol caveats (SCI-3, SCI-4, SCI-20) and
  intervals, and state plainly: "no detectable difference from frontier models on C1/C3/P3 samples".
- Update `RESEARCH.md:157-158` and `LIMITATIONS.md:31-32` with this result.

**Test:** `test_sci1_docs_do_not_deny_committed_model_runs` (xfail strict).

---

## Major

### SCI-2: CIB C1 and C3 cannot discriminate between systems (ceiling), so H1 versus models is unsupported

**Evidence**
- Leaderboard `results/runs/_report/leaderboard.md`: C1 held-out and C3 held-out are 100.0% (200/200) for
  `criticalpath-v5`, `criticalpath-v3`, `oracle` and `reference-policy`. Every frontier model is 20/20 on the
  sampled items (SCI-1).
- `criticalpath-v5` reads the structured `project.json` (`bench/construction/suite.py:152-158`), while the models
  read rendered text. The engine row is therefore an exact algorithm checked against a brute-force gold on the same
  structure. That makes it a correctness check of the engine, not a capability comparison.
- `criticalpath-v3` on C1/C3 is literally `run_engine` (`suite.py:132-133`), so the row is a duplicate.

**Why it matters.** H1 versus models (PREREGISTRATION v2.4 row 2) can only end as "no detectable difference", and
the 20-item samples cannot detect less than about ±17 pp. The meaningful H1 evidence is C3 versus
`ablation-greedy-levers`: −19.5 pp [−25.0, −14.5], McNemar p = 1.2e-9. That is supported, and it is what should
be cited.

**Fix**
- Describe the C1/C3 engine rows as "engine correctness against an independent gold", not as benchmark wins.
- Make C1/C3 harder for text readers before claiming a model gap: distractor emails, superseded dates, many more
  activities, ambiguous phrasing. Alternatively, compare models on C4, where nominal plans fail 85% of held-out
  items (SCI-17).
- Drop the duplicate v3 rows on C1/C3, or mark them "= v5".

**Test:** none. This is a design property, not a code defect.

### SCI-3: The P1 (TCP) model scores measure answer format, not reasoning

**Evidence**
- `bench/public/suite_registry.py:112-114`: the TCP prompt is the dialogue plus the question, with no answer
  format.
- `bench/public/tcp.py:71` `score_answer` reads only `YYYY-MM-DD[ HH:MM]` stamps and takes the last one.
- `results/cli_runs/codex/p1/*` contains answers that open with "**Wednesday, December 21, 2011**, is the earliest
  finish …". The gold is `2011-12-21`, and the answer is scored wrong.
- `summary.json`:

  | Row | Headline score | Post-hoc extractor |
  | --- | --- | --- |
  | GPT-6.2-Astra P1 | 1/30 (3.3%) | 12/30 |
  | Gemini 4 Neon P1 | 19/30 | 20/30 |
  | Claude Opus 5.5 P1 | 23/30 | 25/30 |

- PLAN Amendment 3 admits this is "a limitation of OUR extractor", yet the headline stays the extractor's number.
- The engine row cannot fail this way: it emits an ISO stamp directly.

**Why it matters.** Any P1 comparison between the engine and a model, or between models, is biased by the scorer.
The headline figure is labelled "official", but it is neither official (the paper publishes no extractor) nor
valid.

**Fix**
- Either state the required answer format in the prompt (a pre-registered amendment, then re-run), or make the
  date-aware extractor the primary scorer for every row, with an explicit amendment.
- Never present 3.3% as a model's TCP accuracy.

**Test:** `test_sci3_tcp_scorer_accepts_a_correct_answer_written_as_a_date` (xfail strict). Companion sanity test
`test_sci3_tcp_scorer_accepts_iso_stamp` passes.

### SCI-4: The Claude Opus 5.5 row is not comparable to the other model rows, and its metadata is asserted, not observed

**Evidence**
- *Effort is mislabelled.* `results/cli_runs/PLAN.md:11` says the Claude effort is "session default", but every
  Claude record says `"effort": "high"`, because `bench/cli_models.py:43` hard-codes it.
- *Isolation is weaker.*
  - Claude subagents ran with file tools on the machine that holds `var/cib_heldout/answers` and the committed
    sealed manifests, whose tags reveal gold-derived facts (SCI-5). PLAN Amendment 1 acknowledges this.
  - Codex and Antigravity ran in empty temporary directories.
- *Batching.* Claude answered 7–25 items per session (items can influence each other); the other vendors got one
  fresh session per item.
- *Tool use is self-reported.* Tool use for Claude comes from the agent's own report. Every Claude record has
  `tool_uses_reported` 2–4, yet `summary.json` shows `items_with_tool_use: 0` (`cli_models.py:427` counts only the
  answer file's `tool_events`).
- *No timing.* Claude records have no `started` or latency fields, although the plan says latency is wall clock.

**Why it matters.** The Claude row has the highest P1 score. If it is reported side by side with the others, a
reviewer will ask whether it had extra context, and the records cannot answer that.

**Fix**
- Record the effort as "session default (unverified)".
- Show `tool_uses_reported` in the summary.
- Flag the row "batched, file access, self-reported tools", or re-run it through the Antigravity transport with one
  fresh session per item, as Amendment 4 already does for SCHEDBench.

**Test:** `test_sci4_claude_effort_label_matches_run_plan` (xfail strict).

### SCI-5: Labels derived from the gold reach the systems under test, and held-out "seals" give integrity, not secrecy

**Evidence**
- `bench/construction/suite.py:102-111`: `items()` copies each item's manifest `tags` into the item dict that
  `run_engine(item)` and `run_system(id, item)` receive. Per PREREGISTRATION v2.1 these tags are "computed only
  from hidden answers":
  - C1: `late` / `on-time`;
  - C3/C4: `no-feasible-recovery`;
  - C5: `act-now-optimal`, `wait-optimal`, …, i.e. the expectimax first-action kind.
- The same tags are committed for every held-out item in `sealed_manifest_<track>_heldout.json`, for example
  `c5-heldout-0000: ["act-now-optimal", …]`.
- No current system reads `item["tags"]`. I checked C1/C3/C4/C5/C6 `run_engine` / `run_system` and the C5
  policies, which get only `instance` and the observation via `gen.simulator.view_policy`. So **no measured score
  is contaminated**. But the channel exists, no guard blocks it, and any agent with repository access (SCI-4) can
  read the labels.
- The held-out seeds and the generator are public. Anyone, including developers, can regenerate held-out answers,
  so "sealed" guards integrity (the dataset sha256 check works) but not secrecy. PREREGISTRATION §8 mentions the
  public generator, but the docs use "held-out" without this caveat.
- The repo's leakage test (`tests/test_cib.py:53`) covers dev instances only.

**Why it matters.** The prompt asked whether any system could see gold. The answer is yes, through `item["tags"]`
and the committed manifests, even though none did. For an LLM row with file access, the C5/C1 tags give away the
answer class.

**Fix**
- Strip answer-derived tags from the dict passed to systems: keep them in a scorer-side lookup.
- Move the per-item tags out of the sealed manifests, keeping only aggregate counts and hashes. Alternatively,
  store a salted hash of the tags and reveal them after the runs.
- State in the docs that held-out means "not used for development", not "secret".

**Tests:**
- `test_sci5_items_given_to_systems_carry_no_answer_derived_tags[SUITE_C1|SUITE_C5]` (xfail strict).
- Sound property: `test_sci5_dev_instances_still_contain_no_answer_fields`.

### SCI-6: C5 H2 is not supported against the only independent non-trivial baseline, and held-out regret is driven by one item

**Evidence** (recomputed from records with `bench.report` functions, B = 2000, seed 0)

| Comparator, C5 held-out, regret(comparator) − regret(v5) | Mean difference | 95% CI | Items v5 wins / loses |
| --- | --- | --- | --- |
| `baseline-greedy-one-step` (gen/, independent) | +$135.4 | **[−$107.8, +$302.7]**: includes 0 | 41 / 2 |
| `ablation-one-step` | +$37.9 | [+$3.9, +$82.0] | 4 / 1 |
| `ablation-no-voi` | +$353.8 | [+$168.1, +$595.9] | 40 / 8 |
| `ablation-no-reservations` | +$361.8 | [+$151.3, +$615.5] | 30 / 4 |

- v5's held-out regret: mean $133.7, median $0. Item `c5-heldout-0093` alone accounts for $14,140.5 of the
  $20,057 total (70%). Without it the mean is $39.7. On that item v5's first action is optimal, so its later
  actions lose the money.
- Dev regret is $0.50 against held-out $133.7. That gap is honest, but it means the dev figure must never be
  quoted.
- The strong baselines `chase-all`, `most-uncertain-first` and `critical-path-first` are production heuristics
  that never reserve and always "ask then act". Their large losses (regret $1,968–$2,581 above v5) are partly by
  construction.

**Why it matters.** Under the preregistered rule (v2.4: "CI of the mean regret difference > 0"), H2 against
GreedyOneStep is **not supported** on held-out. A claim like "our VOI policy beats greedy information acquisition"
would be false. H2 against −VOI and H3 against −reservations are supported.

**Fix**
- Report H2 per comparator, with GreedyOneStep explicitly "no detectable difference".
- Report the median and the item-0093 concentration.
- Investigate 0093 (a post-first-epoch decision error) as a finding.
- Lead with the independent baselines, not the straw askers.

**Test:** none. These are statistical facts about committed records, and the numbers are reproducible with the
commands above.

### SCI-7: The C6 persistent-memory ablation removes nothing that matters, so H5 is untestable as designed

**Evidence**
- Leaderboard: `ablation-no-persistent-memory` equals `criticalpath-v5` on C6 dev (30/30) and held-out (99/100,
  the same failing item 0041), with diff +0.0 pp and McNemar p = 1.
- PREREGISTRATION v2.4 already notes the cause: the idempotency keys persist in the mailbox (the "outside world"),
  so replaying from an empty store cannot duplicate.
- The C6 gold has a disclosed defect (Amendment 2). The only v5 failure is a gold error, so C6 measures agreement
  with a same-team specification.

**Why it matters.** H5 ("persistent execution reduces duplicate actions and stale-plan execution") gets no support
from C6. The 99% is a conformance score against the team's own gold, and the README's restart claims rest on the
demo only.

**Fix**
- Add an ablation that removes the mechanism: no idempotency keys, or a transport without dedup, or "send then
  persist" ordering.
- Fix the gold (`cib-gen-0.3`, new seal) as Amendment 2 plans.
- Until then, describe C6 as "conformance, H5 untested".

**Test:** none (design).

### SCI-8: The deck says "The $40k mistake" when the project's own evidence shows no such mistake

**Evidence**
- `deck/deck.md:31` heading "# The $40k mistake", then `:35` "We asked a general chat model which to buy …".
- Against it:
  - `LIMITATIONS.md:18-23`: "We do not claim that models make the '$40k mistake'". All 3 Claude Opus 5.5
    samples chose the $13,000 plan.
  - `VIDEO_SCRIPT.md:11` says the same.
  - The C3 model runs found zero-impact F1 = 1.0 (SCI-1).

**Why it matters.** The slide implies a model error that the repository refutes. It is the kind of contradiction
a judge checks first.

**Fix.** Retitle the slide (for example, "Same answer, no proof, no odds") and match the video's Act 1 framing.

**Test:** `test_sci8_deck_does_not_imply_the_model_made_the_40k_mistake` (xfail strict).

### SCI-9: The README's SCHEDBench JSPLib headline reports only the trivially satisfied metric

**Evidence**
- `README.md:44`: "P2 SCHEDBench JSPLib: feasible | 40 | 40/40 (100%)".
- `BENCHMARKS.md:226-234`: "The parse → solve → render pipeline makes feasibility trivial". The quality metrics on
  the same items are:
  - joint feasible ∧ gap ≤ 5% = **7/40 (17.5%)**, the metric KICKOFF preregistered;
  - mean gap **27.9%** [23.4, 32.4].
- Feasibility is also checked by the team's own checker, not the paper's verifier (`BENCHMARKS.md:206`).

**Why it matters.** Headline selection by metric is a classic overclaim. The 100% says nothing about scheduling
quality.

**Fix.** Put the joint metric and the mean gap in the README row (or replace the row), and note "our checker, not
the official verifier".

**Test:** `test_sci9_readme_schedbench_row_reports_quality_not_only_feasibility` (xfail strict).

---

## Minor

### SCI-10: "Latest record wins" replaces held-out runs, superseded runs are not listed, and two re-runs are undisclosed

**Evidence**
- `bench/report.py:144-158` ranks records by `run_id` and keeps the latest per item.
- PREREGISTRATION v2.2 promises "every earlier run is kept … and listed by the report". Yet `summary.json` lists
  only `…172051Z-…-f473ba` for C6 held-out v5 and omits `…171132Z-…-42c8d5`, which has scored v5 records (98/2).
- Amendment 2 lists C6 re-run (c), but not two more C6 held-out runs:
  - `…171903Z-…-8d0a47` repeats `ablation-no-persistent-memory` (99/1), started while 42c8d5 was still running
    (42c8d5 finished 17:36:06Z);
  - `…171903Z-…-d63833` repeats oracle and reference.
- I checked that results are identical across all duplicates: C6 v5 differs only on 0034 (disk I/O error); the
  2227f2 partial run matches f473ba on all 26 items.

**Fix**
- Add `superseded_runs` per row in the report.
- Use a "first complete run unless an infrastructure failure is logged" rule, or keep latest-wins and list every
  run.
- Add 8d0a47 and d63833 to the amendment.

**Test:** `test_sci10_report_lists_every_run_that_scored_a_row` (xfail strict).

### SCI-11: Run provenance gaps

**Evidence**
- `results/runs/20261206T173608Z-cib-c5-heldout-run-2227f2/` has no `manifest.json`.
- C5 dev runs `8e3376` (`git_commit` ""), `b242c8` and `dea2ef` (`"unknown"`).
- `bench/run.py:83` checks dirtiness with `--untracked-files=no`, so an untracked module that a system imports
  would not mark the run dirty.

**Fix**
- Write the manifest before the first record.
- Fail the run if `git rev-parse` fails.
- Include untracked `*.py` files under `cpath/`, `gen/` and `bench/` in the dirty check.

**Test:** `test_sci11_every_run_has_a_manifest_with_a_commit` (xfail strict).

### SCI-12: `results/cli_runs/PLAN.md` time labels contradict git

**Evidence** (`git log --format='%h %ci %s' -- results/cli_runs/PLAN.md`)

| PLAN.md text | Git |
| --- | --- |
| "Written 2026-12-06 ~22:55 IST" (`:3`) | committed 22:46:41 |
| Amendment 2 "(23:00 IST …)" (`:48`) | committed 22:49:44 |
| Amendment 4 "(23:12 IST, before any SCHEDBench model call)" (`:63`) | committed 23:07:54; first SCHEDBench call 23:07:56 |

Amendment 3 (22:50) appears after Amendment 2 (23:00) in the file. The **commit order is correct**: the plan
precedes the first Codex/Antigravity call (22:46:52), and each amendment precedes the calls it governs. Only the
labels are wrong.

**Fix.** Replace the hand-typed times with the commit hashes, or with times read from git.

**Test:** none (git-history dependent).

### SCI-13: Multiplicity is not addressed, and the −two-step result is fragile

**Evidence**
- PREREGISTRATION v2.4/v2.5 define at least 20 confirmatory tests: H2 alone has 9 comparators × 2 slices. There
  is no correction and no designated primary.
- The `ablation-one-step` regret difference +$37.9 has 95% CI [+$3.9, +$82.0]. A Bonferroni-10 (99.5%) interval
  is [−$2.2, +$101.4], and the binary McNemar is p = 0.125 (0/4).
- The leaderboard's "cluster-bootstrap 95%" column for CIB is a plain item bootstrap (each item its own cluster;
  disclosed in the prereg). `regret_ci`'s docstring says "over worlds / projects", but it resamples items.

**Fix**
- Name one primary comparison per hypothesis; report the rest as secondary, or Holm-adjusted.
- Describe the −two-step effect as suggestive.
- Relabel the column "item bootstrap" for CIB.

**Test:** none.

### SCI-14: Stale docs that understate what was built

**Evidence**
- `LIMITATIONS.md:79-84` and `README.md:213` say questions use a one-step lookahead and that F4/F5 are open strict
  xfails. In fact `tests/test_simulator.py:356-370` asserts both are fixed (the two-step rule, reserve-and-wait),
  and C5 `criticalpath-v5` is "one-step overridden by two-step" (`bench/construction/c5.py:130-131`).
- `RESEARCH.md:157` says V2 is "not built or evaluated here", but it is evaluated on C5.
- `README.md:11` and `VIDEO_SCRIPT.md:88` say "105/105", but the current `--verify` prints 115/115.

**Fix.** Sweep the docs against HEAD. Prefer generated counts, as with the registry block.

### SCI-15: The video says every number is "cross-checked against an independent oracle"; 3 of 115 checks are

**Evidence**
- `VIDEO_SCRIPT.md:88`.
- In `python -m cpath.demo --verify`, only 3 lines call `gen/`: Δ* and the cheapest recovery, plus two exact
  P(on time) checks.
- The ask/reserve numbers ($48,620.09, $56,273.75, $7,653.66) are checked only for internal consistency
  (verify lines 48-57 and 117-123). `LIMITATIONS.md:88` cites a STATUS log entry, not a test, for their match with
  expectimax.

**Fix**
- Say "recomputed from the source data; Δ*, the cheapest plan and P(on time) cross-checked against an independent
  oracle".
- Or add a `gen.expectimax` check of the Alpha ask decision to `--verify`.

### SCI-16: C5 hands the production policy posteriors computed by the benchmark

**Evidence.** `gen/simulator.py:587-602` (`public_view`) replaces each uncertain activity's probabilities with
`gen.simulator.Belief` posterior marginals before the production policy sees them.

**Why it matters**
- C5 does not exercise CriticalPath's own belief updating from answers.
- The marginal-only view also discards correlations that the reference (`ExpectimaxPolicy`, full joint) uses, so
  part of v5's regret may be an interface handicap rather than a policy error.

Neither effect is disclosed in the results.

**Fix**
- Disclose both effects.
- Optionally add a variant that passes raw answers and lets `cpath` update its own belief.

### SCI-17: C4 comparisons are partly true by construction, and its calibration rows are not like-for-like

**Evidence**
- C4 held-out case mix: `deterministic-plan-insufficient` 128/150 (85%). This is a generator target, not a
  sample.
- `criticalpath-v3` claims P = 1 by design (`c4.py:51-63`). So "risk (C4): v5 − v3 = +79.3 pp" restates the
  generator's design.
- The Brier and reliability rows use different item subsets: v5 102 items (accepted plans only), oracle 105,
  v3 150. Each uses one realised world per item.

**Fix**
- Present C4 versus v3 as a sanity demonstration.
- Compute calibration on the common subset, or score "no plan" with the system's stated P.
- Report the number of items per calibration row.

### SCI-18: Two held-out hygiene points

**Evidence**
- *Public-benchmark held-out isolation cannot be audited.* For P1–P3 the parser/solver code and the held-out
  results first appear in the same commits (`git log` on `bench/public/natural_plan.py` and
  `results/public/natural_plan_*.json`: 51fceee, 58caf3b). The dev-only rule writing is therefore a process claim
  with no audit trail. The held-out P3 score (96%) above dev (93.1%) shows no sign of overfitting.
- *Held-out CIB text has gone to third parties.* Forty CIB held-out items were sent to third-party CLI services
  (Codex, Antigravity), so those items are no longer clean for later rounds.

**Fix**
- For future public runs, commit the parser before running held-out.
- Mark the 40 CIB items "exposed" in the manifest, or draw future model samples from unexposed items.

### SCI-19: Model identity is requested, not confirmed, and the medium-effort SCHEDBench rows are fragments

**Evidence**
- `cli_models.py` records the *requested* `model` and `effort`. Neither CLI response is parsed for the model that
  actually served the request.
- Amendment 4's SCHEDBench rows have 9/80 (Opus via Antigravity), 5/80 (Neon) and 6/80 plus 6 quota-stopped
  (GPT-6.2-Sol) records, and `summary_schedbench.json` was never written.
- Costs are correctly labelled "subscription quota". The `results/runs` manifests correctly flag
  `price_estimated: true, id_verified: false`.

**Fix**
- Record the served model id when the CLI exposes it; otherwise label rows "requested id".
- Report the SCHEDBench rows as incomplete (n of 80) or not at all.

### SCI-20: Labels in the CLI summary

**Evidence**
- In `summary.json`, `criticalpath-v5/cib-c1`, `/cib-c3` and `/p3` are labelled plain "criticalpath-v5". Only P1
  carries a caveat ("gold-structure diagnostic, not end-to-end"). Yet C1/C3 read structured input, and P3 is a
  rule parser written for this dataset's templates.
- The Claude row shows `items_with_tool_use: 0` (SCI-4).

**Fix.** Label the engine rows "structured input" and "template parser (no LLM)", and show `tool_uses_reported`.

**Test:** `test_sci20_cli_summary_labels_engine_input_mode` (xfail strict).

### SCI-21: An unsourced industry statistic on a slide

**Evidence.** `deck/deck.md:21` cites "Wood Mackenzie's Q2 2025 survey … ~44 weeks … ~128 weeks". There is no URL
anywhere: it is not in `RESEARCH.md` (the "verified citations" file), and `PRIORS.md:32` repeats the figure from
the KICKOFF brief.

**Fix.** Add the source URL to RESEARCH.md with a verification note, or drop the numbers.

---

## What is solid (do not touch)

- **The CIB gold is independent of the engine.** `gen/` never imports `cpath`; `check.py` enforces it. C1/C3 gold
  is brute-force enumeration, a different algorithm from the engine's CPM/Bellman-Ford. The engine agrees with it
  on 250 C1 and 250 C3 items (dev plus held-out), which is strong correctness evidence.
- **The C5 reference policy gets the same information.** `ExpectimaxPolicy(instance)` decides from
  `obs` → `_info_from_obs` only (`gen/expectimax.py:322-338`). Worlds come from the hidden true model and are
  shared by every system (common random numbers). The simulator's observations contain no world data
  (`gen/simulator.py:280-336`).
- **The C5 case mix is stratified by the exact optimal first action**: act-now, wait, ask, reserve+ask and
  no-intervention, with 30 held-out items each for act-now / wait / no-intervention. It includes
  "do nothing" and "wait" optima.
- **The seals work.** `suite._manifest` refuses held-out data whose sha256 differs from the seal.
- **The preregistration commits precede their runs.**
  - v2 (42732ca, 17:08:22Z) precedes the first held-out run (17:08:31Z, recorded at commit 42732ca). Every other
    held-out run records 403c6f5, which descends from 42732ca and adds only DATA.md/PRIORS.md.
  - Amendment 2 discloses a gold defect against the team's own interest and does not fix it after the fact.
- **The reports reproduce.** `python -m bench.report --runs-dir results/runs` regenerates `leaderboard.md` and
  `summary.json` byte-identically in about 1 minute, and every PNG embeds its run ids (`bench/report.py:_save`).
  `tasks.py report` / `bench-smoke` write only to `var/`.
- **The statistics code is correct.** Wilson is applied only to binary verdicts; McNemar is exact below 25
  discordant pairs; the paired bootstrap is paired by item. Clustering is a no-op for CIB, as disclosed.
- **The P3 headline recomputes.** The official vendored scorer gives 0.96 on the saved records
  (`test_solid_p3_official_rate_recomputes_from_saved_records`).
- **The post-hoc normalisers are clean.** They are applied identically to every vendor row, labelled "post hoc",
  added by a committed amendment, and do not change an already-official answer
  (`test_solid_posthoc_normalisers_are_format_only_and_idempotent_on_official_format`).
- **The TCP engine row is labelled "gold-structure diagnostic, not end-to-end"** in BENCHMARKS, README and
  summary.json.
- **Honest limitation writing is already in place**: "Independent means implementation, not model family"
  (LIMITATIONS:125), the RCPSP-SM under-specification finding, Act 1's "no model mistake", and RESEARCH's
  "no novelty claim".

## Not verified (out of reach without network or credentials)

- The model identity actually served behind each CLI.
- Whether the Claude subagents read anything beyond their batch file.
- The Wood Mackenzie figures.
- That the P1–P3 rules were written on dev items only.
- The SCHEDBench/TCP paper headline numbers quoted in BENCHMARKS.md.
