import type { Card, Document, ProjectState, RecomputeRequest } from "@/api/types";
import { focusMilestone } from "@/lib/derive";
import type { Baseline, JudgeState } from "./Controls";

export function baselineOf(card: Card): Baseline | null {
  const m = focusMilestone(card.diagnose?.result);
  if (!m) return null;
  const risk = card.risk?.result;
  const min = risk?.chance?.minimum ?? risk?.minimum;
  return {
    milestone: m.milestone_id,
    requiredDay: m.required_day,
    targetPct: min !== undefined ? Math.round(min * 100) : undefined,
    delayPerDay: risk?.delay_loss?.usd_per_day ?? risk?.delay_cost_usd_per_day ?? undefined,
  };
}

/** Only fields that differ from the baseline are sent, so identical scenarios have identical bodies. */
export function buildBody(s: JudgeState, b: Baseline, project?: ProjectState): RecomputeRequest {
  const body: RecomputeRequest = {};
  if (s.deadline !== undefined && s.deadline !== b.requiredDay) body.deadline_day = s.deadline;
  if (s.targetPct !== undefined && s.targetPct !== b.targetPct) body.target = s.targetPct / 100;
  if (s.leversOff.length) body.levers_off = [...s.leversOff].sort();
  const prices: Record<string, number> = {};
  for (const [id, v] of Object.entries(s.prices)) {
    const base = project?.levers.find((l) => l.id === id)?.cost_usd;
    if (Number.isFinite(v) && v !== base && !s.leversOff.includes(id)) prices[id] = v;
  }
  if (Object.keys(prices).length) body.lever_prices = prices;
  if (s.delayPerDay !== undefined && s.delayPerDay !== b.delayPerDay) body.delay_cost = { usd_per_day: s.delayPerDay };
  if (s.docs.length) body.documents = s.docs;
  return body;
}

export function stateFromBody(body: RecomputeRequest, b: Baseline): JudgeState {
  return {
    deadline: body.deadline_day ?? b.requiredDay,
    targetPct: body.target !== undefined ? Math.round(body.target * 100) : b.targetPct,
    leversOff: body.levers_off ?? [],
    prices: body.lever_prices ?? {},
    delayPerDay: body.delay_cost?.usd_per_day ?? b.delayPerDay,
    docs: (body.documents as Document[] | undefined) ?? [],
  };
}

