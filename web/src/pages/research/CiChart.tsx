import { Bar, BarChart, CartesianGrid, ErrorBar, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Num } from "@/components/Num";
import { formatValue, type Unit } from "@/lib/format";

export interface CiPoint {
  label: string;
  value: number;
  lo?: number;
  hi?: number;
  source: string;
}

interface Row extends CiPoint {
  err: [number, number];
}

function TipContent({ active, payload, unit, ciLabel }: { active?: boolean; payload?: { payload: Row }[]; unit: Unit; ciLabel: string }) {
  if (!active || !payload?.length) return null;
  const r = payload[0].payload;
  return (
    <div className="rounded-md border border-border-strong bg-surface px-3 py-2 text-xs shadow-md">
      <div className="font-medium">{r.label}</div>
      <div>
        <Num value={r.value} unit={unit} source={r.source} />
        {r.lo !== undefined && r.hi !== undefined && (
          <span className="text-fg-muted">
            {" "}
            {ciLabel} [<Num value={r.lo} unit={unit} source={`${r.source} (lo)`} />,{" "}
            <Num value={r.hi} unit={unit} source={`${r.source} (hi)`} />]
          </span>
        )}
      </div>
    </div>
  );
}

/**
 * One measure per row with its confidence interval as an error bar (single series: no legend; the title names
 * it). The table next to each chart is the accessible view of the same numbers.
 */
export function CiChart({
  points,
  unit,
  domain,
  title,
  ciLabel = "Wilson 95%",
}: {
  points: CiPoint[];
  unit: Unit;
  domain: [number | "auto", number | "auto"];
  title: string;
  ciLabel?: string;
}) {
  if (!points.length) return null;
  const data: Row[] = points.map((p) => ({
    ...p,
    err: [p.lo !== undefined ? Math.max(0, p.value - p.lo) : 0, p.hi !== undefined ? Math.max(0, p.hi - p.value) : 0],
  }));
  const rowH = 30;
  return (
    <figure className="flex flex-col gap-1" aria-label={title}>
      <figcaption className="text-xs font-medium text-fg-muted">{title}</figcaption>
      <div
        style={{ height: data.length * rowH + 48 }}
        className="w-full"
        role="img"
        aria-label={`${title}: chart; the table shows the same values`}
      >
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, bottom: 4, left: 8 }} barCategoryGap={8}>
            <CartesianGrid horizontal={false} stroke="var(--chart-grid)" />
            <XAxis
              type="number"
              domain={domain}
              tickFormatter={(v: number) => formatValue(v, unit, unit === "prob" ? 0 : undefined)}
              tick={{ fill: "var(--fg-muted)", fontSize: 11 }}
              stroke="var(--border-strong)"
            />
            <YAxis
              type="category"
              dataKey="label"
              width={200}
              tick={{ fill: "var(--fg)", fontSize: 11 }}
              stroke="var(--border-strong)"
              interval={0}
            />
            <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<TipContent unit={unit} ciLabel={ciLabel} />} />
            <Bar dataKey="value" fill="var(--accent)" radius={[0, 4, 4, 0]} isAnimationActive={false} maxBarSize={16}>
              <ErrorBar dataKey="err" direction="x" stroke="var(--fg)" strokeWidth={1.5} width={6} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
