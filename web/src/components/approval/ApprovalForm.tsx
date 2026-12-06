import { KeyRound, LogOut, ShieldAlert } from "lucide-react";
import { useState, type FormEvent } from "react";
import { humanSession } from "@/api/client";
import { isReplay } from "@/api/config";
import { useMeta } from "@/api/hooks";
import { ErrorState } from "@/components/states";
import { Term } from "@/components/Term";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/**
 * The human approval flow (UI_BRIEF rule 3). Step 1: the human types the one-time login token printed by
 * `python -m cpath.cli serve`; it is sent once to POST /api/session (HttpOnly cookie back) and then cleared from
 * memory. Step 2: the human types the first 8 characters of the plan hash; the request carries the CSRF header.
 * Nothing is written to localStorage. Replay mode cannot approve.
 */
export function ApprovalForm({ jobId, planHash, onApproved }: { jobId: string; planHash: string; onApproved?: (out: unknown) => void }) {
  const replay = isReplay();
  const meta = useMeta();
  const [token, setToken] = useState("");
  const [loggedIn, setLoggedIn] = useState(false);
  const [prefix, setPrefix] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<unknown>(null);

  if (replay) {
    return (
      <div className="flex items-start gap-2 rounded-md border border-border-strong bg-surface-2 px-3 py-2.5 text-xs">
        <ShieldAlert className="mt-px size-4 shrink-0 text-fg-muted" aria-hidden />
        Replay mode cannot approve. Approvals need a live backend and a human session.
      </div>
    );
  }

  async function login(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await humanSession.login(token);
      setLoggedIn(true);
    } catch (err) {
      setError(err);
    } finally {
      setToken(""); // never kept
      setBusy(false);
    }
  }

  async function approve(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const out = await humanSession.approve(jobId, prefix.trim());
      setDone(out);
      onApproved?.(out);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const expected = planHash.slice(0, 8);
  const typedOk = prefix.trim().length === 8 && prefix.trim() === expected;

  return (
    <div className="flex flex-col gap-3">
      {meta.data && meta.data.human_login_available === false && !loggedIn && (
        <div className="text-xs text-fg-muted">
          This server did not issue a login token. Start it with python -m cpath.cli serve, which prints one in the terminal.
        </div>
      )}
      {!loggedIn ? (
        <form onSubmit={login} className="flex flex-col gap-1.5" autoComplete="off">
          <Label htmlFor={`token-${jobId}`}>Human login token (printed in the terminal by python -m cpath.cli serve)</Label>
          <div className="flex gap-2">
            <Input
              id={`token-${jobId}`}
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="one-time token"
              className="max-w-xs"
            />
            <Button type="submit" variant="outline" disabled={!token || busy}>
              <KeyRound /> Start human session
            </Button>
          </div>
        </form>
      ) : (
        <form onSubmit={approve} className="flex flex-col gap-1.5" autoComplete="off">
          <Label htmlFor={`prefix-${jobId}`}>
            Type the first 8 characters of the <Term id="plan_hash">plan hash</Term> to approve exactly this plan
          </Label>
          <div className="font-mono text-xs text-fg-muted">plan hash: {planHash}</div>
          <div className="flex flex-wrap gap-2">
            <Input
              id={`prefix-${jobId}`}
              value={prefix}
              onChange={(e) => setPrefix(e.target.value)}
              maxLength={8}
              spellCheck={false}
              className="max-w-40 font-mono"
              aria-invalid={prefix.length === 8 && !typedOk}
            />
            <Button type="submit" variant="accent" disabled={!typedOk || busy}>
              Approve this plan
            </Button>
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                void humanSession.logout().finally(() => setLoggedIn(false));
              }}
            >
              <LogOut /> End session
            </Button>
          </div>
          {prefix.length === 8 && !typedOk && <div className="text-xs text-danger">That does not match the plan hash shown.</div>}
        </form>
      )}
      {error !== null && <ErrorState error={error} />}
      {done !== null && <div className="text-xs text-success">Approved. The server recorded the approval for this plan hash.</div>}
    </div>
  );
}
