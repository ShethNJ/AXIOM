import { useQuery } from "@tanstack/react-query";
import { FlaskConical, RotateCcw } from "lucide-react";
import { useState } from "react";
import { api, canonicalJson, recordedPosts } from "@/api/client";
import { isReplay } from "@/api/config";
import { mode, useCard, useProject } from "@/api/hooks";
import type { RecomputeRequest, RiskEstimate, RiskResult } from "@/api/types";
import { FrontierChart, type FrontierHighlight } from "@/components/charts/FrontierChart";
import { Num } from "@/components/Num";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { formatValue } from "@/lib/format";
import { Empty, Metric, Metrics, Panel, selectClass, SourceState, Workspace, WorkLink } from "./shared";

const source = "card.risk.result";
const recordedPath = "/api/recompute";

function riskHighlights(risk: RiskResult): FrontierHighlight[] {
  const deterministic = risk.deterministic_plan;
  return [
    ...(deterministic && deterministic.cost_usd !== undefined ? [{
      key: "deterministic", label: "Deterministic recovery", kind: "deterministic" as const,
      cost_usd: deterministic.cost_usd, p_on_time: deterministic.p_on_time,
      lo: deterministic.p_on_time_ci95?.[0], hi: deterministic.p_on_time_ci95?.[1], lever_ids: deterministic.lever_ids ?? [],
      source: source + ".deterministic_plan",
    }] : []),
    ...(risk.chance?.claims ?? []).map((claim) => ({
      key: "claim-" + claim.rank, label: "Validation · " + claim.verdict, kind: claim.passed ? "accepted" as const : "rejected" as const,
      cost_usd: claim.cost_usd, p_on_time: claim.validation.p_hat, lo: claim.validation.lcb,
      lever_ids: claim.lever_ids, source: source + ".chance.claims." + claim.rank,
    })),
  ];
}

function Quantiles({ nominal, recovery }: { nominal?: RiskEstimate; recovery?: RiskEstimate | null }) {
  const rows = [{ label: "Nominal schedule", data: nominal, key: "nominal" }, { label: "Deterministic recovery", data: recovery, key: "deterministic_plan" }]
    .filter((r) => r.data?.p50_day !== undefined || r.data?.p90_day !== undefined);
  if (!rows.length) return <Empty title="No completion quantiles returned" />;
  const points = rows.flatMap((r) => [r.data?.p50_day, r.data?.p90_day].filter((v): v is number => typeof v === "number"));
  const lo = Math.min(...points);
  const hi = Math.max(...points);
  const x = (day: number) => (hi === lo ? 50 : 5 + (day - lo) / (hi - lo) * 90) + "%";
  return <div className="space-y-4">
    <div className="flex gap-4 text-xs text-fg-muted"><span>● Median finish</span><span>◆ Upper-tail finish (P90)</span></div>
    {rows.map(({ label, data, key }) => <div className="space-y-1" key={key}>
      <p className="text-xs font-medium">{label}</p>
      <div className="mission-grid relative h-8 rounded border border-border bg-bg" aria-hidden>
        {data?.p50_day !== undefined && data.p90_day !== undefined && <div className="absolute top-1/2 h-px bg-chart-neutral" style={{ left: x(data.p50_day), right: "calc(100% - " + x(data.p90_day) + ")" }} />}
        {data?.p50_day !== undefined && <div className="absolute top-1/2 size-2.5 -translate-1/2 rounded-full bg-chart-neutral" style={{ left: x(data.p50_day) }} />}
        {data?.p90_day !== undefined && <div className="absolute top-1/2 size-2.5 -translate-1/2 rotate-45 bg-chart-accent" style={{ left: x(data.p90_day) }} />}
      </div>
      <div className="flex flex-wrap justify-between gap-2 text-xs text-fg-muted">
        <span>Median <Num value={data?.p50_day} unit="day" source={source + "." + key + ".p50_day"} /></span>
        <span>P90 <Num value={data?.p90_day} unit="day" source={source + "." + key + ".p90_day"} /></span>
      </div>
    </div>)}
    <p className="text-xs text-fg-muted">Shown as reported quantiles. A full completion-date histogram is unavailable in the risk response.</p>
  </div>;
}

export default function RiskLab() {
  const card = useCard();
  const project = useProject();
  const baseline = card.data?.risk?.result;
  const replay = isReplay();
  const [body, setBody] = useState<RecomputeRequest>({});
  const [budget, setBudget] = useState("");
  const [applied, setApplied] = useState<RecomputeRequest>({});
  const selection = canonicalJson(applied);
  const changed = selection !== "{}";
  const presets = useQuery({
    queryKey: ["replay", "risk", "recompute-inputs"], queryFn: async () => await recordedPosts(recordedPath) as RecomputeRequest[], enabled: replay,
  });
  const result = useQuery({
    queryKey: [mode(), "risk-lab", "recompute", selection], queryFn: ({ signal }) => api.recompute(applied, signal),
    enabled: changed, retry: false,
  });
  const current = changed ? result.data?.risk?.result : baseline;
  const cap = budget === "" ? undefined : Number(budget);
  const frontier = (current?.frontier ?? []).filter((p) => cap === undefined || p.cost_usd <= cap);
  const highlights = current ? riskHighlights(current).filter((p) => cap === undefined || p.cost_usd <= cap) : [];
  const accepted = current?.chance?.accepted;
  return <Workspace title="Risk & Optimization Lab" description="Compare cost and modeled reliability, test scenario constraints, and inspect the bounds behind each accepted plan." icon={FlaskConical}>
    <Metrics>
      <Metric label="Nominal on-time chance" detail="Modeled"><Num value={current?.nominal?.p_on_time} unit="prob" source={source + ".nominal.p_on_time"} /></Metric>
      <Metric label="Reliability target" detail="Scenario policy"><Num value={current?.chance?.minimum ?? current?.minimum} unit="prob" source={source + ".chance.minimum"} /></Metric>
      <Metric label="Accepted lower bound" detail="Fresh-sample validation"><Num value={accepted?.validation.lcb} unit="prob" source={source + ".chance.accepted.validation.lcb"} /></Metric>
      <Metric label="Accepted recovery cost" detail="Modeled intervention cost"><Num value={accepted?.cost_usd} unit="usd" source={source + ".chance.accepted.cost_usd"} /></Metric>
    </Metrics>
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_19rem]">
      <Panel title="Cost–reliability frontier" detail={changed ? "Recomputed scenario · modeled results" : "Project baseline · modeled results"} action={current?.chance && <Badge variant={accepted ? "success" : "neutral"}>{current.chance.status.replaceAll("_", " ")}</Badge>}>
        <SourceState subject={changed ? "Scenario result" : "Risk analysis"} error={changed ? result.error : card.error} loading={changed ? result.isPending : card.isPending} />
        {current && <>
          {frontier.length || highlights.length ? <div className="overflow-auto">
            <FrontierChart frontier={frontier} highlights={highlights} compact showHighlightLabels={false} height={228} project={project.data} target={current.chance?.minimum ?? current.minimum} source={source + ".frontier"} />
          </div> : <Empty title="No frontier points in this view">Check the budget filter or choose a different scenario.</Empty>}
          {current.chance?.reason && <p className="mt-3 rounded-md bg-surface-2 p-2 text-xs">{current.chance.reason}</p>}
          {!!result.data?.applied?.length && <details className="mt-3 text-xs"><summary className="cursor-pointer font-medium">Applied scenario changes</summary>
            <ul className="mt-2 list-disc pl-4 text-fg-muted">{result.data.applied.map((a, i) => <li key={i}>{a}</li>)}</ul>
          </details>}
        </>}
        {result.data?.risk?.needs_human && <Empty title="Risk analysis requires review" danger>{result.data.risk.reason}</Empty>}
      </Panel>
      <Panel title="Scenario controls" detail="Adjust assumptions and compare intervention availability.">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); setApplied(body); }}>
          {replay ? <label className="block space-y-1 text-xs font-medium">
            <span>Recorded scenario</span>
            <select value={selection} className={selectClass + " block w-full"} onChange={(e) => setApplied(JSON.parse(e.target.value) as RecomputeRequest)}>
              <option value="{}">Project baseline</option>
              {presets.data?.map((b, i) => <option value={canonicalJson(b)} key={i}>{b.deadline_day !== undefined ? "Deadline day " + b.deadline_day
                : b.target !== undefined ? "Target " + formatValue(b.target, "prob", 0) + " with lever overrides" : "Recorded run " + (i + 1)}</option>)}
            </select>
          </label> : <>
            <label className="block space-y-1 text-xs font-medium"><span>Deadline (project day)</span>
              <Input type="number" step={1} value={body.deadline_day ?? baseline?.required_day ?? ""}
                onChange={(e) => setBody((b) => ({ ...b, deadline_day: e.target.value === "" ? undefined : Number(e.target.value) }))} />
            </label>
            <label className="block space-y-1 text-xs font-medium"><span>Reliability target (%)</span>
              <Input type="number" min={1} max={99.99} step="any" value={body.target === undefined ? baseline?.minimum === undefined ? "" : baseline.minimum * 100 : body.target * 100}
                onChange={(e) => setBody((b) => ({ ...b, target: e.target.value === "" ? undefined : Number(e.target.value) / 100 }))} />
            </label>
          </>}
          <label className="block space-y-1 text-xs font-medium"><span>View plans within budget (USD)</span>
            <Input type="number" min={0} step="any" placeholder="All costs" value={budget} onChange={(e) => setBudget(e.target.value)} />
          </label>
          <p className="text-xs text-fg-muted">The budget filters plotted plans. Validation reflects the solver’s original candidate set.</p>
          {!replay && <fieldset className="space-y-1.5">
            <legend className="mb-1 text-xs font-medium">Available interventions</legend>
            {project.data?.levers.map((l) => <label key={l.id} className="flex items-start gap-2 text-xs">
              <input className="mt-0.5 accent-accent" type="checkbox" checked={!body.levers_off?.includes(l.id)} onChange={(e) =>
                setBody((b) => ({ ...b, levers_off: e.target.checked ? b.levers_off?.filter((id) => id !== l.id) : [...(b.levers_off ?? []), l.id] }))} />
              {l.name}
            </label>)}
          </fieldset>}
          <div className="flex flex-wrap gap-2">
            {!replay && <Button type="submit" size="sm" variant="accent" disabled={result.isFetching}>Recompute</Button>}
            <Button type="button" size="sm" variant="outline" onClick={() => { setBody({}); setBudget(""); setApplied({}); }}><RotateCcw /> Reset</Button>
          </div>
        </form>
      </Panel>
    </div>
    <div className="grid items-start gap-4 xl:grid-cols-2">
      <Panel title="Completion date distribution" detail="Modeled finish-day quantiles for comparable schedules.">
        <Quantiles nominal={current?.nominal} recovery={current?.deterministic_plan} />
      </Panel>
      <Panel title="Validation results" detail="Each claim includes its fresh-sample point estimate and one-sided lower bound.">
        {current?.chance?.claims.length ? <div className="overflow-auto" tabIndex={0} role="region" aria-label="Validation comparison">
          <table className="mission-table"><thead><tr><th>Claim</th><th>Cost</th><th>On time</th><th>Lower bound</th></tr></thead>
            <tbody>{current.chance.claims.map((c) => <tr key={c.rank}>
              <th scope="row" className={c.passed ? "text-success" : "text-danger"}>{c.verdict}</th>
              <td><Num value={c.cost_usd} unit="usd" source={source + ".chance.claims.cost_usd"} /></td>
              <td><Num value={c.validation.p_hat} unit="prob" source={source + ".chance.claims.validation.p_hat"} /></td>
              <td><Num value={c.validation.lcb} unit="prob" source={source + ".chance.claims.validation.lcb"} /></td>
            </tr>)}</tbody>
          </table>
        </div> : <Empty title="No validation claims returned" />}
      </Panel>
    </div>
    <WorkLink to="/judge">Open detailed project scenario controls</WorkLink>
  </Workspace>;
}
