# Axiom v6 interfaces

The code is the contract: **`cpath/v6/interfaces.py`** (types) and **`cpath/v6/service.py`** (mission facade).
This file explains them and records changes. Only H1 edits either file; request changes in your handoff.

## Types (cpath/v6/interfaces.py)

| Type | Producer | Consumers | Notes |
| --- | --- | --- | --- |
| `GoalContract`, `ContractTerm`, `Goal`, `Ambiguity`, `CompletionCondition`, `Authority`, `ValidationIssue` | A | C, E, H, G | `term.text` must be an exact substring of `objective_text`; `content_hash()` binds approvals |
| `Estimate` | everyone | C | every number the meta-controller uses says `source` (measured / prior / conservative / unknown) and `n` |
| `SpecialistSpec`, `SpecialistResult`, `SpecialistRegistry` | D | A, C, H | wraps existing engines; `stats()` returns measured cost/latency/success from the call log |
| `ModelRequest`, `ModelReply` | D | A, B | `mode` is live / cache / replay / scripted; scripted is a test double and never shown as live |
| `ClaimNode`, `BeliefNode`, `ConstraintNode`, `DecisionNode`, `ApprovalNode`, `ActionNode`, `WorldDelta`, `WorldModel` | B | A, C, E, H | external text is `trust="untrusted"` |
| `CandidateAction`, `DecisionRecord` | C | A, E, H, G | `method` names the algorithm; inadmissible candidates keep their reasons |
| `ActionCertificate` | E (issued from C's record) | E checker, H | checkable without the planner; `hash` = canonical hash of everything except `hash` |
| `TraceStep`, `MissionView` | A | E (API), H | `mode` says live / cache / replay / deterministic |
| `EnvAction`, `EnvObservation`, `C7Agent` | F | G, A (adapter) | agents under test never see ground truth |

## Mission facade (cpath/v6/service.py)

`create_mission`, `list_missions`, `get_view`, `step`, `run_until_blocked`, `inject_event`, `clarify(human)`,
`approve(human, plan_hash_prefix)`, `world_graph`, `decision_view`, `decision_sweep`. HTTP mapping: see
V6_ARCHITECTURE.md "Mission API". `clarify` and `approve` are human-only (E enforces with the existing human
session; never exposed over MCP).

## Model access (D, in cpath/llm.py)

Keep `cpath.llm.call(prompt, model, **params)` working (existing callers). Add
`cpath.llm.request(req: ModelRequest) -> ModelReply` with routing, structured output, cache/replay, accounting,
timeouts, retries, cancellation and hard spend caps (per call and per mission). With no provider configured it
returns `ModelReply(ok=False, error="not configured", mode="live")` or raises `NotConfigured` (documented), and
`REPLAY=1` keeps serving only the cache. A `scripted` provider for tests is registered only inside tests.

## Change log

| Date | Change | By |
| --- | --- | --- |
| 2026-12-08 | v6.0 initial | H1 |
| 2026-12-08 | `service.create_mission(..., *, evaluation_context=None)` (benchmark harnesses only; `{"track": "c7", "authority": ...}` runs the C7 bridge `cpath/v6/c7bridge.py`); event `evaluation_observation` (evaluation missions only, never API/MCP); event `question_answered {question_id, answer}` added to the environment events (API/MCP allowed list in `cpath/runtime/mission_input.py`) | H1 |
