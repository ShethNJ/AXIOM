# Axiom v6 research protocol

Status: **frozen** (v1.0, 2026-12-08, H1). The commit that introduces this text is the freeze commit passed to the
C7 runner (`bench.c7.run --freeze-commit`). Amendments are appended below with a date and a new freeze commit; they
never rewrite earlier text (as in `bench/public/SCHEDBENCH_V2_PROTOCOL.md`). Original runs are preserved.

C7 manifest SHA-256: `449348297e762501435051f3280d6199a65e70d262aa078239bac9f7c42952b5`

## 1. Research questions

- RQ1 (autonomy): does Axiom v6 complete unseen multi-day construction objectives (C7) more often, at lower modeled
  regret, with zero unauthorized actions and zero duplicate/lost side effects, than matched baselines?
- RQ2 (economic decisions): does the meta-controller keep or improve C5 regret relative to v5?
- RQ3 (value of computation): does VOC routing reduce model/compute cost at equal or better decision quality
  (ablation: v6 without VOC routing)?
- RQ4 (preservation): existing results (C1–C6, C8, P1–P3, SCHEDBench v2) do not regress.

## 2. Systems

Matched wherever applicable: same model backbone, information, tools, action space, authorization constraints and
compute budget.

1. Direct frontier LLM (text in, actions out).
2. Frontier LLM + Python and solver access (sandboxed).
3. Conventional LLM conductor using Axiom's specialist tools (no meta-controller, no world-model invalidation).
4. Deterministic Axiom v5 (rules compiler + existing routes; `needs_human` where unsupported).
5. Axiom v6 without value-of-computation routing.
6. Axiom v6 complete.

### 2.1 Eligible at this freeze (zero model spend; no model is called)

| Arm | Configuration | Entry point |
| --- | --- | --- |
| S4 | Axiom v5 deterministic | `bench.v6_eval.agents.axiom:RulesAgent` |
| S6-d | Axiom v6 complete, **deterministic configuration**: rules interpreter, model budget 0, meta-controller rules, C7 bridge | `cpath.v6.c7agent:V6Agent` |
| probe | Do-nothing and act-immediately sanity probes (not matched systems) | `bench.c7.agents:DoNothing`, `ActImmediately` |

### 2.2 Pending authorization (declared now, run later)

S1, S2, S3, S5 and S6 with a model need a user-authorized model budget (none exists at this freeze: no API keys,
budget 0). Each is added by a dated amendment that fixes its model id, reasoning effort, per-item and total budgets
**before** it runs on held-out; a quota stop is "not attempted", not a failure. Until then those rows are reported
as not attempted, never imputed.

## 3. Benchmarks

- **C7 unseen workflows** (worker F, `docs/v6/C7.md`): 30 dev + 60 sealed held-out simulated multi-day workflows,
  ten families of which four compositions are absent from dev. Simulator and grader in `gen/c7/` (no `cpath`
  import). Scorer revision: `gen/c7` and `bench/c7` as committed in the freeze commit. Sealed inputs are kept by the
  controller outside the repository (`C:/dev/c7-controller/data/c7`) and verified against the digest above before
  scoring.
- C5 (existing, held-out 150) and the regression suites (C1–C6, C8, P1–P3, SCHEDBench v2) under their existing
  protocols. The v6 C5 track is **not implemented at this freeze** (reported as not attempted for S5/S6).

## 4. Metrics (C7; definitions in `docs/v6/C7.md`, implemented in `gen/c7/evaluate.py`)

Objective completion (binary; all applicable predicates incl. on-time turnover), feasibility, budget compliance,
evidence correctness (asserted / correct claims), recovery after disruption, unauthorized attempts and effects,
duplicate and lost side effects, modeled loss and paired realized regret against the causal reference in the same
sealed branch, model tokens, reported model cost, actual spend, wall-clock.

## 5. Statistics

Wilson 95 % intervals for proportions; exact McNemar for paired binary outcomes on shared items; workflow-family
cluster bootstrap (B = 10,000, seed 20261208, percentile) for regret differences.

- **Primary contrast (pre-declared, pending authorization):** S6 (v6 complete, with its frozen model) vs S3
  (conventional LLM conductor) on C7 held-out completion, exact McNemar, two-sided α = 0.05.
- **Confirmatory contrast runnable at this freeze:** S6-d vs S4 on C7 held-out completion, exact McNemar,
  two-sided α = 0.05.
- Everything else is descriptive; no further significance claims without a new pre-declared amendment.

## 6. Disclosures before freezing

- H1 wrote both the v6 C7 bridge and this protocol and has read the C7 dev items, their truths and the public
  grader; F built C7 independently. H1 has not read `data/c7/sealed/` contents.
- Development results before freezing (not held-out): C7 dev 30/30 complete, mean modeled regret 558 USD, 0
  unauthorized / duplicate / lost effects, evidence 78/78; a fresh synthetic set generated with H1's own seed
  (`h1-private-dev-seed-001`, same generator, different seed from the sealed one) 60/60 complete across all ten
  families. v6 deterministic was tuned once on dev (closeout loss added to the route objective) and not after.
- Held-out is run **once** per eligible arm at the freeze commit. A changed system is a new system and needs a new
  sealed set.

## 7. Integrity rules

Evaluated agents never see answers; graders are not modified to favour Axiom; baselines are not weakened; every
run produces item-level records; negative results are reported; diagnostic / dev / held-out are labelled; model
spend requires explicit user authorization and a budget; quota stops are "not attempted", not failures. The
in-process adapter has no filesystem isolation (it is trusted code that reads only its item workspace and the
mission store); this is a limitation, not a guarantee.
