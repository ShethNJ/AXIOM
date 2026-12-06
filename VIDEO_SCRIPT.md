# Video script (≤ 5:00, target 4:45)

This script follows orchestration/PLAN.md §8. The short video uses acts 1, 2, 3+4, 5, 7 and 8. Act 6
(decision-critical verification) is cut until property 11 exists. Every number below comes from
`python -m cpath.demo --verify` (115/115 PASS at master 5b57b5c) or from the Decision Card rendered by the same
run.

Rules for recording:
- **Every number spoken must be on screen at that moment.** If a number is not on screen, do not say it.
- **Say "synthetic" once on screen and once aloud.** Project Alpha, its companies and its emails are fictional.
- **Act 1 claims no model mistake.** The $40,000 offer is a *trap* (a plausible spend with zero impact), not a
  mistake the model made. The recorded general-model answer chose the same $13,000 plan that
  CriticalPath certifies, in 3 of 3 fresh Claude Opus 5.5 samples. The method and the disclosed deviation are in
  `demo/act1_samples/METHOD.md`. The act shows what that answer does not include: a certificate, the odds of
  landing on time, and the plan that meets the owner's 90% target.
- **Probabilities are "modelled under the stated synthetic uncertainty".** Never say "forecast", "chance in
  reality" or "guaranteed".
- `[SLOT ...]` means the scene cannot be recorded yet. Record it only once the slot is filled and
  `python check.py` is GREEN on the build you record. Otherwise cut the scene.
- Commands are shown for Windows, run from the repo root with the venv active (`python tasks.py setup` first).
  On macOS/Linux use `open` for `start`, `cat` for `type` and `grep` for `findstr`.

Before recording (off camera):
1. `python tasks.py check` must print `CHECK GREEN`.
2. `python -m cpath.demo` writes `out\decision_card.html`.

| # | Time | On screen | Narration (one line) |
| --- | --- | --- | --- |
| 0 | 0:00–0:12 | title: "CriticalPath · Project Alpha · synthetic data" | "Most tools tell you what's late. CriticalPath tells you which late items matter, which fix is worth paying for, and proves each answer." |

## Act 1: the $40k trap: same answer, no proof, no odds (0:12–1:05)

| # | Time | On screen | Narration (one line) |
| --- | --- | --- | --- |
| 1a | 0:12–0:22 | `type demo\act1_prompt.md` (scroll to the six offers and the question) | "Hall 2 must be energized by 12 March 2027. We're about a week late, with six offers on the table: the same data a project manager would have." |
| 1b | 0:22–0:34 | `start out\decision_card.html`, Spend panel: the "Recorded general-model answer" box (quote, model, date, "3/3 samples recommended options 4+5+6 ($13,000)") | "We asked a general model, Claude Opus 5.5, three times in fresh sessions. Each time it picked options 4, 5 and 6 for $13,000, and that's the right plan." |
| 1c | 0:34–0:44 | Spend panel: "Same lever set as the certified" plan; the L-UPS-AIR row: $40,000, 0 days, ZERO-IMPACT ✓ certified | "The trap is the $40,000 UPS air freight: it sounds like buying time, but it gains 0 days. CriticalPath proves that with a certificate any checker can re-run, and the model's answer agreed." |
| 1d | 0:44–0:55 | Risk panel: row "Deterministically feasible plan … $13,000 … 32.0%" | "What the answer can't tell you: under the stated uncertainty, that plan lands on time only 32% of the time, as modelled." |
| 1e | 0:55–1:05 | Risk panel: row "Reliable at target (validated) … $59,500 … 94.4%" | "The owner wants 90%. The cheapest plan that clears it, with a validated lower bound of 94.4%, costs $59,500." |

## Act 2: diagnosis with a proof (1:05–1:45)

| # | Time | On screen | Narration (one line) |
| --- | --- | --- | --- |
| 2a | 1:05–1:15 | Status panel: required 12 March 2027 (day 95), earliest 19 March 2027 (day 102) | "Earliest energization is 19 March against 12 March: 7 days late, driven by the switchgear shop drawings." |
| 2b | 1:15–1:28 | Why panel: binding chain with email quotes; "13-edge cycle, total -7" | "The proof is a 13-edge cycle that adds up to minus 7, and every edge quotes the email it came from." |
| 2c | 1:28–1:45 | `python examples\mcp_client.py` (highlight the `verify_certificate` lines: one passed true, the forged one passed false) | "Another agent calls us over MCP and hands the certificate to an independent checker. It passes; change one number and it's rejected." |

## Acts 3+4: ask before you spend, and keep the option open (1:45–2:40)

| # | Time | On screen | Narration (one line) |
| --- | --- | --- | --- |
| 3a | 1:45–2:00 | Ask panel, don't-chase list: Q-UPS-ETA "no answer changes the plan · no_flip · 15.0" | "The UPS ship date is uncertain, but even in the worst case it keeps 15 days of float. No answer changes the plan, so don't chase it." |
| 3b | 2:00–2:15 | Ask panel: "Recommended now RESERVE+ASK · ask Q-XFMR-WITNESS · hold L-XFMR-EXPRESS · expected cost $48,620 · saves $7,654" | "The transformer witness test is worth asking for, but the express offer ends before the answer arrives." |
| 3c | 2:15–2:40 | Reserve panel: compare row; "Acting now costs $56,274" | "So it holds the offer and asks: $48,620 expected, against $56,274 for acting now. That saves $7,654, all under the stated synthetic uncertainty." |

## Act 5: risk-aware recovery, judge mode (2:40–3:20)

| # | Time | On screen | Narration (one line) |
| --- | --- | --- | --- |
| 5a | 2:40–2:55 | Risk panel: frontier; the three plan rows (no levers, $13,000, $59,500) | "Cost against reliability: the cheap plan works on paper but is fragile. The reliable one pays for switchgear air freight and the transformer express." |
| 5b | 2:55–3:20 | `python -m cpath.demo --verify \| findstr /C:"prop 12"` | "Raise the target to 91% on the same samples. A three-lever set that looked good on the search samples fails validation with a lower bound of 0.8992, so it's shown as 'not accepted'." |

Notes for 5b:
- **Do not say "$66,000" unless it is on screen.** The verify line prints the set's lever ids (L-SWGR-OT,
  L-SWGR-AIR, L-XFMR-EXPRESS) but not its cost, which is $18,000 + $26,000 + $22,000 = $66,000 (DEMO_SPEC lever
  table). Show that table next to the line if you want to say the cost.
- The line prints "search estimate 0.9125, validation estimate 0.9056, LCB 0.8992" (master 5b57b5c). The estimate
  that reached 0.91 is the search-sample one; re-read the line on the build you record before saying a number.
- At 0.91 the $59,500 plan is still accepted (lower bound 0.9439). So the "not accepted" set is a costlier
  alternative, not the cheapest plan failing.
- `[SLOT: a judge-mode control in the card that shows the not-accepted row with its cost would replace this
  terminal shot]`

## Act 7: Kaya's job, word for word, over days (3:20–4:15)

| # | Time | On screen | Narration (one line) |
| --- | --- | --- | --- |
| 7a | 3:20–3:32 | Act panel: chased 7; put energization at risk 3 | "Kaya's job, word for word: 'Chase every submittal more than a week late.' It chases all 7, as told, and flags the 3 that put energization at risk." |
| 7b | 3:32–3:40 | Act panel: "4 of the 7 chases cannot change the plan … Recommendation only" | "The other 4 can't change the plan. It says so as a recommendation, and still does what it was told." |
| 7c | 3:40–3:52 | `python -m cpath.demo --scene days --crash-at 9` (first "waiting for approval of plan …" line) | "Nothing is sent until a human approves this exact plan. In this scripted demo the approval is a simulated human, and it is labelled that way." |
| 7d | 3:52–4:03 | same output: "STALE approval(s) invalidated" | "Before anything goes out, a vendor email (scripted, synthetic) changes the plan, so the old approval goes stale and is never used." |
| 7e | 4:03–4:15 | same output: "KILLED at step 9", "resumed at step 10", "outbox: 7 messages, 0 duplicates" | "After the new approval we kill the process mid-send. It resumes from its saved state: 7 emails, no duplicates." |

## Act 8: evidence and how to check us (4:15–4:45)

| # | Time | On screen | Narration (one line) |
| --- | --- | --- | --- |
| 8a | 4:15–4:27 | `python -m cpath.demo --verify` (scroll to `DEMO-VERIFY PASS (115/115 passed)`; highlight the three `independent oracle` / `oracle's exact` lines) | "Every number you saw is recomputed from the source data: 115 of 115 checks pass. The delay, the cheapest plan and the on-time odds are also cross-checked against an independent oracle." |
| 8b | 4:27–4:37 | README "Results": the model table from `results/cli_runs/summary.json` | "On held-out benchmarks, frontier models tie the engine. On calendar scheduling the engine scores 28 of 30, and so does Claude Opus 5.5. On our diagnosis and recovery samples every system scores 20 of 20. Where the engine is measurably better is against its own greedy and no-question ablations." |
| 8c | 4:37–4:45 | README "Kaya's requirements" table; `examples\mcp_config.json` | "It's an MCP server Amber can call. The data is synthetic, the demo makes no model calls, and the limits are written down in LIMITATIONS.md." |

## Cut list (if over time)

Cut in this order: 8b, 5a, 1a, 7b, 3a. Never cut:
- 1c–1e (the act-1 point);
- 2b–2c (the proof);
- 7d–7e (stale approval and restart).
