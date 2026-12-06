/**
 * The figures judge mode compares before / after. Each getter only reads an API field; the change column is
 * after − before of two API values and is labelled as computed in the UI.
 */
import type { Card, ChanceClaim, RecomputeResponse } from "@/api/types";
import type { Unit } from "@/lib/format";
import { focusMilestone } from "@/lib/derive";

type Res = Partial<Card> | RecomputeResponse;

export interface Metric {
  key: string;
  label: string;
  unit: Unit;
  digits?: number;
  better: "lower" | "higher" | "none";
  source: string;
  get: (r: Res) => number | undefined;
  levers?: (r: Res) => string[] | undefined;
  glossary?: "delta_star" | "lcb" | "p_on_time" | "q_values" | "evpi" | "expected_loss";
}

const ms = (r: Res) => focusMilestone(r.diagnose?.result);

export const METRICS: Metric[] = [
  { key: "slip", label: "Days late (Δ*)", unit: "days", better: "lower", source: "diagnose.result.milestones[focus].slip_days", get: (r) => ms(r)?.slip_days, glossary: "delta_star" },
  { key: "required", label: "Required day", unit: "day", better: "none", source: "diagnose.result.milestones[focus].required_day", get: (r) => ms(r)?.required_day },
  { key: "earliest", label: "Earliest finish", unit: "day", better: "lower", source: "diagnose.result.milestones[focus].earliest_day", get: (r) => ms(r)?.earliest_day },
  {
    key: "rec_cost",
    label: "Cheapest certified plan",
    unit: "usd",
    better: "lower",
    source: "recover.result.best_plan.cost_usd",
    get: (r) => r.recover?.result?.best_plan?.cost_usd,
    levers: (r) => r.recover?.result?.best_plan?.lever_ids,
  },
  {
    key: "det_p",
    label: "P(on time) of the deterministic plan",
    unit: "prob",
    better: "higher",
    source: "risk.result.deterministic_plan.p_on_time",
    get: (r) => r.risk?.result?.deterministic_plan?.p_on_time,
    levers: (r) => r.risk?.result?.deterministic_plan?.lever_ids,
    glossary: "p_on_time",
  },
  { key: "target", label: "Reliability target", unit: "prob", digits: 0, better: "none", source: "risk.result.chance.minimum", get: (r) => r.risk?.result?.chance?.minimum ?? r.risk?.result?.minimum },
  {
    key: "rel_cost",
    label: "Cheapest plan accepted at target",
    unit: "usd",
    better: "lower",
    source: "risk.result.chance.accepted.cost_usd",
    get: (r) => r.risk?.result?.chance?.accepted?.cost_usd,
    levers: (r) => r.risk?.result?.chance?.accepted?.lever_ids,
  },
  { key: "rel_lcb", label: "Its validated LCB", unit: "prob", digits: 2, better: "higher", source: "risk.result.chance.accepted.validation.lcb", get: (r) => r.risk?.result?.chance?.accepted?.validation?.lcb, glossary: "lcb" },
  {
    key: "el",
    label: "Minimum expected loss (validated)",
    unit: "usd",
    better: "lower",
    source: "risk.result.expected_loss.validation.expected_loss_usd",
    get: (r) => r.risk?.result?.expected_loss?.validation?.expected_loss_usd,
    levers: (r) => r.risk?.result?.expected_loss?.lever_ids,
    glossary: "expected_loss",
  },
  { key: "delay", label: "Delay cost per day", unit: "usd", better: "none", source: "risk.result.delay_loss.usd_per_day", get: (r) => r.risk?.result?.delay_loss?.usd_per_day ?? r.risk?.result?.delay_cost_usd_per_day ?? undefined },
  { key: "ask_value", label: "Expected loss of the chosen option", unit: "usd", better: "lower", source: "ask.result.decision.value", get: (r) => r.ask?.result?.decision?.value, glossary: "q_values" },
  { key: "ask_saving", label: "Saving vs acting now", unit: "usd", better: "higher", source: "ask.result.decision.saving_vs_act", get: (r) => r.ask?.result?.decision?.saving_vs_act },
  { key: "critical", label: "Facts worth verifying", unit: "count", better: "none", source: "verify.result.counts.critical", get: (r) => r.verify?.result?.counts?.critical ?? r.verify?.result?.critical?.length },
];

export function decisionText(r: Res): string | undefined {
  const d = r.ask?.result?.decision;
  if (!d) return undefined;
  return [d.choice, d.question_id, (d.reserve ?? []).length ? `hold ${(d.reserve ?? []).join(", ")}` : ""].filter(Boolean).join(" · ");
}

export function claims(r: Res): ChanceClaim[] {
  return r.risk?.result?.chance?.claims ?? [];
}

/** A recompute response in the contract-v1 shape has the analyzers as top-level keys. */
export function isV1(r: unknown): r is RecomputeResponse {
  return !!r && typeof r === "object" && ("diagnose" in r || "recover" in r || "risk" in r);
}
