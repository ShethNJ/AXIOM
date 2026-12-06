/**
 * Page-local client for the job endpoints of API contract v1 (cpath/api.py, wG ae9a3fc). The shared client
 * (@/api/client) has typed helpers for a few of these only; the response models below mirror cpath/api.py
 * (CompileOut, JobOut, JobSummary, JobDetail, EventsOut, ActionsOut, OutboxOut, RestartOut, EventOut,
 * SessionOut, ApproveOut). Open models keep an index signature: fields we do not know yet are rendered raw.
 */
import { useQuery } from "@tanstack/react-query";
import { apiGet, apiPost } from "@/api/client";
import { isReplay } from "@/api/config";
import type { Envelope, Verdict } from "@/api/types";

export interface Primitive {
  type: string;
  [field: string]: unknown;
}

export interface JobProgram {
  job_id: string;
  raw_text: string;
  objective: string;
  constraints: Primitive[];
  confidence: number;
  compiler: string;
  sub_jobs: JobProgram[];
}

export interface CompileOut {
  ok: boolean;
  needs_human: boolean;
  program?: JobProgram | null;
  reason?: string | null;
  question?: string | null;
}

export interface JobOut {
  job_id: string | null;
  envelope: Envelope;
}

export interface JobSummary {
  job_id: string;
  text: string | null;
  objective: string | null;
  status: string;
  updated_at: string | null;
}

export interface ActionRow {
  n: number;
  step: number;
  kind: string;
  detail: Record<string, unknown>;
  [extra: string]: unknown;
}

export interface PlanDiff {
  from_hash: string | null;
  to_hash: string | null;
  added: string[];
  removed: string[];
  changed: { action_id: string; fields: string[]; body_diff: string[] }[];
}

export interface PendingApproval {
  plan_hash: string;
  plan_diff?: PlanDiff | null;
  actions: {
    action_id: string;
    to?: string;
    subject?: string;
    body?: string;
    [k: string]: unknown;
  }[];
  already_committed?: string[];
  how_to_approve?: string;
  [extra: string]: unknown;
}

export interface ApprovalRecord {
  action_id: string | null;
  plan_hash: string | null;
  approved_by?: string | null;
  day?: number | null;
  reason?: string | null;
  channel?: string | null;
}

export interface JobDetail {
  job_id: string;
  text: string;
  objective: string;
  status: string;
  step: number;
  plan_hash?: string | null;
  program: JobProgram;
  steps: ActionRow[];
  specialist_calls: Record<string, unknown>[];
  pending_approval?: PendingApproval | null;
  invalidated_approvals: ApprovalRecord[];
  rejected_approvals: ApprovalRecord[];
  updated_at?: string | null;
  created_at?: string | null;
  needs_human?: boolean | null;
  reason?: string | null;
  checks?: Verdict[];
  envelope?: Envelope | null;
  [extra: string]: unknown;
}

export interface EventRow {
  seq: number;
  day: number;
  kind: string;
  payload: Record<string, unknown>;
  source: "input" | "runtime";
  duplicate_of?: number | null;
}

export interface EventsOut {
  job_id: string;
  events: EventRow[];
}

export interface ActionsOut {
  job_store: string;
  job_id: string;
  actions: ActionRow[];
}

export interface OutboxRow {
  action_id: string | null;
  key: string | null;
  to: string | null;
  subject: string | null;
  state: string | null;
  plan_hash: string | null;
  attempts: number | null;
  result: string | null;
  reason: string | null;
}

export interface OutboxOut {
  job_store: string;
  job_id: string;
  rows: OutboxRow[];
  mailbox: Record<string, unknown>[];
  note: string;
}

export interface RestartOut {
  job_id: string;
  mode: string;
  crash_step: number;
  killed: boolean;
  resumed_at_step: number | null;
  final_status: string | null;
  mailbox_messages: number;
  duplicate_messages: number;
  faithful: boolean;
  identical?: boolean;
  differences?: unknown[];
  note?: string;
  [extra: string]: unknown;
}

export interface EventOut {
  job_id: string;
  plan_hash_before: string | null;
  plan_hash_after: string | null;
  replanned: boolean;
  invalidated_approvals: ApprovalRecord[];
  envelope: Envelope;
}

export interface SessionOut {
  authenticated: boolean;
  expires_at?: number | null;
}

export interface ApproveOut {
  approved: boolean;
  job_store: string;
  plan_hash: string;
  action_id: string;
  approved_by: string;
  channel: string;
  simulated_human: boolean;
  event_seq?: number;
  /** "pending" when the backend records the approval but sends only on a separate advance/dispatch step. */
  dispatch?: string;
  [extra: string]: unknown;
}

export interface EvidenceSample {
  id: string;
  label: string;
  applies_to_project: boolean;
  description: string;
  document?: Record<string, unknown> | null;
}

export interface SamplesOut {
  samples: EvidenceSample[];
  label: string;
}

const mode = () => (isReplay() ? "replay" : "live");
const enc = encodeURIComponent;

export const jobKeys = {
  all: () => [mode(), "jobs"] as const,
  detail: (id: string) => [mode(), "jobs", id] as const,
  events: (id: string) => [mode(), "jobs", id, "events"] as const,
  actions: (id: string) => [mode(), "jobs", id, "actions"] as const,
  outbox: (id: string) => [mode(), "jobs", id, "outbox"] as const,
  session: () => [mode(), "session"] as const,
  samples: () => [mode(), "evidence-samples"] as const,
};

export const jobsApi = {
  compile: (text: string) => apiPost<CompileOut>("/api/compile", { text }),
  run: (text: string) => apiPost<JobOut>("/api/jobs", { text }),
  list: (s?: AbortSignal) => apiGet<JobSummary[]>("/api/jobs", s),
  detail: (id: string, s?: AbortSignal) =>
    apiGet<JobDetail>(`/api/jobs/${enc(id)}`, s),
  events: (id: string, s?: AbortSignal) =>
    apiGet<EventsOut>(`/api/jobs/${enc(id)}/events`, s),
  actions: (id: string, s?: AbortSignal) =>
    apiGet<ActionsOut>(`/api/jobs/${enc(id)}/actions`, s),
  outbox: (id: string, s?: AbortSignal) =>
    apiGet<OutboxOut>(`/api/jobs/${enc(id)}/outbox`, s),
  restart: (
    id: string,
    body: { crash_step?: number; mode?: "after" | "before" },
  ) => apiPost<RestartOut>(`/api/jobs/${enc(id)}/restart`, body),
  inject: (
    id: string,
    body: { kind: string; day?: number; payload: Record<string, unknown> },
  ) => apiPost<EventOut>(`/api/jobs/${enc(id)}/events`, body),
  session: (s?: AbortSignal) => apiGet<SessionOut>("/api/session", s),
  samples: (s?: AbortSignal) => apiGet<SamplesOut>("/api/evidence/samples", s),
};

export const useJobs = () =>
  useQuery({
    queryKey: jobKeys.all(),
    queryFn: ({ signal }) => jobsApi.list(signal),
    staleTime: 5_000,
  });
export const useJob = (id: string | null) =>
  useQuery({
    queryKey: jobKeys.detail(id ?? ""),
    queryFn: ({ signal }) => jobsApi.detail(id!, signal),
    enabled: !!id,
    staleTime: 5_000,
  });
export const useJobEvents = (id: string | null) =>
  useQuery({
    queryKey: jobKeys.events(id ?? ""),
    queryFn: ({ signal }) => jobsApi.events(id!, signal),
    enabled: !!id,
    staleTime: 5_000,
  });
export const useJobActions = (id: string | null) =>
  useQuery({
    queryKey: jobKeys.actions(id ?? ""),
    queryFn: ({ signal }) => jobsApi.actions(id!, signal),
    enabled: !!id,
    staleTime: 5_000,
  });
export const useJobOutbox = (id: string | null) =>
  useQuery({
    queryKey: jobKeys.outbox(id ?? ""),
    queryFn: ({ signal }) => jobsApi.outbox(id!, signal),
    enabled: !!id,
    staleTime: 5_000,
  });
export const useSession = (enabled = true) =>
  useQuery({
    queryKey: jobKeys.session(),
    queryFn: ({ signal }) => jobsApi.session(signal),
    enabled,
    staleTime: 0,
    retry: false,
  });
export const useEvidenceSamples = () =>
  useQuery({
    queryKey: jobKeys.samples(),
    queryFn: ({ signal }) => jobsApi.samples(signal),
  });

/** The checks that verify each primitive of the program: cpath.dispatch.check_all names a verdict after the
 * primitive type (or "primitive:<type>" when no checker is registered). Everything else is an engine check. */
export function verdictsByPrimitive(
  program: JobProgram | null | undefined,
  checks: Verdict[] | null | undefined,
) {
  const all = checks ?? [];
  const types = new Set((program?.constraints ?? []).map((c) => c.type));
  const matches = (v: Verdict, t: string) =>
    v.check === t || v.check === `primitive:${t}`;
  const perPrimitive = (program?.constraints ?? []).map((c) => ({
    primitive: c,
    verdicts: all.filter((v) => matches(v, c.type)),
  }));
  const engine = all.filter((v) => ![...types].some((t) => matches(v, t)));
  return { perPrimitive, engine };
}

const PRIORITY: Record<string, number> = {
  waiting_approval: 0,
  needs_human: 1,
};

/** The job to open when none is chosen: one waiting for a person first, then the chase job (the one with an approval
 * story), then the most recently updated. Never invents a job: undefined when the list is empty. */
export function mostRelevantJob(
  jobs: JobSummary[] | undefined,
): string | undefined {
  if (!jobs?.length) return undefined;
  const rank = (j: JobSummary) =>
    PRIORITY[j.status] ?? (j.objective === "chase" ? 2 : 3);
  return [...jobs].sort(
    (a, b) =>
      rank(a) - rank(b) ||
      String(b.updated_at ?? "").localeCompare(String(a.updated_at ?? "")),
  )[0].job_id;
}
