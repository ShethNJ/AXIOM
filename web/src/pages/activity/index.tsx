import { useSearchParams } from "react-router-dom";
import { PageHeader } from "@/components/PageHeader";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Num } from "@/components/Num";
import {
  Hash,
  Section,
  StatusBadge,
  Timestamp,
} from "@/pages/workspace/common/bits";
import { useReplayMode } from "@/pages/workspace/common/mode";
import { JobList, JobListHeader } from "@/pages/workspace/JobList";
import { useJob, useSession } from "@/pages/workspace/jobsApi";
import { ApprovalPanel, ApprovalRecords } from "./Approval";
import { InjectEvent } from "./Inject";
import { ActionLog, EventLog, Outbox } from "./Logs";
import { RestartDemo } from "./Restart";
import { DispatchPanel } from "./Dispatch";
import { awaitingDispatch } from "./dispatchApi";
import { RecordedStory } from "./RecordedStory";
import { SessionPanel } from "./Session";
import { useSessionBlock } from "./sessionBlock";

function JobActivity({
  jobId,
  canApprove,
  blocked,
  replay,
}: {
  jobId: string;
  canApprove: boolean;
  blocked: string | null;
  replay: boolean;
}) {
  const q = useJob(jobId);
  if (q.isLoading) return <LoadingState label={`Loading ${jobId}`} rows={6} />;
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
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-1.5">
        <p className="text-base font-medium">{d.text}</p>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-muted">
          <StatusBadge status={d.status} />
          <span>
            objective <code className="font-mono text-fg">{d.objective}</code>
          </span>
          <span>
            step{" "}
            <Num value={d.step} unit="count" source={`jobs/${d.job_id}.step`} />
          </span>
          <span>
            plan <Hash value={d.plan_hash} />
          </span>
          <span>
            updated <Timestamp iso={d.updated_at} />
          </span>
        </div>
      </div>
      <Section
        title="Pending approval"
        description="A plan executes only with a human approval bound to its exact hash."
      >
        <div className="flex flex-col gap-3">
          <DispatchPanel
            jobId={d.job_id}
            pending={awaitingDispatch(d)}
            canDispatch={canApprove}
            blockedReason={blocked}
          />
          <ApprovalPanel
            jobId={d.job_id}
            pending={d.pending_approval}
            canApprove={canApprove}
            blockedReason={blocked}
          />
        </div>
      </Section>
      <Section
        title="Invalidated and rejected approvals"
        description="Approvals that no longer apply, with the reason the runtime recorded."
      >
        <div className="flex flex-col gap-3">
          <ApprovalRecords
            rows={d.invalidated_approvals ?? []}
            kind="invalidated"
            source={`jobs/${d.job_id}.invalidated_approvals`}
          />
          {(d.rejected_approvals ?? []).length > 0 && (
            <ApprovalRecords
              rows={d.rejected_approvals}
              kind="rejected"
              source={`jobs/${d.job_id}.rejected_approvals`}
            />
          )}
        </div>
      </Section>
      {replay && (
        <Section
          title="Recorded story"
          description="Replay mode: what was recorded against this job (evidence, the stale dispatch, the approved dispatch, restart), read-only."
        >
          <RecordedStory jobId={d.job_id} />
        </Section>
      )}
      <Section
        title="Logs"
        description="Everything the job saw and did, in order."
      >
        <Tabs defaultValue="events">
          <TabsList aria-label="Logs">
            <TabsTrigger value="events">Event log</TabsTrigger>
            <TabsTrigger value="actions">Action log</TabsTrigger>
            <TabsTrigger value="outbox">Outbox</TabsTrigger>
          </TabsList>
          <TabsContent value="events">
            <EventLog jobId={d.job_id} />
          </TabsContent>
          <TabsContent value="actions">
            <ActionLog jobId={d.job_id} />
          </TabsContent>
          <TabsContent value="outbox">
            <Outbox jobId={d.job_id} />
          </TabsContent>
        </Tabs>
      </Section>
      <Section
        id="new-evidence"
        title="New evidence: re-plan"
        description="Deliver a prepared SYNTHETIC document to this job (POST /api/jobs/{id}/events)."
      >
        <InjectEvent jobId={d.job_id} objective={d.objective} />
      </Section>
      <Section
        id="restart-recovery"
        title="Restart recovery"
        description="Kill-and-restart simulation (POST /api/jobs/{id}/restart)."
      >
        <RestartDemo jobId={d.job_id} objective={d.objective} />
      </Section>
    </div>
  );
}

/** Activity & Approvals (/activity): jobs, logs, the human approval channel, invalidations, restart recovery. */
export default function ActivityPage() {
  const [params, setParams] = useSearchParams();
  const selected = params.get("job");
  const { replay } = useReplayMode();
  const blocked = useSessionBlock(replay);
  const session = useSession(blocked === null);
  const select = (id: string) =>
    setParams((p) => {
      const n = new URLSearchParams(p);
      n.set("job", id);
      return n;
    });

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-5">
      <PageHeader
        title="Activity & Approvals"
        description="The human channel. Agents can draft and plan; only a logged-in human who types the plan hash can approve what is sent."
      />
      <Section
        title="Human session"
        description="Approvals need a human session (HttpOnly cookie), a CSRF header and the typed plan-hash prefix."
      >
        <SessionPanel replay={replay} />
      </Section>
      <div className="grid gap-5 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <Section
          title={<JobListHeader />}
          description="Durable job stores (GET /api/jobs)."
          className="self-start"
        >
          <JobList selected={selected} onSelect={select} />
        </Section>
        <div className="min-w-0">
          {selected ? (
            <JobActivity
              jobId={selected}
              canApprove={blocked === null && !!session.data?.authenticated}
              blocked={blocked ?? null}
              replay={replay}
            />
          ) : (
            <EmptyState
              title="No job selected"
              reason="Pick a job to see its events, approvals, outbox and restart recovery."
            />
          )}
        </div>
      </div>
    </div>
  );
}
