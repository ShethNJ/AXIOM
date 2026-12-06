import { useQuery } from "@tanstack/react-query";
import {
  getStatic,
  type ReplayIndex,
  type StoryEntry,
} from "@/pages/workspace/common/replayIndex";

export type { StoryEntry };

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
