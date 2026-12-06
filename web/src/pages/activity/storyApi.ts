import { useQuery } from "@tanstack/react-query";
import { REPLAY_BASE } from "@/api/config";

/** One recorded request in public/replay/INDEX.json (written by the recorder, not by the UI). */
export interface StoryEntry {
  method: string;
  path: string;
  label: string;
  request: unknown;
  file: string;
  status: number;
  description?: string;
}

interface ReplayIndex {
  entries?: StoryEntry[];
  simulated_approvals?: string;
  [extra: string]: unknown;
}

async function getStatic<T>(file: string): Promise<T> {
  const res = await fetch(`${REPLAY_BASE}${file}`);
  if (!res.ok) throw new Error(`${REPLAY_BASE}${file}: HTTP ${res.status}`);
  return (await res.json()) as T;
}

/** The recorded POSTs against one job, in recording order, with their recorded responses. Replay mode only. */
export function useRecordedStory(jobId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["replay", "story", jobId],
    enabled,
    staleTime: Infinity,
    queryFn: async () => {
      const index = await getStatic<ReplayIndex>("INDEX.json");
      const prefix = `/api/jobs/${jobId}/`;
      const entries = (index.entries ?? []).filter(
        (e) => e.method === "POST" && e.path.startsWith(prefix),
      );
      const steps = await Promise.all(
        entries.map(async (e) => ({
          entry: e,
          response: await getStatic<unknown>(e.file),
        })),
      );
      return { steps, simulatedApprovals: index.simulated_approvals ?? null };
    },
  });
}
