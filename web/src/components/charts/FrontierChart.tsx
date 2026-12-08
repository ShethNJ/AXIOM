import { useState } from "react";
import type { FrontierPoint, ProjectState } from "@/api/types";
import { Num } from "@/components/Num";
import { Term } from "@/components/Term";
import { formatValue } from "@/lib/format";
import { makeNamer } from "@/lib/names";
import { useElementWidth } from "@/lib/useElementWidth";
import { ChartFrame, LegendItem } from "./ChartFrame";
import { CHART, STATUS } from "./palette";

export interface FrontierHighlight {
  key: string;
  label: string;
  cost_usd: number;
  p_on_time: number;
  /** Interval on p_on_time: the validated lower bound (lo, one-sided) or a 95% CI (lo, hi). */
  lo?: number;
  hi?: number;
  lever_ids: string[];
  kind: "deterministic" | "accepted" | "rejected";
  source: string;
}

interface Props {
  frontier: FrontierPoint[];
  highlights: FrontierHighlight[];
  target?: number;
  project?: ProjectState;
  source: string;
  /** Plot height in px (the axis band is added on top, so the card never scrolls). */
  height?: number;
  /** Smaller labels for a preview (Briefing). */
  compact?: boolean;
  /** Dense views can keep labels in the legend, point inspector and accessible table. */
  showHighlightLabels?: boolean;
}

const M = { top: 20, right: 28, bottom: 40, left: 52 };

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const m = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((k) => k * p >= v) ?? 10;
  return m * p;
}
const usdTick = (v: number) => (v >= 1000 ? `$${Math.round(v / 1000)}K` : `$${Math.round(v)}`);

interface Hover {
  x: number;
  y: number;
  cost: number;
  p: number;
  lo?: number;
  hi?: number;
  label?: string;
  levers: string[];
  n?: number;
}

/**
 * Cost vs reliability frontier: the cheapest lever set at each modelled reliability level (search sample),
 * with the plans that matter marked and their validated interval drawn as a whisker. One axis per dimension,
 * no dual axis. Mark specs: 2px step line, 8px markers with a 2px surface ring, 24px+ hit targets, solid
 * hairline grid, direct labels only on the marked plans. Identity never by colour alone: ring / filled dot /
 * diamond plus a text label. Table view via ChartFrame.
 *
 * Shared: import { FrontierChart } from "@/components/charts/FrontierChart".
 */
export function FrontierChart({ frontier, highlights, target, project, source, height = 340, compact, showHighlightLabels = true }: Props) {
  const [ref, width] = useElementWidth<HTMLDivElement>();
  const [hover, setHover] = useState<Hover | null>(null);
  const namer = makeNamer(project);
  const pts = [...frontier].sort((a, b) => a.cost_usd - b.cost_usd);
  const xMax = niceMax(Math.max(...pts.map((p) => p.cost_usd), ...highlights.map((h) => h.cost_usd), 1) * 1.04);
  const W = Math.max(width, 280);
  const H = height + M.top + M.bottom;
  const pw = W - M.left - M.right;
  const x = (v: number) => M.left + (v / xMax) * pw;
  const y = (p: number) => M.top + (1 - p) * height;
  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * xMax);
  const yTicks = [0, 0.25, 0.5, 0.75, 1];

  let path = "";
  pts.forEach((p, i) => {
    path += i === 0 ? `M${x(p.cost_usd)},${y(p.p_on_time)}` : `H${x(p.cost_usd)}V${y(p.p_on_time)}`;
  });
  if (pts.length) path += `H${x(xMax)}`;

  const markColor = (k: FrontierHighlight["kind"]) => (k === "accepted" ? STATUS.good : CHART.inkMuted);
  const anyRejected = highlights.some((h) => h.kind === "rejected");
  const anyInterval = highlights.some((h) => h.lo !== undefined);

  const table = (
    <table className="w-full text-xs tabular">
      <caption className="sr-only">Cost versus chance of finishing on time</caption>
      <thead className="text-left text-fg-subtle">
        <tr className="border-b border-border">
          <th className="py-1.5 pr-3 font-medium">Plan</th>
          <th className="px-2 font-medium">Cost</th>
          <th className="px-2 font-medium">Chance on time</th>
          <th className="px-2 font-medium">Interval</th>
          <th className="px-2 font-medium">Levers</th>
        </tr>
      </thead>
      <tbody>
        {highlights.map((h) => (
          <tr key={h.key} className="border-b border-border font-medium">
            <td className="py-1.5 pr-3">{h.label}</td>
            <td className="px-2">
              <Num value={h.cost_usd} unit="usd" source={`${h.source}.cost_usd`} />
            </td>
            <td className="px-2">
              <Num value={h.p_on_time} unit="prob" source={`${h.source}.p_on_time`} />
            </td>
            <td className="px-2 font-normal text-fg-muted">
              {h.lo !== undefined ? `from ${formatValue(h.lo, "prob", 1)}` : ""}
              {h.hi !== undefined ? ` to ${formatValue(h.hi, "prob", 1)}` : ""}
            </td>
            <td className="px-2 font-normal text-fg-muted">{namer.levers(h.lever_ids)}</td>
          </tr>
        ))}
        {pts.map((p, i) => (
          <tr key={i} className="border-b border-border">
            <td className="py-1.5 pr-3 text-fg-muted">frontier step {i + 1}</td>
            <td className="px-2">
              <Num value={p.cost_usd} unit="usd" source={`${source}[${i}].cost_usd`} />
            </td>
            <td className="px-2">
              <Num value={p.p_on_time} unit="prob" source={`${source}[${i}].p_on_time`} />
            </td>
            <td className="px-2 text-fg-subtle">search sample{p.n !== undefined ? `, ${p.n} scenarios` : ""}</td>
            <td className="px-2 text-fg-muted">{namer.levers(p.lever_ids)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );

  return (
    <ChartFrame
      table={table}
      legend={
        <>
          <LegendItem mark="line" color={CHART.accent}>
            cheapest plan at each level
          </LegendItem>
          {highlights.some((h) => h.kind === "deterministic") && (
            <LegendItem mark="ring" color={CHART.inkMuted}>
              on time on paper
            </LegendItem>
          )}
          {highlights.some((h) => h.kind === "accepted") && (
            <LegendItem mark="dot" color={STATUS.good}>
              accepted at the target
            </LegendItem>
          )}
          {anyRejected && (
            <LegendItem mark="diamond" color={CHART.inkMuted}>
              not accepted
            </LegendItem>
          )}
          {anyInterval && (
            <LegendItem mark="whisker" color={CHART.whisker}>
              <span>
                validated range to the <Term id="lcb">lower bound</Term>
              </span>
            </LegendItem>
          )}
        </>
      }
    >
      <div ref={ref} className="relative w-full" onMouseLeave={() => setHover(null)}>
        {width > 0 && (
          <svg
            width={W}
            height={H}
            className="block overflow-visible"
            role="group"
            aria-label="Recovery spend against the chance of finishing on time. Use Show table for every value."
          >
            {yTicks.map((t) => (
              <g key={t}>
                <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} stroke={CHART.grid} strokeWidth={1} />
                <text x={M.left - 8} y={y(t) + 4} textAnchor="end" className="fill-fg-subtle text-[11px] tabular">
                  {Math.round(t * 100)}%
                </text>
              </g>
            ))}
            {xTicks.map((t) => (
              <text key={t} x={x(t)} y={M.top + height + 18} textAnchor="middle" className="fill-fg-subtle text-[11px] tabular">
                {usdTick(t)}
              </text>
            ))}
            <line x1={M.left} x2={W - M.right} y1={y(0)} y2={y(0)} stroke={CHART.axis} strokeWidth={1} />
            <text x={M.left + pw / 2} y={H - 4} textAnchor="middle" className="fill-fg-subtle text-[11px]">
              recovery spend
            </text>
            <text
              x={12}
              y={M.top + height / 2}
              textAnchor="middle"
              transform={`rotate(-90 12 ${M.top + height / 2})`}
              className="fill-fg-subtle text-[11px]"
            >
              chance on time
            </text>
            {target !== undefined && (
              <g>
                <line x1={M.left} x2={W - M.right} y1={y(target)} y2={y(target)} stroke={CHART.ink} strokeWidth={1} />
                <text x={M.left + 6} y={y(target) - 6} className="fill-fg text-[11px] font-medium">
                  target {formatValue(target, "prob", 0)}
                </text>
              </g>
            )}
            <path d={path} fill="none" stroke={CHART.accent} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
            {pts.map((p, i) => {
              const hv: Hover = { x: x(p.cost_usd), y: y(p.p_on_time), cost: p.cost_usd, p: p.p_on_time, levers: p.lever_ids, n: p.n };
              return (
                <g
                  key={i}
                  tabIndex={0}
                  role="img"
                  aria-label={`${formatValue(p.cost_usd, "usd")}: ${formatValue(p.p_on_time, "prob")} chance on time, ${namer.levers(p.lever_ids)}`}
                  onMouseEnter={() => setHover(hv)}
                  onFocus={() => setHover(hv)}
                  onBlur={() => setHover(null)}
                  className="outline-none"
                >
                  <circle cx={hv.x} cy={hv.y} r={12} fill="transparent" />
                  <circle cx={hv.x} cy={hv.y} r={4} fill={CHART.accent} stroke={CHART.surface} strokeWidth={2} />
                </g>
              );
            })}
            {highlights.map((h) => {
              const cx = x(h.cost_usd);
              const cy = y(h.p_on_time);
              const color = markColor(h.kind);
              const right = cx < W - 220;
              const below = h.kind === "deterministic";
              const ly = below ? cy + 28 : cy - 30;
              const hv: Hover = { x: cx, y: cy, cost: h.cost_usd, p: h.p_on_time, lo: h.lo, hi: h.hi, label: h.label, levers: h.lever_ids };
              return (
                <g
                  key={h.key}
                  tabIndex={0}
                  role="img"
                  aria-label={`${h.label}: ${formatValue(h.cost_usd, "usd")}, ${formatValue(h.p_on_time, "prob")} chance on time${h.lo !== undefined ? `, lower bound ${formatValue(h.lo, "prob", 1)}` : ""}`}
                  onMouseEnter={() => setHover(hv)}
                  onFocus={() => setHover(hv)}
                  onBlur={() => setHover(null)}
                  className="outline-none"
                >
                  {(h.lo !== undefined || h.hi !== undefined) && (
                    <g stroke={CHART.whisker} strokeWidth={2} strokeLinecap="round">
                      <line x1={cx} x2={cx} y1={y(h.hi ?? h.p_on_time)} y2={y(h.lo ?? h.p_on_time)} />
                      {h.lo !== undefined && <line x1={cx - 6} x2={cx + 6} y1={y(h.lo)} y2={y(h.lo)} />}
                      {h.hi !== undefined && <line x1={cx - 6} x2={cx + 6} y1={y(h.hi)} y2={y(h.hi)} />}
                    </g>
                  )}
                  <circle cx={cx} cy={cy} r={14} fill="transparent" />
                  {h.kind === "rejected" ? (
                    <rect
                      x={cx - 5.5}
                      y={cy - 5.5}
                      width={11}
                      height={11}
                      transform={`rotate(45 ${cx} ${cy})`}
                      fill={CHART.surface}
                      stroke={color}
                      strokeWidth={2}
                    />
                  ) : h.kind === "deterministic" ? (
                    <circle cx={cx} cy={cy} r={6} fill={CHART.surface} stroke={color} strokeWidth={2.5} />
                  ) : (
                    <circle cx={cx} cy={cy} r={7} fill={color} stroke={CHART.surface} strokeWidth={2} />
                  )}
                  {showHighlightLabels && <text x={right ? cx + 12 : cx - 12} y={ly} textAnchor={right ? "start" : "end"} className={compact ? "text-[11px]" : "text-[12px]"}>
                    <tspan className="fill-fg font-semibold">{h.label}</tspan>
                    <tspan x={right ? cx + 12 : cx - 12} dy={15} className="fill-fg-muted tabular">
                      {formatValue(h.cost_usd, "usd")} · {formatValue(h.p_on_time, "prob", 0)} on time
                    </tspan>
                  </text>}
                </g>
              );
            })}
          </svg>
        )}
        {hover && (
          <div
            role="tooltip"
            className="pointer-events-none absolute z-10 w-64 rounded-md border border-border-strong bg-surface px-3 py-2 text-xs shadow-md"
            style={{ left: Math.min(hover.x + 14, Math.max(W - 270, 0)), top: Math.max(hover.y - 10, 0) + 18 }}
          >
            <div className="text-sm font-semibold tabular">
              {formatValue(hover.p, "prob")} <span className="font-normal text-fg-muted">chance on time</span>
            </div>
            <div className="tabular text-fg-muted">for {formatValue(hover.cost, "usd")}</div>
            {hover.lo !== undefined && (
              <div className="tabular text-fg-muted">
                lower bound {formatValue(hover.lo, "prob", 1)}
                {hover.hi !== undefined ? `, upper ${formatValue(hover.hi, "prob", 1)}` : ""}
              </div>
            )}
            {hover.label && <div className="mt-1 font-medium">{hover.label}</div>}
            <div className="mt-1 text-fg-muted">{namer.levers(hover.levers)}</div>
            {hover.n !== undefined && <div className="mt-1 text-fg-subtle">search sample of {hover.n} scenarios</div>}
          </div>
        )}
      </div>
    </ChartFrame>
  );
}
