import { ArrowLeft, ArrowRight, Check, CircleHelp, Clock3, FileText, GitBranch, Network, Pause, Play, ShieldCheck, Workflow } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { Candidate } from "@/api/mission";
import { money, objectiveUrl, useAlpha, useWalkthrough, type WalkthroughRecord } from "./data";

const STEPS = [
  { short: "Objective", title: "Start with the date that matters", icon: FileText, description: "The project manager describes the deadline risk and what each late day costs. Axiom starts from that objective." },
  { short: "Constraints", title: "Turn the objective into constraints", icon: Workflow, description: "The rules interpreter identifies the milestone and models the financial impact of arriving late." },
  { short: "Plan", title: "Build a plan to answer it", icon: GitBranch, description: "The conductor orders the work so scheduling and economics can inform the next action." },
  { short: "Specialists", title: "Choose the capabilities to use", icon: Network, description: "The execution plan names the intended specialist capabilities. The trace shows the computations the runtime actually observed." },
  { short: "Evidence", title: "Trace the delay to its source", icon: FileText, description: "The schedule identifies the binding chain. A shipment can slip without moving the commissioning date if its path has slack." },
  { short: "Optimize", title: "Find a route back to the deadline", icon: Clock3, description: "The nominal recovery search tests combinations of interventions. The risk engine separately models uncertain durations." },
  { short: "Compare", title: "Compare buying, asking and waiting", icon: CircleHelp, description: "A cheaper commitment today can preserve the option to act after the supplier responds." },
  { short: "Verify", title: "Check the proposed action", icon: ShieldCheck, description: "The runtime checks the request and sends it to a human with a plan-specific approval. Approved actions emit a certificate." },
  { short: "Authorize", title: "Reserve transport and ask the inspector", icon: Check, description: "The recorded human approves the reservation and the question. The demo writes the actions to a simulated outbox." },
  { short: "Adapt", title: "Respond when the facts change", icon: GitBranch, description: "A new transformer delay makes the earlier decision stale. Axiom rebuilds the decision and requests fresh approval." },
] as const;

const words = (value: string) => value.replaceAll("_", " ");
const total = (candidate: Candidate) => candidate.expected_loss_usd?.value == null || candidate.direct_cost_usd.value == null
  ? null : candidate.expected_loss_usd.value + candidate.direct_cost_usd.value;

function PolicyBars({ record }: { record: WalkthroughRecord }) {
  const options = record.first.candidates.filter((candidate) => candidate.admissible && ["execute", "reserve", "escalate", "investigate"].includes(candidate.kind) && total(candidate) != null);
  const max = Math.max(...options.map((candidate) => total(candidate) ?? 0), 1);
  const labels: Partial<Record<Candidate["kind"], string>> = { execute: "Buy recovery now", escalate: "Accept the delay", reserve: "Reserve and investigate", investigate: "Investigate" };
  return <div className="fx-policy-bars">{options.map((candidate) => <div key={candidate.id} className={candidate.id === record.first.choice ? "fx-policy-chosen" : undefined}>
    <span>{labels[candidate.kind]}</span><strong>{money(total(candidate))}</strong>
    <i style={{ width: `${(total(candidate) ?? 0) / max * 100}%` }} />
  </div>)}<small>Modeled direct cost plus expected remaining loss</small></div>;
}

function StageView({ step, record }: { step: number; record: WalkthroughRecord }) {
  const alpha = useAlpha().data;
  const diagnosis = alpha?.card.diagnose.result;
  const milestone = diagnosis?.milestones[0];
  const plan = alpha?.card.recover.result.best_plan;
  const chosen = record.first.candidates.find((candidate) => candidate.id === record.first.choice);
  const revised = record.revised.candidates.find((candidate) => candidate.id === record.revised.choice);
  const checks = record.first.trace.find((item) => item.phase === "verify")?.detail.checks;
  const planTrace = record.first.trace.find((item) => Array.isArray(item.detail.plan_dag));
  const source = milestone?.binding_chain.flatMap((constraint) => constraint.sources ?? []).find((ref) => ref.quote);
  const activity = alpha?.project.activities.find((candidate) => candidate.id === record.event.payload.activity);
  if (step === 0) return <blockquote className="fx-mission-letter"><FileText size={21} /><p>“{record.objective}”</p><cite>Project manager · Synthetic Project Alpha</cite></blockquote>;
  if (step === 1) return <dl className="fx-contract-list">{record.terms.filter((term) => term.source !== "assumed").map((term) => <div key={term.id}><dt>{words(term.kind)}</dt><dd>{term.kind === "delay_cost" && typeof term.params.usd_per_day === "number" ? `${money(term.params.usd_per_day)} per late day` : term.text || String(term.params.milestone ?? term.subject)}</dd></div>)}</dl>;
  if (step === 2) return <ol className="fx-plan-steps">{["Diagnose the milestone", "Model recovery", "Value new information", "Monitor changes"].map((label, i) => <li key={label}><span>{String(i + 1).padStart(2, "0")}</span>{label}</li>)}</ol>;
  if (step === 3) return <div className="fx-trace-snippet"><Network size={32} /><strong>Capability composition</strong><p>{planTrace?.summary.replace(/^capability composition: /, "") ?? "No composition events were recorded."}</p><details><summary>Inspect the recorded plan</summary><pre>{JSON.stringify(planTrace?.detail.plan_dag, null, 2)}</pre></details></div>;
  if (step === 4) return <div className="fx-evidence-strip"><div><span>Required finish</span><strong>{milestone?.required_day == null ? "—" : `Day ${milestone.required_day}`}</strong></div><div><span>Nominal finish</span><strong>{milestone?.earliest_day == null ? "—" : `Day ${milestone.earliest_day}`}</strong></div>{source && <blockquote>“{source.quote}” <cite>{source.doc_id} · Source excerpt</cite></blockquote>}</div>;
  if (step === 5) return <div className="fx-recovery-feature"><span>Least-cost nominal recovery</span><strong>{money(plan?.cost_usd)}</strong>{plan && <p>Commissioning on day {plan.new_earliest_day}, under nominal durations.</p>}<ul>{plan?.lever_ids.map((id) => <li key={id}><Check size={15} />{alpha?.project.levers.find((lever) => lever.id === id)?.name ?? id}</li>)}</ul></div>;
  if (step === 6) return <PolicyBars record={record} />;
  if (step === 7) return <div className="fx-verdict-list">{Array.isArray(checks) && checks.map((check: { check: string; passed: boolean; detail: string }) => <div key={check.check}><ShieldCheck size={19} /><span><strong>{words(check.check)}</strong><small>{check.detail}</small></span><b>{check.passed ? "Passed" : "Review"}</b></div>)}</div>;
  if (step === 8) return <div className="fx-recovery-feature"><span>Upfront commitment · simulated</span><strong>{money(chosen?.direct_cost_usd.value)}</strong><p>{record.certificateVerdict.passed ? "The independent action-certificate check passed." : "The recorded certificate requires review."}</p><details><summary>Inspect certificate verdict</summary><p>{record.certificateVerdict.detail}</p></details></div>;
  return <div className="fx-recovery-feature"><span>New evidence · {activity?.name ?? record.event.payload.activity}</span><strong>+{record.event.payload.days} days</strong><p>Revised action: <b>{revised?.kind === "execute" ? "Buy recovery now" : words(revised?.kind ?? "review")}</b>. Modeled direct cost {money(revised?.direct_cost_usd.value)}. A fresh human decision is pending.</p></div>;
}

export function Walkthrough({ heading = true }: { heading?: boolean }) {
  const record = useWalkthrough();
  const [params] = useSearchParams();
  const [step, setStep] = useState(() => Math.min(STEPS.length - 1, Math.max(0, Math.trunc(Number(params.get("stage"))) || 0)));
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (!playing) return;
    const timer = window.setTimeout(() => {
      if (step >= STEPS.length - 1) setPlaying(false);
      else setStep(step + 1);
    }, 5500);
    return () => window.clearTimeout(timer);
  }, [playing, step]);
  const current = STEPS[step];
  function seek(index: number) {
    setPlaying(false);
    setStep(index);
  }
  return <section id="walkthrough" className="fx-wrap fx-section fx-walkthrough">
    {heading && <div className="fx-section-head"><div><p className="fx-eyebrow">Project Alpha</p><h2>A deadline at risk.</h2></div><p>Follow a synthetic construction mission from the first objective to a decision that changes with the evidence.</p></div>}
    <div className="fx-walk">
      <header className="fx-walk-top"><span><span className="fx-indicator" /> Recorded mission</span><span>Project Alpha · Synthetic data</span></header>
      <div className="fx-stage" aria-live={playing ? "off" : "polite"}>
        <div className="fx-stage-copy"><current.icon size={22} /><span className="fx-eyebrow">{current.short}</span><h3>{current.title}</h3><p>{current.description}</p>{step === STEPS.length - 1 && record.data && <Link to={objectiveUrl(record.data.objective)} className="fx-text-link">Run this objective</Link>}</div>
        <div className="fx-stage-view" key={step}>{record.data ? <StageView step={step} record={record.data} /> : <p role="status">{record.isError ? "The mission recording is unavailable." : "Loading the recorded mission…"}</p>}</div>
      </div>
      <div className="fx-timeline">
        <div className="fx-timeline-controls">
          <button className="fx-play" type="button" aria-label={playing ? "Pause walkthrough" : "Play walkthrough"} onClick={() => { if (!playing && step === STEPS.length - 1) setStep(0); setPlaying(!playing); }}>{playing ? <Pause size={18} /> : <Play size={17} />}</button>
          <button type="button" aria-label="Previous stage" disabled={step === 0} onClick={() => seek(step - 1)}><ArrowLeft size={17} /></button>
          <button type="button" aria-label="Next stage" disabled={step === STEPS.length - 1} onClick={() => seek(step + 1)}><ArrowRight size={17} /></button>
          <input type="range" min={0} max={STEPS.length - 1} step={1} value={step} onChange={(event) => seek(Number(event.target.value))} aria-label="Walkthrough stage" aria-valuetext={current.short} />
          <output>{String(step + 1).padStart(2, "0")} / {STEPS.length}</output>
        </div>
        <div className="fx-timeline-steps" aria-label="Walkthrough stages">{STEPS.map(({ short }, index) => <button type="button" key={short} aria-current={index === step ? "step" : undefined} onClick={() => seek(index)}>{short}</button>)}</div>
      </div>
    </div>
  </section>;
}
