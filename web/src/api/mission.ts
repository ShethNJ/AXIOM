import { apiGet, apiPost, humanSession } from "./client";
import { isReplay } from "./config";
import type { Document, ModelUsage, SourceRef, Verdict } from "./types";

type Data = Record<string, unknown>;
export const phases = ["observe", "interpret", "plan", "select", "verify", "request_approval", "execute", "monitor", "replan"] as const;
export type Phase = (typeof phases)[number];
export type Actor = "llm" | "deterministic" | "human" | "environment";
export type MissionMode = "live" | "cache" | "replay" | "deterministic";
export type MissionStatus = "interpreting" | "needs_clarification" | "planning" | "waiting_approval" | "executing" | "waiting_event" | "waiting_evidence" | "monitoring" | "done" | "needs_human" | "failed" | "infeasible" | "cancelled";
export const stages = ["schema", "semantic", "constraints", "evidence", "permissions"] as const;
export interface GoalContract {
  schema_version: string;
  id: string;
  version: number;
  objective_text: string;
  summary: string;
  goals: { id: string; description: string; objective: string; required_capabilities: string[]; depends_on: string[]; term_ids: string[] }[];
  terms: { id: string; kind: string; subject: string; params: Data; text: string; source: string; source_refs: SourceRef[]; confidence: number; consequential: boolean }[];
  completion: { id: string; description: string; check: string; params: Data }[];
  authority: { autonomous: string[]; needs_approval: string[]; spend_limit_usd: number; model_budget_usd: number };
  ambiguities: { id: string; question: string; options: string[]; affects: string[]; consequential: boolean; resolution: string | null; resolved_by: string }[];
  interpreter: string;
  usage: ModelUsage[];
  status: "draft" | "validated" | "needs_clarification" | "rejected";
  validation: { stage: (typeof stages)[number]; severity: "error" | "warning" | "info"; term_id: string; message: string }[];
}
export interface Estimate {
  value: number | null;
  lo: number | null;
  hi: number | null;
  unit: string;
  source: "measured" | "prior" | "conservative" | "unknown";
  n: number;
  note: string;
}
export type ActionKind = "compute" | "invoke_llm" | "invoke_specialist" | "investigate" | "verify" | "reserve" | "clarify" | "request_authorization" | "execute" | "wait" | "escalate" | "replan" | "complete";
export interface Candidate {
  id: string;
  kind: ActionKind;
  target: string;
  params: Data;
  direct_cost_usd: Estimate;
  latency_days: Estimate;
  expected_loss_usd: Estimate | null;
  value_of_information_usd: Estimate | null;
  value_of_computation_usd: Estimate | null;
  admissible: boolean;
  inadmissible_reasons: string[];
  requires_approval: boolean;
}
export interface DecisionRecord {
  id: string;
  mission_id: string;
  world_version: number;
  contract_hash: string;
  day: number;
  candidates: Candidate[];
  chosen: string;
  method: "exact_expectimax" | "bounded_lookahead" | "myopic_voi" | "rule_override" | "deterministic_route";
  horizon: number;
  rationale: string;
  assumptions: string[];
  usage: ModelUsage[];
}
export interface Approval {
  id: string;
  decision_id: string;
  plan_hash: string;
  evidence_hash: string;
  approved_by: string;
  day: number;
  expires_day: number | null;
  status: "requested" | "granted" | "invalidated" | "expired" | "used";
}
export interface ActionCertificate extends Data {
  action_id: string;
  mission_id: string;
  action_kind: string;
  evidence: SourceRef[];
  constraints_checked: Verdict[];
  assumptions: string[];
  plan_version: number;
  world_version: number;
  issued_day: number;
  expires_day: number | null;
  hash: string;
}
export interface TraceStep {
  seq: number;
  day: number;
  phase: Phase;
  actor: Actor;
  summary: string;
  detail: Data;
  decision_id: string;
  usage: ModelUsage[];
  latency_ms: number;
}
export interface MissionView {
  mission_id: string;
  status: MissionStatus;
  mode: MissionMode;
  day: number;
  contract: GoalContract;
  world_version: number;
  trace: TraceStep[];
  pending_approvals: Approval[];
  next_actions: Candidate[];
  last_decision: DecisionRecord | null;
  certificates: ActionCertificate[];
  spend: Partial<Record<"model_usd" | "model_budget_usd" | "modeled_project_usd", number>> & { project_spend_label?: string; execution?: string };
  reason: string;
  /** Canonical lifecycle state (running, awaiting_approval, completed, infeasible, ...). */
  state?: string;
  goals?: { goal_id: string; objective: string; description: string; state: string; reason: string; evidence: string[] }[];
  contract_enforcement?: Data;
  infeasibility?: Data;
}
/** One recorded trace step as an execution event (GET /events, SSE /events/stream). */
export interface MissionEventRecord {
  seq: number;
  ts?: string;
  mission_id: string;
  day: number;
  phase: Phase;
  actor: Actor;
  summary: string;
  decision_id: string;
  latency_ms: number;
  goal?: string | null;
  capabilities?: { id: string; capability: string; specialist: string; status: string; latency_ms: number }[];
  mission_status?: MissionStatus | null;
  mission_state?: string;
  model_calls: number;
}
/** GET /api/v6/runtime: which model would serve a mission now (never key values). */
export interface RuntimeStatus {
  runtime_model: string;
  requested_effort: string;
  selected_provider: string | null;
  route: string | null;
  live_possible: boolean;
  mode: "live" | "replay" | "deterministic";
  reason: string;
  default_mission_budget_usd: number;
  global_budget_usd: number;
}
export const nodeKinds = ["document", "claim", "belief", "constraint", "decision", "approval", "action"] as const;
type NodeData = {
  document: Document;
  claim: { doc_id: string; span: SourceRef; subject: string; attribute: string; value: unknown; authority: string; trust: string; superseded_by: string | null; readings: Data[] } & Data;
  belief: { support: unknown[]; probs: number[]; supported_by: string[]; conflicts: string[]; method: string } & Data;
  constraint: { kind: string; params: Data; derived_from: string[]; hard: boolean };
  decision: { status: string; depends_on: string[]; invalidated_by: string; plan_version: number } & Data;
  approval: Approval;
  action: { decision_id: string; kind: string; status: string; idempotency_key: string };
};
export type WorldNode = { [K in keyof NodeData]: { id: string; kind: K; label: string; data: NodeData[K] } }[keyof NodeData];
export interface WorldGraph {
  version: number;
  nodes: WorldNode[];
  edges: { from: string; to: string; kind: string }[];
}
export type MissionEvent =
  | { kind: "supplier_delay"; payload: { activity: string; days: number } }
  | { kind: "document_ingested"; payload: { document: Document } }
  | { kind: "option_expired"; payload: { lever_id: string } }
  | { kind: "tool_failed"; payload: { tool: string; error: string; times: number } }
  | { kind: "restart"; payload: Record<string, never> }
  | { kind: "day_advanced"; payload: { days: number } }
  | { kind: "question_answered"; payload: { question_id: string; answer: number } };

// The facade returns a dict for sweeps. Keep the wire adapter here until E publishes its response schema.
export interface SweepCell {
  x: number;
  y: number;
  choice: string;
  candidates?: Candidate[];
  regret_usd?: number | null;
  rationale?: string;
  value_usd?: number;
  act_usd?: number;
  voc_usd?: number;
  cost_usd?: number;
}
export interface Sweep {
  kind: "project" | "voc";
  param_x: SweepParam;
  param_y: SweepParam;
  xs: number[];
  ys: number[];
  label: string;
  method: string;
  cells: SweepCell[];
}
export type SweepParam = "day" | "delay_cost_usd_per_day" | "p_misinterpretation" | "consequence_usd" | "model_cost_usd";
const root = "/api/v6/missions";
const missionPath = (id: string) => root + "/" + encodeURIComponent(id);

async function livePost<T>(path: string, body: unknown): Promise<T> {
  if (isReplay()) throw new Error("This operation requires a running mission backend.");
  await humanSession.ensureDemo(); // public demo server: each visitor works in its own isolated session
  return apiPost<T>(path, body);
}

export const missions = {
  path: root,
  list: (s?: AbortSignal) => apiGet<MissionView[]>(root, s),
  view: (id: string, s?: AbortSignal) => apiGet<MissionView>(missionPath(id), s),
  create: (objective: string) => livePost<MissionView>(root, { objective, project_path: "", model_budget_usd: 0 }),
  /** Uses the server's configured runtime model and per-mission budget (keys and budgets stay server-side). */
  createWithServerModel: (objective: string) => livePost<MissionView>(root, { objective, project_path: "" }),
  runtime: (s?: AbortSignal) => apiGet<RuntimeStatus>("/api/v6/runtime", s),
  events: (id: string, after = 0, s?: AbortSignal) =>
    apiGet<{ mission_id: string; events: MissionEventRecord[] }>(missionPath(id) + "/events?after=" + after, s),
  streamUrl: (id: string, after = 0) => missionPath(id) + "/events/stream?after=" + after,
  cancel: (id: string, reason = "") => livePost<MissionView>(missionPath(id) + "/cancel", { reason }),
  step: (id: string) => livePost<MissionView>(missionPath(id) + "/step", {}),
  run: (id: string) => livePost<MissionView>(missionPath(id) + "/run", {}),
  event: (id: string, event: MissionEvent) => livePost<MissionView>(missionPath(id) + "/events", event),
  clarify: (id: string, ambiguity_id: string, answer: string) =>
    livePost<MissionView>(missionPath(id) + "/clarify", { ambiguity_id, answer }),
  approve: (id: string, approval: Approval, prefix: string) => {
    if (prefix.length !== 8 || prefix !== approval.plan_hash.slice(0, 8)) {
      throw new Error("Type the first eight characters of the current plan hash.");
    }
    return livePost<MissionView>(missionPath(id) + "/approvals/" + encodeURIComponent(approval.id), { plan_hash_prefix: prefix });
  },
  world: (id: string, s?: AbortSignal) => apiGet<WorldGraph>(missionPath(id) + "/world", s),
  decision: (id: string, s?: AbortSignal) => apiGet<DecisionRecord | null>(missionPath(id) + "/decision", s),
  verify: (id: string, certificate: ActionCertificate) =>
    apiPost<Verdict>("/api/v6/verify_certificate", { mission_id: id, certificate }),
  async sweep(x: SweepParam, y: SweepParam, fixed: Partial<Record<SweepParam, number>>, signal?: AbortSignal) {
    const params = new URLSearchParams({ param_x: x, param_y: y, fixed: JSON.stringify(fixed), n: "9" });
    const result = await apiGet<Sweep>("/api/v6/decision/sweep?" + params.toString(), signal);
    if (!Array.isArray(result?.cells) || result.cells.some((cell) =>
      !Number.isFinite(cell?.x) || !Number.isFinite(cell?.y) || typeof cell?.choice !== "string")) {
      throw new Error("The decision sweep response does not match the frontend contract.");
    }
    return result;
  },
};
