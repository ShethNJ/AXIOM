import { useMeta } from "@/api/hooks";

export interface SessionState {
  authenticated: boolean;
  /** Why approving is impossible right now (replay, no login available), or null. */
  blocked: string | null;
}

/** Why this UI cannot open a human session, null when it can, undefined while /api/meta is loading. */
export function useSessionBlock(replay: boolean): string | null | undefined {
  const meta = useMeta();
  if (replay) return "Replay mode: this is a recording, not a live backend. Nobody can log in or approve from a replay.";
  if (meta.data && meta.data.mode === "live" && (meta.data as { human_login_available?: boolean }).human_login_available === false)
    return "This backend was started without a one-time login token. Start it with python -m cpath.cli serve, which prints the token in its terminal.";
  if (meta.isLoading) return undefined;
  return null;
}
