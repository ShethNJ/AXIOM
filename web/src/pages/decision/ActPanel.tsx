import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { isReplay } from "@/api/config";
import type { Card as CardData, ProjectState } from "@/api/types";
import { ApprovalForm } from "@/components/approval/ApprovalForm";
import { DecisionPanel } from "@/components/DecisionPanel";
import { LeverChips } from "@/components/LeverChips";
import { Num } from "@/components/Num";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Term } from "@/components/Term";
import { Badge } from "@/components/ui/badge";
import { WhyRight } from "@/components/WhyRight";
import { chosenQuestion } from "./select";

interface JobRow {
  job_id: string;
  text?: string;
  objective?: string;
  status?: string;
  updated_at?: string;
}

function jobRows(data: unknown): JobRow[] {
  if (Array.isArray(data)) return data as JobRow[];
  if (data && typeof data === "object" && Array.isArray((data as { jobs?: unknown }).jobs)) return (data as { jobs: JobRow[] }).jobs;
  return [];
}

function pendingHash(detail: Record<string, unknown> | undefined): string | undefined {
  if (!detail) return undefined;
  const p = (detail.pending_approval ?? detail.pending) as Record<string, unknown> | undefined;
  const h = (p && typeof p === "object" ? p.plan_hash : undefined) ?? detail.plan_hash;
  return typeof h === "string" && h ? h : undefined;
}

function PendingJob({ job }: { job: JobRow }) {
  const q = useQuery({ queryKey: [isReplay() ? "replay" : "live", "job", job.job_id], queryFn: ({ signal }) => api.job(job.job_id, signal) });
  if (q.isLoading) return <LoadingState label={`Loading ${job.job_id}`} rows={1} />;
  if (q.isError) return <ErrorState error={q.error} />;
  const h = pendingHash(q.data);
  if (!h) return <div className="text-xs text-fg-subtle">No plan hash awaiting approval in GET /api/jobs/{job.job_id}.</div>;
  return <ApprovalForm jobId={job.job_id} planHash={h} onApproved={() => void q.refetch()} />;
}

export function ActPanel({ card, project }: { card: CardData; project?: ProjectState }) {
  const a = card.ask?.result;
  const dec = a?.decision;
  const q = chosenQuestion(card);
  const jobs = useQuery({ queryKey: [isReplay() ? "replay" : "live", "jobs"], queryFn: ({ signal }) => api.jobs(signal) });
  const rows = jobRows(jobs.data);
  return (
    <DecisionPanel
      id="act"
      tag="ACT"
      title="What happens next, and who approves it"
      verdict={
        dec ? (
          <span>
            On day <Num value={dec.executes_day} unit="none" source="ask.result.decision.executes_day" />: {dec.choice}
            {dec.question_id && <> ({dec.question_id})</>}. Nothing irreversible happens without a human approval of the exact plan.
          </span>
        ) : undefined
      }
      description="Drafted actions are bound to a plan hash. A human approves that hash. If new evidence changes the plan, the hash changes and the old approval is void."
    >
      {dec && (
        <ol className="flex flex-col gap-2 text-sm">
          {(dec.reserve ?? []).length > 0 && (
            <li className="flex flex-wrap items-center gap-2">
              <Badge variant="accent">1</Badge> Hold <LeverChips ids={dec.reserve} project={project} /> for{" "}
              <Num value={q?.reservation_cost_usd} unit="usd" source="ask.result.ask[q].reservation_cost_usd" />
            </li>
          )}
          {dec.question_id && (
            <li className="flex flex-wrap items-center gap-2">
              <Badge variant="accent">{(dec.reserve ?? []).length > 0 ? 2 : 1}</Badge> Ask {dec.question_id}
              {q && <span className="text-fg-muted">({q.owner_role})</span>}
            </li>
          )}
          {(dec.lever_ids_now ?? []).length > 0 && (
            <li className="flex flex-wrap items-center gap-2">
              <Badge variant="accent">now</Badge> Buy <LeverChips ids={dec.lever_ids_now} project={project} />
            </li>
          )}
          {q?.then?.map((t) => (
            <li key={t.answer} className="ml-7 flex flex-wrap items-center gap-2 text-fg-muted">
              <ArrowRight className="size-3.5" aria-hidden /> if {t.answer} (P <Num value={t.p_answer} unit="prob" source="ask.result.ask[q].then[].p_answer" />
              ): buy <LeverChips ids={t.then_buy} project={project} />
            </li>
          ))}
        </ol>
      )}
      <div>
        <div className="mb-1.5 flex items-center justify-between">
          <span className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Jobs on the durable runtime</span>
          <Link to="/activity" className="text-xs text-accent underline-offset-4 hover:underline">
            Activity & Approvals
          </Link>
        </div>
        {jobs.isLoading ? (
          <LoadingState label="Loading jobs (GET /api/jobs)" rows={2} />
        ) : jobs.isError ? (
          <ErrorState error={jobs.error} onRetry={() => void jobs.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState title="No jobs yet" reason="No job has been run on this backend. Start one in the AI Workspace." />
        ) : (
          <ul className="flex flex-col gap-3">
            {rows.map((j) => (
              <li key={j.job_id} className="rounded-md border border-border px-3 py-2.5">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="font-mono text-xs">{j.job_id}</span>
                  {j.status && <Badge variant={j.status === "waiting_approval" ? "accent" : j.status === "needs_human" ? "danger" : "neutral"}>{j.status}</Badge>}
                  {j.objective && <span className="text-xs text-fg-muted">{j.objective}</span>}
                </div>
                {j.text && <div className="mt-0.5 text-xs text-fg-muted">“{j.text}”</div>}
                {j.status === "waiting_approval" && (
                  <div className="mt-2">
                    <PendingJob job={j} />
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      <WhyRight>
        <p>
          An agent can draft and request, but cannot approve: there is no MCP tool that approves. A human approves through this UI. They
          type a one-time login token, which creates an HttpOnly session, and then the first 8 characters of the{" "}
          <Term id="plan_hash">plan hash</Term>. The approval covers exactly those drafted actions.
        </p>
        <p>
          If an email arrives that changes the plan, the hash changes. The runtime then reports the earlier approval as invalidated and
          never executes it. Sends go through an idempotent outbox, so a crash and restart cannot send the same message twice.
        </p>
      </WhyRight>
    </DecisionPanel>
  );
}
