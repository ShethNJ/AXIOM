import { useState } from "react";
import {
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { FrontierPoint, ProjectState } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Num } from "@/components/Num";
import { Term } from "@/components/Term";
import { formatValue } from "@/lib/format";
import { leverNames } from "@/lib/derive";

export interface FrontierHighlight {
  key: string;
  label: string;
  cost_usd: number;
  p_on_time: number;
  lcb?: number;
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
}

interface TipPayload {
  payload?: { cost_usd: number; p_on_time: number; lever_ids: string[]; label?: string; lcb?: number; n?: number };
}

function Tip({ active, payload, project }: { active?: boolean; payload?: TipPayload[]; project?: ProjectState }) {
  const p = active && payload?.length ? payload[0].payload : undefined;
  if (!p) return null;
  return (
    <div className="max-w-xs rounded-md border border-border-strong bg-surface px-3 py-2 text-xs shadow-md">
      <div className="text-sm font-semibold tabular">
        {formatValue(p.p_on_time, "prob")} <span className="font-normal text-fg-muted">at {formatValue(p.cost_usd, "usd")}</span>
      </div>
      {p.lcb !== undefined && <div className="tabular text-fg-muted">LCB {formatValue(p.lcb, "prob", 2)}</div>}
      {p.label && <div className="mt-0.5 font-medium">{p.label}</div>}
      <div className="mt-1 text-fg-muted">{leverNames(p.lever_ids, project)}</div>
      {p.n !== undefined && <div className="mt-1 text-fg-subtle">search sample, n = {p.n}</div>}
    </div>
  );
}

/**
 * Cost-vs-reliability frontier (risk.result.frontier): the cheapest lever set at each modelled reliability
 * level, on the search sample. Highlighted plans carry their validated estimate (fresh sample). One series,
 * one axis; direct labels only on the highlighted plans and the target.
 */
export function FrontierChart({ frontier, highlights, target, project, source }: Props) {
  const [table, setTable] = useState(false);
  const pts = frontier.map((f) => ({ ...f }));
  const hl = highlights.map((h) => ({ ...h }));
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-fg-muted">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-0.5 w-5 bg-chart-accent" aria-hidden /> frontier (search sample)
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block size-2.5 rounded-full border-2 border-chart-neutral bg-surface" aria-hidden /> deterministic plan
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block size-2.5 rounded-full bg-success" aria-hidden /> accepted at target (validated)
        </span>
        {hl.some((h) => h.kind === "rejected") && (
          <span className="flex items-center gap-1.5">
            <span className="inline-block size-2.5 rotate-45 bg-danger" aria-hidden /> not accepted (<Term id="lcb">LCB</Term> below target)
          </span>
        )}
        <Button size="sm" variant="outline" className="ml-auto" onClick={() => setTable((v) => !v)} aria-pressed={table}>
          {table ? "Show chart" : "Show table"}
        </Button>
      </div>
      {table ? (
        <div className="overflow-x-auto">
          <table className="w-full text-xs tabular">
            <caption className="sr-only">Cost versus reliability frontier</caption>
            <thead className="text-left text-fg-subtle">
              <tr className="border-b border-border">
                <th className="py-1.5 pr-3 font-medium">Cost</th>
                <th className="px-2 font-medium">P(on time)</th>
                <th className="px-2 font-medium">Levers</th>
              </tr>
            </thead>
            <tbody>
              {pts.map((p, i) => (
                <tr key={i} className="border-b border-border">
                  <td className="py-1.5 pr-3"><Num value={p.cost_usd} unit="usd" source={`${source}[${i}].cost_usd`} /></td>
                  <td className="px-2"><Num value={p.p_on_time} unit="prob" source={`${source}[${i}].p_on_time`} /></td>
                  <td className="px-2 text-fg-muted">{leverNames(p.lever_ids, project)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="h-72 w-full" role="img" aria-label="Cost versus modelled probability of finishing on time. Use Show table for the values.">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart margin={{ top: 16, right: 24, bottom: 20, left: 8 }}>
              <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
              <XAxis
                type="number"
                dataKey="cost_usd"
                domain={[0, "dataMax"]}
                tickFormatter={(v: number) => (v >= 1000 ? `$${Math.round(v / 1000)}K` : `$${v}`)}
                stroke="var(--fg-subtle)"
                tick={{ fontSize: 11, fill: "var(--fg-subtle)" }}
                label={{ value: "lever cost (USD)", position: "insideBottom", offset: -12, fontSize: 11, fill: "var(--fg-subtle)" }}
              />
              <YAxis
                type="number"
                dataKey="p_on_time"
                domain={[0, 1]}
                tickFormatter={(v: number) => `${Math.round(v * 100)}%`}
                stroke="var(--fg-subtle)"
                tick={{ fontSize: 11, fill: "var(--fg-subtle)" }}
                width={44}
              />
              {target !== undefined && (
                <ReferenceLine
                  y={target}
                  stroke="var(--fg-muted)"
                  strokeWidth={1}
                  label={{ value: `target ${formatValue(target, "prob", 0)}`, position: "insideTopLeft", fontSize: 11, fill: "var(--fg-muted)" }}
                />
              )}
              <Tooltip content={<Tip project={project} />} cursor={{ stroke: "var(--border-strong)" }} />
              <Line
                data={pts}
                type="stepAfter"
                dataKey="p_on_time"
                stroke="var(--chart-accent)"
                strokeWidth={2}
                dot={{ r: 3, fill: "var(--chart-accent)", stroke: "var(--surface)", strokeWidth: 2 }}
                activeDot={{ r: 5 }}
                isAnimationActive={false}
              />
              <Scatter
                data={hl}
                isAnimationActive={false}
                shape={(props: unknown) => {
                  const { cx, cy, payload } = props as { cx: number; cy: number; payload: FrontierHighlight };
                  const fill =
                    payload.kind === "accepted" ? "var(--success)" : payload.kind === "rejected" ? "var(--danger)" : "var(--surface)";
                  const stroke = payload.kind === "deterministic" ? "var(--chart-neutral)" : "var(--surface)";
                  return (
                    <g>
                      {payload.kind === "rejected" ? (
                        <rect x={cx - 5} y={cy - 5} width={10} height={10} transform={`rotate(45 ${cx} ${cy})`} fill={fill} stroke={stroke} strokeWidth={2} />
                      ) : (
                        <circle cx={cx} cy={cy} r={6} fill={fill} stroke={stroke} strokeWidth={payload.kind === "deterministic" ? 2.5 : 2} />
                      )}
                      <text x={cx + 9} y={cy + (payload.kind === "deterministic" ? 14 : -8)} fontSize={11} fill="var(--fg)">
                        {payload.label}
                      </text>
                    </g>
                  );
                }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
