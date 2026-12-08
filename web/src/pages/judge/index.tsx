import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { api, recordedPosts } from "@/api/client";
import { isReplay } from "@/api/config";
import { useCard, useProject } from "@/api/hooks";
import type { Card, ProjectState, RecomputeRequest } from "@/api/types";
import { PageHeader } from "@/components/PageHeader";
import { ErrorState, LoadingState } from "@/components/states";
import { useDebounced } from "@/lib/useDebounced";
import { baselineOf, buildBody, stateFromBody } from "./body";
import { Controls, type JudgeState } from "./Controls";
import { Results } from "./Results";

export default function JudgePage() {
  const card = useCard();
  const project = useProject();
  return (
    <div className="mx-auto flex max-w-[1400px] flex-col gap-5">
      <PageHeader
        title="Judge Mode"
        description="Change the deadline, the reliability target, the levers, their prices, the delay cost or the evidence. The backend recomputes every analyzer on a deep copy of the project, and you see what moved. Nothing is written to disk."
      />
      {card.isLoading || project.isLoading ? (
        <LoadingState label="Loading the baseline (GET /api/card, GET /api/project)" rows={4} />
      ) : card.isError || !card.data ? (
        <ErrorState error={card.error} onRetry={() => void card.refetch()} />
      ) : project.isError || !project.data ? (
        <ErrorState error={project.error} onRetry={() => void project.refetch()} />
      ) : (
        <Judge card={card.data} project={project.data} />
      )}
    </div>
  );
}

function Judge({ card, project }: { card: Card; project: ProjectState }) {
  const b = baselineOf(card);
  const initial: JudgeState = useMemo(
    () => ({
      deadline: b?.requiredDay,
      targetPct: b?.targetPct,
      leversOff: [],
      prices: {},
      delayPerDay: b?.delayPerDay,
      docs: [],
    }),
    [b?.requiredDay, b?.targetPct, b?.delayPerDay],
  );
  const [state, setState] = useState<JudgeState>(initial);

  const replay = isReplay();
  const recorded = useQuery({ queryKey: ["replay", "recorded", "recompute"], queryFn: () => recordedPosts("/api/recompute"), enabled: replay });

  const body = b ? buildBody(state, b, project) : {};
  const key = JSON.stringify(body);
  const debouncedKey = useDebounced(key, 500);
  // Replay: the baseline is GET /api/card itself; never post {} (it may not be recorded). Live posts it, so the
  // backend's own diff and note are shown for the unchanged inputs too.
  const replayBaseline = replay && debouncedKey === "{}";
  const pending = key !== debouncedKey;
  const result = useQuery({
    enabled: !replayBaseline,
    queryKey: [replay ? "replay" : "live", "recompute", debouncedKey],
    queryFn: ({ signal }) => api.recompute(JSON.parse(debouncedKey) as RecomputeRequest, signal),
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: Infinity,
  });

  if (!b) return <ErrorState error={new Error("The baseline diagnose envelope has no milestone, so there is nothing to judge.")} />;

  return (
    <div className="grid items-start gap-5 xl:grid-cols-[380px_minmax(0,1fr)]">
      <Controls
        state={state}
        setState={setState}
        baseline={b}
        project={project}
        replayBodies={replay ? ((recorded.data as RecomputeRequest[] | undefined) ?? []) : undefined}
        onPreset={(body) => setState(stateFromBody(body, b))}
        onReset={() => setState(initial)}
      />
      <Results
        before={card}
        after={replayBaseline ? card : result.data}
        body={JSON.parse(debouncedKey) as RecomputeRequest}
        isFetching={pending || (!replayBaseline && result.isFetching)}
        error={!replayBaseline && result.isError ? result.error : null}
        isPlaceholder={!replayBaseline && result.isPlaceholderData}
        replayBaseline={replayBaseline}
        project={project}
      />
    </div>
  );
}
