import { Num } from "@/components/Num";
import { Badge } from "@/components/ui/badge";
import type { Candidate, DecisionRecord, Estimate } from "@/api/mission";
import { Empty, humanize, Raw } from "./shared";

const values = [
  ["expected_loss_usd", "Expected loss"],
  ["value_of_information_usd", "VOI"],
  ["value_of_computation_usd", "VOC"],
  ["direct_cost_usd", "Direct cost"],
  ["latency_days", "Latency"],
] as const;

function EstimateCell({ estimate, path, latency }: { estimate?: Estimate | null; path: string; latency: boolean }) {
  const unit = latency ? "days" : "usd";
  return <>
    <Num value={estimate?.value} unit={unit} source={path} />
    {estimate && <div className="text-2xs text-fg-muted" title={estimate.note}>
      {estimate.source}{estimate.n > 0 && <> · n=<Num value={estimate.n} unit="count" source={path + ".n"} /></>}
      {estimate.lo != null && estimate.hi != null &&
        <div><Num value={estimate.lo} unit={unit} source={path + ".lo"} />–<Num value={estimate.hi} unit={unit} source={path + ".hi"} /></div>}
    </div>}
  </>;
}

export function Candidates({ decision, candidates = decision?.candidates ?? [], chosen = decision?.chosen, previous }: {
  decision?: DecisionRecord | null; candidates?: Candidate[]; chosen?: string; previous?: Candidate[];
}) {
  if (!candidates.length) return <Empty title="No candidate actions recorded">The controller publishes candidates when it evaluates the next action.</Empty>;
  return <div className="space-y-3">
    {decision && <div className="space-y-1 rounded-lg border border-border bg-bg p-3 text-sm">
      <p className="font-medium capitalize">{humanize(decision.method)}</p><p className="break-words text-fg-muted">{decision.rationale}</p>
      {!!decision.assumptions.length && <ul className="list-disc pl-4 text-xs text-fg-muted">{decision.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>}
    </div>}
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Candidate comparison">
      <table className="mission-table min-w-[40rem]">
        <thead><tr><th>Action</th>{values.map(([key, label]) => <th key={key}>{label}</th>)}<th>Admissibility</th></tr></thead>
        <tbody>{candidates.map((c) => <tr key={c.id} className={c.id === chosen ? "bg-accent-soft" : undefined}>
          <th scope="row">
            <span className="block capitalize">{humanize(c.kind)}</span>{c.target && <span className="block break-all text-xs font-normal text-fg-muted">{c.target}</span>}
            {c.id === chosen && <Badge variant="accent">Selected</Badge>}
            {!!Object.keys(c.params).length && <details className="mt-1 text-xs font-normal"><summary className="cursor-pointer">Parameters</summary><Raw value={c.params} /></details>}
          </th>
          {values.map(([key]) => {
            const path = "decision.candidates." + c.id + "." + key;
            const before = previous?.find((p) => p.id === c.id || (p.kind === c.kind && p.target === c.target))?.[key]?.value;
            const after = c[key]?.value;
            const delta = before == null || after == null ? null : after - before;
            return <td key={key} className="whitespace-nowrap">
              <EstimateCell estimate={c[key]} path={path} latency={key === "latency_days"} />
              {delta !== null && <p className="text-2xs text-fg-muted">Δ {delta > 0 ? "+" : ""}<Num value={delta} unit={key === "latency_days" ? "days" : "usd"} source={path + " difference from comparison point"} /></p>}
            </td>;
          })}
          <td><span className={c.admissible ? "text-success" : "text-danger"}>{c.admissible ? "Admissible" : "Blocked"}</span>
            {c.requires_approval && <span className="block text-xs">Human approval required</span>}
            {c.inadmissible_reasons.map((r, i) => <span key={i} className="block text-xs text-fg-muted">{r}</span>)}
          </td>
        </tr>)}</tbody>
      </table>
    </div>
  </div>;
}
