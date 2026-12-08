/**
 * Types for the CriticalPath local API, contract v1 (orchestration/UI_BRIEF.md) and cpath/schemas.py.
 * Hand-written from the contract table and the Pydantic models until /api/openapi.json carries every v1 route;
 * analyzer `result` payloads are typed from the analyzers' actual output (cpath/analyzers/*.py). Fields an
 * analyzer may omit are optional: the UI renders an explicit empty state for them, never a default number.
 */

// ------------------------------------------------------------------ evidence (schemas.py)
export interface SourceRef {
  doc_id: string;
  start: number;
  end: number;
  quote: string;
}

export type DocumentKind =
  | "email"
  | "submittal_log"
  | "schedule"
  | "po"
  | "note"
  | "contract"
  | "shipping_notice"
  | "quote"
  | "spec_sheet"
  | "inspection_report";

/** A type alias (not an interface) so it is assignable to the backend's open `dict` schema. */
export type Document = {
  doc_id: string;
  kind: DocumentKind;
  sender: string;
  sent_day: number;
  subject?: string;
  text: string;
  version?: number;
  effective_day?: number | null;
  thread_id?: string | null;
  supersedes?: string | null;
  quoted_spans?: [number, number][];
};

export interface Reading {
  value: unknown;
  probability: number;
  note?: string;
}

export interface VerificationRecord {
  level: "code" | "model" | "human" | "stakeholder";
  verdict: "confirmed" | "refuted" | "unclear";
  by?: string;
  day?: number;
  cost_usd?: number;
  note?: string;
}

export interface Fact {
  id: string;
  value: unknown;
  source: SourceRef;
  role: "required" | "committed" | "forecast" | "actual" | "other";
  authority?: string;
  confidence?: number;
  alternatives?: Reading[];
  subject?: string;
  attribute?: string;
  effective_day?: number | null;
  doc_version?: number;
  mandatory_verification?: boolean;
  verification?: VerificationRecord[];
}

// ------------------------------------------------------------------ network
export interface Duration {
  nominal_days: number;
  outcomes?: number[] | null;
  probs?: number[] | null;
  factors?: string[];
}

export interface Activity {
  id: string;
  name: string;
  package?: string;
  duration: Duration;
  release_day?: number | null;
  fact_ids?: string[];
  resources?: Record<string, number>;
  windows?: number[];
}

export interface Precedence {
  before: string;
  after: string;
  lag_days: number;
  max_lag_days?: number | null;
  fact_ids?: string[];
}

export interface Milestone {
  id: string;
  name: string;
  activity: string;
  required_day: number;
  fact_ids?: string[];
}

export interface Lever {
  id: string;
  name: string;
  kind: "shorten" | "advance_release";
  target: string;
  effect_days: number;
  cost_usd: number;
  owner_role?: string;
  valid_until_day?: number | null;
  cost_schedule?: [number, number][] | null;
  reservation?: { cost_usd: number; hold_days: number } | null;
  excludes?: string[];
  fact_ids?: string[];
  prerequisites?: string[];
  effects?: [string, number][];
}

export interface Question {
  id: string;
  latent: string;
  cost_usd: number;
  delay_days: number;
  owner_role: string;
  reliability?: number[][] | null;
}

export interface ProjectState {
  schema_version: number;
  project_id: string;
  name: string;
  day0_date: string;
  today: number;
  documents: Document[];
  facts: Fact[];
  activities: Activity[];
  precedences: Precedence[];
  milestones: Milestone[];
  levers: Lever[];
  submittals?: unknown[];
  questions: Question[];
  quotes?: unknown[];
  belief_version?: number;
}

// ------------------------------------------------------------------ analyzer results (schemas.py)
export interface Constraint {
  kind: "duration" | "precedence" | "release" | "deadline";
  frm: string;
  to: string;
  weight: number;
  description: string;
  sources: SourceRef[];
}

export interface Certificate {
  kind: "infeasible" | "feasible" | "zero_impact" | "min_relaxation" | "optimal_over_candidates";
  claim: string;
  constraints?: Constraint[];
  total?: number | null;
  schedule?: Record<string, number> | null;
  [extra: string]: unknown;
}

export interface ScheduleRow {
  activity_id: string;
  name: string;
  es: number;
  ef: number;
  ls: number;
  lf: number;
  total_float: number;
  unconstrained?: boolean;
}

export interface MilestoneStatus {
  milestone_id: string;
  required_day: number;
  earliest_day: number;
  slip_days: number;
  feasible: boolean;
  binding_chain: Constraint[];
  certificate: Certificate;
  p_on_time?: number | null;
  p_on_time_lcb?: number | null;
}

export interface DiagnoseResult {
  milestones: MilestoneStatus[];
  schedule: ScheduleRow[];
  relaxation?: Record<string, Certificate & { delta?: number }>;
  joint_relaxation?: Certificate & { delta?: number };
  conflicts?: Certificate[];
  unconstrained?: string[];
}

export interface LeverEffect {
  lever_id: string;
  name: string;
  cost_usd: number;
  days_gained: number;
  zero_impact: boolean;
  reason: string;
  certificate?: Certificate | null;
}

export interface RecoveryPlan {
  lever_ids: string[];
  cost_usd: number;
  new_earliest_day: number;
  feasible: boolean;
  certificate: Certificate;
}

export interface RecoverResult {
  milestone_id: string;
  slip_days: number;
  effects: LeverEffect[];
  best_plan?: RecoveryPlan | null;
  infeasible_reason?: string | null;
  status?: string;
  candidates?: string[];
  prices?: Record<string, number>;
  n_subsets?: number;
  n_valid?: number;
  n_feasible?: number;
  optimality_scope?: string;
  optimality?: Certificate & {
    chosen?: string[];
    chosen_cost_usd?: number;
    n_subsets?: number;
    preceding?: { levers: string[]; cost_usd: number; reason: string; detail?: string }[];
  };
  best_reachable?: { lever_ids: string[]; cost_usd: number; finish: Record<string, number>; days_late: number } | null;
  counterfactuals?: Record<
    string,
    { baseline_finish: number; single_gain?: Record<string, number>; leave_one_out?: Record<string, number> }
  >;
  notes?: string[];
}

// risk (cpath/analyzers/risk.py)
export interface RiskEstimate {
  lever_ids?: string[];
  cost_usd?: number;
  new_earliest_day?: number;
  p_on_time: number;
  p_on_time_ci95?: [number, number];
  p_on_time_lcb?: number;
  expected_days_late?: number;
  p50_day?: number;
  p90_day?: number;
  n?: number;
  successes?: number | null;
  method?: string;
  label?: string;
  required_day?: number;
  expected_loss_usd?: number;
  expected_total_loss_usd?: number;
  validation?: ChanceValidation;
}

export interface FrontierPoint {
  lever_ids: string[];
  cost_usd: number;
  p_on_time: number;
  successes?: number;
  expected_days_late?: number;
  label?: string;
  n?: number;
}

export interface ChanceValidation {
  seed?: number;
  stream?: number;
  n: number;
  successes: number;
  p_hat: number;
  lcb: number;
  z: number;
  alpha: number;
  k: number;
  required_day?: number;
  expected_days_late?: number;
}

export interface ChanceClaim {
  rank: number;
  lever_ids: string[];
  cost_usd: number;
  p_on_time_search: number;
  new_earliest_day?: number;
  validation: ChanceValidation;
  passed: boolean;
  verdict: string; // "accepted" | "not accepted" | ...
  p_on_time_exact?: number;
}

export interface ChanceResult {
  label?: string;
  milestone_id: string;
  required_day: number;
  minimum: number;
  policy_note?: string;
  optimality_note?: string;
  search?: { n: number; method?: string; subsets_evaluated?: number; levers_considered?: string[] };
  candidates_meeting_point_estimate?: number;
  best_achievable?: FrontierPoint & { new_earliest_day?: number; scope?: string };
  status: string;
  needs_human?: boolean;
  reason?: string | null;
  notes?: string[];
  k_claims?: number;
  alpha_per_claim?: number;
  z?: number;
  claims: ChanceClaim[];
  accepted?: ChanceClaim | null;
}

export interface DelayLoss {
  usd_per_day: number;
  cap_usd?: number | null;
  steps?: unknown[];
  source?: string;
}

export interface RiskResult {
  label?: string;
  milestone_id: string;
  milestone_name?: string;
  required_day: number;
  minimum?: number;
  target_source?: string;
  policy_note?: string;
  scenario_count?: number;
  nominal?: RiskEstimate;
  nominal_exact?: RiskEstimate;
  deterministic_plan?: RiskEstimate | null;
  best_plan?: RiskEstimate | null;
  frontier?: FrontierPoint[];
  chance?: ChanceResult;
  delay_cost_usd_per_day?: number | null;
  delay_cost_source?: string;
  delay_loss?: DelayLoss | null;
  expected_loss?: {
    status: string;
    lever_ids?: string[];
    cost_usd?: number;
    new_earliest_day?: number;
    validation?: { expected_loss_usd?: number; expected_delay_loss_usd?: number; p_on_time?: number; n?: number };
    reason?: string;
  } | null;
  notes?: string[];
}

// ask (cpath/analyzers/ask.py)
export interface AskQuestionValue {
  question_id: string;
  latent: string;
  owner_role: string;
  cost_usd: number;
  delay_days: number;
  answer_day?: number;
  reliability?: string;
  Q_act: number;
  Q_ask: number;
  nothing?: number;
  net_value: number;
  gross_value?: number;
  value_if_free_and_instant?: number;
  ask_alone?: number;
  commit_now?: string[];
  reserve?: string[];
  reservation_cost_usd?: number;
  then?: { answer: string; p_answer: number; then_buy: string[] }[];
  rank?: number;
}

export interface AskResult {
  milestone_id: string;
  required_day: number;
  today: number;
  delay_cost_usd_per_day?: number | null;
  approval_latency_days?: number;
  belief?: { method: string; scenarios: number; exact: boolean };
  act?: { value: number; lever_ids: string[]; nothing?: number };
  ask: AskQuestionValue[];
  decision?: {
    choice: string;
    lever_ids_now?: string[];
    value: number;
    question_id?: string | null;
    reserve?: string[];
    option?: string;
    rule?: string;
    saving_vs_act?: number;
    executes_day?: number;
  };
  dont_chase?: { question_id: string; reason: string; number?: number; detail: string }[];
  comparison?: { option: string; detail: string; value: number; chosen: boolean }[];
  expiring?: {
    lever_id: string;
    name: string;
    valid_until_day: number;
    days_left: number;
    price_now: number;
    reservation_cost_usd?: number | null;
    hold_days?: number | null;
    reservation_value_usd?: number | null;
    reserve_recommended: boolean;
  }[];
  assumptions?: string[];
  needs_human_reason?: string | null;
  delay_cost_source?: string;
}

// verify (cpath/analyzers/verify.py)
export interface VerifyMethod {
  method: string;
  level: string;
  by?: string;
  cost_usd: number;
  delay_days: number;
  synthetic?: boolean;
  available?: boolean;
  status?: string;
  note?: string;
  evsi_usd?: number;
  delay_cost_usd?: number;
  net_usd?: number;
  net_per_usd?: number | null;
}

export interface VerifyItem {
  fact_id: string;
  kind: string;
  subject?: string;
  source?: SourceRef | null;
  readings: {
    label: string;
    value: unknown;
    probability: number;
    plan_if_true?: string[];
    loss_if_true_usd?: number;
    loss_of_todays_plan_usd?: number;
    regret_usd?: number;
  }[];
  evpi_usd: number;
  can_change_decision?: boolean;
  needs_human?: boolean;
  methods?: VerifyMethod[];
  best_method?: VerifyMethod | null;
  mandatory?: boolean;
  status?: string;
  reason?: string | null;
}

export interface VerifyResult {
  status: string;
  needs_human?: boolean;
  reason?: string | null;
  milestone_id?: string;
  todays_plan?: { lever_ids: string[]; expected_loss_usd: number; note?: string };
  threshold_usd?: number;
  items: VerifyItem[];
  critical?: string[];
  skipped?: string[];
  skipped_ambiguous?: string[];
  single_reading?: { fact_id: string; evpi_usd: number; reason: string }[];
  counts?: Record<string, number>;
  allocation?: {
    method: string;
    budget_usd?: number | null;
    spent_usd: number;
    net_value_usd: number;
    plan?: { fact_id: string; methods: string[]; cost_usd: number; net_usd: number }[];
    note?: string;
  };
  assumptions?: string[];
}

// evidence (cpath/analyzers/evidence.py)
export interface EvidenceClaim {
  id: string;
  value: unknown;
  source: SourceRef;
  role: string;
  authority?: string;
  confidence?: number;
  alternatives?: Reading[];
  subject?: string;
  attribute?: string;
  flags?: string[];
  notes?: string[];
  needs_human_if_decision_relevant?: boolean;
}

export interface EvidenceResult {
  summary: Record<string, number>;
  claims: EvidenceClaim[];
  conflicts: unknown[];
  ambiguous: { claim_id: string; subject: string; attribute: string; quote: string; doc_id: string; readings: Reading[] }[];
  stale?: Record<string, string>;
  needs_human_if_decision_relevant?: string[];
  [extra: string]: unknown;
}

// ------------------------------------------------------------------ envelope
export interface Verdict {
  check: string;
  passed: boolean;
  detail?: string;
}

export interface ModelUsage {
  model: string;
  tokens_in?: number;
  tokens_out?: number;
  cost_usd?: number;
  latency_ms?: number;
  cached?: boolean;
}

export interface Envelope<R = Record<string, unknown>> {
  run_id: string;
  analyzer: string;
  result: R;
  sources: SourceRef[];
  confidence: number;
  needs_human: boolean;
  reason?: string | null;
  checks: Verdict[];
  usage: ModelUsage[];
  assumptions: string[];
  optimality_scope: string;
  specialist_calls: Record<string, unknown>[];
}

// ------------------------------------------------------------------ contract v1 endpoints
export interface Meta {
  mode: "live" | "replay";
  commit: string;
  schema_version: number;
  project_id: string;
  project_name: string;
  today: number;
  day0_date: string;
  recorded_at?: string | null;
  api_version?: string;
  /** true when `python -m cpath.cli serve` issued a one-time login token for this server */
  human_login_available?: boolean;
  /** the one-time token has been used (GET /api/session says whether THIS browser holds the session) */
  login_token_consumed?: boolean;
  /** public demonstration mode: visitors approve simulated actions on synthetic data without the token */
  public_demo?: boolean;
}

/** GET /api/schedule: the diagnose result (Gantt data). The envelope's checks come along when present. */
export type ScheduleResponse = DiagnoseResult & { checks?: Verdict[]; run_id?: string };

export interface Card {
  diagnose: Envelope<DiagnoseResult>;
  recover: Envelope<RecoverResult>;
  risk: Envelope<RiskResult>;
  ask: Envelope<AskResult>;
  verify: Envelope<VerifyResult>;
  evidence: Envelope<EvidenceResult>;
}

export interface RecomputeRequest {
  activity_delays?: Record<string, number>;
  analyzers?: string[];
  deadline_day?: number;
  target?: number;
  levers_off?: string[];
  lever_prices?: Record<string, number>;
  delay_cost?: { usd_per_day: number; cap_usd?: number | null };
  documents?: Document[];
}

/** One changed value between baseline and recomputed output (cpath/api.py DiffEntry). */
export interface DiffEntry {
  path: string;
  before?: unknown;
  after?: unknown;
  status: "added" | "removed" | "changed";
}

export interface AnalyzerDiff {
  n_changed: number;
  changed: DiffEntry[];
  truncated: boolean;
}

export interface RecomputeResponse extends Partial<Card> {
  overrides?: Record<string, unknown>;
  applied?: string[];
  analyzers?: string[];
  /** analyzer name -> what changed against the unchanged project */
  diff?: Record<string, AnalyzerDiff>;
  note?: string;
}

export interface EvidenceSample {
  id: string;
  label: string;
  applies_to_project: boolean;
  description: string;
  document?: Document | null;
}

export interface SamplesResponse {
  samples: EvidenceSample[];
  label: string;
}

export interface PreviewResponse {
  document: Document;
  claims: EvidenceClaim[];
  conflicts: unknown[];
  ambiguous: unknown[];
  changed_analyzers: string[];
  diff: Record<string, AnalyzerDiff>;
  evidence_needs_human?: boolean | null;
  note: string;
}

export interface VerifyCertificateResponse {
  check: string;
  passed: boolean;
  detail: string;
  checked_by: string;
  job_id?: string | null;
  job_aware: boolean;
  project: string;
  state_sha256: string;
  commit: string;
}

export interface PendingApproval {
  plan_hash: string;
  plan_diff?: Record<string, unknown> | null;
  actions: Record<string, unknown>[];
  how_to_approve?: string;
}

export interface JobSummary {
  job_id: string;
  text?: string | null;
  objective?: string | null;
  status: string;
  updated_at?: string | null;
}

export interface JobDetail {
  job_id: string;
  text: string;
  objective: string;
  status: string;
  step: number;
  plan_hash?: string | null;
  program: Record<string, unknown>;
  steps: Record<string, unknown>[];
  specialist_calls: Record<string, unknown>[];
  pending_approval?: PendingApproval | null;
  invalidated_approvals: Record<string, unknown>[];
  rejected_approvals: Record<string, unknown>[];
  updated_at?: string | null;
  [extra: string]: unknown;
}

/** POST /api/jobs/{id}/restart: crash the job's event log copy mid-run and resume it (simulation). */
export interface RestartResponse {
  job_id: string;
  mode?: string;
  crash_step: number;
  killed: boolean;
  resumed_at_step: number;
  final_status: string;
  mailbox_messages: number;
  duplicate_messages: number;
  faithful: boolean;
  identical: boolean;
  note?: string;
  [extra: string]: unknown;
}

export interface ApproveResponse {
  approved: boolean;
  job_store: string;
  plan_hash: string;
  action_id: string;
  approved_by: string;
  channel: string;
  simulated_human: boolean;
  event_seq: number;
  /** "pending": the approval is recorded; nothing is sent until POST /api/jobs/{id}/advance */
  dispatch?: string | null;
  [extra: string]: unknown;
}

export interface AdvanceResponse {
  job_id: string;
  status: string;
  step: number;
  plan_hash_before?: string | null;
  plan_hash_after?: string | null;
  approvals_consumed: Record<string, unknown>[];
  dispatched: number;
  mailbox_messages: number;
  duplicate_messages: number;
  invalidated_approvals: Record<string, unknown>[];
  awaiting_approval: boolean;
  expected_plan_hash_prefix?: string | null;
  plan_matches_expected?: boolean | null;
  envelope: Envelope;
  [extra: string]: unknown;
}

export interface SessionResponse {
  authenticated: boolean;
  csrf?: string | null;
  csrf_token?: string | null;
  expires_at?: number | null;
  cookie?: string;
  /** operator = the one-time server token; demo = a public demo visitor (own simulated missions only) */
  kind?: "operator" | "demo" | null;
  /** anonymous demo visitor id (not a credential) */
  visitor?: string | null;
  /** the server runs the public demonstration mode (POST /api/session/demo) */
  public_demo?: boolean;
}

export interface BenchmarkRecord {
  path: string;
  run_id?: string;
  label?: string;
  data: unknown;
}

export interface ApiErrorBody {
  detail?: unknown;
}
