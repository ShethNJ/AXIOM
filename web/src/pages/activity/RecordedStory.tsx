import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { RawValue } from "@/pages/workspace/common/RawValue";
import type { EventOut, RestartOut } from "@/pages/workspace/jobsApi";
import { AdvanceResult } from "./Dispatch";
import type { AdvanceOut } from "./dispatchApi";
import { InjectResult } from "./Inject";
import { RestartResult } from "./Restart";
import { useRecordedStory, type StoryEntry } from "./storyApi";

function StepBody({
  entry,
  response,
}: {
  entry: StoryEntry;
  response: unknown;
}) {
  const tail = entry.path.split("/").pop();
  const source = `replay/${entry.file}`;
  if (response && typeof response === "object") {
    if (tail === "advance")
      return <AdvanceResult r={response as AdvanceOut} source={source} />;
    if (tail === "events") return <InjectResult r={response as EventOut} />;
    if (tail === "restart") return <RestartResult r={response as RestartOut} />;
  }
  return <RawValue value={response} source={source} />;
}

/**
 * Replay mode: the requests recorded against this job (INDEX.json), shown read-only in order with their recorded
 * responses. Nothing here sends anything; approve and advance are refused in replay.
 */
export function RecordedStory({ jobId }: { jobId: string }) {
  const q = useRecordedStory(jobId, true);
  if (q.isLoading)
    return <LoadingState label="Loading the recorded story" rows={3} />;
  if (q.isError)
    return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const steps = q.data?.steps ?? [];
  if (!steps.length)
    return (
      <EmptyState
        title="No recorded story for this job"
        reason="The replay recording holds no POST requests against this job."
      />
    );
  return (
    <div className="flex flex-col gap-3" data-testid="recorded-story">
      <p className="text-xs text-fg-muted">
        Read-only: these are recorded responses, replayed from the fixtures. No
        button on this page sends anything in replay mode.
        {q.data?.simulatedApprovals && <> {q.data.simulatedApprovals}.</>}
      </p>
      <ol className="flex flex-col gap-3">
        {steps.map(({ entry, response }, i) => (
          <li
            key={entry.file}
            className="rounded-md border border-border px-3 py-3"
            data-testid="story-step"
          >
            <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
              <span className="font-semibold">Step {i + 1}</span>
              <Badge variant="outline" className="normal-case font-mono">
                {entry.label}
              </Badge>
              <code className="font-mono text-fg-muted">
                {entry.method} {entry.path}
              </code>
              <span className="text-fg-subtle">HTTP {entry.status}</span>
            </div>
            {entry.description && (
              <p className="mb-2 text-sm">{entry.description}</p>
            )}
            {entry.request != null && (
              <details className="mb-2 text-xs">
                <summary className="cursor-pointer text-fg-muted focus-visible:outline-2 focus-visible:outline-ring">
                  Recorded request body
                </summary>
                <pre className="mt-1 overflow-x-auto font-mono text-2xs">
                  {JSON.stringify(entry.request, null, 2)}
                </pre>
              </details>
            )}
            <StepBody entry={entry} response={response} />
          </li>
        ))}
      </ol>
    </div>
  );
}
