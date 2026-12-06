# UI build brief: Amber CriticalPath control tower (H1, 2026-12-06 23:20 IST)

User directive (verbatim intent): build a polished, production-quality enterprise AI control tower for the
existing CriticalPath backend. React + TypeScript + Vite + Tailwind + shadcn/ui + Lucide + a charting library.
Pages: Control Tower, AI Workspace, Decision Intelligence, Interactive Judge Mode, Evidence Explorer,
Research Lab, Activity & Approvals. Highest priority: a compelling interactive demonstration of CriticalPath's
unique decision intelligence. Implement and test; no mockups.

## Non-negotiable rules (every UI worker)
1. **No number is typed into the frontend.** Every figure comes from an API response, or from a replay fixture
   that was RECORDED from the real API by a script (`python -m cpath.api record`), never hand-written. Tests
   assert this: a grep test fails if a page/component file contains a demo number literal (e.g. 13000, 59500,
   48620, 0.325) outside test fixtures.
2. **Live vs replay is always visible.** A global badge: "LIVE · backend <commit>" or
   "REPLAY · recorded <date> at <commit>". Benchmark numbers show their run id / file and "official" vs
   "post-hoc normalised" labels exactly as the records say.
3. **Approval boundary.** The UI is a HUMAN channel. Approving requires: a human session (HttpOnly cookie obtained
   by entering the one-time login token that `python -m cpath.cli serve` prints in the terminal), a CSRF header,
   and typing the first 8 characters of the plan hash. The token is never returned by any endpoint, never stored
   in localStorage, never in replay fixtures, never reachable from MCP tools. Replay mode cannot approve.
4. **Never fabricate.** Missing data -> an empty state that says what is missing and why ("not yet run",
   "pending: no credentials"). Failures stay visible.
5. Design: premium, restrained enterprise language; dark + light; responsive; no decorative gradients or
   gratuitous animation; tooltips explain the maths (Δ*, float, LCB, Wilson, EVPI/EVSI, Bonferroni, regret);
   accessible (keyboard, labels, contrast AA, focus rings).
6. Ownership: edit only your files (OWNERSHIP.md "UI wave"). Before handoff: merge master, run `python check.py`
   (GREEN) and the frontend checks (`npm run typecheck`, `npm run lint`, `npm test`), report results, commit hash.

## API contract v1 (wG implements in cpath/api.py; prefix /api; JSON; bind 127.0.0.1)
| Method / path | Returns |
| --- | --- |
| GET /api/meta | {mode: "live"\|"replay", commit, schema_version, project_id, project_name, today, day0_date, recorded_at?} |
| GET /api/project | ProjectState (activities, precedences, milestones, levers, facts, documents, questions) |
| GET /api/schedule | diagnose result: per-activity ES/EF/LS/LF/float, binding chain, certificate (Gantt data) |
| GET /api/card | {diagnose, recover, risk, ask, verify, evidence}: the Envelopes behind the decision card |
| GET /api/envelopes/{analyzer} | one Envelope (existing) |
| POST /api/recompute | judge mode: {deadline_day?, target?, levers_off?[], lever_prices?{}, delay_cost?{usd_per_day, cap_usd?}, documents?[Document]} -> recomputed {diagnose, recover, risk, ask, verify, evidence} on a deep copy + `diff` vs baseline; never writes files |
| POST /api/evidence/preview | {document: {...}} -> evidence claims/conflicts/ambiguities for that document + which analyzer outputs change |
| POST /api/compile | {text} -> JobProgram or needs_human {reason, question?} (no execution) |
| POST /api/jobs | {text} -> {job_id, envelope}: dispatch.do_job; chase/monitor jobs run on the durable runtime store var/jobs/<id> |
| GET /api/jobs | list {job_id, text, objective, status, updated_at} |
| GET /api/jobs/{id} | status, program, steps, specialist_calls, pending approval (plan hash + diff), invalidated approvals |
| GET /api/jobs/{id}/events | chronological event log |
| GET /api/jobs/{id}/actions, /outbox | action log, outbox rows with state |
| POST /api/jobs/{id}/events | inject an event (e.g. email_received with a Document) -> replans; approvals invalidated if the plan hash changes |
| POST /api/jobs/{id}/restart | kill-and-restart simulation (subprocess) -> resumed state, duplicate check |
| POST /api/session | {token} -> sets HttpOnly human-session cookie (token printed by `cpath.cli serve`) ; DELETE logs out |
| POST /api/jobs/{id}/approve | requires human session cookie + X-CSRF header + {plan_hash_prefix} ; 401/403/409 as today |
| GET /api/benchmarks | records only: results/public/*.json, results/cli_runs/summary*.json + PLAN.md amendments, results/runs/** (C-tracks, ablations, regret) with file paths and run ids |
| GET / | serves web/dist (built UI) when present |
`python -m cpath.api record --out web/public/replay` calls every GET (and a fixed set of recompute/compile/job
requests) against the live app and writes the responses + meta(mode=replay, commit, recorded_at). The UI's
offline mode (`VITE_REPLAY=1` or `?replay=1`) reads those files.

## Pages (what each must show; numbers from the API only)
- **Control Tower**: project health (Δ*, required vs earliest finish), milestone reliability (P(on time) + LCB,
  deterministic vs reliable plan), interactive Gantt (ES/EF bars, float, binding chain highlighted, hover = quotes),
  critical dependencies (binding chain with source quotes), recovery expenditure (cheapest certified plan, the
  zero-impact lever, cost-vs-reliability frontier chart).
- **AI Workspace**: natural-language job box -> compile preview (program + primitives) -> run; persistent job list;
  execution steps; specialist calls (Envelope.specialist_calls); structured decision with per-primitive verdicts;
  needs_human shown as a first-class outcome (with the clarifying question).
- **Decision Intelligence**: WHY (certificate, binding chain, verify button), ASK (Q-values, don't-chase reasons),
  RESERVE (expiring options, act/ask/reserve+ask table), SPEND (lever effects, zero-impact, optimality cert),
  VERIFY (EVPI per fact, skipped facts), ACT (chase job, approvals). Each panel has a "why this is right" section
  explaining the economics/maths with the actual numbers.
- **Judge Mode**: deadline slider, reliability target (50–99%), lever on/off, lever price edits, delay-cost slider,
  inject-evidence picker (prepared synthetic emails from the backend + free text) -> POST /api/recompute; show
  before/after diff; "not accepted" verdicts visible.
- **Evidence Explorer**: documents with highlighted quoted spans; extracted constraints/claims; ambiguity (03/04 with
  both readings and probabilities); binding chains; certificates with an "independently verify" action
  (MCP verify_certificate equivalent via API).
- **Research Lab**: public benchmark tables (official vs post-hoc normalised, Wilson CIs), model rows with exact model
  ids/effort/transport and deviations, CIB C-tracks, decision regret / policies, ablations, cost/latency, limitations
  (from LIMITATIONS.md / BENCHMARKS.md via the API). Empty states for anything not yet run.
- **Activity & Approvals**: jobs, chronological event log, pending approvals (human login + typed hash prefix),
  invalidated approvals with reason, outbox states, restart-recovery demo.
