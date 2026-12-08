import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Cable, Clock3, RotateCcw } from "lucide-react";
import { lazy, Suspense, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { Activity, RecomputeRequest } from "@/api/types";
import type { TwinNode } from "@/components/axiom-scenes/ProjectTwin";
import { useDebounced } from "@/lib/useDebounced";
import { money, pct, useAlpha } from "./data";

const ProjectTwin = lazy(() => import("@/components/axiom-scenes/ProjectTwin"));
const SWITCHGEAR = "SWGR-FAB";
const TRANSFORMER = "XFMR-FAB";
const EXPRESS = "L-XFMR-EXPRESS";

function activityKind(activity: Activity, milestone: string | undefined): TwinNode["kind"] {
  if (activity.id === milestone) return "milestone";
  if (activity.id.startsWith("SUB-")) return "review";
  if (activity.id.includes("SHIP")) return "delivery";
  if (activity.id.includes("INST")) return "install";
  return "equipment";
}

function Range({ title, value, min, max, step, label, disabled, onChange }: {
  title: string; value: number; min: number; max: number; step?: number; label: string;
  disabled?: boolean; onChange: (value: number) => void;
}) {
  return <label className="fx-range"><span>{title}</span><output>{label}</output><input type="range" value={value} min={min} max={max} step={step} disabled={disabled} aria-label={title} aria-valuetext={label} onChange={(event) => onChange(Number(event.target.value))} /></label>;
}

export function Twin() {
  const alpha = useAlpha();
  const [switchgear, setSwitchgear] = useState(0);
  const [transformer, setTransformer] = useState(0);
  const [reliability, setReliability] = useState<number>();
  const [penalty, setPenalty] = useState<number>();
  const [price, setPrice] = useState<number>();
  const [selected, setSelected] = useState(TRANSFORMER);
  const active = alpha.data;
  const project = active?.project;
  const initial = active?.card;
  const defaultTarget = Math.round((initial?.risk.result.minimum ?? 0.90) * 100);
  const defaultPenalty = initial?.ask.result.delay_cost_usd_per_day ?? 0;
  const defaultPrice = project?.levers.find((lever) => lever.id === EXPRESS)?.cost_usd;
  const hasOverrides = switchgear > 0 || transformer > 0 || reliability !== undefined || penalty !== undefined || price !== undefined;
  const body = useMemo<RecomputeRequest>(() => ({
    analyzers: ["diagnose", "recover", "risk", "ask"],
    activity_delays: { [SWITCHGEAR]: switchgear, [TRANSFORMER]: transformer },
    target: reliability === undefined ? undefined : reliability / 100,
    delay_cost: penalty === undefined ? undefined : { usd_per_day: penalty },
    lever_prices: price === undefined ? undefined : { [EXPRESS]: price },
  }), [switchgear, transformer, reliability, penalty, price]);
  const debounced = useDebounced(body, 330);
  const calc = useQuery({ queryKey: ["flagship", "scenario", debounced], enabled: !!active && !active.recorded && hasOverrides && body === debounced, retry: false, staleTime: 60_000,
    placeholderData: keepPreviousData, queryFn: ({ signal }) => api.recompute(debounced, signal) });
  const live = hasOverrides ? calc.data : undefined;
  const waiting = hasOverrides && !active?.recorded && (body !== debounced || calc.isFetching);
  const schedule = live?.diagnose?.result ?? initial?.diagnose.result;
  const base = initial?.diagnose.result;
  const focus = schedule?.milestones[0];
  const nominalPlan = (live?.recover ?? initial?.recover)?.result.best_plan;
  const modeledRisk = (live?.risk ?? initial?.risk)?.result.best_plan;
  const riskReason = (live?.risk ?? initial?.risk)?.reason;
  const ask = (live?.ask ?? initial?.ask)?.result;
  const critical = new Set(focus?.binding_chain.flatMap((constraint) => [constraint.frm, constraint.to]).map((point) => point.replace(/\.[sf]$/, "")));
  const byId = new Map(schedule?.schedule.map((row) => [row.activity_id, row]));
  const baselineFinishes = new Map(base?.schedule.map((row) => [row.activity_id, row.ef]));
  const nodes: TwinNode[] = project?.activities.map((activity) => ({
    id: activity.id, label: activity.name, group: activity.package || "Commissioning",
    kind: activityKind(activity, project.milestones[0]?.activity), critical: critical.has(activity.id),
    start: byId.get(activity.id)?.es, finish: byId.get(activity.id)?.ef, baselineFinish: baselineFinishes.get(activity.id),
  })) ?? [];
  const bindingEdges = new Set(focus?.binding_chain.filter((constraint) => constraint.kind === "precedence")
    .map((constraint) => `${constraint.to.replace(/\.[sf]$/, "")}:${constraint.frm.replace(/\.[sf]$/, "")}`));
  const edges = project?.precedences.map(({ before, after }) => ({ from: before, to: after, binding: bindingEdges.has(`${before}:${after}`) })) ?? [];
  const node = nodes.find((item) => item.id === selected);
  const selectedActivity = project?.activities.find((item) => item.id === selected);
  const fact = project?.facts.find((item) => selectedActivity?.fact_ids?.includes(item.id) && item.source.quote);
  const disabled = !active || active.recorded;
  return <section className="fx-wrap fx-section" id="digital-twin">
    <div className="fx-section-head"><div><p className="fx-eyebrow"><Cable size={15} /> Project Digital Twin</p><h2>See how a delay travels.</h2></div><p>Delay either supplier. Follow the highlighted dependencies to learn which work moves and which work has enough slack to absorb the change.</p></div>
    <div className="fx-lab-layout">
      <div className="fx-lab-visual"><div className="fx-lab-visual-top"><span>Hall 2 energization</span><span>{active?.recorded ? "Recorded baseline" : active ? "Live schedule engine" : "Project Alpha"}</span></div>
        {nodes.length ? <Suspense fallback={<div className="fx-scene-wait">Loading project twin…</div>}><ProjectTwin nodes={nodes} edges={edges} selected={selected} onSelect={setSelected} /></Suspense> : <div className="fx-scene-wait" role="status">{alpha.isError ? "Project schedule unavailable." : "Loading project schedule…"}</div>}
      </div>
      <aside className="fx-lab-controls">
        <div className="fx-lab-title"><div><p className="fx-eyebrow">Scenario controls</p><h3>Supplier delays</h3></div><button className="fx-icon-button" aria-label="Reset scenario" type="button" disabled={!hasOverrides} onClick={() => { setSwitchgear(0); setTransformer(0); setReliability(undefined); setPenalty(undefined); setPrice(undefined); }}><RotateCcw size={17} /></button></div>
        <Range title="Switchgear fabrication" value={switchgear} min={0} max={20} label={`+${switchgear} days`} disabled={disabled} onChange={setSwitchgear} />
        <Range title="Transformer fabrication" value={transformer} min={0} max={20} label={`+${transformer} days`} disabled={disabled} onChange={setTransformer} />
        <details className="fx-control-details"><summary>Recovery assumptions</summary>
          <Range title="Reliability target" value={reliability ?? defaultTarget} min={65} max={99} label={`${reliability ?? defaultTarget}%`} disabled={disabled} onChange={setReliability} />
          <Range title="Delay cost per day" value={penalty ?? defaultPenalty} min={0} max={100000} step={1000} label={money(penalty ?? defaultPenalty)} disabled={disabled} onChange={setPenalty} />
          {defaultPrice != null && <Range title="Transformer express price" value={price ?? defaultPrice} min={10000} max={60000} step={1000} label={money(price ?? defaultPrice)} disabled={disabled} onChange={setPrice} />}
        </details>
        <div className="fx-lab-metric" role="status"><Clock3 size={20} /><div><span>{waiting ? "Recomputing scenario…" : calc.isError && hasOverrides ? "Scenario unavailable · last known schedule" : "Nominal commissioning"}</span><strong>{focus ? `Day ${focus.earliest_day}` : "—"}</strong></div><small>{focus ? `Required day ${focus.required_day}` : ""}</small></div>
        {active?.recorded && <p className="fx-note">The recorded schedule is available. Scenario controls require the live backend.</p>}
        {calc.isError && hasOverrides && <button className="fx-text-link" type="button" onClick={() => { void calc.refetch(); }}>Retry calculation</button>}
      </aside>
    </div>
    <div className="fx-twin-details">
      <div><p className="fx-eyebrow">Selected activity</p><label className="sr-only" htmlFor="twin-activity">Select project activity</label><select id="twin-activity" value={selected} onChange={(event) => setSelected(event.target.value)}>{nodes.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select>
        {node && <p>{node.critical ? "On the binding chain." : "Outside the binding chain."} {node.start != null && node.finish != null ? `Modeled days ${node.start}–${node.finish}.` : ""} {node.baselineFinish != null && node.finish != null && node.finish !== node.baselineFinish ? `Baseline finish was day ${node.baselineFinish}.` : ""}</p>}
        {fact && <details><summary>Baseline source · {fact.source.doc_id}</summary><blockquote>“{fact.source.quote}”</blockquote></details>}
        <details><summary>Direct dependencies</summary><p>Before: {edges.filter((edge) => edge.to === selected).map((edge) => edge.from).join(", ") || "None"}. After: {edges.filter((edge) => edge.from === selected).map((edge) => edge.to).join(", ") || "None"}.</p></details>
      </div>
      <div><p className="fx-eyebrow">Recovery and uncertainty</p><h3>{nominalPlan ? `${money(nominalPlan.cost_usd)} nominal recovery` : "No nominal recovery returned"}</h3><p>{nominalPlan ? `The least-cost nominal recovery finishes on day ${nominalPlan.new_earliest_day}. ` : ""}{modeledRisk?.p_on_time != null ? `The selected fixed reliability plan has ${pct(modeledRisk.p_on_time)} modeled on-time delivery at ${money(modeledRisk.cost_usd)}.` : riskReason}</p>
        {!!nominalPlan?.lever_ids.length && <details><summary>Recovery actions</summary><ul className="fx-recovery-actions">{nominalPlan.lever_ids.map((id) => <li key={id}>{project?.levers.find((lever) => lever.id === id)?.name ?? id}</li>)}</ul></details>}
        {ask?.decision?.choice && <p>Economic policy: <b>{ask.decision.choice.replace("reserve+ask", "reserve and ask")}</b> · {money(ask.decision.value)} expected loss and cost.</p>}
        {ask?.decision?.saving_vs_act != null && ask.decision.saving_vs_act > 0 && <p>{money(ask.decision.saving_vs_act)} less modeled cost and loss than acting immediately.</p>}
        <Link className="fx-text-link" to="/risk-lab">Inspect cost and reliability</Link>
      </div>
    </div>
    <p className="fx-note">Synthetic Project Alpha. The 3D layout groups the backend activities by package. Added days shift nominal durations and modeled outcomes on a temporary copy.</p>
  </section>;
}
