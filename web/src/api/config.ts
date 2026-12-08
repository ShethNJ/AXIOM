/**
 * Live vs replay. Replay (offline) mode reads recorded fixtures from web/public/replay/*, written ONLY by
 * `python -m cpath.api record --out web/public/replay` (never hand-written). Enable with VITE_REPLAY=1 at build
 * time or `?replay=1` in the URL (kept for the browser session so in-app navigation stays in replay; `?replay=0`
 * turns it off). Replay mode can never approve anything.
 */
const SESSION_KEY = "cp-replay"; // a mode flag, not a secret

export function isReplay(): boolean {
  if (import.meta.env.VITE_REPLAY === "1") return true;
  if (typeof window === "undefined") return false;
  const q = new URLSearchParams(window.location.search).get("replay");
  try {
    if (q === "1") sessionStorage.setItem(SESSION_KEY, "1");
    if (q === "0") sessionStorage.removeItem(SESSION_KEY);
    return sessionStorage.getItem(SESSION_KEY) === "1";
  } catch {
    return q === "1";
  }
}

/** Base path of the recorded fixtures (served by Vite / web/dist from web/public/replay). */
export const REPLAY_BASE = `${import.meta.env.BASE_URL}replay/`;
export const API_BASE = "/api";
