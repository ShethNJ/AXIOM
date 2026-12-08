import { ArrowRight, CirclePlay, Crosshair, Play, ShieldCheck, Workflow } from "lucide-react";
import { useState } from "react";
import { useCard } from "@/api/hooks";
import { isReplay } from "@/api/config";
import { missions, stages, type GoalContract, type MissionView } from "@/api/mission";
import { Num } from "@/components/Num";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/input";
import { ErrorState } from "@/components/states";
import { C7Benchmark } from "./c7";
import { Candidates } from "./candidates";
import { HumanReview } from "./human";
import { ExecutionTrace } from "./trace";
import { Empty, humanize, Metric, Metrics, missionLabels, missionLink, MissionPicker, Panel, Quote, Raw, SourceState, unavailable, useMissionSelection, Workspace, WorkLink } from "./shared";
import { useMissionActions } from "./useActions";

export function Composer({ disabled, pending, create }: { disabled: boolean; pending: boolean; create: (objective: string) => void }) {
  const [objective, setObjective] = useState("");
  return <form className="space-y-3" onSubmit={(e) => {
    e.preventDefault();
    if (objective.trim() && !disabled && !pending) create(objective.trim());
  }}>
    <label className="block space-y-1.5 font-medium">
      Mission objective
      <Textarea className="min-h-24 bg-bg font-normal" placeholder="Describe the outcome, deadline, budget, and decisions that require approval." value={objective} onChange={(e) => setObjective(e.target.value)} required />
    </label>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="inline-flex items-center gap-1.5 text-xs text-fg-muted"><ShieldCheck className="size-3.5" aria-hidden />Human review for consequential actions</span>
      <Button type="submit" variant="accent" disabled={disabled || pending || !objective.trim()}>
        {pending ? "Creating mission" : "Create mission"}<ArrowRight />
      </Button>
    </div>
  </form>;
}

function Contract({ contract }: { contract: GoalContract }) {
  return <div className="space-y-4">
    <div className="space-y-2">
      <p className="break-words text-base font-medium">{contract.summary || contract.objective_text}</p>
      <div className="flex flex-wrap gap-2 text-xs"><Badge variant="neutral">{contract.interpreter}</Badge><Badge variant={contract.status === "rejected" ? "danger" : "neutral"}>{humanize(contract.status)}</Badge>
        <span className="self-center text-fg-muted">Contract v<Num value={contract.version} unit="count" source="contract.version" /></span>
      </div>
    </div>
    <ol className="grid grid-cols-2 gap-2 md:grid-cols-5" aria-label="Contract validation">
      {stages.map((stage) => {
        const issues = contract.validation.filter((v) => v.stage === stage);
        const status = issues.some((v) => v.severity === "error") ? "Error" : issues.some((v) => v.severity === "warning") ? "Warning" : contract.status === "validated" ? "Pass" : "No verdict";
        return <li key={stage} className="rounded-lg border border-border bg-bg p-2 text-xs">
          <p className="font-medium capitalize">{stage}</p>
          <p className={status === "Error" ? "text-danger" : status === "Warning" ? "text-warning" : status === "Pass" ? "text-success" : "text-fg-muted"}>{status}</p>
          {issues.map((v, i) => <p className="mt-1 break-words text-fg-muted" key={i}>{v.message}</p>)}
        </li>;
      })}
    </ol>
    {!!contract.terms.length && <div className="divide-y divide-border rounded-lg border border-border">
      {contract.terms.map((t) => <details key={t.id} className="p-3 text-xs">
        <summary className="cursor-pointer break-words"><span className="font-medium capitalize">{humanize(t.kind)}</span>{t.subject ? " · " + t.subject : ""} <span className="text-fg-muted">· {humanize(t.source)}</span></summary>
        <div className="mt-2 space-y-2">
          {t.text && <blockquote className="border-l-2 border-accent pl-3">{t.text}</blockquote>}
          <Raw value={t.params} />
          {t.source_refs.map((s) => <Quote key={s.doc_id + ":" + s.start} source={s} />)}
        </div>
      </details>)}
    </div>}
    {!!contract.ambiguities.length && <details><summary className="cursor-pointer font-medium">Ambiguities</summary>
      <ul className="mt-2 space-y-1 text-xs">{contract.ambiguities.map((a) => <li key={a.id}>{a.question} · {a.resolution ?? (a.consequential ? "Human answer required" : "Unresolved")}</li>)}</ul>
    </details>}
    {!!contract.goals.length && <details><summary className="cursor-pointer font-medium">Goals and required capabilities</summary>
      <ul className="mt-2 space-y-1 text-xs">{contract.goals.map((g) => <li key={g.id}>{g.description} {g.required_capabilities.join(", ")}</li>)}</ul>
    </details>}
    {!!contract.completion.length && <details><summary className="cursor-pointer font-medium">Completion conditions</summary>
      <ul className="mt-2 space-y-1 text-xs">{contract.completion.map((c) => <li key={c.id}>{c.description}</li>)}</ul>
    </details>}
  </div>;
}

const numericTerm = (m: MissionView, kind: string, key: string) => {
  const value = m.contract.terms.find((term) => term.kind === kind)?.params[key];
  return typeof value === "number" ? value : undefined;
};

function MissionOverview({ mission }: { mission: MissionView }) {
  return <Metrics>
    <Metric label="Mission status" detail={missionLabels[mission.mode]}><span className="capitalize">{humanize(mission.status)}</span></Metric>
    <Metric label="Contract deadline" detail="Project day"><Num value={numericTerm(mission, "deadline", "day")} unit="day" source="contract.terms.deadline.params.day" /></Metric>
    <Metric label="Model budget" detail="Authorized inference limit"><Num value={mission.contract.authority.model_budget_usd} unit="usd" source="contract.authority.model_budget_usd" /></Metric>
    <Metric label="Reliability target" detail="Contract requirement"><Num value={numericTerm(mission, "reliability", "p")} unit="prob" source="contract.terms.reliability.params.p" /></Metric>
  </Metrics>;
}

function ProjectContext() {
  const query = useCard();
  const card = query.data;
  const ms = card?.diagnose?.result.milestones?.[0];
  const risk = card?.risk?.result;
  if (!card) return <SourceState error={query.error} loading={query.isPending} subject="Project baseline" />;
  return <Metrics>
    <Metric label="Required finish" detail="Project baseline"><Num value={ms?.required_day} unit="day" source="card.diagnose.result.milestones.required_day" /></Metric>
    <Metric label="Earliest finish" detail="Nominal baseline"><Num value={ms?.earliest_day} unit="day" source="card.diagnose.result.milestones.earliest_day" /></Metric>
    <Metric label="Schedule slip" detail="Nominal baseline"><span className="text-warning"><Num value={ms?.slip_days} unit="days" source="card.diagnose.result.milestones.slip_days" /></span></Metric>
    <Metric label="Reliability target" detail="Risk policy"><Num value={risk?.minimum} unit="prob" source="card.risk.result.minimum" /></Metric>
  </Metrics>;
}

export default function MissionControl() {
  const selection = useMissionSelection();
  const { list, view, mission, select } = selection;
  const op = useMissionActions();
  const replay = isReplay() || mission?.mode === "replay";
  const locked = replay || unavailable(list.error);
  const apply = async (request: () => Promise<MissionView>) => { await op.mutateAsync(request); };
  return <Workspace title="Mission Control" description="Set an objective, inspect the goal contract, and follow every step of the agent’s execution." icon={Crosshair} actions={<MissionPicker selection={selection} />}>
    {mission ? <MissionOverview mission={mission} /> : <ProjectContext />}
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
      <div className="grid min-w-0 gap-4">
        <Panel title="Agent workspace" detail="Start from a natural-language objective." action={mission && <Badge variant="neutral">{missionLabels[mission.mode]}</Badge>}>
          <Composer pending={op.isPending} disabled={locked} create={(objective) => op.mutate(() => missions.create(objective), { onSuccess: (m) => select(m.mission_id) })} />
          {(list.isError || list.isPending) && <div className="mt-3"><SourceState error={list.error} loading={list.isPending} subject="Mission API" onRetry={() => void list.refetch()} /></div>}
          {op.isError && <div className="mt-3"><ErrorState error={op.error} /></div>}
        </Panel>
        <Panel title="Execution graph" detail="Inspect the actor and recorded work at each phase."
          action={mission && <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={locked || op.isPending} onClick={() => op.mutate(() => missions.step(mission.mission_id))}><Play /> Step</Button>
            <Button size="sm" disabled={locked || op.isPending} onClick={() => op.mutate(() => missions.run(mission.mission_id))}><CirclePlay /> Run until blocked</Button>
          </div>}>
          {view.isError && <SourceState error={view.error} subject="Mission detail" onRetry={() => void view.refetch()} />}
          {mission?.reason && <p role="status" className="mb-3 rounded-lg bg-surface-2 p-3 text-sm">{mission.reason}</p>}
          <ExecutionTrace key={mission?.mission_id} trace={mission?.trace ?? []} />
        </Panel>
      </div>
      <div className="grid min-w-0 gap-4">
        <Panel title="Goal contract" detail="Interpretation, validation, and source terms.">
          {mission ? <Contract contract={mission.contract} /> : <Empty title="Awaiting a mission">Select an existing mission or create one to see its contract.</Empty>}
        </Panel>
        <Panel title="Human review" detail="Clarifications and approvals bound to the current plan.">
          {mission ? <HumanReview key={mission.mission_id} mission={mission} apply={apply} /> : <Empty title="No approval or clarification requests">Review requests are created by the mission runtime.</Empty>}
        </Panel>
        <Panel title="C7 unseen-workflow benchmark" detail="60 sealed held-out simulated multi-day workflows, run once.">
          <C7Benchmark />
        </Panel>
        {mission && <Panel title="Mission ledger" detail="Recorded use and modeled project spend.">
          <dl className="space-y-2 text-xs">
            <div className="flex justify-between gap-2"><dt>Model spend</dt><dd><Num value={mission.spend.model_usd} unit="usd" source="mission.spend.model_usd" /></dd></div>
            <div className="flex justify-between gap-2"><dt>Modeled spend</dt><dd><Num value={mission.spend.modeled_project_usd} unit="usd" source="mission.spend.modeled_project_usd" /></dd></div>
            <div className="flex justify-between gap-2"><dt>World version</dt><dd><Num value={mission.world_version} unit="count" source="mission.world_version" /></dd></div>
          </dl>
        </Panel>}
      </div>
    </div>
    <Panel title="Recommended next actions" detail="Compare downstream loss, information value, computation value, and mandatory constraints."
      action={<WorkLink to={missionLink("/decision-intelligence", mission?.mission_id)}>Decision Intelligence</WorkLink>}>
      <Candidates decision={mission?.last_decision} candidates={mission?.last_decision?.candidates.length ? mission.last_decision.candidates : mission?.next_actions} />
    </Panel>
    <div className="flex flex-wrap gap-4 text-xs">
      <WorkLink to={missionLink("/trust-center", mission?.mission_id)}>Evidence & Trust Center</WorkLink>
      <WorkLink to={missionLink("/judge-mode", mission?.mission_id)}><Workflow className="size-3.5" aria-hidden /> Judge Mode</WorkLink>
      {!mission && <WorkLink to="/workspace">Project job workspace</WorkLink>}
    </div>
  </Workspace>;
}
