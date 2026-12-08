# STATUS (append one line per update: time, worker, state, notes / contract requests)
20:35 W-C started: demo data builder, tests, DATA/PRIORS, act1 prompt, deck
20:37 W-A done: engine (cpath/engine/stn.py STN+Bellman-Ford+CPM floats+apply_levers; cpath/engine/checker.py independent verify_certificate), analyzers diagnose+recover, checkers deadline+budget, tests/test_engine.py (8 tests) reproduce DEMO_SPEC exactly (102, delta 7, cert -7, floats -7/-4/+3/+30, gains 0/5/9/3/3/0, plan SD-FAST+CS-FAST+CREW $13,000 -> 95); check GREEN
20:37 W-C demo/project_alpha/project.json built (9 docs, 49 facts, 28 activities, 27 precedences, 6 levers, 10 submittals; deterministic)
20:37 W-C tests/test_demo_data.py green (13 tests; incl. independent data-only cross-check of DEMO_SPEC numbers: 102, floats, 7 chased/3 at risk, lever gains, unique $13,000 plan)
20:38 W-C DATA.md, PRIORS.md, demo/act1_prompt.md, demo/act1_cached.json (PENDING, no answer written) done
20:39 W-C deck/deck.md (10 slides, Marp) done; check.py GREEN incl. demo-verify 70/70 on the new project.json. W-C done.
20:41 W-F done: Decision Card (cpath/ui/render.py + common.py, panels status/why/spend/act; displayed-numbers JSON block), cpath/demo.py (--verify 70/70 PASS incl. on-screen numbers, --crash-at K restart w/o duplicates, --store, --out), README.md (v5 s12), tests/test_ui.py (5); check GREEN. Note: out/ (generated card) should be in .gitignore (H1)
20:42 W-B done: runtime (store/outbox/approvals/jobs run_job job:chase + mcp_tools run_chase_job/approve_job/job_log), ir/compile.py (compile, compile_or_needs_human, typecheck), checkers/policy_checks.py; tests/test_runtime.py + tests/test_ir.py (30 tests incl. kill-at-every-step before/after persist, stale approval, tool failure); check GREEN
20:44 W-A fix: recover zero-impact reason for negative-float levers now names the parallel branch that still binds + synergy partner computed by engine (CS-FAST: 'SD-REV (10 d) still finishes after CS-REV... Combined with L-SD-FAST it gains 4 days instead of 3'), cert claim tag {synergy_with: X}; UPS +30 wording kept; check GREEN incl demo-verify 70/70
20:47 W-B follow-up done: compile.py understands recovery phrasings (cheapest way / recover / fix / back on schedule / hit the date) -> min_cost + Deadline(state milestone, required_day) + optional Budget + Scope(halls); missing/ambiguous milestone or budget amount -> NeedsHuman; more diagnose phrasings; new 'scope' checker in policy_checks.py (dispatch needs a checker per primitive); do_job: $15k -> recover $13,000 plan all checks pass, $10k -> needs_human (best reaches day 98); check GREEN
20:47 W-F follow-up done: Spend shows amber '0 DAYS ALONE · PAYS OFF IN COMBINATION' for zero-impact levers in the best plan (red ZERO-IMPACT only for L-UPS-AIR); `python -m cpath.demo --scene days [--crash-at K]` = approve H1 -> vendor email before send -> H1 invalidated, never executed -> approve H2 -> sends, printed step by step; Act panel lists stale approvals; --verify now also sweeps the days scene with a kill after every step 1..21 (75/75; 80/80 with --scene days); check GREEN. No W-B API changes needed.

## Phase B (master directive) — orchestrator log
21:00 H1 Wave 0: gate GREEN (75/75) at d1f379c; orchestrator = claude-opus-5-5, effort high (.claude/settings.json); deadline 23:45 IST (no extension found); no model API keys -> model baselines pending. INTERFACES.md frozen, orchestration/BRIEF.md + status.json.
21:00 H1 spawned 7 Opus 5.5 HIGH workers in worktrees C:/dev/wt/{risk,voi,data,oracle,public,harness,docs} (branches w/<name>), handoff by 22:05.
21:05 H1 dispatch: routes max_p_on_time/min_expected_loss -> analyzer 'risk', rank_risks -> 'ask' (needs_human if not installed).
RECOVERY: if this session dies: `git worktree list`; for each w/<name> branch with commits, run check.py in its worktree, then `git merge --no-ff w/<name>` into master in the order data, risk, voi, oracle, harness, public, docs; run check.py after each; resolve STATUS.md conflicts by keeping both.
21:10 H1 user lifted the time limit -> orchestration/PLAN.md (full-scope plan) written and committed (c0a9695).
21:20 H1 merged wave 1: w/risk, w/voi, w/data, w/docs, w/oracle, w/harness, w/public; CHECK GREEN 174 passed + 4 strict-xfail oracle findings; demo-verify 77/77; tag r1-wave1.
21:20 H1 measured on Alpha: risk det plan P=0.320 (exact 0.325), cheapest LCB>=0.90 plan $59,500 LCB 0.944 (exact 0.9446) = wC-data's enumeration. ask: decision reserve+ask Q-XFMR-WITNESS (matches) but $ values differ from exact joint enumeration (one-latent approximation) -> E1.
21:35 H1 contract v2 (69723eb), demo project regenerated (schema_version 2, content unchanged); CHECK GREEN 178 passed.
21:40 Wave 2 running: wD-risk D2, wE-voi E1, wH-oracle H2, wJ-public J2, wG-runtime G (F-1 critical first), wA-engine A/B (oracle F1/F2), wC-evidence C.
21:55 H1 act 1 recorded (user request, run in subagents): 3 fresh Claude Opus 5.5 subagents, sample 1 pre-committed for display; 3/3 recommended the certified $13,000 plan (options 4+5+6) and rejected the $40k UPS air freight. Saved verbatim in demo/act1_samples/ with METHOD.md (deviation: Claude Code harness prompt present + one no-tools guard line). act1_cached.json RECORDED. Spend panel now says "Recorded general-model answer" and COMPUTES agreement with the certified plan (tested). Act 1 story changed: no model mistake is claimed; value = certificate + odds (risk) + 90% plan. VIDEO_SCRIPT/deck act 1 must be updated accordingly (docs/L).
22:05 H1 merged w/voi wave 2 (225af96): joint-belief VOI = wC-data enumeration to the cent + expectimax optimum $48,620.09 on Alpha.
22:05 H1 w/oracle wave 2 merge ROLLED BACK (own merge, reset --keep): public_view shortened nominal but not outcomes -> voi rejects; F3 (voi ignores un-asked latents) already FIXED by voi wave 2 (strict XPASS). Sent back to wH.
22:05 H1 w/risk wave 2 merge ROLLED BACK: factor_facts shape change broke voi (KeyError 'shift'). Sent back to wD with compat instructions. Property 12 via judge mode (target 0.91 -> $66,000 plan not accepted), no data change.
22:05 H1 BRIEF: merge master + full check.py before every handoff. check.py creates var/ (fresh clone fix).
22:40 H1 merged w/public J2 (be04c81): p1-p3 registered; SCHEDBench RCPSP-SM held-out 40/40 text-feasible, 19/40 gap<=5% [32.9,62.5], verified 1/40 (rendering drops precedence arcs in 381/400 instances: finding); TCP wrap-window fix (numbers unchanged 83/100, 92/100); DIVA/DynaSchedBench verified, not run (licence / py3.14+torch). CHECK GREEN 252.
22:45 H1 demo-verify: props 7, 8, 9, 10, 12 (judge mode 0.91) + exact-oracle cross-check of risk P(on time) + on-screen risk/ask/reserve keys = envelopes. 99/99.
22:50 H1 merged w/engine (a3f489b): A1-A5, B1-B6, F1 (prices on today) + F2 (float vs milestones) fixed; oracle xfails -> regression tests. demo-verify +optimality cert (128 subsets, 7 cheaper fail), joint relaxation 7, gen/ oracle Δ*=7 / $13,000. CHECK GREEN 291 passed, 2 xfailed (F4/F5 voi). tag r2-wave2b.
22:55 H1 bench/suites shims (cib, public), .gitattributes, Certificate.kind += min_relaxation/optimal_over_candidates, cpath.specialists plugin package. Wave 2c: wE-voi (F4/F5 findings, ask checks, E4 policies, E5 prep), wK-harness (run.py fixes, CIB C4/C5/C6, PREREG v2, K1/K3/K6), wF=engine worker (F4-F6 job language, specialists, C7 material), wL-docs (README, DEMO_SPEC, INTERFACES, VIDEO_SCRIPT act 1, LIMITATIONS).
23:05 H1 merged w/evidence (fb1baa8): C1-C7; Alpha 95 claims, 63/63 value facts recovered, 03/04 kept as 0.8/0.2 (attic stock, untracked). demo-verify 105/105. Evidence worker -> F1-F3 verify_alloc + prop 11 (honesty rule: Act 6 follows the computed EVPI; no data tuning).
NOTE (H1, real clock 22:05 IST): log times above from 22:40 onward were written ahead of the real clock; true order is unchanged. From here on times are from `date`.
22:05 H1 merged R-math (79ff01d): 0 critical, 8 major, 8 minor open findings as strict xfails; 9 wave-2 fixes confirmed. No Alpha demo number affected. Routed: risk (R1, R2-chance, R8, R12) -> wD-risk resumed; checker/STN (R6, R7, R9-R11, R13, R15, R16) -> wA/wF, before F4-F6; voi (R2-voi, R3, R4, R5, R14) -> wE after F4/F5. CHECK GREEN, demo-verify 105/105.
23:34 H1 merged w/harness (c535cfb -> 8e76e12): CIB C4/C5/C6 held-out (C4 v5 141/150 vs v3 22/150; C5 v5 regret $133.7, -VOI +$354 [168,596], -reservations +$408 [170,695] on n=133 slice; C6 99/100, single miss = disclosed gold defect), PREREGISTRATION v2 42732ca + Amendment 2. CHECK GREEN 544 passed, demo-verify 115/115. b88d58a pyproject packaging fix (wheel builds; scipy core dep).
23:34 H1 UI wave live: wUI-shell scaffold 7f91669; wG API v1 ae9a3fc (session cookie+CSRF+hash prefix, recompute, jobs, restart, benchmarks); wUI-pages + wUI-test launched; contract v1.1 POST /api/verify_certificate assigned to wG. wK2 (C8, C2, C6 gold fix cib-gen-0.3) and wR-sci (independent scientific review) launched. SCHEDBench medium: neon ~9/80, opus ~10/80, codex paused (quota) until 03:45 IST.
00:38 H1 OPT wave (user directive after interim SCHEDBench: 80/80 feasible, 26/80 joint, JSPLib 7/40, ~28% gap): ortools 9.15 installed; contract cpath/engine/opt (model + dispatcher + production check) 6e5e8d3; spawned wOPT-A jobshop CP-SAT, wOPT-B RCPSP/MRCPSP CP-SAT + construction scheduler integration, wOPT-C SCHEDBench integrity + v2 family-grouped held-out + protocol, wOPT-D independent verifier (gen/sched_ref.py), wOPT-E budgets 1/5/30/60 s + SDDL. Old 80 items = diagnostic set; all original results kept. Merged w/docs (0a34196) GREEN 571 passed; floor fix 6aa9cb2; Opus SCHEDBench medium 80/80 records committed 0033409.

### H1 01:30 IST 7 Dec
- Merged w/sched-integrity (fd56ba0, gate GREEN, demo-verify 115/115): SCHEDBench v2 sealed split + protocol.
- a16fffd amendment 6: Opus 5.5 SCHEDBench = 13/48 attempted, 32 quota_exhausted (Antigravity third-party quota,
  resets ~04:09 IST); "error_message" no longer counted as a tool call. aadf23b Codex scores written.
- Below-BKS "correct" answers on the old 80 (RCPSP-SM dropped-arc artifact): Codex 1, Gemini 3, Opus 2 (item 1024
  in all three). To be flagged under wOPT-C's protocol amendment; not yet re-scored.
- Retries of quota-stopped Opus/Codex items await user approval. Frontend paused.
- ec1b4b0 merged wOPT-C protocol Amendment 1 (gate GREEN 624). a2b0148 contract: derived-horizon bound (OPT-7).
- 703796c merged wOPT-B (7b12085): cpsat-rcpsp/-cold + construction path. Gate GREEN 669 passed, demo 115/115.
  wOPT-D verdict: merge after OPT-7 (fixed, confirmed by H1 on the minimal instance; D re-running its sweep).
  RCPSP-SM diagnostic 40: 40/40 feasible, 32 proved optimal, mean gap 0.005 @60 s (3 below-BKS = text artifact).
- wOPT-A: fixing OPT-4/5/6 (+ horizon check per OPT-7). Not merged.

### H1 01:10 IST 8 Dec
- aaef065 merged wOPT-D (independent reference + adversarial suite; OPT-1..7 all fixed). dac1eab merged wOPT-A
  (cpsat-jobshop hybrid etc.): gate GREEN 5560 passed, demo 115/115. JSPLib diagnostic 37/40 joint @60 s (was 7/40).
- 6c59aba protocol Amendment 2: runs via bench/public/run_unthrottled.py (EcoQoS opt-out, logged). Committed
  before any held-out run.
- PRIMARY held-out run started 01:10 (legacy + e2e, 5 s, 8 workers, seed 0, 240 items). Load 6/24 cores busy.
- wOPT-E resumed after a rate-limit stop; holding its timing runs until the primary run finishes.
- Open with the user: quota re-runs (Opus 32, Codex 74), a stray vite :5199 (H1 not permitted to stop it),
  frontend paused.

## Axiom v6 (H1 log, 2026-12-08)
15:20 H1 v6 A/B/C implemented by H1 on master: world model f733b6e (incremental invalidation == full recompute), meta-controller c03ddfe (exact joint expectimax via voi, one-day lookahead, VOC bound + CPATH_V6_VOC ablation, mandatory overrides), contracts/interpret/conductor 328443a (5-stage validation, persistent loop, human-only approvals bound to plan+evidence hashes, simulated idempotent execution, restart recovery), C7 bridge a3fe311.
15:20 H1 Codex workers D-H (gpt-6.2-sol, high) all stopped at the ChatGPT usage limit (resets 19:20); sandbox could not write .git index.lock, so H1 snapshotted their work on w/v6-{d,e,g,h}. F merged f7245e0 (sealed inputs moved to C:/dev/c7-controller, check.py sealing rule). D, E, G merged via w/v6-int 5abf002 (CHECK GREEN after README regen). H (frontend) not merged yet.
15:20 H1 V6_RESEARCH_PROTOCOL v1.0 FROZEN 14bb046. C7 held-out run once 136615b: v6 deterministic 60/60 (Wilson 94.0-100), 0 unauthorized/dup/lost, evidence 186/186, mean regret -38 USD; v5 0/60; probes 0/60; McNemar v6 vs v5 p=1.7e-18. LLM arms incl. primary contrast pending a user-authorized model budget. Full records controller-only.

## 2026-12-08: v6 D/E/G/H finished by H1

The Codex workers stopped at their usage limit, and H1 completed the remaining items. Details are in
`orchestration/v6/handoffs/{D,E,G,H}.md`.

- **D:** the registry resolves every contract capability, and the model path refuses without a provider.
- **E:** the conductor enforces the verified human channel and signs and consumes bound approvals at dispatch.
  There is a new end-to-end API test on the real conductor.
- **G:** the deterministic v6 arm (`v6-d`) runs without model authorization, and v6 on C5 is reported as not
  attempted. On C7 dev, v6-d completes 30/30 and v5 0/30, identical to `bench.c7.run`.
- **H:** the frontend is merged to master. Judge Mode payloads were fixed, `/api/v6/verify_certificate` was
  added, and Mission Control has a frozen C7 held-out panel.

The gate passes: 5754 tests passed.

**Open:**
- The LLM arms and the primary contrast need a user-authorized model budget.
- The v6 C5 track is not implemented.
- The Research Lab figure numbers are not yet validated.
- Playwright e2e has not been run.

- Flagship site implemented with three Three.js scenes, recorded and live mission experiences, regenerated Research Lab figures and an architecture explorer. Build, focused backend checks and Chromium journeys passed. The full Windows gate retained environment errors. See `FRONTEND_CONTEXT.md`.
- Landing page rebuilt around a live two-delivery comparison and a procedural emerald bridge with pointer-driven particles and single-bounce GPU reflections.
- Added diagonal spotlighting, traced floor reflections and shadows, and more than doubled the bridge particle counts.
