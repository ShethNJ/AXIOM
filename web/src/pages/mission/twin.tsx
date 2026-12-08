import { GanttChartSquare, Minus, Plus } from "lucide-react";
import { useState } from "react";
import { useCard, useProject, useSchedule } from "@/api/hooks";
import type { ProjectState, ScheduleRow, SourceRef } from "@/api/types";
import { Num } from "@/components/Num";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { dayToDate } from "@/lib/derive";
import { cn } from "@/lib/utils";
import { connected, Graph } from "./graph";
import { Empty, Metric, Metrics, Panel, Quote, Raw, selectClass, SourceState, Workspace } from "./shared";

type PlanSchedule = Record<string, number> | null | undefined;
type View = "Timeline" | "Dependencies" | "Conflicts";

const base = (node: string) => node.replace(/\.[sf]$/, "");

export function Timeline({ rows, critical, recovery, deadline, selected, onSelect }: {
  rows: ScheduleRow[]; critical: Set<string>; recovery: PlanSchedule; deadline?: number; selected: string; onSelect: (id: string) => void;
}) {
  const [zoom, setZoom] = useState(1);
  const first = Math.min(0, ...rows.map((r) => r.es), ...rows.flatMap((r) => recovery?.[r.activity_id + ".s"] ?? []));
  const last = Math.max(first + 1, deadline ?? first, ...rows.map((r) => r.ef), ...rows.flatMap((r) => recovery?.[r.activity_id + ".f"] ?? []));
  const step = Math.max(1, Math.ceil((last - first) / 8));
  const ticks = Array.from({ length: Math.floor((last - first) / step) + 1 }, (_, i) => first + i * step);
  const x = (day: number) => (day - first) / (last - first) * 100;
  if (!rows.length) return <Empty title="No activities match">Choose another equipment package or include non-critical activities.</Empty>;
  return <div className="space-y-2">
    <div className="flex flex-wrap items-center gap-2">
      <Button size="icon" variant="outline" aria-label="Zoom timeline out" disabled={zoom <= 1} onClick={() => setZoom((z) => Math.max(1, z - 0.5))}><Minus /></Button>
      <Button size="icon" variant="outline" aria-label="Zoom timeline in" disabled={zoom >= 3} onClick={() => setZoom((z) => Math.min(3, z + 0.5))}><Plus /></Button>
      <Button size="sm" variant="ghost" onClick={() => setZoom(1)}>Fit timeline</Button>
      <div className="flex flex-wrap gap-3 text-xs text-fg-muted">
        <span><i className="mr-1 inline-block h-2 w-3 rounded-sm bg-chart-accent" />Critical</span>
        <span><i className="mr-1 inline-block h-2 w-3 rounded-sm bg-chart-neutral" />Baseline</span>
        {recovery && <span><i className="mr-1 inline-block h-2 w-3 rounded-sm bg-series-1" />Certified recovery</span>}
      </div>
    </div>
    <div className="max-h-[31rem] overflow-auto rounded-lg border border-border" tabIndex={0} role="region" aria-label="Schedule timeline">
      <div style={{ minWidth: 600 * zoom }}>
        <div className="sticky top-0 z-20 grid grid-cols-[9rem_minmax(0,1fr)] border-b border-border bg-surface-2 text-xs font-medium sm:grid-cols-[12rem_minmax(0,1fr)]">
          <span className="sticky left-0 z-10 bg-surface-2 px-2 py-2">Activity</span>
          <div className="relative h-9"><span className="sr-only">Project day</span>{ticks.map((tick) => <span key={tick} className="absolute top-2 text-2xs text-fg-muted" style={{ left: x(tick) + "%" }}>{tick}</span>)}</div>
        </div>
        {rows.map((row) => {
          const id = row.activity_id;
          const start = recovery?.[id + ".s"];
          const end = recovery?.[id + ".f"];
          return <button type="button" onClick={() => onSelect(id)} key={id} aria-pressed={selected === id}
            aria-label={row.name + ", baseline day " + row.es + " to " + row.ef + (start !== undefined && end !== undefined ? ", recovery day " + start + " to " + end : "")}
            className="group grid w-full grid-cols-[9rem_minmax(0,1fr)] border-b border-border bg-surface text-left hover:bg-surface-2 aria-pressed:bg-accent-soft sm:grid-cols-[12rem_minmax(0,1fr)]">
            <span className="sticky left-0 z-10 truncate border-r border-border bg-inherit px-2 py-2 text-xs font-medium" title={row.name}>{row.name}</span>
            <span className="relative">
              {ticks.map((tick) => <i key={tick} className="absolute inset-y-0 w-px bg-border" style={{ left: x(tick) + "%" }} aria-hidden />)}
              {deadline !== undefined && <i className="absolute inset-y-0 w-px border-l border-dashed border-fg-muted" style={{ left: x(deadline) + "%" }} aria-hidden />}
              <span className={cn("absolute top-2 min-w-0.5 rounded-sm", recovery ? "h-2" : "h-3", critical.has(id) ? "bg-chart-accent" : "bg-chart-neutral")}
                style={{ left: x(row.es) + "%", width: (x(row.ef) - x(row.es)) + "%" }} />
              {start !== undefined && end !== undefined && <span className="absolute top-5 h-1.5 min-w-0.5 rounded-sm bg-series-1" style={{ left: x(start) + "%", width: (x(end) - x(start)) + "%" }} />}
            </span>
          </button>;
        })}
      </div>
    </div>
  </div>;
}

function factsFor(project: ProjectState, ids?: string[]) {
  return project.facts.filter((fact) => ids?.includes(fact.id)).map((fact) => fact.source);
}
function GraphView({ rows, edges, critical, selected, onSelect }: {
  rows: ScheduleRow[]; edges: { from: string; to: string }[]; critical: Set<string>; selected: string; onSelect: (id: string) => void;
}) {
  const incoming = new Map<string, string[]>();
  for (const edge of edges) incoming.set(edge.to, [...(incoming.get(edge.to) ?? []), edge.from]);
  const rank = new Map<string, number>();
  for (let pass = 0; pass < rows.length; pass++) {
    for (const row of rows) {
      const parents = incoming.get(row.activity_id) ?? [];
      if (!rank.has(row.activity_id) && parents.every((id) => rank.has(id))) {
        rank.set(row.activity_id, parents.length ? Math.max(...parents.map((id) => rank.get(id) ?? 0)) + 1 : 0);
      }
    }
  }
  const nodes = rows.map((row) => ({
    id: row.activity_id, title: row.activity_id, detail: row.name, accent: critical.has(row.activity_id), column: rank.get(row.activity_id) ?? 0,
  }));
  return <Graph nodes={nodes} edges={edges} columns={Array.from({ length: Math.max(0, ...rank.values()) + 1 }, (_, i) => i === 0 ? "Upstream" : "Dependency tier " + (i + 1))} selected={selected} onSelect={onSelect} label="Schedule dependency graph" />;
}

export default function DigitalTwin() {
  const project = useProject();
  const schedule = useSchedule();
  const card = useCard();
  const [tab, setTab] = useState<View>("Timeline");
  const [pkg, setPkg] = useState("");
  const [criticalOnly, setCriticalOnly] = useState(false);
  const [overlay, setOverlay] = useState(true);
  const [id, setId] = useState("");
  const [source, setSource] = useState<SourceRef>();
  const p = project.data;
  const s = schedule.data;
  const milestone = s?.milestones?.[0];
  const critical = new Set((milestone?.binding_chain ?? []).flatMap((c) => [base(c.frm), base(c.to)]));
  const rows = (s?.schedule ?? []).filter((r) => (!criticalOnly || critical.has(r.activity_id))
    && (!pkg || p?.activities.find((a) => a.id === r.activity_id)?.package === pkg));
  const rec = card.data?.recover?.result.best_plan;
  const selected = rows.find((r) => r.activity_id === id) ?? rows.find((r) => critical.has(r.activity_id)) ?? rows[0];
  const activity = p?.activities.find((a) => a.id === selected?.activity_id);
  const packages = [...new Set(p?.activities.flatMap((a) => a.package ? [a.package] : []))].sort();
  const edges = p?.precedences.map((e) => ({ from: e.before, to: e.after })) ?? [];
  const visible = new Set(rows.map((r) => r.activity_id));
  const select = (next: string) => { setId(next); setSource(undefined); };

  return <Workspace title="Digital Twin" description="Follow the construction schedule, compare the certified recovery, and trace dependencies to their source evidence." icon={GanttChartSquare}>
    <SourceState error={project.error || schedule.error} loading={project.isPending || schedule.isPending} subject="Project schedule" />
    {p && s && <>
      <Metrics>
        <Metric label="Milestone"><span className="text-sm">{p.milestones.find((m) => m.id === milestone?.milestone_id)?.name ?? milestone?.milestone_id ?? "Unavailable"}</span></Metric>
        <Metric label="Required finish"><Num value={milestone?.required_day} unit="day" source="schedule.milestones.required_day" /></Metric>
        <Metric label="Baseline finish"><Num value={milestone?.earliest_day} unit="day" source="schedule.milestones.earliest_day" /></Metric>
        <Metric label="Certified recovery finish"><Num value={rec?.new_earliest_day} unit="day" source="recover.result.best_plan.new_earliest_day" /></Metric>
      </Metrics>
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_18rem]">
        <Panel title="Schedule model" action={<div className="flex flex-wrap gap-1" aria-label="Schedule views">
          {(["Timeline", "Dependencies", "Conflicts"] as const).map((v) => <Button key={v} size="sm" variant={tab === v ? "secondary" : "ghost"} aria-pressed={tab === v} onClick={() => setTab(v)}>{v}</Button>)}
        </div>}>
          {tab === "Conflicts" ? <Conflicts schedule={s} /> : <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
              <label className="flex flex-wrap items-center gap-2 font-medium">Equipment package
                <select className={selectClass} value={pkg} onChange={(e) => { setPkg(e.target.value); setSource(undefined); }}>
                  <option value="">All packages</option>{packages.map((n) => <option key={n}>{n}</option>)}
                </select>
              </label>
              <label className="flex items-center gap-1.5"><input type="checkbox" checked={criticalOnly} onChange={(e) => { setCriticalOnly(e.target.checked); setSource(undefined); }} /> Critical path only</label>
              {tab === "Timeline" && <label className="flex items-center gap-1.5"><input type="checkbox" checked={overlay && !!rec?.certificate.schedule} disabled={!rec?.certificate.schedule} onChange={(e) => setOverlay(e.target.checked)} /> Recovery overlay</label>}
            </div>
            {tab === "Timeline" ? <Timeline rows={rows} critical={critical} recovery={overlay ? rec?.certificate.schedule : undefined} deadline={milestone?.required_day} selected={selected?.activity_id ?? ""} onSelect={select} />
              : rows.length ? <GraphView rows={rows} edges={edges.filter((e) => visible.has(e.from) && visible.has(e.to))} critical={critical} selected={selected?.activity_id ?? ""} onSelect={select} />
                : <Empty title="No dependencies in this view">Choose a different equipment package.</Empty>}
            {card.isError && <SourceState error={card.error} subject="Recovery certificate" />}
          </div>}
        </Panel>
        {selected && activity && <Panel title="Activity inspector" detail={activity.id}>
          <div className="space-y-3">
            <p className="font-medium">{selected.name}</p>
            {critical.has(activity.id) && <Badge variant="accent">Critical path</Badge>}
            <dl className="grid grid-cols-2 gap-2 text-xs">
              <div><dt className="text-fg-muted">Baseline start</dt><dd>{dayToDate(selected.es, p.day0_date) ?? <Num value={selected.es} unit="day" source="schedule.schedule.es" />}</dd></div>
              <div><dt className="text-fg-muted">Baseline finish</dt><dd>{dayToDate(selected.ef, p.day0_date) ?? <Num value={selected.ef} unit="day" source="schedule.schedule.ef" />}</dd></div>
              <div><dt className="text-fg-muted">Total float</dt><dd><Num value={selected.total_float} unit="days" source="schedule.schedule.total_float" /></dd></div>
              <div><dt className="text-fg-muted">Recovery finish</dt><dd><Num value={rec?.certificate.schedule?.[activity.id + ".f"]} unit="day" source="recover.best_plan.certificate.schedule" /></dd></div>
              <div><dt className="text-fg-muted">Release</dt><dd><Num value={activity.release_day} unit="day" source="project.activities.release_day" /></dd></div>
              <div><dt className="text-fg-muted">Latest finish</dt><dd><Num value={selected.lf} unit="day" source="schedule.schedule.lf" /></dd></div>
            </dl>
            <details><summary className="cursor-pointer text-xs font-medium">Delivery / booking windows and resources</summary>
              {activity.windows?.length || Object.keys(activity.resources ?? {}).length ? <Raw value={{ windows: activity.windows, resources: activity.resources }} /> : <p className="mt-2 text-xs text-fg-muted">No explicit booking windows or resource requirements are recorded for this activity.</p>}
            </details>
            <details><summary className="cursor-pointer text-xs font-medium">Downstream activities</summary>
              <ul className="mt-2 flex flex-wrap gap-1" aria-label="Downstream activities">
                {[...connected(edges, activity.id, "downstream")].map((next) => <li key={next} className="rounded bg-surface-2 px-1.5 text-xs">{next}</li>)}
              </ul>
            </details>
            <div className="space-y-1 text-xs">
              <p className="font-medium">Constraint evidence</p>
              {[...factsFor(p, activity.fact_ids), ...p.precedences.filter((e) => e.after === activity.id || e.before === activity.id).flatMap((e) => factsFor(p, e.fact_ids))]
                .filter((item, i, all) => all.findIndex((other) => other.doc_id === item.doc_id && other.start === item.start && other.end === item.end) === i)
                .map((q) => <button type="button" key={q.doc_id + ":" + q.start + ":" + q.end} aria-pressed={source === q} onClick={() => setSource(q)} className="block w-full truncate rounded border border-border px-2 py-1.5 text-left hover:bg-surface-2 aria-pressed:border-accent">{q.quote}</button>)}
              {source && <div className="pt-2"><Quote source={source} document={p.documents.find((d) => d.doc_id === source.doc_id)} /></div>}
            </div>
          </div>
        </Panel>}
      </div>
    </>}
  </Workspace>;
}

function Conflicts({ schedule }: { schedule: NonNullable<ReturnType<typeof useSchedule>["data"]> }) {
  const conflicts = (schedule as typeof schedule & { conflicts?: { claim: string; constraints?: unknown[] }[] }).conflicts ?? [];
  return <div className="space-y-2">
    {conflicts.length ? conflicts.map((conflict, i) => <details key={i} className="rounded-lg border border-warning/40 bg-warning-soft p-3">
      <summary className="cursor-pointer text-sm font-medium">{conflict.claim}</summary>
      <div className="mt-2"><Raw value={conflict.constraints} /></div>
    </details>) : <Empty title="No schedule conflict certificates returned" />}
    <p className="text-xs text-fg-muted">This endpoint reports temporal conflicts from the schedule model. Open activity details to inspect declared resource requirements.</p>
  </div>;
}
