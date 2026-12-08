import { AlertTriangle, CheckCircle2, ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Card as CardData, MilestoneStatus, ProjectState, RiskEstimate, ScheduleResponse } from "@/api/types";
import { useCard, useMeta, useProject, useSchedule } from "@/api/hooks";
import { Checks } from "@/components/Checks";
import { FrontierChart } from "@/components/charts/FrontierChart";
import { Gantt } from "@/components/charts/Gantt";
import { Kpi } from "@/components/Kpi";
import { LeverChips } from "@/components/LeverChips";
import { Num } from "@/components/Num";
import { PageHeader } from "@/components/PageHeader";
import { Quote } from "@/components/Quote";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Term } from "@/components/Term";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { chainActivities, checksFor, dayToDate, focusMilestone, frontierHighlights, sameSet, uniqueSources } from "@/lib/derive";
import { cn } from "@/lib/utils";

export default function ControlTowerPage() {
  const card = useCard();
  const project = useProject();
  const meta = useMeta();
  return (
    <div className="mx-auto flex max-w-[1400px] flex-col gap-5">
      <PageHeader
        title="Control Tower"
        description="Is the milestone late, and why? What is the cheapest certified fix, and how likely is it to land on time?"
      />
      {card.isLoading ? (
        <LoadingState label="Loading the decision card (GET /api/card)" rows={4} />
      ) : card.isError || !card.data ? (
        <ErrorState error={card.error} onRetry={() => void card.refetch()} />
      ) : (
        <Tower card={card.data} project={project.data} today={meta.data?.today} />
      )}
    </div>
  );
}

function Tower({ card, project, today }: { card: CardData; project?: ProjectState; today?: number }) {
  const d = card.diagnose?.result;
  const m = focusMilestone(d);
  const day0 = project?.day0_date;
  if (!d || !m) return <EmptyState title="No milestone diagnosed" reason="The diagnose envelope has no milestones." />;
  return (
    <>
      {card.diagnose.needs_human && (
        <ErrorState error={new Error(`diagnose needs a human: ${card.diagnose.reason ?? "no reason given"}`)} />
      )}
      <HealthRow card={card} m={m} day0={day0} />
      <Reliability card={card} project={project} />
      <Card>
        <CardHeader>
          <CardTitle>Schedule: early start to early finish, with float</CardTitle>
          <CardDescription>
            Hover over or focus a bar to see its dates, its <Term id="total_float" /> and the quotes it rests on. Arrow keys move
            between rows.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <ScheduleGantt m={m} project={project} today={today} />
        </CardContent>
      </Card>
      <div className="grid gap-5 xl:grid-cols-2">
        <CriticalDependencies card={card} m={m} />
        <Recovery card={card} project={project} />
      </div>
    </>
  );
}

function HealthRow({ card, m, day0 }: { card: CardData; m: MilestoneStatus; day0?: string }) {
  const risk = card.risk?.result;
  const rec = card.recover?.result;
  const chance = risk?.chance;
  const accepted = chance?.accepted;
  const late = m.slip_days > 0;
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <Kpi
        label={
          <>
            <Term id="delta_star">Days late (Δ*)</Term> · {m.milestone_id}
          </>
        }
        tone={late ? "danger" : "success"}
        value={<Num value={m.slip_days} unit="days" source="diagnose.result.milestones[focus].slip_days" />}
        sub={
          <>
            earliest finish <Num value={m.earliest_day} unit="day" source="diagnose.result.milestones[focus].earliest_day" /> (
            {dayToDate(m.earliest_day, day0) ?? "date n/a"}); required by{" "}
            <Num value={m.required_day} unit="day" source="diagnose.result.milestones[focus].required_day" /> (
            {dayToDate(m.required_day, day0) ?? "date n/a"})
          </>
        }
      />
      <Kpi
        label={
          <>
            <Term id="p_on_time">P(on time)</Term> if nothing is done
          </>
        }
        tone={risk?.nominal && risk.minimum !== undefined && risk.nominal.p_on_time < risk.minimum ? "danger" : "neutral"}
        value={
          risk?.nominal ? (
            <Num value={risk.nominal.p_on_time} unit="prob" source="risk.result.nominal.p_on_time" />
          ) : (
            <span className="text-base text-fg-subtle">not modelled</span>
          )
        }
        sub={
          risk?.nominal ? (
            <>
              median finish <Num value={risk.nominal.p50_day} unit="day" source="risk.result.nominal.p50_day" />; P90{" "}
              <Num value={risk.nominal.p90_day} unit="day" source="risk.result.nominal.p90_day" />
            </>
          ) : (
            (card.risk?.reason ?? "the risk analyzer returned no nominal estimate")
          )
        }
      />
      <Kpi
        label="Cheapest certified recovery"
        tone="accent"
        value={
          rec?.best_plan ? (
            <Num value={rec.best_plan.cost_usd} unit="usd" source="recover.result.best_plan.cost_usd" />
          ) : (
            <span className="text-base text-fg-subtle">none</span>
          )
        }
        sub={
          rec?.best_plan ? (
            <>
              finishes <Num value={rec.best_plan.new_earliest_day} unit="day" source="recover.result.best_plan.new_earliest_day" />{" "}
              with nominal durations; {rec.best_plan.lever_ids.length} levers
            </>
          ) : (
            (rec?.infeasible_reason ?? "no recovery plan reported")
          )
        }
      />
      <Kpi
        label="Cheapest plan reliable at the target"
        tone={accepted ? "success" : "danger"}
        value={
          accepted ? (
            <Num value={accepted.cost_usd} unit="usd" source="risk.result.chance.accepted.cost_usd" />
          ) : (
            <span className="text-base">none accepted</span>
          )
        }
        sub={
          accepted ? (
            <>
              <Term id="lcb">LCB</Term>{" "}
              <Num value={accepted.validation.lcb} unit="prob" digits={2} source="risk.result.chance.accepted.validation.lcb" /> ≥ target{" "}
              <Num value={chance?.minimum} unit="prob" digits={0} source="risk.result.chance.minimum" />
            </>
          ) : (
            (chance?.reason ?? "no candidate's lower bound reached the target")
          )
        }
      />
    </div>
  );
}

function EstimateRow({ name, est, src, tone }: { name: ReactNode; est?: RiskEstimate | null; src: string; tone?: "success" }) {
  if (!est) {
    return (
      <tr className="border-b border-border">
        <td className="py-2 pr-3">{name}</td>
        <td colSpan={6} className="px-2 text-fg-subtle">
          not reported by the risk analyzer
        </td>
      </tr>
    );
  }
  return (
    <tr className={cn("border-b border-border", tone === "success" && "bg-success-soft/40")}>
      <td className="py-2 pr-3 align-top">{name}</td>
      <td className="px-2 align-top">
        <Num value={est.cost_usd} unit="usd" source={`${src}.cost_usd`} />
      </td>
      <td className="px-2 align-top font-medium">
        <Num value={est.p_on_time} unit="prob" source={`${src}.p_on_time`} />
      </td>
      <td className="px-2 align-top">
        <Num value={est.p_on_time_lcb ?? est.validation?.lcb} unit="prob" digits={2} source={`${src}.p_on_time_lcb`} />
      </td>
      <td className="px-2 align-top">
        <Num value={est.p50_day} unit="day" source={`${src}.p50_day`} />
      </td>
      <td className="px-2 align-top">
        <Num value={est.p90_day} unit="day" source={`${src}.p90_day`} />
      </td>
      <td className="px-2 align-top">
        <Num value={est.expected_days_late} unit="days" digits={2} source={`${src}.expected_days_late`} />
      </td>
    </tr>
  );
}

function Reliability({ card, project }: { card: CardData; project?: ProjectState }) {
  const risk = card.risk?.result;
  if (!risk) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Milestone reliability</CardTitle>
        </CardHeader>
        <CardContent>
          <EmptyState title="No risk model" reason={card.risk?.reason ?? "The risk analyzer was not run."} />
        </CardContent>
      </Card>
    );
  }
  const det = risk.deterministic_plan;
  const rel = risk.best_plan;
  const differ = det && rel && !sameSet(det.lever_ids, rel.lever_ids);
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>Milestone reliability: {risk.milestone_name ?? risk.milestone_id}</CardTitle>
          <Badge variant="neutral">{risk.label ?? "modeled"}</Badge>
          {risk.scenario_count !== undefined && <Badge variant="outline">{risk.scenario_count} scenarios</Badge>}
        </div>
        <CardDescription>
          The deterministic plan meets the date only when every duration takes its nominal value. The reliable plan is the
          cheapest plan whose validated <Term id="lcb">lower bound</Term> reaches the target of{" "}
          <Num value={risk.minimum} unit="prob" digits={0} source="risk.result.minimum" /> (target source: {risk.target_source ?? "n/a"}).
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="overflow-x-auto">
          <table className="w-full text-sm tabular">
            <thead className="text-left text-xs text-fg-subtle">
              <tr className="border-b border-border">
                <th className="py-1.5 pr-3 font-medium">Plan</th>
                <th className="px-2 font-medium">Lever cost</th>
                <th className="px-2 font-medium">
                  <Term id="p_on_time">P(on time)</Term>
                </th>
                <th className="px-2 font-medium">
                  <Term id="lcb">LCB</Term>
                </th>
                <th className="px-2 font-medium">P50 finish</th>
                <th className="px-2 font-medium">P90 finish</th>
                <th className="px-2 font-medium">E[days late]</th>
              </tr>
            </thead>
            <tbody>
              <EstimateRow name={<span className="text-fg-muted">Do nothing</span>} est={risk.nominal} src="risk.result.nominal" />
              <EstimateRow
                name={
                  <div>
                    <div className="font-medium">Deterministic plan</div>
                    <LeverChips ids={det?.lever_ids} project={project} />
                  </div>
                }
                est={det}
                src="risk.result.deterministic_plan"
              />
              <EstimateRow
                name={
                  <div>
                    <div className="font-medium">Reliable plan at the target</div>
                    <LeverChips ids={rel?.lever_ids} project={project} />
                  </div>
                }
                est={rel}
                src="risk.result.best_plan"
                tone="success"
              />
            </tbody>
          </table>
        </div>
        {differ && (
          <p className="flex items-start gap-2 text-sm">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-danger" aria-hidden />
            <span>
              The plan that is on time on paper lands on time with a modelled probability of only{" "}
              <Num value={det.p_on_time} unit="prob" source="risk.result.deterministic_plan.p_on_time" className="font-semibold" />.
              Meeting the target takes a different lever set, which costs{" "}
              <Num value={rel.cost_usd} unit="usd" source="risk.result.best_plan.cost_usd" className="font-semibold" />.
            </span>
          </p>
        )}
        {risk.policy_note && <p className="text-xs text-fg-subtle">{risk.policy_note}</p>}
      </CardContent>
    </Card>
  );
}

function ScheduleGantt({ m, project, today }: { m: MilestoneStatus; project?: ProjectState; today?: number }) {
  const sched = useSchedule();
  if (sched.isLoading) return <LoadingState label="Loading the schedule (GET /api/schedule)" />;
  if (sched.isError || !sched.data) return <ErrorState error={sched.error} onRetry={() => void sched.refetch()} />;
  const s: ScheduleResponse = sched.data;
  if (!s.schedule?.length) return <EmptyState title="No schedule rows" reason="The diagnose result has no activities." />;
  const fm = focusMilestone(s) ?? m;
  return (
    <Gantt
      rows={s.schedule}
      milestones={s.milestones}
      chain={fm.binding_chain}
      chainActivities={chainActivities(fm.binding_chain)}
      project={project}
      today={today}
      source="schedule.schedule"
    />
  );
}

function CriticalDependencies({ card, m }: { card: CardData; m: MilestoneStatus }) {
  const cert = m.certificate;
  const checks = checksFor(card.diagnose).filter((c) => c.check.endsWith(`:${m.milestone_id}`));
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          Critical dependencies: the <Term id="binding_chain">binding chain</Term>
        </CardTitle>
        <CardDescription>Each link is a constraint taken from a document. Code checks every quote against its source span.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ol className="flex flex-col">
          {m.binding_chain.map((c, i) => {
            const fresh = uniqueSources(c.sources ?? []);
            return (
              <li key={i} className="flex gap-3">
                <div className="flex flex-col items-center">
                  <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", c.kind === "deadline" ? "bg-danger" : "bg-chart-accent")} aria-hidden />
                  {i < m.binding_chain.length - 1 && <span className="w-px flex-1 bg-border-strong" aria-hidden />}
                </div>
                <div className="min-w-0 flex-1 pb-3">
                  <div className="flex flex-wrap items-baseline gap-2 text-sm">
                    <Badge variant={c.kind === "deadline" ? "danger" : "neutral"}>{c.kind}</Badge>
                    <span className="font-medium">{c.description}</span>
                  </div>
                  {fresh.length > 0 && (
                    <div className="mt-1 flex flex-col gap-1">
                      {fresh.map((s) => (
                        <Quote key={`${s.doc_id}:${s.start}`} s={s} />
                      ))}
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
        <div
          className={cn(
            "rounded-md border px-3 py-2.5",
            cert.kind === "infeasible" ? "border-danger/40 bg-danger-soft" : "border-success/40 bg-success-soft",
          )}
        >
          <div className="flex flex-wrap items-center gap-2 text-sm font-semibold">
            <ShieldCheck className="size-4" aria-hidden />
            <Term id="certificate">Certificate</Term>: {cert.kind}
            {cert.total !== null && cert.total !== undefined && (
              <span className="tabular font-normal">
                (cycle total <Num value={cert.total} unit="none" source="diagnose.result.milestones[focus].certificate.total" />)
              </span>
            )}
          </div>
          <p className="mt-1 text-xs">{cert.claim}</p>
        </div>
        <div>
          <div className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Independent checker</div>
          <Checks checks={checks.length ? checks : checksFor(card.diagnose)} />
        </div>
        <Link to="/decision" className="text-sm text-accent underline-offset-4 hover:underline">
          See the full reasoning in Decision Intelligence
        </Link>
      </CardContent>
    </Card>
  );
}

function Recovery({ card, project }: { card: CardData; project?: ProjectState }) {
  const rec = card.recover?.result;
  const risk = card.risk?.result;
  if (!rec)
    return <EmptyState title="No recovery analysis" reason={card.recover?.reason ?? "recover was not run (it needs levers)."} />;
  const best = rec.best_plan;
  const chance = risk?.chance;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Recovery expenditure</CardTitle>
        <CardDescription>{rec.optimality_scope || card.recover.optimality_scope || "Optimality scope not stated."}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {best ? (
          <div className="rounded-md border border-accent/40 bg-accent-soft px-3 py-2.5">
            <div className="flex flex-wrap items-baseline gap-x-2 text-sm">
              <span className="font-semibold">Cheapest certified plan:</span>
              <Num value={best.cost_usd} unit="usd" source="recover.result.best_plan.cost_usd" className="font-semibold" />
              <span className="text-fg-muted">
                finishes <Num value={best.new_earliest_day} unit="day" source="recover.result.best_plan.new_earliest_day" />
              </span>
            </div>
            <LeverChips ids={best.lever_ids} project={project} className="mt-1.5" />
          </div>
        ) : (
          <EmptyState title="No plan restores the date" reason={rec.infeasible_reason ?? "recover reported no feasible plan."} />
        )}
        <div className="overflow-x-auto">
          <table className="w-full text-xs tabular">
            <caption className="sr-only">What each lever gains on its own</caption>
            <thead className="text-left text-fg-subtle">
              <tr className="border-b border-border">
                <th className="py-1.5 pr-3 font-medium">Lever (bought alone)</th>
                <th className="px-2 font-medium">Price</th>
                <th className="px-2 font-medium">Days gained</th>
                <th className="px-2 font-medium">Verdict</th>
              </tr>
            </thead>
            <tbody>
              {rec.effects.map((e) => {
                const inPlan = !!best?.lever_ids.includes(e.lever_id);
                const wasted = e.zero_impact && !inPlan;
                return (
                  <tr key={e.lever_id} className={cn("border-b border-border", wasted && "bg-danger-soft/40", inPlan && "bg-accent-soft/50")}>
                    <td className="py-1.5 pr-3">
                      <div className="font-medium">{e.name}</div>
                      {e.zero_impact && <div className="text-fg-muted">{e.reason}</div>}
                    </td>
                    <td className="px-2 align-top">
                      <Num value={e.cost_usd} unit="usd" source={`recover.result.effects[${e.lever_id}].cost_usd`} />
                    </td>
                    <td className="px-2 align-top">
                      <Num value={e.days_gained} unit="days" source={`recover.result.effects[${e.lever_id}].days_gained`} />
                    </td>
                    <td className="px-2 align-top">
                      {inPlan ? (
                        <Badge variant="accent">
                          <CheckCircle2 className="size-3" aria-hidden /> in plan{e.zero_impact ? " (gains only in combination)" : ""}
                        </Badge>
                      ) : e.zero_impact ? (
                        <Badge variant="danger">
                          <Term id="zero_impact">zero impact</Term>&nbsp;· certified
                        </Badge>
                      ) : (
                        <span className="text-fg-subtle">not in plan</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div>
          <div className="mb-1 text-sm font-semibold">Cost vs reliability frontier</div>
          {risk?.frontier && risk.frontier.length > 0 ? (
            <FrontierChart
              frontier={risk.frontier}
              highlights={frontierHighlights(risk)}
              target={chance?.minimum ?? risk.minimum}
              project={project}
              source="risk.result.frontier"
            />
          ) : (
            <EmptyState
              title="No frontier"
              reason={card.risk?.reason ?? "The risk analyzer returned no frontier (it needs duration distributions)."}
            />
          )}
        </div>
      </CardContent>
    </Card>
  );
}
