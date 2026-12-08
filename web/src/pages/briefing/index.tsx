import { ArrowRight } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useCard, useJobDetails, useJobs, useMeta, useProject, useRecorded } from "@/api/hooks";
import type { Card as CardData, JobDetail, ProjectState, RestartResponse } from "@/api/types";
import { DotWhiskerChart } from "@/components/charts/DotWhiskerChart";
import { FrontierChart } from "@/components/charts/FrontierChart";
import { CHART } from "@/components/charts/palette";
import { LeverList } from "@/components/Name";
import { Num } from "@/components/Num";
import { PageHeader } from "@/components/PageHeader";
import { StatusLabel, type StatusTone } from "@/components/Status";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { TechnicalDetails, TechRow } from "@/components/TechnicalDetails";
import { Term } from "@/components/Term";
import { chainActivities, dayToDate, focusMilestone, frontierHighlights } from "@/lib/derive";
import { dropLongAsides, makeNamer, type Namer } from "@/lib/names";
import { cn } from "@/lib/utils";
import { chosenQuestion } from "@/pages/decision/select";
import { optionLabel, pickZeroImpact, trustJob } from "./select";

/**
 * Briefing: the story in pitch order, one finding per card. Each card has one headline number from the API,
 * one sentence, and a "See the proof" deep link into the panel that proves it. Nothing here is computed for
 * show: the cards pick values from GET /api/card, /api/project and /api/jobs (and, in replay, the recorded
 * restart and dispatch results).
 */
export default function BriefingPage() {
  const card = useCard();
  const project = useProject();
  const meta = useMeta();
  return (
    <div className="mx-auto flex max-w-[1200px] flex-col gap-6">
      <PageHeader
        title="Briefing"
        description={
          <>
            {meta.data?.project_name ?? "This project"}: what is late, why, what to do first, and the cheapest plan that is likely to
            land. Every number comes from {meta.data?.mode === "replay" ? "the recorded run" : "the backend"}; each card links to its proof.
          </>
        }
      />
      {card.isLoading || project.isLoading ? (
        <LoadingState label="Loading the briefing" rows={6} />
      ) : card.isError || !card.data ? (
        <ErrorState error={card.error} onRetry={() => void card.refetch()} />
      ) : (
        <Cards card={card.data} project={project.data} />
      )}
    </div>
  );
}

function Cards({ card, project }: { card: CardData; project?: ProjectState }) {
  const namer = makeNamer(project);
  return (
    <ol className="grid gap-5 lg:grid-cols-2" aria-label="Findings">
      <LateCard card={card} project={project} namer={namer} />
      <ZeroImpactCard card={card} namer={namer} />
      <AskCard card={card} namer={namer} />
      <ReserveCard card={card} namer={namer} />
      <ReliableCard card={card} project={project} namer={namer} />
      <TrustCard />
    </ol>
  );
}

function BriefCard({
  n,
  id,
  title,
  status,
  headline,
  headlineTone = "neutral",
  headlineCaption,
  children,
  visual,
  proof,
  tech,
  wide,
}: {
  n: number;
  id: string;
  title: string;
  status?: { tone: StatusTone; label: ReactNode };
  headline: ReactNode;
  headlineTone?: StatusTone;
  headlineCaption?: ReactNode;
  children: ReactNode;
  visual?: ReactNode;
  proof: { to: string; label: string };
  tech?: ReactNode;
  wide?: boolean;
}) {
  return (
    <li
      id={id}
      data-testid={`brief-${id}`}
      className={cn("flex min-w-0 flex-col gap-4 rounded-xl border border-border bg-surface p-6", wide && "lg:col-span-2")}
      aria-labelledby={`${id}-title`}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="flex size-6 items-center justify-center rounded-full bg-surface-2 text-xs font-semibold text-fg-muted" aria-hidden>
          {n}
        </span>
        <h2 id={`${id}-title`} className="t-section">
          {title}
        </h2>
        {status && (
          <StatusLabel tone={status.tone} className="ml-auto">
            {status.label}
          </StatusLabel>
        )}
      </div>
      <div className="flex flex-col gap-1">
        <div
          className={cn(
            "figure t-hero",
            headlineTone === "warning" && "text-warning",
            headlineTone === "success" && "text-success",
            headlineTone === "danger" && "text-danger",
          )}
          data-testid={`brief-${id}-headline`}
        >
          {headline}
        </div>
        {headlineCaption && <div className="text-sm text-fg-muted">{headlineCaption}</div>}
      </div>
      <p className="max-w-prose text-[0.9375rem] leading-relaxed">{children}</p>
      {visual}
      <div className="mt-auto flex flex-wrap items-end justify-between gap-3 pt-1">
        <Link
          to={proof.to}
          className="inline-flex items-center gap-1.5 rounded-md text-sm font-semibold text-fg underline decoration-border-strong underline-offset-4 hover:decoration-fg"
        >
          See the proof: {proof.label} <ArrowRight className="size-4" aria-hidden />
        </Link>
      </div>
      {tech && <TechnicalDetails>{tech}</TechnicalDetails>}
    </li>
  );
}

function Missing({ id, n, title, reason }: { id: string; n: number; title: string; reason: string }) {
  return (
    <li id={id} data-testid={`brief-${id}`} className="rounded-xl border border-border bg-surface p-6">
      <h2 className="t-section">
        <span className="mr-2 text-fg-muted">{n}</span>
        {title}
      </h2>
      <EmptyState title="Not available for this project" reason={reason} />
    </li>
  );
}

// 1 ------------------------------------------------------------------------------------------------ late
function LateCard({ card, project, namer }: { card: CardData; project?: ProjectState; namer: Namer }) {
  const m = focusMilestone(card.diagnose?.result);
  if (!m) return <Missing id="late" n={1} title="Is anything late?" reason={card.diagnose?.reason ?? "The diagnosis returned no milestone."} />;
  const late = m.slip_days > 0;
  const day0 = project?.day0_date;
  const steps = chainActivities(m.binding_chain).length;
  const name = namer.name(m.milestone_id);
  return (
    <BriefCard
      n={1}
      id="late"
      title={late ? `${name} is late` : `${name} is on time`}
      status={late ? { tone: "warning", label: "Late, proven" } : { tone: "success", label: "On time" }}
      headline={<Num value={m.slip_days} unit="days" source="diagnose.result.milestones[focus].slip_days" />}
      headlineTone={late ? "warning" : "success"}
      headlineCaption={late ? "late at the earliest possible finish" : "of slip"}
      proof={{ to: "/control-tower#chain", label: "the dependency chain" }}
      tech={
        <>
          <TechRow k="certificate">{m.certificate.kind}{m.certificate.total !== null && m.certificate.total !== undefined ? `, cycle total ${m.certificate.total}` : ""}</TechRow>
          <TechRow k="source">GET /api/card → diagnose.result.milestones[{m.milestone_id}]</TechRow>
          <TechRow k="certificate claim">{m.certificate.claim}</TechRow>
        </>
      }
    >
      The earliest {name} can finish is <strong>{dayToDate(m.earliest_day, day0) ?? `day ${m.earliest_day}`}</strong>; the owner requires{" "}
      <strong>{dayToDate(m.required_day, day0) ?? `day ${m.required_day}`}</strong>.{" "}
      {late && (
        <>
          A chain of {steps} activities, each backed by a quoted document, proves that no schedule does better: a{" "}
          <Term id="certificate">certificate</Term> an independent checker re-verifies.
        </>
      )}
    </BriefCard>
  );
}

// 2 ------------------------------------------------------------------------------------- zero impact
function ZeroImpactCard({ card, namer }: { card: CardData; namer: Namer }) {
  const rec = card.recover?.result;
  const e = pickZeroImpact(rec);
  if (!rec || !e)
    return (
      <Missing
        id="zero-impact"
        n={2}
        title="Money that would be wasted"
        reason={card.recover?.reason ?? "No lever outside the plan has a certified zero impact."}
      />
    );
  return (
    <BriefCard
      n={2}
      id="zero-impact"
      title={`${e.name} buys nothing`}
      status={{ tone: "success", label: "Certified zero impact" }}
      headline={<Num value={e.cost_usd} unit="usd" source={`recover.result.effects[${e.lever_id}].cost_usd`} />}
      headlineCaption={
        <>
          for <Num value={e.days_gained} unit="days" source={`recover.result.effects[${e.lever_id}].days_gained`} /> gained
        </>
      }
      proof={{ to: "/decision#spend", label: "what each lever buys" }}
      tech={
        <>
          <TechRow k="lever id">{e.lever_id}</TechRow>
          <TechRow k="source">GET /api/card → recover.result.effects[{e.lever_id}]</TechRow>
          <TechRow k="reason (raw)">{e.reason}</TechRow>
        </>
      }
    >
      {dropLongAsides(namer.humanize(e.reason))}. A <Term id="zero_impact">zero-impact certificate</Term> proves it, so the money can stay in
      the budget.
    </BriefCard>
  );
}

// 3 ---------------------------------------------------------------------------------------------- ask
function AskCard({ card, namer }: { card: CardData; namer: Namer }) {
  const q = chosenQuestion(card);
  const a = card.ask?.result;
  if (!a || !q)
    return <Missing id="ask" n={3} title="Ask before spending" reason={card.ask?.reason ?? "No question was valued by the decision analysis."} />;
  const worth = q.net_value > 0;
  return (
    <BriefCard
      n={3}
      id="ask"
      title={worth ? "Ask before spending" : "No question is worth asking"}
      headline={<Num value={q.net_value} unit="usd" digits={0} source={`ask.result.ask[${q.question_id}].net_value`} />}
      headlineCaption="expected saving from asking first, after the question's cost"
      proof={{ to: "/decision#ask", label: "the value of the question" }}
      tech={
        <>
          <TechRow k="question id">{q.question_id}</TechRow>
          <TechRow k="source">GET /api/card → ask.result.ask[{q.question_id}]</TechRow>
        </>
      }
    >
      <strong>{namer.question(q.question_id)}</strong> before buying anything. It costs{" "}
      <Num value={q.cost_usd} unit="usd" source={`ask.result.ask[${q.question_id}].cost_usd`} /> and{" "}
      <Num value={q.delay_days} unit="days" source={`ask.result.ask[${q.question_id}].delay_days`} />, and the answer changes what to buy
      {q.then && q.then.length > 1 ? ` in ${q.then.length} different ways` : ""}.
    </BriefCard>
  );
}

// 4 ------------------------------------------------------------------------------------------ reserve
function ReserveCard({ card, namer }: { card: CardData; namer: Namer }) {
  const a = card.ask?.result;
  const d = a?.decision;
  const q = chosenQuestion(card);
  if (!a || !d || !a.comparison?.length)
    return <Missing id="reserve" n={4} title="Reserve the option" reason={card.ask?.reason ?? "The decision analysis compared no options."} />;
  const reserved = d.reserve ?? [];
  const chosen = a.comparison.find((c) => c.chosen);
  const actNow = a.comparison.find((c) => c.option === "act now");
  const rows = [...a.comparison]
    .sort((x, y) => x.value - y.value)
    .map((c, i) => ({
      key: `${c.option}-${i}`,
      label: (
        <span className={cn(c.chosen && "font-semibold")}>
          {optionLabel(c.option)}
          {c.chosen ? " (recommended)" : ""}
        </span>
      ),
      text: `${optionLabel(c.option)}${c.chosen ? " (recommended)" : ""}: ${namer.humanize(c.detail)}`,
      value: c.value,
      color: c.chosen ? CHART.accent : undefined,
      note: namer.humanize(c.detail),
      source: `ask.result.comparison[${c.option}].value`,
    }));
  return (
    <BriefCard
      n={4}
      id="reserve"
      title={reserved.length ? "Reserve the option, then decide" : `Recommended: ${optionLabel(d.choice).toLowerCase()}`}
      headline={
        reserved.length && q?.reservation_cost_usd !== undefined ? (
          <Num value={q.reservation_cost_usd} unit="usd" source={`ask.result.ask[${q.question_id}].reservation_cost_usd`} />
        ) : (
          <Num value={d.value} unit="usd" digits={0} source="ask.result.decision.value" />
        )
      }
      headlineCaption={reserved.length ? "to hold the option while the answer comes in" : "expected cost of the recommended option"}
      proof={{ to: "/decision#reserve", label: "act, ask and reserve compared" }}
      visual={
        <DotWhiskerChart
          rows={rows}
          unit="usd"
          digits={0}
          mark="bar"
          valueLabel="Expected cost"
          caption="Expected total cost of each option (lower is better)"
        />
      }
      tech={
        <>
          <TechRow k="decision">{d.choice}{d.rule ? ` (${d.rule})` : ""}</TechRow>
          <TechRow k="source">GET /api/card → ask.result.decision, ask.result.comparison</TechRow>
        </>
      }
    >
      {reserved.length ? (
        <>
          Hold <strong><LeverList ids={reserved} /></strong> instead of buying it now. Expected cost{" "}
          <Num value={chosen?.value ?? d.value} unit="usd" digits={0} source="ask.result.decision.value" />
          {actNow && (
            <>
              {" "}against <Num value={actNow.value} unit="usd" digits={0} source="ask.result.comparison[act now].value" /> for buying now
            </>
          )}
          .
        </>
      ) : (
        <>{namer.humanize(chosen?.detail ?? d.choice)}.</>
      )}
    </BriefCard>
  );
}

// 5 ------------------------------------------------------------------------------------------ reliable
function ReliableCard({ card, project, namer }: { card: CardData; project?: ProjectState; namer: Namer }) {
  const risk = card.risk?.result;
  const chance = risk?.chance;
  const acc = chance?.accepted;
  const det = risk?.deterministic_plan;
  if (!risk || !chance)
    return <Missing id="reliable" n={5} title="The plan that is likely to land" reason={card.risk?.reason ?? "The risk analysis did not run."} />;
  return (
    <BriefCard
      n={5}
      id="reliable"
      wide
      title={acc ? "The cheapest plan that is actually likely to land" : "No plan reaches the reliability target"}
      status={acc ? { tone: "success", label: "Accepted at the target" } : { tone: "warning", label: "Below target" }}
      headline={
        acc ? (
          <Num value={acc.cost_usd} unit="usd" source="risk.result.chance.accepted.cost_usd" />
        ) : (
          <Num value={chance.best_achievable?.p_on_time} unit="prob" source="risk.result.chance.best_achievable.p_on_time" />
        )
      }
      headlineCaption={
        acc ? (
          <>
            <Num value={acc.validation.p_hat} unit="prob" source="risk.result.chance.accepted.validation.p_hat" /> chance on time; the{" "}
            <Term id="lcb">lower bound</Term> <Num value={acc.validation.lcb} unit="prob" digits={1} source="risk.result.chance.accepted.validation.lcb" /> clears
            the <Num value={chance.minimum} unit="prob" digits={0} source="risk.result.chance.minimum" /> target
          </>
        ) : (
          "best chance on time any plan reaches"
        )
      }
      proof={{ to: "/control-tower#frontier", label: "the cost vs reliability frontier" }}
      visual={
        risk.frontier?.length ? (
          <FrontierChart
            frontier={risk.frontier}
            highlights={frontierHighlights(risk)}
            target={chance.minimum ?? risk.minimum}
            project={project}
            source="risk.result.frontier"
            height={220}
            compact
          />
        ) : undefined
      }
      tech={
        <>
          <TechRow k="test">Wilson lower bound, Bonferroni over {chance.k_claims ?? "n/a"} claims (z = {chance.z?.toFixed(3) ?? "n/a"})</TechRow>
          <TechRow k="source">GET /api/card → risk.result.chance, risk.result.frontier</TechRow>
        </>
      }
    >
      {det && (
        <>
          The <Num value={det.cost_usd} unit="usd" source="risk.result.deterministic_plan.cost_usd" /> plan is on time on paper but lands on time
          only <Num value={det.p_on_time} unit="prob" digits={0} source="risk.result.deterministic_plan.p_on_time" /> of the time.{" "}
        </>
      )}
      {acc ? (
        <>
          The cheapest plan that reliably lands is <strong>{namer.levers(acc.lever_ids)}</strong>.
        </>
      ) : (
        <>{chance.reason ?? "No candidate's lower bound reached the target."}</>
      )}
    </BriefCard>
  );
}

// 6 --------------------------------------------------------------------------------------------- trust
function TrustCard() {
  const jobs = useJobs();
  const ids = (jobs.data ?? []).slice(0, 6).map((j) => j.job_id);
  const details = useJobDetails(ids);
  const loaded = details.filter((d) => d.data).map((d) => d.data as JobDetail);
  const job = trustJob(loaded);
  const restart = useRecorded<RestartResponse>(job ? `/api/jobs/${job.job_id}/restart` : undefined);
  const r = restart.data?.[0]?.response;
  if (jobs.isLoading || details.some((d) => d.isLoading))
    return (
      <li className="rounded-xl border border-border bg-surface p-6">
        <LoadingState label="Loading jobs" rows={2} />
      </li>
    );
  if (!job)
    return (
      <Missing
        id="trust"
        n={6}
        title="Approvals you can trust"
        reason={
          jobs.isError
            ? "The job list could not be loaded."
            : "No job has an approval yet. Start one in the AI Workspace; approvals and restarts appear here."
        }
      />
    );
  const inval = (job.invalidated_approvals ?? []) as { reason?: string }[];
  const reason = inval[0]?.reason;
  return (
    <BriefCard
      n={6}
      id="trust"
      title="Approvals you can trust"
      status={{ tone: "success", label: r ? "Restart verified" : "Approval re-checked" }}
      headline={
        r ? (
          <Num value={r.duplicate_messages} unit="count" source={`jobs/${job.job_id}/restart (recorded).duplicate_messages`} />
        ) : (
          <Num value={inval.length} unit="count" source={`jobs/${job.job_id}.invalidated_approvals.length`} />
        )
      }
      headlineCaption={r ? "duplicate emails after a crash and restart" : "approval invalidated by a change"}
      proof={{ to: "/decision#act", label: "the job and its approvals" }}
      tech={
        <>
          <TechRow k="job">{job.job_id}</TechRow>
          {reason && <TechRow k="invalidation">{reason}</TechRow>}
          <TechRow k="source">
            GET /api/jobs/{job.job_id}
            {r ? `; recorded POST /api/jobs/${job.job_id}/restart` : ""}
          </TechRow>
        </>
      }
    >
      {inval.length > 0 && (
        <>
          An approval was given, then a new email changed the plan before anything was sent, so the approval was{" "}
          <strong>invalidated automatically</strong> and a human had to approve the new <Term id="plan_hash">plan</Term>.{" "}
        </>
      )}
      {r && (
        <>
          Killed mid-run at step {r.crash_step} and restarted, the job resumed at step {r.resumed_at_step} and sent{" "}
          <Num value={r.mailbox_messages} unit="count" source={`jobs/${job.job_id}/restart (recorded).mailbox_messages`} /> emails, each exactly once.
        </>
      )}
    </BriefCard>
  );
}
