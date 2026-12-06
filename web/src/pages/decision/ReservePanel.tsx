import { Clock } from "lucide-react";
import type { Card as CardData } from "@/api/types";
import { DecisionPanel } from "@/components/DecisionPanel";
import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { WhyRight } from "@/components/WhyRight";
import { cn } from "@/lib/utils";
import { chosenQuestion } from "./select";

export function ReservePanel({ card }: { card: CardData }) {
  const a = card.ask?.result;
  if (!a) {
    return (
      <DecisionPanel id="reserve" tag="RESERVE" title="Options that expire">
        <EmptyState title="No timing analysis" reason={card.ask?.reason ?? "The ask analyzer was not run."} />
      </DecisionPanel>
    );
  }
  const dec = a.decision;
  const q = chosenQuestion(card);
  const reserved = dec?.reserve ?? [];
  const reservedLever = a.expiring?.find((e) => reserved.includes(e.lever_id));
  return (
    <DecisionPanel
      id="reserve"
      tag="RESERVE"
      title="Act, ask, or reserve and ask"
      verdict={
        dec ? (
          <span>
            Decision: <span className="font-semibold">{dec.choice}</span>
            {reserved.length > 0 && <> (hold {reserved.join(", ")})</>}, expected loss{" "}
            <Num value={dec.value} unit="usd" source="ask.result.decision.value" className="font-semibold" />, saving{" "}
            <Num value={dec.saving_vs_act} unit="usd" source="ask.result.decision.saving_vs_act" className="font-semibold text-success" /> against
            acting now. It executes on day <Num value={dec.executes_day} unit="none" source="ask.result.decision.executes_day" />.
          </span>
        ) : undefined
      }
      description="Some levers can only be bought until a given day. An answer that arrives after the lever expires is worth nothing unless the option is held."
    >
      {a.comparison && a.comparison.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm tabular">
            <caption className="sr-only">Options compared by expected loss</caption>
            <thead className="text-left text-xs text-fg-subtle">
              <tr className="border-b border-border">
                <th className="py-1.5 pr-3 font-medium">Option</th>
                <th className="px-2 font-medium">What it means</th>
                <th className="px-2 text-right font-medium">Expected loss</th>
              </tr>
            </thead>
            <tbody>
              {a.comparison.map((c) => (
                <tr key={c.option} className={cn("border-b border-border", c.chosen && "bg-accent-soft")}>
                  <td className="py-2 pr-3 font-medium">
                    {c.option} {c.chosen && <Badge variant="accent">chosen</Badge>}
                  </td>
                  <td className="px-2 text-fg-muted">{c.detail}</td>
                  <td className={cn("px-2 text-right", c.chosen && "font-semibold")}>
                    <Num value={c.value} unit="usd" source={`ask.result.comparison[${c.option}].value`} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {a.expiring && a.expiring.length > 0 ? (
        <div className="overflow-x-auto">
          <div className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Expiring options</div>
          <table className="w-full text-xs tabular">
            <thead className="text-left text-fg-subtle">
              <tr className="border-b border-border">
                <th className="py-1.5 pr-3 font-medium">Lever</th>
                <th className="px-2 font-medium">Valid until</th>
                <th className="px-2 font-medium">Days left</th>
                <th className="px-2 font-medium">Price now</th>
                <th className="px-2 font-medium">Hold cost</th>
                <th className="px-2 font-medium">Value of holding</th>
                <th className="px-2 font-medium">Reserve?</th>
              </tr>
            </thead>
            <tbody>
              {a.expiring.map((e) => (
                <tr key={e.lever_id} className={cn("border-b border-border", e.reserve_recommended && "bg-accent-soft/60")}>
                  <td className="py-1.5 pr-3 font-medium">{e.name}</td>
                  <td className="px-2"><Num value={e.valid_until_day} unit="day" source={`ask.result.expiring[${e.lever_id}].valid_until_day`} /></td>
                  <td className="px-2"><Clock className="mr-1 inline size-3 text-fg-subtle" aria-hidden /><Num value={e.days_left} unit="days" source={`ask.result.expiring[${e.lever_id}].days_left`} /></td>
                  <td className="px-2"><Num value={e.price_now} unit="usd" source={`ask.result.expiring[${e.lever_id}].price_now`} /></td>
                  <td className="px-2">{e.reservation_cost_usd == null ? <span className="text-fg-subtle">no hold offered</span> : <Num value={e.reservation_cost_usd} unit="usd" source={`ask.result.expiring[${e.lever_id}].reservation_cost_usd`} />}</td>
                  <td className="px-2">{e.reservation_value_usd == null ? <span className="text-fg-subtle">n/a</span> : <Num value={e.reservation_value_usd} unit="usd" source={`ask.result.expiring[${e.lever_id}].reservation_value_usd`} />}</td>
                  <td className="px-2">{e.reserve_recommended ? <Badge variant="accent">reserve</Badge> : <span className="text-fg-subtle">no</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <EmptyState title="No expiring options" reason="No lever has a valid-until day in the project data." />
      )}
      {q && reservedLever && dec && (
        <WhyRight>
          <p>
            The answer to {q.question_id} arrives on day <Num value={q.answer_day} unit="none" source="ask.result.ask[q].answer_day" />, but{" "}
            {reservedLever.name} can only be bought until day{" "}
            <Num value={reservedLever.valid_until_day} unit="none" source="ask.result.expiring[r].valid_until_day" />. Asking without
            holding it loses the option, so asking alone has an expected loss of{" "}
            <Num value={q.ask_alone} unit="usd" source="ask.result.ask[q].ask_alone" />. That is worse than acting now (
            <Num value={q.Q_act} unit="usd" source="ask.result.ask[q].Q_act" />).
          </p>
          <p>
            Holding the option costs <Num value={q.reservation_cost_usd} unit="usd" source="ask.result.ask[q].reservation_cost_usd" /> and
            keeps the lever open until the answer arrives. Reserve and ask then has an expected loss of{" "}
            <Num value={dec.value} unit="usd" source="ask.result.decision.value" className="font-semibold" />. That is the lowest of the
            options, so it saves <Num value={dec.saving_vs_act} unit="usd" source="ask.result.decision.saving_vs_act" className="font-semibold" />{" "}
            against acting now.
          </p>
        </WhyRight>
      )}
    </DecisionPanel>
  );
}
