import { useState, type ReactNode } from "react";
import { Num } from "@/components/Num";
import { formatValue, type Unit } from "@/lib/format";
import { useElementWidth } from "@/lib/useElementWidth";
import { cn } from "@/lib/utils";
import { ChartFrame, LegendItem } from "./ChartFrame";
import { CHART } from "./palette";

export interface DotWhiskerRow {
  key: string;
  label: ReactNode;
  /** Plain-text label for aria and the tooltip. */
  text: string;
  value: number;
  /** Interval ends (e.g. Wilson 95% CI, or a one-sided lower bound with hi = value). */
  lo?: number;
  hi?: number;
  /** Mark colour: a SERIES slot for identity, CHART.accent for the emphasised row, default muted. */
  color?: string;
  /** Extra line in the tooltip and the table. */
  note?: ReactNode;
  /** Source path of `value` for <Num>. */
  source: string;
}

interface Props {
  rows: DotWhiskerRow[];
  unit: Unit;
  digits?: number;
  /** "bar": thin bar from the baseline plus whisker (benchmarks); "dot": dot plus whisker (regret, estimates). */
  mark?: "bar" | "dot";
  domain?: [number, number];
  reference?: { value: number; label: string };
  title?: ReactNode;
  caption?: ReactNode;
  /** Name of the value column, e.g. "Accuracy". */
  valueLabel: string;
  /** Name of the interval, e.g. "Wilson 95% CI". Shown in the legend and the table. */
  intervalLabel?: string;
  /** Legend for row colours when rows carry identity (>= 2 series). */
  legend?: ReactNode;
  className?: string;
}

const ROW = 32;
const BAR = 14;
const LABEL_W = 200;
const VALUE_W = 72;
const AXIS_H = 26;

/**
 * Dot (or thin bar) + whisker chart, one row per item: the dataviz form for accuracy with Wilson CIs and for
 * sorted regret with CIs against a reference line. Bars are muted with a darker whisker so the interval is
 * clearly visible; 4px rounded data-end, square at the baseline; markers 10px with a 2px surface ring; the
 * whole row is the hover/focus target; every value is also in the table view.
 *
 * Shared: import { DotWhiskerChart } from "@/components/charts/DotWhiskerChart".
 */
export function DotWhiskerChart({
  rows,
  unit,
  digits,
  mark = "bar",
  domain,
  reference,
  title,
  caption,
  valueLabel,
  intervalLabel,
  legend,
  className,
}: Props) {
  const [ref, width] = useElementWidth<HTMLDivElement>();
  const [active, setActive] = useState<string | null>(null);
  const vals = rows.flatMap((r) => [r.value, r.lo ?? r.value, r.hi ?? r.value]).concat(reference ? [reference.value] : []);
  const [d0, d1] = domain ?? [Math.min(0, ...vals), Math.max(...vals) * 1.05 || 1];
  const labelW = width < 480 ? 120 : LABEL_W;
  const plotW = Math.max(width - labelW - VALUE_W - 8, 80);
  const x = (v: number) => labelW + ((Math.min(Math.max(v, d0), d1) - d0) / Math.max(d1 - d0, 1e-9)) * plotW;
  const height = rows.length * ROW + AXIS_H;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => d0 + f * (d1 - d0));
  const hasCi = rows.some((r) => r.lo !== undefined || r.hi !== undefined);
  const activeRow = rows.find((r) => r.key === active);

  const table = (
    <table className="w-full text-xs tabular">
      <caption className="sr-only">{typeof title === "string" ? title : valueLabel}</caption>
      <thead className="text-left text-fg-subtle">
        <tr className="border-b border-border">
          <th className="py-1.5 pr-3 font-medium">Item</th>
          <th className="px-2 font-medium">{valueLabel}</th>
          {hasCi && <th className="px-2 font-medium">{intervalLabel ?? "Interval"}</th>}
          <th className="px-2 font-medium">Note</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key} className="border-b border-border">
            <td className="py-1.5 pr-3">{r.label}</td>
            <td className="px-2 font-medium">
              <Num value={r.value} unit={unit} digits={digits} source={r.source} />
            </td>
            {hasCi && (
              <td className="px-2 text-fg-muted">
                {r.lo !== undefined ? formatValue(r.lo, unit, digits) : "n/a"} to {r.hi !== undefined ? formatValue(r.hi, unit, digits) : "n/a"}
              </td>
            )}
            <td className="px-2 text-fg-muted">{r.note}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );

  return (
    <ChartFrame
      title={title}
      caption={caption}
      className={className}
      table={table}
      legend={
        <>
          {legend}
          {hasCi && (
            <LegendItem mark="whisker" color={CHART.whisker}>
              {intervalLabel ?? "interval"}
            </LegendItem>
          )}
          {reference && (
            <LegendItem mark="line" color={CHART.ink}>
              {reference.label}
            </LegendItem>
          )}
        </>
      }
    >
      <div ref={ref} className="relative w-full" onMouseLeave={() => setActive(null)}>
        {width > 0 && (
          <svg width={width} height={height} role="list" aria-label={typeof title === "string" ? title : valueLabel} className="block overflow-visible">
            {ticks.map((t, i) => (
              <g key={i}>
                <line x1={x(t)} x2={x(t)} y1={0} y2={rows.length * ROW} stroke={CHART.grid} strokeWidth={1} />
                <text x={x(t)} y={rows.length * ROW + 16} textAnchor="middle" className="fill-fg-subtle text-[10px] tabular">
                  {formatValue(t, unit, unit === "prob" ? 0 : digits)}
                </text>
              </g>
            ))}
            <line x1={x(d0)} x2={x(d0)} y1={0} y2={rows.length * ROW} stroke={CHART.axis} strokeWidth={1} />
            {rows.map((r, i) => {
              const y = i * ROW;
              const cy = y + ROW / 2;
              const fill = r.color ?? CHART.muted;
              const isActive = r.key === active;
              const ci =
                r.lo !== undefined || r.hi !== undefined
                  ? `, ${intervalLabel ?? "interval"} ${formatValue(r.lo ?? r.value, unit, digits)} to ${formatValue(r.hi ?? r.value, unit, digits)}`
                  : "";
              const x0 = x(Math.max(d0, 0));
              const xv = x(r.value);
              const w = Math.max(Math.abs(xv - x0), 1);
              const left = Math.min(xv, x0);
              return (
                <g
                  key={r.key}
                  role="listitem"
                  tabIndex={0}
                  aria-label={`${r.text}: ${valueLabel} ${formatValue(r.value, unit, digits)}${ci}`}
                  onMouseEnter={() => setActive(r.key)}
                  onFocus={() => setActive(r.key)}
                  onBlur={() => setActive((a) => (a === r.key ? null : a))}
                  className="outline-none"
                >
                  <rect x={0} y={y} width={width} height={ROW} className={isActive ? "fill-surface-2" : "fill-transparent"} />
                  <foreignObject x={0} y={y} width={labelW - 8} height={ROW}>
                    <div className="flex h-full items-center truncate pr-2 text-xs text-fg" title={r.text}>
                      {r.label}
                    </div>
                  </foreignObject>
                  {mark === "bar" ? (
                    <path
                      d={
                        r.value >= 0
                          ? `M${left},${cy - BAR / 2} h${Math.max(w - 4, 0)} a4,4 0 0 1 4,4 v${BAR - 8} a4,4 0 0 1 -4,4 h${-Math.max(w - 4, 0)} z`
                          : `M${left + w},${cy - BAR / 2} h${-Math.max(w - 4, 0)} a4,4 0 0 0 -4,4 v${BAR - 8} a4,4 0 0 0 4,4 h${Math.max(w - 4, 0)} z`
                      }
                      fill={fill}
                    />
                  ) : null}
                  {(r.lo !== undefined || r.hi !== undefined) && (
                    <g stroke={CHART.whisker} strokeWidth={2} strokeLinecap="round">
                      <line x1={x(r.lo ?? r.value)} x2={x(r.hi ?? r.value)} y1={cy} y2={cy} />
                      {r.lo !== undefined && <line x1={x(r.lo)} x2={x(r.lo)} y1={cy - 6} y2={cy + 6} />}
                      {r.hi !== undefined && <line x1={x(r.hi)} x2={x(r.hi)} y1={cy - 6} y2={cy + 6} />}
                    </g>
                  )}
                  {mark === "dot" && <circle cx={xv} cy={cy} r={5} fill={r.color ?? CHART.accent} stroke={CHART.surface} strokeWidth={2} />}
                  <text x={width - 4} y={cy + 4} textAnchor="end" className={cn("text-xs tabular", isActive ? "fill-fg font-semibold" : "fill-fg-muted")}>
                    {formatValue(r.value, unit, digits)}
                  </text>
                </g>
              );
            })}
            {reference && (
              <g>
                <line x1={x(reference.value)} x2={x(reference.value)} y1={-4} y2={rows.length * ROW} stroke={CHART.ink} strokeWidth={1.5} />
              </g>
            )}
          </svg>
        )}
        {activeRow && width > 0 && (
          <div
            role="tooltip"
            className="pointer-events-none absolute z-10 max-w-xs rounded-md border border-border-strong bg-surface px-3 py-2 text-xs shadow-md"
            style={{ left: Math.min(x(activeRow.hi ?? activeRow.value) + 12, Math.max(width - 260, 0)), top: rows.indexOf(activeRow) * ROW + ROW }}
          >
            <div className="text-sm font-semibold tabular">{formatValue(activeRow.value, unit, digits)}</div>
            <div className="text-fg-muted">{activeRow.text}</div>
            {(activeRow.lo !== undefined || activeRow.hi !== undefined) && (
              <div className="tabular text-fg-muted">
                {intervalLabel ?? "interval"}: {formatValue(activeRow.lo ?? activeRow.value, unit, digits)} to{" "}
                {formatValue(activeRow.hi ?? activeRow.value, unit, digits)}
              </div>
            )}
            {activeRow.note && <div className="mt-1 text-fg-subtle">{activeRow.note}</div>}
          </div>
        )}
      </div>
    </ChartFrame>
  );
}
