# Axiom mission runtime

## Dispatch guarantees

The v6 certificate checker uses a private execution snapshot. Before a consequential action, the executor supplies the current mission and action payload, contract, world and plan versions, project day, supporting evidence, checker inputs, operation permissions and stored approvals. The executor proceeds only if every verdict passes. Construct the snapshot from persisted state and the transport operation that will actually run.

The shared SQLite job store commits a step, its state and its outbox intent together. A concurrent runner with an older saved step loses the optimistic commit. On a transport attempt, the runtime persists `dispatched` before calling the provider. After a failure or restart it retries with the same idempotency key. If authorization has changed and the result is uncertain, the runtime queries the provider. An accepted delivery is reconciled, a confirmed absence cancels the stale intent, and an unknown outcome goes to a human.

Transport is at least once while a valid intent is eligible for retry. The simulated mailbox deduplicates atomically across local processes and rejects reuse of a key with a different payload. A provider may accept a request even if the caller never receives its acknowledgement. Production delivery depends on provider key retention, retry policy and reconciliation support. The runtime makes no exactly-once external execution guarantee. The JSONL job backend gives best-effort concurrent-write detection. Use SQLite for concurrent runners.

Use stable external event IDs for duplicate detection. SQLite allocates inbound sequence numbers transactionally and records repeated IDs for audit. The runner applies the first occurrence and ignores repeats. Without a stable upstream ID, genuinely distinct events and repeated deliveries may be indistinguishable.

## Action certificate

`ActionCertificate.hash` is the canonical SHA-256 of all certificate fields except `hash`. The current executor payload is hashed from the action's ID, kind, target and params. The evidence digest includes the sorted source references and the supplied evidence revision fingerprint. Supply a fingerprint covering the document revisions and derived beliefs that support this decision. Every citation is checked against the current document's exact text and span.

`ConstraintInputs` contains the current typed `JobProgram`, its checker result inputs and any engine proofs. The verifier runs the registered primitive checks and the independent engine checker and compares the check names and outcomes to the certificate. The conductor supplies the complete set of applicable constraints. Checker verdicts are execution gates even when the certificate reports the same failure.

`CertificateVersions` carries the plan version and hash, expiry day, evidence revision, comparison baseline ID and modeled loss inputs. Every admissible alternative and the baseline need inputs. For each alternative, the checker sums probability-weighted downstream losses, direct cost, latency cost and opportunity cost in USD. The scenario probabilities must sum to one. Benefit is baseline loss minus chosen loss. The checker compares against the recorded alternatives and verifies that the chosen action ties for or achieves the lowest expected loss among the listed admissible options. This arithmetic does not establish calibration, semantic truth of evidence or that the planner enumerated every possible alternative.

`issue_certificate` builds the claim. `check_certificate` imports neither the v6 planner nor the meta-controller. A certificate hash detects content changes and does not authenticate the certificate by itself. Authentication and current-state comparison are separate checks. `authorization` contains the requirement flag, human role, approval ID and plan hash when applicable. Keep the private approval record and signature out of public views.

## Human approval

An approval is scoped to one mission, one action ID and payload digest, a plan version and hash, the supporting evidence digest, the contract digest and an inclusive expiry day. `BoundApproval` additionally records an approval ID, human actor, channel, issued day, lifecycle state and an HMAC signature. The HMAC covers the issued record and uses a separate message namespace from legacy job approvals. The trusted store owns lifecycle state. An expired, invalidated, revoked or used record cannot authorize a new intent. Changes to signed scope fields produce a refusal reason.

Human-only HTTP writes reuse the local session cookie and `X-CSRF` or the `X-Human-Token` header. The mission CLI requires an interactive terminal and asks the person to type the first eight characters of the current plan hash. The MCP tools can show pending requests and supply environment events. Top-level event kinds are allowlisted, and they cannot grant approval or answer a clarification. The runtime passes document bodies through as data. It never interprets their text as authority.

The conductor calls `require_mission_human(who, mission_id)` before applying human clarifications and `sign_bound_approval` from an authenticated approval request. The signer checks the request's mission, approval ID and typed prefix against the binding. The conductor resolves that prefix against the pending plan inside the state transition. At dispatch, `authorize_dispatch` runs the certificate checks and prepares the consumed approval. The conductor commits consumption and the intent together through a compare-and-swap. Retries belong to that durable intent. They must recheck current scope and expiry before another send and reconcile prior provider acceptance under the same key. The expiry check applies to the project day supplied by the runtime.

## Threat model and replay

Mission clients, input documents, model proposals and tool output are untrusted. The plan hash is public. Possession of the plan hash carries no authority. The trust boundary includes the local authenticated session or interactive CLI, the private credential reader, the mission store and the executor's operation metadata. A process with access to private state, the signing credential or the ability to invoke private Python functions directly is outside the MCP/HTTP threat model. Scope enforcement assumes server-owned current state and stable operation IDs.

The `/api/v6` routes consume `cpath.v6.service`. In replay mode they match recorded manifest entries by method, route/query and JSON body. Mission views identify themselves as replay, unrecorded requests return a miss, and both human decision routes are refused. The same recorder index format also serves existing offline UI fixtures. Scripted tests exercise the v6 route contract without live models or a deployed conductor.

For the `decision/sweep` endpoint, use `param_x`, `param_y`, optional `fixed` as a JSON object, and optional `n`. The specialist endpoint uses the facade's `list_specialists` hook and returns HTTP 503 while that hook is unavailable. MCP advertises mission tools once the conductor is installed. `mission_request_approval` uses a dedicated facade hook when available and otherwise surfaces pending requests already recorded by the conductor.
