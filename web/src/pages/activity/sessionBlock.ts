import { useMeta } from "@/api/hooks";

interface MetaLogin {
  human_login_available?: boolean;
  login_token_consumed?: boolean;
}

/**
 * Why this UI cannot open a human session at all (replay), null when it can, undefined while /api/meta loads.
 * Whether a session is active is decided ONLY by GET /api/session {authenticated}; the meta login flags are
 * hints for the login form (see useLoginHint), never a reason to skip the session check.
 */
export function useSessionBlock(replay: boolean): string | null | undefined {
  const meta = useMeta();
  if (replay)
    return "Replay mode: you are viewing a recording. Nobody can sign in, approve or send anything from a replay; the story above shows what happened when it was recorded.";
  if (meta.isLoading) return undefined;
  return null;
}

/** A hint shown next to the login form when the backend says a login token will not work. */
export function useLoginHint(): string | null {
  const meta = useMeta();
  const m = (meta.data ?? {}) as MetaLogin;
  if (m.login_token_consumed === true)
    return "This server's one-time sign-in token has already been used. If that was not you in this browser, restart the server for a new token.";
  if (m.human_login_available === false)
    return "This server has no sign-in token. Start it with python -m cpath.cli serve, which prints one in its terminal.";
  return null;
}
