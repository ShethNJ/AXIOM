import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { isReplay } from "@/api/config";
import type { Candidate, GoalContract, TraceStep } from "@/api/mission";
import type { Card, ProjectState, Verdict } from "@/api/types";

type RecordedTrace = Pick<TraceStep, "phase" | "actor" | "summary" | "detail">;
interface Snapshot {
  status: string;
  worldVersion: number;
  choice: string;
  candidates: Candidate[];
  trace: RecordedTrace[];
}

export interface WalkthroughRecord {
  objective: string;
  mode: string;
  event: { payload: { activity: string; days: number } };
  terms: GoalContract["terms"];
  first: Snapshot;
  authorized: Snapshot;
  revised: Snapshot;
  certificateVerdict: Verdict;
}

export const objectiveUrl = (objective: string) => `/missions?${new URLSearchParams({ objective })}`;
export const money = (value: number | null | undefined) => value == null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 }).format(value);
export const pct = (value: number | null | undefined) => value == null ? "—" : new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 }).format(value);

export async function readAsset<T>(path: string, signal?: AbortSignal): Promise<T> {
  const resp = await fetch(`${import.meta.env.BASE_URL}${path}`, { signal });
  if (!resp.ok || !resp.headers.get("content-type")?.includes("json")) throw new Error("The recorded data could not be loaded.");
  return (await resp.json()) as T;
}

export function useWalkthrough() {
  return useQuery({ queryKey: ["flagship", "walkthrough"], staleTime: Infinity, queryFn: ({ signal }) => readAsset<WalkthroughRecord>("v6/flagship-mission.json", signal) });
}

export function useAlpha() {
  const replay = isReplay();
  return useQuery({ queryKey: ["flagship", "alpha", replay], staleTime: 60_000, retry: false, queryFn: async ({ signal }) => {
    try {
      const [project, card] = await Promise.all([api.project(signal), api.card(signal)]);
      return { project, card, recorded: replay };
    } catch (error) {
      if (signal.aborted) throw error;
      const [project, card] = await Promise.all([
        readAsset<ProjectState>("replay/project.json", signal), readAsset<Card>("replay/card.json", signal),
      ]);
      return { project, card, recorded: true };
    }
  } });
}
