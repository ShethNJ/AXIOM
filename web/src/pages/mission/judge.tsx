import { useQuery } from "@tanstack/react-query";
import { FlaskConical, Play, RadioTower } from "lucide-react";
import { useState, type FormEvent } from "react";
import { recordedResponses } from "@/api/client";
import { isReplay } from "@/api/config";
import { useProject } from "@/api/hooks";
import { missions, type MissionEvent, type MissionView } from "@/api/mission";
import type { ProjectState, RecomputeResponse } from "@/api/types";
import { Num } from "@/components/Num";
import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/input";
import { ErrorState } from "@/components/states";
import { Candidates } from "./candidates";
import { Composer } from "./control";
import { checkedStatus, statusLabels } from "./status";
import { ExecutionTrace } from "./trace";
import { Empty, Metric, Metrics, missionLabels, missionLink, MissionPicker, Panel, selectClass, SourceState, unavailable, useMissionSelection, Workspace, WorkLink } from "./shared";
import { useMissionActions } from "./useActions";

const eventLabels: Record<MissionEvent["kind"], string> = {
  supplier_delay: "Supplier delay",
  document_ingested: "Contradictory evidence / constraint update",
  option_expired: "Option expiry",
  tool_failed: "Tool failure",
  restart: "Runtime restart",
  day_advanced: "Advance project day",
  question_answered: "Question answered",
};

export function EventForm({ project, mission, pending, send }: {
  project?: ProjectState; mission: MissionView; pending: boolean; send: (event: MissionEvent) => void;
}) {
  const [kind, setKind] = useState<MissionEvent["kind"]>("supplier_delay");
  const [activity, setActivity] = useState("");
  const [delay, setDelay] = useState("");
  const [lever, setLever] = useState("");
  const [tool, setTool] = useState("");
  const [failure, setFailure] = useState("");
  const [day, setDay] = useState("");
  const [sender, setSender] = useState("");
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("0");
  const targetQuestion = question || project?.questions[0]?.id || "";
  const targetActivity = activity || project?.activities[0]?.id || "";
  const targetLever = lever || project?.levers.find((l) => l.valid_until_day != null)?.id || "";
  function submit(e: FormEvent) {
    e.preventDefault();
    if (pending) return;
    switch (kind) {
      case "supplier_delay":
        if (targetActivity && Number.isInteger(Number(delay)) && Number(delay) > 0) send({ kind, payload: { activity: targetActivity, days: Number(delay) } });
        break;
      case "option_expired":
        if (targetLever) send({ kind, payload: { lever_id: targetLever } });
        break;
      case "tool_failed":
        if (tool.trim() && failure.trim()) send({ kind, payload: { tool: tool.trim(), error: failure.trim(), times: 1 } });
        break;
      case "day_advanced":
        if (day.trim() && Number.isInteger(Number(day)) && Number(day) > mission.day) send({ kind, payload: { days: Number(day) - mission.day } });
        break;
      case "restart":
        send({ kind, payload: {} });
        break;
      case "question_answered":
        if (targetQuestion && Number.isInteger(Number(answer)) && Number(answer) >= 0) send({ kind, payload: { question_id: targetQuestion, answer: Number(answer) } });
        break;
      case "document_ingested":
        if (sender.trim() && subject.trim() && message.trim()) send({ kind, payload: { document: {
          doc_id: "judge-" + crypto.randomUUID(), kind: "email", sender: sender.trim(),
          sent_day: mission.day, subject: subject.trim(), text: message,
        } } });
        break;
    }
  }

  return <form className="space-y-3" onSubmit={submit}>
    <label className="block space-y-1 text-xs font-medium">Event type
      <select className={selectClass + " block w-full"} value={kind} onChange={(e) => setKind(e.target.value as MissionEvent["kind"])} disabled={pending}>
        {Object.entries(eventLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
    </label>
    {kind === "supplier_delay" && <>
      <label className="block space-y-1 text-xs font-medium">Affected activity
        {project?.activities.length ? <select className={selectClass + " block w-full"} value={targetActivity} onChange={(e) => setActivity(e.target.value)} required>
          {project.activities.map((a) => <option value={a.id} key={a.id}>{a.name}</option>)}
        </select> : <Input value={activity} onChange={(e) => setActivity(e.target.value)} placeholder="Activity ID" required />}
      </label>
      <label className="block space-y-1 text-xs font-medium">Delay (days)<Input type="number" min={1} step={1} value={delay} onChange={(e) => setDelay(e.target.value)} required /></label>
    </>}
    {kind === "option_expired" && <label className="block space-y-1 text-xs font-medium">Option or lever ID
      {project?.levers.some((l) => l.valid_until_day != null) ? <select className={selectClass + " block w-full"} value={targetLever} onChange={(e) => setLever(e.target.value)} required>
        {project.levers.filter((l) => l.valid_until_day != null).map((l) => <option value={l.id} key={l.id}>{l.name}</option>)}
      </select> : <Input value={lever} onChange={(e) => setLever(e.target.value)} required />}
    </label>}
    {kind === "tool_failed" && <>
      <label className="block space-y-1 text-xs font-medium">Tool or specialist<Input value={tool} onChange={(e) => setTool(e.target.value)} required /></label>
      <label className="block space-y-1 text-xs font-medium">Failure reason<Input value={failure} onChange={(e) => setFailure(e.target.value)} required /></label>
    </>}
    {kind === "day_advanced" && <label className="block space-y-1 text-xs font-medium">New project day<Input type="number" min={mission.day + 1} step={1} value={day} onChange={(e) => setDay(e.target.value)} required /></label>}
    {kind === "document_ingested" && <>
      <label className="block space-y-1 text-xs font-medium">Sender<Input type="email" value={sender} onChange={(e) => setSender(e.target.value)} required /></label>
      <label className="block space-y-1 text-xs font-medium">Subject<Input value={subject} onChange={(e) => setSubject(e.target.value)} required /></label>
      <label className="block space-y-1 text-xs font-medium">Evidence text<Textarea value={message} onChange={(e) => setMessage(e.target.value)} required rows={4} /></label>
      <p className="text-xs text-fg-muted">The runtime interprets this synthetic document as evidence for a new constraint or conflicting claim.</p>
    </>}
    {kind === "question_answered" && <>
      <label className="block space-y-1 text-xs font-medium">Question
        {project?.questions.length ? <select className={selectClass + " block w-full"} value={targetQuestion} onChange={(e) => setQuestion(e.target.value)} required>
          {project.questions.map((q) => <option value={q.id} key={q.id}>{q.id} · {q.owner_role}</option>)}
        </select> : <Input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Question ID" required />}
      </label>
      <label className="block space-y-1 text-xs font-medium">Answer (index of the reported outcome)<Input type="number" min={0} step={1} value={answer} onChange={(e) => setAnswer(e.target.value)} required /></label>
      <p className="text-xs text-fg-muted">The runtime updates its belief with this answer (Bayes) and replans.</p>
    </>}
    {kind === "restart" && <p className="text-xs text-fg-muted">Ask the mission runtime to resume the persisted objective and audit trail.</p>}
    <Button type="submit" variant="accent" disabled={pending}>{pending ? "Submitting event" : "Inject event"}</Button>
  </form>;
}

function RecordedScenario() {
  const [which, setWhich] = useState(0);
  const scenarios = useQuery({
    queryKey: ["replay", "judge-scenarios", "recompute"],
    queryFn: () => recordedResponses<RecomputeResponse>("/api/recompute"),
  });
  const result = scenarios.data?.[which]?.response;
  return <Panel title="Recorded project scenarios" detail="Inspect responses previously computed by the project analyzer.">
    <SourceState subject="Recorded scenarios" error={scenarios.error} loading={scenarios.isPending} />
    {!!scenarios.data?.length && <div className="space-y-3">
      <label className="flex flex-wrap items-center gap-2 text-xs font-medium">Recorded change
        <select value={which} onChange={(e) => setWhich(Number(e.target.value))} className={selectClass}>
          {scenarios.data.map(({ response }, i) => <option key={i} value={i}>{(response.applied?.[0] ?? "Recorded scenario " + (i + 1)).replace(/^.*? required day /, "Milestone deadline ")}</option>)}
        </select>
      </label>
      <dl className="grid grid-cols-2 gap-3">
        <div className="rounded-md border border-border bg-bg p-2"><dt className="text-xs text-fg-muted">Schedule slip</dt><dd className="font-semibold"><Num value={result?.diagnose?.result.milestones?.[0]?.slip_days} unit="days" source="recompute.diagnose.result.milestones.slip_days" /></dd></div>
        <div className="rounded-md border border-border bg-bg p-2"><dt className="text-xs text-fg-muted">Accepted lower bound</dt><dd className="font-semibold"><Num value={result?.risk?.result.chance?.accepted?.validation.lcb} unit="prob" source="recompute.risk.result.chance.accepted.validation.lcb" /></dd></div>
      </dl>
      <ul className="list-disc pl-4 text-xs text-fg-muted">{result?.applied?.map((line, i) => <li key={i}>{line}</li>)}</ul>
    </div>}
    <div className="mt-3 text-xs"><WorkLink to="/risk-lab"><FlaskConical className="size-3.5" aria-hidden /> Explore scenario risks</WorkLink></div>
  </Panel>;
}

export default function JudgeMode() {
  const selection = useMissionSelection();
  const { mission, id, list, view, select } = selection;
  const project = useProject();
  const op = useMissionActions();
  const replay = isReplay() || mission?.mode === "replay";
  const [before, setBefore] = useState<MissionView>();
  const [event, setEvent] = useState<{ kind: MissionEvent["kind"]; queuedSeq: number }>();
  const previous = before?.mission_id === id ? before : undefined;
  const receipt = previous && event && mission?.trace.find((step) => step.seq > event.queuedSeq && step.phase === "observe");
  const inject = (request: MissionEvent) => {
    if (!mission) return;
    op.mutate(async (publish) => {
      const queued = await missions.event(mission.mission_id, request);
      publish(queued);
      setBefore(mission);
      setEvent({ kind: request.kind, queuedSeq: queued.trace.at(-1)?.seq ?? 0 });
      return missions.run(mission.mission_id);
    });
  };
  return <Workspace title="Judge Mode" description="Give the agent a new objective, change its environment, and observe the persisted response." icon={RadioTower} actions={<MissionPicker selection={selection} />}>
    {mission && <Metrics>
      <Metric label="Environment" detail="Mission response">{missionLabels[mission.mode]}</Metric>
      <Metric label="Runtime status">{statusLabels[checkedStatus(mission)]}</Metric>
      <Metric label="Project day"><Num value={mission.day} unit="count" source="mission.day" /></Metric>
      <Metric label="World version"><Num value={mission.world_version} unit="count" source="mission.world_version" /></Metric>
    </Metrics>}
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.25fr)]">
      <div className="grid min-w-0 gap-4">
        <Panel title="Trial objective" detail="Use the same runtime and policy as Mission Control.">
          <Composer pending={op.isPending} disabled={replay || unavailable(list.error)} create={(objective) => op.mutate(() => missions.create(objective), { onSuccess: (m) => select(m.mission_id) })} />
          {(list.isError || list.isPending) && <div className="mt-3"><SourceState error={list.error} loading={list.isPending} subject="Mission API" /></div>}
        </Panel>
        <Panel title="Event injection" detail="Send a typed event to the selected mission.">
          {mission && !replay ? <EventForm key={id} project={project.data} mission={mission} pending={op.isPending} send={inject} /> :
            <Empty title={replay ? "Event replay is read-only" : "Select or create a mission"}>{replay ? "Recorded scenes remain available for inspection. Event injection requires the mission backend." : "Once selected, the mission can receive delay, evidence, expiry, failure, and restart events."}</Empty>}
          {op.isError && <div className="mt-3"><ErrorState error={op.error} /></div>}
        </Panel>
      </div>
      <Panel title="Replanning trace" detail="Follow the actual response after a mission event."
        action={mission && <Button variant="outline" size="sm" disabled={replay || op.isPending} onClick={() => op.mutate(() => missions.run(mission.mission_id))}><Play /> Run until blocked</Button>}>
        {view.isError && <SourceState error={view.error} subject="Mission trace" />}
        {previous && event && mission && (
          <div role="status" className="mb-3 rounded-lg border border-border bg-bg p-3 text-xs">
            <p className="font-medium">{eventLabels[event.kind]} {receipt?.summary.includes("rejected") ? "rejected" : receipt ? "processed" : "queued"}</p>
            {receipt && <p className="mt-1 text-fg-muted">{receipt.summary}</p>}
            <p className="mt-1 text-fg-muted">World version <Num value={previous.world_version} unit="count" source="pre-event mission.world_version" /> → <Num value={mission.world_version} unit="count" source="post-event mission.world_version" /> · {statusLabels[checkedStatus(previous)]} → {statusLabels[checkedStatus(mission)]}</p>
          </div>
        )}
        <ExecutionTrace key={id} trace={mission?.trace ?? []} />
      </Panel>
    </div>
    {mission && <Panel title={receipt ? "Decision after event" : "Current decision"} detail="Inspect the controller’s rationale and the recorded candidate values.">
      <Candidates decision={mission.last_decision} candidates={mission.last_decision?.candidates ?? mission.next_actions} previous={receipt ? previous?.last_decision?.candidates : undefined} />
    </Panel>}
    {isReplay() ? <RecordedScenario /> : <WorkLink to="/judge">Open project constraint and document sandbox</WorkLink>}
    <WorkLink to={missionLink("/missions", id)}>Open mission and authorization details</WorkLink>
  </Workspace>;
}
