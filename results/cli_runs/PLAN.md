# Model rows via vendor CLIs and Claude Code subagents: run plan (fixed before any answer existed)

Written 2026-12-06 ~22:55 IST by H1 at the user's request ("use claude subagents, antigravity cli and codex cli to
run benchmarks"). Committed BEFORE the first model call; the commit hash of this file is the plan's timestamp.

## Systems (exact)
| Row | How it is called | Model id | Effort |
| --- | --- | --- | --- |
| GPT-6.2-Astra | Codex CLI 0.171.0 `codex exec --sandbox read-only --json -C <empty temp dir>` (ChatGPT login) | gpt-6.2-astra | xhigh |
| Gemini 4 Neon | Antigravity CLI 1.5.24 `agy -p ... --sandbox --output-format json`, cwd = empty temp dir | gemini-4-neon-xhigh | xhigh |
| Claude Opus 5.5 | Claude Code general-purpose subagents, items batched (one session answers a batch) | claude-opus-5-5 | session default |

`gpt-6.2` as a bare id is rejected for ChatGPT logins; the live catalog's GPT-6.2 models are `gpt-6.2-astra`
("most capable") and `gpt-6.2-sol` ("fast"). We use Astra.

## Deviations from the "direct model" protocol (disclosed on every row)
- These are agent harnesses, not bare API calls: each carries its vendor's system prompt.
- Every prompt starts with one guard line: "Answer the question below directly from the text given. Do not use any
  tools, do not read or search any files, and do not search the web." Tool use is recorded per item
  (Codex: non-message items in the JSON event stream; Antigravity: num_turns > 1; Claude: the subagent's reported
  tool-use count). Items with tool use are counted as answered and listed; the count is reported next to the score.
- Claude subagents answer a batch of items in one session (items can influence each other); Codex and
  Antigravity get one fresh session per item.
- No API token counts or $ prices for subscription CLIs: cost is reported as "subscription quota", latency is wall clock.

## Items (held-out splits only; selection fixed in sample.json)
Rule: sort the held-out items by sha256(item_id), take the first N. Never re-drawn.
- P3 Natural Plan calendar: N = 30 (official few-shot prompt, official exact-match scorer semantics as in BENCHMARKS.md)
- P1 TCP: N = 30 (official dialogue + question; our stamp extraction + equality rule, as in BENCHMARKS.md)
- CIB C1 temporal diagnosis: N = 20 (harness template `direct-v1`); score = feasibility AND exact slip days
- CIB C3 deterministic recovery: N = 20 (harness template `direct-v1`); score = suite scorer (exact optimal plan)
- P2 SCHEDBench: not run tonight (20k-character prompts); stated as not run.

## Scoring and reporting
- Suite scorers unchanged. Timeouts (900 s), CLI errors, empty and unparseable replies are failures and stay in.
- Each item attempted once (a CLI crash before any answer may be retried once; the retry is recorded).
- Report correct / attempted / planned with Wilson 95% intervals. N is small: at n=30 the half-width is about ±17 points.
- criticalpath-v5 and oracle rows on the same items come from the existing harness, same scorers.

## Amendment 1 (22:47 IST, before any Claude answer existed)
The four Claude batches are 78–138 KB of prompts, too large to paste into a subagent prompt. Each Claude subagent
therefore uses exactly two tool calls: Read its own batch file (results/cli_runs/claude_batches/batch_NN.json) and
Write its answers to results/cli_runs/claude_answers/batch_NN.json. It is told not to open any other file. The
held-out answer files exist on the same disk (bench/construction/data/answers/), so this row is less isolated than
the Codex/Antigravity rows (empty temp directory); the subagents' reported tool-use counts are recorded.
Batch size 25 (4 subagents).

## Amendment 2 (23:00 IST, after the first Claude batches returned; no answer re-drawn or discarded)
The Read tool truncates files above ~25k tokens. Batches 00 and 02 re-read their own file in parts (3 and 4 tool
calls, all on their own batch file; recorded as tool_uses_reported). Batches 01 and 03 answered only the items
they saw (16 and 8). The 26 unanswered items were re-batched in 7s (results/cli_runs/claude_batches_r2/) and given
to fresh subagents, which may Read their own file in parts. Answers already written are kept as they are.

## Amendment 3 (22:50 IST, AFTER seeing results; diagnostics only, primary scores unchanged)
Two post-hoc diagnostic columns, applied identically to every row and labelled "post hoc" wherever shown:
- P3 Natural Plan: Codex answers state the right slot in another format ("Monday, 9:30–10:00." without
  "Here is the proposed time:"), which the official parser rejects. Diagnostic: normalise dashes and prefix.
- P1 TCP: our (non-official) extractor reads only ISO stamps and takes the last one; Codex writes
  "Wednesday, December 21, 2011" first and the schedule after. Diagnostic: also read written dates, prefer the
  first sentence's date. This is a limitation of OUR extractor, not of the model.
The official/pre-registered score remains the headline number.

## Amendment 4 (23:12 IST, before any SCHEDBench model call): SCHEDBench at medium effort (user request)
User request: "SCHEDBench, run with opus medium, neon medium and gpt 6.2 sol medium."
| Tag | Called through | Model id | Effort |
| --- | --- | --- | --- |
| codex-gpt-6.2-sol-medium | Codex CLI, read-only sandbox, empty temp dir | gpt-6.2-sol | medium |
| agy-gemini-4-neon-medium | Antigravity CLI, --sandbox, prompt on stdin (stream-json), empty temp dir | gemini-4-neon-medium | medium |
| agy-claude-opus-5-5-medium | Antigravity CLI (same as above) | claude-opus-5-5-medium | medium |
Opus goes through the Antigravity CLI (not Claude Code subagents) so that every SCHEDBench row gets one fresh
session per item and the same transport. Items: ALL 80 P2 held-out items (40 JSPLib + 40 RCPSP-SM), official prompt
from suite.direct_prompt with the same guard line, official response format parsed by suite.parse_direct.
Score: suite scorer unchanged ("correct" = feasible under our checker AND gap <= 5% vs best known solution), plus
feasible count and mean gap. RCPSP-SM text can drop precedence arcs (BENCHMARKS.md finding): feasibility is
"feasible for the text". Timeouts (900 s), errors and unparseable outputs are failures. Each item attempted once.
These rows are medium effort by request and are labelled so; they are not the xhigh rows of the other suites.

## Amendment 5 (23:15 IST): Codex usage limit
The ChatGPT account hit its Codex usage limit during the GPT-6.2-Sol SCHEDBench run ("try again at Dec 7th, 2026
3:45 AM"). Items whose call returned only that message are marked `quota_exhausted` (no model answer exists),
are NOT counted as attempted, and will be retried after the reset; the count is reported next to the score.
Earlier Codex rows (GPT-6.2-Astra, 100/100 items) completed before the limit.

## Amendment 6 (after the SCHEDBench Opus run returned; scoring rule of amendment 5 applied, no answer discarded)
Antigravity's third-party model quota ran out during the Opus 5.5 SCHEDBench row (from about 00:30 IST). 32 of 80
items returned no model output, only the CLI's own error "Third-party quota reached ... RESOURCE_EXHAUSTED (code
429) ... Resets in 3h38m". Under amendment 5 these items are `quota_exhausted`: not attempted, not counted as
failures, and retried once after the reset. The score is reported as correct / attempted with the count of quota
stops next to it (Opus: 13 correct of 48 attempted, 32 quota-stopped, at the time of this amendment).
Correction: the scorer counted the CLI step type "error_message" as a tool call (tools=32 on the Opus row). It is
a CLI error step, not a tool call; it is now recorded under `error_events`, and the tool count is 0. Records keep
every raw field; each relabelled record carries a `relabelled` note. Rule: `bench.cli_models.is_quota_stop` (no
output AND a quota marker in the CLI error). No item with model output was relabelled. Gemini 4 Neon (same CLI)
completed all 80 items before the quota stop.

## Amendment 7 (2026-12-08 ~01:30 IST, user request "run the opus 5.5 medium runs on claude code"; written before any answer of this row existed)
New row `cc-claude-opus-5-5-medium`: Claude Opus 5.5 at medium effort through **Claude Code subagents**
(general-purpose subagent, model opus, effort medium), **one fresh subagent per item**, all 80 P2 items. Each
subagent gets the same official prompt as every SCHED row (suite.direct_prompt + guard line), as a file outside the
repository; it is told to solve by reasoning only, to Read only its prompt file and to Write only its answer file
(no code execution, no other file). The answer file is imported verbatim (`sched-import-cc`) and scored by the
unchanged scorer. Disclosed differences from the other rows: the Claude Code harness system prompt is present; the
subagent technically has file and shell access on the machine that holds the answer keys (instructed not to use
it; its tool use is not machine-audited); latency is not recorded. The Antigravity Opus row
(`agy-claude-opus-5-5-medium`, 48/80 attempted) is kept unchanged and reported separately. Each item is attempted
once; a subagent that fails to write an answer file is a failure, unless it stopped on a usage limit
(amendment 5 rule: not attempted, retried).
Addendum to amendment 7 (2026-12-08, user instruction "do 15 minute timeout", given while the last 10 subagents
were still running; no answer of theirs had been seen): the same 900 s per-item limit as every other SCHED row.
A subagent still running at about 15 minutes is stopped and scored as a timeout (failure). Two subagents (items
107 and 1092) were stopped by a safety classifier after reading their prompt, wrote no answer, and are scored as
failures (amendment 7 rule), with the reason recorded.
Result note (after scoring): item 822 finished at 987 s, past the 900 s limit, so it is scored as a timeout. Its late
answer is kept in the record (`raw_output_after_timeout`). Scored anyway it would be correct (gap 0.8%), giving
29/80 instead of 28/80. Failures in this row: 10 timeouts and 2 classifier stops.
