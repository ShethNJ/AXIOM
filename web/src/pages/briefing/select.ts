import type { JobDetail, LeverEffect, RecoverResult } from "@/api/types";

/** The most expensive lever that is outside the recovery plan and certified to gain nothing. */
export function pickZeroImpact(rec: RecoverResult | undefined): LeverEffect | undefined {
  if (!rec) return undefined;
  const inPlan = new Set(rec.best_plan?.lever_ids ?? []);
  return rec.effects
    .filter((e) => e.zero_impact && !inPlan.has(e.lever_id))
    .sort((a, b) => b.cost_usd - a.cost_usd)[0];
}

const OPTION_LABELS: Record<string, string> = {
  "act now": "Buy now",
  "do nothing": "Do nothing",
  ask: "Ask, then decide",
  "reserve+ask": "Reserve, then ask",
  wait: "Wait",
};

/** Plain-language name of an ask-analysis option ("reserve+ask" -> "Reserve, then ask"). */
export function optionLabel(option: string): string {
  return OPTION_LABELS[option] ?? option.charAt(0).toUpperCase() + option.slice(1);
}

/** The job that best shows the approval boundary: one with an invalidated approval, else one with any approval. */
export function trustJob(jobs: JobDetail[]): JobDetail | undefined {
  return (
    jobs.find((j) => (j.invalidated_approvals ?? []).length > 0) ??
    jobs.find((j) => !!j.pending_approval || (j.rejected_approvals ?? []).length > 0)
  );
}
