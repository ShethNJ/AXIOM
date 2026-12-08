import { formatValue } from "@/lib/format";

/** Formatting only (never computes a figure). Dollar values in these views are MODELED, never money spent. */
export const usd = (v: number | null | undefined): string => (v == null || !Number.isFinite(v) ? "n/a" : formatValue(v, "usd"));
export const usdK = (v: number): string => (Math.abs(v) >= 1000 ? `$${(v / 1000).toLocaleString("en-US", { maximumFractionDigits: 1 })}k` : `$${Math.round(v)}`);
export const pct = (v: number | null | undefined, digits = 1): string => (v == null || !Number.isFinite(v) ? "n/a" : formatValue(v, "prob", digits));
export const num = (v: number | null | undefined, digits = 2): string => (v == null || !Number.isFinite(v) ? "n/a" : v.toFixed(digits));

export function axisValue(v: number, unit: string): string {
  if (unit === "usd") return usdK(v);
  if (unit === "prob") return pct(v, 0);
  if (unit === "day") return `day ${v}`;
  if (unit === "days") return `${v} d`;
  return String(v);
}

/** "1 lever" / "n levers" / "no levers". */
export function leverList(ids: string[] | null | undefined): string {
  if (!ids || ids.length === 0) return "no levers";
  return ids.join(" + ");
}

/** Clamp a tooltip box inside [0, max - size]. */
export const clamp = (v: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, v));

export function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const m = [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((k) => k * p >= v) ?? 10;
  return m * p;
}

/** Same key as the exporter: sorted lever ids joined by "+", "(none)" for the empty set. */
export function subsetKey(ids: Iterable<string>): string {
  const s = [...ids].sort();
  return s.length ? s.join("+") : "(none)";
}
