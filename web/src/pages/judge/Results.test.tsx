import { render, screen } from "@testing-library/react";
import { ReplayMissError } from "@/api/client";
import type { Card, ProjectState } from "@/api/types";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Results } from "./Results";

const project = { levers: [], day0_date: "2026-01-01", today: 0 } as unknown as ProjectState;
const card = {} as Card;

function renderResults(props: Partial<Parameters<typeof Results>[0]>) {
  return render(
    <TooltipProvider>
      <Results before={card} after={undefined} body={{ target: 0.5 }} isFetching={false} error={null} isPlaceholder={false} project={project} {...props} />
    </TooltipProvider>,
  );
}

describe("judge results in replay", () => {
  it("shows a neutral note, not a failure, when the inputs were not recorded", () => {
    renderResults({ error: new ReplayMissError("/api/recompute", []) });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(/last recompute failed/i)).toBeNull();
    expect(screen.getByText(/was not recorded/i)).toBeInTheDocument();
  });

  it("presents the recorded card as the baseline without posting anything", () => {
    renderResults({ after: card, body: {}, replayBaseline: true });
    expect(screen.getByText(/Baseline: the recorded GET \/api\/card/)).toBeInTheDocument();
    expect(screen.queryByText(/last recompute failed/i)).toBeNull();
  });

  it("still shows a real failure as a failure", () => {
    renderResults({ error: new Error("boom") });
    expect(screen.getByText(/last recompute failed/i)).toBeInTheDocument();
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
