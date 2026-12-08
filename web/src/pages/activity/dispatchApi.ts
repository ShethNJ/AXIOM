import { apiPost } from "@/api/client";
import type { Envelope } from "@/api/types";
import type { ApprovalRecord, JobDetail } from "@/pages/workspace/jobsApi";

/** POST /api/jobs/{id}/advance response (cpath/api.py AdvanceOut, wG d189eb2). */
export interface AdvanceOut {
  job_id: string;
  status: string;
  step: number;
  plan_hash_before?: string | null;
  plan_hash_after?: string | null;
  approvals_consumed: (ApprovalRecord & { status?: string })[];
  dispatched: number;
  mailbox_messages: number;
  duplicate_messages: number;
  invalidated_approvals: ApprovalRecord[];
  awaiting_approval: boolean;
  expected_plan_hash_prefix?: string | null;
  plan_matches_expected?: boolean | null;
  envelope?: Envelope;
  [extra: string]: unknown;
}

/** The dispatch step: sends approved actions after re-validating the plan hash (human session + X-CSRF). */
export const advance = (jobId: string, planHashPrefix?: string) =>
  apiPost<AdvanceOut>(
    `/api/jobs/${encodeURIComponent(jobId)}/advance`,
    planHashPrefix ? { plan_hash_prefix: planHashPrefix } : {},
  );

/** Approvals recorded but not yet dispatched, from GET /api/jobs/{id}. */
export function awaitingDispatch(d: JobDetail | undefined): ApprovalRecord[] {
  if (!d) return [];
  const list = (d as { approved_awaiting_dispatch?: unknown })
    .approved_awaiting_dispatch;
  const rows = Array.isArray(list) ? (list as ApprovalRecord[]) : [];
  if (rows.length) return rows;
  return (d as { dispatch?: unknown }).dispatch === "pending"
    ? [{ action_id: "*", plan_hash: d.plan_hash ?? null }]
    : [];
}
