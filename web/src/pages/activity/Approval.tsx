import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCheck, Loader2 } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { ApiError, humanSession } from "@/api/client";
import { EmptyState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Num } from "@/components/Num";
import { Term } from "@/components/Term";
import { DataTable, Hash } from "@/pages/workspace/common/bits";
import {
  jobKeys,
  type ApprovalRecord,
  type ApproveOut,
  type PendingApproval,
} from "@/pages/workspace/jobsApi";

/** How many leading characters of the plan hash a human types (cpath/api.py ApproveIn.plan_hash_prefix). */
export const PREFIX_LEN = 8;

function errorView(err: unknown): {
  title: string;
  body: string;
  current?: string;
} {
  if (err instanceof ApiError) {
    const d = err.detail;
    const reason =
      typeof d === "string"
        ? d
        : d && typeof d === "object" && "reason" in d
          ? String((d as { reason: unknown }).reason)
          : JSON.stringify(d);
    const current =
      d && typeof d === "object" && "current_plan_hash" in d
        ? String((d as { current_plan_hash: unknown }).current_plan_hash)
        : undefined;
    if (err.status === 401)
      return {
        title: "HTTP 401: no human session",
        body: `${reason}. Log in with the one-time token above, then approve.`,
      };
    if (err.status === 403)
      return {
        title: "HTTP 403: refused",
        body: `${reason}. If the page was reloaded after logging in, its in-memory CSRF value is gone: log out and log in again with a new token.`,
      };
    if (err.status === 409)
      return {
        title: "HTTP 409: plan changed or nothing to approve",
        body: reason,
        current,
      };
    return { title: `HTTP ${err.status}`, body: reason };
  }
  return {
    title: "Approval failed",
    body: err instanceof Error ? err.message : String(err),
  };
}

function PlanDiffView({ p }: { p: PendingApproval }) {
  const d = p.plan_diff;
  if (!d)
    return <p className="text-xs text-fg-muted">No plan diff recorded.</p>;
  return (
    <div className="flex flex-col gap-2 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-fg-muted">from</span> <Hash value={d.from_hash} />
        <span className="text-fg-muted">to</span> <Hash value={d.to_hash} />
      </div>
      {d.from_hash === null && (
        <p className="text-fg-muted">
          First plan of this job: every action is new.
        </p>
      )}
      {(["added", "removed"] as const).map((k) =>
        d[k].length ? (
          <div key={k}>
            <span className="font-medium">
              {k === "added" ? "Added" : "Removed"} ({d[k].length}):{" "}
            </span>
            {d[k].map((a) => (
              <Badge
                key={a}
                variant={k === "added" ? "accent" : "danger"}
                className="mr-1 normal-case font-mono"
              >
                {a}
              </Badge>
            ))}
          </div>
        ) : null,
      )}
      {d.changed.map((c) => (
        <div
          key={c.action_id}
          className="rounded-md border border-border px-2 py-1.5"
        >
          <div className="font-medium">
            Changed <code className="font-mono">{c.action_id}</code>:{" "}
            {c.fields.join(", ")}
          </div>
          {c.body_diff.length > 0 && (
            <pre className="mt-1 overflow-x-auto font-mono text-2xs leading-relaxed">
              {c.body_diff.map((l, i) => (
                <div
                  key={i}
                  className={
                    l.startsWith("+") && !l.startsWith("+++")
                      ? "text-success"
                      : l.startsWith("-") && !l.startsWith("---")
                        ? "text-danger"
                        : "text-fg-muted"
                  }
                >
                  {l}
                </div>
              ))}
            </pre>
          )}
        </div>
      ))}
    </div>
  );
}

/**
 * Pending approval: the plan hash, what changed, the exact messages, and the approve form. Approving needs a
 * live human session and the first 8 characters of the CURRENT plan hash typed by hand.
 */
export function ApprovalPanel({
  jobId,
  pending,
  canApprove,
  blockedReason,
}: {
  jobId: string;
  pending: PendingApproval | null | undefined;
  canApprove: boolean;
  blockedReason: string | null;
}) {
  const id = useId();
  const qc = useQueryClient();
  const [prefix, setPrefix] = useState("");
  const approve = useMutation({
    mutationFn: (p: string) =>
      humanSession.approve(jobId, p) as Promise<ApproveOut>,
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: jobKeys.detail(jobId) });
      void qc.invalidateQueries({ queryKey: jobKeys.all() });
      void qc.invalidateQueries({ queryKey: jobKeys.events(jobId) });
      void qc.invalidateQueries({ queryKey: jobKeys.actions(jobId) });
      void qc.invalidateQueries({ queryKey: jobKeys.outbox(jobId) });
    },
  });

  if (!pending && !approve.data) {
    return (
      <EmptyState
        title="Nothing awaits approval"
        reason="This job has no pending plan: either it never needed approval, or its actions were already approved and dispatched."
      />
    );
  }
  const typed = prefix.trim().toLowerCase();
  const expected = pending?.plan_hash.slice(0, PREFIX_LEN).toLowerCase() ?? "";
  const matches = typed.length === PREFIX_LEN && typed === expected;
  const why = blockedReason
    ? blockedReason
    : !canApprove
      ? "Log in with the one-time token first."
      : typed.length > 0 && !matches
        ? `The ${PREFIX_LEN} characters typed do not match the start of the current plan hash.`
        : null;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (matches && canApprove && !blockedReason) approve.mutate(typed);
  };
  const err = approve.isError ? errorView(approve.error) : null;

  return (
    <div className="flex flex-col gap-4" data-testid="approval-panel">
      {pending && (
        <>
          <div className="flex flex-col gap-1">
            <div className="text-2xs font-medium uppercase tracking-wide text-fg-muted">
              <Term id="plan_hash">Plan hash</Term> (what you approve)
            </div>
            <Hash value={pending.plan_hash} full className="text-sm" />
            <p className="text-xs text-fg-muted">
              The hash covers the program, every message below, lever prices,
              the facts the plan depends on and the belief version. If any of
              that changes, this approval no longer applies and the plan must be
              reviewed again.
            </p>
          </div>
          <PlanDiffView p={pending} />
          <div>
            <div className="mb-1 text-2xs font-medium uppercase tracking-wide text-fg-muted">
              Actions awaiting approval ({pending.actions.length})
            </div>
            <ul className="flex flex-col gap-1.5">
              {pending.actions.map((a) => (
                <li
                  key={a.action_id}
                  className="rounded-md border border-border px-3 py-2 text-xs"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <code className="font-mono font-medium">{a.action_id}</code>
                    {a.to && <span className="text-fg-muted">to {a.to}</span>}
                  </div>
                  {a.subject && (
                    <div className="mt-0.5 font-medium">{a.subject}</div>
                  )}
                  {a.body && (
                    <details className="mt-1">
                      <summary className="cursor-pointer text-fg-muted focus-visible:outline-2 focus-visible:outline-ring">
                        Message body
                      </summary>
                      <pre className="mt-1 whitespace-pre-wrap font-sans text-xs">
                        {a.body}
                      </pre>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          </div>
          <form
            onSubmit={submit}
            className="flex flex-col gap-2 rounded-md border border-border-strong px-3 py-3"
            aria-label="Approve plan"
          >
            <Label htmlFor={`${id}-prefix`}>
              Type the first {PREFIX_LEN} characters of the plan hash to approve
            </Label>
            <div className="flex flex-wrap gap-2">
              <Input
                id={`${id}-prefix`}
                value={prefix}
                onChange={(e) => setPrefix(e.target.value)}
                maxLength={64}
                autoComplete="off"
                spellCheck={false}
                className="w-40 font-mono"
                disabled={!!blockedReason}
                aria-describedby={`${id}-why`}
                aria-invalid={typed.length > 0 && !matches ? true : undefined}
              />
              <Button
                type="submit"
                variant="accent"
                disabled={
                  !matches ||
                  !canApprove ||
                  !!blockedReason ||
                  approve.isPending
                }
              >
                {approve.isPending ? (
                  <Loader2
                    className="animate-spin motion-reduce:animate-none"
                    aria-hidden
                  />
                ) : (
                  <CheckCheck aria-hidden />
                )}
                Approve plan
              </Button>
            </div>
            <p
              id={`${id}-why`}
              className="text-xs text-fg-muted"
              data-testid="approve-why"
            >
              {why ??
                "Prefix matches. Approving records a signed approval event and resumes the job."}
            </p>
            {pending.how_to_approve && (
              <p className="text-2xs text-fg-subtle">
                CLI alternative: {pending.how_to_approve}
              </p>
            )}
          </form>
        </>
      )}
      <div aria-live="polite">
        {err && (
          <div
            role="alert"
            className="flex flex-col gap-1 rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-xs"
            data-testid="approve-error"
          >
            <div className="font-medium text-danger">{err.title}</div>
            <div className="break-words">{err.body}</div>
            {err.current && (
              <div>
                Current plan hash: <Hash value={err.current} full />
              </div>
            )}
          </div>
        )}
        {approve.data && (
          <div
            className="flex flex-col gap-1 rounded-md border border-success/40 bg-success-soft px-3 py-2 text-xs"
            data-testid="approve-ok"
          >
            <div className="font-medium text-success">
              Approved: plan <Hash value={approve.data.plan_hash} /> (action{" "}
              {approve.data.action_id})
            </div>
            <div>
              by {approve.data.approved_by} via {approve.data.channel}
              {approve.data.event_seq !== undefined && (
                <>
                  ; event seq{" "}
                  <Num
                    value={approve.data.event_seq}
                    unit="count"
                    source="approve.event_seq"
                  />
                </>
              )}
              {approve.data.simulated_human ? " (simulated human)" : ""}
            </div>
          </div>
        )}
        {approve.data?.dispatch === "pending" && (
          <p className="mt-2 text-xs text-fg-muted">
            Recorded, not yet sent: dispatch it from "Approved, awaiting
            dispatch" above.
          </p>
        )}
      </div>
    </div>
  );
}

export function ApprovalRecords({
  rows,
  kind,
  source,
}: {
  rows: ApprovalRecord[];
  kind: "invalidated" | "rejected";
  source: string;
}) {
  if (!rows.length) {
    return (
      <EmptyState
        title={
          kind === "invalidated"
            ? "No invalidated approvals"
            : "No rejected approvals"
        }
        reason={
          kind === "invalidated"
            ? "No approval of this job was made stale by a plan change."
            : "No approval of this job was rejected (e.g. unsigned or for another plan)."
        }
      />
    );
  }
  return (
    <DataTable label={`${kind} approvals`}>
      <thead>
        <tr>
          <th scope="col">Action</th>
          <th scope="col">Plan hash approved</th>
          <th scope="col">Approved by</th>
          <th scope="col">Channel</th>
          <th scope="col">Day</th>
          <th scope="col">Reason</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i} data-testid={`${kind}-approval`}>
            <td>
              <code className="font-mono">{r.action_id}</code>
            </td>
            <td>
              <Hash value={r.plan_hash} />
            </td>
            <td>{r.approved_by ?? "not recorded"}</td>
            <td>
              <code className="font-mono">{r.channel ?? "not recorded"}</code>
            </td>
            <td>
              <Num value={r.day} unit="day" source={`${source}[${i}].day`} />
            </td>
            <td className="font-medium">{r.reason ?? "no reason recorded"}</td>
          </tr>
        ))}
      </tbody>
    </DataTable>
  );
}
