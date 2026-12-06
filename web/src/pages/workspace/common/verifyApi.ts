import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/api/client";
import { isReplay } from "@/api/config";

/** POST /api/verify_certificate response (cpath/api.py VerifyOut, wG 523beb8). */
export interface VerifyOut {
  check: string;
  passed: boolean;
  detail?: string | null;
  checked_by?: string | null;
  job_id?: string | null;
  job_aware?: boolean | null;
  project?: string | null;
  state_sha256?: string | null;
  commit?: string | null;
  [extra: string]: unknown;
}

export const VERIFY_PATH = "/api/verify_certificate";

/** Does this backend (or replay recording) serve the verify endpoint? Read from its OpenAPI document. */
export function useVerifyAvailable(): {
  available: boolean | null;
  reason: string | null;
} {
  const q = useQuery({
    queryKey: [isReplay() ? "replay" : "live", "openapi"],
    queryFn: ({ signal }) =>
      apiGet<{ paths?: Record<string, unknown> }>("/api/openapi.json", signal),
    staleTime: Infinity,
    retry: false,
  });
  if (q.isLoading) return { available: null, reason: null };
  if (q.isError || !q.data?.paths) return { available: true, reason: null }; // unknown: try, and show what happens
  return q.data.paths[VERIFY_PATH]
    ? { available: true, reason: null }
    : {
        available: false,
        reason: `This backend's OpenAPI schema has no POST ${VERIFY_PATH}: independent verification is not available here. The checker verdicts recorded with the envelope are shown instead.`,
      };
}
