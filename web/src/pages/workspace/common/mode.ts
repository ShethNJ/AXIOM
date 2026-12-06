import { isReplay } from "@/api/config";
import { useMeta } from "@/api/hooks";

/** Replay = the client flag OR the backend saying it runs in replay mode. */
export function useReplayMode(): { replay: boolean; loading: boolean } {
  const meta = useMeta();
  return {
    replay: isReplay() || meta.data?.mode === "replay",
    loading: meta.isLoading,
  };
}
