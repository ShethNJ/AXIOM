import { useState } from "react";
import { ArrowRight, Bot, CircuitBoard, ListTree, Radio, UserRound } from "lucide-react";
import { phases, type Actor, type Phase, type TraceStep } from "@/api/mission";
import { Num } from "@/components/Num";
import { Badge } from "@/components/ui/badge";
import { Empty, humanize, Raw } from "./shared";

const actors = {
  llm: { label: "Model", icon: Bot, color: "var(--series-7)" },
  deterministic: { label: "Deterministic", icon: CircuitBoard, color: "var(--series-1)" },
  human: { label: "Human", icon: UserRound, color: "var(--series-6)" },
  environment: { label: "Environment", icon: Radio, color: "var(--series-2)" },
} satisfies Record<Actor, { label: string; icon: typeof Bot; color: string }>;

const phaseLabels: Record<Phase, string> = {
  observe: "Observe evidence", interpret: "Interpret goal", plan: "Plan and compute", select: "Choose action",
  verify: "Verify plan", request_approval: "Authorization", execute: "Run or simulate", monitor: "Monitor", replan: "Replan",
};

function EntryProjection({ step }: { step: TraceStep }) {
  const plan = step.detail.plan_dag as { goals?: { goal: string; steps: { specialist: string; capability: string; kind: string }[]; unresolved: string[] }[] } | undefined;
  const checks = step.detail.checks as { check: string; passed: boolean; detail?: string }[] | undefined;
  const effects = step.detail.effects as { kind: string; lever?: string; question?: string; usd?: number }[] | undefined;
  if (plan?.goals?.length) return <div className="mission-trace-project">
    <p className="font-medium">Specialists proposed in the execution plan</p>
    <ul>{plan.goals.flatMap((goal) => goal.steps.map((link) => <li key={goal.goal + link.capability}><b>{link.specialist}</b><span>{humanize(link.capability)} · {link.kind === "llm" ? "Model" : "Deterministic"}</span></li>))}</ul>
    {plan.goals.some((goal) => goal.unresolved.length > 0) && <p>Unresolved capabilities · {plan.goals.flatMap((goal) => goal.unresolved).map(humanize).join(", ")}</p>}
  </div>;
  if (checks?.length) return <div className="mission-trace-project">
    <p className="font-medium">Checks recorded by the runtime</p>
    <ul>{checks.map((check) => <li key={check.check}><b className={check.passed ? "text-success" : "text-danger"}>{check.passed ? "Passed" : "Blocked"}</b><span>{check.check}{check.detail ? " · " + check.detail : ""}</span></li>)}</ul>
  </div>;
  if (effects?.length) return <div className="mission-trace-project">
    <p className="font-medium">Simulated external effects</p>
    <ul>{effects.map((effect, i) => <li key={effect.kind + i}><b>{humanize(effect.kind)}</b><span>
      {effect.lever ?? effect.question}{effect.usd !== undefined && <> · <Num value={effect.usd} unit="usd" source="trace.execute.effects.usd" /></>}
    </span></li>)}</ul>
  </div>;
  return null;
}

export function ExecutionTrace({ trace }: { trace: TraceStep[] }) {
  const latest = trace.at(-1);
  const [phase, setPhase] = useState<Phase>();
  const [seq, setSeq] = useState<number>();
  const [chronology, setChronology] = useState(false);
  const selectedPhase = phase ?? latest?.phase ?? phases[0];
  const byPhase = new Map(trace.map((step) => [step.phase, step]));
  const phaseSteps = trace.filter((s) => s.phase === selectedPhase);
  const active = phaseSteps.find((s) => s.seq === seq) ?? phaseSteps.at(-1);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-fg-muted" aria-label="Actor legend">
        {Object.values(actors).map(({ label, icon: Icon, color }) => <span key={label} className="inline-flex items-center gap-1.5"><Icon size={14} style={{ color }} aria-hidden />{label}</span>)}
        {!!latest && <div className="ml-auto flex flex-wrap gap-2">
          <button type="button" className="mission-trace-follow" onClick={() => { setPhase(undefined); setSeq(undefined); }} aria-pressed={phase === undefined}>Follow latest</button>
          <button type="button" className="mission-trace-follow" onClick={() => setChronology((open) => !open)} aria-expanded={chronology}><ListTree size={14} aria-hidden /> Event log</button>
        </div>}
      </div>
      <ol className="mission-trace-flow grid grid-cols-3 gap-2 xl:grid-cols-5" aria-label="Mission phases">
        {phases.map((p) => {
          const step = byPhase.get(p);
          const actor = step && actors[step.actor];
          return <li className="min-w-0" key={p}>
            <button type="button" aria-label={humanize(p) + " " + (actor?.label ?? "Unobserved")} aria-pressed={selectedPhase === p} onClick={() => { setPhase(p); setSeq(undefined); }}
              data-observed={Boolean(step)}
              className="flex h-full min-h-17 w-full flex-col justify-between gap-1 rounded-lg border border-border bg-bg p-2 text-left transition-colors hover:border-border-strong aria-pressed:border-accent aria-pressed:bg-accent-soft">
              <span className="flex items-center justify-between gap-1 text-2xs font-medium sm:text-xs">{phaseLabels[p]}{p !== "replan" && <ArrowRight size={12} className="hidden shrink-0 text-fg-subtle sm:block" aria-hidden />}</span>
              <span className="flex items-center gap-1 text-2xs text-fg-muted">
                {actor && <actor.icon size={12} style={{ color: actor.color }} aria-hidden />}{actor?.label ?? "Unobserved"}
              </span>
            </button>
          </li>;
        })}
      </ol>
      {chronology && <ol className="mission-chronology" aria-label="Recorded mission events">
        {[...trace].reverse().map((step) => <li key={step.seq}>
          <button type="button" onClick={() => { setPhase(step.phase); setSeq(step.seq); }} aria-pressed={active?.seq === step.seq}>
            <span>{phaseLabels[step.phase]} · {actors[step.actor].label}</span><span>{step.summary}</span>
          </button>
        </li>)}
      </ol>}
      {active ? (
        <div className="space-y-3 rounded-lg border border-border bg-bg p-3">
          <label className="flex flex-wrap items-center gap-2 text-xs font-medium capitalize">
            {humanize(selectedPhase)} entries
            <select className="max-w-full rounded border border-border-strong bg-surface px-2 py-1" value={active.seq} onChange={(e) => setSeq(Number(e.target.value))}>
              {[...phaseSteps].reverse().map((s) => <option key={s.seq} value={s.seq}>Entry {s.seq} · day {s.day}</option>)}
            </select>
          </label>
          <p className="break-words font-medium">{active.summary}</p>
          <div className="flex flex-wrap gap-2">
            <Badge variant="neutral">{actors[active.actor].label}</Badge>
            <Badge variant="neutral"><Num value={active.latency_ms} unit="count" source="mission.trace.latency_ms" /> ms</Badge>
            {active.decision_id && <Badge variant="neutral">Decision {active.decision_id}</Badge>}
          </div>
          {active.usage.map((usage, i) => <div key={i} className="flex flex-wrap gap-2 text-xs">
            <span>{usage.model} · {usage.cached ? "cached" : "recorded call usage"}</span>
            <Num value={usage.cost_usd} unit="usd" source="mission.trace.usage.cost_usd" />
            <span><Num value={usage.latency_ms} unit="count" source="mission.trace.usage.latency_ms" /> ms</span>
          </div>)}
          <EntryProjection step={active} />
          <details><summary className="mb-2 cursor-pointer text-xs font-medium">Recorded inputs, outputs and execution detail</summary><Raw value={active.detail} /></details>
        </div>
      ) : <Empty title="No execution recorded for this phase">Select a phase to inspect its backend trace.</Empty>}
    </div>
  );
}
