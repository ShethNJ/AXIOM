# Public benchmarks (P1–P3, DIVA, DynaSchedBench): what we ran, what we got, what is pending

All numbers below were measured on 6 Dec 2026 on this machine. There are two sources:
- `results/public/*.json` keep one record per item, failures included, for the deterministic, $0 pipelines and
  diagnostics below. Each number is labelled as one or the other.
- `results/cli_runs/summary.json` holds **model rows run through vendor CLIs** on held-out samples: GPT-6.2-Astra
  (xhigh, Codex CLI), Gemini 4 Neon (xhigh, Antigravity CLI) and Claude Opus 5.5 (Claude Code subagents). The
  protocol is `results/cli_runs/PLAN.md` with amendments 1–5. See "Model rows" just below.

API-key baselines through the harness (`bench/run.py`: direct, sandbox, and CriticalPath + LLM) are still
**pending keys**.

## Model rows (vendor CLIs, held-out samples)

Source: `results/cli_runs/summary.json` (commit 3fc280e). Items: `results/cli_runs/sample.json`, i.e. the held-out
split sorted by sha256(item_id), first N. Each item was attempted once. Brackets are Wilson 95% intervals.
"Official" means the pre-registered scorer; "post hoc" is Amendment 3's format-normalised diagnostic, written after
seeing results and applied identically to every model row.

| Suite | n | criticalpath-v5 | oracle | GPT-6.2-Astra xhigh | Gemini 4 Neon xhigh | Claude Opus 5.5 |
| --- | --- | --- | --- | --- | --- | --- |
| P3 Natural Plan calendar, official | 30 | 28/30 (93.3%) [78.7, 98.2] *template parser, no LLM* | 30/30 | 6/30 (20.0%) [9.5, 37.3] | 27/30 (90.0%) [74.4, 96.5] | 28/30 (93.3%) [78.7, 98.2] |
| P3, post hoc format-normalised | 30 | — | — | 28/30 (93.3%) [78.7, 98.2] | 27/30 | 28/30 |
| P1 TCP, our extractor (pre-registered) | 30 | 21/30 (70.0%) [52.1, 83.3] *gold-structure diagnostic, not end-to-end* | 30/30 | 1/30 (3.3%) [0.6, 16.7] | 19/30 (63.3%) [45.5, 78.1] | 23/30 (76.7%) [59.1, 88.2] |
| P1, post hoc date-aware extractor | 30 | — | — | 12/30 (40.0%) [24.6, 57.7] | 20/30 (66.7%) [48.8, 80.8] | 25/30 (83.3%) [66.4, 92.7] |
| CIB C1 temporal diagnosis | 20 | 20/20 *structured input* | 20/20 | 20/20 | 20/20 | 20/20 |
| CIB C3 deterministic recovery | 20 | 20/20 *structured input* | 20/20 | 20/20 | 20/20 | 20/20 |

Conclusions, scoped to these samples:
- **No detectable difference between the engine and the frontier models on P3, C1 or C3.** At n = 20–30 the
  interval half-width is about ±17 points. On P3 the engine **ties** the models; that is not an accuracy win.
- **C1/C3 are at ceiling for every system** and cannot separate systems. On C3 all three models also have zero-impact
  F1 = 1.000 and plan-verified 20/20 (`results/cli_runs/*/cib-c3/*.json`, `score` fields). The engine rows read the
  structured `project.json`; models read rendered text.
- **The P1 engine row is a gold-structure diagnostic, not end-to-end**, and is not comparable to the model rows.
- **Our TCP extractor under-credits date-formatted answers** (review finding SCI-3, open). It reads only
  `YYYY-MM-DD[ HH:MM]` stamps, takes the last one, and the prompt states no answer format. GPT-6.2-Astra writes
  "Wednesday, December 21, 2011" first, which scores as wrong, so its 1/30 is mostly a scorer artefact, not its TCP
  accuracy. The pre-registered number stays the headline; the date-aware column is shown next to it.
- **GPT-6.2-Astra on P3**: official 6/30 vs post hoc 28/30 is format. It wrote "Monday, 9:30–10:00." without the
  official "Here is the proposed time:" prefix that the official parser requires.

Protocol caveats (disclosed in PLAN.md and on every row):
- These are agent harnesses with the vendor's system prompt plus one no-tools guard line, not bare API calls.
- Model ids and efforts are as **requested**; the model that served each call was not observed.
- Costs are subscription quota (no $); latency is wall clock where recorded.
- **The Claude row is not like-for-like** (SCI-4, open):
  - it answered in batches of 7–25 items per session, with file access on the machine that holds the held-out
    answers (Amendments 1–2);
  - tool use is self-reported (2–4 per record), while `items_with_tool_use: 0` counts only answer-file events;
  - its records say effort "high", but that is hard-coded (`bench/cli_models.py`); the plan says "session default",
    so the effort is unverified;
  - no latency was recorded.
- 40 CIB held-out items (C1 and C3 samples) have now been sent to third-party CLI services and are no longer clean
  for later rounds (SCI-18).

**SCHEDBench (P2) model rows at medium effort** (amendments 4–7). Source: `results/cli_runs/summary_schedbench.json`.
Items: the 80 P2 held-out items. "Correct" means feasible and gap ≤ 5 %.

| Row | Attempted | Correct |
| --- | --- | --- |
| Gemini 4 Neon medium (Antigravity) | 80 | **34/80** [32.3, 53.4] |
| Claude Opus 5.5 medium (Claude Code, one subagent per item, 900 s limit) | 80 | **28/80** [25.5, 45.9] |
| criticalpath-v5 legacy engine | 80 | 26/80 |
| Claude Opus 5.5 medium (Antigravity) | 48 (32 quota-stopped) | 13/48 |
| GPT-6.2-Sol medium (Codex) | 6 (74 not run, quota) | 4/6 |

The new CP-SAT engine gets 59/80 on the same items at 5 s. That run is a diagnostic: the items were visible during
development. Timings, tokens and API-equivalent costs for every run are in `results/RUNS_README.md`.

## Public benchmarks, deterministic pipelines

These benchmarks only test the *deterministic* engine side: parsing, constraint handling and
solving. They say nothing about V1/V2/V4, the decision-making under uncertainty (see KICKOFF_v5 §8). The CIB
results for those (C4–C6) are in `results/runs/_report/leaderboard.md` and summarised in README.md.

Reproduce (needs network once for the data, then runs offline):

```
C:/dev/cp-venv/Scripts/python.exe -m bench.public.fetch        # pinned revisions -> bench/public/data/ (git-ignored)
C:/dev/cp-venv/Scripts/python.exe -m bench.public.tcp
C:/dev/cp-venv/Scripts/python.exe -m bench.public.natural_plan
C:/dev/cp-venv/Scripts/python.exe -m bench.public.schedbench              # JSPLib
C:/dev/cp-venv/Scripts/python.exe -m bench.public.schedbench --rcpsp-sm   # RCPSP-SM
C:/dev/cp-venv/Scripts/python.exe -m pytest tests/test_public_bench.py   # offline, inline examples
```

**Harness registration.** `bench/public/suite_registry.py` registers `p1`, `p2` and `p3` with
`cpath.registry.register_suite`. It uses the same contract as the CIB suites:
- `items(split, limit)`; `dataset_version(split)`;
- `run_engine` (model id `criticalpath-v5`: the deterministic pipeline below);
- `oracle_output` (gold answer; not available for p2, which publishes no gold schedule);
- `visible_inputs` and `score(item, out) -> {correct, metrics, detail}`.

Split `heldout` is the seeded subset and `dev` is the rest. Held-out sizes are p1 100, p2 80 (40
JSPLib + 40 RCPSP-SM), p3 100.

Once the module is imported, this works:
`bench.run --suite p3 --models criticalpath-v5,claude-haiku-5-5,oracle --dry-run --split heldout`.
- criticalpath-v5 and oracle are scored.
- claude-haiku-5-5 is recorded as "pending: no credentials".

`bench/run.py` needs two changes, owned by wK/H1:
1. In `load_suites()`, add `import bench.public.suite_registry`.
2. For the `direct` kind, call `suite.direct_prompt(item)` / `suite.parse_direct(text)` when the suite
   defines them. Then models see the **official prompt unchanged**: the Natural Plan `prompt_5shot`,
   the SCHEDBench problem + format text, or the TCP dialogue + question. Their raw reply is scored by the
   suite.

Until then, the fallback `visible_inputs` wraps the official prompt in the construction-analyst template
and asks for a trailing JSON `{"answer": ...}`. That fallback is **not** the official protocol.

The older `bench.public.suites.items/score` helpers remain for scripts.

**Split rule (all three benchmarks).** A seeded held-out subset (seed 0, `common.seeded_subset`) is
fixed in code before any run. All rules, parsers and semantics choices were written by looking only at
the remaining *dev* items. The held-out subset is the headline. Dev and all-items numbers are shown for
reference and labelled as such. No official grading function was changed. Caveat (review SCI-18): for P1–P3 the
parser/solver code and the held-out results first appear in the same commits, so "rules written on dev only" is a
process claim that git cannot audit.

---

## P3: Natural Plan, calendar scheduling (headline result)

| | |
| --- | --- |
| Source | https://github.com/google-deepmind/natural-plan, commit `ca76db336072ff8931db43bc1ca8d381038cf073` |
| Paper | Zheng et al. 2024, arXiv 2406.04520 |
| Licence | Apache-2.0 (LICENSE in repo). The official eval functions are vendored verbatim in `bench/public/np_official_eval.py`, with the Apache header kept. |
| Data | `data/calendar_scheduling.json`: 1,000 items (10 people/day buckets × 100) |
| Official metric | exact match of (day, start, end) against `golden_plan`, using the official `_parse_response` + `compute_solve_rate`. These are unchanged, and a test checks they are byte-identical to the upstream file. |
| Input used | `prompt_5shot`, the official inference prompt. We parse only its final `TASK:` block. |

**System:** deterministic parser + interval solver, **no LLM** (`bench/public/natural_plan.py`).
- The rule-based parser reads the templated sentences: header, busy lists, "would rather not / can
  not / do not want to meet on DAY [before|after] T", and "earliest availability".
- The solver returns the earliest 30-minute-aligned slot that avoids every busy and banned interval.
- Any unrecognised sentence is a **parse failure, scored as a failure**.

| Split | n | Solved (official) | Wilson 95 % | Parse failures | No feasible slot | Median latency | Inference cost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Held-out (seed 0)** | **100** | **96 (96.0 %)** | **[90.2 %, 98.4 %]** | 0 | 0 | 0.11 ms | $0 |
| Dev (rules written here) | 900 | 838 (93.1 %) | [91.3 %, 94.6 %] | 0 | 0 | 0.10 ms | $0 |
| All 1,000 (reference) | 1000 | 934 (93.4 %) | [91.7 %, 94.8 %] | 0 | 0 | 0.09 ms | $0 |

Reference point, measured with the same official function on the same items: the dataset ships
Gemini 1.5 Pro 5-shot responses (`pred_5shot_pro`). They score **49.0 %** on our held-out 100 and
**48.9 %** on all 1,000. The 48.9 % matches the paper's Table 2, which confirms that we call the
official scorer correctly.

**Where the misses come from.** All 66 misses across the 1,000 items are slots that are valid but not
the gold one:
- our slot satisfies every parsed constraint, and so does the gold slot (`wrong_but_gold_also_valid`);
- so those instances have more than one valid answer, and exact match accepts only one;
- the gold slot is consistent with our parse on 1,000/1,000 items, which validates the parser.

We did **not** try to reverse-engineer which valid slot the generator picks. That would be tuning to
a dataset artefact.

**Limitations.**
- It exploits templated prompt text. This is a legitimate symbolic pipeline, but not evidence of
  understanding free text.
- One generator artefact was handled by a dev-chosen rule: a stray bare day, as in "can not meet on
  Monday after 10:00. Tuesday.", is read as banning that whole day.
- Direct model rows on a 30-item held-out sample are in "Model rows" above (tie with the engine). Pending: the
  same pipeline with an LLM front end (needs keys), and $ cost for model rows (CLI runs are subscription quota).

---

## P1: TCP, Temporal Constraint-Based Planning

| | |
| --- | --- |
| Source | https://huggingface.co/datasets/Beanbagdzf/TCP, revision `27bbd54afb88b46b759530417afe85e4e8c69266` |
| Paper | Ding et al., EMNLP 2025 (https://aclanthology.org/2025.emnlp-main.1142/, arXiv 2505.19927) |
| Licence | MIT (dataset card) |
| Data | 600 items: 300 short (hour answers), 300 long (date answers). Each has 2 agents and 3 tasks, a dialogue, a question and a gold answer, **plus structured gold fields**: tasks, durations, dependencies, agent constraints, unavailable day. |
| Official metric | accuracy of the final answer (paper §4.1: "We employ accuracy as evaluation metric"). See "What is theirs and what is ours" below. |
| Paper headline | o4-mini 81.39 % overall; GPT-4.1+CoT 57.67 %; random 9.23 % (from the paper, not re-run here) |

**What is theirs and what is ours in the accuracy metric.**

| Part | Source |
| --- | --- |
| Metric = accuracy, i.e. fraction of items whose final answer equals the gold answer | **theirs** (paper §4.1) |
| Gold answers (`answer` field) | **theirs** (dataset; computed by their unpublished generator by exhaustive search) |
| Protocol: greedy decoding for standard LLMs; reasoning models run 3 times and averaged | **theirs** (paper §4.1). Our harness must replicate it for comparable numbers. |
| Answer extraction from free text: the **last** `YYYY-MM-DD[ HH:MM]` stamp in the reply | **ours** (no script published) |
| Equality: date + hour:minute for short items, date only for long items; unparseable = wrong | **ours** (a reasonable reading of "accuracy"; the paper defines no normalisation) |
| Held-out subset (seed 0, 50 short + 50 long) | **ours** (KICKOFF_v5 §8) |

**Extraction-accuracy scorer (ready for model runs).**
- `tcp.EXTRACTION_SCHEMA` defines what a model should extract: tasks + durations, dependencies, and
  per-agent working hours, lunch, timezone offset, rest rules, unavailable day and weekdays-only.
- `tcp.score_extraction(pred, item)` scores it against the gold fields:
  - task-name recall (greedy match: exact normalised name, then token Jaccard ≥ 0.5);
  - duration accuracy;
  - dependency F1;
  - per-agent-field accuracy (short items: local hours + offset; long items: day fields);
  - `exact` (everything right);
  - `answer_from_extraction_correct` (our solver run on the *extracted* structure).
- Weekdays-only is extracted but not scored against gold, because the gold annotation lacks it.
- Self-check: gold → `score_extraction` gives exact = 600/600. `answer_from_extraction_correct` gives
  286/300 short and 227/300 long, identical to the gold-structure diagnostic.
- No model *extraction* has been run (the CLI model rows answer the question directly).

**Wave-2 solver fix.** GMT working windows that wrap midnight are stored mod 24, e.g. `[23, 7]` or
`[16, 0]`. The wave-1 solver treated them as *never available*, which was a bug. Two principled readings
are now candidates, chosen on dev together with contiguity:
- "anchored": each shift starts at its start hour on a project day;
- "modular".

Dev result: anchored 240/250 short vs. modular 213/250, so anchored was chosen. The held-out and
all-600 numbers below are **unchanged** by the fix: on these items, anchored shifts begin after every
gold completion time.

**What we ran: the "solver-on-gold-structure" DIAGNOSTIC. This is NOT an end-to-end model score.**
- An exhaustive solver (`tcp.solve_structure`) reads the dataset's *gold structured fields* and
  computes the earliest completion. A real system would first have to extract those fields from the
  dialogue; this skips that step.
- What it measures: (a) whether the structure is enough to reproduce the gold answer, and (b) whether
  our reading of the constraint semantics matches the generator's. The paper does not define the
  semantics formally.
- Semantics variant (contiguous vs. splittable tasks × anchored vs. modular wrapped shifts) was chosen
  on dev: contiguous + anchored won, with 240/250 short and 190/250 long.

| Held-out (seed 0, 50 short + 50 long) | n | Match gold | Wilson 95 % |
| --- | --- | --- | --- |
| Gold structure only, short | 50 | 46 (92 %) | [81.2 %, 96.8 %] |
| Gold structure only, long | 50 | 37 (74 %) | [60.4 %, 84.1 %] |
| Gold structure only, overall | 100 | 83 (83 %) | [74.5 %, 89.1 %] |
| + weekdays-only flag regex-extracted from dialogue, long | 50 | 46 (92 %) | [81.2 %, 96.8 %] |
| + weekdays-only flag, overall | 100 | 92 (92 %) | [85.0 %, 95.9 %] |

All 600 items, reference only:
- gold structure: 513/600 (85.5 %), with short 286/300 and long 227/300;
- with the weekday regex: 568/600 (94.7 %).

Solver latency is under 2 ms per item. Inference cost is $0.

**Finding: the structured annotation of long problems omits "weekdays only".** That constraint is stated
only in the dialogue, for example "I can only take on work during weekdays". Adding one regex-extracted
flag, written on dev items, raises held-out long-problem agreement from 74 % to 92 %.

Every remaining mismatch has the solver answering one slot *earlier* than gold, never later. So some
constraint lives in the dialogue and not in the structure, or the generator reads a rule differently
from us. Examples of the latter: whether lunch counts as rest, and how unavailability is counted.

**Model rows:** direct end-to-end answers from three frontier models on 30 held-out items are in "Model rows" above,
with the extractor caveat (SCI-3).

**Pending (needs keys):**
- CriticalPath + LLM extraction, end to end;
- extraction accuracy of LLM-extracted structure. The scorer is ready; model runs are not done.

The harness suite is `p1`. Its `criticalpath-v5` row is this gold-structure diagnostic (structured
input, like CIB's engine row), and every record's detail says so.

**Limitations.**
- The diagnostic uses gold structure, so it is an upper-bound check of the solver/semantics, not a
  system score.
- Our semantics are inferred, because the generator script is unpublished.
- The answer normaliser is ours, because the paper defines none.

---

## P2: SCHEDBench (JSPLib and RCPSP-SM)

| | |
| --- | --- |
| Source | https://huggingface.co/datasets/SCHEDBench/SCHEDBench, revision `ef7824987893b1197affdc53a91bc6866ff3c1d8`, file `SCHEDBench-v1.jsonl` |
| Paper | Sharma & Sharma, Findings of EMNLP 2026, arXiv 2608.00991; generator code at https://github.com/SCHEDBench/SCHEDBench_Datagen (MIT) |
| Licence | CC-BY-4.0 for the natural-language renderings. Original instances (JSPLib, PSPLib, ...) are under their own terms and are not redistributed by the dataset. |
| Data | 1,132 instances: RCPSP-SM 400, RCPSP-MM 300, JSPLib 262, NSPLib 80, INRC 69, ITC 21. Each record has `problem_text`, `prompt_text` (response format) and `bks`. **There is no structured instance**, so feasibility checking means parsing the text. |
| Official metric | feasibility rate; optimality gap (z − z\*)/z\* on feasible outputs only, against the best known solution. These definitions come from the paper as summarised; no 5 % threshold appears in the paper. The "joint feasible ∧ gap ≤ 5 %" figure is KICKOFF_v5's preregistered metric, not the paper's. |
| Official verifier | the paper describes family-specific verifiers. **We did not find them published.** The Datagen repo (`df2c2150e2cd071be21c46648249be79d3667bf3`, MIT) is a generator. The checkers here are ours. |
| Paper headline | best model 55.9 % feasibility (GPT-5.5, full variation), from the paper/project page via a summarised read and **not verified verbatim** |
| Clustering | v1 has **exactly one rendering per source instance** (1,132 unique `source_instance`), so bootstrap clustered by source instance = plain bootstrap. |

### JSPLib

**What we ran:** rule-based JSP parser + our feasibility checker + Giffler–Thompson active-schedule
dispatch with the MWKR rule. One deterministic pass, **no LLM**, no search (`bench/public/schedbench.py`).

Parser self-checks:
- every job visits every machine exactly once;
- the parsed size equals the stated size, where the text states it (158/262 items);
- if a check fails, it is a parse failure, which counts as infeasible.

Sanity checks on all 262 items:
- trivial lower bound ≤ BKS on every item;
- gap ≥ 0 on every item (minimum 0.0).

| JSPLib | n | Parsed | Feasible | Joint feasible ∧ gap ≤ 5 % | Mean gap (feasible) [bootstrap 95 %] | Median gap |
| --- | --- | --- | --- | --- | --- | --- |
| **Held-out (seed 0)** | **40** | 40 | **40/40 (100 %)**, Wilson [91.2 %, 100 %] | **7/40 (17.5 %)**, [8.7 %, 31.9 %] | **27.9 %** [23.4 %, 32.4 %] | 29.8 % |
| All 262 (reference) | 262 | 262 | 262/262 (100 %) | 22/262 (8.4 %), [5.6 %, 12.4 %] | 27.9 % [26.2 %, 29.6 %] | 28.6 % |

Mean gap by difficulty (all 262): easy 19.3 %, medium 32.2 %, hard 40.5 %. Median latency is 7 ms per
instance. Inference cost is $0.

How to read it (the headline is the joint metric, not feasibility):
- The parse → solve → render pipeline makes feasibility trivial, so 40/40 feasible says nothing about quality.
- Headline: joint feasible ∧ gap ≤ 5% = **7/40 (17.5%)** and mean gap **27.9%** [23.4 %, 32.4 %], under our
  checker (not the official verifier).
- Quality is a one-pass dispatching heuristic's: about 28 % above BKS.
- A CP-SAT/OR-Tools back end would cut the gap. OR-Tools is not in the venv.
  - A wheel exists for this Python: `pip download ortools --no-deps` fetched
    `ortools-9.15.6755-cp314-cp314-win_amd64.whl`. It was not installed; H1 owns dependencies.
- Limitation: the JSP parser rules were written from a phrasing survey of all 262 JSP texts. That
  survey looked at wording only, never at results or gaps.

### RCPSP-SM (single-mode)

**What we ran:** `bench/public/rcpsp.py`, no LLM.
- Rule-based parser:
  - precedence phrase templates; activity names come from the precedence lists;
  - each name is the subject of exactly one definition line, matched case-insensitively (resource
    names are masked out);
  - durations, demands and capacities are read from those lines.
- Our feasibility checker, in the official format `<Activity>: <start>`:
  - every activity exactly once;
  - precedences and per-period capacities hold;
  - start milestone at 0, finish milestone at the makespan.
- Serial schedule-generation scheme with latest-finish-time priority. One deterministic pass.
- Parser rules were written on the dev split (360 instances) only. The held-out 40 (seed 0) were run
  once.
- The generator's template grammar (`rcpsp/singlemode/assets/structs.json`) was read to confirm the
  phrase set.

Fail-closed self-checks:
- parsed count = stated "N total activities";
- every line classified;
- one capacity per resource;
- acyclic;
- milestones identified;
- demands ≤ capacity.

**Finding: the released text can omit precedence arcs (a rendering defect in the generator).**
- `SCHEDBench_Datagen` writes one precedence sentence per predecessor (`translate.py`,
  `build_precedence_sentences`).
- One of the 16 multi-successor templates is `"{predecessor} must finish before {successor_lower} can
  start."`, which names **only the first successor**.
- That sentence is identical to a single-successor sentence, so the omission cannot be detected from
  the text.
- 381/400 instances contain at least one such line. We flag them "possibly under-specified".
- On those, a schedule that is feasible for the text need not be feasible for the source instance.
- 27/400 text-feasible SGS schedules have a makespan **below BKS**, across all four sizes. That is
  impossible for the source instance on j30 (BKS are proven optima) and implausible for a one-pass
  heuristic on j60–j120. All 27 are flagged instances.
- No unflagged instance goes below BKS (dev: 0 of 18).
- We therefore report text feasibility and a **conservative verified feasibility**: text-feasible
  **and** not flagged.
- We could not obtain the original PSPLIB files: the PSPLIB download URL returned 404 on 6 Dec 2026,
  and no full mirror was found.

| RCPSP-SM | n | Parsed | Text-feasible | Verified (conservative) | Text-feasible ∧ gap ≤ 5 % | Mean gap, text-feasible [bootstrap 95 %] | Median gap |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Held-out (seed 0)** | **40** | **40/40** | **40/40 (100 %)** | **1/40 (2.5 %)**, [0.4 %, 12.9 %] | **19/40 (47.5 %)**, [32.9 %, 62.5 %] | **7.5 %** [4.9 %, 10.3 %] | 5.4 % |
| Dev (rules written here) | 360 | 360/360 | 360/360 | 18/360 (5.0 %) | 215/360 (59.7 %) | 5.8 % [4.9 %, 6.8 %] | 0.0 % |
| All 400 (reference) | 400 | 400/400 | 400/400 | 19/400 (4.75 %) | 234/400 (58.5 %) | 6.0 % [5.1 %, 6.8 %] | 0.0 % |

Details:
- Held-out: 2/40 have a makespan below BKS. The mean gap over non-negative gaps only is 8.1 %.
- Mean gap by size (all 400): j30 5.1 %, j60 3.6 %, j90 2.0 %, j120 13.1 %. j60–j120 BKS are not all
  proven optima.
- Latency: median 135 ms per instance (parse + SGS + check), max 0.50 s. Inference cost is $0.

**Pending:**
- RCPSP-MM (multi-mode): a parser is feasible with the same method (mode lines + nonrenewable
  budgets), but is not done.
- ITC / INRC / NSPLib: not planned.
- Model rows: medium-effort CLI runs are partial and unscored (see "Model rows" above). API-key baselines need
  keys. The checkers and the official response formats are ready (harness suite `p2`).
- A CP-SAT back end for the gap, which needs OR-Tools installed by H1.
- Source-instance verification, which needs the PSPLIB files.

**Limitations.**
- The checkers are ours, not the paper's verifier.
- The paper's verifier presumably checks against the source instance. Our checker can only check
  against the text, which is why the conservative column exists.
- Gaps on flagged instances can be optimistic.

---

## DIVA (decision-informed information acquisition): verified; official evaluation NOT run

| | |
| --- | --- |
| Paper | Lee et al. (LG AI Research), "Not All Information Is Worth Asking For: Decision-Informed Information Seeking with LLMs", arXiv 2610.32181 (submitted 2026-10-23). The repo README (not the paper) claims an oral at the AAAI-27 FinFM workshop; not verified on the workshop site. |
| Code | https://github.com/seunghan96/diva, commit `9d7499ba17abfc1d26e50a40e336d3f155b87290` (2026-12-05) |
| Licence | **none** (GitHub licence field null, no LICENSE file), so the code is all-rights-reserved by default. We therefore do not copy or vendor it. The README says the UCI data is redistributed under the original licences. |
| Environments | 12: synthetic (finance, credit, clinical, legal; `envs_synth/`); UCI tabular (Taiwan credit, German credit, CDC diabetes, heart; `envs_tab/`); SEC 8-K filings (`envs_real/`, 4 targets). |
| Official metric | regret = value lost relative to the optimal decision, normalised by the loss and ×100 (lower is better). The primary metric is DP regret; myopic and episode regret are also reported. |
| Evaluation code | `envs_synth/eval_api.py`, `envs_real/eval_api.py`, `scripts/eval_*.py`. Non-LLM reference policies are in `envs_synth/ref_policies.py`: oracle_dp, myopic_voi, eig_greedy, always_stop, acquire_all, random. |
| Runnable here? | **Partly, and not run.** Environments, scorer and reference policies are CPU-only. But the published DIVA and LLM-baseline numbers need open-weight LLMs served by vLLM on GPUs, and no stored LLM outputs are shipped. |
| Paper headline | Table 3, DP regret of the first decision, mean over 20 LLMs: e.g. Taiwan: Never 0.89, best LLM baseline 0.80, DIVA-U 0.41. Abstract: DIVA "cuts the regret of the best LLM baseline by 75% in synthetic scenarios". These are their numbers, not re-run. |

**Decision.** We did not run the official evaluation:
- the code has no licence;
- DIVA's own numbers cannot be reproduced without GPUs and vLLM;
- plugging CriticalPath's VOI policy into their environments would mean executing and adapting
  unlicensed code.

Nothing here is presented as the published DIVA baseline.

**"DIVA-style adaptation" (a spec, NOT the published benchmark; not implemented).** This is for CIB
track C5 (wE-voi / wI own the code):
1. Each world reduces to DIVA's acquire-or-stop decision. Optional checks have costs; then there is a
   binary act/hold decision with loss *l* on a bad outcome.
2. Metric, following DIVA's definition: regret = (E[loss of policy] − E[loss of exact DP policy]) /
   *l* × 100. The reference policy gets the same information, actions and timing.
3. Reference policies, re-implemented by us from the paper's descriptions, not copied:
   - exact DP (expectimax);
   - myopic VOI;
   - always-stop (never ask);
   - acquire-all (chase-all);
   - random.
4. Report DP regret with a paired bootstrap over worlds, plus the misspecified-prior worlds.
5. Label it everywhere: "DIVA-style regret on CIB C5 (our worlds, our re-implementation of the
   reference policies); not comparable to the numbers in arXiv 2610.32181."

---

## DynaSchedBench (dynamic flexible job shop): verified; adapter NOT built

| | |
| --- | --- |
| Paper | Cao, Yuan & Liu, "DynaSchedBench: Calibrated Dynamic Scheduling Benchmarks and Observability Paradox in LLM-based Scheduling Agents", ICML 2026, PMLR 306:11669–11695; arXiv 2605.27566 |
| Code/data | https://github.com/dsbx7/DynaSchedBench, commit `08975bf4a0473c5dff9177393bc6743db9ddc946` (single commit, 2026-05-21). PyPI `dsbx` 0.4.0, but the repo's pyproject says 0.3.0. |
| Licence | Apache-2.0 |
| Data | `data/` collections: DynaSched-Grid, DynaSched-Sweep, DynaSched-Subset (the paper's 70 evaluation instances), GEN-Bench, JMS-Bench, MK-Bench. Each instance has `input_model.json`, `events.jsonl` (ARRIVAL, DUE_DATE_SET, PRIORITY_CHANGE, …), static jobs/machines and `final_metrics.json`. |
| Official metric | paper: normalised makespan relative to the best observed schedule per instance, plus token cost. Code (`dsbx.Eval.Metrics.evaluate_trajectory`): makespan, flow time, tardiness, WIP, utilisation, and stability metrics. |
| Baselines | 24 composite dispatching rules (8 sequencing × 3 machine-assignment) plus metaheuristics, all LLM-free. Paper headline: best heuristic gap 1.11 %, LLMs 1.01–1.93 %. Their numbers, not re-run. |
| Runnable here? | Not without installing packages, which H1 owns. Problems: `dsbx` declares Python 3.9–3.12 (this venv is 3.14); its dependency `adamod` pulls in PyTorch; and `dsbx-agent` imports the Unix-only `resource` module, so the CLI cannot start on Windows. The Python API (`DynaSchedEnv`, `evaluate_trajectory`) does not import that module. |

**Decision.** No adapter tonight:
- the official evaluator lives in a package we may not install;
- re-implementing their event simulator would not be "official metric code unchanged".

To do it properly:
1. H1 installs `dsbx` in a separate Python ≤ 3.12 venv, without torch if `adamod` can be skipped.
2. We run their PDR baselines on DynaSched-Subset through `evaluate_trajectory`.
3. We wrap CriticalPath as a `dsbx` agent.
