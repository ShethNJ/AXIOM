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
