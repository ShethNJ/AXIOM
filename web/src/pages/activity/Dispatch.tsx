import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Loader2, Send } from "lucide-react";
import { ApiError } from "@/api/client";
import { Num } from "@/components/Num";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Hash, StatusBadge, VerdictBadge } from "@/pages/workspace/common/bits";
import { UnknownFields } from "@/pages/workspace/common/RawValue";
import { jobKeys, type ApprovalRecord } from "@/pages/workspace/jobsApi";
import { ApprovalRecords, PREFIX_LEN } from "./Approval";
import { advance, type AdvanceOut } from "./dispatchApi";

const ADVANCE_SHOWN = [
  "job_id",
  "status",
  "step",
  "plan_hash_before",
  "plan_hash_after",
  "approvals_consumed",
  "dispatched",
  "mailbox_messages",
  "duplicate_messages",
  "invalidated_approvals",
  "awaiting_approval",
  "expected_plan_hash_prefix",
  "plan_matches_expected",
  "envelope",
] as const;

/** What one dispatch step did: sent / duplicates / approvals voided by a plan change (reasons verbatim). */
export function AdvanceResult({
  r,
  source,
}: {
  r: AdvanceOut;
  source: string;
}) {
  return (
    <div className="flex flex-col gap-3" data-testid="advance-result">
      <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
        <div>
          <dt className="text-fg-muted">Messages dispatched</dt>
          <dd className="text-base font-semibold" data-testid="dispatched">
            <Num
              value={r.dispatched}
              unit="count"
              source={`${source}.dispatched`}
            />
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Duplicate check</dt>
          <dd>
            <VerdictBadge passed={r.duplicate_messages === 0}>
              <Num
                value={r.duplicate_messages}
                unit="count"
                source={`${source}.duplicate_messages`}
              />{" "}
              duplicate{r.duplicate_messages === 1 ? "" : "s"}
            </VerdictBadge>
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Mailbox now holds</dt>
          <dd>
            <Num
              value={r.mailbox_messages}
              unit="count"
              source={`${source}.mailbox_messages`}
            />{" "}
            message{r.mailbox_messages === 1 ? "" : "s"}
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Job status</dt>
          <dd>
            <StatusBadge status={r.status} />
          </dd>
        </div>
      </dl>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="text-fg-muted">plan at dispatch</span>{" "}
        <Hash value={r.plan_hash_after ?? r.plan_hash_before} />
        {r.expected_plan_hash_prefix && (
          <>
            <span className="text-fg-muted">expected</span>{" "}
            <code className="font-mono">{r.expected_plan_hash_prefix}</code>
            {r.plan_matches_expected != null && (
              <VerdictBadge passed={!!r.plan_matches_expected}>
                {r.plan_matches_expected
                  ? "plan as expected"
                  : "plan changed since approval"}
              </VerdictBadge>
            )}
          </>
        )}
      </div>
      {r.dispatched === 0 && r.awaiting_approval && (
        <p className="text-xs font-medium text-accent">
          Nothing was sent: the current plan has no valid approval. Review and
          approve the current plan.
        </p>
      )}
      {r.invalidated_approvals.length > 0 && (
        <div>
          <div className="mb-1 text-2xs font-medium uppercase tracking-wide text-fg-muted">
            Approvals voided at dispatch
          </div>
          <ApprovalRecords
            rows={r.invalidated_approvals}
            kind="invalidated"
            source={`${source}.invalidated_approvals`}
          />
        </div>
      )}
      <UnknownFields obj={r} known={ADVANCE_SHOWN} source={source} />
    </div>
  );
}

function advanceError(err: unknown): string | null {
  if (!(err instanceof ApiError)) return null;
  if (err.status === 401)
    return "HTTP 401: no human session. Log in with the one-time token, then dispatch.";
  if (err.status === 403)
    return `HTTP 403: ${typeof err.detail === "string" ? err.detail : "refused"}. After a page reload the in-memory CSRF value is gone: log out and in again.`;
  return null;
}

/**
 * "Approved, awaiting dispatch": approvals are recorded, nothing has been sent. Dispatch (POST /api/jobs/{id}/advance)
 * re-checks the plan hash first; if evidence changed the plan in between, the approval is voided and nothing is sent.
 */
export function DispatchPanel({
  jobId,
  pending,
  canDispatch,
  blockedReason,
}: {
  jobId: string;
  pending: ApprovalRecord[];
  canDispatch: boolean;
  blockedReason: string | null;
}) {
  const qc = useQueryClient();
  const prefix = pending
    .find((p) => p.plan_hash)
    ?.plan_hash?.slice(0, PREFIX_LEN);
  const m = useMutation({
    mutationFn: () => advance(jobId, prefix),
    onSettled: () => {
      for (const k of [
        jobKeys.detail(jobId),
        jobKeys.events(jobId),
        jobKeys.actions(jobId),
        jobKeys.outbox(jobId),
        jobKeys.all(),
      ])
        void qc.invalidateQueries({ queryKey: k });
    },
  });
  const reason =
    blockedReason ??
    (!canDispatch
      ? "Dispatching is a human action too: log in with the one-time token first."
      : null);
  const known = advanceError(m.error);
  // Stays mounted after a dispatch so its result remains visible once the job no longer awaits dispatch.
  if (!pending.length && !m.data && !m.isError) return null;
  return (
    <div
      className="flex flex-col gap-3 rounded-md border border-accent/50 bg-accent-soft px-3 py-3"
      data-testid="awaiting-dispatch"
    >
      {pending.length > 0 && (
        <>
          <div className="text-sm font-semibold text-accent">
            Approved, awaiting dispatch
          </div>
          <p className="text-xs text-fg">
            The approval is recorded against the plan hash, but nothing has been
            sent. Dispatch re-checks the hash first: if new evidence arrives
            before then and changes the plan, this approval is voided (with the
            reason below) and nothing is sent.
          </p>
          <ul className="flex flex-col gap-1 text-xs">
            {pending.map((p, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2">
                <code className="font-mono">{p.action_id}</code>{" "}
                <Hash value={p.plan_hash} />
                {p.approved_by && (
                  <span className="text-fg-muted">
                    approved by {p.approved_by}
                  </span>
                )}
                {p.channel && (
                  <code className="font-mono text-2xs text-fg-subtle">
                    {p.channel}
                  </code>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={!!reason || m.isPending}
          onClick={() => m.mutate()}
        >
          {m.isPending ? (
            <Loader2
              className="animate-spin motion-reduce:animate-none"
              aria-hidden
            />
          ) : (
            <Send aria-hidden />
          )}
          Dispatch now (simulated)
        </Button>
        {reason && (
          <span className="text-xs text-fg-muted" data-testid="dispatch-why">
            {reason}
          </span>
        )}
      </div>
      <div aria-live="polite">
        {m.isError &&
          (known ? (
            <div
              role="alert"
              className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger"
            >
              {known}
            </div>
          ) : (
            <ErrorState error={m.error} />
          ))}
        {m.data && <AdvanceResult r={m.data} source="advance" />}
      </div>
    </div>
  );
}
