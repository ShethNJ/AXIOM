import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/api/client";
import { isReplay } from "@/api/config";
import type { JobDetail } from "@/pages/workspace/jobsApi";

/**
 * The separate "advance / dispatch" step that sends approved actions after re-validating the plan hash.
 * wG is adding it; until its exact path is fixed, it is discovered from the backend's OpenAPI document
 * (POST /api/jobs/{id}/advance or /dispatch). Absent -> the action is disabled with the reason.
 */
const DISPATCH_RE = /^\/api\/jobs\/\{[^}]+\}\/(advance|dispatch)$/;

export function useDispatchPath(): { template: string | null; loading: boolean } {
  const q = useQuery({
    queryKey: [isReplay() ? "replay" : "live", "openapi"],
    queryFn: ({ signal }) => apiGet<{ paths?: Record<string, Record<string, unknown>> }>("/api/openapi.json", signal),
    staleTime: Infinity,
    retry: false,
  });
  const paths = q.data?.paths ?? {};
  const template = Object.keys(paths).find((p) => DISPATCH_RE.test(p) && "post" in (paths[p] ?? {})) ?? null;
  return { template, loading: q.isLoading };
}

export function dispatchUrl(template: string, jobId: string): string {
  return template.replace(/\{[^}]+\}/, encodeURIComponent(jobId));
}

/** Does the job detail say an approval is recorded but not yet dispatched? (Open model: read defensively.) */
export function awaitingDispatch(d: JobDetail | undefined): boolean {
  if (!d) return false;
  const x = d as Record<string, unknown>;
  return (
    x.dispatch === "pending" ||
    x.awaiting_dispatch === true ||
    (Array.isArray(x.awaiting_dispatch) && x.awaiting_dispatch.length > 0) ||
    d.status === "approved"
  );
}
