import { cn } from "@/lib/utils";
import { formatValue, isNum, type Unit } from "@/lib/format";

export interface NumProps {
  /** The backend value. undefined / null / NaN are refused: an explicit "missing" marker renders instead. */
  value: number | null | undefined;
  unit: Unit;
  /** Where the value came from, e.g. "risk.result.best_plan.p_on_time_lcb". Shown on hover and in data-source. */
  source: string;
  digits?: number;
  className?: string;
}

/**
 * Renders one backend number with its unit and source. It refuses to render a missing value as a number:
 * no zero, no placeholder figure; the reader sees that the API did not provide it.
 */
export function Num({ value, unit, source, digits, className }: NumProps) {
  if (!isNum(value)) {
    if (import.meta.env.DEV) console.warn(`<Num> refused a missing value from ${source}:`, value);
    return (
      <span
        className={cn("tabular rounded-sm border border-dashed border-border-strong px-1 text-fg-subtle", className)}
        data-missing="true"
        data-source={source}
        title={`Not provided by the API (${source})`}
        aria-label={`missing: not provided by the API (${source})`}
      >
        n/a
      </span>
    );
  }
  return (
    <span className={cn("tabular", className)} data-source={source} data-unit={unit} title={`source: ${source}`}>
      {formatValue(value, unit, digits)}
    </span>
  );
}
