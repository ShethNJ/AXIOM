import { QueryClient, useQueries, useQuery } from "@tanstack/react-query";
import { api, recordedResponses } from "./client";
import { isReplay } from "./config";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (n, err) => n < 1 && !(err instanceof Error && err.name === "ReplayMissError"),
      refetchOnWindowFocus: false,
      staleTime: 30_000,
    },
  },
});

/** Query keys include the mode so a live answer is never shown as a replay one (or vice versa). */
export const mode = () => (isReplay() ? "replay" : "live");

export const useMeta = () => useQuery({ queryKey: [mode(), "meta"], queryFn: ({ signal }) => api.meta(signal) });
export const useProject = () =>
  useQuery({ queryKey: [mode(), "project"], queryFn: ({ signal }) => api.project(signal) });
export const useSchedule = () =>
  useQuery({ queryKey: [mode(), "schedule"], queryFn: ({ signal }) => api.schedule(signal) });
export const useCard = () => useQuery({ queryKey: [mode(), "card"], queryFn: ({ signal }) => api.card(signal) });
export const useEnvelope = <R,>(analyzer: string) =>
  useQuery({ queryKey: [mode(), "envelope", analyzer], queryFn: ({ signal }) => api.envelope<R>(analyzer, signal) });
export const useJobs = () => useQuery({ queryKey: [mode(), "jobs"], queryFn: ({ signal }) => api.jobs(signal) });
export const useJobDetails = (ids: string[]) =>
  useQueries({
    queries: ids.map((id) => ({ queryKey: [mode(), "job", id], queryFn: ({ signal }: { signal: AbortSignal }) => api.job(id, signal) })),
  });
/** Replay only: recorded responses of a POST path (live: always empty, never posts). */
export const useRecorded = <T,>(path: string | undefined) =>
  useQuery({
    queryKey: [mode(), "recorded", path],
    queryFn: () => recordedResponses<T>(path as string),
    enabled: !!path && isReplay(),
  });
