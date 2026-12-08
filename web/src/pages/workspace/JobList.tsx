import { ListChecks } from "lucide-react";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { cn } from "@/lib/utils";
import { StatusBadge, Timestamp } from "./common/bits";
import { useJobs } from "./jobsApi";

/** Persistent job list (GET /api/jobs: the durable job stores under var/jobs). */
export function JobList({
  selected,
  onSelect,
  filter,
}: {
  selected: string | null;
  onSelect: (id: string) => void;
  filter?: (objective: string | null) => boolean;
}) {
  const q = useJobs();
  if (q.isLoading) return <LoadingState label="Loading jobs" />;
  if (q.isError)
    return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const jobs = (q.data ?? []).filter((j) => !filter || filter(j.objective));
  if (jobs.length === 0) {
    return (
      <EmptyState
        title="No jobs yet"
        reason="No durable job store exists under var/jobs. Run a job from the AI Workspace (or python -m cpath.cli) and it appears here."
      />
    );
  }
  return (
    <ul className="flex flex-col gap-1" aria-label="Jobs">
      {jobs.map((j) => {
        const active = j.job_id === selected;
        return (
          <li key={j.job_id}>
            <button
              type="button"
              onClick={() => onSelect(j.job_id)}
              aria-current={active ? "true" : undefined}
              className={cn(
                "flex w-full flex-col gap-1 rounded-md border px-3 py-2 text-left hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-ring",
                active ? "border-accent/60 bg-surface-2" : "border-border",
              )}
            >
              <span className="line-clamp-2 text-sm font-medium">
                {j.text ?? (
                  <span className="text-fg-subtle">
                    (job text not recorded)
                  </span>
                )}
              </span>
              <span className="flex flex-wrap items-center gap-1.5">
                <StatusBadge status={j.status} />
                <code className="font-mono text-2xs text-fg-subtle">
                  {j.objective ?? "unknown objective"}
                </code>
              </span>
              <span className="flex items-center justify-between gap-2">
                <code className="font-mono text-2xs text-fg-subtle">
                  {j.job_id}
                </code>
                <Timestamp iso={j.updated_at} />
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

export function JobListHeader() {
  return (
    <span className="flex items-center gap-2">
      <ListChecks className="size-4 text-fg-muted" aria-hidden /> Jobs
    </span>
  );
}
