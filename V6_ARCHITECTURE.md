# Axiom v6 architecture

Types: `cpath/v6/interfaces.py`. Ownership: OWNERSHIP.md (v6 section). Context: V6_MASTER_CONTEXT.md.

```
 objective text + project (+ events over days)
        |
        v
 [A] interpret ─────────── LLM interpreter (D: router/providers) ─┐   rules interpreter (existing compile.py)
        |                                                         └─> merge: both are proposals, neither is truth
        v
 [A] GoalContract ── validate 5 stages: schema · semantic · constraints · evidence · permissions
        |                 consequential ambiguity ──> clarify (human)          error ──> needs_human
        v
 [A] mission loop (persistent, resumable)
     observe ─> interpret ─> plan ─> select ─> verify ─> request approval ─> execute ─> monitor ─> replan
        |            ^                  |                      |                 |
        |            |                  v                      v                 v
        |            |     [C] meta-controller        [E] certificates     [E] runtime: outbox,
        |            |     candidates x (loss, VOI,       + approvals        reconciliation, crash safety
        |            |     VOC, cost, latency)            bound to versions
        |            |            |
        |            |            v
        |            |     [D] specialist registry: deterministic engines (STN, recover, chance, voi, verify_alloc,
        |            |         CP-SAT, specialists), LLM specialists (extract, semantic check), human
        v            |
 [B] world model: Document -> Claim -> Belief -> Constraint -> Decision -> Approval -> Action
     incremental update on new evidence; invalidates exactly the dependants; verified == full recompute
```

## A. Goal contracts and conductor (H1) — `cpath/v6/contracts.py`, `interpret.py`, `conductor.py`, `service.py`

- **Interpretation** produces proposals from up to two interpreters: the existing rule compiler (lifted into a
  contract) and an LLM interpreter (structured JSON against the `GoalContract` schema, via the D router). The LLM's
  contract does **not** need to match the rules; disagreement is a validation signal (an ambiguity when the
  disagreeing term is consequential), not a rejection.
- **Validation** (independent of the interpreter that wrote the contract):
  1. schema: pydantic + per-kind `params` schemas;
  2. semantic: every `term.text` is an exact substring of the objective; numbers in params appear in the text or
     in cited evidence; units and direction (deadline before/after) are consistent; entity ids resolve in the
     project (with alias resolution);
  3. constraints: the contract is satisfiable in principle (STN check of deadlines vs current schedule is a
     *finding*, not an error); terms do not contradict each other;
  4. evidence: evidence-sourced terms cite spans that pass `quote_ok` and whose claim (B) matches the value;
  5. permissions: actions implied by goals are within `Authority`; spend within limits; anything external or
     irreversible requires approval.
- **Capability composition**: each goal lists required capabilities; the conductor resolves them against the
  specialist registry (D) by capability and `needs`, composing a plan DAG; no predefined workflow lookup required.
  Supported objectives still run their deterministic route (fallback and regression guarantee).
- **Mission loop**: persisted per mission (`var/missions/<id>/`), one loop iteration per `step()`, each phase
  appended to the trace with its actor (llm / deterministic / human / environment). Restart resumes from state.

## B. World model (H1) — `cpath/v6/world.py`, `claims.py`

- Nodes and edges as in `interfaces.py`. Claims come from existing evidence extraction (rules) and optionally an
  LLM extractor; every claim keeps its exact span, speaker, authority, date kind (required / committed / forecast /
  actual), conditions and alternative readings. **Semantic validation**: the claim's value must be derivable from
  its quote by a deterministic parser (dates, quantities) or confirmed by an independent semantic check, not just
  "quote present".
- Beliefs aggregate claims per (subject, attribute) by authority, recency, supersession and condition status;
  conflicts are kept, not resolved silently.
- Constraints are derived from beliefs and project structure; the world model can emit a `ProjectState` for the
  existing engines.
- Incremental update: on a new document, compute the changed beliefs, the constraints derived from them, and the
  decisions / approvals depending on those (transitive closure); invalidate only those; property-tested against a
  full rebuild (same beliefs, constraints and validity flags).

## C. Meta-controller (H1) — `cpath/v6/meta.py`

Decision problem at each step: choose a ∈ A(s) (admissible actions) minimising
`E[L_downstream | a] + c_direct(a) + c_latency(a)`, where downstream loss comes from the existing engines
(delay loss x P(late) from `chance`/`stochastic`, exact belief enumeration from `voi`/`belief`, recovery cost from
`recover`, CP-SAT bound gaps from `opt`). Actions and their values:
- **VOI** for investigate / verify / clarify: `VOI = E_now[L] − E_y[min_a E[L | y]]` over the joint belief (exact when
  the scenario count is within the enumeration cap, otherwise bounded by the information-free optimum and the
  perfect-information optimum).
- **VOC** (value of computation) for compute / invoke model: expected loss reduction from a better solution or
  interpretation, bounded with measured tool statistics: for CP-SAT `VOC <= gap_proven x loss rate`; for an LLM
  interpretation, `VOC <= P(misinterpretation) x consequence`, with P taken from **measured** error rates (C7 dev,
  validation disagreement), never from model self-confidence.
- **Reserve**: price of keeping an expiring option vs expected value of the option after information arrives
  (existing reservation logic generalised).
- Exact finite-horizon expectimax when the state/action/outcome product is within cap; otherwise documented
  bounded lookahead (depth 2) with conservative estimates. Every number carries an `Estimate.source`.
- **Mandatory overrides** (applied before economics): authorization requirements, engineering/legal mandatory
  verification (`Fact.mandatory_verification`), hard constraints, spend limits, safety. Inadmissible candidates are
  shown with their reasons.

## D–H (GPT-6.2 Sol High workers) — see their prompts in `orchestration/v6/prompts/`

- **D** providers in `cpath/llm.py` (router, structured outputs, cache/replay, accounting, timeouts, retries,
  cancellation, hard spend caps; API/local providers; vendor CLIs only as evaluation-only providers, off in product)
  and the typed specialist registry (`cpath/v6/specialists.py`) wrapping existing engines.
- **E** certificates (`cpath/v6/certs.py`) + runtime/API: approvals bound to evidence/action/plan versions with
  expiry, crash/duplicate/stale/injection tests, v6 mission API endpoints over `cpath.v6.service`.
- **F** C7 benchmark: ≥ 60 sealed held-out multi-day workflows + dev set, simulator and independent evaluator in
  `gen/c7/` (must not import `cpath`).
- **G** evaluation: matched baselines, paired statistics, ablations (v6 without VOC routing), C5/C7 priority.
- **H** frontend: Mission Control, Digital Twin, Decision Intelligence, Risk Lab, Evidence & Trust, Research Lab,
  Judge Mode; backend-driven, labelled live / simulated / replay.

## Mission API (implemented by E over H1's `cpath.v6.service`; consumed by H)

| Method | Path | Service call |
| --- | --- | --- |
| POST | `/api/v6/missions` `{objective, project_path, model_budget_usd?}` | `create_mission` -> MissionView |
| GET | `/api/v6/missions` | `list_missions` |
| GET | `/api/v6/missions/{id}` | `get_view` |
| POST | `/api/v6/missions/{id}/step` | `step` (one loop iteration) |
| POST | `/api/v6/missions/{id}/run` | `run_until_blocked` (bounded steps) |
| POST | `/api/v6/missions/{id}/events` `{kind, payload}` | `inject_event` (judge: delay, contradictory document, option expiry, tool failure, restart) |
| POST | `/api/v6/missions/{id}/clarify` `{ambiguity_id, answer}` | `clarify` (human session only) |
| POST | `/api/v6/missions/{id}/approvals/{approval_id}` | `approve` (human session only; signed; never via MCP) |
| GET | `/api/v6/missions/{id}/world` | `world_graph` (nodes + edges for the evidence graph) |
| GET | `/api/v6/missions/{id}/decision` | `decision_view` (candidates with loss/VOI/VOC/cost/admissibility) |
| GET | `/api/v6/specialists` | registry specs + measured stats |
| GET | `/api/v6/decision/sweep` `?param=…` | meta-controller sweep for heatmaps |
