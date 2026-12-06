# Worker brief (every worker reads this first)

You are one Claude Opus 5.5 (HIGH effort) worker in the Amber CriticalPath build for the Kaya AI Grand
Challenge (Round 1 closes 23:45 IST today, 6 Dec 2026). The orchestrator (H1) integrates.

Read, in this order: CLAUDE.md, INTERFACES.md, OWNERSHIP.md, DEMO_SPEC.md, and the section(s) of
`C:/Users/Namya/OneDrive/Documents/Desktop/new hackathon/KICKOFF_v5_Amber_CriticalPath.md` named in your task.

Rules (these override the "no commits" line in CLAUDE.md):
1. Work ONLY inside your own git worktree (given in your task). Verify `pwd` and `git branch --show-current` first.
2. Edit ONLY the files you own. Contract files (cpath/schemas.py, cpath/registry.py, cpath/llm.py,
   cpath/dispatch.py, cpath/mcp_server.py, check.py, pyproject.toml, DEMO_SPEC.md, INTERFACES.md) are H1's:
   if you need a change, describe it in your handoff instead of making it.
3. Python: `C:/dev/cp-venv/Scripts/python.exe` (numpy, scipy, networkx, hypothesis, matplotlib installed).
   Run tests from your worktree root so your copy of `cpath` is imported.
4. Never invent numbers. Synthetic assumptions are labelled synthetic. If something cannot be done, say so.
5. No network calls to model providers, no credentials, no real emails, no pushing, no publishing.
6. Commit small coherent commits on YOUR branch (end messages with
   `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`). Never touch master, never force anything.
7. Before handing off: `C:/dev/cp-venv/Scripts/python.exe check.py` must print CHECK GREEN in your worktree.
8. **Hard stop: hand off by 22:05 IST** (check `date`). Hand off a smaller working slice rather than a broken big one.

Handoff (your final message): files changed; interfaces implemented; tests run with actual results;
known limitations; what H1 must integrate (exact changes to H1 files, if any); blockers; commit id.

## UPDATE 21:10 IST — time constraint lifted
The 22:05 hard stop no longer applies. Correctness and completeness over speed. Finish your CURRENT task to its
acceptance criteria (do not cut corners to hit a time), commit, and hand off. Your next task will come from
orchestration/PLAN.md (full-scope plan, on master). Keep commits small so H1 can merge incrementally.

## UPDATE 22:05 IST — integration rule (two merges were rolled back for this)
Before EVERY handoff: `git merge master` into your branch, then run the WHOLE `python check.py` (not only your
tests). Other workers' modules depend on yours; if you change the shape of anything another module reads,
keep the old shape working (add, do not rename) and document the stable API in your module docstring.
H1 merges only branches that are green against the current master; a red merge is undone immediately.
