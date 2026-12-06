import { useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { Constraint, MilestoneStatus, ProjectState, ScheduleRow } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Term } from "@/components/Term";
import { Num } from "@/components/Num";
import { dayToDate, quotesForActivity } from "@/lib/derive";
import { makeNamer } from "@/lib/names";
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
const LABEL_W = 250;
const RIGHT = 64;

function niceStep(span: number): number {
  const raw = span / 10;
  const p = 10 ** Math.floor(Math.log10(Math.max(raw, 1)));
  return [1, 2, 5, 10].map((m) => m * p).find((s) => s >= raw) ?? 10 * p;
}

/**
 * Interactive Gantt of the schedule: earliest start to earliest finish bars, total float as a thin whisker to the
 * latest finish, the overrun of a late activity in amber (late is a risk, not a failure: never red), the binding
 * chain in the accent colour and the rest recessive (emphasis form). Required dates are solid reference lines.
 * Rows are keyboard focusable (arrow keys move); hover or focus shows dates, float and the source quotes.
 * Mark specs: 12px bars (<= 24px), 4px rounded ends, hairline grid, the whole row is the hit target.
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
  const namer = useMemo(() => makeNamer(project), [project]);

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
          <span className="inline-block h-2.5 w-5 rounded-sm bg-chart-accent" aria-hidden /> <Term id="binding_chain">on the binding chain</Term>
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-5 rounded-sm bg-chart-bar-muted" aria-hidden /> other activity (earliest start to finish)
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-px w-5 bg-chart-whisker" aria-hidden /> spare time (<Term id="total_float">float</Term>)
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-1 w-5 bg-warning" aria-hidden /> late: finishes after its latest allowed day
        </span>
        <div className="ml-auto flex items-center gap-4">
          <div className="flex items-center gap-2">
            <Switch id="gantt-chain-only" checked={chainOnly} onCheckedChange={setChainOnly} />
            <Label htmlFor="gantt-chain-only">Chain only</Label>
          </div>
          <Button size="sm" variant="outline" onClick={() => setShowTable((v) => !v)} aria-pressed={showTable}>
            {showTable ? "Show chart" : "Show table"}
          </Button>
        </div>
      </div>

      {showTable ? (
        <GanttTable rows={shown} chainSet={chainSet} source={source} day0={project?.day0_date} />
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
                  <line x1={x(m.required_day)} x2={x(m.required_day)} y1={TOP - 6} y2={height} stroke="var(--fg)" strokeWidth={1.5} />
                  <text x={x(m.required_day) - 4} y={TOP - 24} textAnchor="end" className="fill-fg text-[11px] font-medium">
                    {namer.name(m.milestone_id)} required ({dayToDate(m.required_day, project?.day0_date) ?? `day ${m.required_day}`})
                  </text>
                </g>
              ))}
              <text x={4} y={TOP - 12} className="fill-fg-subtle text-[10px] uppercase tracking-wide">
                project day
              </text>
              <text x={width - 6} y={TOP - 12} textAnchor="end" className="fill-fg-subtle text-[10px]">
                float (days)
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
                    aria-label={`${r.name}: earliest start day ${r.es}, earliest finish day ${r.ef}, ${r.total_float < 0 ? `late by ${-r.total_float} days` : `float ${r.total_float} days`}${onChain ? ", on the binding chain" : ""}`}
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
                      <g stroke="var(--chart-whisker)" strokeWidth={1}>
                        <line x1={x(r.ef)} x2={x(r.lf)} y1={y + ROW / 2} y2={y + ROW / 2} />
                        <line x1={x(r.lf)} x2={x(r.lf)} y1={y + ROW / 2 - 4} y2={y + ROW / 2 + 4} />
                      </g>
                    )}
                    {r.total_float < 0 && (
                      <rect x={x(r.lf)} y={y + ROW / 2 + BAR / 2 + 2} width={Math.max(x(r.ef) - x(r.lf), 1)} height={3} rx={1.5} fill="var(--warning)" />
                    )}
                    <rect
                      x={x(r.es)}
                      y={y + (ROW - BAR) / 2}
                      width={Math.max(x(r.ef) - x(r.es), 2)}
                      height={BAR}
                      rx={4}
                      fill={onChain ? "var(--chart-accent)" : "var(--chart-bar-muted)"}
                    />
                    <text
                      x={width - 6}
                      y={y + ROW / 2 + 4}
                      textAnchor="end"
                      className={cn("text-[10px] tabular", r.total_float < 0 ? "fill-warning font-semibold" : "fill-fg-subtle")}
                    >
                      {r.total_float > 0 ? `+${r.total_float}` : r.total_float < 0 ? `−${Math.abs(r.total_float)} late` : "0"}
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
              {chainSet.has(activeRow.activity_id) && <div className="font-medium text-warning">On the binding chain</div>}
              <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
                {(
                  [
                    ["Earliest start", "es"],
                    ["Earliest finish", "ef"],
                    ["Latest finish", "lf"],
                  ] as const
                ).map(([label, k]) => (
                  <div key={k} className="contents">
                    <dt className="text-fg-subtle">{label}</dt>
                    <dd className="font-medium">
                      day <Num value={activeRow[k]} unit="none" source={`${source}[${activeRow.activity_id}].${k}`} />
                      {project && <span className="font-normal text-fg-muted"> · {dayToDate(activeRow[k], project.day0_date)}</span>}
                    </dd>
                  </div>
                ))}
                <dt className="text-fg-subtle">{activeRow.total_float < 0 ? "Late by" : "Float"}</dt>
                <dd className={cn("font-medium", activeRow.total_float < 0 && "text-warning")}>
                  <Num value={Math.abs(activeRow.total_float)} unit="days" source={`${source}[${activeRow.activity_id}].total_float`} />
                </dd>
              </dl>
              <div className="mt-1 font-mono text-2xs text-fg-subtle">id {activeRow.activity_id}</div>
              <div className="mt-2 space-y-1.5">
                {quotes.length === 0 ? (
                  <div className="text-fg-subtle">No source quote recorded for this activity.</div>
                ) : (
                  quotes.slice(0, 3).map((q) => (
                    <blockquote key={`${q.doc_id}:${q.start}`} className="border-l-2 border-border-strong pl-2">
                      <span className="text-fg">“{q.quote}”</span>
                      <span className="block text-2xs text-fg-subtle">{namer.name(q.doc_id)}</span>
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

function GanttTable({ rows, chainSet, source, day0 }: { rows: ScheduleRow[]; chainSet: Set<string>; source: string; day0?: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs tabular">
        <caption className="sr-only">Schedule table</caption>
        <thead className="text-left text-fg-subtle">
          <tr className="border-b border-border">
            <th className="py-1.5 pr-3 font-medium">Activity</th>
            <th className="px-2 font-medium">Earliest start (day)</th>
            <th className="px-2 font-medium">Earliest finish (day)</th>
            <th className="px-2 font-medium">Latest start (day)</th>
            <th className="px-2 font-medium">Latest finish (day)</th>
            <th className="px-2 font-medium">Float (days)</th>
            <th className="px-2 font-medium">On the chain</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.activity_id} className="border-b border-border">
              <td className="py-1.5 pr-3" title={`id: ${r.activity_id}`}>
                <div className="font-medium">{r.name}</div>
                {day0 && <div className="text-fg-subtle">{dayToDate(r.es, day0)} to {dayToDate(r.ef, day0)}</div>}
              </td>
              {(["es", "ef", "ls", "lf", "total_float"] as const).map((k) => (
                <td key={k} className={cn("px-2", k === "total_float" && r.total_float < 0 && "font-medium text-warning")}>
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
