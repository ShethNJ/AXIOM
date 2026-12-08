import { useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { CHART } from "@/components/charts/palette";
import { useElementWidth } from "@/lib/useElementWidth";
import { cn } from "@/lib/utils";
import { clamp, leverList, pct, usd } from "./fmt";
import { EvidenceList, ProvenanceNote, Segmented, TipBox, ViewToggle } from "./shared";
import type { Evidence, Marker, MarkerKind, TimelineData } from "./types";

export interface I3TimelineProps {
  /** timeline.json (bench/research_lab/interactive: diagnose / recover / risk / ask analyzer outputs). */
  data: TimelineData;
  /** Called when the reader opens a quote (e.g. to show the document); without it quotes render as text. */
  onOpenEvidence?: (e: Evidence) => void;
  /** Plan whose nominal schedule is drawn as ghost bars: "none", "recover" or "risk". */
  initialPlan?: string;
  className?: string;
}

const ROW = 24;
const TOP = 34;
const RIGHT = 16;
const KINDS: { kind: MarkerKind; label: string }[] = [
  { kind: "binding", label: "binding constraints" },
  { kind: "zero_impact", label: "zero-impact levers" },
  { kind: "recovery", label: "recovery levers" },
  { kind: "information", label: "ask / hold / expiry" },
];

function Glyph({ m, x, y }: { m: Marker; x: number; y: number }) {
  const ink = CHART.ink;
  switch (m.kind) {
    case "binding":
      return <rect x={x - 3.5} y={y - 3.5} width={7} height={7} transform={`rotate(45 ${x} ${y})`} fill={CHART.surface} stroke={ink} strokeWidth={1.3} />;
    case "zero_impact":
      return <circle cx={x} cy={y} r={5} fill={CHART.surface} stroke={m.subkind === "never" ? ink : CHART.inkMuted} strokeWidth={1.6} strokeDasharray={m.subkind === "never" ? undefined : "2 1.5"} />;
    case "recovery":
      return <path d={`M${x},${y - 6} L${x + 5.5},${y + 4} L${x - 5.5},${y + 4} Z`} fill={m.plan === "risk" ? CHART.accent : CHART.inkMuted} stroke={ink} strokeWidth={1} />;
    default:
      if (m.subkind === "expiry") return <line x1={x} x2={x} y1={y - 7} y2={y + 7} stroke={ink} strokeWidth={2} />;
      if (m.subkind === "dont_chase")
        return (
          <g stroke={CHART.inkMuted} strokeWidth={1.6}>
            <line x1={x - 4} x2={x + 4} y1={y - 4} y2={y + 4} />
            <line x1={x - 4} x2={x + 4} y1={y + 4} y2={y - 4} />
          </g>
        );
      if (m.subkind === "reserve") return <path d={`M${x - 5},${y} H${x + 5} M${x},${y - 5} V${y + 5}`} stroke={CHART.accent} strokeWidth={3} />;
      return <rect x={x - 4.5} y={y - 4.5} width={9} height={9} fill={m.subkind === "answer" ? CHART.accent : CHART.surface} stroke={CHART.accent} strokeWidth={1.8} />;
  }
}

/**
 * I3: the demo project's nominal schedule as a Gantt, with the engine's binding constraints (edges of the
 * infeasibility certificate), zero-impact levers, recovery levers and today's ask / hold decision as markers. Every
 * marker is keyboard focusable (arrow keys move) and opens its evidence: fact id, document id, span and quote.
 */
export function I3Timeline({ data, onOpenEvidence, initialPlan = "none", className }: I3TimelineProps) {
  const uid = useId();
  const [ref, measured] = useElementWidth<HTMLDivElement>();
  const width = measured || 760;
  const [plan, setPlan] = useState(initialPlan);
  const [kinds, setKinds] = useState<Set<MarkerKind>>(() => new Set(KINDS.map((k) => k.kind)));
  const [allRows, setAllRows] = useState(false);
  const [table, setTable] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const chain = useMemo(() => new Set(data.chain_activities), [data.chain_activities]);
  const p = data.plans.find((x) => x.id === plan);

  const markers = data.markers.filter((m) => kinds.has(m.kind) && m.day != null && (m.kind !== "recovery" || plan === "none" || m.plan === plan));
  const marked = new Set(markers.map((m) => m.activity_id));
  const rows = data.rows.filter((r) => allRows || chain.has(r.activity_id) || marked.has(r.activity_id));
  const idx = new Map(rows.map((r, i) => [r.activity_id, i]));
  const visible = markers.filter((m) => idx.has(m.activity_id)).sort((a, b) => idx.get(a.activity_id)! - idx.get(b.activity_id)! || (a.day ?? 0) - (b.day ?? 0));
  const label = Math.min(220, Math.max(140, width * 0.24));
  const lo = Math.min(0, ...rows.map((r) => r.es)) - 2;
  const hi = Math.max(data.project.required_day, ...rows.map((r) => Math.max(r.ef, r.lf))) + 3;
  const plotW = Math.max(width - label - RIGHT, 240);
  const x = (d: number) => label + ((d - lo) / (hi - lo)) * plotW;
  const H = TOP + rows.length * ROW + 8;
  const ticks: number[] = [];
  for (let t = Math.ceil(lo / 10) * 10; t <= hi; t += 10) ticks.push(t);
  const selected = data.markers.find((m) => m.id === (sel ?? "")) ?? null;
  const hovered = data.markers.find((m) => m.id === hover) ?? null;
  const focusId = sel && visible.some((m) => m.id === sel) ? sel : visible[0]?.id;
  // marker vertical offset inside a row so markers of one activity do not overlap
  const offset = (m: Marker) => (m.kind === "recovery" ? (m.plan === "risk" ? 6 : -6) : m.kind === "zero_impact" ? 0 : m.kind === "binding" ? -7 : 7);

  const onKey = (e: KeyboardEvent<SVGGElement>, i: number) => {
    const d = e.key === "ArrowDown" || e.key === "ArrowRight" ? 1 : e.key === "ArrowUp" || e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    const next = visible[clamp(i + d, 0, visible.length - 1)];
    setSel(next.id);
    svgRef.current?.querySelector<SVGGElement>(`[data-marker="${CSS.escape(next.id)}"]`)?.focus();
  };

  return (
    <figure className={cn("flex min-w-0 flex-col gap-3", className)} aria-labelledby={`${uid}-t`}>
      <figcaption className="flex flex-col gap-0.5">
        <div id={`${uid}-t`} className="t-section">
          Why the project is late, what does not help, and what the engine recommends, with the evidence for each
        </div>
        <div className="t-caption">
          {data.project.name}: {data.project.milestone_name} finishes on day {data.milestone.earliest_day} against required day {data.project.required_day} ({data.milestone.slip_days}{" "}
          days late) at nominal durations. Markers come from the Axiom (criticalpath-v5) diagnose, recover, risk and ask analyzers; each links to its quoted evidence. Names
          inside the synthetic demo, such as the subcontractor “Axiom Controls”, are fictional and unrelated to the engine. $ are modeled.
        </div>
      </figcaption>

      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <Segmented
          label="Plan schedule"
          value={plan}
          onChange={setPlan}
          options={[{ value: "none", label: "baseline only" }, ...data.plans.map((pl) => ({ value: pl.id, label: pl.id === "recover" ? "cheapest certified" : pl.id === "risk" ? "reliable at target" : pl.id }))]}
        />
        <fieldset className="flex flex-wrap items-center gap-1.5 text-xs">
          <legend className="sr-only">Marker kinds</legend>
          {KINDS.map((k) => (
            <label key={k.kind} className="flex items-center gap-1 rounded-md border border-border-strong px-2 py-1 text-fg-muted">
              <input
                type="checkbox"
                checked={kinds.has(k.kind)}
                onChange={() =>
                  setKinds((cur) => {
                    const n = new Set(cur);
                    if (n.has(k.kind)) n.delete(k.kind);
                    else n.add(k.kind);
                    return n;
                  })
                }
                className="accent-[var(--chart-accent)]"
              />
              {k.label}
            </label>
          ))}
          <label className="flex items-center gap-1 px-1 text-fg-muted">
            <input type="checkbox" checked={allRows} onChange={() => setAllRows((v) => !v)} className="accent-[var(--chart-accent)]" />
            all {data.rows.length} activities
          </label>
        </fieldset>
        <ViewToggle table={table} onChange={setTable} />
      </div>

      {p && (
        <p className="text-xs text-fg-muted">
          {p.label}: {leverList(p.lever_ids)}, {usd(p.cost_usd)} (modeled); nominal finish day {p.milestone_earliest_day}
          {p.p_on_time_lcb != null ? `; modeled P(on time) ${pct(p.p_on_time)}, validated one-sided lower bound ${pct(p.p_on_time_lcb)} (n = ${p.validation_n})` : ""}. Outlined bars show this
          plan's schedule.
        </p>
      )}

      {table ? (
        <MarkerTable markers={visible} />
      ) : (
        <div ref={ref} className="relative w-full overflow-x-auto" onPointerLeave={() => setHover(null)}>
          <svg ref={svgRef} width={width} height={H} role="group" aria-label="Project timeline with evidence-linked markers" className="block">
            {ticks.map((t) => (
              <g key={t}>
                <line x1={x(t)} x2={x(t)} y1={TOP - 6} y2={H} stroke={CHART.grid} strokeWidth={1} />
                <text x={x(t)} y={TOP - 12} textAnchor="middle" className="fill-fg-subtle text-[10px] tabular">
                  {t}
                </text>
              </g>
            ))}
            <text x={4} y={TOP - 12} className="fill-fg-subtle text-[10px]">
              project day (day 0 = {data.project.day0_date})
            </text>
            <line x1={x(data.project.required_day)} x2={x(data.project.required_day)} y1={TOP - 6} y2={H} stroke="var(--fg)" strokeWidth={1.5} />
            <text x={x(data.project.required_day) - 4} y={TOP - 24} textAnchor="end" className="fill-fg text-[10px] font-medium">
              required day {data.project.required_day}
            </text>
            <line x1={x(data.project.today)} x2={x(data.project.today)} y1={TOP - 6} y2={H} stroke="var(--fg-muted)" strokeWidth={1} />
            {rows.map((r, i) => {
              const y = TOP + i * ROW;
              const on = chain.has(r.activity_id);
              const ps = p?.schedule[r.activity_id];
              return (
                <g key={r.activity_id}>
                  <text x={6} y={y + ROW / 2 + 4} className={cn("text-[11px]", on ? "fill-fg font-medium" : "fill-fg-muted")}>
                    <title>{`${r.name} (${r.activity_id})`}</title>
                    {r.activity_id}
                  </text>
                  {r.total_float > 0 && <line x1={x(r.ef)} x2={x(r.lf)} y1={y + ROW / 2} y2={y + ROW / 2} stroke={CHART.whisker} strokeWidth={1} />}
                  <rect x={x(r.es)} y={y + 6} width={Math.max(x(r.ef) - x(r.es), 2)} height={ROW - 12} rx={4} fill={on ? CHART.accent : CHART.muted} />
                  {ps && (ps.es !== r.es || ps.ef !== r.ef) && (
                    <rect x={x(ps.es)} y={y + 4} width={Math.max(x(ps.ef) - x(ps.es), 2)} height={ROW - 8} rx={4} fill="none" stroke={CHART.ink} strokeWidth={1.2} strokeDasharray="3 2" />
                  )}
                </g>
              );
            })}
            {visible.map((m, i) => {
              const yy = TOP + idx.get(m.activity_id)! * ROW + ROW / 2 + offset(m);
              const xx = x(m.day!);
              return (
                <g
                  key={m.id}
                  data-marker={m.id}
                  data-kind={m.kind}
                  role="button"
                  tabIndex={m.id === focusId ? 0 : -1}
                  aria-label={`${m.label} (${m.activity_id}, day ${m.day}); ${m.evidence.length} evidence quote${m.evidence.length === 1 ? "" : "s"}`}
                  aria-pressed={m.id === sel}
                  onPointerEnter={() => setHover(m.id)}
                  onFocus={() => setSel(m.id)}
                  onClick={() => setSel(m.id)}
                  onKeyDown={(e) => onKey(e, i)}
                  className="cursor-pointer outline-none"
                >
                  <circle cx={xx} cy={yy} r={12} fill="transparent" />
                  {m.id === sel && <circle cx={xx} cy={yy} r={9} fill="none" stroke="var(--ring)" strokeWidth={2} />}
                  <Glyph m={m} x={xx} y={yy} />
                </g>
              );
            })}
          </svg>
          {hovered && hovered.day != null && idx.has(hovered.activity_id) && (
            <TipBox left={clamp(x(hovered.day) + 14, 0, Math.max(width - 300, 0))} top={clamp(TOP + (idx.get(hovered.activity_id)! + 1) * ROW, 0, Math.max(H - 90, 0))} width={290}>
              <div className="font-medium text-fg">{hovered.label}</div>
              <div className="text-fg-subtle">
                {hovered.activity_id} · day {hovered.day} · {hovered.evidence.length} quote(s); click or focus for the evidence
              </div>
            </TipBox>
          )}
        </div>
      )}

      <Legend />
      <section aria-live="polite" aria-label="Marker evidence" className="rounded-md border border-border p-3 text-xs" data-testid="marker-evidence">
        {selected ? (
          <MarkerDetails m={selected} data={data} onOpen={onOpenEvidence} />
        ) : (
          <div className="space-y-1.5">
            <p className="font-medium text-fg">{data.milestone.certificate.claim}</p>
            <p className="text-fg-muted">{data.milestone.relaxation.claim}</p>
            <EvidenceList items={data.milestone.required_evidence} documents={data.documents} onOpen={onOpenEvidence} />
            <p className="text-fg-subtle">Select a marker to see its evidence.</p>
          </div>
        )}
      </section>
      <ProvenanceNote provenance={data.provenance} />
    </figure>
  );
}

function MarkerDetails({ m, data, onOpen }: { m: Marker; data: TimelineData; onOpen?: (e: Evidence) => void }) {
  const facts: ReactNode[] = [];
  if (m.cost_usd != null) facts.push(`cost ${usd(m.cost_usd)} (modeled)`);
  if (m.days_gained_alone != null) facts.push(`gains ${m.days_gained_alone} d alone`);
  if (m.leave_one_out_days != null) facts.push(`dropping it from the plan costs ${m.leave_one_out_days} d`);
  if (m.plan_finish_day != null) facts.push(`activity finishes day ${m.plan_finish_day} under the plan`);
  if (m.net_value != null) facts.push(`net value of information ${usd(m.net_value)} (modeled)`);
  return (
    <div className="space-y-1.5">
      <div className="font-semibold text-fg">{m.label}</div>
      <div className="text-fg-muted">
        {m.kind.replace("_", "-")} · {m.subkind} · {m.activity_id} · day {m.day}
        {facts.length ? ` · ${facts.join(" · ")}` : ""}
      </div>
      {m.detail && <p className="text-fg-muted">{m.detail}</p>}
      {m.certificate?.claim && <p className="text-fg-muted">Certificate ({m.certificate.kind}): {m.certificate.claim}</p>}
      <EvidenceList items={m.evidence} documents={data.documents} onOpen={onOpen} />
      <div className="font-mono text-2xs text-fg-subtle">source: {m.source}</div>
    </div>
  );
}

function Legend() {
  const items: [string, ReactNode][] = [
    ["binding chain", <rect key="b" x="2" y="3" width="16" height="8" rx="2" fill={CHART.accent} />],
    ["binding constraint (certificate edge)", <rect key="d" x="7" y="3" width="7" height="7" transform="rotate(45 10 7)" fill={CHART.surface} stroke={CHART.ink} />],
    ["zero-impact lever (solid: never helps; dashed: only alone)", <circle key="z" cx="10" cy="7" r="5" fill={CHART.surface} stroke={CHART.ink} strokeWidth="1.5" />],
    ["recovery lever (grey: cheapest certified; amber: reliable at target)", <path key="r" d="M10,1 L15.5,11 L4.5,11 Z" fill={CHART.accent} stroke={CHART.ink} />],
    ["ask today / answer (filled) / hold (+) / last day to buy (|) / not worth asking (×)", <rect key="q" x="5.5" y="2.5" width="9" height="9" fill={CHART.surface} stroke={CHART.accent} strokeWidth="1.8" />],
  ];
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg-muted" aria-label="Legend">
      {items.map(([t, g]) => (
        <span key={t} className="inline-flex items-center gap-1.5">
          <svg width="20" height="14" aria-hidden>
            {g}
          </svg>
          {t}
        </span>
      ))}
    </div>
  );
}

function MarkerTable({ markers }: { markers: Marker[] }) {
  return (
    <div className="max-h-[28rem] overflow-auto">
      <table className="w-full text-xs">
        <caption className="sr-only">Markers and their evidence</caption>
        <thead className="sticky top-0 bg-surface text-left text-fg-subtle">
          <tr className="border-b border-border">
            <th className="py-1.5 pr-2 font-medium">Kind</th>
            <th className="px-2 font-medium">Activity</th>
            <th className="px-2 font-medium">Day</th>
            <th className="px-2 font-medium">What</th>
            <th className="px-2 font-medium">Evidence</th>
          </tr>
        </thead>
        <tbody>
          {markers.map((m) => (
            <tr key={m.id} className="border-b border-border align-top">
              <td className="py-1 pr-2">
                {m.kind} / {m.subkind}
              </td>
              <td className="px-2">{m.activity_id}</td>
              <td className="px-2 tabular">{m.day}</td>
              <td className="px-2">{m.label}</td>
              <td className="px-2">
                {m.evidence.map((e, i) => (
                  <div key={i}>
                    <span className="italic">“{e.quote}”</span> <code className="font-mono text-2xs text-fg-subtle">{[e.fact_id, e.doc_id].filter(Boolean).join(" · ")}</code>
                  </div>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
