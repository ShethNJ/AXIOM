import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Loader2, Send } from "lucide-react";
import { apiPost } from "@/api/client";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { RawValue } from "@/pages/workspace/common/RawValue";
import { jobKeys } from "@/pages/workspace/jobsApi";
import { dispatchUrl, useDispatchPath } from "./dispatchApi";

/**
 * "Approved, waiting to dispatch": the approval is recorded, nothing is sent yet. Dispatching re-checks the plan
 * hash first; if evidence changed the plan in between, the approval is invalidated instead of executed.
 */
export function DispatchPanel({ jobId, blockedReason }: { jobId: string; blockedReason: string | null }) {
  const qc = useQueryClient();
  const { template, loading } = useDispatchPath();
  const m = useMutation({
    mutationFn: () => apiPost<Record<string, unknown>>(dispatchUrl(template!, jobId), {}),
    onSettled: () => {
      for (const k of [jobKeys.detail(jobId), jobKeys.events(jobId), jobKeys.actions(jobId), jobKeys.outbox(jobId), jobKeys.all()])
        void qc.invalidateQueries({ queryKey: k });
    },
  });
  const reason =
    blockedReason ??
    (!loading && !template
      ? "This backend has no dispatch step in its API yet (no POST /api/jobs/{id}/advance or /dispatch in its OpenAPI schema)."
      : null);
  return (
    <div className="flex flex-col gap-2 rounded-md border border-accent/50 bg-accent-soft px-3 py-3" data-testid="awaiting-dispatch">
      <div className="text-sm font-semibold text-accent">Approved, waiting to dispatch</div>
      <p className="text-xs text-fg">
        The approval is recorded against the plan hash, but nothing has been sent. Dispatch re-checks the hash first: if new evidence
        arrives before then and changes the plan, this approval is invalidated (listed below) and nothing is sent.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant="outline" disabled={!!reason || loading || m.isPending} onClick={() => m.mutate()}>
          {m.isPending ? <Loader2 className="animate-spin motion-reduce:animate-none" aria-hidden /> : <Send aria-hidden />}
          Dispatch now (simulated)
        </Button>
        {reason && <span className="text-xs text-fg-muted">{reason}</span>}
      </div>
      <div aria-live="polite">
        {m.isError && <ErrorState error={m.error} />}
        {m.data && (
          <div className="rounded-md border border-border bg-surface px-3 py-2" data-testid="dispatch-result">
            <RawValue value={m.data} source="dispatch" />
          </div>
        )}
      </div>
    </div>
  );
}
