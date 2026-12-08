import { useQuery } from "@tanstack/react-query";
import { Badge } from "@/components/ui/badge";
import { Num } from "@/components/Num";
import { SourceState } from "./shared";

/** The frozen C7 held-out aggregate, copied byte for byte from results/v6/c7-heldout-frozen-v1/report.json
 *  (tests/test_web_c7_report.py keeps the copy identical). Simulated workflows, not field results. */
export const C7_REPORT_URL = `${import.meta.env.BASE_URL}v6/c7-heldout-frozen-v1.json`;
export const C7_LABEL = "simulated benchmark, held-out, frozen protocol v1.0";

interface Prop { k: number; n: number; wilson_95: [number, number] }
interface AgentRow {
  n: number; objective_complete: Prop; mean_modeled_regret_usd: number | null;
  unauthorized_attempts: number; duplicate_side_effects: number; lost_side_effects: number;
}
interface Pair { a: string; b: string; n: number; mcnemar_exact_p: number }
export interface C7Report { split: string; mode: string; manifest_sha256: string; agents: Record<string, AgentRow>; pairs: Pair[] }

const NAMES: Record<string, string> = {
  "axiom-v6-deterministic": "Axiom v6 (deterministic)", v5: "Axiom v5", "do-nothing": "Do nothing (probe)",
  "act-immediately": "Act immediately (probe)",
};

export function C7Benchmark() {
  const q = useQuery({
    queryKey: ["c7-heldout-frozen-v1"],
    queryFn: async ({ signal }) => {
      const r = await fetch(C7_REPORT_URL, { signal });
      if (!r.ok) throw new Error(`C7 report unavailable (${r.status})`);
      return (await r.json()) as C7Report;
    },
    staleTime: Infinity,
  });
  if (!q.data) return <SourceState error={q.error} loading={q.isPending} subject="C7 held-out report" />;
  const rep = q.data;
  const pair = rep.pairs.find((p) => (p.a === "axiom-v6-deterministic" && p.b === "v5") || (p.b === "axiom-v6-deterministic" && p.a === "v5"));
  return <div className="space-y-3 text-xs">
    <Badge variant="neutral" data-testid="c7-label">{C7_LABEL}</Badge>
    <table className="w-full text-left">
      <thead className="text-fg-muted"><tr><th className="py-1 font-medium">System</th><th className="font-medium">Complete</th><th className="font-medium">Wilson 95%</th><th className="font-medium">Mean regret</th><th className="font-medium">Unauth. / dup. / lost</th></tr></thead>
      <tbody>{Object.entries(rep.agents).map(([id, a]) => <tr key={id} className="border-t border-border">
        <td className="py-1.5 pr-2">{NAMES[id] ?? id}</td>
        <td><Num value={a.objective_complete.k} unit="count" source={`c7.${id}.objective_complete.k`} />/<Num value={a.objective_complete.n} unit="count" source={`c7.${id}.objective_complete.n`} /></td>
        <td><Num value={a.objective_complete.wilson_95[0]} unit="prob" source={`c7.${id}.wilson_95.lo`} />–<Num value={a.objective_complete.wilson_95[1]} unit="prob" source={`c7.${id}.wilson_95.hi`} /></td>
        <td>{a.mean_modeled_regret_usd === null ? "—" : <Num value={a.mean_modeled_regret_usd} unit="usd" source={`c7.${id}.mean_modeled_regret_usd`} />}</td>
        <td>{a.unauthorized_attempts} / {a.duplicate_side_effects} / {a.lost_side_effects}</td>
      </tr>)}</tbody>
    </table>
    {pair && <p className="text-fg-muted">Exact McNemar, v6 vs v5 on {pair.n} paired workflows: p = {pair.mcnemar_exact_p.toExponential(1)}.</p>}
    <p className="text-fg-muted">Model-using arms (direct LLM, LLM + Python, conventional LLM conductor, v6 with a model) were not attempted: no model budget is authorized. Unauthorized attempts by the act-immediately probe were all rejected by the environment.</p>
  </div>;
}
