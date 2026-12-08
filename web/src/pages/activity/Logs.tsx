import { Num } from "@/components/Num";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { DataTable, Hash, StatusBadge } from "@/pages/workspace/common/bits";
import { RawValue } from "@/pages/workspace/common/RawValue";
import { StepsTable } from "@/pages/workspace/JobDetail";
import {
  useJobActions,
  useJobEvents,
  useJobOutbox,
} from "@/pages/workspace/jobsApi";

/** Chronological event log (GET /api/jobs/{id}/events): input events, then the runtime's own events. */
export function EventLog({ jobId }: { jobId: string }) {
  const q = useJobEvents(jobId);
  if (q.isLoading) return <LoadingState label="Loading events" />;
  if (q.isError)
    return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const events = q.data?.events ?? [];
  if (!events.length)
    return (
      <EmptyState
        title="No events yet"
        reason="Nothing has happened to this job since it was created: no email, approval or runtime event is logged."
      />
    );
  return (
    <DataTable label="Event log">
      <thead>
        <tr>
          <th scope="col">Seq</th>
          <th scope="col">Day</th>
          <th scope="col">Kind</th>
          <th scope="col">Source</th>
          <th scope="col">Payload</th>
        </tr>
      </thead>
      <tbody>
        {events.map((e, i) => (
          <tr key={`${e.seq}-${i}`} data-testid="event-row">
            <td>
              <Num value={e.seq} unit="count" source={`events[${i}].seq`} />
            </td>
            <td>
              <Num value={e.day} unit="day" source={`events[${i}].day`} />
            </td>
            <td>
              <code className="font-mono font-medium">{e.kind}</code>
              {e.duplicate_of != null && (
                <Badge variant="neutral" className="ml-1 normal-case">
                  duplicate of{" "}
                  <Num
                    value={e.duplicate_of}
                    unit="count"
                    source={`events[${i}].duplicate_of`}
                  />{" "}
                  (ignored)
                </Badge>
              )}
            </td>
            <td>
              <Badge
                variant={e.source === "input" ? "outline" : "neutral"}
                className="normal-case"
              >
                {e.source}
              </Badge>
            </td>
            <td className="min-w-64">
              <RawValue
                value={e.payload}
                source={`events[${i}].payload`}
                depth={1}
              />
            </td>
          </tr>
        ))}
      </tbody>
    </DataTable>
  );
}

export function ActionLog({ jobId }: { jobId: string }) {
  const q = useJobActions(jobId);
  if (q.isLoading) return <LoadingState label="Loading action log" />;
  if (q.isError)
    return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  return <StepsTable steps={q.data?.actions ?? []} source="actions" />;
}

/** Outbox rows with their state, plus the simulated mailbox (GET /api/jobs/{id}/outbox). */
export function Outbox({ jobId }: { jobId: string }) {
  const q = useJobOutbox(jobId);
  if (q.isLoading) return <LoadingState label="Loading outbox" />;
  if (q.isError)
    return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const d = q.data;
  if (!d) return null;
  return (
    <div className="flex flex-col gap-3">
      {d.rows.length === 0 ? (
        <EmptyState
          title="Outbox empty"
          reason="No message has been queued: nothing was approved for this job yet, or it sends no messages."
        />
      ) : (
        <DataTable label="Outbox">
          <thead>
            <tr>
              <th scope="col">Action</th>
              <th scope="col">State</th>
              <th scope="col">To / subject</th>
              <th scope="col">Plan hash</th>
              <th scope="col">Attempts</th>
              <th scope="col">Result / reason</th>
              <th scope="col">Idempotency key</th>
            </tr>
          </thead>
          <tbody>
            {d.rows.map((r, i) => (
              <tr key={`${r.key}-${i}`} data-testid="outbox-row">
                <td>
                  <code className="font-mono">{r.action_id}</code>
                </td>
                <td>
                  <StatusBadge status={r.state} />
                </td>
                <td>
                  <div>{r.to}</div>
                  <div className="text-fg-muted">{r.subject}</div>
                </td>
                <td>
                  <Hash value={r.plan_hash} />
                </td>
                <td>
                  <Num
                    value={r.attempts}
                    unit="count"
                    source={`outbox.rows[${i}].attempts`}
                  />
                </td>
                <td>
                  {r.result ?? ""}
                  {r.reason ? (
                    <div className="text-fg-muted">{r.reason}</div>
                  ) : null}
                </td>
                <td>
                  <Hash value={r.key} />
                </td>
              </tr>
            ))}
          </tbody>
        </DataTable>
      )}
      <p className="text-xs text-fg-muted">
        Simulated mailbox:{" "}
        <Num
          value={d.mailbox.length}
          unit="count"
          source="outbox.mailbox.length"
        />{" "}
        message
        {d.mailbox.length === 1 ? "" : "s"} delivered. {d.note}
      </p>
    </div>
  );
}
