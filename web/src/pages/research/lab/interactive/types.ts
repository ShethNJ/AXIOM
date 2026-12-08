/**
 * Types of the replay JSON written by bench/research_lab/interactive (python -m bench.research_lab.interactive).
 * Every number in these files is an engine output (cpath.engine.chance / voi, cpath.analyzers.*); the components
 * only format and position them.
 */

export interface Evidence {
  fact_id: string | null;
  doc_id: string;
  start: number;
  end: number;
  quote: string;
}

export interface Provenance {
  figure_id: string;
  git_commit: string;
  engine_source_dirty: boolean | null;
  generated_at: string;
  exporter: string;
  engine_functions: string[];
  parameters: Record<string, unknown>;
  seeds: Record<string, unknown>;
  project: { path: string; sha256: string };
  runtime_s: number | null;
  notes: string[];
}

export interface ProjectInfo {
  project_id: string;
  name: string;
  day0_date: string;
  today: number;
  milestone_id: string;
  milestone_name: string;
  required_day: number;
  milestone_activity?: string;
  synthetic: boolean;
}

interface Envelope<S extends string, F extends string> {
  schema: S;
  figure_id: F;
  title: string;
  provenance: Provenance;
  project: ProjectInfo;
}

// ------------------------------------------------------------------ I1 frontier

export interface SampleStats {
  p_on_time: number;
  p_on_time_ci95?: [number, number] | null;
  p_on_time_lcb?: number | null;
  successes?: number | null;
  n?: number;
  expected_days_late?: number;
  expected_loss_usd?: number | null;
  expected_total_loss_usd?: number | null;
  p50_day?: number;
  p90_day?: number;
  stream?: number;
  seed?: number;
}

export interface SubsetRow {
  key: string;
  lever_ids: string[];
  n_levers: number;
  cost_usd: number;
  new_earliest_day: number;
  search: SampleStats;
  report: SampleStats;
  exact?: SampleStats;
  on_frontier: boolean;
  dominated: boolean;
}

export interface Claim {
  rank: number;
  key: string;
  lever_ids: string[];
  cost_usd: number;
  p_on_time_search: number;
  p_on_time_exact?: number | null;
  new_earliest_day: number;
  verdict: string;
  passed: boolean;
  validation: { n: number; successes: number; p_hat: number; lcb: number; z: number; alpha: number; k: number; stream: number; seed: number };
}

export interface TargetRow {
  target: number;
  status: string;
  needs_human: boolean;
  reason: string | null;
  notes: string[];
  k_claims?: number | null;
  z?: number | null;
  accepted_key: string | null;
  candidates_meeting_point_estimate?: number | null;
  claims: Claim[];
  best_achievable: {
    key: string;
    lever_ids: string[] | null;
    cost_usd: number | null;
    p_on_time_search: number | null;
    validation: { n: number; successes: number; p_hat: number; lcb: number; stream: number } | null;
  };
}

export interface ExpectedLossRow {
  usd_per_day: number;
  is_contract_fact: boolean;
  needs_human: boolean;
  reason?: string | null;
  key?: string;
  lever_ids?: string[];
  cost_usd?: number;
  new_earliest_day?: number;
  expected_loss_usd_search?: number;
  validation?: {
    n: number;
    stream: number;
    p_on_time: number;
    expected_days_late: number;
    expected_delay_loss_usd: number;
    expected_delay_loss_ci95: [number, number] | null;
    expected_loss_usd: number;
  };
}

export interface LeverInfo {
  id: string;
  name: string;
  kind?: string;
  target?: string;
  effect_days?: number;
  price_today_usd?: number;
  valid_until_day: number | null;
  available_today?: boolean;
  evidence: Evidence[];
}

export interface FrontierData extends Envelope<"axiom.research.interactive.frontier/v1", "I1"> {
  target_fact: (Evidence & { minimum: number }) | null;
  delay_cost_fact: (Evidence & { usd_per_day: number }) | null;
  levers: LeverInfo[];
  deterministic_plan: { key: string; lever_ids: string[]; source: string } | null;
  levers_expired: string[];
  scenario_count: number;
  frontier: { key: string; lever_ids: string[]; cost_usd: number; p_on_time: number; n?: number }[];
  subsets: SubsetRow[];
  targets: TargetRow[];
  expected_loss: ExpectedLossRow[];
}

// ------------------------------------------------------------------ I2 decision map

export interface DecisionOption {
  option: string;
  detail: string | null;
  value: number | null;
  chosen: boolean;
}

export interface QuestionValue {
  question_id: string;
  net_value: number | null;
  gross_value: number | null;
  value_if_free_and_instant: number | null;
  Q_ask: number | null;
  ask_alone: number | null;
  answer_day: number;
  cost_usd: number;
  reserve: string[];
  commit_now: string[];
  dont_chase?: string | null;
}

export interface DecisionCell {
  class: string;
  choice: string;
  option: string | null;
  rule: string | null;
  question_id: string | null;
  reserve: string[];
  lever_ids_now: string[];
  scheduled_purchases: { lever_id: string; day: number; price_usd: number }[];
  executes_day: number | null;
  value: number | null;
  saving_vs_act: number | null;
  act: { value: number | null; lever_ids: string[] };
  nothing: number | null;
  options: DecisionOption[];
  questions: QuestionValue[];
  two_step: { value: number | null; net_value: number | null; first_action: Record<string, unknown> } | null;
  belief: string;
  needs_human_reason: string | null;
}

export interface Axis {
  param: string;
  label: string;
  unit: "prob" | "usd" | "day" | "days";
  values: number[];
  base_value: number | null;
}

export interface Sweep {
  id: string;
  title: string;
  x: Axis;
  y: Axis;
  facet: Axis;
  fixed: Record<string, unknown>;
  cells: (DecisionCell & { f: number; xi: number; yi: number })[];
}

export interface DecisionData extends Envelope<"axiom.research.interactive.decision/v1", "I2"> {
  delay_cost_fact: (Evidence & { usd_per_day: number }) | null;
  classes: string[];
  baseline: DecisionCell & { params: Record<string, number> };
  questions: { id: string; latent: string; cost_usd: number; delay_days: number; owner_role: string; latent_outcomes: number[] | null; latent_probs: number[] | null; evidence: Evidence[] }[];
  levers: LeverInfo[];
  sweeps: Sweep[];
}

// ------------------------------------------------------------------ I3 timeline

export interface TimelineRow {
  activity_id: string;
  name: string;
  es: number;
  ef: number;
  ls: number;
  lf: number;
  total_float: number;
  package: string;
  nominal_days: number;
  outcomes: number[] | null;
  probs: number[] | null;
  evidence: Evidence[];
}

export type MarkerKind = "binding" | "zero_impact" | "recovery" | "information";

export interface Marker {
  id: string;
  kind: MarkerKind;
  subkind: string;
  activity_id: string;
  day: number | null;
  label: string;
  detail?: string | null;
  plan?: string;
  lever_id?: string;
  question_id?: string;
  cost_usd?: number | null;
  net_value?: number | null;
  days_gained_alone?: number | null;
  leave_one_out_days?: number | null;
  plan_finish_day?: number;
  certificate?: { kind: string | null; claim: string | null } | null;
  weight?: number;
  evidence: Evidence[];
  source: string;
}

export interface Plan {
  id: string;
  label: string;
  lever_ids: string[];
  cost_usd: number;
  new_earliest_day: number | null;
  p_on_time?: number | null;
  p_on_time_lcb?: number | null;
  validation_n?: number | null;
  claim?: string | null;
  source: string;
  schedule: Record<string, { es: number; ef: number; total_float: number }>;
  milestone_earliest_day: number;
}

export interface TimelineData extends Envelope<"axiom.research.interactive.timeline/v1", "I3"> {
  milestone: {
    earliest_day: number;
    slip_days: number;
    feasible: boolean;
    certificate: { kind: string | null; claim: string | null; total: number | null };
    relaxation: { delta: number | null; claim: string | null };
    required_evidence: Evidence[];
  };
  chain_activities: string[];
  rows: TimelineRow[];
  effects: {
    lever_id: string;
    name: string;
    target: string;
    cost_usd: number;
    days_gained: number;
    zero_alone: boolean;
    zero_impact_all_subsets: boolean | null;
    complementary_with: string[];
    substitutes_with: string[];
    reason: string;
    evidence: Evidence[];
  }[];
  plans: Plan[];
  information: { decision: Record<string, unknown>; comparison: DecisionOption[] | null; approval_latency_days: number | null };
  markers: Marker[];
  documents: Record<string, { doc_id: string; kind: string; sender: string; sent_day: number; subject: string }>;
}

export type InteractiveName = "frontier" | "decision" | "timeline";
export interface InteractiveDataMap {
  frontier: FrontierData;
  decision: DecisionData;
  timeline: TimelineData;
}
