import { useState, type ReactNode } from "react";
import { ChartFrame } from "@/components/charts/ChartFrame";
import { CHART } from "@/components/charts/palette";
import { useElementWidth } from "@/lib/useElementWidth";
import { cn } from "@/lib/utils";
import { SplitBadges } from "./badges";
import { isAxiom, isModelRow, type DataRow } from "./csv";
import { OUTCOME_ORDER as ORDER, fmt, outcomeKind, type OutcomeCat as Cat } from "./present";
import { Select } from "./EstimateChart";
import { sortSplits } from "./schema";

/**
 * Ordinal outcome ramp (good to absent): darkest = near-optimal, then lighter stone steps; "no answer" is hatched and
 * "not attempted" is an empty dashed outline (absence, not a value). Axiom's near-optimal segment wears the amber
 * accent; every comparator's wears the neutral ink. Text inside a fill picks the ink that reads on it in both themes.
 */
const FILL: Record<Cat, { fill: string; stroke?: string; dash?: string; text: string }> = {
  near: { fill: CHART.whisker, text: "fill-surface" },
  sub: { fill: "var(--chart-neutral)", text: "fill-surface" },
  invalid: { fill: CHART.muted, text: "fill-fg" },
  noans: { fill: "url(#outcome-hatch)", stroke: "var(--chart-neutral)", text: "fill-fg" },
  na: { fill: "var(--surface)", stroke: CHART.axis, dash: "3 2", text: "fill-fg" },
  other: { fill: CHART.grid, text: "fill-fg" },
};

function Swatch({ cat, accent }: { cat: Cat; accent?: boolean }) {
  const f = FILL[cat];
  return (
    <svg width="20" height="12" viewBox="0 0 20 12" aria-hidden className="shrink-0">
      <defs>
        <pattern id={`sw-hatch-${cat}`} width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="4" height="4" fill="var(--surface)" />
          <line x1="0" y1="0" x2="0" y2="4" stroke="var(--chart-neutral)" strokeWidth="1.5" />
        </pattern>
      </defs>
      <rect
        x="2"
        y="2"
        width="16"
        height="8"
        rx="2"
        fill={accent ? CHART.accent : cat === "noans" ? `url(#sw-hatch-${cat})` : f.fill}
        stroke={f.stroke}
        strokeDasharray={f.dash}
      />
    </svg>
  );
}

interface Stack {
  series: string;
  split: string[];
  n?: number;
  total: number;
  parts: { cat: Cat; label: string; value: number; row: DataRow }[];
  missing: DataRow[];
}

const ROW = 40;
const BAR = 28;
const uniq = <T,>(xs: T[]) => [...new Set(xs)];

/**
 * SCHEDBench outcome stacks (F08): one 100 % segmented bar per system, segments in outcome order. Engine rows and
 * vendor-model rows are separated by a labelled divider (brief §1.7). Quota stops are their own "not attempted"
 * segment, never folded into failures and never shown as zero. Hover or focus a row for every count.
 */
export function OutcomeStack({ rows, csvPath }: { rows: DataRow[]; csvPath: string }) {
  const [ref, width] = useElementWidth<HTMLDivElement>();
  const panels = uniq(rows.map((r) => r.panel || "(no panel)"));
  const [panelSel, setPanel] = useState(panels[0]);
  const panel = panels.includes(panelSel) ? panelSel : panels[0];
  const inPanel = rows.filter((r) => (r.panel || "(no panel)") === panel);
  const metrics = uniq(inPanel.map((r) => r.metric));
  const preferred = metrics.find((m) => /count|items|^n$/i.test(m)) ?? metrics[0];
  const [metricSel, setMetric] = useState(preferred);
  const metric = metrics.includes(metricSel) ? metricSel : preferred;
  const sel = inPanel.filter((r) => r.metric === metric);
  const byX = uniq(sel.map((r) => r.x)).length > 1;
  const catLabel = (r: DataRow) => (byX ? r.x : r.metric);
  const [active, setActive] = useState<string | null>(null);

  const stacks: Stack[] = uniq(sel.map((r) => r.series)).map((series) => {
    const rs = sel.filter((r) => r.series === series);
    const parts = rs
      .filter((r) => r.value !== undefined)
      .map((r) => ({ cat: outcomeKind(catLabel(r)), label: catLabel(r), value: r.value!, row: r }))
      .sort((a, b) => ORDER.indexOf(a.cat) - ORDER.indexOf(b.cat));
    const ns = uniq(rs.map((r) => r.n).filter((n): n is number => n !== undefined));
    return {
      series,
      split: sortSplits(rs.map((r) => r.split)),
      n: ns.length === 1 ? ns[0] : undefined,
      total: parts.reduce((s, p) => s + Math.max(p.value, 0), 0),
      parts,
      missing: rs.filter((r) => r.value === undefined),
    };
  });
  const engine = stacks.filter((s) => !isModelRow(s.series));
  const models = stacks.filter((s) => isModelRow(s.series));
  const cats = uniq(stacks.flatMap((s) => s.parts.map((p) => p.label))).sort(
    (a, b) => ORDER.indexOf(outcomeKind(a)) - ORDER.indexOf(outcomeKind(b)),
  );
  const splitsAll = sortSplits(sel.map((r) => r.split));
  const perRowSplit = splitsAll.length > 1;

  const labelW = width < 560 ? 140 : 240;
  const nW = 64;
  const plotW = Math.max(width - labelW - nW - 8, 60);

  const groups: { title: string; items: Stack[] }[] = [];
  if (engine.length) groups.push({ title: "Deterministic engine (no model in the loop)", items: engine });
  if (models.length) groups.push({ title: "Vendor-model rows (text in, model in the loop)", items: models });

  const table = (
    <table className="w-full text-xs tabular" data-testid="outcome-table">
      <caption className="sr-only">{`${panel}: outcomes per system (${metric})`}</caption>
      <thead className="text-left text-fg-subtle">
        <tr className="border-b border-border">
          <th className="py-1.5 pr-3 font-medium">System</th>
          {cats.map((c) => (
            <th key={c} className="px-2 font-medium">
              {c}
            </th>
          ))}
          <th className="px-2 font-medium">n</th>
          <th className="px-2 font-medium">split</th>
        </tr>
      </thead>
      <tbody>
        {stacks.map((s) => (
          <tr key={s.series} className="border-b border-border">
            <td className={cn("py-1.5 pr-3", isAxiom(s.series) && "font-semibold")}>{s.series}</td>
            {cats.map((c) => {
              const p = s.parts.find((x) => x.label === c);
              const miss = s.missing.find((m) => catLabel(m) === c);
              return (
                <td key={c} className="px-2">
                  {p ? fmt(p.value) : miss ? <span className="text-fg-subtle">not run</span> : <span className="text-fg-subtle">—</span>}
                </td>
              );
            })}
            <td className="px-2">{fmt(s.n)}</td>
            <td className="px-2">{s.split.join(", ")}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );

  const legend = (
    <>
      {cats.map((c) => (
        <span key={c} className="inline-flex items-center gap-1.5">
          <Swatch cat={outcomeKind(c)} />
          {c}
        </span>
      ))}
      {stacks.some((s) => isAxiom(s.series)) && (
        <span className="inline-flex items-center gap-1.5">
          <Swatch cat="near" accent />
          Axiom, {cats.find((c) => outcomeKind(c) === "near") ?? "best outcome"}
        </span>
      )}
    </>
  );

  let y = 0;
  const layout: ({ kind: "head"; title: string; y: number } | { kind: "row"; s: Stack; y: number })[] = [];
  groups.forEach((g, gi) => {
    if (groups.length > 1) {
      layout.push({ kind: "head", title: g.title, y: y + (gi ? 10 : 0) });
      y += gi ? 34 : 24;
    }
    for (const s of g.items) {
      layout.push({ kind: "row", s, y });
      y += ROW;
    }
  });
  const height = y + 4;
  const activeStack = stacks.find((s) => s.series === active);
  const activeY = layout.find((l) => l.kind === "row" && l.s.series === active)?.y ?? 0;

  const row = (s: Stack, top: number): ReactNode => {
    let x = labelW;
    const cy = top + ROW / 2;
    const axiom = isAxiom(s.series);
    const desc = s.parts.map((p) => `${p.label} ${fmt(p.value)}`).join(", ");
    return (
      <g
        key={s.series}
        role="listitem"
        tabIndex={0}
        aria-label={`${s.series}${s.n !== undefined ? `, n = ${s.n}` : ""}, ${s.split.join(", ") || "split not stated"}: ${desc}${
          s.missing.length ? `; not run: ${s.missing.map(catLabel).join(", ")}` : ""
        }`}
        onMouseEnter={() => setActive(s.series)}
        onFocus={() => setActive(s.series)}
        onBlur={() => setActive((a) => (a === s.series ? null : a))}
        className="outline-none"
        data-testid="outcome-row"
      >
        <rect x={0} y={top} width={width} height={ROW} className={active === s.series ? "fill-surface-2" : "fill-transparent"} />
        <foreignObject x={0} y={top} width={labelW - 8} height={ROW}>
          <div className={cn("flex h-full items-center gap-1.5 truncate pr-2 text-xs text-fg", axiom && "font-semibold")} title={s.series}>
            {axiom && <span aria-hidden className="size-2 shrink-0 rounded-full" style={{ background: CHART.accent }} />}
            <span className="truncate">{s.series}</span>
            {perRowSplit && <SplitBadges splits={s.split} compact />}
          </div>
        </foreignObject>
        {s.total > 0 &&
          s.parts.map((p, i) => {
            const w = (Math.max(p.value, 0) / s.total) * plotW;
            const f = FILL[p.cat];
            const gap = i < s.parts.length - 1 ? 2 : 0;
            const segW = Math.max(w - gap, 0);
            const x0 = x;
            x += w;
            const fill = p.cat === "near" && axiom ? CHART.accent : f.fill;
            const label = fmt(p.value);
            const fits = segW >= label.length * 7 + 10;
            return (
              <g key={p.label}>
                <rect
                  x={x0}
                  y={cy - BAR / 2}
                  width={segW}
                  height={BAR}
                  rx={4}
                  fill={fill}
                  stroke={f.stroke}
                  strokeDasharray={f.dash}
                  strokeWidth={f.stroke ? 1 : 0}
                />
                {fits && (
                  <text
                    x={x0 + 6}
                    y={cy + 4}
                    className={cn("text-xs font-medium tabular", p.cat === "near" && axiom ? "fill-[#1c1917]" : f.text)}
                  >
                    {label}
                  </text>
                )}
              </g>
            );
          })}
        <text x={width - 4} y={cy + 4} textAnchor="end" className="fill-fg-muted text-xs tabular">
          {s.n !== undefined ? `n = ${fmt(s.n)}` : ""}
        </text>
      </g>
    );
  };

  return (
    <div className="flex flex-col gap-3" data-testid="outcome-stack">
      {(panels.length > 1 || metrics.length > 1) && (
        <div className="flex flex-wrap items-center gap-4">
          {panels.length > 1 && <Select label="Panel" value={panel} options={panels} onChange={setPanel} />}
          {metrics.length > 1 && <Select label="Metric" value={metric} options={metrics} onChange={setMetric} />}
        </div>
      )}
      <ChartFrame
        title={`${panel}: outcome of every item, per system`}
        caption={
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <SplitBadges splits={splitsAll} />
            <span>
              {metric}; widths are shares of each system's items. Source: <code className="font-mono">{csvPath}</code>
            </span>
          </span>
        }
        legend={legend}
        table={table}
      >
        <div ref={ref} className="relative w-full" onMouseLeave={() => setActive(null)}>
          {width > 0 && (
            <svg width={width} height={height} role="list" aria-label={`${panel}: outcomes per system`} className="block overflow-visible">
              <defs>
                <pattern id="outcome-hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                  <rect width="5" height="5" fill="var(--surface)" />
                  <line x1="0" y1="0" x2="0" y2="5" stroke="var(--chart-neutral)" strokeWidth="1.5" />
                </pattern>
              </defs>
              {layout.map((l, i) =>
                l.kind === "head" ? (
                  <g key={`h${i}`}>
                    {i > 0 && <line x1={0} x2={width} y1={l.y - 4} y2={l.y - 4} stroke={CHART.axis} strokeDasharray="4 3" />}
                    <text x={0} y={l.y + 14} className="fill-fg-muted text-2xs font-medium tracking-wide uppercase">
                      {l.title}
                    </text>
                  </g>
                ) : (
                  row(l.s, l.y)
                ),
              )}
            </svg>
          )}
          {activeStack && width > 0 && (
            <div
              role="tooltip"
              className="pointer-events-none absolute z-10 max-w-xs rounded-md border border-border-strong bg-surface px-3 py-2 text-xs shadow-md"
              style={{ left: Math.min(labelW + 12, Math.max(width - 280, 0)), top: activeY + ROW }}
            >
              <div className="font-semibold">{activeStack.series}</div>
              <div className="text-fg-muted">
                {activeStack.split.join(", ") || "split not stated"}
                {activeStack.n !== undefined && <> · n = {fmt(activeStack.n)}</>}
              </div>
              <ul className="mt-1 tabular">
                {activeStack.parts.map((p) => (
                  <li key={p.label} className="flex items-center gap-1.5">
                    <Swatch cat={p.cat} accent={p.cat === "near" && isAxiom(activeStack.series)} />
                    <span className="font-semibold">{fmt(p.value)}</span>
                    <span className="text-fg-muted">{p.label}</span>
                  </li>
                ))}
                {activeStack.missing.map((m) => (
                  <li key={m.line} className="text-fg-subtle">
                    {catLabel(m)}: not run
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </ChartFrame>
    </div>
  );
}
