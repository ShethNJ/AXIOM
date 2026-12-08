/**
 * Pure selectors over API responses. They pick, group and look up backend values; they never compute a figure
 * that is then shown as if the backend had produced it (deltas in judge mode are labelled as UI-computed).
 */
import type { Constraint, DiagnoseResult, Envelope, Lever, MilestoneStatus, ProjectState, RiskResult, SourceRef } from "@/api/types";
import type { FrontierHighlight } from "@/components/charts/FrontierChart";

export function nodeActivity(node: string): string | null {
  if (node === "Z") return null;
  const m = node.match(/^(.*)\.(s|f)$/);
  return m ? m[1] : node;
}

/** The first late milestone (the one the decision card focuses on), else the first milestone. */
export function focusMilestone(d: DiagnoseResult | undefined): MilestoneStatus | undefined {
  if (!d || !d.milestones?.length) return undefined;
  return d.milestones.find((m) => !m.feasible) ?? d.milestones[0];
}

/** Activities on the binding chain, in the API's chain order (day 0 first, the milestone last). */
export function chainActivities(chain: Constraint[] | undefined): string[] {
  const out: string[] = [];
  for (const c of chain ?? []) {
    for (const n of [c.to, c.frm]) {
      const a = nodeActivity(n);
      if (a && !out.includes(a)) out.push(a);
    }
  }
  return out;
}

export function sourceKey(s: SourceRef): string {
  return `${s.doc_id}:${s.start}-${s.end}`;
}

export function uniqueSources(sources: SourceRef[]): SourceRef[] {
  const seen = new Set<string>();
  return sources.filter((s) => {
    const k = sourceKey(s);
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
}

/** Every quote supporting an activity: its facts, and binding-chain edges that touch it. */
export function quotesForActivity(activityId: string, project?: ProjectState, chain?: Constraint[]): SourceRef[] {
  const out: SourceRef[] = [];
  const act = project?.activities.find((a) => a.id === activityId);
  for (const fid of act?.fact_ids ?? []) {
    const f = project?.facts.find((x) => x.id === fid);
    if (f) out.push(f.source);
  }
  for (const c of chain ?? []) {
    if (nodeActivity(c.frm) === activityId || nodeActivity(c.to) === activityId) out.push(...(c.sources ?? []));
  }
  return uniqueSources(out);
}

export function leverMap(project?: ProjectState): Map<string, Lever> {
  return new Map((project?.levers ?? []).map((l) => [l.id, l]));
}

export function leverNames(ids: string[] | undefined, project?: ProjectState): string {
  if (!ids || ids.length === 0) return "no levers";
  const m = leverMap(project);
  return ids.map((id) => m.get(id)?.name ?? id).join(" + ");
}

/** Calendar date of project day `day`, from the project's day-0 date (formatting only). */
export function dayToDate(day: number, day0: string | undefined): string | null {
  if (!day0) return null;
  const d = new Date(`${day0}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return null;
  d.setUTCDate(d.getUTCDate() + day);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

export function checksFor(env: Envelope<unknown> | undefined, prefix?: string) {
  const cs = env?.checks ?? [];
  return prefix ? cs.filter((c) => c.check.startsWith(prefix)) : cs;
}

export function allPassed(env: Envelope<unknown> | undefined, prefix?: string): boolean | null {
  const cs = checksFor(env, prefix);
  return cs.length ? cs.every((c) => c.passed) : null;
}

export function sameSet(a: string[] | undefined, b: string[] | undefined): boolean {
  const x = [...(a ?? [])].sort();
  const y = [...(b ?? [])].sort();
  return x.length === y.length && x.every((v, i) => v === y[i]);
}

/** "not accepted" verdicts from the chance engine (prefix match: the engine may append a reason). */
export function isNotAccepted(verdict: string | undefined): boolean {
  return !!verdict && verdict.toLowerCase().startsWith("not accepted");
}

/**
 * Plans to mark on the frontier: the deterministic plan (with its 95% CI) and every accepted / not-accepted
 * claim (validated estimate, whisker down to the one-sided lower bound).
 */
export function frontierHighlights(risk: RiskResult): FrontierHighlight[] {
  const out: FrontierHighlight[] = [];
  const det = risk.deterministic_plan;
  if (det && det.cost_usd !== undefined)
    out.push({
      key: "det",
      label: "On time on paper",
      cost_usd: det.cost_usd,
      p_on_time: det.p_on_time,
      lo: det.p_on_time_ci95?.[0],
      hi: det.p_on_time_ci95?.[1],
      lever_ids: det.lever_ids ?? [],
      kind: "deterministic",
      source: "risk.result.deterministic_plan",
    });
  for (const c of risk.chance?.claims ?? []) {
    const ok = c.verdict === "accepted";
    if (!ok && !isNotAccepted(c.verdict)) continue;
    out.push({
      key: `claim-${c.rank}`,
      label: ok ? "Cheapest reliable plan" : "Not accepted",
      cost_usd: c.cost_usd,
      p_on_time: c.validation.p_hat,
      lo: c.validation.lcb,
      lever_ids: c.lever_ids,
      kind: ok ? "accepted" : "rejected",
      source: `risk.result.chance.claims[rank ${c.rank}]`,
    });
  }
  return out;
}
