import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";
import { Num } from "@/components/Num";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DataTable, Hash, StatusBadge, Timestamp } from "./common/bits";
import { RawValue } from "./common/RawValue";
import { DecisionView, SpecialistCalls } from "./Decision";
import { NeedsHumanCallout } from "./NeedsHuman";
import { useJob, type ActionRow } from "./jobsApi";

export function StepsTable({
  steps,
  source,
}: {
  steps: ActionRow[];
  source: string;
}) {
  if (!steps.length)
    return (
      <EmptyState
        title="No execution steps"
        reason="The job's action log has no steps beyond creation."
      />
    );
  return (
    <DataTable label="Execution steps">
      <thead>
        <tr>
          <th scope="col">#</th>
          <th scope="col">Step</th>
          <th scope="col">Kind</th>
          <th scope="col">Detail</th>
        </tr>
      </thead>
      <tbody>
        {steps.map((s, i) => (
          <tr key={`${s.n}-${i}`}>
            <td>
              <Num value={s.n} unit="count" source={`${source}[${i}].n`} />
            </td>
            <td>
              <Num
                value={s.step}
                unit="count"
                source={`${source}[${i}].step`}
              />
            </td>
            <td>
              <code className="font-mono font-medium">{s.kind}</code>
            </td>
            <td className="min-w-64">
              <RawValue
                value={s.detail}
                source={`${source}[${i}].detail`}
                depth={1}
              />
            </td>
          </tr>
        ))}
      </tbody>
    </DataTable>
  );
}

/** One job: status, needs_human, structured decision, steps, specialist calls (GET /api/jobs/{id}). */
export function JobDetailView({ jobId }: { jobId: string }) {
  const q = useJob(jobId);
  if (q.isLoading) return <LoadingState label={`Loading ${jobId}`} rows={5} />;
  if (q.isError)
    return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const d = q.data;
  if (!d)
    return (
      <EmptyState
        title="No job"
        reason={`GET /api/jobs/${jobId} returned nothing.`}
      />
    );
  const src = `jobs/${d.job_id}`;
  const program = d.program;
  return (
    <div className="flex flex-col gap-4" data-testid="job-detail">
      <div className="flex flex-col gap-2">
        <p className="text-base font-medium">{d.text}</p>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-muted">
          <StatusBadge status={d.status} />
          <span>
            objective <code className="font-mono text-fg">{d.objective}</code>
          </span>
          <span>
            step <Num value={d.step} unit="count" source={`${src}.step`} />
          </span>
          <span>
            plan <Hash value={d.plan_hash} />
          </span>
          <span>
            updated <Timestamp iso={d.updated_at} />
          </span>
          <code className="font-mono text-2xs">{d.job_id}</code>
        </div>
      </div>
      {d.needs_human && !d.envelope && <NeedsHumanCallout reason={d.reason} />}
      {d.pending_approval && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-accent/50 bg-accent-soft px-4 py-3">
          <div className="text-sm">
            <span className="font-semibold text-accent">
              Awaiting human approval.
            </span>{" "}
            <span className="text-fg">
              {d.pending_approval.actions.length} action
              {d.pending_approval.actions.length === 1 ? "" : "s"} bound to plan{" "}
              <Hash value={d.pending_approval.plan_hash} />.
            </span>
          </div>
          <Button asChild size="sm" variant="outline">
            <Link to={`/activity?job=${encodeURIComponent(d.job_id)}`}>
              Review and approve <ArrowRight />
            </Link>
          </Button>
        </div>
      )}
      <Tabs defaultValue="decision">
        <TabsList aria-label="Job sections">
          <TabsTrigger value="decision">Decision</TabsTrigger>
          <TabsTrigger value="steps">Steps ({d.steps.length})</TabsTrigger>
          <TabsTrigger value="specialists">
            Specialist calls ({d.specialist_calls.length})
          </TabsTrigger>
          <TabsTrigger value="program">Program</TabsTrigger>
        </TabsList>
        <TabsContent value="decision">
          <DecisionView
            envelope={d.envelope}
            program={program}
            source={`${src}.envelope`}
            jobId={d.job_id}
          />
        </TabsContent>
        <TabsContent value="steps">
          <StepsTable steps={d.steps} source={`${src}.steps`} />
        </TabsContent>
        <TabsContent value="specialists">
          <SpecialistCalls
            calls={d.specialist_calls}
            source={`${src}.specialist_calls`}
          />
        </TabsContent>
        <TabsContent value="program">
          <RawValue value={d.program} source={`${src}.program`} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
