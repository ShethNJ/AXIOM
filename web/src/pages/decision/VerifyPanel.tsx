import type { Card as CardData } from "@/api/types";
import { Checks } from "@/components/Checks";
import { DecisionPanel } from "@/components/DecisionPanel";
import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Term } from "@/components/Term";
import { Badge } from "@/components/ui/badge";
import { WhyRight } from "@/components/WhyRight";
import { cn } from "@/lib/utils";

export function VerifyPanel({ card }: { card: CardData }) {
  const env = card.verify;
  const v = env?.result;
  if (!v || env.needs_human) {
    return (
      <DecisionPanel id="verify" tag="VERIFY" title="Which facts are worth verifying">
        <EmptyState title="No verification analysis" reason={env?.reason ?? v?.reason ?? "The verify analyzer was not run."} />
      </DecisionPanel>
    );
  }
  const items = [...v.items].sort((a, b) => b.evpi_usd - a.evpi_usd);
  const top = items[0];
  const c = v.counts ?? {};
  return (
    <DecisionPanel
      id="verify"
      tag="VERIFY"
      title="Which facts are worth verifying"
      verdict={
        <span>
          <Num value={c.critical ?? v.critical?.length} unit="count" source="verify.result.counts.critical" className="font-semibold" /> facts
          can change today's decision.{" "}
          <Num value={c.skipped ?? v.skipped?.length} unit="count" source="verify.result.counts.skipped" className="font-semibold" /> are
          skipped, because no reading of them changes what we would do.
        </span>
      }
      description={
        <>
          For each fact with more than one reading: its <Term id="evpi">EVPI</Term> against today's plan, and the verification method with
          the best net value.
        </>
      }
    >
      <div className="overflow-x-auto">
        <table className="w-full text-sm tabular">
          <caption className="sr-only">Facts valued by EVPI</caption>
          <thead className="text-left text-xs text-fg-subtle">
            <tr className="border-b border-border">
              <th className="py-1.5 pr-3 font-medium">Fact</th>
              <th className="px-2 font-medium">Readings (probability, <Term id="regret">regret</Term> of today's plan)</th>
              <th className="px-2 font-medium"><Term id="evpi">EVPI</Term></th>
              <th className="px-2 font-medium">Status</th>
            </tr>
          </thead>
          <tbody>
            {items.map((it) => {
              const skip = it.evpi_usd === 0;
              return (
                <tr key={it.fact_id} className={cn("border-b border-border", skip && "text-fg-muted")}>
                  <td className="py-2 pr-3 align-top">
                    <div className="font-medium">{it.fact_id}</div>
                    {it.source?.quote && <div className="text-xs text-fg-subtle">“{it.source.quote}”</div>}
                  </td>
                  <td className="px-2 align-top text-xs">
                    {it.readings.map((r) => (
                      <div key={r.label}>
                        {r.label}: <Num value={r.probability} unit="prob" digits={0} source={`verify.result.items[${it.fact_id}].readings[${r.label}].probability`} />,{" "}
                        regret <Num value={r.regret_usd} unit="usd" source={`verify.result.items[${it.fact_id}].readings[${r.label}].regret_usd`} />
                      </div>
                    ))}
                  </td>
                  <td className="px-2 align-top font-medium"><Num value={it.evpi_usd} unit="usd" source={`verify.result.items[${it.fact_id}].evpi_usd`} /></td>
                  <td className="px-2 align-top text-xs">
                    {skip ? <Badge variant="neutral">skipped</Badge> : it.best_method && (it.best_method.net_usd ?? 0) > 0 ? <Badge variant="success">verify</Badge> : <Badge variant="outline">no method pays</Badge>}
                    <div className="mt-0.5">{it.status}</div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {v.allocation && (
        <div className="rounded-md border border-border px-3 py-2.5 text-sm">
          <div className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Verification plan ({v.allocation.method})</div>
          <div className="mt-1">
            Spend <Num value={v.allocation.spent_usd} unit="usd" source="verify.result.allocation.spent_usd" /> for a net value of{" "}
            <Num value={v.allocation.net_value_usd} unit="usd" source="verify.result.allocation.net_value_usd" className="font-semibold text-success" />
            {v.allocation.plan?.length ? <>: {v.allocation.plan.map((p) => `${p.methods.join(", ")} (${p.fact_id})`).join("; ")}</> : null}.
          </div>
        </div>
      )}
      <div>
        <div className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Independent checks</div>
        <Checks checks={env.checks} />
      </div>
      {top && (
        <WhyRight>
          <p>
            <Term id="evpi">EVPI</Term> is the probability-weighted <Term id="regret">regret</Term> of today's plan: how much worse
            today's plan does under each reading than the plan that is best for that reading. For {top.fact_id}, the readings are{" "}
            {top.readings.map((r, i) => (
              <span key={r.label}>
                {i > 0 && (i === top.readings.length - 1 ? " and " : ", ")}
                {r.label} (P <Num value={r.probability} unit="prob" digits={0} source="verify…probability" />, regret{" "}
                <Num value={r.regret_usd} unit="usd" source="verify…regret_usd" />)
              </span>
            ))}
            , so its EVPI is <Num value={top.evpi_usd} unit="usd" source={`verify.result.items[${top.fact_id}].evpi_usd`} className="font-semibold" />.
            {top.best_method && (
              <>
                {" "}
                The best method is {top.best_method.method}. It costs{" "}
                <Num value={top.best_method.cost_usd} unit="usd" source="verify…best_method.cost_usd" />, delays the decision by{" "}
                <Num value={top.best_method.delay_days} unit="days" source="verify…best_method.delay_days" />, and has a net value of{" "}
                <Num value={top.best_method.net_usd} unit="usd" source="verify…best_method.net_usd" />.
              </>
            )}
          </p>
          <p>
            A fact with an EVPI of $0 cannot change today's decision, whichever reading is true. Verifying it would spend money and time for
            nothing, so it is skipped and the reason is recorded. Facts flagged mandatory are the exception:
            they are confirmed whatever their EVPI.
          </p>
        </WhyRight>
      )}
    </DecisionPanel>
  );
}
