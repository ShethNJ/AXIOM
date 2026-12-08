# File ownership (Phase A). Edit ONLY your files. Contract files are H1-only.

| Worker | Owns |
| --- | --- |
| H1 (coordinator) | cpath/schemas.py, cpath/registry.py, cpath/project.py, cpath/llm.py, cpath/mcp_server.py, check.py, pyproject.toml, OWNERSHIP.md, DEMO_SPEC.md, CLAUDE.md/AGENTS.md/GEMINI.md |
| W-A engine | cpath/engine/**, cpath/analyzers/diagnose.py, cpath/analyzers/recover.py, cpath/checkers/schedule_checks.py, tests/test_engine.py |
| W-B runtime | cpath/runtime/**, cpath/ir/**, cpath/checkers/policy_checks.py, tests/test_runtime.py, tests/test_ir.py |
| W-C data | demo/**, DATA.md, PRIORS.md, deck/**, tests/test_demo_data.py |
| W-F UI | cpath/ui/**, cpath/demo.py, README.md, tests/test_ui.py |
| R-CODEX (Codex, GPT-6.2 xhigh) | REVIEW_CODEX.md only: adversarial review of cpath/engine/** and cpath/runtime/** ("find bugs, write reproducers, don't fix") |
| R-GEMINI (Gemini, Neon) | REVIEW_GEMINI.md only: consistency review of DEMO_SPEC.md vs demo data, DATA.md, deck/deck.md, README.md |

## Phase B wave (21:00 IST, one git worktree each under C:/dev/wt/<name>, branch w/<name>)
- wD-risk: cpath/engine/stochastic.py, cpath/engine/chance.py, cpath/analyzers/risk.py, cpath/ui/panels/risk.py, cpath/checkers/risk_checks.py, tests/test_risk.py
- wE-voi: cpath/engine/voi.py, cpath/analyzers/ask.py, cpath/ui/panels/ask.py, tests/test_voi.py
- wC-data: demo/** , DATA.md, PRIORS.md, tests/test_demo_data.py
- wH-oracle: gen/** , tests/test_oracle.py
- wJ-public: bench/public/** , BENCHMARKS.md, tests/test_public_bench.py, results/public/**
- wK-harness: bench/run.py, bench/report.py, bench/baseline.py, bench/sandbox_agent.py, bench/models.yaml, bench/PREREGISTRATION.md, bench/providers.py, bench/construction/** , tests/test_harness.py, results/runs/**
- wL-docs: ARCHITECTURE.md, CONTRACT.md, LIMITATIONS.md, RESEARCH.md, VIDEO_SCRIPT.md, tasks.py, Makefile, examples/** , tests/test_examples.py

## Wave 2 (21:25 IST) — see orchestration/PLAN.md §4 for task detail
- wD-risk (D2–D8): cpath/engine/{stochastic,chance,belief}.py, cpath/analyzers/risk.py, cpath/checkers/risk_checks.py, cpath/ui/panels/risk.py, tests/test_risk.py, tests/test_belief.py
- wE-voi (E1–E3): cpath/engine/voi.py, cpath/analyzers/ask.py, cpath/ui/panels/ask.py, tests/test_voi*.py
- wH-oracle (H1–H3): gen/{oracle,expectimax,simulator}.py, tests/test_oracle.py, tests/test_simulator.py
- wG-runtime (G1–G9): cpath/runtime/** , cpath/mcp_server.py (ownership transferred from H1 for wave 2), cpath/api.py, cpath/cli.py, tests/test_runtime*.py, tests/test_mcp.py, tests/test_api.py
- wA-engine (A1–A6, B1–B6, oracle findings F1/F2): cpath/engine/{stn,checker,certs,optimize,counterfactual,scheduler}.py, cpath/analyzers/{diagnose,recover}.py, cpath/checkers/schedule_checks.py, tests/test_engine.py, tests/test_stn_props.py, tests/test_optimize.py
- H1 keeps: schemas.py, registry.py, llm.py, dispatch.py, ir/compile.py (until wF starts), demo.py, check.py, DEMO_SPEC, INTERFACES, README, pyproject
- wC-evidence (C1–C7): cpath/evidence/** , tests/test_evidence.py, tests/fixtures/evidence/**
- R-math (review, read-only on production): tests/review/** , review/REVIEW_MATH.md

## Wave 2c (H1, after r2-wave2b) — see orchestration/PLAN.md §4 E, F, I, K, docs
- wF (the wA-engine worker continues; it still owns its wave-2 engine files for fixes): cpath/ir/{compile,llm_compile,evaluate}.py (transferred from H1), cpath/specialists/** (new; already in PLUGIN_PACKAGES), cpath/engine/verify_alloc.py, cpath/checkers/{spec_checks,window_checks,composite_checks}.py, tests/test_ir*.py, tests/test_compose.py, tests/test_specialists.py, tests/test_verify_alloc.py. dispatch.py ROUTES stay H1: ask for routes in the handoff.
- wE-voi (E4, F4/F5 findings, ask checks, E5 prep): its wave-2 files + cpath/engine/policies.py, cpath/checkers/ask_checks.py, tests/test_voi_policies.py. Removing the F4/F5 xfail marks in tests/test_simulator.py is done by H1 at merge.
- wK-harness (I + K1–K6): bench/{run,report,baseline,sandbox_agent,providers}.py, bench/models.yaml, bench/PREREGISTRATION.md, bench/construction/**, gen/generator.py, gen/configs/**, data/cib/**, results/runs/**, results/figures/**, tests/test_harness.py, tests/test_cib*.py, the CIB sections of DATA.md / PRIORS.md.
- wL-docs: README.md, DEMO_SPEC.md, INTERFACES.md (all three transferred from H1 for this wave), VIDEO_SCRIPT.md, ARCHITECTURE.md, CONTRACT.md, LIMITATIONS.md, RESEARCH.md, examples/**, tasks.py, Makefile, tests/test_examples.py, tests/test_docs*.py.
- wC-evidence → wV (F1–F3, prop 11): cpath/engine/verify_alloc.py and cpath/checkers/verify_checks.py (moved from wF), cpath/analyzers/verify.py, cpath/ui/panels/verify.py, tests/test_verify_alloc.py, plus its own cpath/evidence/** for fixes.

## UI wave (H1, 23:20 IST) — brief: orchestration/UI_BRIEF.md
- wG-runtime (API): cpath/api.py, cpath/cli.py (serve, record), cpath/runtime/**, tests/test_api*.py, tests/test_runtime*.py.
- wUI-shell (design system + shell + priority pages): web/package.json, web/package-lock.json, web/*.config.*, web/tsconfig*.json, web/index.html, web/DESIGN.md, web/src/{main.tsx,App.tsx,router.tsx}, web/src/components/**, web/src/lib/**, web/src/api/**, web/src/styles/**, web/src/pages/{control-tower,decision,judge}/**, web/public/** (except replay fixtures, written only by `cpath.api record`).
- wUI-pages: web/src/pages/{workspace,evidence,research,activity}/** (uses shell components; requests new shared components from wUI-shell via H1).
- wUI-test: web/tests/**, web/e2e/**, web/playwright.config.ts, web/vitest.config.ts, tests/test_web*.py.

## OPT wave (H1, 2026-12-07): genuine scheduling optimisation (user directive after interim SCHEDBench)
Shared contract (H1 only): cpath/engine/opt/model.py, cpath/engine/opt/dispatch.py, cpath/engine/opt/__init__.py,
tests/test_opt_contract.py, pyproject.toml (ortools>=9.15 added).
- wOPT-A jobshop (C:/dev/wt/opt-jobshop, w/opt-jobshop): cpath/engine/opt/jobshop.py, cpath/engine/opt/heuristics.py,
  tests/test_opt_jobshop.py
- wOPT-B rcpsp (C:/dev/wt/opt-rcpsp, w/opt-rcpsp): cpath/engine/opt/rcpsp.py, cpath/engine/opt/construction.py
  (ProjectState -> SchedProblem), cpath/engine/scheduler.py (CP-SAT path for unsupported_scale; existing behaviour
  kept), tests/test_opt_rcpsp.py, tests/test_scheduler*.py additions
- wOPT-C integrity (C:/dev/wt/sched-integrity, w/sched-integrity): bench/public/schedbench.py, bench/public/rcpsp.py,
  bench/public/schedbench_v2.py (new), bench/public/SCHEDBENCH_V2_PROTOCOL.md (new), bench/public/data/schedbench_v2/**,
  tests/test_schedbench_v2.py. The official/our checker semantics stay unchanged.
- wOPT-D verify (C:/dev/wt/sched-verify, w/sched-verify): gen/sched_ref.py (independent; must not import cpath.engine.opt
  or bench.public parsers' solvers), tests/test_sched_ref.py, tests/test_opt_adversarial.py
- wOPT-E perf (C:/dev/wt/sched-perf, w/sched-perf): bench/sched_perf/**, results/sched_perf/**,
  research/sched_perf.md, research/sddl.md

## v6 wave (H1, 2026-12-08) — see V6_ARCHITECTURE.md, prompts in orchestration/v6/prompts/
Contract (H1 only): cpath/v6/interfaces.py, cpath/v6/service.py, V6_*.md, OWNERSHIP.md, STATUS.md.
- H1 (Opus 5.5 High, workers A/B/C, implemented in the master session): cpath/v6/{contracts,interpret,conductor,world,claims,meta}.py, tests/test_v6_{contracts,conductor,world,meta}.py
- v6-D models + registry (C:/dev/wt/v6-d, w/v6-d): cpath/llm.py (transferred from H1), cpath/v6/models.py, cpath/v6/providers/**, cpath/v6/specialists.py, bench/models.yaml, tests/test_v6_models.py, tests/test_v6_specialists.py, docs/v6/MODELS.md
- v6-E runtime + certificates (C:/dev/wt/v6-e, w/v6-e): cpath/v6/certs.py, cpath/runtime/**, cpath/api.py, cpath/cli.py, cpath/mcp_server.py, tests/test_v6_certs.py, tests/test_v6_runtime*.py, tests/test_v6_api.py, docs/v6/RUNTIME.md
- v6-F C7 benchmark (C:/dev/wt/v6-f, w/v6-f): gen/c7/**, bench/c7/**, data/c7/**, tests/test_c7*.py, docs/v6/C7.md, V6_RESEARCH_PROTOCOL.md §3–4 proposals (in its handoff)
- v6-G evaluation (C:/dev/wt/v6-g, w/v6-g): bench/v6_eval/**, results/v6/**, tests/test_v6_eval.py, docs/v6/EVALUATION.md, V6_RESEARCH_PROTOCOL.md §2,5 proposals (in its handoff)
- v6-H frontend (C:/dev/wt/v6-h, w/v6-h, based on w/research-lab): web/** except web/src/pages/research/** (Research Lab is being finished by wRL-INT; H1 hands it to v6-H after merge), docs/v6/FRONTEND.md
