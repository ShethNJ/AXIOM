import { useState } from "react";
import { Link } from "react-router-dom";
import { useProject } from "@/api/hooks";
import type { Candidate, MissionView } from "@/api/mission";
import type { DiagnoseResult, Verdict } from "@/api/types";
import { Num } from "@/components/Num";
import { Candidates } from "./candidates";
import { Empty, humanize, Metric, Metrics, missionLink, Raw, WorkLink } from "./shared";
import { Timeline } from "./twin";
import { checkedStatus, numericTerm, statusLabels } from "./status";

type ScheduleProjection = { milestone_id: string; earliest_day: number; required_day: number; with_proposed_levers: boolean };
type PlanReference = { decision: string; candidate_id: string };

const candidateLabel = (c: Candidate) => {
  if (c.id === "act_now") return "Act now";
  if (c.id === "do_nothing") return "Accept the delay";
  if (c.kind === "reserve") return "Reserve and investigate";
  if (c.kind === "investigate") return "Investigate first";
  if (c.kind === "wait") return "Wait";
  return humanize(c.kind);
};

function economicTotal(candidate?: Candidate) {
  const estimate = candidate?.expected_loss_usd;
  if (!candidate || !estimate || estimate.source === "unknown" || candidate.kind === "complete" || candidate.id.startsWith("execute:")) return undefined;
  const remaining = estimate.value;
  const upfront = candidate.direct_cost_usd.value;
  return remaining != null && upfront != null ? remaining + upfront : undefined;
}

function DecisionCosts({ candidates, chosen }: { candidates: Candidate[]; chosen?: Candidate }) {
  const [inspected, setInspected] = useState<string>();
  const options = candidates.flatMap((candidate) => {
    const value = economicTotal(candidate);
    return value === undefined ? [] : [{ candidate, value }];
  }).sort((a, b) => a.value - b.value);
  if (!options.length) return null;
  const max = Math.max(1, ...options.map(({ value }) => value));
  const inspectedOption = options.find(({ candidate }) => candidate.id === (inspected ?? chosen?.id));
  const branches = inspectedOption?.candidate.params.then as { answer: string; p_answer: number; then_buy: string[] }[] | undefined;
  return <div className="mission-economics" role="group" aria-label="Modeled economic cost comparison">
    <h3>Expected cost by action</h3>
    <p>Upfront expenditure plus expected downstream loss.</p>
    <ul className="mission-costs">
      {options.map(({ candidate, value }) => <li key={candidate.id} data-chosen={candidate.id === chosen?.id}>
        <button type="button" aria-pressed={inspectedOption?.candidate.id === candidate.id} onClick={() => setInspected(candidate.id)}>
          <span className="mission-cost-label">
            <span>{candidateLabel(candidate)}{candidate.id.startsWith("ask:") && <small>{candidate.target}</small>}{!candidate.admissible && <small>Blocked</small>}</span>
            <b><Num value={value} unit="usd" source={"mission.last_decision.candidates." + candidate.id + ".expected_loss_usd + direct_cost_usd"} /></b>
          </span>
          <i aria-hidden><i style={{ width: Math.max(0, value / max * 100) + "%" }} /></i>
        </button>
      </li>)}
    </ul>
    {inspectedOption && <div className="mission-option-detail">
      <h4>{candidateLabel(inspectedOption.candidate)}{inspectedOption.candidate.id === chosen?.id ? " · selected" : ""}</h4>
      <p>{inspectedOption.candidate.expected_loss_usd?.note}</p>
      {inspectedOption.candidate.inadmissible_reasons.map((reason) => <p key={reason} className="text-danger">{reason}</p>)}
      {branches?.length ? <ul className="mission-branches">
        {branches.map((branch) => <li key={branch.answer}>
          <b><Num value={branch.p_answer} unit="prob" source="decision.candidates.params.then.p_answer" /></b>
          <span>{branch.answer}{branch.then_buy.length ? " · " + branch.then_buy.join(", ") : ""}</span>
        </li>)}
      </ul> : null}
    </div>}
  </div>;
}

function ScheduleDiagnosis({ diagnosis, checks }: { diagnosis: DiagnoseResult; checks: Verdict[] }) {
  const [selected, setSelected] = useState("");
  const milestone = diagnosis.milestones[0];
  if (!milestone) return <Empty title="Schedule could not be resolved" danger>Inspect the recorded contradictions and solver checks in the execution trace.</Empty>;
  const binding = new Set(milestone.binding_chain.flatMap(({ frm, to }) => [frm, to].map((item) => item.replace(/\.[sf]$/, ""))));
  const verdictsPassed = checks.length ? checks.every((check) => check.passed) : undefined;
  return <div className="space-y-4">
    <Metrics>
      <Metric label="Required date"><Num value={milestone.required_day} unit="day" source="trace.execute.diagnosis.milestones.required_day" /></Metric>
      <Metric label="Earliest modeled finish"><Num value={milestone.earliest_day} unit="day" source="trace.execute.diagnosis.milestones.earliest_day" /></Metric>
      <Metric label="Schedule slip"><Num value={milestone.slip_days} unit="days" source="trace.execute.diagnosis.milestones.slip_days" /></Metric>
      <Metric label="Engine checks">{verdictsPassed === undefined ? "Unavailable" : verdictsPassed ? "Passed" : "Needs review"}</Metric>
    </Metrics>
    <Timeline rows={diagnosis.schedule} critical={binding} deadline={milestone.required_day} recovery={undefined} selected={selected} onSelect={setSelected} />
    <details className="mission-result-details">
      <summary>Mathematical certificate and binding constraints</summary>
      <p>{milestone.certificate.claim}</p>
      <ul className="list-disc pl-5 text-sm">
        {milestone.binding_chain.map((edge, i) => <li key={edge.frm + edge.to + i}>{edge.description}</li>)}
      </ul>
      <Raw value={milestone.certificate} />
    </details>
  </div>;
}

export function MissionReport({ mission }: { mission: MissionView }) {
  const project = useProject().data;
  const status = checkedStatus(mission);
  const decision = mission.last_decision;
  const activeApproval = mission.pending_approvals[0];
  const request = activeApproval && [...mission.trace].reverse().find((step) =>
    step.phase === "request_approval" && (step.detail.plan as PlanReference | undefined)?.decision === activeApproval.decision_id);
  const proposed = request ? (request.detail.plan as PlanReference).candidate_id : decision?.chosen;
  const candidate = decision?.candidates.find((action) => action.id === proposed);
  const latestDiagnosis = [...mission.trace].reverse().find((step) => step.detail.diagnosis);
  const currentVerification = [...mission.trace].reverse().find((step) => step.phase === "verify" && step.decision_id === (request?.decision_id ?? decision?.id));
  const checks = (currentVerification?.detail.checks ?? []) as Verdict[];
  const projection = currentVerification?.detail.schedule_projection as ScheduleProjection | undefined;
  const title = status === "needs_clarification" ? "Resolve the open question"
    : status === "needs_human" ? "Review the objective"
      : status === "waiting_event" ? "Wait for new evidence"
        : latestDiagnosis ? "Find the schedule constraint"
          : candidate && candidate.kind !== "complete" ? candidateLabel(candidate)
            : statusLabels[status];
  const next = status === "needs_human" && mission.status === "done"
    ? "A specialist was unavailable, failed or requested input. Review the execution record."
    : latestDiagnosis && status === "done" ? "The temporal engine evaluated the deadline against the binding activities."
      : mission.reason;
  const idList = candidate ? [candidate.params.lever_ids, candidate.params.reserve, candidate.params.commit_now]
    .flatMap((value) => Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : []) : [];
  const leverNames = [...new Set(idList)].map((id) => project?.levers.find((lever) => lever.id === id)?.name ?? id);
  const value = economicTotal(candidate);
  const noAction = economicTotal(decision?.candidates.find((action) => action.id === "do_nothing"));
  const reliability = numericTerm(mission, "reliability", "p");
  return <div className="mission-result">
    <div className="mission-result-lead">
      <div>
        <span className="mission-mono">{statusLabels[status]}</span>
        <h3>{title}</h3>
        {next && <p>{next}</p>}
        {leverNames.length > 0 && <ul>{leverNames.map((name) => <li key={name}>{name}</li>)}</ul>}
        {candidate?.id.startsWith("ask:") && <p>Evidence to request from {project?.questions.find((question) => question.id === candidate.target)?.owner_role ?? candidate.target}.</p>}
      </div>
      {value !== undefined && <dl className="mission-value">
        <div><dt>Upfront cost</dt><dd><Num value={candidate?.direct_cost_usd.value} unit="usd" source="decision.candidates.direct_cost_usd" /></dd></div>
        <div><dt>Expected total</dt><dd><Num value={value} unit="usd" source="decision.candidates.direct_cost_usd + expected_loss_usd" /></dd></div>
        {noAction !== undefined && value < noAction && <div><dt>Expected saving vs accepting delay</dt><dd><Num value={noAction - value} unit="usd" source="decision expected cost difference vs do_nothing" /></dd></div>}
      </dl>}
    </div>
    {reliability !== undefined && <p className="mission-note">
      Target <Num value={reliability} unit="prob" source="contract.terms.reliability.p" /> was recorded in the goal contract. The economic decision path leaves this target unverified. <Link to={missionLink("/risk-lab", mission.mission_id)}>Evaluate a lower bound in the Risk &amp; Optimization Lab.</Link>
    </p>}
    {latestDiagnosis && <ScheduleDiagnosis key={latestDiagnosis.seq} diagnosis={latestDiagnosis.detail.diagnosis as DiagnoseResult} checks={(latestDiagnosis.detail.checks ?? []) as Verdict[]} />}
    {decision && <DecisionCosts key={decision.id} candidates={decision.candidates} chosen={candidate} />}
    {projection && <div className="mission-schedule-readout">
      <div><span>Required by</span><b><Num value={projection.required_day} unit="day" source="trace.verify.schedule_projection.required_day" /></b></div>
      <div><span>{projection.with_proposed_levers ? "Nominal finish with proposed changes" : "Nominal finish before any purchase"}</span><b><Num value={projection.earliest_day} unit="day" source="trace.verify.schedule_projection.earliest_day" /></b></div>
      <p>Uses the modeled activity durations. Weather and supplier uncertainty can change the actual finish.</p>
    </div>}
    {decision && <details className="mission-result-details">
      <summary>Compare alternatives and assumptions</summary>
      <Candidates decision={decision} chosen={proposed} />
    </details>}
    {checks.length > 0 && <details className="mission-result-details">
      <summary>Mathematical checks and evidence</summary>
      <ul className="space-y-2">{checks.map((check) => <li key={check.check} className="text-sm"><b>{check.passed ? "Passed" : "Blocked"}</b> · {check.check}{check.detail && <div className="text-fg-muted">{check.detail}</div>}</li>)}</ul>
      <WorkLink to={missionLink("/trust-center", mission.mission_id)}>Inspect evidence and action certificates</WorkLink>
    </details>}
  </div>;
}
