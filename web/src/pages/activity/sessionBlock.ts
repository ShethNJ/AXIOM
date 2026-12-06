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
    return "Replay mode: this is a recording, not a live backend. Nobody can log in or approve from a replay.";
  if (meta.isLoading) return undefined;
  return null;
}

/** A hint shown next to the login form when the backend says a login token will not work. */
export function useLoginHint(): string | null {
  const meta = useMeta();
  const m = (meta.data ?? {}) as MetaLogin;
  if (m.login_token_consumed === true)
    return "This backend's one-time login token has already been used. If that was not you in this browser, restart python -m cpath.cli serve for a new token.";
  if (m.human_login_available === false)
    return "This backend reports no one-time login token (it may have been started with python -m cpath.api). Start it with python -m cpath.cli serve, which prints the token in its terminal.";
  return null;
}
