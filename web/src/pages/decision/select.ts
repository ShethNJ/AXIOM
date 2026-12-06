import type { AskQuestionValue, Card as CardData } from "@/api/types";

/** The question the ask analyzer chose (or the one with the highest net value). */
export function chosenQuestion(card: CardData): AskQuestionValue | undefined {
  const a = card.ask?.result;
  if (!a) return undefined;
  return a.ask.find((q) => q.question_id === a.decision?.question_id) ?? [...a.ask].sort((x, y) => y.net_value - x.net_value)[0];
}

