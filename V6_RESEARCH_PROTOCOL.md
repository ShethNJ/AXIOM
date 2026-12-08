# Axiom v6 research protocol (DRAFT — frozen by H1 before any final held-out run)

Status: **draft**. Workers F (C7) and G (evaluation) propose concrete text in their sections; H1 reviews, commits a
frozen version with its git hash, and only then may held-out runs start. Amendments after freezing are appended,
dated, and never rewrite earlier text (as in `bench/public/SCHEDBENCH_V2_PROTOCOL.md`).

## 1. Research questions

- RQ1 (autonomy): does Axiom v6 complete unseen multi-day construction objectives (C7) more often, at lower modeled
  regret, with zero unauthorized actions and zero duplicate/lost side effects, than matched baselines?
- RQ2 (economic decisions): does the meta-controller keep or improve C5 regret relative to v5?
- RQ3 (value of computation): does VOC routing reduce model/compute cost at equal or better decision quality
  (ablation: v6 without VOC routing)?
- RQ4 (preservation): existing results (C1–C6, C8, P1–P3, SCHEDBench v2) do not regress.

## 2. Systems (matched wherever applicable: same model backbone, information, tools, action space, authorization constraints and compute budget)

1. Direct frontier LLM (text in, actions out).
2. Frontier LLM + Python and solver access (sandboxed).
3. Conventional LLM conductor using Axiom's specialist tools (no meta-controller, no world-model invalidation).
4. Deterministic Axiom v5 (rules compiler + existing routes; `needs_human` where unsupported).
5. Axiom v6 without value-of-computation routing.
6. Axiom v6 complete.

## 3. Benchmarks

- **C7 unseen workflows (new, worker F)**: ≥ 60 sealed held-out + separate dev workflows across procurement,
  compliance, logistics, installation, approvals, resource conflicts and unfamiliar combinations; event streams with
  supplier delays, contradictory evidence, missing documents, expiring offers, tool failures, restarts.
  Independent ground truth and evaluator (`gen/c7/`, must not import `cpath`).
- C5 (existing, held-out 150), and regression on C1–C6, C8, P1–P3, SCHEDBench v2 (existing protocols unchanged).

## 4. Metrics (C7; definitions finalised by F, frozen by H1)

Objective completion (binary per workflow, evaluator-defined), modeled economic regret vs the reference policy,
feasibility, budget compliance, evidence correctness (claims used match ground-truth facts), recovery after
disruption, unauthorized actions (count; any > 0 is reported per system), duplicate / lost side effects, model
tokens, API-equivalent cost and actual spend, wall-clock latency.

## 5. Statistics

Wilson 95 % for proportions; paired comparisons on shared items: exact McNemar for binary, cluster bootstrap
(B = 10,000, seed 20261208, cluster = workflow family) for regret differences; no multiplicity-free claims beyond the
pre-declared primary comparison: **v6 complete vs conventional LLM conductor (system 3) on C7 held-out completion**.

## 6. Integrity rules

Evaluated agents never see answers; graders are not modified to favour Axiom; baselines are not weakened; every run
produces item-level records; negative results are reported; diagnostic / dev / held-out are labelled; model
spend requires explicit user authorization and a budget; quota stops are "not attempted", not failures.
