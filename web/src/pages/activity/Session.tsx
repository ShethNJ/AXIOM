import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  KeyRound,
  Loader2,
  LogOut,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { ApiError, humanSession } from "@/api/client";
import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { jobKeys, useSession } from "@/pages/workspace/jobsApi";
import { TechDetails } from "@/pages/workspace/common/Named";
import { useLoginHint, useSessionBlock } from "./sessionBlock";

function loginError(err: unknown): string {
  if (err instanceof ApiError && err.status === 401)
    return "Sign-in refused (HTTP 401): the token is wrong or was already used. Each token works once; restart the server for a new one.";
  return err instanceof Error ? err.message : String(err);
}

/**
 * Human session (UI_BRIEF rule 3). The one-time token printed by `python -m cpath.cli serve` is typed here, sent
 * once to POST /api/session, and dropped: it is kept only in this input's state until submit, never stored,
 * logged, or put in a URL. The session itself is an HttpOnly cookie the page cannot read.
 */
export function SessionPanel({ replay }: { replay: boolean }) {
  const id = useId();
  const qc = useQueryClient();
  const blocked = useSessionBlock(replay);
  const hint = useLoginHint();
  const session = useSession(blocked === null);
  const [token, setToken] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: jobKeys.session() });
  const login = useMutation({
    mutationFn: (t: string) => humanSession.login(t),
    onSettled: refresh,
  });
  const logout = useMutation({
    mutationFn: () => humanSession.logout(),
    onSettled: refresh,
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const t = token.trim();
    setToken(""); // the token leaves the page's state immediately
    if (t) login.mutate(t);
  };

  if (blocked === undefined)
    return <LoadingState label="Checking backend mode" rows={1} />;
  if (blocked) {
    return (
      <div
        className="flex items-start gap-2 rounded-md border border-border-strong bg-surface-2 px-3 py-2 text-sm"
        data-testid="session-blocked"
      >
        <ShieldAlert
          className="mt-0.5 size-4 shrink-0 text-fg-muted"
          aria-hidden
        />
        <p>{blocked}</p>
      </div>
    );
  }
  if (session.isLoading)
    return <LoadingState label="Checking human session" rows={1} />;
  if (session.isError)
    return (
      <ErrorState
        error={session.error}
        onRetry={() => void session.refetch()}
      />
    );
  if (session.data?.authenticated) {
    return (
      <div
        className="flex flex-wrap items-center justify-between gap-2"
        data-testid="session-active"
      >
        <div className="flex items-center gap-2 text-sm">
          <ShieldCheck className="size-4 text-success" aria-hidden />
          <span>
            Signed in as a person. You can approve plans on this page.
          </span>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => logout.mutate()}
          disabled={logout.isPending}
        >
          <LogOut aria-hidden /> Log out
        </Button>
        {logout.isError && <ErrorState error={logout.error} />}
      </div>
    );
  }
  return (
    <form
      onSubmit={submit}
      className="flex flex-col gap-2"
      aria-label="Human login"
      autoComplete="off"
    >
      <Label htmlFor={`${id}-token`}>One-time login token</Label>
      <div className="flex flex-wrap gap-2">
        <Input
          id={`${id}-token`}
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={token}
          onChange={(e) => setToken(e.target.value)}
          className="max-w-md font-mono"
          aria-describedby={`${id}-help`}
        />
        <Button
          type="submit"
          variant="default"
          disabled={!token.trim() || login.isPending}
        >
          {login.isPending ? (
            <Loader2
              className="animate-spin motion-reduce:animate-none"
              aria-hidden
            />
          ) : (
            <KeyRound aria-hidden />
          )}
          Sign in
        </Button>
      </div>
      <p id={`${id}-help`} className="text-xs text-fg-muted">
        Only a person can approve. Paste the one-time token the server printed
        in its terminal when it started; it works once and this page does not
        keep it.
      </p>
      <TechDetails>
        <p>
          The token comes from{" "}
          <code className="font-mono">python -m cpath.cli serve</code>. It is
          sent once to POST /api/session and then dropped: never stored, logged
          or put in a URL. The session is an HttpOnly cookie; approvals also
          carry a CSRF header held in memory only.
        </p>
      </TechDetails>
      {hint && (
        <p className="text-xs text-fg-muted" data-testid="login-hint">
          {hint}
        </p>
      )}
      {login.isError && (
        <div
          role="alert"
          className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger"
        >
          {loginError(login.error)}
        </div>
      )}
    </form>
  );
}
