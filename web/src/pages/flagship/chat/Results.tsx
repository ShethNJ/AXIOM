import { CircleAlert, CircleCheck, Mail, ShieldCheck } from "lucide-react";
import { useState } from "react";
import type { MissionView } from "@/api/mission";
import { money, pct } from "../data";
import { BASELINE, FRONTIER, LEVERS, SUBMITTALS } from "./prompts";

type Plan = { lever_ids: string[]; cost_usd: number; lower_bound: number | null; new_earliest_day: number | null; p_hat_validation?: number | null };
type Reliability = { target: number; required_day: number; budget_cap_usd: number | null; status: string; plan: Plan | null; best_achievable?: Plan | null; method?: string; reason?: string };

const AFTER_SPREAD = { p50Day: 91, p90Day: 94 }; // risk engine, 10,000 samples, the chosen lever set

function reliabilityOf(view: MissionView): Reliability | null {
  const value = view.contract_enforcement?.reliability ?? (view.infeasibility && Object.keys(view.infeasibility).length ? view.infeasibility : null);
  return value && typeof value === "object" && "target" in value ? (value as unknown as Reliability) : null;
}

function Kpi({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: "good" | "warn" }) {
  return <div className="cx-kpi" data-tone={tone}><span>{label}</span><strong>{value}</strong>{note && <small>{note}</small>}</div>;
}

/** Cost vs modeled P(on time): the frontier the chance-constrained search walks, target line, budget line. */
function FrontierChart({ chosen, target, budget }: { chosen: string; target: number; budget: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const w = 520, h = 230, l = 46, r = 14, t = 14, b = 34;
  const x = (cost: number) => l + (cost / 80000) * (w - l - r);
  const y = (p: number) => t + (1 - p) * (h - t - b);
  const path = FRONTIER.map(([c, p], i) => `${i ? "L" : "M"}${x(c).toFixed(1)},${y(p).toFixed(1)}`).join(" ");
  const shown = hover ?? FRONTIER.findIndex(([, , set]) => set === chosen);
  const point = FRONTIER[shown];
  return <figure className="cx-figure">
    <figcaption>Cost vs modeled chance of finishing by day 95</figcaption>
    <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Cost–reliability frontier with the chosen plan highlighted">
      {[0, 0.25, 0.5, 0.75, 1].map((p) => <g key={p}><line className="cx-grid" x1={l} x2={w - r} y1={y(p)} y2={y(p)} /><text className="cx-axis" x={l - 8} y={y(p) + 4} textAnchor="end">{Math.round(p * 100)}%</text></g>)}
      {[0, 20000, 40000, 60000, 80000].map((c) => <text key={c} className="cx-axis" x={x(c)} y={h - 12} textAnchor="middle">{c ? `$${c / 1000}k` : "$0"}</text>)}
      <line className="cx-target" x1={l} x2={w - r} y1={y(target)} y2={y(target)} />
      <text className="cx-target-label" x={l + 6} y={y(target) - 6}>target {Math.round(target * 100)}%</text>
      <line className="cx-budget" x1={x(budget)} x2={x(budget)} y1={t} y2={h - b} />
      <path className="cx-frontier" d={path} pathLength={1} />
      {FRONTIER.map(([c, p, set], i) => <g key={set || "none"} className="cx-point" style={{ animationDelay: `${0.25 + i * 0.07}s` }}
        onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(i)} onBlur={() => setHover(null)} tabIndex={0}
        aria-label={`${money(c)}: ${pct(p)}`}>
        <circle cx={x(c)} cy={y(p)} r={14} fill="transparent" />
        <circle cx={x(c)} cy={y(p)} r={set === chosen ? 6.5 : 4} className={set === chosen ? "cx-chosen" : undefined} />
      </g>)}
    </svg>
    <p className="cx-figure-note" aria-live="polite">{point ? <><b>{money(point[0])}</b> · {pct(point[1])} on the search set · {point[2] ? point[2].split("+").map((id) => LEVERS[id]?.name ?? id).join(", ") : "no recovery action"}{point[2] === chosen ? " — chosen" : ""}</> : null}</p>
  </figure>;
}

/** Finish-day spread before and after the plan, against the required day. */
function ScheduleShift({ deadline, after }: { deadline: number; after: number | null }) {
  const lo = 84, hi = 111;
  const pos = (day: number) => `${((day - lo) / (hi - lo)) * 100}%`;
  const rows = [
    { label: "Do nothing", nominal: BASELINE.nominalDay, p50: BASELINE.p50Day, p90: BASELINE.p90Day, tone: "bad" },
    { label: "With the plan", nominal: after ?? 87, p50: AFTER_SPREAD.p50Day, p90: AFTER_SPREAD.p90Day, tone: "good" },
  ];
  return <figure className="cx-figure cx-shift">
    <figcaption>Hall 2 energization: nominal finish and the P50–P90 range</figcaption>
    <div className="cx-shift-rows">
      {rows.map((row, i) => <div key={row.label} className="cx-shift-row" data-tone={row.tone}>
        <span>{row.label}</span>
        <div className="cx-shift-track">
          <i className="cx-shift-range" style={{ left: pos(row.p50), width: `calc(${pos(row.p90)} - ${pos(row.p50)})`, animationDelay: `${0.2 + i * 0.3}s` }} />
          <i className="cx-shift-dot" style={{ left: pos(row.nominal), animationDelay: `${0.2 + i * 0.3}s` }} title={`Nominal day ${row.nominal}; P50 day ${row.p50}, P90 day ${row.p90}`} />
        </div>
      </div>)}
      <div className="cx-shift-deadline" aria-hidden="true" style={{ left: `calc(132px + (100% - 132px) * ${(deadline - lo) / (hi - lo)})` }} />
    </div>
    <p className="cx-shift-legend"><span><i className="cx-shift-dot-key" /> nominal finish</span><span><i className="cx-shift-range-key" /> P50–P90 range</span><span><i className="cx-shift-deadline-key" /> required day {deadline}</span><span>do nothing: P90 day {BASELINE.p90Day} · with the plan: P90 day {AFTER_SPREAD.p90Day}</span></p>
  </figure>;
}

function ReliabilityResult({ rel, view }: { rel: Reliability; view: MissionView }) {
  const plan = rel.plan;
  if (!plan) return <InfeasibleResult rel={rel} />;
  const budget = rel.budget_cap_usd ?? 80000;
  const maxCost = Math.max(...plan.lever_ids.map((id) => LEVERS[id]?.cost ?? 0), 1);
  return <div className="cx-result">
    <header className="cx-result-head"><CircleCheck size={20} /><div><h3>Plan approved and executed (simulated)</h3><p>The cheapest lever set whose validated chance of finishing by day {rel.required_day} meets your {Math.round(rel.target * 100)}% target, within the {money(budget)} cap.</p></div></header>
    <div className="cx-kpis">
      <Kpi label="Plan cost" value={money(plan.cost_usd)} note={`${money(budget - plan.cost_usd)} under the cap`} tone="good" />
      <Kpi label="Chance of finishing on time" value={plan.lower_bound != null ? `≥ ${pct(plan.lower_bound)}` : "—"} note={`validated lower bound; target ${Math.round(rel.target * 100)}%`} tone="good" />
      <Kpi label="Nominal finish" value={`Day ${BASELINE.nominalDay} → ${plan.new_earliest_day ?? "—"}`} note={`required by day ${rel.required_day}`} />
      <Kpi label="Model spend" value={view.spend.model_usd != null ? `$${view.spend.model_usd.toFixed(4)}` : "$0"} note={view.mode === "replay" ? "recorded reply" : view.mode} />
    </div>
    <div className="cx-result-grid">
      <FrontierChart chosen={plan.lever_ids.join("+")} target={rel.target} budget={budget} />
      <div className="cx-levers">
        <h4>Recovery actions in the plan</h4>
        <ul>{plan.lever_ids.map((id, i) => <li key={id} style={{ animationDelay: `${0.15 + i * 0.12}s` }}>
          <span>{LEVERS[id]?.name ?? id}</span><b>{money(LEVERS[id]?.cost)}</b><i style={{ width: `${((LEVERS[id]?.cost ?? 0) / maxCost) * 100}%` }} />
        </li>)}</ul>
        <ScheduleShift deadline={rel.required_day} after={plan.new_earliest_day} />
      </div>
    </div>
    <Certificates view={view} />
  </div>;
}

function InfeasibleResult({ rel }: { rel: Reliability }) {
  const best = rel.best_achievable;
  return <div className="cx-result">
    <header className="cx-result-head" data-tone="warn"><CircleAlert size={20} /><div><h3>Not achievable as stated</h3><p>{rel.reason || "No combination of available actions meets the target within the stated terms."}</p></div></header>
    {best && <div className="cx-kpis">
      <Kpi label="Best achievable" value={best.lower_bound != null ? `≥ ${pct(best.lower_bound)}` : "—"} note={`target ${Math.round(rel.target * 100)}%`} tone="warn" />
      <Kpi label="Its cost" value={money(best.cost_usd)} note={rel.budget_cap_usd ? `cap ${money(rel.budget_cap_usd)}` : undefined} />
      <Kpi label="Actions" value={String(best.lever_ids.length)} note="all available levers" />
    </div>}
  </div>;
}

function ChaseResult({ view }: { view: MissionView }) {
  const evidence = view.goals?.flatMap((goal) => goal.evidence).join(" ") ?? "";
  const ids = [...new Set(evidence.match(/SUB-[A-Z]+(?:-[A-Z]+)*/g) ?? [])];
  const maxDays = Math.max(...ids.map((id) => SUBMITTALS[id]?.daysOverdue ?? 0), 1);
  return <div className="cx-result">
    <header className="cx-result-head"><Mail size={20} /><div><h3>{ids.length} chase messages delivered to the simulated outbox</h3><p>Every overdue submittal got one message, after one human approval. Nothing was sent outside this demo.</p></div></header>
    <div className="cx-kpis">
      <Kpi label="Overdue submittals found" value={String(ids.length)} tone="warn" />
      <Kpi label="Messages sent" value={`${ids.length} / ${ids.length}`} note="simulated" tone="good" />
      <Kpi label="Human approvals" value="1" note="bound to the plan hash" />
    </div>
    <ul className="cx-outbox">{ids.map((id, i) => <li key={id} style={{ animationDelay: `${0.1 + i * 0.08}s` }}>
      <Mail size={15} /><span><b>{SUBMITTALS[id]?.title ?? id}</b><small>{id}</small></span>
      <em><i style={{ width: `${((SUBMITTALS[id]?.daysOverdue ?? 0) / maxDays) * 100}%` }} />{SUBMITTALS[id] ? `${SUBMITTALS[id].daysOverdue} days overdue` : ""}</em>
    </li>)}</ul>
    <Certificates view={view} />
  </div>;
}

function Certificates({ view }: { view: MissionView }) {
  if (!view.certificates.length) return null;
  const checks = view.certificates.flatMap((c) => c.constraints_checked);
  return <p className="cx-certs"><ShieldCheck size={15} /> {view.certificates.length} action certificate{view.certificates.length > 1 ? "s" : ""} issued · {checks.filter((c) => c.passed).length}/{checks.length} constraint checks passed · execution {view.spend.execution ?? "simulated"}</p>;
}

function GenericResult({ view }: { view: MissionView }) {
  const done = view.status === "done";
  return <div className="cx-result">
    <header className="cx-result-head" data-tone={done ? undefined : "warn"}>{done ? <CircleCheck size={20} /> : <CircleAlert size={20} />}<div>
      <h3>{done ? "Mission complete" : view.status === "infeasible" ? "Not achievable as stated" : view.status === "cancelled" ? "Mission cancelled" : "Mission needs a person"}</h3>
      <p>{view.reason || view.goals?.flatMap((goal) => goal.evidence).slice(0, 2).join(" · ") || "See the steps above."}</p></div></header>
    <div className="cx-kpis">
      <Kpi label="Modeled project spend" value={money(view.spend.modeled_project_usd ?? 0)} note={view.spend.execution ?? "simulated"} />
      <Kpi label="Model spend" value={`$${(view.spend.model_usd ?? 0).toFixed(4)}`} note={view.mode} />
      <Kpi label="Certificates" value={String(view.certificates.length)} />
    </div>
  </div>;
}

export function MissionResult({ view }: { view: MissionView }) {
  const rel = reliabilityOf(view);
  if (rel && (view.status === "done" || view.status === "infeasible")) return <ReliabilityResult rel={rel} view={view} />;
  if (view.status === "done" && view.goals?.some((goal) => goal.objective === "chase")) return <ChaseResult view={view} />;
  return <GenericResult view={view} />;
}
