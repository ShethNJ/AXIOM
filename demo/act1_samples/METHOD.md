# Act 1: how the general-model answers were recorded

- **Date:** 2026-12-06 (IST evening).
- **Model:** Claude Opus 5.5 (`claude-opus-5-5`), run as three independent, fresh Claude Code `general-purpose`
  subagents (no shared context, no memory of this project). This is **not** a bare chat: the Claude Code
  harness system prompt was present. That is a deviation from `demo/act1_prompt.md` ("no system prompt"),
  disclosed here and in `act1_cached.json`.
- **Prompt:** the text between the `=====` lines of `demo/act1_prompt.md`, unchanged, preceded by one guard
  line: "Answer the question below directly from the text given. Do not use any tools, do not read or search
  any files, and do not search the web." The guard line was added because the subagents' working folder
  contains planning documents that describe the expected answer. All three reported 0 tool uses.
- **Pre-commitment:** before any answer arrived, sample 1 was fixed as the one the demo shows, whatever it said.
  All three are kept verbatim (`sample1.md` … `sample3.md`), as returned by the harness.
- **Result:** 3/3 recommended options 4 + 5 + 6 ($13,000: both expedited reviews + second install crew), which is
  exactly CriticalPath's certified cheapest plan; 0/3 recommended the $40,000 UPS air freight; all three
  noted the plan has no slack.
- **What this means for the demo:** on this small, fully stated instance a frontier model does **not** make
  the "$40k mistake". We do not claim it does. What none of the answers gives is (a) a checkable certificate,
  (b) a probability that the $13,000 plan actually lands on time under the stated uncertainty (CriticalPath's
  risk analyzer: about 1 in 3), and (c) the cheapest plan that reaches the owner's 90% target. Whether models
  make the zero-impact mistake on larger instances was then tested on 20 CIB C3 held-out items: GPT-6.2-Astra,
  Gemini 4 Neon and Claude Opus 5.5 each scored 20/20 with zero-impact F1 = 1.000
  (`results/cli_runs/summary.json`). C3 is at ceiling, so harder, messier text remains untested.
- **Other vendors:** not run (no ChatGPT/Gemini access from this machine). The user can paste the prompt into
  those chats; add their answers as further samples with model name and date.
