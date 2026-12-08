import { useState } from "react";
import { Button } from "@/components/ui/button";
import { SplitBadge } from "./badges";
import type { DataRow } from "./csv";
import { fmt } from "./present";

const CAP = 200;

/** The figure's CSV rows as they are (the accessible twin of every figure and chart). */
export function DataRowsTable({ rows, caption }: { rows: DataRow[]; caption?: string }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, CAP);
  return (
    <div className="flex flex-col gap-2">
      <div className="overflow-x-auto rounded-md border border-border">
        <table
          className="w-full border-collapse text-left text-xs tabular [&_td]:border-t [&_td]:border-border [&_td]:px-2 [&_td]:py-1 [&_td]:align-top [&_th]:bg-surface-2 [&_th]:px-2 [&_th]:py-1.5 [&_th]:font-medium [&_th]:text-fg-muted"
          data-testid="data-rows"
        >
          {caption && <caption className="sr-only">{caption}</caption>}
          <thead>
            <tr>
              <th scope="col">panel</th>
              <th scope="col">series</th>
              <th scope="col">x</th>
              <th scope="col">metric</th>
              <th scope="col">value</th>
              <th scope="col">95% interval</th>
              <th scope="col">n</th>
              <th scope="col">unit</th>
              <th scope="col">split</th>
              <th scope="col">interval method</th>
              <th scope="col">sources</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.line} data-testid="data-row">
                <td>{r.panel}</td>
                <td className="whitespace-nowrap">{r.series}</td>
                <td>{r.x}</td>
                <td>{r.metric}</td>
                <td className="font-medium whitespace-nowrap">
                  {r.value !== undefined ? fmt(r.value) : <span className="text-fg-subtle">not run{r.valueRaw ? ` (${r.valueRaw})` : ""}</span>}
                </td>
                <td className="whitespace-nowrap text-fg-muted">
                  {r.ci_lo !== undefined || r.ci_hi !== undefined ? `[${fmt(r.ci_lo) || "n/a"}, ${fmt(r.ci_hi) || "n/a"}]` : "none"}
                </td>
                <td>{fmt(r.n)}</td>
                <td>{r.unit}</td>
                <td>{r.split ? <SplitBadge split={r.split} compact /> : <span className="text-danger">not stated</span>}</td>
                <td className="text-fg-muted">{r.ci_method}</td>
                <td className="max-w-64 font-mono text-2xs break-all text-fg-muted">{r.source_ids.join("; ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > CAP && (
        <Button size="sm" variant="ghost" className="self-start" onClick={() => setAll((a) => !a)}>
          {all ? `Show the first ${CAP} rows` : `Show all ${rows.length} rows`}
        </Button>
      )}
    </div>
  );
}
