import { useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { Constraint, MilestoneStatus, ProjectState, ScheduleRow } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Term } from "@/components/Term";
import { Num } from "@/components/Num";
import { dayToDate, quotesForActivity } from "@/lib/derive";
import { useElementWidth } from "@/lib/useElementWidth";
import { cn } from "@/lib/utils";

interface GanttProps {
  rows: ScheduleRow[];
  milestones: MilestoneStatus[];
  chain: Constraint[];
  chainActivities: string[];
  project?: ProjectState;
  today?: number;
  /** Where the rows came from, for <Num source>. */
  source: string;
}

const ROW = 24;
const BAR = 12;
const TOP = 34;
const LABEL_W = 230;
const RIGHT = 64;

function niceStep(span: number): number {
  const raw = span / 10;
  const p = 10 ** Math.floor(Math.log10(Math.max(raw, 1)));
  return [1, 2, 5, 10].map((m) => m * p).find((s) => s >= raw) ?? 10 * p;
}

/**
 * Interactive Gantt of the diagnose schedule: ES-EF bars, total float (LF whisker, or the late overrun in danger),
 * the binding chain in the accent colour, required days as reference lines. Bars are keyboard focusable;
 * hover or focus shows ES/EF/LS/LF/float and the source quotes.
 */
export function Gantt({ rows, milestones, chain, chainActivities, project, today, source }: GanttProps) {
  const [ref, width] = useElementWidth<HTMLDivElement>();
  const [chainOnly, setChainOnly] = useState(false);
  const [showTable, setShowTable] = useState(false);
  const [active, setActive] = useState<string | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const chainSet = useMemo(() => new Set(chainActivities), [chainActivities]);

  const shown = useMemo(() => {
    const r = chainOnly ? rows.filter((x) => chainSet.has(x.activity_id)) : rows;
    return [...r].sort((a, b) => a.es - b.es || a.ef - b.ef || a.activity_id.localeCompare(b.activity_id));
  }, [rows, chainOnly, chainSet]);

  const reqDays = milestones.map((m) => m.required_day);
  const lo = Math.min(0, ...rows.map((r) => Math.min(r.es, r.ls)));
  const hi = Math.max(...rows.map((r) => Math.max(r.ef, r.lf)), ...reqDays);
  const plotW = Math.max(width - LABEL_W - RIGHT, 200);
  const x = (d: number) => LABEL_W + ((d - lo) / Math.max(hi - lo, 1)) * plotW;
  const height = TOP + shown.length * ROW + 8;
  const step = niceStep(hi - lo);
  const ticks: number[] = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) ticks.push(t);

  const activeRow = shown.find((r) => r.activity_id === active) ?? null;
  const activeIdx = activeRow ? shown.indexOf(activeRow) : -1;
  const quotes = activeRow ? quotesForActivity(activeRow.activity_id, project, chain) : [];

  function onKey(e: KeyboardEvent<SVGGElement>, idx: number) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const next = idx + (e.key === "ArrowDown" ? 1 : -1);
    const el = svgRef.current?.querySelector<SVGGElement>(`[data-row="${next}"]`);
    el?.focus();
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-fg-muted">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-5 rounded-sm bg-chart-accent" aria-hidden /> <Term id="binding_chain" />
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-5 rounded-sm bg-chart-neutral/60" aria-hidden /> other activity (ES to EF)
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-px w-5 bg-chart-neutral" aria-hidden /> positive <Term id="total_float" />
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-1 w-5 bg-danger" aria-hidden /> overrun past the latest finish (negative float)
        </span>
        <div className="ml-auto flex items-center gap-4">
          <div className="flex items-center gap-2">
            <Switch id="gantt-chain-only" checked={chainOnly} onCheckedChange={setChainOnly} />
            <Label htmlFor="gantt-chain-only">Binding chain only</Label>
          </div>
          <Button size="sm" variant="outline" onClick={() => setShowTable((v) => !v)} aria-pressed={showTable}>
            {showTable ? "Show chart" : "Show table"}
          </Button>
        </div>
      </div>

      {showTable ? (
        <GanttTable rows={shown} chainSet={chainSet} source={source} />
      ) : (
        <div ref={ref} className="relative w-full overflow-x-auto" onMouseLeave={() => setActive(null)}>
          {width > 0 && (
            <svg ref={svgRef} width={width} height={height} role="list" aria-label="Schedule: one bar per activity" className="block">
              {ticks.map((t) => (
                <g key={t}>
                  <line x1={x(t)} x2={x(t)} y1={TOP - 6} y2={height} stroke="var(--chart-grid)" strokeWidth={1} />
                  <text x={x(t)} y={TOP - 12} textAnchor="middle" className="fill-fg-subtle text-[10px] tabular">
                    {t}
                  </text>
                </g>
              ))}
              {today !== undefined && today >= lo && today <= hi && (
                <g>
                  <line x1={x(today)} x2={x(today)} y1={TOP - 6} y2={height} stroke="var(--fg-muted)" strokeWidth={1} />
                  <text x={x(today) + 3} y={TOP - 24} className="fill-fg-muted text-[10px]">
                    today
                  </text>
                </g>
              )}
              {milestones.map((m) => (
                <g key={m.milestone_id}>
                  <line x1={x(m.required_day)} x2={x(m.required_day)} y1={TOP - 6} y2={height} stroke="var(--danger)" strokeWidth={1.5} />
                  <text x={x(m.required_day) - 3} y={TOP - 24} textAnchor="end" className="fill-danger text-[10px] font-medium">
                    {m.milestone_id} required day {m.required_day}
                  </text>
                </g>
              ))}
              <text x={4} y={TOP - 12} className="fill-fg-subtle text-[10px] uppercase tracking-wide">
                project day
              </text>
              {shown.map((r, i) => {
                const y = TOP + i * ROW;
                const onChain = chainSet.has(r.activity_id);
                const isActive = r.activity_id === active;
                const label = r.name.length > 34 ? `${r.name.slice(0, 33)}…` : r.name;
                return (
                  <g
                    key={r.activity_id}
                    data-row={i}
                    role="listitem"
                    tabIndex={0}
                    aria-label={`${r.activity_id} ${r.name}: early start day ${r.es}, early finish day ${r.ef}, total float ${r.total_float} days${onChain ? ", on the binding chain" : ""}`}
                    onMouseEnter={() => setActive(r.activity_id)}
                    onFocus={() => setActive(r.activity_id)}
                    onBlur={() => setActive((a) => (a === r.activity_id ? null : a))}
                    onKeyDown={(e) => onKey(e, i)}
                    className="cursor-default outline-none"
                  >
                    <rect x={0} y={y} width={width} height={ROW} className={cn(isActive ? "fill-surface-2" : "fill-transparent")} />
                    {isActive && <rect x={0} y={y} width={2} height={ROW} fill="var(--ring)" />}
                    <text x={8} y={y + ROW / 2 + 4} className={cn("text-[11px]", onChain ? "fill-fg font-medium" : "fill-fg-muted")}>
                      {label}
                    </text>
                    {r.total_float > 0 && (
                      <g stroke="var(--chart-neutral)" strokeWidth={1}>
                        <line x1={x(r.ef)} x2={x(r.lf)} y1={y + ROW / 2} y2={y + ROW / 2} />
                        <line x1={x(r.lf)} x2={x(r.lf)} y1={y + ROW / 2 - 4} y2={y + ROW / 2 + 4} />
                      </g>
                    )}
                    {r.total_float < 0 && (
                      <rect x={x(r.lf)} y={y + ROW / 2 + BAR / 2 + 1} width={Math.max(x(r.ef) - x(r.lf), 1)} height={3} fill="var(--danger)" />
                    )}
                    <rect
                      x={x(r.es)}
                      y={y + (ROW - BAR) / 2}
                      width={Math.max(x(r.ef) - x(r.es), 2)}
                      height={BAR}
                      rx={3}
                      fill={onChain ? "var(--chart-accent)" : "var(--chart-neutral)"}
                      fillOpacity={onChain ? 1 : 0.55}
                    />
                    <text
                      x={width - 6}
                      y={y + ROW / 2 + 4}
                      textAnchor="end"
                      className={cn("text-[10px] tabular", r.total_float < 0 ? "fill-danger font-medium" : "fill-fg-subtle")}
                    >
                      TF {r.total_float > 0 ? `+${r.total_float}` : r.total_float < 0 ? `−${Math.abs(r.total_float)}` : "0"}
                    </text>
                  </g>
                );
              })}
            </svg>
          )}
          {activeRow && width > 0 && (
            <div
              role="tooltip"
              className="pointer-events-none absolute z-10 w-[26rem] max-w-[90%] rounded-md border border-border-strong bg-surface p-3 text-xs shadow-lg"
              style={{
                left: Math.min(Math.max(x(activeRow.ef) + 8, LABEL_W), Math.max(width - 420, 0)),
                top: TOP + (activeIdx + 1) * ROW + 4 > height - 160 ? Math.max(TOP + activeIdx * ROW - 170, 0) : TOP + (activeIdx + 1) * ROW + 4,
              }}
            >
              <div className="font-semibold">{activeRow.name}</div>
              <div className="text-fg-subtle">
                {activeRow.activity_id}
                {chainSet.has(activeRow.activity_id) && <span className="ml-2 font-medium text-accent">on the binding chain</span>}
              </div>
              <dl className="mt-2 grid grid-cols-5 gap-1 tabular">
                {(["es", "ef", "ls", "lf", "total_float"] as const).map((k) => (
                  <div key={k}>
                    <dt className="text-2xs uppercase text-fg-subtle">{k === "total_float" ? "TF" : k.toUpperCase()}</dt>
                    <dd className={cn("font-medium", k === "total_float" && activeRow.total_float < 0 && "text-danger")}>
                      <Num value={activeRow[k]} unit="none" source={`${source}[${activeRow.activity_id}].${k}`} />
                    </dd>
                  </div>
                ))}
              </dl>
              {project && (
                <div className="mt-1 text-fg-subtle">
                  day {activeRow.es} = {dayToDate(activeRow.es, project.day0_date)}; day {activeRow.ef} = {dayToDate(activeRow.ef, project.day0_date)}
                </div>
              )}
              <div className="mt-2 space-y-1.5">
                {quotes.length === 0 ? (
                  <div className="text-fg-subtle">No source quote recorded for this activity.</div>
                ) : (
                  quotes.slice(0, 3).map((q) => (
                    <blockquote key={`${q.doc_id}:${q.start}`} className="border-l-2 border-accent pl-2">
                      <span className="text-fg">“{q.quote}”</span>
                      <span className="block text-2xs text-fg-subtle">
                        {q.doc_id} [{q.start}:{q.end}]
                      </span>
                    </blockquote>
                  ))
                )}
                {quotes.length > 3 && <div className="text-fg-subtle">+{quotes.length - 3} more sources</div>}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function GanttTable({ rows, chainSet, source }: { rows: ScheduleRow[]; chainSet: Set<string>; source: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs tabular">
        <caption className="sr-only">Schedule table</caption>
        <thead className="text-left text-fg-subtle">
          <tr className="border-b border-border">
            <th className="py-1.5 pr-3 font-medium">Activity</th>
            <th className="px-2 font-medium">ES</th>
            <th className="px-2 font-medium">EF</th>
            <th className="px-2 font-medium">LS</th>
            <th className="px-2 font-medium">LF</th>
            <th className="px-2 font-medium">Total float</th>
            <th className="px-2 font-medium">Chain</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.activity_id} className={cn("border-b border-border", chainSet.has(r.activity_id) && "bg-accent-soft/60")}>
              <td className="py-1.5 pr-3">
                <div className="font-medium">{r.name}</div>
                <div className="text-fg-subtle">{r.activity_id}</div>
              </td>
              {(["es", "ef", "ls", "lf", "total_float"] as const).map((k) => (
                <td key={k} className={cn("px-2", k === "total_float" && r.total_float < 0 && "font-medium text-danger")}>
                  <Num value={r[k]} unit="none" source={`${source}[${r.activity_id}].${k}`} />
                </td>
              ))}
              <td className="px-2">{chainSet.has(r.activity_id) ? "yes" : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
