# CriticalPath

**Most tools tell you what's late. CriticalPath tells you which late items matter, which fix is worth paying for, and proves each answer.**

<!-- 30-second GIF and video link go here -->

## What it does for a procurement manager

On the demo project (Project Alpha, Hall 2 energization, synthetic data; every number below is recomputed by `python -m cpath.demo --verify`):

- **Catches the $40k mistake.** Air-freighting the UPS costs $40,000 and gains **0 days**: the UPS chain has +30 days of float. CriticalPath marks it ZERO-IMPACT and attaches a certificate that an independent checker re-verifies.
- **Finds the cheapest fix that actually works.** Hall 2 is 7 days late (earliest 19 March 2027, required 12 March 2027). The cheapest certified recovery, expedited review of the shop drawings and the coordination study plus a second install crew, costs **$13,000** and restores **12 March 2027**.
- **Does the job as told, and says what matters.** "Chase every submittal more than a week late" chases all **7** overdue submittals, each email sent only after approval, and flags the **3** whose float puts energization at risk (switchgear shop drawings −7 days, coordination study −4, transformer +3). The other 4 "cannot change the plan", with the float shown as the reason.

## Results

Benchmarks in progress — protocol in [KICKOFF_v5 §8](KICKOFF_v5_Amber_CriticalPath.md). Demo numbers are re-derived by `python -m cpath.demo --verify`.

## Quick start

Requires Python 3.11+.

**Windows (PowerShell)**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .[dev]
python -m cpath.demo            # writes out\decision_card.html
start out\decision_card.html
python check.py                 # imports, independence rules, tests, demo verification
```

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
python -m cpath.demo            # writes out/decision_card.html
open out/decision_card.html     # Linux: xdg-open
python check.py
```

Useful flags: `python -m cpath.demo --verify` (asserts every DEMO_SPEC number, including the ones on screen, and runs the stale-approval scene with a kill after every step; exit code 0/1), `--crash-at K` (kills the chase job after step K and restarts it from its saved state: still exactly 7 emails), `--store DIR` (keep the job's event log and outbox), `--out PATH`.

**Days, not minutes:** `python -m cpath.demo --scene days --crash-at 9` prints the job step by step: Kaya approves the plan; before anything is sent, a vendor email (scripted, synthetic) changes the plan, so the old approval is invalidated and never executed; Kaya approves the new plan; the process is killed after step 9, resumes from its saved state, and the outbox ends with 7 messages and 0 duplicates.

The demo path makes no model calls, so it runs offline. `REPLAY=1` makes any model call serve from `cache/llm/` only (a cache miss is an error, never a live call).

### MCP server (for Amber or any agent)

```bash
python -m cpath.mcp_server      # stdio transport
```

Tools are generated from the analyzer registry (`diagnose`, `recover`, and any analyzer registered later), plus `compile_job`, `verify_certificate` and the job runner (`run_job`). Every tool returns the same JSON envelope: `result`, `sources`, `confidence`, `needs_human` + `reason`, `checks`, `usage`.

Client config (e.g. Claude Desktop `claude_desktop_config.json`; use the venv's Python and the repo path):

```json
{
  "mcpServers": {
    "criticalpath": {
      "command": "C:/path/to/criticalpath/.venv/Scripts/python.exe",
      "args": ["-m", "cpath.mcp_server"],
      "cwd": "C:/path/to/criticalpath"
    }
  }
}
```

On macOS/Linux the command is `/path/to/criticalpath/.venv/bin/python`.

## How to check us

- **Quotes are checked by code.** Every source is a `doc_id` + character span + quote; `cpath.project.quote_ok` requires the quote to equal the document text at that span. `--verify` checks every SourceRef in every envelope.
- **Independent certificate checker.** "7 days late" comes with a negative-cycle certificate (95 − 102 = −7); recovery plans come with a schedule certificate; zero-impact levers with their own claim. `cpath/engine/checker.py` re-verifies each from the raw project data and does not import the solver (`check.py` enforces this).
- **Approvals bound to the plan hash.** Each chase email is drafted, the plan is hashed, and nothing is sent without an `approval_given` for that exact hash. A new email or reply that changes the plan invalidates older approvals; they are reported, never used.
- **Kill/restart test.** The job persists its state after every step and sends through a two-phase outbox with idempotency keys. `python -m cpath.demo --verify --crash-at K` kills it after step K, restarts it, and checks there is no duplicate email.
- **Never overrides an explicit instruction.** Told to chase every submittal more than a week late, it chases all 7, including the 4 that cannot move the date; the better policy is offered as a recommendation only.
- **needs_human.** An unknown job, a missing value, a failed certificate or a plan that cannot meet the date returns `needs_human: true` with the reason instead of a guess.

## Kaya's requirements

| Requirement | How CriticalPath meets it |
| --- | --- |
| Callable by another agent (MCP) | `python -m cpath.mcp_server`; tools generated from the analyzer registry |
| Structured output (JSON) | One pydantic `Envelope` for every analyzer, MCP tool and job (`cpath/schemas.py`) |
| Sources for every answer | `SourceRef` (doc id, span, exact quote) on every fact and constraint, checked by code |
| Confidence + hand-off to a human | `confidence` on every envelope; `needs_human` with a `reason` |
| Models used, cost and latency | No LLM calls in the demo path; job compilation is rule-based tonight; all model calls go through `cpath/llm.py` with cache + ledger (model, tokens, cost, latency in `Envelope.usage`, shown in the card footer) |
| Ask before anything that can't be undone | Emails need an approval bound to the current plan hash |
| Log every action | Append-only event log and action log per job (`--store DIR` to keep them) |
| Keep its own state, resume after restart | Job state saved after every step; kill/restart test (`--crash-at`) |

## Data provenance

All data is **synthetic**: Project Alpha, its companies, people, emails and submittal log are fictional and were prepared by the team. See [DATA.md](DATA.md) (how it was built and how to rebuild it) and [PRIORS.md](PRIORS.md).

## Architecture

A stable core with plug-in registries (`cpath/registry.py`); a new capability is a new file plus one `register_*` call:

- **Analyzers** (`cpath/analyzers/`): `diagnose` (temporal network, Bellman–Ford certificate, Δ*), `recover` (counterfactual levers, zero-impact, cheapest certified plan). Each analyzer automatically becomes an MCP tool.
- **Primitive checkers** (`cpath/checkers/`): deadline, budget, contact policy, approval required. Checked without the solver.
- **Event kinds** (`registry.EVENT_KINDS`): `email_received`, `submittal_reply`, `approval_given`, `approval_revoked`, `tool_failed`, `restart`, `day_advanced`.
- **Card panels** (`cpath/ui/panels/`): Status, Why, Spend, Act. A panel renders only when its analyzer produced a result.
- **Bench suites** (`bench/suites/`).

How the next modules snap in, without editing the core: **V1** risk-aware recovery = `analyzers/risk.py` (runs only when durations have outcome distributions) + probability primitives + Status fields; **V2** ask before you spend = `analyzers/ask.py` + `answer_received` event + an Ask panel; **V3** full job language = more primitives and checkers; **V4** decision-critical verification = `analyzers/verify.py` + a Verify panel.

## Limits

- Deterministic only tonight: durations are single values; no probabilities yet.
- The job compiler is rule-based and covers Kaya's example jobs and close paraphrases; anything else returns `needs_human`.
- Synthetic data only; extraction from arbitrary documents is not in this build.

## Roadmap

V1 risk-aware recovery, V2 value-of-information questions and reservations, V3 typed job language, V4 decision-critical verification, and the public + custom benchmarks: see [KICKOFF_v5](KICKOFF_v5_Amber_CriticalPath.md).

## Team

[names, affiliations]
