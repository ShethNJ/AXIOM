# Run ledger: every benchmark run, with scores, timings, tokens and API-equivalent cost

This file lists every benchmark run in this repository, as of 8 Dec 2026. For each run it gives what was run,
the score, how long it took, how many tokens it used, and what it would have cost at public API list prices. Each
number is labelled as one of:

- **measured**: read from a saved record or transcript;
- **allocated**: measured for a group, then split across suites by item count;
- **estimated**: not recorded, inferred by the method stated next to it.

Read it with `BENCHMARKS.md` (methods, scorers, caveats per benchmark), `results/cli_runs/PLAN.md` (model-run
protocol, amendments 1–7) and `bench/public/SCHEDBENCH_V2_PROTOCOL.md` (SCHEDBench v2 protocol, amendments 1–3).

Machine-readable source for every number here: `results/runs_ledger.json`, produced by
`bench/runs_ledger/aggregate.py` (see "How these numbers were produced" at the end).

---

## 1. Summary

### 1.1 Cost at a glance

**No money was spent.** Every model run went through a subscription CLI: Codex CLI, Antigravity CLI or Claude Code.
Each used plan quota, not a metered API key. The dollar figures are **API-equivalent**: tokens × the public
per-token list price (section 6). They show what the same token volume would cost on a pay-as-you-go API key.
Engine runs are local CPU only and cost $0.

| Group | Runs | Tokens (all kinds) | API-equivalent cost |
| --- | --- | --- | --- |
| Model rows, P1 / P3 / CIB C1 / C3 (4 suites × 3 models, 100 items each) | 12 | ≈ 6.0 M | **$31.30** measured (+ $1.09 if Claude cache writes are 1 h) |
| Model rows, SCHEDBench P2 at medium effort (4 rows × 80 items) | 4 | ≈ 24.1 M | **$202.26** measured (Claude cache writes priced at 5 min) + **$7.78–20.44** estimated for 9 timed-out items with no usage record |
| **All model rows** | **16** | **≈ 30.1 M** | **≈ $241–254** with 5 min cache-write pricing (up to ≈ $272 if every Claude cache write was 1 h) |
| Engine runs (CIB harness, public pipelines, SCHEDBench v2) | many | 0 | $0 (local CPU) |
| Building the system: orchestrator sessions plus 40 development subagents in this project | — | ≈ 800 M, 97 % cache reads | ≈ $347 (5 min cache writes) to $403 (1 h), measured from transcripts |

### 1.2 Headline scores

These are taken from the tables below.

| Benchmark (held-out) | CriticalPath engine | Best model row |
| --- | --- | --- |
| SCHEDBench v2 JSPLib primary, 44 unexposed items, 5 s | **27/44 joint** (legacy engine 2/44; McNemar p = 6e-8) | no model run on v2 |
| SCHEDBench P2, old 80 items (= v2 diagnostic split), 5 s | **59/80 joint, 80/80 feasible** (diagnostic: items were visible during development) | Gemini 4 Neon medium 34/80; Opus 5.5 medium via Claude Code 28/80 |
| P3 Natural Plan calendar, 30 | 28/30 (template parser, no LLM) | Opus 5.5 28/30 |
| P1 TCP, 30 | 21/30 (gold-structure diagnostic, not end-to-end) | Opus 5.5 23/30 |
| CIB C1 / C3, 20 each | 20/20, 20/20 | all three models 20/20 |

---

## 2. Model rows: P1, P3, CIB C1, CIB C3 (6 Dec 2026)

**Protocol** (`results/cli_runs/PLAN.md`, amendments 1–5):
- The same 30 (P1, P3) or 20 (C1, C3) held-out items for every model: `results/cli_runs/sample.json`.
- One attempt per item; official prompt plus one no-tools guard line.
- Records are in `results/cli_runs/{codex,agy,claude}/<suite>/`, and the scores in `results/cli_runs/summary.json`.

### 2.1 Scores

"Post hoc" is Amendment 3's format-normalised diagnostic. It is shown next to the pre-registered score and does
not replace it.

| Suite | n | GPT-6.2-Astra xhigh (Codex CLI) | Gemini 4 Neon xhigh (Antigravity CLI) | Claude Opus 5.5 (Claude Code subagents) |
| --- | --- | --- | --- | --- |
| P3 official | 30 | 6/30 (20.0 %) [9.5, 37.3] | 27/30 (90.0 %) [74.4, 96.5] | 28/30 (93.3 %) [78.7, 98.2] |
| P3 post hoc | 30 | 28/30 | 27/30 | 28/30 |
| P1 official (pre-registered extractor) | 30 | 1/30 (3.3 %) [0.6, 16.7] | 19/30 (63.3 %) [45.5, 78.1] | 23/30 (76.7 %) [59.1, 88.2] |
| P1 post hoc (date-aware extractor) | 30 | 12/30 | 20/30 | 25/30 |
| CIB C1 | 20 | 20/20 | 20/20 | 20/20 |
| CIB C3 | 20 | 20/20 | 20/20 | 20/20 |

Brackets are Wilson 95 % intervals.

### 2.2 Timings (measured unless marked)

Latency is per item, wall clock in seconds, as recorded by the CLI wrapper. The run window is the first start to
the last start in IST (+05:30); several items ran concurrently.

| Row / suite | Mean | Median | p90 | Max | Sum of item latencies | Run window (6 Dec) |
| --- | --- | --- | --- | --- | --- | --- |
| Astra / P3 | 8.3 | 8.2 | 9.2 | 10.2 | 248 | 22:46:52–22:47:27 |
| Astra / P1 | 19.2 | 17.1 | 31.1 | 37.6 | 577 | 22:47:31–22:49:04 |
| Astra / C1 | 9.6 | 9.4 | 10.9 | 11.7 | 191 | 22:49:05–22:49:36 |
| Astra / C3 | 10.1 | 10.1 | 11.0 | 12.3 | 201 | 22:49:38–22:50:08 |
| Neon xhigh / P3 | 34.7 | 26.9 | 43.7 | 190.1 | 1,042 | 22:46:52–22:49:12 |
| Neon xhigh / P1 | 266.0 | 193.3 | 661.1 | 891.7 | 7,979 | 22:49:16–23:10:03 |
| Neon xhigh / C1 | 45.0 | 40.4 | 62.1 | 82.4 | 899 | 23:10:51–23:14:06 |
| Neon xhigh / C3 | 85.5 | 82.2 | 115.4 | 135.4 | 1,709 | 23:14:12–23:18:19 |
| Opus 5.5 / all four suites | — | — | — | — | ≈ 487 s of subagent time (measured per batch) | 22:47:32–≈22:52 |

**Opus 5.5 row timing.** The Claude row answered in **batches**, not per item: four batches of 25, then a second
round of four batches of 5–7 (`results/cli_runs/claude_batches*/`). No per-item latency exists. Measured batch
durations are 56.6, 79.9, 115.6, 41.3, 61.5, 45.9, 58.6 and 27.8 s. **Estimated** per-item time, from batch time
split by item count:
- P3 ≈ 2.4 s;
- P1 ≈ 6.2 s;
- C1 ≈ 3.9 s;
- C3 ≈ 7.6 s.

### 2.3 Tokens and API-equivalent cost

Token sources:
- **Codex:** `input_tokens` includes `cached_input_tokens`, and `output_tokens` includes reasoning. Most of each
  item's ~20 k input is the Codex harness prompt, which is served from cache.
- **Antigravity:** `output_tokens` includes thinking. `cache_read_tokens` is separate from `input_tokens`.
- **Claude:** tokens come from the subagent transcripts, one per batch. They are **allocated** to suites by item
  count.
  - Second-round batches re-sent 17 C3 and 9 P1 items, so their tokens are included.
  - Cache writes are priced at the 5 min rate; the 1 h rate is in brackets.

| Row / suite | Input (of which cached) | Output (of which reasoning) | Cost | Cost per item | Cost per correct |
| --- | --- | --- | --- | --- | --- |
| Astra / P3 | 648,367 (360,320) | 759 (268) | $2.48 | $0.083 | $0.41 |
| Astra / P1 | 611,416 (488,064) | 12,917 (9,154) | $1.70 | $0.057 | $1.70 |
| Astra / C1 | 420,630 (356,480) | 1,969 (1,199) | $0.73 | $0.037 | $0.037 |
| Astra / C3 | 425,295 (363,648) | 2,275 (1,707) | $0.73 | $0.036 | $0.036 |
| **Astra total** | **2.11 M** | **17.9 k** | **$5.64** | | |
| Neon xhigh / P3 | 244,760 + 129,865 cache-read | 95,584 (94,932) | $2.19 | $0.073 | $0.081 |
| Neon xhigh / P1 | 95,530 + 230,033 | 975,388 (955,047) | $14.95 | $0.498 | $0.79 |
| Neon xhigh / C1 | 51,988 + 180,117 | 107,325 (106,394) | $1.79 | $0.090 | $0.090 |
| Neon xhigh / C3 | 44,290 + 193,137 | 229,415 (228,875) | $3.60 | $0.180 | $0.180 |
| **Neon xhigh total** | **0.44 M + 0.73 M cache-read** | **1.41 M** | **$22.54** | | |
| Opus 5.5 / P3 (allocated) | 9 + 216,449 cache-read + 92,467 cache-write | 8,606 | $0.68 ($0.96) | $0.023 | $0.024 |
| Opus 5.5 / P1 (allocated) | 17 + 277,742 + 100,620 | 20,987 | $0.98 ($1.28) | $0.033 | $0.043 |
| Opus 5.5 / C1 (allocated) | 7 + 147,010 + 49,050 | 9,169 | $0.46 ($0.61) | $0.023 | $0.023 |
| Opus 5.5 / C3 (allocated) | 21 + 331,937 + 120,768 | 16,862 | $1.01 ($1.37) | $0.050 | $0.050 |
| **Opus 5.5 total** | **1.26 M** (0.97 M cache-read, 0.36 M cache-write) | **55.6 k** | **$3.12 ($4.21)** | | |

**Reading the cost columns:**
- Batching makes the Opus row cheap per item: one prompt prefix is shared by up to 25 items. This is also why the
  row is not like-for-like with the per-item CLI rows (BENCHMARKS.md, SCI-4).
- Gemini 4 Neon at xhigh spends most of its cost on thinking tokens: 955 k on 30 P1 items.
- Astra at xhigh writes very little output on these suites; its cost is mostly the cached harness prompt.

---

## 3. Model rows: SCHEDBench P2, medium effort (6–8 Dec 2026)

**Protocol:** `results/cli_runs/PLAN.md`, amendments 4–7 and the addendum.
- Items: the 80 old P2 held-out items (40 JSPLib + 40 RCPSP-SM). These are the same items as the SCHEDBench v2
  diagnostic split.
- "Correct" means feasible under our checker **and** gap to BKS ≤ 5 %.
- A vendor quota stop is **not attempted** (Amendment 6).
- The Claude Code row ran one fresh subagent per item with a 900 s limit. Classifier stops count as failures
  (Amendment 7 and addendum).
- Records: `results/cli_runs/<tag>/p2/`. Scores: `results/cli_runs/summary_schedbench.json`.

### 3.1 Scores

| Row | Attempted | Correct | Wilson 95 % | Feasible | JSPLib / RCPSP-SM correct | Mean gap (feasible) | Status breakdown |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **CriticalPath engine, 5 s** (v2 diagnostic run, section 4.2) | 80 | **59/80 (73.8 %)** | — | **80/80** | 25 / 34 | 3.6 % | 80 ok |
| Gemini 4 Neon medium (Antigravity CLI) | 80 | **34/80 (42.5 %)** | [32.3, 53.4] | 76 | 6 / 28 | 39.0 % | 79 ok, 1 timeout |
| Claude Opus 5.5 medium (Claude Code subagents) | 80 | **28/80 (35.0 %)** | [25.5, 45.9] | 48 | 2 / 26 | 66.6 % | 68 ok, 10 timeout, 2 classifier stop |
| criticalpath-v5 legacy engine (one-pass heuristics) | 80 | 26/80 (32.5 %) | [23.2, 43.4] | 80 | 7 / 19 | 17.7 % | 80 ok |
| Claude Opus 5.5 medium (Antigravity CLI) | 48 | 13/48 (27.1 %) | [16.6, 41.0] | 19 | — | 90.6 % | 40 ok, 8 timeout, **32 quota stop (not attempted)** |
| GPT-6.2-Sol medium (Codex CLI) | 6 | 4/6 (66.7 %) | [30.0, 90.3] | 4 | — | −2.7 % | 6 ok, 6 quota stop, **68 never sent** |

Notes:
- **Opus via Claude Code, item 822.** It answered at 987 s, past the 900 s limit, so it is scored as a timeout. Its
  late answer would have scored correct (gap 0.8 %), which would make 29/80. The answer is kept outside the
  results tree; it was not scored.
- **Opus via Claude Code, timeouts and classifier stops.** Of the 10 timeouts, 9 were stopped at the limit. Items
  107 and 1092 ended on a classifier stop and count as failures.
- **Codex Sol and Opus via Antigravity are incomplete.** Vendor quota ran out. Their numbers are on 6 and 48 items
  and are not comparable to the full-80 rows. Re-running the remaining items needs user approval; none has been
  given.
- **The engine row's items are not held-out.** Those items were visible during engine development. The engine's
  clean held-out numbers are in section 4.1.

### 3.2 Timings (measured)

Per-item wall clock, in seconds:
- **Codex and Antigravity rows:** wrapper `latency_s`, over items that returned. Timed-out items ran to the 900 s
  limit.
- **Claude Code row:** first to last event in each subagent transcript. Killed subagents were stopped up to
  ~190 s after the 900 s mark, so some timeout durations exceed 900 s.

| Row | Mean | Median | p90 | Max | Sum | Run window (IST) |
| --- | --- | --- | --- | --- | --- | --- |
| Gemini 4 Neon medium | 358.8 | 337.6 | 566.6 | 834.7 | 28,345 s (7.9 h of model time) | 6 Dec 23:07:56 → 7 Dec ≈01:09 (≈2 h) |
| Opus 5.5 medium, Claude Code: all 80 | 411.7 | 310.5 | 1,020.3 | 1,092.3 | 32,938 s (9.1 h) | 8 Dec 01:53:32 → 02:15:38 (22 min; up to 64 subagents at once) |
| … correct items (28) | 256.0 | 189.7 | 600.9 | 728.5 | 7,167 | |
| … answered wrong or infeasible (40) | 338.4 | 300.6 | 623.6 | 844.5 | 13,536 | |
| … timeouts (10) | 1,045.8 | 1,020.8 | 1,092.1 | 1,092.3 | 10,458 | |
| … classifier stops (2) | 888.4 | — | — | 900.5 | 1,777 | |
| Opus 5.5 medium, Antigravity (40 returned) | 320.5 | 267.5 | 659.3 | 889.8 | 12,819 s | 6 Dec 23:07:57 → 7 Dec 00:31:09 (quota stop) |
| GPT-6.2-Sol medium (6 returned) | 74.2 | 63.0 | 72.5 | 171.2 | 445 s | 6 Dec 23:07:56 → 23:13:52 (quota stop) |
| CriticalPath engine (5 s budget, 8 workers) | 3.1 | 3.5 | 5.7 | 6.7 | 251 s | 8 Dec, one sequential pass |

### 3.3 Tokens and API-equivalent cost

| Row | Input | Cache read | Cache write | Output (of which thinking) | Cost, measured | Estimated additions | Cost per correct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Gemini 4 Neon medium | 799,567 | 559,056 | n/a | 4,276,256 (3,972,572) | **$66.63** | 1 timeout, no usage: +$0.84–1.95 | $1.96 |
| Opus 5.5 medium, Claude Code | 470 | 6,454,619 | 5,703,279 | 3,541,302 | **$100.64** (5 min writes) / $117.75 (1 h) | none: every item has a transcript | $3.59 |
| … correct (28) | 168 | 2,114,621 | 1,687,129 | 868,052 | $26.22 | | |
| … wrong or infeasible (40) | 256 | 3,860,058 | 3,591,617 | 1,854,892 | $55.83 | | |
| … timeouts (10) | 34 | 369,139 | 299,518 | 620,701 | $13.99 | | |
| … classifier stops (2) | 12 | 110,801 | 125,015 | 197,657 | $4.60 | | |
| Opus 5.5 medium, Antigravity | 667,330 | 355,640 | not reported | 1,597,549 | **$34.69** | 8 timeouts, no usage: +$6.94–18.49 | $2.67 |
| GPT-6.2-Sol medium | 156,815 (93,184 cached) | — | 0 | 16,561 (14,747) | **$0.30** | quota stops used no tokens | $0.076 |
| CriticalPath engine | 0 | 0 | 0 | 0 | **$0** | | $0 |

How the "estimated additions" were computed: the vendor CLI wrote no usage for items it killed at 900 s.
- **Lower bound:** that row's mean tokens per returned item. Opus: 16.7 k input, 8.9 k cache read, 39.9 k output.
  Gemini: 10.1 k input, 7.1 k cache read, 54.1 k output.
- **Upper bound:** the row's measured output rate × 900 s, capped at 128 k. Opus: 124.6 tok/s → 112 k output.
  Gemini: 150.9 tok/s → 128 k output.

Other observations:
- **Opus via Claude Code:** median 35.6 k output tokens per item. At least 2 timed-out items reached the 128 k output cap.
  Input is mostly the Claude Code harness prompt and tool definitions, re-read from cache on every turn (2.9 API
  calls per item on average). A bare API call would cost less.
- **Projected full-80 cost** at the measured rate per attempted item:
  - GPT-6.2-Sol ≈ $4.03 (80 × $0.050);
  - Opus via Antigravity ≈ $69.4 (80 × $0.867 per returned item).

  These are projections, not runs.

---

## 4. Engine runs: SCHEDBench v2 (CP-SAT engine, 7–8 Dec 2026)

**Protocol:** `bench/public/SCHEDBENCH_V2_PROTOCOL.md`.
- Sealed split; manifest sha `4a9377aa…58b9`.
- Held-out 240 = 120 JSPLib + 120 RCPSP-SM. Dev 342. The diagnostic split is the old 80.
- Engine: text → parse → `SchedProblem` → `cpath.engine.opt.dispatch.solve` → render, with a 5 s budget, 8 workers
  and seed 0.
- Runs were launched through `bench/public/run_unthrottled.py`, which opts the process out of Windows EcoQoS
  throttling (Amendment 2).
- OR-Tools 9.15.6755 on 16 cores / 24 logical.
- No API tokens.

Records: `results/schedbench_v2/<split>/*.jsonl`. Summaries: `summary_first100_b5_s0.json` and
`summary_b5_s0.json`.

### 4.1 Held-out primary run: first 100 of 240 (Amendment 3)

Stopped at the user's request; the first 100 items in run order are analysed. The file holds 124 lines, and lines
101–124 are not analysed.

| | e2e engine (5 s) | Legacy engine (same 100) |
| --- | --- | --- |
| JSPLib joint (feasible ∧ gap ≤ 5 %) | **28/51** | 2/51 |
| **JSPLib primary: 44 unexposed items** | **27/44** | 2/44 |
| McNemar (primary) | p = 5.96e-8 | |
| Mean gap difference (primary), cluster bootstrap 95 % | −0.218 [−0.245, −0.177] | |
| RCPSP-SM joint (descriptive only, Amendment 1) | 41/49 | 29/49 |
| Feasible | **100/100** | 100/100 |
| Proved optimal | 49 (34 RCPSP-SM) | 0 |
| Below-BKS flags | 0 JSPLib; 5 RCPSP-SM (text-rendering artifacts) | |
| Mean gap, all feasible | 4.7 % | — |
| Wall clock per item, mean / median / max | 3.1 / 5.0 / 6.5 s | 0.3 / 0.1 / 1.4 s |
| Total wall clock (100 items) | 312 s; solver time 285 s | |

**Full legacy held-out run** (all 240): 83/240 joint (JSPLib 10/120, RCPSP-SM 73/120), 240/240 feasible, mean gap
17.0 %. It took 60 s in total, mean 0.25 s per item.

### 4.2 Diagnostic run: old 80 (items visible during development)

| | e2e engine (5 s) | Legacy engine |
| --- | --- | --- |
| Joint | **59/80** (JSPLib 25/40, RCPSP-SM 34/40) | 26/80 (JSPLib 7/40, RCPSP-SM 19/40) |
| Feasible | 80/80 | 80/80 |
| Proved optimal | 42 | 0 |
| Mean gap | 3.6 % | 17.7 % |
| Below-BKS | 3 (items 388, 1024, 1050) | 2 |
| Wall clock per item, mean / median / p90 / max | 3.1 / 3.5 / 5.7 / 6.7 s | 0.3 / 0.1 / 0.9 / 1.7 s |
| Total wall clock | 251 s (solver 226 s) | 23 s |

### 4.3 Worker diagnostic runs (reported in merge commits; dev or diagnostic items only)

| Worker | Run | Result | Source |
| --- | --- | --- | --- |
| wOPT-A (job shop) | JSPLib diagnostic 40, 60 s budget | 37/40 joint (30/40 at 10 s), mean gap 2.05 %, 16 proved optimal; the legacy engine got 7/40 | merge `dac1eab` |
| wOPT-B (RCPSP) | RCPSP-SM diagnostic 40, 60 s | 40/40 feasible, 32 proved optimal, mean gap 0.46 % | merge `703796c` |
| wOPT-B | construction projects | 300 projects, 0 failures | merge `703796c` |
| wOPT-D (verifier) | adversarial OPT suite across every engine | 2,058 passed; defects OPT-1…OPT-7 found and all fixed | merges `aaef065`, `703796c` |
| Gate | full test suite + demo | 5,560 passed; demo 115/115 | merge `dac1eab` |

Each 60 s configuration took about 40 min of wall clock (40 items × 60 s budget). wOPT-A also ran a 10 s
configuration (≈ 7 min). These times are **estimated** from budget × items; per-item wall times were not
committed. API cost: $0.

**Not run:**
- the remaining 140 held-out items;
- the secondary budgets (1 s, 30 s) and extra seeds;
- E's ~4 h timing study.

---

## 5. Engine runs: CIB harness and public pipelines (6 Dec 2026)

These are deterministic engine and baseline runs: no LLM, $0. Records are in `results/runs/*/records.jsonl` and the
report in `results/runs/_report_floorfix/` (`leaderboard.md`, `summary.json`). Latency is per item, in ms.

| Suite (held-out) | n | criticalpath-v5 | Wilson 95 % | Mean / median latency | Best baseline or ablation |
| --- | --- | --- | --- | --- | --- |
| C1 temporal diagnosis | 200 | 200/200 | [98.1, 100] | 15.0 / 15 ms | criticalpath-v3 200/200 |
| C2 conflicting evidence | 200 | 200/200 | [98.1, 100] | 40.2 / 42 ms | latest-unquoted 2/200 |
| C3 deterministic recovery | 200 | 200/200 | [98.1, 100] | 58.0 / 59.5 ms | greedy-levers ablation 161/200 |
| C4 calibration | 150 | 141/150 (94.0 %) | [89.0, 96.8] | 21.7 / 21 ms | criticalpath-v3 22/150 |
| C5 act / ask / reserve / wait (VOI) | 150 | 138/150 (92.0 %); mean regret 133.7 [20.9, 332.2] | [86.5, 95.4] | 335 / 268 ms | two-step policy 138/150; greedy one-step 101/150 (regret 269) |
| C6 persistent memory | 100 | 100/100 | [96.3, 100] | 2,758 / 2,636 ms | no-memory ablation 100/100 at 12.9 s |
| C8 verification budget (floor fix) | 150 | 81/150 (54.0 %); regret $68.92 [43.3, 103.3] | [46.0, 61.8] | 158 / 151 ms | verify-nothing 70/150 (regret $289) |
| C7 | — | not scored on held-out | | | |

Public deterministic pipelines (BENCHMARKS.md):

| Pipeline | Held-out | Latency |
| --- | --- | --- |
| P3 template parser | 96/100 | 0.11 ms |
| P1 gold-structure solver | 83/100; 92/100 with the weekday flag | < 2 ms |
| JSPLib one-pass dispatch | 7/40 joint | 7 ms |
| RCPSP-SM SGS | 19/40 joint | 135 ms |

Every pipeline costs $0.

---

## 6. Prices used

Prices are USD per 1 M tokens, standard tier, prompts under the long-context threshold.

| Model | Input | Cached input (read) | Cache write | Output (incl. thinking/reasoning) | Source |
| --- | --- | --- | --- | --- | --- |
| Claude Opus 5.5 | 4.00 | 0.20 | 5.00 (5 min, 1.25×) / 8.00 (1 h, 2×) | 20.00 | Anthropic first-party list price (Claude API reference, cached 2026-11-03) |
| GPT-6.2-Astra | 8.00 | 0.40 | — | 40.00 | third-party price trackers, Nov 2026 ([layer3labs](https://www.layer3labs.io/guides/gpt-6-2-pricing), [apidog](https://apidog.com/blog/gpt-6-2-astra-pricing/)); not checked against OpenAI's page |
| GPT-6.2-Sol | 2.00 | 0.10 | — | 10.00 | same as Astra |
| Gemini 4 Neon | 3.00 | 0.15 | — | 15.00 | third-party price trackers, Nov 2026 ([apidog](https://apidog.com/blog/gemini-4-neon-pricing/), [pricepertoken](https://pricepertoken.com/pricing-page/model/google-gemini-4-neon)); not checked against Google's page |

How each cost was computed:
- **Codex:** (input − cached) × input + cached × cached-read + output × output.
- **Antigravity:** input × input + cache_read × cached-read + output × output.
- **Claude:** input × input + cache_read × cached-read + cache_creation × write + output × output.

---

## 7. Caveats on these numbers

1. **These are API-equivalent costs, not money spent.** The CLIs ran on plan quota, which is where the quota stops
   in section 3 came from.
2. **The model that served each call was not observed.** Model ids and effort levels are as requested.
3. **Agent-harness overhead is counted.** Every row ran inside a vendor agent harness, whose system prompt and tool
   definitions are counted as input. A bare API call with the same prompt would use fewer input tokens. The biggest
   effect is on the Claude Code row (~80 k cache-read tokens per item).
4. **The Claude batch row (section 2) is allocated, not measured per item.** It also is not like-for-like:
   - batched items;
   - file access on the machine;
   - effort label hard-coded "high" (see BENCHMARKS.md, SCI-4).
5. **Claude cache-write pricing is uncertain.** The transcripts do not say whether Claude Code wrote 5 min or 1 h
   cache entries, so both prices are given; the headline uses 5 min.
6. **The Antigravity Opus row reports no cache writes,** so its cost may be understated by up to the write
   premium.
7. **Non-Anthropic prices come from third-party trackers** that agree with each other. Check the vendor pricing
   pages before reusing them for billing.
8. **Build cost covers this project's Claude sessions only.** The figure in section 1.1 comes from the transcripts
   of this project's Claude Code sessions: 5 orchestrator sessions and 40 development subagents.
   - It includes:
     - the five OPT workers;
     - the UI, runtime, harness and review workers;
     - three short "Act-1 sample" subagents.
   - All subagent tokens are priced at Opus rates. One small subagent actually ran on Haiku, so the figure is
     slightly high.
   - Durations of long-idle workers (for example wUI-test, 35 h) are wall clock, not compute.
   - Vendor CLI usage outside the benchmark rows is not included.

---

## 8. How these numbers were produced

1. `bench/runs_ledger/subagent_usage.py <subagents dir> <out.json>` reads the Claude Code subagent transcripts
   (`~/.claude/projects/<project>/<session>/subagents/agent-*.jsonl` plus `.meta.json`). It sums `usage` once per
   API message id and takes duration from the first to the last event timestamp. Transcript text is never copied.
2. `bench/runs_ledger/aggregate.py <subagent usage json> <out.json>` reads:
   - every `results/cli_runs/*/*/*.json` record;
   - the Claude batch files;
   - `results/schedbench_v2/*/*.jsonl`;
   - `results/runs/_report_floorfix/summary.json`.

   It applies the prices in section 6 and writes `results/runs_ledger.json`.
3. The estimates in section 3.3 come from the formulas stated there, applied to the measured per-row means in
   `results/runs_ledger.json`.
