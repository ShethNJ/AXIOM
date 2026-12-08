/** Formatting for backend values. Formatting only: never computes or substitutes a figure. */
export type Unit = "usd" | "days" | "day" | "prob" | "count" | "ratio" | "none";

const usd0 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const usd2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const int = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

export function isNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

export function formatValue(v: number, unit: Unit, digits?: number): string {
  switch (unit) {
    case "usd": {
      if (digits !== undefined)
        return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v);
      return Number.isInteger(v) ? usd0.format(v) : usd2.format(v); // cents only when the backend has them
    }
    case "prob":
      return `${(v * 100).toFixed(digits ?? 1)}%`;
    case "days": {
      const s = digits !== undefined ? v.toFixed(digits) : Number.isInteger(v) ? int.format(v) : v.toFixed(2);
      return `${s} ${Math.abs(v) === 1 ? "day" : "days"}`;
    }
    case "day":
      return `day ${int.format(v)}`;
    case "count":
      return int.format(v);
    case "ratio":
      return v.toFixed(digits ?? 2);
    default:
      return digits !== undefined ? v.toFixed(digits) : String(v);
  }
}

/** Signed delta, e.g. "+$1,500" or "-3 days". */
export function formatDelta(v: number, unit: Unit, digits?: number): string {
  const sign = v > 0 ? "+" : v < 0 ? "−" : "±";
  if (unit === "prob") return `${sign}${(Math.abs(v) * 100).toFixed(digits ?? 1)} pp`; // percentage points
  return `${sign}${formatValue(Math.abs(v), unit, digits)}`;
}
