# SCHEDBench v2 evaluation protocol (OPT wave, wOPT-C)

Status: **pre-registered**. This file is committed before any v2 engine run on the held-out split. Only H1 authorises
the held-out run; the runner refuses without `--authorised-by` and refuses when this file is uncommitted or modified.

| What | Where |
| --- | --- |
| Split manifest (sealed) | `bench/public/data/schedbench_v2/splits_v2.json` |
| Seal | `bench/public/data/schedbench_v2/splits_v2.sha256` = `4a9377aa60dd6d146ed1c78fe7311cc48ca6c8cf29692d74960dcf4f8d8058b9` |
| Held-out id list sha256 | `d2e933a3cfae096864dd68aace964d74ed37f79defe3c46d37b2e839db0082c7` (sha256 of the ids joined by `\n`) |
| Seal commit | `f55e20b` (manifest + seal only; committed before this protocol and before any v2 engine run) |
| Runner | `bench/public/schedbench_v2.py` |
| Tests | `tests/test_schedbench_v2.py` |
| Release | HF `SCHEDBench/SCHEDBench` @ `ef7824987893b1197affdc53a91bc6866ff3c1d8`, `SCHEDBench-v1.jsonl` |

Commit references are git hashes, never hand-typed times (SCIENTIFIC_REVIEW SCI-12).

---

## 1. What the release contains (evidence)

### 1.1 Fields: there is no structured instance

Every one of the 1,132 records has exactly these seven keys: `instance_id`, `source_family`, `source_instance`,
`problem_text`, `prompt_text`, `bks`, `difficulty`. This was checked offline on the downloaded file.

- No durations, machines, precedence lists or resource tables are present in a structured form.
- The dataset README says so: "we do not redistribute the original canonical source instance matrices; released
  here is the natural-language renderings produced by our verbalization pipeline".
- Every source instance has exactly one rendering: 1,132 unique `source_instance` values, 662/662 in the two
  families used here.

Which rendering is it? The file is named `v1`, but it is the paper's **v4 full-variation** set:
- arXiv 2608.00991v2, line "the full 1,132 instance SCHEDBench evaluation set used in Table 3";
- Table 3 is captioned "Feasibility rate on the SCHEDBench-main evaluation set under full-variation (v4) … n=1132".
- The texts confirm it: themed entity names ("Site Notice to Proceed", "Workload Norwood"), 16 paraphrase templates
  per sentence type, and shuffled constraint order.
- The generator's "v1 plain" variant would use "Activity 1" names (`translate.py`, `generate_plain_payload`).

Source of the paper text: an arXiv HTML copy of 2608.00991v2 that another agent saved to the shared session
scratchpad on 2026-12-07. It is **not pinned** in the repository. Quotes below come from that copy.

### 1.2 Natural-language representation per family

**JSPLib (262 items; job shop, minimise makespan).**
- Generic rules, then a size sentence, sometimes stating the counts ("describes 6 workloads processed on
  6 compute nodes"); our parser checks the stated size wherever it is stated (158/262 items).
- One block per job ("item"), with a themed name. Each block opens with one of several headers ("has a 6-step
  sequence", "requires ordered steps", "For X, use this order", …).
- Steps are written "Step k at/on/uses the <machine> for <d> <unit>", sometimes grouped ("Steps 1-5: …").
- Response format: `<ItemName> step <k>: start=<integer>`, one line per step.
- Every job visits every machine exactly once, which is the JSPLib structure; the parser enforces it.

**RCPSP-SM (400 items; PSPLIB j30/j60/j90/j120, minimise makespan).**
- An intro paragraph: "N real tasks and N+2 total activities", plus the renewable resource names.
- Then shuffled one-sentence constraints of three kinds:
  - resource capacities;
  - activity definitions (duration and only the nonzero per-period demands);
  - precedence sentences.
- Templates come from `structs.json` (16 single-successor and 16 multi-successor precedence templates; read from
  `sm_structs.json`).
- Start and finish milestones are named activities with duration 0.
- Response format: `<ActivityName>: <integer>`, in definition order. The start milestone is at 0 and the finish
  milestone at the makespan.

**RCPSP-MM (300 items; PSPLIB multi-mode).**
- Present in the release.
- The texts follow the same pattern, with mode lines ("With mode 1, X runs for 5 time units, requires … and consumes
  10 units from Operations Budget") and nonrenewable budgets.
- Response format: `<ActivityName>: start=<integer>, mode=<integer>`.
- **Not parsed or scored here.** No parser, no checker, and out of scope for v2.

ITC, INRC and NSPLib (170 items) are out of scope. `detect_family` returns `unknown` for them.

### 1.3 The "missing precedence arcs" finding

**Claim.** In RCPSP-SM, the text can omit precedence arcs of the source instance.

**Evidence 1: generator code** (`SCHEDBench_Datagen` @ `df2c2150`, MIT; local copies in
`bench/public/data/schedbench_datagen/`).
- `build_precedence_sentences` (`src_domains_rcpsp_singlemode_translate.py` lines 480–519) writes one sentence per
  predecessor when paraphrasing is on and the predecessor has ≥ 2 successors. It sets
  `"successor_lower": successor_names[0].lower()` (line 513), i.e. only the FIRST successor.
- `sm_structs.json`: `precedence.multi[0]` (line 153) is `"{predecessor} must finish before {successor_lower} can
  start."`. It is the only multi template that uses `successor_lower` instead of `{successor_list}`.
- So whenever that template is drawn for a multi-successor predecessor, the other successors are dropped.
- The template is identical to `precedence.single[0]` (line 135), so a lossy sentence cannot be told apart from a
  lossless one in the text.
- `rcpsp.LOSSY_TEMPLATE` flags such sentences; 381/400 instances contain at least one ("possibly under-specified").

**Evidence 2: audit on dev + diagnostic items only** (`python -m bench.public.schedbench_v2 audit`).
- Method: an independent minimal CP-SAT model of the PARSED TEXT (not the engine).
- The Datagen BKS code (`src_domains_rcpsp_singlemode_bks.py`, `load_bks_lookup`) reads j30 BKS from `j30opt.sm`,
  so j30 BKS are proven optima.
- If the text were faithful, a proven text optimum could never be below the BKS. A proven text optimum < BKS means
  the text admits schedules the source instance forbids.

Audit run at commit `7ae39b6`: 30 s per item, 8 workers, OR-Tools 9.15.6755. Scope: all 70 j30 items in dev +
diagnostic, and the 45 JSPLib dev + diagnostic items with ≤ 225 operations. No held-out item was touched.

| Set | n | proven text optimum = BKS | proven text optimum < BKS | not proven in 30 s |
| --- | --- | --- | --- | --- |
| j30, no lossy sentence | 9 | **9** | 0 | 0 |
| j30, ≥ 1 lossy sentence | 61 | 54 | **7** | 0 |
| JSPLib, ≤ 225 ops | 45 | **25** | 0 | 20 (every incumbent ≥ BKS and every bound ≤ BKS) |

**The 7 j30 items whose proven text optimum is below the proven source optimum** (all dev):

| Item | Text optimum | BKS | Lossy sentences |
| --- | --- | --- | --- |
| j3019_3 | 67 | 83 | 3 |
| j3015_1 | 44 | 46 | 2 |
| j3017_9 | 45 | 48 | 5 |
| j3015_7 | 40 | 47 | 3 |
| j3016_3 | 35 | 36 | 1 |
| j3014_9 | 44 | 46 | 6 |
| j3019_5 | 45 | 48 | 2 |

How to read it:
- **For these 7 instances the text is a strict relaxation of the source: binding precedence arcs are missing.** The
  BKS values are proven optima of the source instance.
- On the 9 unflagged j30 items, the text optimum equals the source optimum in every case. That is consistent with
  (a) the parser being faithful and (b) the omission coming only from the flagged template.
- On the other 54 flagged items, the dropped arcs, if any, do not change the optimum.
- JSPLib: no evidence of loss. On 25 instances the proven text optimum equals the BKS. On the remaining 20, no
  CP-SAT bound or incumbent contradicts the BKS.

**RCPSP-MM.** 251/300 MM texts contain a sentence of the same shape ("X must finish before y can start"), 627 in
total. The MM generator code is not available offline, so whether MM drops arcs the same way is **likely but
unverified**. MM is out of scope.

**Not verifiable offline at the arc level.**
- The canonical PSPLIB `.sm` files are not present: `bench/public/data/psplib/` is empty.
- BENCHMARKS.md records that the PSPLIB download URL returned 404 on 2026-12-06.
- We did not download anything (no network without H1's permission).
- So we cannot list the dropped arcs per instance or compare arc counts with the source. The evidence above is the
  generator code plus the optimum-below-proven-optimum argument.
- The paper's appendix A.6 reports a 100-instance faithfulness audit with "zero semantic errors". That is consistent
  with this defect being rare per sentence and undetectable by reading: the lossy sentence reads as a valid single
  precedence.

**JSPLib.**
- No template with this property exists in the JSP rendering.
- The parser's self-checks hold on all 262 items: every job visits every machine once, and the stated size matches
  where stated.
- The audit's JSP rows are above: proven text optimum equal to BKS on instances whose BKS is a proven optimum is
  evidence of a faithful rendering and parse for those instances.

### 1.4 Official evaluator vs our checker

What the release and paper contain:
- The HF release has no verifier. It contains only `README.md` and the JSONL.
- The paper (§4.4) says: "We score model outputs with a parser and family-specific verifier, after minimal
  post-processing removes non-substantive extraneous text, extracting the generated schedule, and verifying
  feasibility of all hard constraints".
- The paper's metrics are feasibility rate, plus the percentage optimality gap (z − z*)/z* × 100 on feasible outputs
  only, reported as mean and median. z* is the BKS from the source library.
- Appendix C4: "Feasibility is verified using OR-Tools CP-SAT (v9.15.6755)".
- The Datagen `src/domains/jssp/problem.py` docstring mentions a "solver, scorer, and verifier". The five Datagen
  files we hold contain no verifier, and we have not fetched more.

**We have not found a published official verifier.** `schedbench.check_jsp` and `rcpsp.check` are OUR checkers.
The differences we know of:

| # | Topic | Official (as described in the paper) | Ours (`check_jsp`, `rcpsp.check`, `score_text`) | Direction of bias |
| --- | --- | --- | --- | --- |
| D1 | Instance checked against | presumably the canonical source structure | the PARSED TEXT | RCPSP-SM: lossy text makes ours more lenient (a text-feasible schedule can break a dropped arc). Reported as "text-feasible" with a conservative "verified" column (text-feasible and no lossy sentence). |
| D2 | Extraneous text | removed by "minimal post-processing" | any non-schedule line makes the output infeasible | ours is stricter for model outputs; no effect on engine rows (they emit only schedule lines) |
| D3 | Line order | prompt asks for definition order (SM) / step order | not checked | ours more lenient on format |
| D4 | Name matching | unknown | exact, case-sensitive (JSP item names, SM activity names) | ours possibly stricter |
| D5 | Milestones (SM) | rules in the prompt | start milestone at 0 and finish milestone at the makespan are enforced | same as the stated rules |
| D6 | Resource check | unknown implementation | per-period capacity checked at every start event (exact for step functions) | none expected |
| D7 | Gap | (z − z*)/z* × 100, feasible only, mean and median | `gap()` = (z − z*)/z* as a fraction, feasible only | same definition (fraction vs percent) |
| D8 | "Joint" metric | not in the paper | feasible ∧ gap ≤ 5 % (KICKOFF_v5's pre-registered metric) | ours; labelled as such |
| D9 | Families | six | JSPLib and RCPSP-SM only | scope |
| D10 | Negative or below-BKS gaps | the paper's CP-SAT never beat a BKS on the structured instances (A.7) | possible on lossy RCPSP texts | reported as a count (`below_bks`), never hidden |

### 1.5 What a system may read

- A system may read **`problem_text` and `prompt_text` only**: never `bks`, `source_instance`, `source_family`,
  `difficulty` or `instance_id`.
- It may never read a canonical source file whose contents the text does not contain.
- The family is inferred from the response-format text (`detect_family`). It matches `source_family` on all 1,132
  items (test).
- Best-known solutions are never inputs:
  - the scorer reads `bks` only after the system has returned;
  - `SchedProblem.source` carries only `{"from": "problem_text"}`;
  - per `cpath/engine/opt/model.py` rule 4, warm starts come only from a heuristic the solver ran itself.

---

## 2. Splits (sealed in commit `f55e20b`)

**Strata (source-instance family).** Read from the 662 `source_instance` values before sampling (`instance_family`):
- JSPLib:
  - `abz|dmu|ft|la|orb|swv|yn` + digits use that prefix as the family;
  - `ta<NN>js` → `ta` (Taillard);
  - `tai_j<J>_m<M>_<k>` → `tai` (Da Col & Teppan).
- RCPSP-SM: `j<size><paramset>_<k>.sm` → `j30`, `j60`, `j90`, `j120`.
- Any other name raises an error (fail closed).

**Groups.** The sampling unit is the source instance: every rendering of one source instance falls in one split.
v1 has one rendering per source instance (662/662), so no instance renders twice across splits (test).
- A secondary, coarser cluster, `generator_group`, is used for the sensitivity bootstrap only:
  - RCPSP-SM: the PSPLIB parameter set (`j3013`, 10 instances each, 40 sets);
  - JSPLib: family × size read from the text.

**Diagnostic (80).** The items already used: `schedbench.eval_ids` (seed 0, 40 per family). It equals harness suite
`p2` "heldout" and `bench.cli_models.sched_items()`, and every `results/cli_runs/*/p2/*.json` record is one of them
(test). Their legacy and model results have been seen, so for the new engine they are **diagnostic only**.

**Held-out (240 = 120 JSPLib + 120 RCPSP-SM).** Within each benchmark family:
- quotas are allocated to strata in proportion to the non-diagnostic items, by largest remainder;
- within each stratum, a seeded simple random sample of source-instance groups is drawn:
  `random.Random(f"{seed}:{family}").sample(sorted(names), quota)`, seed `20261207`.
- The seed was fixed before the single draw. There was no re-draw.

**Dev (342).** Everything else. Free for development and tuning.

| Stratum | available (non-diagnostic) | held-out | dev | diagnostic |
| --- | --- | --- | --- | --- |
| abz | 3 | 2 | 1 | 2 |
| dmu | 70 | 38 | 32 | 10 |
| ft | 2 | 1 | 1 | 1 |
| la | 34 | 18 | 16 | 6 |
| orb | 7 | 4 | 3 | 3 |
| swv | 17 | 9 | 8 | 3 |
| ta | 63 | 34 | 29 | 7 |
| tai | 23 | 12 | 11 | 7 |
| yn | 3 | 2 | 1 | 1 |
| **JSPLib** | **222** | **120** | **102** | **40** |
| j30 | 89 | 30 | 59 | 11 |
| j60 | 90 | 30 | 60 | 10 |
| j90 | 90 | 30 | 60 | 10 |
| j120 | 91 | 30 | 61 | 9 |
| **RCPSP-SM** | **360** | **120** | **240** | **40** |

**What "fresh" means here.** The held-out split is fresh for the **v2 engine**: no CP-SAT/engine run, no tuning,
and no result on it existed when it was sealed. It is **not** fresh for the legacy pipeline or the parsers:
- `results/public/schedbench_*.json` already hold legacy-heuristic records for all 262 + 400 items;
- the RCPSP parser rules were written on the old 360-item dev split, which contains all 120 v2 held-out RCPSP-SM
  items;
- the JSP parser rules were written from a wording survey of all 262 JSP texts.

The parsers are frozen: `test_evaluator_source_is_unchanged` pins their source. The legacy row is deterministic and
has no tunable part.

Engine workers (wOPT-A/B) must tune on dev and diagnostic items only. The manifest is public in the repository, so
this rests on their compliance. Every record stores the commit hash, and any engine change after the held-out run
starts is visible in git.

---

## 3. Systems

| Row | Label in records | Reads | Code path |
| --- | --- | --- | --- |
| E2E | `end-to-end engine (text -> parse -> SchedProblem -> dispatch.solve -> render)` | `problem_text`, `prompt_text` | `schedbench_v2.solve_e2e` → `parse_jsp` / `rcpsp.parse` → `jsp_problem` / `rcpsp_problem` → `cpath.engine.opt.dispatch.solve(engine="auto")` → official format |
| Legacy | `legacy heuristic (…), unchanged code path` | `problem_text`, `prompt_text` | `schedbench.solve_text` (GT-MWKR / serial SGS-LFT), the same function as suite `p2` `run_engine` (test) |
| Gold | `structure-on-gold (diagnostic, not end-to-end)` | `source_instance` + canonical PSPLIB `.sm` | `structure_on_gold`. **Not available**: no canonical files offline. JSPLib: not applicable (no loss found). Never pooled with E2E. |

**Pending rule.** Until wOPT-A/B register solvers, `dispatch.solve` returns `unsupported`:
- the E2E row is then **pending** and no number is reported for it;
- if `dispatch` falls back to a registered `heuristic` (no CP-SAT), the records name that solver, and the row is
  reported under the solver's name, not as CP-SAT.

---

## 4. Budgets, workers, seeds, records

- **Budgets** (wall-clock `budget_s` passed to `dispatch.solve`): 1, 5, 30 and 60 s.
- **Primary configuration**: 5 s, 8 workers, seed 0.
- Seeds 1 and 2 at the primary budget measure seed sensitivity.
- The legacy row runs once; it is deterministic and has no budget.
- **Per-item record**: item id, system, row label, status, `proved_optimal`, objective, bound, `gap_proven`, gap vs
  BKS, makespan, feasible, verified, joint, `below_bks`, `time_s`, `wall_s`, budget, workers, seed, solver, engine
  version, warm start, check detail, notes. Provenance: commit, dirty flag, OR-Tools version, registered solvers,
  manifest seal, `authorised_by`.
- **Output**: `results/schedbench_v2/<split>/<system>_b<budget>_w<workers>_s<seed>.jsonl`. Append-only: an existing
  record is never rewritten, and a resumed run skips done items.
- Each held-out configuration is run **once**. A crash may be resumed, and the crash is reported. No configuration is
  re-run to obtain a different number.
- The machine (CPU, core count) is stated with the results.

**Checker changes.**
- Checker semantics may not change. A clear bug fix is the only exception; it is documented here, comes with a
  regression test, and updates the pinned source hash in the same commit.
- Any such fix is applied to every row, including the old ones, which are re-scored as a separate, labelled table.
  The original files are never edited.
- No fix has been made so far.

## 5. Metrics

All on our checker (§1.4), per benchmark family (JSPLib, RCPSP-SM), never pooled across families:

1. parse coverage;
2. feasibility (text-feasible for RCPSP-SM) and, for RCPSP-SM, conservative verified feasibility;
3. **joint** = feasible ∧ gap ≤ 5 % (KICKOFF_v5's metric, labelled as ours);
4. mean and median gap on feasible outputs (the paper's quality metric);
5. proved optimal (for the parsed text);
6. `below_bks` count (RCPSP-SM: evidence of a lossy text, never counted as an improvement);
7. time.

For RCPSP-SM we also report the gap on the clean subset (no lossy sentence).

## 6. Statistics

- **Proportions**: Wilson 95 % intervals (`common.wilson`).
- **Paired vs legacy (same items)**: exact two-sided McNemar on joint, and on feasibility (`mcnemar_exact`).
- **Gap**: mean paired difference (system − legacy) on items where both are feasible.
  - Percentile 95 % CI from a bootstrap clustered by **family** (B = 2000, seed 0). This is primary, as specified by H1.
  - Sensitivity: a bootstrap clustered by **generator group** (`cluster_bootstrap_mean`).
  - RCPSP-SM has only 4 family clusters, so its family-clustered interval is coarse. That is reported, and the
    group-clustered interval (~40 clusters) is shown next to it.
- **Multiplicity**: Holm over the two primary tests (JSPLib, RCPSP-SM) at α = 0.05. Everything else is descriptive.

## 7. Hypotheses and decision rules (fixed now)

**H1 (quality).** At the primary configuration, the E2E row improves joint feasibility+quality over the legacy
heuristic.
- **Supported** for a family if:
  - joint(E2E) > joint(legacy);
  - the exact McNemar p, after Holm, is < 0.05;
  - and the family-clustered 95 % CI of the paired gap difference lies entirely below 0.
- **Partially supported** if only the gap CI lies below 0, or only the McNemar test holds. It is reported as such.
- **Not supported** otherwise. If E2E is worse, the negative result is reported with the same prominence.
- Budgets 1, 30 and 60 s and seeds 1–2 are descriptive: they are reported in full, whatever their direction, and
  never used to replace the primary result.

**H2 (feasibility).** Wherever the text parses, the E2E row returns a schedule that our checker accepts, on 100 % of
parsed items.
- **Hard falsifier**: any E2E schedule with status optimal/feasible that our checker rejects is a bug. H2 then fails
  and the item is listed.
- Items with no incumbent within the budget count as infeasible outputs. They are reported per budget.
- H2 holds at a budget only if their count is 0.

**RCPSP-SM caveat.** "Feasible" means feasible for the text. Claims about the source instance use the verified
column only. `proved_optimal` means optimal for the parsed text. Where the text is lossy, that optimum can lie below
the source BKS. Such items are counted, flagged, and never presented as beating the BKS.

## 8. Diagnostic vs held-out

- Diagnostic-split numbers are labelled "diagnostic (results previously seen)". They are never pooled with held-out
  numbers and never headline a claim.
- Dev numbers are development results.
- Held-out numbers, from one authorised run, are the only basis for H1/H2 claims.
- A structure-on-gold row, if it ever becomes available, is a diagnostic of solver quality on the true structure. It
  is never an end-to-end result.

## 9. Reporting commitments

- Negative and null results are reported, including an E2E row that does not beat legacy, a pending row, or an H2
  failure.
- **The old 80-item results stay reported as they are.** That covers BENCHMARKS.md P2, `results/public/*.json` and
  `results/cli_runs/**`. They are not re-scored in place, re-labelled or replaced. v2 numbers are added as new,
  separately labelled rows.
- Every number in a v2 report must be re-derivable from the JSONL records and `summarise`.

## 10. Procedure

```
python -m bench.public.schedbench_v2 verify-seal
python -m bench.public.schedbench_v2 run --split dev --systems legacy,e2e --budgets 1,5,30,60      # any time
python -m bench.public.schedbench_v2 run --split heldout --systems legacy,e2e --budgets 1,5,30,60 \
       --workers 8 --seeds 0 --authorised-by "<H1 message id/time>"                                # H1 only
python -m bench.public.schedbench_v2 run --split heldout --systems e2e --budgets 5 --seeds 1,2 --authorised-by "…"
python -m bench.public.schedbench_v2 summarise <e2e jsonl> --legacy-jsonl <legacy jsonl>
```

## 11. Limitations

- The checkers are ours. The official verifier is not published, and D1–D4 above may move feasibility either way.
- RCPSP-SM feasibility is feasibility for the text. Dropped arcs cannot be listed without the canonical PSPLIB files.
- The held-out split is fresh for the engine, not for the parsers (§2).
- Family-clustered intervals have few clusters: 9 for JSPLib, 4 for RCPSP-SM.
- The paper is quoted from an unpinned arXiv HTML copy (2608.00991v2).
- RCPSP-MM, ITC, INRC and NSPLib are out of scope.

---

## Amendment 1 (requested by H1; committed before any v2 held-out run)

**Why.** The original protocol (commit `1dd5186`) let the RCPSP-SM rendering defect (§1.3) credit an engine for
nothing. On a lossy text, an exact solver finds schedules shorter than the source optimum. Those score gap < 0 and
count as "joint", which rewards an under-constrained text, not better optimisation. Separately, wOPT-A disclosed that
it had seen solver gaps on 10 held-out JSPLib items during development.

This amendment changes only analysis rules:
- the split, the split seal (`4a9377aa…58b9`, commit `f55e20b`) and the checkers are unchanged, and a test pins all
  three;
- where this amendment conflicts with §§5–7, it takes precedence.

New sealed files (text-derived or declared before any run; no engine output was read to make them):

| File | sha256 | Content |
| --- | --- | --- |
| `data/schedbench_v2/rcpsp_sm_lossy_flags_v2.json` | `ac9d5870f2a6bd2c1808b10cdfdad63d5a5241383a0eab74bc026a5727b5ba5d` | per RCPSP-SM item, the number of lossy-shape sentences in its TEXT (`LOSSY_SHAPE`) |
| `data/schedbench_v2/heldout_exposure_v2.json` | `b1f4e655b31ed51a92f5b7144f96b20fa0b849208ceec71ef29fedbea238c98a` | the 10 exposed held-out JSPLib items + the disclosure, verbatim |

### A1.1 Artifacts are counted and listed

Every scored record gets three fields (`annotate`):
- `below_bks`: makespan < BKS;
- `bks_proven_optimal`: true only for RCPSP-SM j30 (the Datagen BKS code reads `j30opt.sm`); JSPLib and j60–j120
  BKS count as "best known", since their optimality cannot be verified offline;
- `below_proven_optimal`: `below_bks` and `bks_proven_optimal`.

`summarise` lists, per benchmark family:
- the items below BKS ("below best-known");
- the items below a proven-optimal BKS ("below proven optimum"; for RCPSP-SM this certainly means a lossy text);
- the same lists for the legacy row.

Every report shows the counts and the ids.

### A1.2 RCPSP-SM is reported two ways

- **(a) As scored**: our unchanged checker, with "feasible" meaning feasible for the text. All 120 held-out items.
- **(b) Clean-text sensitivity**: only items whose text contains **no** sentence of the lossy shape
  `{predecessor} must finish before {successor_lower} can start.`
  - The shape is detected from the TEXT alone (`lossy_text_lines`). It agrees with the parser's `LOSSY_TEMPLATE`
    count on all 400 RCPSP-SM items (0 disagreements; regression test on the diagnostic items).
  - The subsets were sealed before any run:
    - held-out clean = **6 of 120**: j30 5, j60 1, j90 0, j120 0; ids 52, 285, 847, 864, 936, 1094;
    - dev clean = 12 of 240;
    - diagnostic clean = 1 of 40.
  - The exclusion is conservative: a single-successor sentence in this shape loses nothing, but cannot be told apart
    from a lossy one.

**Consequence, stated now.** With n = 6, (b) cannot support any confirmatory claim. RCPSP-SM optimisation-quality
statements will therefore be **descriptive only**:
- (b) is reported with Wilson intervals and the paired counts;
- (a) is reported with its artifact lists;
- no "CP-SAT improves RCPSP-SM quality" claim will be made from (a).

Feasibility claims on RCPSP-SM use (a) with the wording in A1.4.

### A1.3 The same rules apply to every row

- Legacy and model rows are annotated and summarised by the same functions (`annotate` / `summarise` take any record
  with an `item_id`). Their artifacts and (a)/(b) splits are reported side by side with the engine's.
- The old 80-item model and legacy results stay as reported (§9). If they are ever shown next to v2 numbers, they
  are annotated, not re-scored.

### A1.4 H2 wording

H2 now reads:

> Wherever the text parses, the E2E row returns a schedule that our checker accepts on 100 % of parsed items. For
> RCPSP-SM, "feasible" means **feasible for the text**. The text may be missing precedence constraints of the source
> instance (§1.3), so RCPSP-SM feasibility is not feasibility for the source. The conservative "verified" column
> (text-feasible and no lossy-shape sentence) is reported beside it.

The hard falsifier is unchanged: any returned schedule that our checker rejects.

### A1.5 Tuning rule

- wOPT-A/B tune on **dev and diagnostic only**. H1 reminds them.
- wOPT-D checks that their commits do not reference held-out ids.
- Any further exposure must be disclosed. It is then handled as in A1.6, by an appended amendment, and the split is
  never re-drawn.

### A1.6 Held-out JSPLib items exposed during development

**Disclosure.** H1 relayed it to wOPT-C via SendMessage. wOPT-C received it on 2026-12-07 at 01:16 IST (+0530) and
did not see wOPT-A's original message. H1's relay, verbatim:

> wOPT-A has disclosed that 10 sealed held-out JSPLib items were in its earlier tuning set, chosen before the split
> existed. It saw solver gaps on them while comparing global tabu settings; no per-instance tuning was done. The ids
> are 2, 69, 70, 200, 295, 378, 386, 576, 606 and 712.

All 10 are held-out JSPLib items in the sealed manifest. They are labelled **"exposed to the v2 jobshop engine during
development"** (`exposed_to_engine_dev`):

| Item | Source instance | Family |
| --- | --- | --- |
| schedbench-2 | la36 | la |
| schedbench-69 | dmu59 | dmu |
| schedbench-70 | ta39js | ta |
| schedbench-200 | ta48js | ta |
| schedbench-295 | dmu19 | dmu |
| schedbench-378 | dmu07 | dmu |
| schedbench-386 | ta49js | ta |
| schedbench-576 | ta70js | ta |
| schedbench-606 | ta55js | ta |
| schedbench-712 | dmu39 | dmu |

How the analysis treats them:
- **Primary JSPLib analysis**: the **110 unexposed** held-out JSPLib items (`primary_unexposed` in `summarise`).
- **Secondary**: the full 120, labelled with the exposure.
- The split and the seal are unchanged. The exclusion is a pre-declared analysis rule, not a re-draw.

### A1.7 Revised H1 decision rule (replaces §7 H1 and the Holm clause of §6)

**Primary test.** There is one: JSPLib, on the 110 unexposed held-out items, at the primary configuration (5 s,
8 workers, seed 0), at α = 0.05. With a single primary test, no multiplicity correction is applied.

H1 is **supported** if all three hold:
- joint(E2E) > joint(legacy);
- the exact McNemar p < 0.05;
- the family-clustered 95 % CI of the paired gap difference lies entirely below 0.

H1 is **partially supported** if only one of the two criteria (McNemar, gap CI) holds, and **not supported**
otherwise. A worse E2E row is reported as a negative result with the same prominence.

**Secondary, all descriptive.** The full 120 JSPLib items (exposure disclosed), RCPSP-SM (a) and (b), the other
budgets, and seeds 1–2.

**Artifacts.** A JSPLib makespan below BKS is listed as below best-known and checked by hand, never silently counted
as an improvement. The JSPLib text showed no loss (§1.3), so such a result would most likely point to a checker or
parser fault.

## Amendment 2 (H1, 2026-12-08 01:05 IST; committed before any v2 held-out run)

**Execution environment only. The split, the seals, the checkers, the scorer, the budgets, the workers, the seeds
and the primary test (A1.7) are unchanged.**

1. **Throttling.** This machine EcoQoS-throttles background Python processes, which slows CP-SAT 15-40x: a 5 s
   wall-clock budget buys about 0.3 s of solver work. Every v2 run (dev, diagnostic, held-out) is therefore launched
   through `bench/public/run_unthrottled.py`, which opts the process out of execution-speed throttling
   (`SetProcessInformation(ProcessPowerThrottling)`, process-level, no system setting) and then runs
   `bench.public.schedbench_v2` with its arguments unchanged. Each launch is logged, with whether the opt-out
   applied, to `results/schedbench_v2/_environment.jsonl`. A run whose opt-out did not apply is reported as such.
2. **Engine under test.** The E2E row is master at the commit recorded in each record's provenance: `dispatch.solve`
   with engine "auto" (cpsat-jobshop for job-shop structure, cpsat-rcpsp otherwise; wOPT-A da19376, wOPT-B 7b12085,
   merged at dac1eab). The engines passed wOPT-D's independent verification (OPT-1..7 fixed; 5560 tests GREEN).
3. **Order of runs.** The primary configuration runs first (`--budgets 5 --seeds 0`, legacy and e2e), then budgets
   1, 30 and 60, then seeds 1 and 2 at 5 s. No other heavy job runs on the machine during a held-out run; the load
   is sampled before each run and reported.
4. **No re-runs.** Each (system, budget, seed) file is run once. A crashed or interrupted run is resumed for the
   missing items only (the runner is append-only); nothing already written is re-drawn or overwritten.

## Amendment 3 (H1, 2026-12-08 01:15 IST; deviation at the user's request, written after the stop)

The user asked to "run for 100 problems". The primary run (legacy + e2e, 5 s, 8 workers, seed 0) was stopped at
01:13 with legacy 240/240 and e2e 124/240 done. The analysis covers **the first 100 e2e records in run order**
(the runner's manifest order, fixed before the run, mixing families), paired with legacy on the same 100 items. No
item was chosen, dropped or re-run on the basis of any result. The 24 later e2e records are kept in the file and
not analysed; the remaining 116 items are not run.

Consequences:
- The primary test (A1.7) ran on the **44 unexposed JSPLib items among the first 100**, not 110. Its decision rule
  is unchanged: joint(E2E) > joint(legacy), exact McNemar p < 0.05, and a family-clustered 95% CI of the paired gap
  difference lying entirely below 0. With n = 44 the result is a reduced-sample result and is labelled as such.
- Secondary budgets (1, 30, 60 s) and seeds 1-2 were not run.
- Summary: `results/schedbench_v2/heldout/summary_first100_b5_s0.json` (from `summarise`, unchanged).
- Also recorded: the run's `--authorised-by` text says 01:10 IST, but the run started at 01:04 IST (see
  `_environment.jsonl`); H1 wrote the label with an estimated time.
