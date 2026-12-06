import type { Card as CardData, ProjectState } from "@/api/types";
import { DecisionPanel } from "@/components/DecisionPanel";
import { LeverChips } from "@/components/LeverChips";
import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Term } from "@/components/Term";
import { Badge } from "@/components/ui/badge";
import { VerifyCertificate } from "@/components/VerifyCertificate";
import { WhyRight } from "@/components/WhyRight";
import { leverNames } from "@/lib/derive";
import { cn } from "@/lib/utils";

export function SpendPanel({ card, project }: { card: CardData; project?: ProjectState }) {
  const rec = card.recover?.result;
  if (!rec) {
    return (
      <DecisionPanel id="spend" tag="SPEND" title="Which fix is worth paying for">
        <EmptyState title="No recovery analysis" reason={card.recover?.reason ?? "recover was not run (it needs levers)."} />
      </DecisionPanel>
    );
  }
  const best = rec.best_plan;
  const opt = rec.optimality;
  const zero = rec.effects.filter((e) => e.zero_impact && !best?.lever_ids.includes(e.lever_id));
  const comboOnly = rec.effects.filter((e) => e.zero_impact && best?.lever_ids.includes(e.lever_id));
  const el = card.risk?.result?.expected_loss;
  const levers = new Map((project?.levers ?? []).map((l) => [l.id, l]));
  return (
    <DecisionPanel
      id="spend"
      tag="SPEND"
      title="Which fix is worth paying for"
      verdict={
        best ? (
          <span>
            Buy {leverNames(best.lever_ids, project)} for{" "}
            <Num value={best.cost_usd} unit="usd" source="recover.result.best_plan.cost_usd" className="font-semibold" />.
            {zero.length > 0 && (
              <>
                {" "}
                Do not buy {zero.map((z) => z.name).join(", ")}: <span className="font-semibold text-danger">0 days</span> gained.
              </>
            )}
          </span>
        ) : (
          <span className="text-danger">{rec.infeasible_reason ?? "No lever set restores the date."}</span>
        )
      }
      description={rec.optimality_scope || card.recover.optimality_scope}
    >
      <div className="overflow-x-auto">
        <table className="w-full text-sm tabular">
          <caption className="sr-only">Each lever's effect</caption>
          <thead className="text-left text-xs text-fg-subtle">
            <tr className="border-b border-border">
              <th className="py-1.5 pr-3 font-medium">Lever</th>
              <th className="px-2 font-medium">Target</th>
              <th className="px-2 font-medium">Price</th>
              <th className="px-2 font-medium">Days gained alone</th>
              <th className="px-2 font-medium">Status</th>
            </tr>
          </thead>
          <tbody>
            {rec.effects.map((e) => {
              const lv = levers.get(e.lever_id);
              const inPlan = best?.lever_ids.includes(e.lever_id);
              return (
                <tr key={e.lever_id} className={cn("border-b border-border", inPlan && "bg-accent-soft/60", e.zero_impact && !inPlan && "bg-danger-soft/40")}>
                  <td className="py-1.5 pr-3">
                    <div className="font-medium">{e.name}</div>
                    <div className="text-xs text-fg-muted">{e.reason}</div>
                  </td>
                  <td className="px-2 align-top text-xs text-fg-muted">
                    {lv ? (
                      <>
                        {lv.kind} {lv.target} by <Num value={lv.effect_days} unit="days" source={`project.levers[${lv.id}].effect_days`} />
                      </>
                    ) : (
                      "n/a"
                    )}
                  </td>
                  <td className="px-2 align-top"><Num value={e.cost_usd} unit="usd" source={`recover.result.effects[${e.lever_id}].cost_usd`} /></td>
                  <td className="px-2 align-top"><Num value={e.days_gained} unit="days" source={`recover.result.effects[${e.lever_id}].days_gained`} /></td>
                  <td className="px-2 align-top">
                    {inPlan ? (
                      <Badge variant="accent">in plan{e.zero_impact ? " (combined)" : ""}</Badge>
                    ) : e.zero_impact ? (
                      <Badge variant="danger"><Term id="zero_impact">zero impact</Term></Badge>
                    ) : (
                      <span className="text-xs text-fg-subtle">not in plan</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {opt && (
        <div className="rounded-md border border-border px-3 py-2.5">
          <div className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">
            Optimality <Term id="certificate">certificate</Term> ({opt.kind})
          </div>
          <p className="mt-1 text-sm">{opt.claim}</p>
          {opt.preceding && opt.preceding.length > 0 && (
            <details className="mt-2 text-xs">
              <summary className="cursor-pointer text-fg-muted">
                Every cheaper lever combination fails ({opt.preceding.length} listed)
              </summary>
              <ul className="mt-1.5 flex max-h-48 flex-col gap-1 overflow-y-auto">
                {opt.preceding.map((p, i) => (
                  <li key={i} className="flex flex-wrap gap-2 border-b border-border py-1">
                    <Num value={p.cost_usd} unit="usd" source={`recover.result.optimality.preceding[${i}].cost_usd`} className="w-16" />
                    <span className="text-fg-muted">{leverNames(p.levers, project)}</span>
                    <span className="text-danger">fails: {p.detail ?? p.reason}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <div className="mt-2">
            <VerifyCertificate certificate={opt} label="Verify the optimality certificate independently" />
          </div>
        </div>
      )}
      {el && el.status === "ok" && el.lever_ids && (
        <div className="rounded-md border border-border px-3 py-2.5 text-sm">
          <div className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">
            With a known delay cost: minimum <Term id="expected_loss">expected loss</Term>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <LeverChips ids={el.lever_ids} project={project} />
            <span>
              lever cost <Num value={el.cost_usd} unit="usd" source="risk.result.expected_loss.cost_usd" />; expected loss{" "}
              <Num value={el.validation?.expected_loss_usd} unit="usd" source="risk.result.expected_loss.validation.expected_loss_usd" /> (validated
              on a fresh sample)
            </span>
          </div>
        </div>
      )}
      {best && (
        <WhyRight>
          <p>
            Only levers that act on the binding chain can move the date. The engine checked all{" "}
            <Num value={rec.n_subsets ?? opt?.n_subsets} unit="count" source="recover.result.n_subsets" /> combinations of the{" "}
            {rec.candidates?.length ?? rec.effects.length} levers available today, at today's prices.{" "}
            <Num value={rec.n_feasible} unit="count" source="recover.result.n_feasible" /> of them restore the date. The cheapest is{" "}
            <Num value={best.cost_usd} unit="usd" source="recover.result.best_plan.cost_usd" className="font-semibold" />, and every cheaper
            combination misses the deadline. That is the optimality certificate.
          </p>
          {zero.map((z) => (
            <p key={z.lever_id}>
              {z.name} costs <Num value={z.cost_usd} unit="usd" source={`recover.result.effects[${z.lever_id}].cost_usd`} /> and gains{" "}
              <Num value={z.days_gained} unit="days" source={`recover.result.effects[${z.lever_id}].days_gained`} />: {z.reason}
            </p>
          ))}
          {comboOnly.map((z) => (
            <p key={z.lever_id}>
              {z.name} gains nothing on its own but is in the plan: {z.reason}
            </p>
          ))}
          <p className="text-fg-muted">
            This plan is deterministic: it holds when every duration takes its nominal value. For the probability that it lands on time,
            and the plan that meets the reliability target, see the Control Tower.
          </p>
        </WhyRight>
      )}
    </DecisionPanel>
  );
}
