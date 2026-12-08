import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, LogOut } from "lucide-react";
import { useState } from "react";
import { api, humanSession } from "@/api/client";
import { isReplay } from "@/api/config";
import { missions, type Approval, type GoalContract, type MissionView } from "@/api/mission";
import { Num } from "@/components/Num";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ErrorState } from "@/components/states";
import { Empty } from "./shared";

type Ambiguity = GoalContract["ambiguities"][number];

export function HumanReview({ mission, apply }: {
  mission: MissionView;
  apply: (request: () => Promise<MissionView>) => Promise<void>;
}) {
  const replay = isReplay() || mission.mode === "replay";
  const session = useQuery({ queryKey: ["live", "session"], queryFn: ({ signal }) => api.session(signal), enabled: !replay, retry: false });
  const client = useQueryClient();
  const [token, setToken] = useState("");
  const login = useMutation({ mutationFn: humanSession.login, onSuccess: () => client.invalidateQueries({ queryKey: ["live", "session"] }) });
  const logout = useMutation({ mutationFn: humanSession.logout, onSuccess: () => client.invalidateQueries({ queryKey: ["live", "session"] }) });
  const clarifications = mission.contract.ambiguities.filter((a) => !a.resolution);
  const approvals = mission.pending_approvals.filter((a) => a.status === "requested");
  if (!clarifications.length && !approvals.length) return <Empty title="No review requested">Clarifications and approvals appear here when the agent needs human input.</Empty>;
  const active = session.data?.authenticated === true;
  return <div className="space-y-4">
    <p className="text-sm text-fg-muted">The mission records every approved action in the simulated project. Approvals apply to one plan and can expire when the world changes.</p>
    {replay ? <Empty title="Read-only review">A human session on a running backend is required to submit answers or approvals.</Empty> : active ? (
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className="font-medium text-success">Human session active</span>
        <Button variant="ghost" size="sm" onClick={() => logout.mutate()} disabled={logout.isPending}><LogOut /> End session</Button>
      </div>
    ) : (
      <form className="space-y-2" autoComplete="off" onSubmit={(e) => {
        e.preventDefault();
        if (!token.trim() || login.isPending) return;
        login.mutate(token.trim());
        setToken("");
      }}>
        <label className="block space-y-1 text-xs font-medium">
          One-time human login token
          <Input type="password" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" spellCheck={false} />
        </label>
        <p className="text-xs text-fg-muted">Use the token printed by the local server when it started.</p>
        <Button type="submit" size="sm" variant="outline" disabled={!token.trim() || login.isPending}><KeyRound /> Start human session</Button>
      </form>
    )}
    {(login.isError || logout.isError || session.isError) && <ErrorState error={login.error ?? logout.error ?? session.error} />}
    {clarifications.map((a) => <Clarify key={a.id} item={a} active={active && !replay} send={(answer) =>
      apply(() => missions.clarify(mission.mission_id, a.id, answer))} />)}
    {approvals.map((a) => <Approve key={a.id + a.plan_hash} approval={a} active={active && !replay} send={(prefix) =>
      apply(() => missions.approve(mission.mission_id, a, prefix))} />)}
  </div>;
}

function Clarify({ item, active, send }: { item: Ambiguity; active: boolean; send: (answer: string) => Promise<void> }) {
  const [answer, setAnswer] = useState("");
  const change = useMutation({ mutationFn: send });
  return <form className="space-y-2 rounded-lg border border-border bg-bg p-3" onSubmit={(e) => {
    e.preventDefault();
    if (active && answer.trim() && !change.isPending) change.mutate(answer.trim());
  }}>
    <p className="text-xs uppercase tracking-wide text-fg-muted">Clarification</p>
    <p className="font-medium">{item.question}</p>
    <label className="block text-xs font-medium">
      Your answer
      {item.options.length ? <select className="mt-1 block w-full rounded border border-border-strong bg-surface p-2" value={answer} onChange={(e) => setAnswer(e.target.value)} disabled={!active}>
        <option value="">Choose an answer</option>{item.options.map((o) => <option key={o}>{o}</option>)}
      </select> : <Input className="mt-1" value={answer} onChange={(e) => setAnswer(e.target.value)} disabled={!active} />}
    </label>
    <Button size="sm" type="submit" disabled={!active || !answer.trim() || change.isPending}>Submit answer</Button>
    {change.isError && <ErrorState error={change.error} />}
  </form>;
}

function Approve({ approval, active, send }: { approval: Approval; active: boolean; send: (prefix: string) => Promise<void> }) {
  const [prefix, setPrefix] = useState("");
  const change = useMutation({ mutationFn: send, onSuccess: () => setPrefix("") });
  const matches = prefix.length === 8 && approval.plan_hash.startsWith(prefix);
  return <form className="space-y-2 rounded-lg border border-border bg-bg p-3" autoComplete="off" onSubmit={(e) => {
    e.preventDefault();
    if (active && matches && !change.isPending) change.mutate(prefix);
  }}>
    <p className="text-xs uppercase tracking-wide text-fg-muted">Approval request</p>
    <p className="font-medium break-all">{approval.decision_id}</p>
    {approval.expires_day !== null && <p className="text-xs text-fg-muted">Expires on project <Num value={approval.expires_day} unit="day" source="mission.pending_approvals.expires_day" />.</p>}
    <code className="block break-all text-xs text-fg-muted">{approval.plan_hash}</code>
    <label className="block text-xs font-medium">
      Type the first eight characters of this plan hash
      <Input className="mt-1 max-w-36 font-mono" value={prefix} onChange={(e) => setPrefix(e.target.value)} disabled={!active} maxLength={8} spellCheck={false} aria-invalid={prefix.length === 8 && !matches} />
    </label>
    <Button size="sm" type="submit" variant="accent" disabled={!active || !matches || change.isPending}>Approve this plan</Button>
    {change.isError && <ErrorState error={change.error} />}
  </form>;
}
