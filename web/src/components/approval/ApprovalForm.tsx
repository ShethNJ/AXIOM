import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, KeyRound, LogOut, Send, ShieldAlert, XCircle } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api, humanSession } from "@/api/client";
import { isReplay } from "@/api/config";
import { useMeta } from "@/api/hooks";
import type { AdvanceResponse, ApproveResponse } from "@/api/types";
import { ErrorState } from "@/components/states";
import { Term } from "@/components/Term";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/**
 * The human approval flow (UI_BRIEF rule 3), in the backend's steps:
 *  1. Login: the human types the one-time token printed by `python -m cpath.cli serve`. It is sent once to
 *     POST /api/session (HttpOnly cookie back) and cleared from memory. Nothing is written to storage.
 *  2. Approve: the human types the first 8 characters of the plan hash. POST /api/jobs/{id}/approve (+X-CSRF)
 *     RECORDS the approval of that exact plan; nothing is sent yet.
 *  3. Dispatch: POST /api/jobs/{id}/advance. The runtime revalidates the approval against the CURRENT plan hash;
 *     if evidence changed the plan in between, the approval is invalidated and nothing is sent.
 * Replay mode cannot do any of this.
 */
export function ApprovalForm({ jobId, planHash, onChanged }: { jobId: string; planHash: string; onChanged?: () => void }) {
  const replay = isReplay();
  const meta = useMeta();
  const session = useQuery({ queryKey: ["live", "session"], queryFn: ({ signal }) => api.session(signal), enabled: !replay, retry: false });
  const [token, setToken] = useState("");
  const [loggedInHere, setLoggedInHere] = useState(false);
  const [prefix, setPrefix] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [approved, setApproved] = useState<ApproveResponse | null>(null);
  const [advanced, setAdvanced] = useState<AdvanceResponse | null>(null);

  if (replay) {
    return (
      <div className="flex items-start gap-2 rounded-md border border-border-strong bg-surface-2 px-3 py-2.5 text-xs">
        <ShieldAlert className="mt-px size-4 shrink-0 text-fg-muted" aria-hidden />
        Replay mode cannot approve or dispatch. Approvals need a live backend and a human session.
      </div>
    );
  }
  const loggedIn = loggedInHere || session.data?.authenticated === true;

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const login = (e: FormEvent) => {
    e.preventDefault();
    const t = token;
    setToken(""); // never kept
    void run(async () => {
      await humanSession.login(t);
      setLoggedInHere(true);
      void session.refetch();
    });
  };
  const approve = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      setApproved(await humanSession.approve(jobId, prefix.trim()));
      onChanged?.();
    });
  };
  const dispatch = () =>
    void run(async () => {
      setAdvanced(await humanSession.advance(jobId, prefix.trim() || undefined));
      onChanged?.();
    });

  const expected = planHash.slice(0, 8);
  const typedOk = prefix.trim().length === 8 && prefix.trim() === expected;

  return (
    <div className="flex flex-col gap-3">
      {!loggedIn && meta.data?.human_login_available === false && (
        <div className="text-xs text-fg-muted">
          This server did not issue a login token. Start it with python -m cpath.cli serve, which prints one in the terminal.
        </div>
      )}
      {!loggedIn && meta.data?.login_token_consumed && (
        <div className="text-xs text-fg-muted">This server's one-time login token has already been used, and this browser holds no session.</div>
      )}
      {!loggedIn ? (
        <form onSubmit={login} className="flex flex-col gap-1.5" autoComplete="off">
          <Label htmlFor={`token-${jobId}`}>Human login token (printed in the terminal by python -m cpath.cli serve)</Label>
          <div className="flex flex-wrap gap-2">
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
        <>
          <form onSubmit={approve} className="flex flex-col gap-1.5" autoComplete="off">
            <Label htmlFor={`prefix-${jobId}`}>
              Type the first 8 characters of the <Term id="plan_hash">plan hash</Term> to approve exactly this plan
            </Label>
            <div className="break-all font-mono text-xs text-fg-muted">plan hash: {planHash}</div>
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
              <Button type="submit" variant="accent" disabled={!typedOk || busy || !!approved}>
                Approve this plan
              </Button>
              <Button
                type="button"
                variant="ghost"
                onClick={() =>
                  void run(async () => {
                    await humanSession.logout();
                    setLoggedInHere(false);
                    void session.refetch();
                  })
                }
              >
                <LogOut /> End session
              </Button>
            </div>
            {prefix.length === 8 && !typedOk && <div className="text-xs text-danger">That does not match the plan hash shown.</div>}
          </form>
          {approved && (
            <div className="flex flex-col gap-2 rounded-md border border-border px-3 py-2 text-xs">
              <div className="flex items-center gap-1.5">
                <CheckCircle2 className="size-3.5 text-success" aria-hidden />
                Approval recorded for plan <span className="font-mono">{approved.plan_hash.slice(0, 8)}</span> (channel {approved.channel}).
                {approved.dispatch === "pending" && " Nothing has been sent yet."}
              </div>
              <Button size="sm" variant="outline" onClick={dispatch} disabled={busy} className="self-start">
                <Send /> Dispatch now (the runtime revalidates the plan first)
              </Button>
            </div>
          )}
          {advanced && (
            <div
              role="status"
              className={`rounded-md border px-3 py-2 text-xs ${advanced.invalidated_approvals.length ? "border-danger/50 bg-danger-soft" : "border-success/40 bg-success-soft"}`}
            >
              {advanced.invalidated_approvals.length > 0 ? (
                <div className="flex items-center gap-1.5 font-semibold text-danger">
                  <XCircle className="size-3.5" aria-hidden /> Approval invalidated: the plan changed (it is now{" "}
                  <span className="font-mono">{(advanced.plan_hash_after ?? "").slice(0, 8)}</span>). Nothing was sent for it.
                </div>
              ) : (
                <div className="font-semibold">
                  Dispatched {advanced.dispatched} message(s). The mailbox holds {advanced.mailbox_messages}, with{" "}
                  {advanced.duplicate_messages} duplicates.
                </div>
              )}
              <div className="mt-0.5 text-fg-muted">
                status {advanced.status}
                {advanced.awaiting_approval ? "; a new approval is needed" : ""}
                {advanced.plan_matches_expected === false ? "; the plan you approved is no longer the current plan" : ""}
              </div>
            </div>
          )}
        </>
      )}
      {error !== null && <ErrorState error={error} />}
    </div>
  );
}
