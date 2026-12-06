# Public benchmarks (P1–P3): what we ran, what we got, what is pending

All numbers below were measured on 6 Dec 2026 on this machine. They come from
`results/public/*.json`, which keep one record per item, failures included. **No model API keys were
available, so no LLM was called.** Every number here is from a deterministic, $0 pipeline or from a
diagnostic, and each is labelled as one. LLM baselines (direct, sandbox, and CriticalPath + LLM) are
**pending keys** and go through the harness (`bench/run.py`, owned by wK).

These benchmarks only test the *deterministic* engine side: parsing, constraint handling and
solving. They say nothing about V1/V2/V4, the decision-making under uncertainty (see KICKOFF_v5 §8).

Reproduce (needs network once for the data, then runs offline):

```
C:/dev/cp-venv/Scripts/python.exe -m bench.public.fetch        # pinned revisions -> bench/public/data/ (git-ignored)
C:/dev/cp-venv/Scripts/python.exe -m bench.public.tcp
C:/dev/cp-venv/Scripts/python.exe -m bench.public.natural_plan
C:/dev/cp-venv/Scripts/python.exe -m bench.public.schedbench
C:/dev/cp-venv/Scripts/python.exe -m pytest tests/test_public_bench.py   # offline, inline examples
```

**Harness entry points** (for `bench/run.py`): `bench.public.suites.items(suite, split)` returns
`{id, prompt, gold, meta}` items and `bench.public.suites.score(suite, item, response)` scores a
response. Suites are `p1` (TCP), `p2` (SCHEDBench JSPLib) and `p3` (Natural Plan). Splits are `eval`,
`dev` and `all`. Eval sizes are 100 / 40 / 100.

**Split rule (all three benchmarks).** A seeded held-out subset (seed 0, `common.seeded_subset`) is
fixed in code before any run. All rules, parsers and semantics choices were written by looking only at
the remaining *dev* items. The held-out subset is the headline. Dev and all-items numbers are shown for
reference and labelled as such. No official grading function was changed.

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
- Pending: the same pipeline with an LLM front end (needs keys), plus cost and latency for LLM baselines.

---

## P1: TCP, Temporal Constraint-Based Planning

| | |
| --- | --- |
| Source | https://huggingface.co/datasets/Beanbagdzf/TCP, revision `27bbd54afb88b46b759530417afe85e4e8c69266` |
| Paper | Ding et al., EMNLP 2025 (https://aclanthology.org/2025.emnlp-main.1142/, arXiv 2505.19927) |
| Licence | MIT (dataset card) |
| Data | 600 items: 300 short (hour answers), 300 long (date answers). Each has 2 agents and 3 tasks, a dialogue, a question and a gold answer, **plus structured gold fields**: tasks, durations, dependencies, agent constraints, unavailable day. |
| Official metric | accuracy of the final answer (paper §4.1: "We employ accuracy as evaluation metric"). No scoring script is released and no normalisation is defined. Our `tcp.score_answer` extracts the last `YYYY-MM-DD[ HH:MM]` stamp and requires an exact match: date+time for short items, date for long items. Unparseable answers are wrong. |
| Paper headline | o4-mini 81.39 % overall; GPT-4.1+CoT 57.67 %; random 9.23 % (from the paper, not re-run here) |

**What we ran: the "solver-on-gold-structure" DIAGNOSTIC. This is NOT an end-to-end model score.**
- An exhaustive solver (`tcp.solve_structure`) reads the dataset's *gold structured fields* and
  computes the earliest completion. A real system would first have to extract those fields from the
  dialogue; this skips that step.
- What it measures: (a) whether the structure is enough to reproduce the gold answer, and (b) whether
  our reading of the constraint semantics matches the generator's. The paper does not define the
  semantics formally.
- Semantics variant (contiguous vs. splittable tasks) was chosen on dev: contiguous won, 240/250 vs.
  219/250 on short dev items.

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

**Pending (needs keys):**
- end-to-end LLM accuracy, both direct and CriticalPath + LLM extraction;
- extraction accuracy, i.e. LLM-extracted structure compared with the gold fields.

The adapter (`load`, `split`, `score_answer`) is ready for the harness.

**Limitations.**
- The diagnostic uses gold structure, so it is an upper-bound check of the solver/semantics, not a
  system score.
- Our semantics are inferred, because the generator script is unpublished.
- The answer normaliser is ours, because the paper defines none.

---

## P2: SCHEDBench (JSP family only so far)

| | |
| --- | --- |
| Source | https://huggingface.co/datasets/SCHEDBench/SCHEDBench, revision `ef7824987893b1197affdc53a91bc6866ff3c1d8`, file `SCHEDBench-v1.jsonl` |
| Paper | Sharma & Sharma, Findings of EMNLP 2026, arXiv 2608.00991; generator code at https://github.com/SCHEDBench/SCHEDBench_Datagen (MIT) |
| Licence | CC-BY-4.0 for the natural-language renderings. Original instances (JSPLib, PSPLib, ...) are under their own terms and are not redistributed by the dataset. |
| Data | 1,132 instances: RCPSP-SM 400, RCPSP-MM 300, JSPLib 262, NSPLib 80, INRC 69, ITC 21. Each record has `problem_text`, `prompt_text` (response format) and `bks`. **There is no structured instance**, so feasibility checking means parsing the text. |
| Official metric | feasibility rate; optimality gap (z − z\*)/z\* on feasible outputs only, against the best known solution. These definitions come from the paper as summarised; no 5 % threshold appears in the paper. The "joint feasible ∧ gap ≤ 5 %" figure is KICKOFF_v5's preregistered metric, not the paper's. |
| Official verifier | the paper describes family-specific verifiers. **We did not find them published** (the Datagen repo is a generator). The checker here is ours. |
| Paper headline | best model 55.9 % feasibility (GPT-5.5, full variation), from the paper/project page via a summarised read and **not verified verbatim** |
| Clustering | v1 has **exactly one rendering per source instance** (1,132 unique `source_instance`), so bootstrap clustered by source instance = plain bootstrap. |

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

How to read it:
- The parse → solve → render pipeline makes feasibility trivial.
- Quality is a one-pass dispatching heuristic's: about 28 % above BKS.
- A CP-SAT/OR-Tools back end would cut the gap, but OR-Tools is not in the venv.

**Pending:**
- RCPSP-SM / RCPSP-MM parsers. Their renderings are heavily paraphrased, with interleaved
  precedence and resource sentences.
- ITC / INRC / NSPLib: not planned.
- LLM baselines (needs keys). The `check_jsp` checker and the response format are ready to score
  LLM outputs.
- A stronger exact or CP back end for the gap.

**Limitations.**
- The checker is ours, not the paper's verifier.
- The parser rules were written from a phrasing survey of all 262 JSP texts. That survey looked at
  wording only, never at results or gaps, and no rule was tuned on outcomes.
- The JSP family alone is not the full P2 subset in KICKOFF_v5, which also includes RCPSP-SM and
  RCPSP-MM.
