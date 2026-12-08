import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Clock,
  FilePlus2,
  HelpCircle,
  Mail,
  RotateCcw,
  Send,
  type LucideIcon,
} from "lucide-react";
import type { ReactNode } from "react";
import { Num } from "@/components/Num";
import { LoadingState } from "@/components/states";
import { cn } from "@/lib/utils";
import { Hash } from "@/pages/workspace/common/bits";
import { TechDetails } from "@/pages/workspace/common/Named";
import { RawValue } from "@/pages/workspace/common/RawValue";
import {
  useJob,
  useJobEvents,
  useJobOutbox,
  type ApprovalRecord,
  type EventRow,
  type JobDetail,
  type OutboxRow,
  type RestartOut,
} from "@/pages/workspace/jobsApi";
import { AdvanceResult } from "./Dispatch";
import { awaitingDispatch, type AdvanceOut } from "./dispatchApi";
import { useRecordedStory, type StoryEntry } from "./storyApi";

type Tone = "done" | "voided" | "blocked" | "waiting" | "info";

/** Status is carried by icon + word; colour only repeats it. */
const TONE: Record<Tone, { cls: string; ring: string }> = {
  done: { cls: "text-success", ring: "border-success/50 bg-success-soft" },
  voided: { cls: "text-danger", ring: "border-danger/50 bg-danger-soft" },
  blocked: { cls: "text-danger", ring: "border-danger/50 bg-danger-soft" },
  waiting: { cls: "text-accent", ring: "border-accent/50 bg-accent-soft" },
  info: { cls: "text-fg-muted", ring: "border-border-strong bg-surface-2" },
};

interface Step {
  key: string;
  tone: Tone;
  icon: LucideIcon;
  status: string;
  title: ReactNode;
  body?: ReactNode;
  tech?: ReactNode;
  /** Plan hash this step is about (used to place recorded dispatch steps after the approval they used). */
  hash?: string | null;
}

const SENT_STATES = new Set(["sent", "acknowledged", "delivered"]);

function approvedStep(
  key: string,
  by: string | null | undefined,
  hash: string | null | undefined,
  channel?: string | null,
): Step {
  return {
    key,
    tone: "done",
    icon: CheckCircle2,
    status: "Approved",
    title: <>Plan approved by {by ?? "an unrecorded approver"}</>,
    body: (
      <>
        The approval is bound to this exact plan. Nothing is sent until the
        dispatch step re-checks that the plan is unchanged.
      </>
    ),
    tech: (
      <span>
        plan <Hash value={hash} />{" "}
        {channel && (
          <>
            · channel <code className="font-mono">{channel}</code>
          </>
        )}
      </span>
    ),
    hash,
  };
}

function voidStep(key: string, a: ApprovalRecord): Step {
  return {
    key,
    tone: "voided",
    icon: AlertTriangle,
    status: "Approval voided",
    title: <>The earlier approval no longer applies</>,
    body: (
      <blockquote
        className="border-l-2 border-danger/50 pl-2 text-fg"
        data-testid="story-void-reason"
      >
        {a.reason ?? "no reason recorded"}
      </blockquote>
    ),
    tech: (
      <span>
        approved plan <Hash value={a.plan_hash} />
      </span>
    ),
    hash: a.plan_hash,
  };
}

function eventStep(ev: EventRow): Step {
  const p = ev.payload ?? {};
  const doc = (p.document ?? null) as {
    sender?: string;
    subject?: string;
  } | null;
  if (doc) {
    return {
      key: `ev${ev.seq}`,
      tone: "info",
      icon: Mail,
      status: "New evidence",
      title: (
        <>
          New email from {doc.sender ?? "an unknown sender"}
          {doc.subject && <>: “{doc.subject}”</>}
        </>
      ),
      body: <>The agent read it, updated what it knows, and re-planned.</>,
      tech: (
        <RawValue value={p} source={`events[${ev.seq}].payload`} depth={1} />
      ),
    };
  }
  return {
    key: `ev${ev.seq}`,
    tone: "info",
    icon: HelpCircle,
    status: "Event",
    title: <>{ev.kind.replace(/_/g, " ")}</>,
    tech: <RawValue value={p} source={`events[${ev.seq}].payload`} depth={1} />,
  };
}

function advanceStep(e: StoryEntry, r: AdvanceOut): Step {
  const prefix = (e.request as { plan_hash_prefix?: string } | null)
    ?.plan_hash_prefix;
  const tech = (
    <>
      <AdvanceResult r={r} source={`replay/${e.file}`} />
      {e.description && <p>Recording note: {e.description}</p>}
    </>
  );
  if (r.dispatched === 0) {
    return {
      key: e.file,
      tone: "blocked",
      icon: Ban,
      status: "Nothing sent",
      title: <>Dispatch tried with the old approval: nothing was sent</>,
      body: (
        <>
          The plan had changed since it was approved, so the runtime refused to
          send anything.
        </>
      ),
      tech,
      hash: prefix,
    };
  }
  return {
    key: e.file,
    tone: r.duplicate_messages === 0 ? "done" : "voided",
    icon: Send,
    status: "Sent",
    title: (
      <>
        <Num
          value={r.dispatched}
          unit="count"
          source={`replay/${e.file}.dispatched`}
        />{" "}
        messages sent,{" "}
        <Num
          value={r.duplicate_messages}
          unit="count"
          source={`replay/${e.file}.duplicate_messages`}
        />{" "}
        duplicates
      </>
    ),
    body: (
      <>Each approved email went out once, under the plan that was approved.</>
    ),
    tech,
    hash: prefix,
  };
}

function restartStep(e: StoryEntry, r: RestartOut): Step {
  const ok = r.duplicate_messages === 0 && r.identical !== false;
  return {
    key: e.file,
    tone: ok ? "done" : "voided",
    icon: RotateCcw,
    status: ok ? "Recovered" : "Differences",
    title: <>Crash test: the job was killed mid-run and restarted</>,
    body: (
      <>
        It resumed at step{" "}
        <Num
          value={r.resumed_at_step}
          unit="count"
          source={`replay/${e.file}.resumed_at_step`}
        />{" "}
        and the mailbox held{" "}
        <Num
          value={r.mailbox_messages}
          unit="count"
          source={`replay/${e.file}.mailbox_messages`}
        />{" "}
        messages with{" "}
        <Num
          value={r.duplicate_messages}
          unit="count"
          source={`replay/${e.file}.duplicate_messages`}
        />{" "}
        duplicates
        {r.identical ? ", identical to the uninterrupted run." : "."}
      </>
    ),
    tech: <RawValue value={r} source={`replay/${e.file}`} depth={1} />,
  };
}

function currentStep(d: JobDetail): Step {
  if (d.pending_approval)
    return {
      key: "now",
      tone: "waiting",
      icon: Clock,
      status: "Waiting for you",
      title: <>Waiting for a person to approve the plan</>,
      body: (
        <>
          <a
            href="#approve"
            className="font-medium underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-ring"
          >
            Review the messages and approve
          </a>{" "}
          below. Nothing is sent before that.
        </>
      ),
      hash: d.pending_approval.plan_hash,
    };
  if (awaitingDispatch(d).length)
    return {
      key: "now",
      tone: "waiting",
      icon: Clock,
      status: "Approved",
      title: <>Approved, waiting to dispatch</>,
      body: <>The dispatch step below sends the approved messages.</>,
    };
  if (d.needs_human || d.status === "needs_human")
    return {
      key: "now",
      tone: "waiting",
      icon: HelpCircle,
      status: "Needs a person",
      title: <>The agent needs a person to decide</>,
      body: d.reason ?? undefined,
    };
  if (d.status === "done")
    return {
      key: "now",
      tone: "done",
      icon: CheckCircle2,
      status: "Finished",
      title: <>Job finished</>,
    };
  return {
    key: "now",
    tone: "info",
    icon: Clock,
    status: d.status.replace(/_/g, " "),
    title: <>Current state: {d.status.replace(/_/g, " ")}</>,
  };
}

/** Builds the job's story from its own records: events, approvals (including voided ones), outbox, and (replay) the recorded dispatch and restart responses. */
function buildStory(
  d: JobDetail,
  events: EventRow[],
  outbox: OutboxRow[],
  recorded: { entry: StoryEntry; response: unknown }[],
): Step[] {
  const steps: Step[] = [];
  const planned = outbox.length || d.pending_approval?.actions.length || 0;
  steps.push({
    key: "start",
    tone: "done",
    icon: FilePlus2,
    status: "Started",
    title: <>Job started: “{d.text}”</>,
    body: planned ? (
      <>
        The agent planned{" "}
        <Num
          value={planned}
          unit="count"
          source={`jobs/${d.job_id}.outbox.rows.length`}
        />{" "}
        messages and stopped for a human approval before sending any of them.
      </>
    ) : undefined,
  });
  const inv = d.invalidated_approvals ?? [];
  const approvalHashes = new Set(
    events
      .filter((e) => e.kind === "approval_given")
      .map((e) => String(e.payload?.plan_hash ?? "")),
  );
  const placed = new Set<number>();
  const voided = new Set<number>();
  const placeApprovals = () =>
    inv.forEach((a, i) => {
      if (!placed.has(i) && !approvalHashes.has(a.plan_hash ?? ""))
        steps.push(
          approvedStep(`inv${i}`, a.approved_by, a.plan_hash, a.channel),
        );
      placed.add(i);
    });
  const placeVoids = () =>
    inv.forEach((a, i) => {
      if (!voided.has(i)) steps.push(voidStep(`void${i}`, a));
      voided.add(i);
    });
  for (const ev of [...events].sort((a, b) => a.seq - b.seq)) {
    if (ev.kind === "approval_given") {
      const p = ev.payload as {
        approved_by?: string;
        plan_hash?: string;
        channel?: string;
      };
      steps.push(
        approvedStep(`ev${ev.seq}`, p.approved_by, p.plan_hash, p.channel),
      );
    } else if (ev.payload && "document" in ev.payload) {
      placeApprovals();
      steps.push(eventStep(ev));
      placeVoids();
    } else steps.push(eventStep(ev));
  }
  placeApprovals();
  placeVoids();

  let dispatched = false;
  for (const { entry, response } of recorded) {
    const tail = entry.path.split("/").pop();
    if (tail !== "advance" || !response || typeof response !== "object")
      continue;
    const s = advanceStep(entry, response as AdvanceOut);
    const prefix = s.hash ?? "";
    let at = -1;
    steps.forEach((x, i) => {
      if (prefix && x.hash?.startsWith(prefix)) at = i;
    });
    steps.splice(at >= 0 ? at + 1 : steps.length, 0, s);
    dispatched ||= (response as AdvanceOut).dispatched > 0;
  }
  const sent = outbox.filter(
    (r) => SENT_STATES.has(String(r.state)) || r.result === "delivered",
  );
  if (!dispatched && sent.length) {
    steps.push({
      key: "sent",
      tone: "done",
      icon: Send,
      status: "Sent",
      title: (
        <>
          <Num
            value={sent.length}
            unit="count"
            source={`jobs/${d.job_id}/outbox.rows(sent)`}
          />{" "}
          messages sent
        </>
      ),
      body: (
        <>Each under the plan hash that was approved; see the outbox below.</>
      ),
    });
  }
  for (const { entry, response } of recorded) {
    if (
      entry.path.endsWith("/restart") &&
      response &&
      typeof response === "object"
    )
      steps.push(restartStep(entry, response as RestartOut));
  }
  steps.push(currentStep(d));
  return steps;
}

export function StoryTimeline({ steps }: { steps: Step[] }) {
  return (
    <ol
      className="relative flex flex-col"
      data-testid="job-story"
      aria-label="What happened, in order"
    >
      {steps.map((s, i) => {
        const t = TONE[s.tone];
        const Icon = s.icon;
        const last = i === steps.length - 1;
        return (
          <li
            key={s.key}
            className="relative grid grid-cols-[2rem_minmax(0,1fr)] gap-x-3 pb-5 last:pb-0"
            data-testid="story-step"
            data-tone={s.tone}
          >
            {!last && (
              <span
                className="absolute top-8 bottom-0 left-4 w-px -translate-x-1/2 bg-border-strong"
                aria-hidden
              />
            )}
            <span
              className={cn(
                "relative z-10 flex size-8 items-center justify-center rounded-full border",
                t.ring,
              )}
              aria-hidden
            >
              <Icon className={cn("size-4", t.cls)} />
            </span>
            <div className="min-w-0 pt-1">
              <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                <span
                  className={cn(
                    "text-2xs font-semibold uppercase tracking-wide",
                    t.cls,
                  )}
                >
                  {s.status}
                </span>
                <span className="text-sm font-medium text-fg">{s.title}</span>
              </div>
              {s.body && (
                <div className="mt-1 max-w-3xl text-sm text-fg-muted">
                  {s.body}
                </div>
              )}
              {s.tech && <TechDetails className="mt-1.5">{s.tech}</TechDetails>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** "What happened": the job's trust story as a vertical timeline, at the top of the Activity page. */
export function JobStory({
  jobId,
  replay,
}: {
  jobId: string;
  replay: boolean;
}) {
  const d = useJob(jobId);
  const ev = useJobEvents(jobId);
  const ob = useJobOutbox(jobId);
  const rec = useRecordedStory(jobId, replay);
  if (d.isLoading || ev.isLoading || ob.isLoading || (replay && rec.isLoading))
    return <LoadingState label="Loading what happened" rows={4} />;
  if (!d.data) return null;
  const steps = buildStory(
    d.data,
    ev.data?.events ?? [],
    ob.data?.rows ?? [],
    rec.data?.steps ?? [],
  );
  return (
    <div className="flex flex-col gap-3">
      <StoryTimeline steps={steps} />
      {(ev.isError || ob.isError || rec.isError) && (
        <p role="alert" className="text-xs text-danger">
          Part of this job's record could not be loaded, so the story may be
          incomplete:{" "}
          {[ev.error, ob.error, rec.error]
            .filter(Boolean)
            .map((e) => (e instanceof Error ? e.message : String(e)))
            .join("; ")}
        </p>
      )}
      {replay && rec.data?.simulatedApprovals && (
        <TechDetails label="About the approvals in this recording">
          <p>{rec.data.simulatedApprovals}.</p>
        </TechDetails>
      )}
    </div>
  );
}
