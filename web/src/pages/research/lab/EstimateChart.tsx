import { useId, useState } from "react";
import { ChartFrame, LegendItem } from "@/components/charts/ChartFrame";
import { DotWhiskerChart, type DotWhiskerRow } from "@/components/charts/DotWhiskerChart";
import { CHART } from "@/components/charts/palette";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import { SplitBadge } from "./badges";
import { isAxiom, isModelRow, isReference, type DataRow } from "./csv";
import { sortSplits } from "./schema";
import { DataRowsTable } from "./DataRowsTable";
import { rowColor, unitInfo, type UnitInfo } from "./present";

const MAX_DOT_ROWS = 40;
const uniq = <T,>(xs: T[]) => [...new Set(xs)];

function rowLabel(r: DataRow) {
  return `${r.series || "(no series)"}${r.x ? ` · ${r.x}` : ""}`;
}

function toDot(r: DataRow, csvPath: string): DotWhiskerRow {
  const text = `${rowLabel(r)}${isReference(r.series) ? " (reference)" : ""}`;
  return {
    key: `${r.line}`,
    label: <span className={cn(isAxiom(r.series) && "font-semibold")}>{text}</span>,
    text: `${text}, ${r.split || "split not stated"}${r.n !== undefined ? `, n = ${r.n}` : ""}`,
    value: r.value!,
    lo: r.ci_lo,
    hi: r.ci_hi,
    color: rowColor(r.series),
    note: (
      <span>
        {r.n !== undefined && <>n = {r.n} · </>}
        {r.split || "split not stated"}
        {r.ci_method && <> · {r.ci_method}</>}
      </span>
    ),
    source: `${csvPath} line ${r.line}`,
  };
}

function domainOf(rows: DataRow[], info: UnitInfo): [number, number] {
  if (info.domain) return info.domain;
  const vals = rows.flatMap((r) => [r.value, r.ci_lo, r.ci_hi]).filter((v): v is number => v !== undefined);
  const lo = Math.min(0, ...vals);
  const hi = Math.max(...vals);
  return [lo, hi > 0 ? hi * 1.05 : 1];
}

export function Select({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (v: string) => void }) {
  const id = useId();
  return (
    <div className="flex items-center gap-2">
      <Label htmlFor={id} className="text-xs text-fg-muted">
        {label}
      </Label>
      <select
        id={id}
        className="h-8 max-w-72 rounded-md border border-border-strong bg-surface px-2 text-xs focus-visible:outline-2 focus-visible:outline-ring"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    </div>
  );
}

/**
 * Estimates with intervals from a figure CSV, drawn with the shared DotWhiskerChart: one filter row (panel, metric)
 * above the charts, one chart per split (never pooled), and engine rows separated from vendor-model rows. Axiom is
 * the amber series; comparators are neutral; reference policies are marked as such. Rows without a value are listed
 * as "not run", never drawn as zero.
 */
export function EstimateChart({ rows, csvPath }: { rows: DataRow[]; csvPath: string }) {
  const panels = uniq(rows.map((r) => r.panel || "(no panel)"));
  const [panelSel, setPanel] = useState(panels[0]);
  const panel = panels.includes(panelSel) ? panelSel : panels[0];
  const inPanel = rows.filter((r) => (r.panel || "(no panel)") === panel);
  const metrics = uniq(inPanel.map((r) => r.metric || "(no metric)"));
  const [metricSel, setMetric] = useState(metrics[0]);
  const metric = metrics.includes(metricSel) ? metricSel : metrics[0];
  const sel = inPanel.filter((r) => (r.metric || "(no metric)") === metric);
  const plotted = sel.filter((r) => r.value !== undefined);
  const info = unitInfo(sel);
  const domain = domainOf(plotted, info);
  const splits = sortSplits(sel.map((r) => r.split));
  if (sel.some((r) => !r.split)) splits.push("");

  const hasAxiom = plotted.some((r) => isAxiom(r.series));
  const hasRef = plotted.some((r) => isReference(r.series));
  const legend = (
    <>
      {hasAxiom && (
        <LegendItem mark="dot" color={CHART.accent}>
          Axiom (criticalpath-v5)
        </LegendItem>
      )}
      <LegendItem mark="dot" color="var(--chart-neutral)">
        comparators
      </LegendItem>
      {hasRef && (
        <LegendItem mark="dot" color={CHART.inkSubtle}>
          reference policy
        </LegendItem>
      )}
    </>
  );

  return (
    <div className="flex flex-col gap-4" data-testid="estimate-chart">
      {(panels.length > 1 || metrics.length > 1) && (
        <div className="flex flex-wrap items-center gap-4">
          {panels.length > 1 && <Select label="Panel" value={panel} options={panels} onChange={setPanel} />}
          {metrics.length > 1 && <Select label="Metric" value={metric} options={metrics} onChange={setMetric} />}
        </div>
      )}
      {splits.map((s) => {
        const group = sel.filter((r) => r.split === s);
        const pts = group.filter((r) => r.value !== undefined);
        const notRun = group.filter((r) => r.value === undefined);
        const engine = pts.filter((r) => !isModelRow(r.series));
        const models = pts.filter((r) => isModelRow(r.series));
        const ci = uniq(group.map((r) => r.ci_method).filter(Boolean)).join("; ");
        const caption = (
          <span className="inline-flex flex-wrap items-center gap-1.5">
            {s ? <SplitBadge split={s} /> : <SplitBadge split="split not stated" />}
            <span>{info.label}</span>
            {ci && <span>· interval: {ci}</span>}
          </span>
        );
        const chart = (part: DataRow[], heading?: string) =>
          part.length > MAX_DOT_ROWS ? (
            <ChartFrame
              key={heading ?? "all"}
              title={heading ?? `${panel} · ${metric}`}
              caption={caption}
              table={<DataRowsTable rows={part} />}
              defaultView="table"
            >
              <p className="text-xs text-fg-muted">
                {part.length} rows: per-item values are read in the static figure or the table view, not as a dot list.
              </p>
            </ChartFrame>
          ) : (
            <DotWhiskerChart
              key={heading ?? "all"}
              rows={part.map((r) => toDot(r, csvPath))}
              unit={info.unit}
              mark="dot"
              domain={domain}
              title={heading ?? `${panel} · ${metric}`}
              caption={caption}
              valueLabel={info.label}
              intervalLabel={ci || "interval"}
              legend={legend}
            />
          );
        return (
          <div key={s || "none"} className="flex flex-col gap-3" data-testid="estimate-split" data-split={s}>
            {engine.length > 0 && models.length > 0 ? (
              <>
                {chart(engine, `${panel} · ${metric} · deterministic engine and policy rows (no model in the loop)`)}
                <div role="separator" className="border-t border-dashed border-border-strong" />
                {chart(models, `${panel} · ${metric} · vendor-model rows (text in, model in the loop)`)}
              </>
            ) : pts.length > 0 ? (
              chart(pts)
            ) : null}
            {notRun.length > 0 && (
              <p className="text-xs text-fg-muted" data-testid="not-run">
                Not run (no value recorded; never drawn as zero):{" "}
                {notRun.map((r) => `${rowLabel(r)}${r.valueRaw ? ` (${r.valueRaw})` : ""}`).join("; ")}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}
