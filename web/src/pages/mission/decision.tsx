import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { BrainCircuit, Clock3, GitCompareArrows } from "lucide-react";
import { useMemo, useState } from "react";
import { recordedResponses } from "@/api/client";
import { mode, useCard } from "@/api/hooks";
import { missions, type Candidate, type SweepCell, type SweepParam } from "@/api/mission";
import type { AskResult, RecomputeRequest, RecomputeResponse } from "@/api/types";
import { Num } from "@/components/Num";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useDebounced } from "@/lib/useDebounced";
import { formatValue } from "@/lib/format";
import { DecisionExperience } from "@/pages/flagship/DecisionExperience";
import { Candidates } from "./candidates";
import { Empty, humanize, missionLink, MissionPicker, Panel, selectClass, SourceState, useMissionSelection, Workspace, WorkLink } from "./shared";

const controls: Record<SweepParam, { label: string; min: number; step: number; range: number }> = {
  day: { label: "Project day", min: 0, step: 1, range: 20 },
  delay_cost_usd_per_day: { label: "Delay penalty (USD / day)", min: 0, step: 100, range: 100000 },
  p_misinterpretation: { label: "Interpretation uncertainty", min: 0, step: 0.01, range: 0.5 },
  consequence_usd: { label: "Consequence (USD)", min: 0, step: 500, range: 500000 },
  model_cost_usd: { label: "Model call cost (USD)", min: 0, step: 0.01, range: 5 },
};
const projectParams: SweepParam[] = ["day", "delay_cost_usd_per_day"];
const vocParams: SweepParam[] = ["p_misinterpretation", "consequence_usd", "model_cost_usd"];
const values = [
  ["value_usd", "Selected expected loss"], ["act_usd", "Act-now expected loss"],
  ["voc_usd", "Value of computation bound"], ["cost_usd", "Model call cost"], ["regret_usd", "Modeled regret"],
] as const;

function Heatmap({ cells, x, y }: { cells: SweepCell[]; x: SweepParam; y: SweepParam }) {
  const [point, setPoint] = useState<SweepCell>();
  const [baseline, setBaseline] = useState<SweepCell>();
  const [previous, setPrevious] = useState<SweepCell>();
  const active = cells.find((c) => c.x === point?.x && c.y === point?.y) ?? cells[0];
  const compareTo = baseline ?? previous;
  const xs = [...new Set(cells.map((c) => c.x))].sort((a, b) => a - b);
  const ys = [...new Set(cells.map((c) => c.y))].sort((a, b) => b - a);
  const kind = (c: SweepCell) => c.candidates?.find((a) => a.id === c.choice)?.kind ?? c.choice;
  const labels = [...new Set(cells.map(kind))];
  const index = new Map(cells.map((c) => [c.x + ":" + c.y, c]));
  if (!active) return <Empty title="No sweep cells returned">Change the axes or fixed inputs to request another sweep.</Empty>;
  return <div className="space-y-3">
    <div className="flex flex-wrap gap-2 text-xs" aria-label="Action legend">
      {labels.map((label, i) => <span key={label} className="inline-flex items-center gap-1.5 rounded border border-border bg-bg px-2 py-1">
        <span aria-hidden className="size-2.5 rounded-sm" style={{ background: "var(--series-" + (i % 8 + 1) + ")" }} /><b>{i + 1}</b><span className="capitalize">{humanize(label)}</span>
      </span>)}
    </div>
    <div className="max-h-[27rem] overflow-auto rounded-lg border border-border" role="region" aria-label="Decision boundary heatmap" tabIndex={0}>
      <table className="border-separate border-spacing-1 text-xs">
        <thead><tr><th className="px-2 text-left text-2xs text-fg-muted">{controls[y].label} / {controls[x].label}</th>{xs.map((v) => <th className="min-w-9 px-1 font-medium" key={v}>{formatValue(v, "none")}</th>)}</tr></thead>
        <tbody>{ys.map((vy) => <tr key={vy}><th scope="row" className="px-2 text-right font-medium">{formatValue(vy, "none")}</th>
          {xs.map((vx) => {
            const cell = index.get(vx + ":" + vy);
            const category = cell ? labels.indexOf(kind(cell)) : -1;
            return <td key={vx}>{cell && <button type="button" onClick={() => { setPrevious(active); setPoint(cell); }}
              aria-pressed={cell === active} aria-label={controls[x].label + " " + vx + ", " + controls[y].label + " " + vy + ", " + humanize(kind(cell))}
              className="size-8 rounded border-b-[3px] border-solid bg-surface-2 font-mono text-fg aria-pressed:outline-2 aria-pressed:outline-accent"
              style={{ borderBottomColor: "var(--series-" + (category % 8 + 1) + ")" }}>{category + 1}</button>}</td>;
          })}</tr>)}</tbody>
      </table>
    </div>
    <div className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-border bg-bg p-3" aria-live="polite">
      <div className="space-y-1">
        <p className="text-xs font-medium text-fg-muted">{controls[x].label} {active.x} · {controls[y].label} {active.y}</p>
        <p className="font-semibold capitalize">{humanize(kind(active))}</p>
        {active.rationale && <p className="text-xs text-fg-muted">{active.rationale}</p>}
        {compareTo && <p className="text-xs text-fg-muted">Compared with {humanize(kind(compareTo))} at ({compareTo.x}, {compareTo.y}).</p>}
        <dl className="mt-2 grid gap-x-4 gap-y-1 text-xs sm:grid-cols-2">
          {values.map(([key, label]) => {
            const now = active[key];
            const then = compareTo?.[key];
            if (now == null) return null;
            return <div key={key}><dt className="text-fg-muted">{label}</dt><dd><Num value={now} unit="usd" source={"sweep.cells." + key} />
              {then != null && <span className="ml-1 text-fg-muted">Δ <Num value={now - then} unit="usd" source={"difference in sweep.cells." + key} /></span>}</dd></div>;
          })}
        </dl>
      </div>
      <div className="flex gap-1.5"><Button size="sm" variant="outline" onClick={() => setBaseline(active)}><GitCompareArrows /> Pin comparison</Button>
        {baseline && <Button size="sm" variant="ghost" onClick={() => setBaseline(undefined)}>Clear pin</Button>}</div>
    </div>
    {!!active.candidates?.length && <Candidates candidates={active.candidates} chosen={active.choice} previous={compareTo?.candidates} />}
  </div>;
}

function LegacyComparison({ result, after }: { result: AskResult; after?: AskResult }) {
  const active = after ?? result;
  const data = active.comparison ?? [];
  return <div className="space-y-3">
    {active.needs_human_reason && <Empty title="Decision requires human review" danger>{active.needs_human_reason}</Empty>}
    {after && <p className="rounded-md border border-border bg-bg px-3 py-2 text-sm">
      Baseline choice <strong>{result.decision?.choice ?? "Unavailable"}</strong> · Scenario choice <strong>{active.decision?.choice ?? "Unavailable"}</strong>
    </p>}
    {data.length > 0 ? <div className="overflow-auto" tabIndex={0} role="region" aria-label="Policy comparison">
      <table className="mission-table min-w-[29rem]">
        <thead><tr><th>Policy</th><th>Expected loss</th>{after && <th>Δ from baseline</th>}<th>Reason</th></tr></thead>
        <tbody>{data.map((item, i) => {
          const before = after ? result.comparison?.find((x) => x.option === item.option)?.value : undefined;
          return <tr key={i} className={item.chosen ? "bg-accent-soft" : undefined}>
            <th scope="row" className="capitalize">{humanize(item.option)}{item.chosen && <Badge variant="accent" className="ml-1">Selected</Badge>}</th>
            <td><Num value={item.value} unit="usd" source="ask.result.comparison.value" /></td>
            {after && <td><Num value={before === undefined ? undefined : item.value - before} unit="usd" source="scenario vs baseline ask.result.comparison.value" /></td>}
            <td>{item.detail}</td>
          </tr>;
        })}</tbody>
      </table>
    </div> : <Empty title="No policy values returned" />}
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg-muted">
      <span>Savings vs acting now <Num value={active.decision?.saving_vs_act} unit="usd" source="ask.result.decision.saving_vs_act" /></span>
      <span>Delay loss rate <Num value={active.delay_cost_usd_per_day} unit="usd" source="ask.result.delay_cost_usd_per_day" /> / day</span>
    </div>
  </div>;
}

export default function DecisionIntelligence() {
  const selection = useMissionSelection();
  const { id, mission } = selection;
  const card = useCard();
  const ask = card.data?.ask?.result;
  const [kind, setKind] = useState<"project" | "voc">("project");
  const [x, setX] = useState<SweepParam>("day");
  const [y, setY] = useState<SweepParam>("delay_cost_usd_per_day");
  const [fixed, setFixed] = useState<Partial<Record<SweepParam, number>>>({});
  const [scenario, setScenario] = useState("");
  const parameters = kind === "project" ? projectParams : vocParams;
  const defined = useMemo(() => Object.fromEntries(Object.entries(fixed)
    .filter(([k]) => parameters.includes(k as SweepParam))
    .map(([k, v]) => k === x || k === y ? [k + "_range", [controls[k].min, v]] : [k, v])), [parameters, fixed, x, y]);
  const input = JSON.stringify(defined);
  const debounced = useDebounced(input, 350);
  const sweep = useQuery({
    queryKey: [mode(), "v6", "sweep", x, y, debounced],
    queryFn: ({ signal }) => missions.sweep(x, y, JSON.parse(debounced), signal), retry: false, placeholderData: keepPreviousData,
  });
  const decision = useQuery({
    queryKey: [mode(), "v6", "decision", id],
    queryFn: ({ signal }) => missions.decision(id, signal), enabled: !!id, retry: false,
    refetchInterval: mode() === "live" ? 5000 : false,
  });
  const recorded = useQuery({
    queryKey: ["replay", "decision", "recompute"],
    queryFn: () => recordedResponses<RecomputeResponse>("/api/recompute"),
    enabled: mode() === "replay",
  });
  const after = recorded.data?.find((entry) => JSON.stringify(entry.body) === scenario)?.response.ask?.result;
  const optionList = ask?.expiring ?? [];
  const candidates: Candidate[] | undefined = mission?.next_actions;
  return <Workspace title="Decision Intelligence" description="Explore decision boundaries and compare the expected cost of acting, asking, reserving, or waiting." icon={BrainCircuit} actions={<MissionPicker selection={selection} />}>
    <DecisionExperience embedded />
    {(id || mission) && <Panel title="Latest mission decision" detail="Candidate estimates and hard admissibility rules.">
      <SourceState subject="Mission decision" error={decision.error} loading={decision.isPending && !mission} />
      <Candidates decision={decision.data ?? mission?.last_decision} candidates={decision.data?.candidates ?? mission?.last_decision?.candidates ?? candidates} />
    </Panel>}
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_19rem]">
      <Panel title="Decision boundaries" detail="Modeled policy choices across two backend inputs." action={
        <div className="flex flex-wrap gap-2 text-xs">
          <label className="flex items-center gap-1">Policy <select aria-label="Sweep policy" value={kind} className={selectClass}
            onChange={(e) => {
              const next = e.target.value === "voc" ? "voc" : "project";
              const axes = next === "voc" ? vocParams : projectParams;
              setKind(next); setX(axes[0]); setY(axes[1]); setFixed({});
            }}><option value="project">Project action</option><option value="voc">Model invocation</option></select></label>
          <label className="flex items-center gap-1">X <select aria-label="Horizontal sweep axis" value={x} onChange={(e) => setX(e.target.value as SweepParam)} className={selectClass}>{parameters.filter((p) => p !== y).map((p) => <option key={p} value={p}>{controls[p].label}</option>)}</select></label>
          <label className="flex items-center gap-1">Y <select aria-label="Vertical sweep axis" value={y} onChange={(e) => setY(e.target.value as SweepParam)} className={selectClass}>{parameters.filter((p) => p !== x).map((p) => <option key={p} value={p}>{controls[p].label}</option>)}</select></label>
        </div>}>
        {(input !== debounced || sweep.isPlaceholderData) && <p role="status" className="mb-2 text-xs text-fg-muted">Updating sweep inputs. Displayed values are from the previous response.</p>}
        <SourceState subject="Decision sweep" error={sweep.error} loading={sweep.isPending} onRetry={() => void sweep.refetch()} />
        {sweep.data && sweep.data.param_x === x && sweep.data.param_y === y && <>
          <p className="mb-3 text-xs text-fg-muted">{sweep.data.label} · {sweep.data.method}</p>
          <Heatmap key={x + ":" + y} cells={sweep.data.cells} x={x} y={y} />
        </>}
      </Panel>
      <Panel title="Counterfactual inputs" detail="An axis slider sets the upper endpoint. Other sliders set fixed inputs." action={
        <Button size="sm" variant="ghost" disabled={!Object.keys(fixed).length} onClick={() => setFixed({})}>Reset</Button>}>
        <div className="space-y-3">
          {parameters.map((param) => {
            const { label, range, min, step } = controls[param];
            const axis = param === x || param === y;
            const selected = fixed[param];
            const prior = param === "delay_cost_usd_per_day" ? ask?.delay_cost_usd_per_day ?? undefined : undefined;
            const max = Math.max(range, (prior ?? 0) * 2);
            return <label key={param} className="block space-y-1 text-xs font-medium">
              <span className="flex items-baseline justify-between gap-2">{label}<span className="font-mono font-normal text-fg-muted">{selected ?? "Backend default"}</span></span>
              <input className="w-full accent-accent" type="range" min={axis ? min + step : min} max={max} step={step} value={selected ?? (axis ? max : prior ?? min)}
                onChange={(e) => setFixed((prev) => ({ ...prev, [param]: Number(e.target.value) }))} />
            </label>;
          })}
          <p className="text-xs text-fg-muted">Changes are sent after you pause. Supplier response times and contact costs come from the project.</p>
        </div>
      </Panel>
    </div>
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_19rem]">
      <Panel title="Project policy comparison" detail="Modeled expected loss from the project’s value-of-information analysis."
        action={!!recorded.data?.length && <label className="flex items-center gap-2 text-xs">Scenario
          <select aria-label="Scenario" value={scenario} onChange={(e) => setScenario(e.target.value)} className={selectClass}>
            <option value="">Recorded baseline</option>
            {recorded.data.map(({ body }, i) => {
              const b = body as RecomputeRequest;
              return <option key={i} value={JSON.stringify(body)}>{b.deadline_day !== undefined ? "Deadline day " + b.deadline_day : b.target !== undefined ? "Target " + formatValue(b.target, "prob", 0) + " with lever overrides" : "Recorded scenario " + (i + 1)}</option>;
            })}
          </select></label>}>
        {ask ? <LegacyComparison result={ask} after={after} /> : <SourceState subject="Project policy" error={card.error} loading={card.isPending} />}
      </Panel>
      <Panel title="Expiring options" detail="Project option deadlines and prices.">
        {optionList.length ? <ul className="space-y-2">{optionList.map((option) => <li key={option.lever_id} className="rounded-lg border border-border bg-bg p-3">
          <p className="flex items-start gap-1.5 text-xs font-semibold"><Clock3 className="mt-px size-3.5 shrink-0 text-warning" aria-hidden /> {option.name}</p>
          <p className="mt-1 text-xs text-fg-muted"><Num value={option.days_left} unit="days" source="ask.result.expiring.days_left" /> left · <Num value={option.price_now} unit="usd" source="ask.result.expiring.price_now" /></p>
          {option.reservation_cost_usd != null && <p className="mt-1 text-xs">Hold for <Num value={option.hold_days} unit="days" source="ask.result.expiring.hold_days" /> · <Num value={option.reservation_cost_usd} unit="usd" source="ask.result.expiring.reservation_cost_usd" /></p>}
        </li>)}</ul> : <Empty title="No expiring options reported" />}
      </Panel>
    </div>
    <WorkLink to={missionLink("/missions", id)}>Open Mission Control</WorkLink>
  </Workspace>;
}
