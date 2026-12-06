# Video script (≤ 5:00, target 4:30)

Rules for recording:
- **Every number spoken must be on screen at that moment** and must come from `python -m cpath.demo --verify`
  (DEMO_SPEC). The numbers below are DEMO_SPEC values that `--verify` re-derives today. Do not add any other number.
- **Say "synthetic" once on screen and once aloud.** Project Alpha, its companies and its emails are fictional.
- `[SLOT ...]` marks something that does not exist yet. Record those scenes only once the slot is filled and
  `python check.py` is GREEN on the build you record. Otherwise **cut the scene**; do not narrate around it.
- The act-1 model answer must be the real, unedited reply in `demo/act1_cached.json`. **That file is PENDING. Never
  write, paraphrase or "improve" the answer.** If it is still pending at recording time, cut scene 1b.
- Run everything from a clean terminal at the repo root with the venv active. Font ≥ 18 pt. Windows commands
  shown; on macOS/Linux use `open` instead of `start`.

Before recording (not on camera): `python tasks.py check` must print `CHECK GREEN`.

| # | Time | Command on screen | Narration (one line) |
| --- | --- | --- | --- |
| 0 | 0:00–0:15 | (title card) "CriticalPath · Project Alpha · synthetic data" | "Most tools tell you what's late. CriticalPath tells you which late items matter, which fix is worth paying for, and proves each answer." |

## Act 1: the $40k mistake (0:15–0:55)

| # | Time | Command on screen | Narration (one line) |
| --- | --- | --- | --- |
| 1a | 0:15–0:25 | `type demo\act1_prompt.md` (scroll to the question) | "Hall 2 must be energized by 12 March 2027. We asked a general chat model which of six offers to buy." |
| 1b | 0:25–0:35 | `[SLOT: real recorded model answer, from demo/act1_cached.json — show model name and date as stored. PENDING: cut this scene if still pending]` | `[SLOT: one line quoting only what the stored answer actually says; write it after the answer exists]` |
| 1c | 0:35–0:45 | `python -m cpath.demo` then `start out\decision_card.html` (Spend panel) | "Air-freighting the UPS costs $40,000 and gains 0 days: CriticalPath marks it ZERO-IMPACT." |
| 1d | 0:45–0:55 | (card: Spend panel, ZERO-IMPACT reason; Status panel float row for the UPS chain) | "The UPS chain has 30 days of float, so a faster UPS cannot move energization, and there's a certificate for that too." |

## Act 2: the certificate, and the cheapest fix that works (0:55–1:55)

| # | Time | Command on screen | Narration (one line) |
| --- | --- | --- | --- |
| 2a | 0:55–1:10 | (card: Status + Why panels) | "Earliest energization is day 102 against a required day 95: 7 days late, through the switchgear shop drawings." |
| 2b | 1:10–1:25 | (card: Why panel, certificate chain with email quotes) | "The proof is a cycle of 13 constraints that adds up to minus 7, each edge quoting the email it came from." |
| 2c | 1:25–1:40 | `python examples\mcp_client.py` (highlight the two `verify_certificate` lines) | "Another agent calls us over MCP and hands the certificate to an independent checker: it passes; change one number and it's rejected." |
| 2d | 1:40–1:55 | (card: Spend panel, best plan) | "The cheapest certified recovery is $13,000: expedite both engineer reviews and add a second install crew, back to 12 March." |

Optional line for 2d if time allows (on screen in the Spend panel): "The coordination-study expedite gains 0 days
alone but pays off in combination; the shop-drawing expedite gains 3 days, not 4."

## Act 3: Kaya's job, word for word, over days (1:55–3:05)

| # | Time | Command on screen | Narration (one line) |
| --- | --- | --- | --- |
| 3a | 1:55–2:10 | (card: Act panel) | "Kaya's job, word for word: 'Chase every submittal more than a week late.' It chases all 7, as told." |
| 3b | 2:10–2:25 | (card: Act panel, at-risk column) | "And it reports the 3 that put energization at risk (shop drawings minus 7 days, coordination study minus 4, transformer plus 3); the other 4 can't change the plan." |
| 3c | 2:25–2:40 | `python -m cpath.demo --scene days --crash-at 9` (pause on the first "waiting for approval" line) | "Nothing is sent without approval of this exact plan, identified by its hash." |
| 3d | 2:40–2:50 | (same output: "STALE approval(s) invalidated") | "Before anything goes out, a vendor email changes the plan, so the old approval goes stale and is never used. This email is scripted, synthetic." |
| 3e | 2:50–3:05 | (same output: "KILLED at step 9", "resumed at step 10", "outbox: 7 messages, 0 duplicates") | "After the new approval, we kill the process mid-send; it resumes from its saved state and the outbox ends with 7 emails and no duplicates." |

## Act 4: risk-aware recovery (3:05–3:35) `[SLOT: Risk panel, being built in parallel]`

| # | Time | Command on screen | Narration (one line) |
| --- | --- | --- | --- |
| 4a | 3:05–3:20 | `[SLOT: card Risk panel — P50 / P90 / P(on time) with interval]` | `[SLOT: one line, numbers only from the Risk panel and --verify]` |
| 4b | 3:20–3:35 | `[SLOT: frontier, deterministic plan vs reliable-at-target plan]` | `[SLOT: say "modelled probability under synthetic assumptions", never "forecast" or "guaranteed"]` |

## Act 5: ask before you spend (3:35–4:10) `[SLOT: Ask and Reserve panels, being built in parallel]`

| # | Time | Command on screen | Narration (one line) |
| --- | --- | --- | --- |
| 5a | 3:35–3:50 | `[SLOT: card Ask panel — net value of each question; don't-chase list with reason codes]` | `[SLOT: one line, e.g. which question is worth asking and why, numbers from the panel only]` |
| 5b | 3:50–4:10 | `[SLOT: card Reserve panel — hold-then-ask vs act now]` | `[SLOT: one line, numbers from the panel only]` |

## Close: how to check us (4:10–4:40)

| # | Time | Command on screen | Narration (one line) |
| --- | --- | --- | --- |
| 6a | 4:10–4:25 | `python -m cpath.demo --verify` (scroll to `DEMO-VERIFY PASS`) | "Every number you saw is recomputed from the source data and checked: here they all pass." |
| 6b | 4:25–4:35 | (README: Kaya's requirements table; `examples\mcp_config.json`) | "It's an MCP server Amber can call; every answer is JSON with sources, confidence and a hand-off to a human when unsure." |
| 6c | 4:35–4:40 | `[SLOT: benchmark results — only committed runs with interval and commit hash; else cut]` | "Synthetic data, offline, no model calls in this demo: the limits are in LIMITATIONS.md." |

## Cut list (if over time)

Cut in this order: the 2d optional line, 6c, 1d, 4b, 5b. Never cut 2b/2c (the proof) or 3d/3e (stale approval and
restart).
