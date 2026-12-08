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
import { TechDetails } from "@/pages/workspace/common/Named";
import { JobList } from "@/pages/workspace/JobList";
import { useJob, useJobs, useSession } from "@/pages/workspace/jobsApi";
import { useSelectedJob } from "@/pages/workspace/useSelectedJob";
import { ApprovalPanel, ApprovalRecords } from "./Approval";
import { InjectEvent } from "./Inject";
import { ActionLog, EventLog, Outbox } from "./Logs";
import { RestartDemo } from "./Restart";
import { DispatchPanel } from "./Dispatch";
import { awaitingDispatch } from "./dispatchApi";
import { SessionPanel } from "./Session";
import { useSessionBlock } from "./sessionBlock";
import { JobStory } from "./Story";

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
        reason={`The server returned nothing for job ${jobId}.`}
      />
    );
  const invalidated = d.invalidated_approvals ?? [];
  const rejected = d.rejected_approvals ?? [];
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1.5">
        <h2 className="text-xl font-semibold tracking-tight">“{d.text}”</h2>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-muted">
          <StatusBadge status={d.status} />
          <span>
            updated <Timestamp iso={d.updated_at} />
          </span>
          <span className="font-mono text-2xs text-fg-subtle">{d.job_id}</span>
        </div>
        <TechDetails>
          <span>
            objective <code className="font-mono">{d.objective}</code> · step{" "}
            <Num value={d.step} unit="count" source={`jobs/${d.job_id}.step`} />{" "}
            · current plan <Hash value={d.plan_hash} />
          </span>
        </TechDetails>
      </div>

      <Section
        title="What happened"
        description="This job's story, from its own records: every approval, every change of plan, and what was actually sent."
      >
        <JobStory jobId={d.job_id} replay={replay} />
      </Section>

      <Section
        id="approve"
        title="Your decision"
        description="Agents draft and plan. Only a signed-in person who types the start of the plan's fingerprint can approve what is sent."
      >
        <div className="flex flex-col gap-5">
          <SessionPanel replay={replay} />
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

      {(invalidated.length > 0 || rejected.length > 0) && (
        <Section
          title="Approvals that no longer apply"
          description="Each one with the reason the runtime recorded, word for word."
        >
          <div className="flex flex-col gap-3">
            {invalidated.length > 0 && (
              <ApprovalRecords
                rows={invalidated}
                kind="invalidated"
                source={`jobs/${d.job_id}.invalidated_approvals`}
              />
            )}
            {rejected.length > 0 && (
              <ApprovalRecords
                rows={rejected}
                kind="rejected"
                source={`jobs/${d.job_id}.rejected_approvals`}
              />
            )}
          </div>
        </Section>
      )}

      <div className="grid gap-6 xl:grid-cols-2">
        <Section
          id="new-evidence"
          title="Send it new evidence"
          description="Deliver a prepared, synthetic email to this job and watch it re-plan."
        >
          <InjectEvent jobId={d.job_id} objective={d.objective} />
        </Section>
        <Section
          id="restart-recovery"
          title="Crash-and-restart test"
          description="Kill the job mid-run and restart it; it must resume without sending anything twice."
        >
          <RestartDemo jobId={d.job_id} objective={d.objective} />
        </Section>
      </div>

      <Section
        title="Full records"
        description="Everything the job saw and did, in order."
      >
        <Tabs defaultValue="outbox">
          <TabsList aria-label="Records">
            <TabsTrigger value="outbox">Messages</TabsTrigger>
            <TabsTrigger value="events">Events</TabsTrigger>
            <TabsTrigger value="actions">Steps</TabsTrigger>
          </TabsList>
          <TabsContent value="outbox">
            <Outbox jobId={d.job_id} />
          </TabsContent>
          <TabsContent value="events">
            <EventLog jobId={d.job_id} />
          </TabsContent>
          <TabsContent value="actions">
            <ActionLog jobId={d.job_id} />
          </TabsContent>
        </Tabs>
      </Section>
    </div>
  );
}

/** Activity & Approvals (/activity): each job's trust story, the human approval channel, evidence and restart tests. */
export default function ActivityPage() {
  const [selected, select] = useSelectedJob();
  const { replay } = useReplayMode();
  const blocked = useSessionBlock(replay);
  const session = useSession(blocked === null);
  const jobs = useJobs();

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-6">
      <PageHeader
        title="Activity & Approvals"
        description="What each job did, why, and the one place a person approves what gets sent."
      />
      <div className="grid gap-6 lg:grid-cols-[17rem_minmax(0,1fr)]">
        <nav
          aria-label="Jobs"
          className="flex flex-col gap-2 self-start lg:sticky lg:top-4"
        >
          <h2 className="text-sm font-semibold text-fg-muted">Jobs</h2>
          <JobList selected={selected} onSelect={select} />
        </nav>
        <div className="min-w-0">
          {selected ? (
            <JobActivity
              jobId={selected}
              canApprove={blocked === null && !!session.data?.authenticated}
              blocked={blocked ?? null}
              replay={replay}
            />
          ) : jobs.data && jobs.data.length === 0 ? (
            <EmptyState
              title="No jobs yet"
              reason="Run a job from the AI Workspace and its story, approvals and messages appear here."
            />
          ) : jobs.isError ? (
            <ErrorState
              error={jobs.error}
              onRetry={() => void jobs.refetch()}
            />
          ) : (
            <LoadingState label="Opening the most relevant job" rows={4} />
          )}
        </div>
      </div>
    </div>
  );
}
