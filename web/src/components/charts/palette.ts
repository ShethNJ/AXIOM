/**
 * Chart colour roles, as CSS variable references (the values live in src/styles/index.css and switch with the
 * theme). Shared by every chart on every page: import { SERIES, seriesColor, STATUS, CHART } from here.
 *
 * Categorical slots are identity colours in a FIXED order (validated with the dataviz validator in both modes):
 * assign a system/model the same slot everywhere, never by rank, never cycled past 8. In scatter-like forms
 * (any two marks can touch) use at most the first three slots. Four light-mode slots sit below 3:1 on white,
 * so any chart using slots 2-5 must show direct labels or its table view (ChartFrame provides the table).
 */
export const SERIES = [
  "var(--series-1)",
  "var(--series-2)",
  "var(--series-3)",
  "var(--series-4)",
  "var(--series-5)",
  "var(--series-6)",
  "var(--series-7)",
  "var(--series-8)",
] as const;

/** Slot for the i-th entity in a fixed, documented order (throws past 8: fold the tail into "Other"). */
export function seriesColor(i: number): string {
  if (i < 0 || i >= SERIES.length) throw new Error(`seriesColor: slot ${i} out of range; fold extra series into "Other"`);
  return SERIES[i];
}

/** Status fills for marks and icons (always with an icon + label). Late = warning (amber), never critical. */
export const STATUS = {
  good: "var(--status-good)",
  warning: "var(--status-warning)",
  serious: "var(--status-serious)",
  critical: "var(--status-critical)",
} as const;

/** Chart chrome and emphasis roles. */
export const CHART = {
  accent: "var(--chart-accent)", // the one series the story is about
  muted: "var(--chart-bar-muted)", // context bars / CI bars
  whisker: "var(--chart-whisker)", // CI whiskers, darker than muted bars
  grid: "var(--chart-grid)",
  axis: "var(--chart-axis)",
  ink: "var(--fg)",
  inkMuted: "var(--fg-muted)",
  inkSubtle: "var(--fg-subtle)",
  surface: "var(--surface)",
} as const;
