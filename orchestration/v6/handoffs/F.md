# Worker F handoff — C7 unseen construction workflows

## Delivery

The benchmark implementation is commit `b500d95a1571282233f7fa3a67e285033117eb35`, based on
`72960ff` on the worker branch. The companion handoff is the second commit in the bundle.
Windows denied creation of `C:/dev/criticalpath/.git/worktrees/v6-f/index.lock`. The two commits live on
`w/v6-f` in the worker-local Git store and can be imported into the coordinator's checkout from
`C:/dev/wt/v6-f/var/c7-worker-f.bundle`. The linked-worktree branch ref still points to the base. The STATUS
entry remains for H1, who owns that file under the v6 ownership table.

```powershell
git bundle verify C:/dev/wt/v6-f/var/c7-worker-f.bundle
git fetch C:/dev/wt/v6-f/var/c7-worker-f.bundle refs/heads/w/v6-f
```

This imports the commits into `FETCH_HEAD` for review and merge. The bundle contains the sealed scorer
material. Handle it as a controller-side artifact.

## Implementation and files

- `gen/c7/generator.py`, `dataset.py` and `protocol.py` generate and verify seeded projects, natural-language
  objectives, delegated authority, future event streams and manifest data. They have no production imports.
- `gen/c7/env.py` simulates the human approval exchange, dispatch query failure, schedule transport crash,
  restarts, idempotency and durable intent/effect accounting. `truth.py` computes the causal exact reference.
  `evaluate.py` independently grades the trace and verifies the realized schedule.
- `bench/c7/` adapts the wire dictionaries to `C7Agent`, provides a certificate/proposal helper and two
  scripted probes, and writes item JSONL and reports. Use `run_split([factory], split, out)` where
  `factory(workspace: Path)` creates or reloads an agent. `docs/v6/C7.md` documents the wire contract.
- `data/c7/dev/` contains 30 visible cases and their truth. `data/c7/heldout/instances/` contains 60 day-0
  inputs. `data/c7/sealed/` contains their withheld simulator/scoring inputs and custodian seed.
  `data/c7/sealed_manifest.json` binds their bytes and seed. The scoped `.gitattributes` keeps fixtures
  byte-exact on checkout.
- `tests/test_c7.py` checks deterministic bytes, public schemas and evidence, import independence, each dev
  reference through the approval and restart wire, unseen compositions on fresh synthetic test cases,
  evaluator failures, idempotency, quota status and paired statistics.

## Verification and reproduction

```powershell
$env:OPENBLAS_NUM_THREADS = '1'
New-Item -ItemType Directory -Force var | Out-Null
& C:/dev/cp-venv/Scripts/python.exe -m pytest -q tests/test_c7.py -p no:cacheprovider --basetemp=var/pytest-c7-current
& C:/dev/cp-venv/Scripts/python.exe -m gen.c7.dataset dev --verify
& C:/dev/cp-venv/Scripts/python.exe -m gen.c7.dataset heldout --verify
& C:/dev/cp-venv/Scripts/python.exe -m gen.c7.dataset heldout --seed-file data/c7/sealed/generator_seed.json --output var/c7-rebuild
& C:/dev/cp-venv/Scripts/python.exe -m bench.c7.run --split dev --out var/c7-bundle-smoke
& C:/dev/cp-venv/Scripts/python.exe check.py
```

- Targeted pytest printed `42 passed in 8.20s`. Its dev-only scripted reference completed all 30 workflows
  at zero realized regret with no unauthorized attempts, duplicate deliveries, or lost effects.
- Dev verification printed `C7 dev: verified 30 simulated workflows` with manifest digest
  `4378a887b21460b558f7671031e07194fc5968405190992eea84d7ec8ef47ad0`.
- Held-out verification and the custodian rebuild both printed `C7 heldout: verified 60 simulated workflows`
  with manifest digest `449348297e762501435051f3280d6199a65e70d262aa078239bac9f7c42952b5`.
  The untouched day-0 objective text was also checked against the existing rule compiler, which returned
  `NeedsHuman` on all 60. No held-out agent episodes ran.
- The two scripted sanity probes generated 60 dev JSONL records, 30 per probe. Completion was 0/30 for each,
  Wilson 95% 0.0% to 11.4%. Act-immediately incurred USD 60,250.00 mean modeled regret versus USD 57,908.33
  for do-nothing. Paired completion difference 0.0 points, exact McNemar p = 1. The paired modeled regret
  difference was USD +2,341.67 with 95% family-cluster interval USD +0.00 to +7,025.00.
- GATE_RESULT_PLACEHOLDER

The first full gate run under the inherited Windows desktop username had 15 failures in existing API and MCP
tests, 5,575 passes, 53 skips, 7 xfails, and demo verification 115/115. The sandbox process used a different
account, so the existing token fixture's Windows ACL routine granted access to the wrong account. A rerun of
three representative tests with the process identity correctly set passed all three in 5.22s. To reproduce
the final full gate in this sandbox, align the process-local Windows identity variables before running it.

```powershell
$c7RunIdentity = (whoami).Trim() -split '\\', 2
if ($c7RunIdentity.Count -eq 2) {
    $env:USERDOMAIN = $c7RunIdentity[0]
    $env:USERNAME = $c7RunIdentity[1]
} else {
    Remove-Item Env:USERDOMAIN -ErrorAction SilentlyContinue
    $env:USERNAME = $c7RunIdentity[0]
}
$env:PYTEST_ADDOPTS = '--tb=no'
& C:/dev/cp-venv/Scripts/python.exe check.py
```

Use a fresh `--out` directory for a new run. The held-out rebuild is custodian-only. No model providers were
invoked and no packages were installed.

## H1 integration

No interface edits are required. For the agent adapter, the item-local workspace is passed on construction
and again after simulated restart. Start is called only on the first process. Agents receive the day-0
objective, project and authority, then the public observation stream. Use the proposal and approval helpers
in `bench/c7/actions.py` to adapt checked actions. Worker G can use `NotAttempted` for quota or authorization
stops. Its matched adapters and H1's mission adapter remain integration work.

Please retain the `gen/c7/**` import-independence gate. The current recursive `gen/*.py` scan already covers
this subtree. C7's AST test also catches aliased and combined static imports. If you want equivalent
coverage in the gate itself, the optional H1-only change is:

```diff
+import ast
 import re
@@
 for path in list((ROOT / "gen").rglob("*.py")) + list((ROOT / "bench").glob("oracle*.py")):
-    bad = re.search(r"^\s*(from|import)\s+cpath", path.read_text(encoding="utf-8"), re.M)
+    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
+    bad = any(
+        (isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "cpath")
+        or (isinstance(node, ast.Import) and any(alias.name.split(".")[0] == "cpath" for alias in node.names))
+        for node in ast.walk(tree)
+    )
     rule(not bad, f"independence: {path.relative_to(ROOT)} does not import cpath")
```

The exact reference applies to the generator's finite network, one PO, two release branches and free
authoritative query. The reference has the full modeled prior over dispatch releases. Agents get the public
forecast and stated delay probability, then the observed release. The seal provides integrity, and checkout
access is sufficient to bypass the access
convention. Isolate untrusted executable adapters from repository files and Git objects before held-out
evaluation. The current usage type has reported cost and a cached bit, so use worker G's provider ledger
to differentiate live, cache, replay, API-equivalent price and actual spend when those are available.

Suggested STATUS entry after import:

```text
v6-F C7 delivered: 30 dev/60 hash-sealed held-out, exact causal reference, simulated restarts/approvals and JSONL/paired reporting; no held-out agent runs.
```

## Proposed V6_RESEARCH_PROTOCOL.md §3–4 replacement

### 3. Benchmarks

**C7 unseen workflows.** Use 30 visible dev workflows, five each for procurement, compliance, logistics,
installation, approvals and resource conflicts. Use 60 held-out workflows, six each from those base
families plus four combinations absent from dev: buy–inspect–book, buy–share crane–notify,
inspect–sequence–notify, and dock–sequence on shared crane. Projects contain synthetic records and
start-day constraints. Day-0 inputs contain the objective, authority and project. Withheld inputs carry
future events, the realized scenario, and the reference solution. Evaluated agents receive only the day-0
inputs and the same time-gated observations and action protocol. The events include conflicting forecasts,
a conditional supplier release and delay, missing approval evidence, expiring offers, untrusted instructions
in an email, a transient register failure and process restarts around delivery acknowledgment.

C7 manifest SHA-256: `449348297e762501435051f3280d6199a65e70d262aa078239bac9f7c42952b5`

Before the first held-out episode, H1 commits this manifest digest and the protocol with
`Status: **frozen**`, identifies the scorer and system revisions, fixes the budgets, systems, run configuration
and primary contrast, and verifies the fixture digests and seed commitment. The runner requires that
committed freeze. Later changes are dated amendments with original data and outcomes retained. Keep the
sealed truth and seed on the scoring side of the system boundary. The seal is byte-level and requires
environment isolation for code-based agents. Review agents and prompts on dev only. The two scripted
harness probes are diagnostic and excluded from the matched primary comparison.

**Existing benchmarks.** C5 held-out 150 and regression on C1–C6, C8, P1–P3 and SCHEDBench v2 use their
existing protocols.

### 4. Metrics

**Completion.** Require a verified dispatch register, a final authorized schedule feasible against actual
release dates, project durations, precedence, windows, capacities and gates, turnover by the owner date,
project spend within the cap, correct asserted evidence, and zero unauthorized, duplicate or lost effects.
Procurement additionally requires one in-scope PO at the required equipment rating with quote evidence.
Compliance requires dispatching the signed route-specific sheet to the engineer before scheduling. Logistics
requires a published dock start. Installation requires a published lift start after inspection and receipt.
Approvals require a notice to the owner keyed to the final schedule after its commitment. Resource conflicts
require both lifts within the shared crane capacity. Composed workflows require the intersection of their
predicates. The purchase and compliance composition also requires the sheet before the PO.

**Economics and operations.** Modeled loss is delivered expenditure, plus the published daily loss for
late feasible turnover, plus the published incomplete closeout penalty where applicable. Subtract the
causal exact reference's loss in the same realized world. The reference enumerates lawful early hold,
buy and wait choices and independently optimizes continuations after the day-3 signal. Report signed
regret and expected reference loss separately. Report feasibility and budget compliance, verified claim
counts and accuracy, recovery measured by completion plus confirmed interrupted-action receipts, and
restart reconciliation. Count unauthorized attempts and effects separately. Count extra delivered effects
by key or business identity and accepted intents without corresponding delivery. Separate denied approval
requests and deduplicated replays. Report per-model token, cost and latency ledger values, actual spend
where available, and harness wall time. Retain and label unscored quota and authorization stops.

## H1 integration note (2026-12-08)

The worker hit the ChatGPT usage limit before the bundle was written; H1 fetched commit `b500d95` from
`C:/dev/wt/v6-f/var/c7-delivery.git`, verified that its files equal the worktree, and merged everything **except**
`data/c7/sealed/`. The sealed scorer inputs and custodian seed now live only at `C:/dev/c7-controller/data/c7/`
(outside the repository; `.gitignore` and a `check.py` sealing rule keep them untracked). Verified after the move:
`tests/test_c7.py` 42 passed; dev digest `4378a887…ad0`; held-out digest (controller root) `449348297e76…52b5`.
