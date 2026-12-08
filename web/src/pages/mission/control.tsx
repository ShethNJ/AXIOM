import { ArrowUpRight, ChartNoAxesCombined, CirclePlay, Crosshair, FileCheck2, GitBranch, Pause, Play, ShieldCheck, Workflow } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useCard, useMeta } from "@/api/hooks";
import { isReplay } from "@/api/config";
import { missions, stages, type GoalContract, type MissionStatus, type MissionView } from "@/api/mission";
import { Num } from "@/components/Num";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input, Textarea } from "@/components/ui/input";
import { ErrorState } from "@/components/states";
import { useWalkthrough } from "@/pages/flagship/data";
import { HumanReview } from "./human";
import { ExecutionTrace } from "./trace";
import { Empty, humanize, Metric, Metrics, missionLabels, missionLink, MissionPicker, Panel, Quote, Raw, SourceState, unavailable, useMissionSelection, Workspace, WorkLink } from "./shared";
import { MissionReport } from "./report";
import { checkedStatus, numericTerm, statusLabels } from "./status";
import { useMissionActions } from "./useActions";
import "./workspace.css";

const examples = [
  { label: "Find the binding delay", text: "Diagnose what is delaying Hall 2 energization." },
  { label: "Compare recovery within budget", text: "Protect Hall 2 energization by day 100. Budget cap $60,000. Delay costs $5,000 per day." },
];

export function Composer({ disabled, pending, create, initialObjective = "", advanced = false }: {
  disabled: boolean; pending: boolean; initialObjective?: string; advanced?: boolean; create: (objective: string) => void;
}) {
  const [objective, setObjective] = useState(initialObjective.slice(0, 4000));
  const [budget, setBudget] = useState("");
  const [deadline, setDeadline] = useState("");
  const [reliability, setReliability] = useState("");
  const meta = useMeta();
  const exampleMission = useWalkthrough().data?.objective;
  const objectiveText = [
    objective.trim(),
    budget && "Budget cap $" + budget + ".",
    deadline && "Required milestone deadline is day " + deadline + ".",
    reliability && "Require " + reliability + "% reliability.",
  ].filter(Boolean).join("\n\n");
  return <form className="mission-entry" onSubmit={(e) => {
    e.preventDefault();
    if (objective.trim() && objectiveText.length <= 4000 && !disabled && !pending) create(objectiveText);
  }}>
    <fieldset disabled={pending} className="min-w-0 space-y-3">
      <label className="block space-y-1.5 font-medium">
        Mission objective
        <Textarea rows={3} className="mission-textarea min-h-24 font-normal" placeholder="What outcome should Axiom protect?" value={objective} onChange={(e) => setObjective(e.target.value)} maxLength={4000} required />
      </label>
      <div aria-label="Suggested objectives" className="mission-suggestions">
        {exampleMission && <button type="button" onClick={() => setObjective(exampleMission)}>Protect commissioning</button>}
        {examples.map((example) => <button type="button" key={example.label} onClick={() => setObjective(example.text)}>{example.label}</button>)}
      </div>
      {advanced && <details className="mission-assumptions">
        <summary>Project and constraints</summary>
        <div className="mission-assumptions-fields">
          <label>Project
            <select className="mission-select" aria-label="Project"><option>{meta.data?.project_name ?? "Project Alpha (synthetic)"}</option></select>
          </label>
          <label>Budget cap (USD)<Input type="number" value={budget} min={0} step={1} onChange={(e) => setBudget(e.target.value)} placeholder="Optional" /></label>
          <label>Deadline (project day)<Input type="number" value={deadline} min={0} max={9999} step={1} onChange={(e) => setDeadline(e.target.value)} placeholder="Project date" /></label>
          <label>Reliability target (%)<Input type="number" value={reliability} min={1} max={100} step="any" onChange={(e) => setReliability(e.target.value)} placeholder="Optional" /></label>
        </div>
        <p>Add constraints that are absent from your objective. For a reliability study with an independent lower bound, use the <Link to="/risk-lab">Risk &amp; Optimization Lab</Link>.</p>
      </details>}
    </fieldset>
    {objectiveText.length > 4000 && <p role="alert" className="text-sm text-danger">Shorten the objective to include these constraints.</p>}
    <div className="mission-compose-actions">
      <span><ShieldCheck size={16} aria-hidden />Human review before spending or contacting suppliers</span>
      <Button type="submit" variant="accent" disabled={disabled || pending || !objective.trim() || objectiveText.length > 4000}>
        {pending ? "Working on mission" : "Create mission"}<ArrowUpRight aria-hidden />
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

function MissionOverview({ mission }: { mission: MissionView }) {
  return <Metrics>
    <Metric label="Mission status" detail={missionLabels[mission.mode]}>{statusLabels[checkedStatus(mission)]}</Metric>
    <Metric label="Contract deadline" detail="Project day"><Num value={numericTerm(mission, "deadline", "day")} unit="day" source="contract.terms.deadline.params.day" /></Metric>
    <Metric label="Modeled project spend" detail="Simulated commitments"><Num value={mission.spend.modeled_project_usd} unit="usd" source="mission.spend.modeled_project_usd" /></Metric>
    <Metric label="Evidence revision" detail="Persistent world model"><Num value={mission.world_version} unit="count" source="mission.world_version" /></Metric>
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

const blockedStatuses = new Set<MissionStatus>(["done", "failed", "needs_human", "needs_clarification", "waiting_approval", "waiting_event", "waiting_evidence", "infeasible", "cancelled"]);

type Lens = "Decision" | "Execution" | "Goal contract" | "Human review";

export default function MissionControl() {
  const selection = useMissionSelection();
  const { list, view, mission, objective, select } = selection;
  const op = useMissionActions();
  const [lens, setLens] = useState<Lens>();
  const [running, setRunning] = useState(false);
  const [composing, setComposing] = useState(false);
  const runToken = useRef<symbol | undefined>(undefined);
  const replay = isReplay() || mission?.mode === "replay";
  const locked = replay || unavailable(list.error);
  const showComposer = !mission || !!objective || composing;
  const status = mission && checkedStatus(mission);
  const activeLens = lens ?? (mission && (mission.last_decision || status && blockedStatuses.has(status)) ? "Decision" : "Execution");
  const needsReview = mission?.pending_approvals.some((approval) => approval.status === "requested")
    || mission?.contract.ambiguities.some((item) => item.consequential && !item.resolution);
  const apply = async (request: () => Promise<MissionView>) => {
    await op.mutateAsync(request);
    setLens("Execution");
  };
  useEffect(() => () => { runToken.current = undefined; }, []);

  function runMission(start: () => Promise<MissionView>, create: boolean) {
    const token = Symbol();
    runToken.current = token;
    setRunning(true);
    setLens("Execution");
    op.mutate(async (publish) => {
      let current = await start();
      publish(current);
      if (runToken.current === token && create) {
        setComposing(false);
        select(current.mission_id, true);
      }
      for (let index = 0; index < 50 && runToken.current === token; index += 1) {
        if ((create || index > 0) && blockedStatuses.has(current.status)) break;
        const next = await missions.step(current.mission_id);
        publish(next);
        if (next.status === current.status && next.trace.length === current.trace.length) return next;
        current = next;
      }
      return current;
    }, {
      onSuccess: (result) => {
        if (runToken.current === token && (result.last_decision || blockedStatuses.has(result.status))) setLens("Decision");
      },
      onSettled: () => {
        runToken.current = undefined;
        setRunning(false);
      },
    });
  }

  return <Workspace title="Mission Control" description="Give Axiom an objective and follow the evidence to its next decision." icon={Crosshair}
    className="mission-control"
    actions={<div className="mission-title-actions">
      <MissionPicker selection={selection} disabled={op.isPending} />
      {mission && !locked && <Button variant="outline" size="sm" aria-expanded={showComposer} aria-controls="mission-compose" disabled={op.isPending}
        onClick={() => setComposing((current) => !current)}>{showComposer ? "Close composer" : "New objective"}</Button>}
    </div>}>
    {showComposer && <section className="mission-console" id="mission-compose">
      <div className="mission-compose-copy">
        <span className="mission-mono">Mission workspace</span>
        <h2>What should happen next?</h2>
        <p>Describe the outcome and constraints. Axiom turns them into a goal it can test against the project.</p>
        <div className="mission-mode">
          <span>{replay ? "Recorded replay" : mission ? missionLabels[mission.mode] : "Deterministic engines"}</span>
          <span>Synthetic project · simulated actions</span>
        </div>
      </div>
      <Composer key={objective} initialObjective={objective} advanced pending={op.isPending} disabled={locked}
        create={(text) => runMission(() => missions.create(text), true)} />
    </section>}
    {!showComposer && mission && <div className="mission-active-brief">
      <div>
        <span className="mission-mono">Active objective</span>
        <p>{mission.contract.objective_text}</p>
      </div>
      <span>{missionLabels[mission.mode]} · Simulated actions</span>
    </div>}
    {(list.isError || list.isPending) && <SourceState error={list.error} loading={list.isPending} subject="Mission API" onRetry={() => void list.refetch()} />}
    {view.isError && <SourceState error={view.error} subject="Mission detail" onRetry={() => void view.refetch()} />}
    {op.isError && <ErrorState error={op.error} />}
    {mission ? <MissionOverview mission={mission} /> : <ProjectContext />}
    <div className="mission-operations" id="mission-operations">
      <nav aria-label="Mission views" className="mission-lenses">
        {(["Decision", "Execution", "Goal contract", "Human review"] as const).map((name) =>
          <button key={name} type="button" aria-pressed={activeLens === name} aria-controls="mission-view" onClick={() => setLens(name)}>
            {name}{name === "Human review" && needsReview ? <span className="mission-alert-dot"><span className="sr-only"> required</span></span> : null}
          </button>)}
      </nav>
      <div id="mission-view">
        {activeLens === "Decision" && <Panel title="Decision report"
          detail="Recommendation, alternatives and the evidence behind them."
          action={needsReview && <Button size="sm" variant="accent" onClick={() => setLens("Human review")}><ShieldCheck /> Review request</Button>}>
          {mission ? <MissionReport key={mission.mission_id} mission={mission} /> : <Empty title="Awaiting a mission">Run an objective to see the decision and its next step.</Empty>}
        </Panel>}
        {activeLens === "Execution" && <Panel title="Execution graph" detail="Follow the recorded phases and inspect the inputs and results."
          action={mission && <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" disabled={locked || op.isPending} onClick={() => op.mutate(() => missions.step(mission.mission_id))}><Play /> Step</Button>
            {running
              ? <Button size="sm" variant="outline" onClick={() => { runToken.current = undefined; setRunning(false); }}><Pause /> Pause after current step</Button>
              : <Button size="sm" disabled={locked || op.isPending} onClick={() => runMission(async () => mission, false)}><CirclePlay /> Run until blocked</Button>}
          </div>}>
          {op.isPending && <p role="status" className="mission-runtime"><i aria-hidden />{mission ? "Processing the next mission step…" : "Interpreting the objective…"}</p>}
          {mission && !op.isPending && <p className="mb-4 text-sm text-fg-muted">{statusLabels[checkedStatus(mission)]}{mission.reason && checkedStatus(mission) === mission.status ? " · " + mission.reason : ""}</p>}
          <ExecutionTrace key={mission?.mission_id} trace={mission?.trace ?? []} />
          {mission && <details className="mission-result-details mt-4">
            <summary>Inference ledger</summary>
            <dl className="grid grid-cols-2 gap-2 text-sm">
              <div><dt>Model spend</dt><dd><Num value={mission.spend.model_usd} unit="usd" source="mission.spend.model_usd" /></dd></div>
              <div><dt>Authorized model budget</dt><dd><Num value={mission.spend.model_budget_usd} unit="usd" source="mission.spend.model_budget_usd" /></dd></div>
            </dl>
          </details>}
        </Panel>}
        {activeLens === "Goal contract" && <Panel title="Goal contract" detail="Structured intent, constraints and source terms.">
          {mission ? <Contract contract={mission.contract} /> : <Empty title="Awaiting a mission">Create or select a mission to inspect its contract.</Empty>}
        </Panel>}
        {activeLens === "Human review" && <Panel title="Human review" detail="Authorization is bound to the current plan and its evidence.">
          {mission ? <HumanReview key={mission.mission_id} mission={mission} apply={apply} /> : <Empty title="No review requested">Clarifications and approval requests appear as the mission runs.</Empty>}
        </Panel>}
      </div>
    </div>
    <nav aria-label="Project tools" className="mission-tool-links">
      <WorkLink to={missionLink("/decision-intelligence", mission?.mission_id)}><ChartNoAxesCombined className="size-4" aria-hidden /> Decision Intelligence</WorkLink>
      <WorkLink to={missionLink("/trust-center", mission?.mission_id)}><FileCheck2 className="size-4" aria-hidden /> Evidence &amp; Trust Center</WorkLink>
      <WorkLink to={missionLink("/judge-mode", mission?.mission_id)}><Workflow className="size-4" aria-hidden /> Events and replanning</WorkLink>
      <WorkLink to={missionLink("/digital-twin", mission?.mission_id)}><GitBranch className="size-4" aria-hidden /> Project schedule</WorkLink>
      <WorkLink to="/workspace">Project job workspace</WorkLink>
    </nav>
  </Workspace>;
}
