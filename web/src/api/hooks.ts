import { QueryClient, useQuery } from "@tanstack/react-query";
import { api } from "./client";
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
const mode = () => (isReplay() ? "replay" : "live");

export const useMeta = () => useQuery({ queryKey: [mode(), "meta"], queryFn: ({ signal }) => api.meta(signal) });
export const useProject = () =>
  useQuery({ queryKey: [mode(), "project"], queryFn: ({ signal }) => api.project(signal) });
export const useSchedule = () =>
  useQuery({ queryKey: [mode(), "schedule"], queryFn: ({ signal }) => api.schedule(signal) });
export const useCard = () => useQuery({ queryKey: [mode(), "card"], queryFn: ({ signal }) => api.card(signal) });
export const useEnvelope = <R,>(analyzer: string) =>
  useQuery({ queryKey: [mode(), "envelope", analyzer], queryFn: ({ signal }) => api.envelope<R>(analyzer, signal) });
