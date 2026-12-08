/**
 * Presentation helpers shared by the Research Lab charts: formatting and the role of each series or outcome. They
 * format and classify; they never compute or substitute a value.
 */
import { CHART } from "@/components/charts/palette";
import type { Unit } from "@/lib/format";
import { isAxiom, isReference, type DataRow } from "./csv";

/** Up to 6 significant digits, no exponent for ordinary magnitudes: formatting only. */
export function fmt(v: number | undefined): string {
  if (v === undefined) return "";
  if (Number.isInteger(v)) return v.toLocaleString("en-US");
  const a = Math.abs(v);
  if (a !== 0 && (a < 1e-4 || a >= 1e9)) return v.toExponential(3);
  return Number(v.toPrecision(6)).toLocaleString("en-US", { maximumFractionDigits: 6 });
}

export interface UnitInfo {
  unit: Unit;
  /** Axis / value label, always naming modeled or API-equivalent dollars when the unit is money. */
  label: string;
  domain?: [number, number];
}

/** How a metric is formatted and labelled, from the CSV's own `unit` column. */
export function unitInfo(rows: DataRow[]): UnitInfo {
  const r0 = rows[0];
  const u = (r0?.unit ?? "").trim();
  const ul = u.toLowerCase();
  const metric = r0?.metric ?? "value";
  const nums = rows.flatMap((r) => [r.value, r.ci_lo, r.ci_hi]).filter((v): v is number => v !== undefined);
  const all01 = nums.every((v) => v >= 0 && v <= 1);
  if (
    /^(proportion|prob|probability|share|fraction|rate)$/.test(ul) ||
    (/^(|1|ratio)$/.test(ul) && all01 && /accura|coverage|share|rate|proportion|correct|feasib|solved/i.test(metric))
  )
    return { unit: "prob", label: metric, domain: [0, 1] };
  if (/usd|\$|dollar/.test(ul)) {
    const api = /api|equivalent/i.test(`${u} ${metric}`);
    return { unit: "usd", label: `${metric} (${api ? "API-equivalent $, not money spent" : "modeled $"})` };
  }
  if (ul === "%" || /percent/.test(ul)) return { unit: "none", label: `${metric} (%)` };
  return { unit: "none", label: u ? `${metric} (${u})` : metric };
}

/** Axiom = amber accent; reference policy = subtle ink; every comparator = neutral grey (brief §5). */
export const rowColor = (series: string) => (isAxiom(series) ? CHART.accent : isReference(series) ? CHART.inkSubtle : "var(--chart-neutral)");

export type OutcomeCat = "near" | "sub" | "invalid" | "noans" | "na" | "other";
export const OUTCOME_ORDER: OutcomeCat[] = ["near", "sub", "invalid", "noans", "na", "other"];

/** Classification order matters ("infeasible" contains "feasible", "feasible-suboptimal" contains "optimal"). */
export function outcomeKind(label: string): OutcomeCat {
  const t = label.toLowerCase();
  if (/not[\s_-]*attempted|quota|not[\s_-]*run|never[\s_-]*sent|not[\s_-]*sent/.test(t)) return "na";
  if (/no[\s_-]*answer|timeout|time[\s_-]*out|classifier|stop/.test(t)) return "noans";
  if (/invalid|infeasible|unparse|wrong/.test(t)) return "invalid";
  if (/sub[\s_-]*opt|feasible/.test(t)) return "sub";
  if (/near[\s_-]*opt|optimal|correct|joint|gap/.test(t)) return "near";
  return "other";
}
