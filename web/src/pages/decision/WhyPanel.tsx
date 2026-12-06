import { useMutation } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { api } from "@/api/client";
import type { Card as CardData, DiagnoseResult, ProjectState } from "@/api/types";
import { Checks } from "@/components/Checks";
import { DecisionPanel } from "@/components/DecisionPanel";
import { Num } from "@/components/Num";
import { Quote } from "@/components/Quote";
import { ErrorState } from "@/components/states";
import { Term } from "@/components/Term";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { WhyRight } from "@/components/WhyRight";
import { chainActivities, dayToDate, focusMilestone, uniqueSources } from "@/lib/derive";

export function WhyPanel({ card, project }: { card: CardData; project?: ProjectState }) {
  const d = card.diagnose.result;
  const m = focusMilestone(d);
  const verify = useMutation({ mutationFn: () => api.envelope<DiagnoseResult>("diagnose") });
  if (!m) return null;
  const acts = chainActivities(m.binding_chain);
  const cert = m.certificate;
  const relax = d.relaxation?.[m.milestone_id];
  const durations = m.binding_chain.filter((c) => c.kind === "duration");
  const deadline = m.binding_chain.find((c) => c.kind === "deadline");
  const sources = uniqueSources(m.binding_chain.flatMap((c) => c.sources ?? []));
  const fresh = verify.data ? focusMilestone(verify.data.result) : undefined;
  return (
    <DecisionPanel
      id="why"
      tag="WHY"
      title={`${m.milestone_id} is ${m.slip_days > 0 ? "late" : "on time"}`}
      verdict={
        m.slip_days > 0 ? (
          <span>
            Earliest finish <Num value={m.earliest_day} unit="day" source="diagnose…earliest_day" className="font-semibold" /> (
            {dayToDate(m.earliest_day, project?.day0_date)}) against a required{" "}
            <Num value={m.required_day} unit="day" source="diagnose…required_day" className="font-semibold" /> (
            {dayToDate(m.required_day, project?.day0_date)}):{" "}
            <span className="font-semibold text-danger">
              <Num value={m.slip_days} unit="days" source="diagnose…slip_days" /> late
            </span>
            , proven by a certificate.
          </span>
        ) : (
          <span>The milestone meets its required day in the stated network.</span>
        )
      }
      description="The binding chain fixes the earliest finish. Every link quotes its document."
    >
      <div className="flex flex-wrap items-center gap-1 text-xs">
        {acts.map((a, i) => (
          <span key={a} className="flex items-center gap-1">
            <span className="rounded border border-accent/50 bg-accent-soft px-1.5 py-0.5 font-medium text-fg">{a}</span>
            {i < acts.length - 1 && <span className="text-fg-subtle" aria-hidden>→</span>}
          </span>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="flex flex-col gap-2">
          <div className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Durations on the chain</div>
          <ul className="text-sm">
            {durations.map((c, i) => (
              <li key={i} className="flex justify-between gap-3 border-b border-border py-1">
                <span>{c.description}</span>
                <Num value={Math.abs(c.weight)} unit="days" source={`diagnose…binding_chain[${i}].weight`} className="shrink-0" />
              </li>
            ))}
          </ul>
          <div className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Sources</div>
          <div className="flex max-h-56 flex-col gap-1.5 overflow-y-auto pr-1">
            {sources.map((s) => (
              <Quote key={`${s.doc_id}:${s.start}`} s={s} />
            ))}
          </div>
        </div>
        <div className="flex flex-col gap-3">
          <div className="rounded-md border border-border bg-surface-2 px-3 py-2.5">
            <div className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">
              <Term id="certificate">Certificate</Term> ({cert.kind})
            </div>
            {cert.total !== null && cert.total !== undefined && (
              <div className="mt-1 font-mono text-lg tabular">
                <Num value={m.required_day} unit="none" source="diagnose…required_day" /> −{" "}
                <Num value={m.earliest_day} unit="none" source="diagnose…earliest_day" /> ={" "}
                <Num value={cert.total} unit="none" source="diagnose…certificate.total" className={cert.total < 0 ? "text-danger" : "text-success"} />
              </div>
            )}
            <p className="mt-1 text-xs text-fg-muted">{cert.claim}</p>
          </div>
          <div>
            <div className="mb-1 flex items-center justify-between gap-2">
              <span className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Independent checker</span>
              <Button size="sm" variant="outline" onClick={() => verify.mutate()} disabled={verify.isPending}>
                <RefreshCw /> {verify.isPending ? "Re-checking" : "Verify independently now"}
              </Button>
            </div>
            <Checks checks={card.diagnose.checks} />
            {verify.isError && <ErrorState error={verify.error} className="mt-2" />}
            {verify.data && (
              <div className="mt-2 rounded-md border border-border px-3 py-2 text-xs">
                <div className="mb-1 font-medium">
                  Fresh run <span className="font-mono">{verify.data.run_id}</span>: diagnose re-ran and its checker re-derived the
                  certificate from the raw project data.{" "}
                  {fresh && fresh.certificate.total === cert.total ? (
                    <Badge variant="success">same total</Badge>
                  ) : (
                    <Badge variant="danger">totals differ</Badge>
                  )}
                </div>
                <Checks checks={verify.data.checks} compact />
              </div>
            )}
          </div>
        </div>
      </div>
      <WhyRight>
        <p>
          Each constraint is an inequality between event times. The deadline edge says the milestone finishes by day{" "}
          <Num value={deadline?.weight ?? m.required_day} unit="none" source="diagnose…binding_chain[deadline].weight" />. The chain
          from day 0 through {acts.length} activities says it cannot finish before day{" "}
          <Num value={m.earliest_day} unit="none" source="diagnose…earliest_day" />. Adding the inequalities around the cycle gives
          0 ≤ <Num value={cert.total} unit="none" source="diagnose…certificate.total" />, which is false. So no re-sequencing of
          this network can meet the date.
        </p>
        <p>
          Only two things move the date: shortening an edge on this chain (a lever whose target is on it), or relaxing the deadline by
          at least <Term id="delta_star">Δ*</Term> ={" "}
          <Num value={relax?.delta ?? m.slip_days} unit="days" source="diagnose.result.relaxation[m].delta" />. Money spent off the chain
          buys no days. The SPEND panel shows that, with a certificate.
        </p>
      </WhyRight>
    </DecisionPanel>
  );
}
