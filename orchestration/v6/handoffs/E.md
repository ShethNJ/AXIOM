# Worker E handoff

Worktree `C:/dev/wt/v6-e`, branch `w/v6-e`, base `72960ff`. Git rejected staging in this sandbox with `fatal: Unable to create 'C:/dev/criticalpath/.git/worktrees/v6-e/index.lock': Permission denied`. The implementation and handoff are in the worktree. There is no worker commit ID.

## Delivered

- `cpath/v6/certs.py` issues canonical action certificates and checks them against execution-time state. The checker validates the current payload and versions, document spans, independent primitive and engine verdicts, modeled loss arithmetic, choice among the recorded admissible alternatives, and the stored human approval. `authorize_dispatch` prepares a consumed approval after every verdict passes.
- `cpath/runtime/approvals.py` and `cpath/runtime/human.py` add the typed binding, scoped human-channel signing, signature verification, invalidation reasons, expiry and single-use transitions. The existing job approval APIs still work.
- `cpath/api.py`, `cpath/cli.py`, `cpath/mcp_server.py`, `cpath/runtime/mission_input.py` and `cpath/runtime/replay.py` expose the mission facade, restrict human decisions to authenticated entry points, and match replay requests to recorded fixtures. MCP discovers mission tools when the conductor is installed. The test suite substitutes a scripted facade and exercises tool discovery without granting approval.
- `cpath/runtime/outbox.py`, `cpath/runtime/service.py`, `cpath/runtime/sqlite_store.py` and `cpath/runtime/store.py` serialize deduplication in the simulated receiver, preserve unknown lookup outcomes and allocate SQLite input sequences atomically while recording duplicates. Delivery uses at-least-once attempts with receiver idempotency and reconciliation.
- `tests/test_v6_certs.py`, `tests/test_v6_api.py`, `tests/test_v6_runtime_reliability.py` and `docs/v6/RUNTIME.md` cover the worker interfaces, replay, process-level fault injection and the runtime threat model. Fault injection reuses `crashsim` to execute the existing durable chase path and uses separate scripted v6 certificate and approval tests.

## Reproduction and verification

Run from `C:/dev/wt/v6-e` in PowerShell. The sandbox reports an inherited `USERNAME` for a different Windows principal. Removing that process-local environment variable keeps the legacy token fixture helper from granting its temporary file ACL to that principal. `LOGNAME` supplies a scripted identity for the legacy interactive CLI test.

```powershell
$env:OPENBLAS_NUM_THREADS = '1'
Remove-Item Env:USERNAME -ErrorAction SilentlyContinue
$env:LOGNAME = 'scripted-e-tests'
New-Item -ItemType Directory -Force var/tmp-e | Out-Null
$env:TEMP = (Resolve-Path var/tmp-e).Path
$env:TMP = $env:TEMP
& C:/dev/cp-venv/Scripts/python.exe -m pytest -q --tb=no -p no:cacheprovider --basetemp=var/pytest-e-targeted tests/test_v6_certs.py tests/test_v6_runtime_reliability.py tests/test_v6_api.py tests/test_runtime.py tests/test_runtime_events.py tests/test_runtime_store.py tests/test_mcp.py tests/test_api.py tests/test_api_v1.py
$env:PYTEST_ADDOPTS = '--tb=no --show-capture=no'
& C:/dev/cp-venv/Scripts/python.exe check.py
```

The combined focused run reported `135 passed in 178.11s (0:02:58)` before the final dispatch-guard test and discovery adjustment. The initial legacy subset reported `15 failed, 28 passed in 20.98s` with Windows token-fixture ACL errors. Removing the inherited `USERNAME` resolved the ACL failures. A second run reported `1 failed, 53 passed in 26.02s` because the older CLI test then needed a fallback username. Setting the scripted `LOGNAME` resolved that failure.

The first full gate reported `1 failed, 5576 passed, 53 skipped, 7 xfailed in 389.41s (0:06:29)`, `DEMO-VERIFY PASS (115/115 passed)` and `CHECK RED (1 failing)`. The generated README table check failed because MCP advertised unavailable live tools. The corrected discovery behavior passed the README check and the focused verification below. `python tasks.py docs --check` also reported `README registry block is up to date`.

```powershell
& C:/dev/cp-venv/Scripts/python.exe -m pytest -q --tb=no --show-capture=no -p no:cacheprovider --basetemp=var/pytest-e-final-focus tests/test_docs.py tests/test_v6_certs.py tests/test_v6_runtime_reliability.py tests/test_v6_api.py
```

Output from that focused invocation, before the final authenticated approval-scope refinement, was `31 passed in 13.54s`.

## H1 integration

- Build `CertificateSnapshot` from current persisted state and the actual execution payload. Supply operation permissions and all applicable checker inputs. Provide each admissible alternative's modeled `LossInputs` and an explicit baseline in `CertificateVersions`. Loss and direct-cost estimates use the `USD` unit. Provide an evidence revision fingerprint for dependencies beyond the quoted spans. Candidate counts, probabilities, costs and losses come from the upstream planner or recorded project state.
- The action ID and the plan version and hash, with evidence, contract and expiry, define the approval binding. Store `BoundApproval` privately and expose only the public `ApprovalNode`. Inside the `clarify` service implementation, call `require_mission_human(who, mission_id)`. Inside `approve`, check the typed prefix against the current pending plan at the write boundary and call `sign_bound_approval`. The signer independently checks the mission, approval ID and typed prefix of the authenticated request. For dispatch, validate with `authorize_dispatch` and atomically persist the returned approval state and a uniquely keyed intent using the sampled mission revision. A retry checks the current binding and expiry before sending and reconciles an earlier acceptance under the same key.
- The branch has no conductor or meta-controller implementation. The API facade returns HTTP 503 for unavailable live operations. Recorded legacy fixtures remain usable. The v6 replay tests use a scripted manifest and response. Capture real v6 fixtures once the conductor is merged. There were no live model calls, live external deliveries, or new package installations.
- The frozen facade has no specialist statistics method or dedicated request-approval call. Until these exist, `/api/v6/specialists` returns HTTP 503 and `mission_request_approval` shows already-pending requests. Suggested additions to `cpath/v6/service.py`, with `conductor.request_approval` defined as an idempotent request operation that cannot grant approval and `conductor.list_specialists` returning `{"specialists": [{"spec": ..., "stats": ...}]}` from worker D's registry.

```diff
     return meta.sweep(param_x, param_y, fixed or {}, n)
+
+
+def list_specialists() -> dict:
+    from cpath.v6 import conductor
+
+    return conductor.list_specialists()
+
+
+def request_approval(mission_id: str) -> MissionView:
+    from cpath.v6 import conductor
+
+    return conductor.request_approval(mission_id)
```

The existing supported CLI entry point is `python -m cpath.cli mission new|step|run|status|approve`. To install the `cpath` shorthand, add this table to H1-owned `pyproject.toml` before `[project.optional-dependencies]`.

```diff
+[project.scripts]
+cpath = "cpath.cli:main"
+
 [project.optional-dependencies]
```

Regenerate the README tool table with `C:/dev/cp-venv/Scripts/python.exe tasks.py docs` after adding the conductor. The generated table will pick up `mission_create`, `mission_inject_event`, `mission_request_approval`, `mission_status` and `mission_step`. The README and `STATUS.md` are coordinator-owned for this integration.

## Completed by H1 (2026-12-08, after the worker's usage-limit stop)

- The real conductor enforces the human channel itself, not only the HTTP layer. `conductor.approve` and
  `conductor.clarify` call `require_mission_human` and refuse any in-process caller that lacks the verified channel.
  `approve` signs a `BoundApproval` with `sign_bound_approval` over an `ApprovalBinding`: mission, decision,
  plan hash, the evidence fingerprint of the decision's dependencies, contract hash and expiry. The approval is
  stored privately in the mission (`bound_approvals`). Before dispatch, `_execute` calls `consume_bound_approval`
  and refuses if the signature, binding or expiry no longer holds. Certificates record `channel` and
  `signature_verified`.
- Not wired: the full `certs.check_certificate` / `authorize_dispatch` path, which needs a `CertificateSnapshot`
  with per-alternative `LossInputs`. The conductor's certificates are self-hashed and the authorization check above
  is independent, but the economic recheck from `certs.py` is not run at dispatch. Treat this as a limitation.
- `service.list_specialists` (D's registry plus measured stats; `/api/v6/specialists` now returns 200) and
  `service.request_approval` (runs the loop until it blocks and never grants) were added.
- `pyproject.toml` gains `[project.scripts] cpath = "cpath.cli:main"`.
- New test `tests/test_v6_api_e2e.py` drives the real conductor end to end through `/api/v6`:
  - creates a mission and runs it;
  - approves only via a web session with CSRF;
  - answers the question and runs the mission to done;
  - checks that certificate hashes and the human signatures verify, and that a forged approver fails;
  - checks that a document event and `approval_given` cannot approve;
  - checks that MCP has no approve or clarify tool, and that an in-process `service.approve` without the channel
    raises `PermissionError`.
