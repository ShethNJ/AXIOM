import { CheckCircle2, XCircle } from "lucide-react";
import type { Card as CardData, ProjectState } from "@/api/types";
import { DecisionPanel } from "@/components/DecisionPanel";
import { LeverChips } from "@/components/LeverChips";
import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Term } from "@/components/Term";
import { Badge } from "@/components/ui/badge";
import { WhyRight } from "@/components/WhyRight";
import { cn } from "@/lib/utils";
import { chosenQuestion } from "./select";

export function AskPanel({ card, project }: { card: CardData; project?: ProjectState }) {
  const env = card.ask;
  const a = env?.result;
  if (!a || env.needs_human) {
    return (
      <DecisionPanel id="ask" tag="ASK" title="Which questions are worth asking">
        <EmptyState title="No question analysis" reason={env?.reason ?? a?.needs_human_reason ?? "The ask analyzer was not run (it needs questions)."} />
      </DecisionPanel>
    );
  }
  const q = chosenQuestion(card);
  const worth = q && q.net_value > 0;
  return (
    <DecisionPanel
      id="ask"
      tag="ASK"
      title="Which questions are worth asking"
      verdict={
        q && worth ? (
          <span>
            Ask <span className="font-semibold">{q.question_id}</span> ({q.owner_role}): net value{" "}
            <Num value={q.net_value} unit="usd" source={`ask.result.ask[${q.question_id}].net_value`} className="font-semibold text-success" />.
            {(a.dont_chase?.length ?? 0) > 0 && <> Do not chase {a.dont_chase!.map((d) => d.question_id).join(", ")}.</>}
          </span>
        ) : (
          <span>No question is worth its cost and delay today: act on the current belief.</span>
        )
      }
      description={
        <>
          Each question is valued by how much it lowers the expected loss after its cost and its delay (<Term id="evsi">net EVSI</Term>
          ). The belief uses {a.belief?.method ?? "an unstated method"} over {a.belief?.scenarios ?? "n/a"} scenarios.
        </>
      }
    >
      <div className="overflow-x-auto">
        <table className="w-full text-sm tabular">
          <caption className="sr-only">Question values</caption>
          <thead className="text-left text-xs text-fg-subtle">
            <tr className="border-b border-border">
              <th className="py-1.5 pr-3 font-medium">Question</th>
              <th className="px-2 font-medium">Cost</th>
              <th className="px-2 font-medium">Answer in</th>
              <th className="px-2 font-medium"><Term id="q_values">Q_act</Term></th>
              <th className="px-2 font-medium"><Term id="q_values">Q_ask</Term></th>
              <th className="px-2 font-medium">Net value</th>
              <th className="px-2 font-medium">Verdict</th>
            </tr>
          </thead>
          <tbody>
            {a.ask.map((x) => {
              const dc = a.dont_chase?.find((d) => d.question_id === x.question_id);
              const good = x.net_value > 0;
              return (
                <tr key={x.question_id} className={cn("border-b border-border", good && "bg-success-soft/40")}>
                  <td className="py-2 pr-3 align-top">
                    <div className="font-medium">{x.question_id}</div>
                    <div className="text-xs text-fg-muted">
                      about {x.latent}; asked of {x.owner_role}; {x.reliability ?? "reliability n/a"}
                    </div>
                  </td>
                  <td className="px-2 align-top"><Num value={x.cost_usd} unit="usd" source={`ask.result.ask[${x.question_id}].cost_usd`} /></td>
                  <td className="px-2 align-top"><Num value={x.delay_days} unit="days" source={`ask.result.ask[${x.question_id}].delay_days`} /></td>
                  <td className="px-2 align-top"><Num value={x.Q_act} unit="usd" source={`ask.result.ask[${x.question_id}].Q_act`} /></td>
                  <td className="px-2 align-top"><Num value={x.Q_ask} unit="usd" source={`ask.result.ask[${x.question_id}].Q_ask`} /></td>
                  <td className={cn("px-2 align-top font-medium", good ? "text-success" : "text-danger")}>
                    <Num value={x.net_value} unit="usd" source={`ask.result.ask[${x.question_id}].net_value`} />
                  </td>
                  <td className="px-2 align-top">
                    {good ? (
                      <Badge variant="success"><CheckCircle2 className="size-3" aria-hidden /> ask</Badge>
                    ) : (
                      <Badge variant="danger"><XCircle className="size-3" aria-hidden /> don't chase{dc ? `: ${dc.reason}` : ""}</Badge>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {q?.then && q.then.length > 0 && (
        <div>
          <div className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">If we ask {q.question_id}: what each answer leads to</div>
          <ul className="flex flex-col gap-1.5">
            {q.then.map((t) => (
              <li key={t.answer} className="flex flex-wrap items-center gap-2 text-sm">
                <span className="w-56 shrink-0">{t.answer}</span>
                <span className="text-fg-muted">
                  P = <Num value={t.p_answer} unit="prob" source={`ask.result.ask[${q.question_id}].then[].p_answer`} />, then buy
                </span>
                <LeverChips ids={t.then_buy} project={project} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {(a.dont_chase?.length ?? 0) > 0 && (
        <div>
          <div className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Not worth chasing, and why</div>
          <ul className="flex flex-col gap-1.5">
            {a.dont_chase!.map((d) => (
              <li key={d.question_id} className="text-sm">
                <span className="font-medium">{d.question_id}</span> <Badge variant="neutral">{d.reason}</Badge>{" "}
                <span className="text-fg-muted">{d.detail}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {q && (
        <WhyRight>
          <p>
            Acting now on today's belief has an expected loss of{" "}
            <Num value={q.Q_act} unit="usd" source="ask.result.ask[q].Q_act" className="font-semibold" />: the levers' price plus the
            expected delay cost. Asking {q.question_id} costs <Num value={q.cost_usd} unit="usd" source="ask.result.ask[q].cost_usd" />{" "}
            and the answer arrives on day <Num value={q.answer_day} unit="none" source="ask.result.ask[q].answer_day" />. Deciding after
            the answer has an expected loss of <Num value={q.Q_ask} unit="usd" source="ask.result.ask[q].Q_ask" className="font-semibold" />.
          </p>
          <p>
            Net value = <Term id="q_values">Q_act − Q_ask</Term> ={" "}
            <Num value={q.net_value} unit="usd" source="ask.result.ask[q].net_value" className="font-semibold" />. A free, instant,
            perfect answer would be worth <Num value={q.value_if_free_and_instant} unit="usd" source="ask.result.ask[q].value_if_free_and_instant" />
            . The question's cost, its delay and its imperfect reliability take the difference.
          </p>
          {(a.dont_chase ?? []).map((d) => (
            <p key={d.question_id}>
              {d.question_id} is not worth chasing ({d.reason}): {d.detail}
            </p>
          ))}
        </WhyRight>
      )}
    </DecisionPanel>
  );
}
