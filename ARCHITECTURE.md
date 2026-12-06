# Architecture

CriticalPath is a **stable core with plug-in registries**. The core (`cpath/schemas.py`, `cpath/registry.py`,
`cpath/project.py`, `cpath/llm.py`, `cpath/dispatch.py`, `cpath/mcp_server.py`) is frozen and owned by one person.
Every capability is a separate file that registers itself at import time. Adding one means adding a file and one
`register_*` call, without editing the core. Field-by-field definitions are in [CONTRACT.md](CONTRACT.md).
Modules marked *in progress* are being built in parallel and are not on master yet.

## 1. Data flow: one job, end to end

```
 job text ("Why is Hall 2 late?", "Chase every submittal more than a week late", ...)
    |
    v
 compile          cpath/ir/compile.py        rule-based text -> typed JobProgram (objective + primitives);
    |                                        not understood -> NeedsHuman(reason), never a guess
    v
 typecheck        cpath/ir/compile.py        every milestone / package / hall must exist in the project
    |
    v
 route            cpath/dispatch.py ROUTES   diagnose_only -> diagnose   min_cost -> recover   chase -> job runner
    |                                        unknown objective -> needs_human "not supported yet"
    v
 engines          cpath/engine/stn.py        simple temporal network: distance graph, Bellman-Ford,
    |             cpath/analyzers/*.py       schedule, float, binding chain, counterfactual levers,
    |             cpath/runtime/jobs.py      exact enumeration of lever subsets; resumable chase job
    v
 independent      cpath/engine/checker.py    re-verifies every certificate from the raw project data
 checkers         cpath/checkers/*.py        one checker per primitive type (deadline, budget, contact policy,
    |                                        approval required, scope); a primitive with no checker = failed check
    v
 Envelope         cpath/schemas.py           {result, sources, confidence, needs_human, reason, checks, usage}
```

1. **Evidence.** A project (`ProjectState`) holds the documents, and facts that point into them with a character span
   and an exact quote. `cpath.project.quote_ok` checks that each quote equals the document text at that span.
   Activities, precedences, milestones and levers cite the facts they rest on (`fact_ids`), so every constraint an
   engine uses carries its `SourceRef`s.
2. **Compile.** `cpath.ir.compile.compile(text, state)` recognises Kaya's example jobs and close paraphrases (chase
   overdue submittals; order a package by a date within a budget; recover a milestone, optionally within a budget;
   diagnose what is late). Anything else raises `NeedsHuman` with the reason.
3. **Route.** `dispatch.ROUTES` maps the objective to an engine. Later objectives plug in by adding one entry
   (for example a risk analyzer for `min_expected_loss`).
4. **Engines.**
   - `diagnose` builds the distance graph (`t[to] - t[from] <= w`, nodes `Z`, `<act>.s`, `<act>.f`). It computes
     earliest and latest times, total float and the binding chain. When a milestone is late, it extracts the
     negative cycle (Bellman-Ford) as an **infeasibility certificate**: on Project Alpha a 13-edge cycle with
     total −7, which is "7 days late".
   - `recover` measures each lever alone. A lever that does not move the milestone gets a **zero-impact
     certificate**. It then enumerates every compatible lever subset (up to 16 levers) to find the cheapest one
     that meets the deadline (and the budget, if given), returned with a **feasible-schedule certificate**.
   - The **chase job** (`cpath/runtime/jobs.py`) is a step machine (see section 2).
5. **Independent checks.** `cpath/engine/checker.py` does not import the solver; `check.py` fails the build if it
   does. The checker re-derives every edge weight from the raw project data, re-adds the cycle and re-checks the
   schedule. `dispatch.check_all` then runs the registered checker of **every** primitive in the job. A plan is
   accepted only if all of them pass. Otherwise `needs_human` is set with the failing checks as the reason.
6. **Envelope.** The same JSON shape comes back from the Python API, the MCP server and the demo.

## 2. Runtime: jobs that run for days

The chase job (Kaya example 1.1, with the restart behaviour of example 1.3) is built so that a kill at any point is
safe.

- **Durable store** (`cpath/runtime/store.py`), one directory per job (default `var/<job_id>/`):
  `events.jsonl` (append-only event log), `actions.jsonl` (append-only log of every step), `outbox.jsonl` (send
  intents and deliveries) and `state.json` (a `JobState` snapshot written atomically with a temp file and
  `os.replace`). Appends are flushed and fsync'ed.
- **Step machine** (`run_job`). Each step is chosen from the persisted state alone. In order: `init` (copy the
  submittal log), `assess_risk` (total float per gated activity, taken from the `diagnose` analyzer), `plan` (draft
  one email per qualifying submittal), `ingest_event`, `deliver`, `send_intent`. State is saved after every step,
  so a restart resumes at the next step. `--crash-at K` in the demo raises a simulated kill after step K.
- **Plan-hash approvals** (`cpath/runtime/approvals.py`). `plan_hash` = sha256 of the canonical JSON of every
  drafted message. A send happens only if an `approval_given` exists for the **current** hash (by action id or the
  batch wildcard `*`). When an event changes the plan (for example a vendor email about a submittal), the hash
  changes. Older approvals are then reported as invalidated and never executed.
- **Idempotent outbox** (`cpath/runtime/outbox.py`). Key = sha256(job id, action id). Sending has two phases: record
  the intent, deliver, then record the delivery. On restart, an intent without a delivery record is reconciled by
  asking the transport whether that key already arrived. The mock transport (a file mailbox) also refuses
  duplicate keys. The demo's kill-after-every-step sweep checks that the outbox ends with 7 messages and 0
  duplicates.
- **Explicit instructions win.** "Chase every submittal more than a week late" compiles to
  `ContactPolicy(all_overdue, overdue_days=7)`, so all 7 qualifying submittals are chased. The report marks which
  put the schedule at risk (float <= 5 days) and which cannot change the plan. A narrower policy is offered only as
  a recommendation.

## 3. Plug-in registries

| Registry | Members today | Planned members (in progress, not merged) |
| --- | --- | --- |
| Analyzers (`cpath/analyzers/`) | `diagnose`, `recover` | `risk` (needs duration outcomes), `ask` (needs questions) |
| Primitive checkers (`cpath/checkers/`) | `deadline`, `budget`, `contact_policy`, `approval_required`, `scope` | risk checks |
| Event kinds | `email_received`, `submittal_reply`, `approval_given`, `approval_revoked`, `tool_failed`, `restart`, `day_advanced` | |
| Card panels (`cpath/ui/panels/`) | Status, Why, Spend, Act | Risk, Ask, Reserve |
| Bench suites (`bench/suites/`) | none yet | public and custom suites |

An analyzer declares `needs`, for example `{"durations.outcomes"}`. It runs only on projects that have that data
(`registry.applicable_analyzers`), so a deterministic project never sees a half-working risk panel. A panel renders
only when its analyzer produced a result.

## 4. Models

`cpath/llm.py` is the only path to a language model. It caches every reply under `cache/llm/` and records model,
tokens, cost and latency in `Envelope.usage`. `REPLAY=1` serves from the cache only; a cache miss is an error,
never a live call. **No provider is wired in this build, and the demo path makes no model calls.** The job compiler
is rule-based (`JobProgram.compiler = "rules"`).

## 5. MCP: callable by another agent

`python -m cpath.mcp_server` serves the tools over stdio. They are generated from the analyzer registry, so a newly
registered analyzer becomes a tool with no server change. The tools are `diagnose`, `recover`, `do_job`,
`compile_job` and `verify_certificate`, plus the job tools `run_chase_job`, `approve_job` and `job_log`.
`project_path` is restricted to `.json` files inside the repo. Tool errors come back as `needs_human` envelopes,
never as exceptions.

To show that another agent can really call it, `examples/mcp_client.py` uses the official `mcp` client SDK. It
spawns the server over stdio, lists the tools, and calls `diagnose`, `recover` and
`do_job("Why is Hall 2 late?")`. It then passes the returned certificate to `verify_certificate` (passes) and a
forged copy with one edge weight changed (rejected). `tests/test_examples.py` runs this in the gate.
`examples/mcp_config.json` is the host config entry (Claude Desktop / Claude Code `mcpServers`).

## 6. Gate and commands

`python check.py` (or `python tasks.py check`, or `make check`) is the gate. It loads every plugin, enforces the
independence rules (nothing in `gen/` or `bench/oracle*` imports `cpath`; the certificate checker does not import
the solver), runs pytest, and runs `python -m cpath.demo --verify`. That last step re-derives every
[DEMO_SPEC](DEMO_SPEC.md) number, including the ones on screen. `tasks.py` lists the other targets.
