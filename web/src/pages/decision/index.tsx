import { useCard, useProject } from "@/api/hooks";
import { PageHeader } from "@/components/PageHeader";
import { ErrorState, LoadingState } from "@/components/states";
import { ActPanel } from "./ActPanel";
import { AskPanel } from "./AskPanel";
import { ReservePanel } from "./ReservePanel";
import { SpendPanel } from "./SpendPanel";
import { VerifyPanel } from "./VerifyPanel";
import { WhyPanel } from "./WhyPanel";

const SECTIONS = [
  ["why", "Why"],
  ["ask", "Ask"],
  ["reserve", "Reserve"],
  ["spend", "Spend"],
  ["verify", "Verify"],
  ["act", "Act"],
] as const;

export default function DecisionPage() {
  const card = useCard();
  const project = useProject();
  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-5">
      <PageHeader
        title="Decision Intelligence"
        description="Six decisions, each with its evidence and the reasoning behind it. Every figure on this page comes from the analyzers' envelopes."
      />
      <nav aria-label="Decision panels" className="sticky top-14 z-20 -mx-1 flex flex-wrap gap-1 bg-bg/95 px-1 py-2 backdrop-blur-sm">
        {SECTIONS.map(([id, label]) => (
          <a
            key={id}
            href={`#${id}`}
            className="rounded-md border border-border bg-surface px-2.5 py-1 text-xs font-medium text-fg-muted hover:border-border-strong hover:text-fg"
          >
            {label}
          </a>
        ))}
      </nav>
      {card.isLoading ? (
        <LoadingState label="Loading the decision card (GET /api/card)" rows={5} />
      ) : card.isError || !card.data ? (
        <ErrorState error={card.error} onRetry={() => void card.refetch()} />
      ) : (
        <>
          <WhyPanel card={card.data} project={project.data} />
          <AskPanel card={card.data} project={project.data} />
          <ReservePanel card={card.data} />
          <SpendPanel card={card.data} project={project.data} />
          <VerifyPanel card={card.data} />
          <ActPanel card={card.data} project={project.data} />
        </>
      )}
    </div>
  );
}
