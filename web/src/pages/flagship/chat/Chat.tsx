import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowUp, Bot, CircleCheck, Cpu, Database, KeyRound, Loader2, Network, RotateCcw, Send, ShieldCheck, Sigma, Sparkles,
  Square, User, UserCheck, type LucideIcon,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, api, humanSession } from "@/api/client";
import { isReplay } from "@/api/config";
import { missions, type MissionEventRecord, type MissionView, type RuntimeStatus } from "@/api/mission";
import { liveDriver, recordedDriver, type Driver } from "./driver";
import { PROMPTS } from "./prompts";
import { MissionResult } from "./Results";
import "./chat.css";

// ------------------------------------------------------------------ pipeline stages (derived from real trace steps)
const STAGES: { label: string; icon: LucideIcon }[] = [
  { label: "Load project", icon: Database },
  { label: "Understand", icon: Sparkles },
  { label: "Compose specialists", icon: Network },
  { label: "Math engines", icon: Sigma },
  { label: "Verify", icon: ShieldCheck },
  { label: "Your approval", icon: UserCheck },
  { label: "Execute", icon: Send },
  { label: "Complete", icon: CircleCheck },
];

function stageOf(event: MissionEventRecord): number {
  switch (event.phase) {
    case "observe": return 0;
    case "interpret": return 1;
    case "plan": return /^capability composition/.test(event.summary) ? 2 : 3;
    case "replan": return 2;
    case "select": return 3;
    case "verify": return 4;
    case "request_approval": return 5;
    case "execute": return 6;
    default: return 7;
  }
}

function modelName(route?: string | null): string {
  if (!route) return "no model";
  if (route.includes("deepseek")) return "DeepSeek V4.1 Flash";
  if (route.includes("minimax")) return "MiniMax M2.5";
  if (route.includes("opus")) return "Claude Opus 5.5";
  return route.replace(/^cline:/, "");
}

const message = (error: unknown) => error instanceof ApiError
  ? (error.status === 503 ? "The mission service is unavailable."
    : error.status === 403 && /csrf/i.test(String(error.detail)) ? "This browser tab is signed in but lost its approval key (it was opened in another tab or window). Approve from the tab where you signed in, or restart the server for a new login token."
    : error.status === 401 ? "Sign in with the login token printed by the server before approving."
    : typeof error.detail === "string" ? error.detail : error.message)
  : error instanceof Error ? error.message : String(error);

function eventTitle(event: MissionEventRecord, model: string): { title: string; icon: LucideIcon; who: string } {
  const s = event.summary;
  if (event.phase === "observe") return { title: "Loaded the project and its documents", icon: Database, who: "Environment" };
  if (event.phase === "interpret") return event.actor === "llm"
    ? { title: `${model} read your objective; the contract was checked`, icon: Sparkles, who: "Language model" }
    : { title: "Rules interpreter read your objective (no model call)", icon: Cpu, who: "Deterministic" };
  if (event.phase === "plan" && /^capability composition/.test(s)) return { title: "Composed the specialists for each goal", icon: Network, who: "Conductor" };
  if (event.phase === "plan" || event.phase === "replan") return { title: "Math engine result", icon: Sigma, who: "Engine" };
  if (event.phase === "select") return { title: "Decision controller chose the next action", icon: Cpu, who: "Controller" };
  if (event.phase === "verify") return { title: "Independent checks", icon: ShieldCheck, who: "Verifier" };
  if (event.phase === "request_approval") return event.actor === "human"
    ? { title: "Human approval recorded", icon: UserCheck, who: "Human" }
    : { title: "Approval requested from you", icon: UserCheck, who: "Runtime" };
  if (event.phase === "execute") return { title: /SIMULATED/.test(s) ? "Executed in the simulated outbox" : "Specialist step", icon: Send, who: "Runtime" };
  return { title: /mission complete/.test(s) ? "Mission complete: every goal's condition holds" : "Monitoring", icon: CircleCheck, who: "Monitor" };
}

/** The recorded step text: two lines, click to show all of it. */
function RawStep({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return <code className="cx-raw" data-open={open || undefined} title={open ? undefined : "Show the full recorded step"} onClick={() => setOpen(!open)}>{text}</code>;
}

/** A real number pulled from an engine event: P(on time) target vs validated lower bound. */
function EngineGauge({ summary }: { summary: string }) {
  const match = summary.match(/P\(on time\) >= (\d+(?:\.\d+)?)%.*?lower bound (\d+(?:\.\d+)?)%/);
  if (!match) return null;
  const target = Number(match[1]), bound = Number(match[2]);
  return <div className="cx-gauge" aria-label={`Validated lower bound ${bound}% against target ${target}%`}>
    <div><i style={{ width: `${bound}%` }} /><b style={{ left: `${target}%` }} /></div>
    <span>lower bound <strong>{bound}%</strong> · target {target}%</span>
  </div>;
}

function Pipeline({ events, waiting, running }: { events: MissionEventRecord[]; waiting: number | null; running: boolean }) {
  const reached = new Set(events.map(stageOf));
  const last = events.length ? stageOf(events[events.length - 1]) : -1;
  const max = Math.max(-1, ...reached);
  return <ol className="cx-pipeline" aria-label="Mission pipeline">
    {STAGES.map(({ label, icon: Icon }, i) => {
      const state = waiting === i ? "waiting" : running && i === last ? "active" : reached.has(i) ? "done" : i < max ? "skipped" : "pending";
      return <li key={label} data-state={state}><span><Icon size={15} /></span><small>{label}</small></li>;
    })}
  </ol>;
}

// ------------------------------------------------------------------ human channel (live only)
function HumanGate({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const session = useQuery({ queryKey: ["chat", "session"], queryFn: ({ signal }) => api.session(signal) });
  const [token, setToken] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  if (session.isLoading) return <p className="cx-muted"><Loader2 className="cx-spin" size={14} /> Checking your session…</p>;
  if (session.data?.authenticated) return <>
    {session.data.kind === "demo" && <p className="cx-muted cx-demo-note"><ShieldCheck size={14} /> Public demo: you are the reviewer for your own mission. The actions are simulated and the project is synthetic, so nothing is sent to anyone.</p>}
    {children}
  </>;
  async function startDemo() {
    setBusy(true);
    setError(undefined);
    try {
      await humanSession.demo();
      await qc.invalidateQueries({ queryKey: ["chat", "session"] });
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  }
  async function login(event: FormEvent) {
    event.preventDefault();
    const value = token.trim();
    setToken("");
    if (!value) return;
    setBusy(true);
    setError(undefined);
    try {
      await humanSession.login(value);
      await qc.invalidateQueries({ queryKey: ["chat", "session"] });
    } catch (err) {
      setError(err instanceof ApiError && err.status === 401 ? "That token is wrong or was already used. Restart the server for a new one." : message(err));
    } finally {
      setBusy(false);
    }
  }
  const tokenForm = <form className="cx-gate" onSubmit={login}>
    <KeyRound size={16} />
    <label htmlFor="cx-token">Only a person can authorize this. Paste the one-time login token printed in the server terminal.</label>
    <div><input id="cx-token" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} placeholder="Login token" />
      <button type="submit" className="cx-btn" disabled={busy || !token.trim()}>{busy ? <Loader2 className="cx-spin" size={14} /> : "Sign in"}</button></div>
    {error && <p className="cx-error" role="alert">{error}</p>}
  </form>;
  if (!session.data?.public_demo) return tokenForm;
  return <div className="cx-gate cx-gate-demo">
    <UserCheck size={16} />
    <p>Only a person can authorize this. On this public demo you can review it yourself: the actions are simulated, the project is synthetic, and your session is private to this browser.</p>
    <div><button type="button" className="cx-btn cx-btn-go" disabled={busy} onClick={() => void startDemo()}>{busy ? <Loader2 className="cx-spin" size={14} /> : "Continue as demo reviewer"}</button></div>
    {error && <p className="cx-error" role="alert">{error}</p>}
    <details className="cx-operator"><summary>Operator sign-in (production approvals)</summary>{tokenForm}</details>
  </div>;
}

function ApprovalCard({ view, events, driver, onApproved }: { view: MissionView; events: MissionEventRecord[]; driver: Driver; onApproved: (v: MissionView) => void }) {
  const pending = view.pending_approvals.find((a) => a.status === "requested");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  if (!pending) return null;
  const request = [...events].reverse().find((e) => e.phase === "request_approval" && e.actor !== "human");
  const checks = [...events].reverse().find((e) => e.phase === "verify");
  const short = pending.plan_hash.slice(0, 8);
  async function approve(prefix: string) {
    setBusy(true);
    setError(undefined);
    try {
      onApproved(await driver.approve(view.mission_id, pending!, prefix));
    } catch (err) {
      setError(message(err));
      setBusy(false);
    }
  }
  return <div className="cx-approval" role="group" aria-label="Approval request">
    <header><UserCheck size={18} /><div><h4>Your approval is needed</h4><p>{request?.summary.replace(/^approval requested \([^)]*\): /, "") ?? "A consequential action awaits approval."}</p></div></header>
    {checks && <p className="cx-muted"><ShieldCheck size={14} /> {checks.summary}</p>}
    {driver.kind === "recorded" ? <div className="cx-approval-row">
      <p className="cx-muted">In this recording, the project manager approved plan <code>{short}</code> through the authenticated web channel.</p>
      <button type="button" className="cx-btn" disabled={busy} onClick={() => void approve(short)}>{busy ? <Loader2 className="cx-spin" size={14} /> : "Continue the replay"}</button>
    </div> : <HumanGate>
      <form className="cx-approval-row" onSubmit={(e) => { e.preventDefault(); void approve(code.trim().toLowerCase()); }}>
        <label htmlFor="cx-code">Type the plan code <code>{short}</code> to approve exactly this plan</label>
        <div><input id="cx-code" value={code} maxLength={8} onChange={(e) => setCode(e.target.value)} placeholder={short} autoComplete="off" spellCheck={false} />
          <button type="submit" className="cx-btn cx-btn-go" disabled={busy || code.trim().toLowerCase() !== short}>{busy ? <Loader2 className="cx-spin" size={14} /> : "Approve"}</button></div>
      </form>
    </HumanGate>}
    {error && <p className="cx-error" role="alert">{error}</p>}
  </div>;
}

function ClarifyCard({ view, driver, onAnswered }: { view: MissionView; driver: Driver; onAnswered: (v: MissionView) => void }) {
  const open = view.contract.ambiguities.filter((a) => !a.resolution);
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const question = open[0];
  if (!question) return null;
  async function send(value: string) {
    setBusy(true);
    setError(undefined);
    try {
      onAnswered(await driver.clarify(view.mission_id, question.id, value));
    } catch (err) {
      setError(message(err));
      setBusy(false);
    }
  }
  return <div className="cx-approval" role="group" aria-label="Clarification request">
    <header><Bot size={18} /><div><h4>Axiom needs one answer before planning</h4><p>{question.question}</p></div></header>
    <HumanGate>
      {question.options.length > 0 && <div className="cx-options">{question.options.map((o) => <button key={o} type="button" className="cx-chip" disabled={busy} onClick={() => void send(o)}>{o}</button>)}</div>}
      <form className="cx-approval-row" onSubmit={(e) => { e.preventDefault(); if (answer.trim()) void send(answer.trim()); }}>
        <div><input value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder="Your answer" aria-label="Your answer" />
          <button type="submit" className="cx-btn" disabled={busy || !answer.trim()}>{busy ? <Loader2 className="cx-spin" size={14} /> : "Answer"}</button></div>
      </form>
    </HumanGate>
    {error && <p className="cx-error" role="alert">{error}</p>}
  </div>;
}

// ------------------------------------------------------------------ one mission turn
type Phase = "starting" | "running" | "idle" | "error" | "stopped";

function MissionTurn({ objective, replay, model, onSettled }: { objective: string; replay: boolean; model: string; onSettled: (busy: boolean) => void }) {
  const [events, setEvents] = useState<MissionEventRecord[]>([]);
  const [shown, setShown] = useState(0);
  const [view, setView] = useState<MissionView>();
  const [phase, setPhase] = useState<Phase>("starting");
  const [error, setError] = useState<string>();
  const driver = useRef<Driver | null>(null);
  const [active, setActive] = useState<Driver | null>(null); // the same driver, for rendering
  const lastSeq = useRef(0);
  const abort = useRef<AbortController | null>(null);
  const started = useRef(false);

  const push = useCallback((event: MissionEventRecord) => {
    lastSeq.current = Math.max(lastSeq.current, event.seq);
    setEvents((prev) => (prev.some((p) => p.seq === event.seq) ? prev : [...prev, event]));
  }, []);

  const run = useCallback(async (id: string) => {
    setPhase("running");
    const controller = new AbortController();
    abort.current = controller;
    try {
      setView(await driver.current!.run(id, lastSeq.current, push, controller.signal));
      setPhase("idle");
    } catch (err) {
      if (controller.signal.aborted) setPhase("stopped");
      else {
        setError(message(err));
        setPhase("error");
      }
    }
  }, [push]);

  const start = useCallback(async () => {
    setError(undefined);
    setPhase("starting");
    try {
      driver.current = replay ? await recordedDriver(objective) : liveDriver;
      setActive(driver.current);
      const created = await driver.current.create(objective);
      setView(created);
      await run(created.mission_id);
    } catch (err) {
      setError(message(err));
      setPhase("error");
    }
  }, [objective, replay, run]);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void start();
  }, [start]);

  // reveal recorded steps one at a time so the pipeline can be followed (all of them are real trace steps)
  useEffect(() => {
    if (shown >= events.length) return;
    const backlog = events.length - shown;
    const timer = window.setTimeout(() => setShown((n) => n + 1), shown === 0 ? 300 : backlog > 6 ? 260 : 640);
    return () => window.clearTimeout(timer);
  }, [events.length, shown]);

  const caughtUp = shown >= events.length;
  const settled = caughtUp && phase !== "running" && phase !== "starting";
  useEffect(() => {
    onSettled(!settled || view?.status === "waiting_approval" || view?.status === "needs_clarification");
  }, [settled, view?.status, onSettled]);

  async function stop() {
    abort.current?.abort();
    if (view && driver.current?.kind === "live") {
      try {
        const session = await api.session();
        if (session.authenticated) setView(await driver.current.cancel(view.mission_id));
      } catch { /* the stop is still effective in the UI; the server finishes its current step */ }
    }
  }

  const visible = events.slice(0, shown);
  const waitingStage = settled && view?.status === "waiting_approval" ? 5 : null;
  const continueWith = (next: MissionView) => {
    setView(next);
    void run(next.mission_id);
  };
  const interp = visible.find((e) => e.phase === "interpret");

  return <article className="cx-turn">
    <div className="cx-user"><span className="cx-avatar"><User size={15} /></span><p>{objective}</p></div>
    <div className="cx-agent">
      <span className="cx-avatar cx-avatar-agent"><Bot size={15} /></span>
      <div className="cx-agent-body">
        <div className="cx-turn-meta">
          <span className="cx-tag" data-mode={view?.mode ?? (replay ? "replay" : "live")}>{view?.mode === "replay" ? (replay ? "Recorded run" : "Replay · recorded model replies") : view?.mode === "deterministic" ? "Deterministic · no model" : view?.mode === "cache" ? "Cached model reply" : view ? `Live · ${model}` : "Starting"}</span>
          {interp && <span className="cx-tag" data-mode={interp.actor === "llm" ? "llm" : "fallback"}>{interp.actor === "llm" ? `Interpreted by ${model}` : "Rules interpretation (fallback)"}</span>}
          {view && <span className="cx-tag">Mission {view.mission_id.slice(0, 14)}</span>}
          {(phase === "running" || phase === "starting") && active?.kind !== "recorded" && <button type="button" className="cx-stop" onClick={() => void stop()}><Square size={11} /> Stop</button>}
        </div>
        <Pipeline events={visible} waiting={waitingStage} running={!settled} />
        <ol className="cx-feed">
          {visible.map((event) => {
            const { title, icon: Icon, who } = eventTitle(event, model);
            const engine = stageOf(event) === 3;
            return <li key={event.seq} data-engine={engine || undefined} data-actor={event.actor}>
              <span className="cx-feed-icon"><Icon size={14} /></span>
              <div><p><b>{title}</b><small>{who}{event.latency_ms ? ` · ${event.latency_ms < 1000 ? `${event.latency_ms} ms` : `${(event.latency_ms / 1000).toFixed(1)} s`}` : ""}</small></p>
                <RawStep text={event.summary} />
                {engine && <EngineGauge summary={event.summary} />}
                {!!event.capabilities?.length && <div className="cx-caps">{event.capabilities.map((c) => <span key={c.id}>{c.capability} → {c.specialist.replace(/^runtime:/, "")}</span>)}</div>}
              </div>
            </li>;
          })}
          {!settled && <li className="cx-working"><Loader2 className="cx-spin" size={14} /><span>{phase === "starting" ? "Creating the mission…" : caughtUp ? (active?.kind === "live" && !events.length ? `Working — ${model === "no model" ? "rules" : model} is reading your objective…` : "Working on the next step…") : "…"}</span></li>}
        </ol>
        {phase === "error" && <div className="cx-error-box" role="alert"><p>{error}</p><button type="button" className="cx-btn" onClick={() => { started.current = true; setEvents([]); setShown(0); lastSeq.current = 0; void start(); }}><RotateCcw size={13} /> Try again</button></div>}
        {phase === "stopped" && <p className="cx-muted">Stopped. {view?.status === "cancelled" ? "The mission was cancelled." : "The server finishes its current step; nothing further is sent."}</p>}
        {settled && view && phase === "idle" && active && <>
          {view.status === "waiting_approval" && <ApprovalCard view={view} events={visible} driver={active} onApproved={continueWith} />}
          {view.status === "needs_clarification" && <ClarifyCard view={view} driver={active} onAnswered={continueWith} />}
          {["done", "infeasible", "failed", "needs_human", "cancelled"].includes(view.status) && <MissionResult view={view} />}
          {(view.status === "waiting_event" || view.status === "waiting_evidence") && <p className="cx-muted">The mission is waiting for an outside event (for example a supplier reply). Continue it in the <Link to={`/missions?mission=${encodeURIComponent(view.mission_id)}`}>mission workspace</Link>.</p>}
        </>}
      </div>
    </div>
  </article>;
}

// ------------------------------------------------------------------ page
function ModeBanner({ replay, runtime, failed }: { replay: boolean; runtime?: RuntimeStatus; failed: boolean }) {
  if (replay) return <p className="cx-banner" data-mode="replay"><span /> Replay mode: recorded runs of the two suggested missions (real API responses, interpretation by DeepSeek V4.1 Flash). <a href="?replay=0">Switch to live</a></p>;
  if (failed) return <p className="cx-banner" data-mode="error"><span /> The backend is not reachable. Start it with <code>python -m cpath.cli serve</code>, or <a href="?replay=1">watch the recorded runs</a>.</p>;
  if (!runtime) return <p className="cx-banner"><span /> Checking the backend…</p>;
  if (runtime.mode === "live") return <p className="cx-banner" data-mode="live"><span /> Live: objectives are read by {modelName(runtime.runtime_model)} via {runtime.selected_provider === "cline" ? "Cline" : runtime.selected_provider}; all planning, maths and checks run on this server. Actions are simulated.</p>;
  if (runtime.mode === "replay") return <p className="cx-banner" data-mode="replay"><span /> Backend replay: model replies come from recordings of {modelName(runtime.runtime_model)} (no network). Everything else runs live.</p>;
  return <p className="cx-banner" data-mode="deterministic"><span /> Deterministic: no model is configured, so the rules interpreter reads objectives. {runtime.reason}</p>;
}

export default function ChatPage() {
  const replay = isReplay();
  const runtime = useQuery({ queryKey: ["chat", "runtime"], queryFn: ({ signal }) => missions.runtime(signal), enabled: !replay, retry: false });
  const [params, setParams] = useSearchParams();
  // links from the home page: /try?prompt=<slug> or /try?objective=<text> start that mission on arrival
  const [turns, setTurns] = useState<{ id: number; objective: string }[]>(() => {
    const objective = params.get("objective") ?? PROMPTS.find((p) => p.slug === params.get("prompt"))?.objective;
    return objective?.trim() ? [{ id: Date.now(), objective: objective.trim() }] : [];
  });
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(turns.length > 0);
  const bottom = useRef<HTMLDivElement>(null);
  const model = replay ? "DeepSeek V4.1 Flash" : modelName(runtime.data?.mode === "deterministic" ? null : runtime.data?.runtime_model);
  const onSettled = useCallback((value: boolean) => setBusy(value), []);
  const blocked = busy || (!replay && !runtime.data);
  const send = useCallback((objective: string) => {
    const text = objective.trim();
    if (!text || blocked) return;
    setTurns((prev) => [...prev, { id: Date.now(), objective: text }]);
    setDraft("");
    setBusy(true);
    window.setTimeout(() => bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }), 80);
  }, [blocked]);

  useEffect(() => {
    if (params.has("objective") || params.has("prompt")) setParams({}, { replace: true });
  }, [params, setParams]);
  function submit(event: FormEvent) {
    event.preventDefault();
    send(draft);
  }

  return <div className="cx-page">
    <section className="cx-head fx-wrap">
      <p className="fx-eyebrow">Try it yourself · Synthetic Project Alpha</p>
      <h1>Ask Axiom to solve a project problem.</h1>
      <p>Pick a tested objective or write your own. You will see each agent step, the maths behind the decision, your approval, and the result.</p>
      <ModeBanner replay={replay} runtime={runtime.data} failed={runtime.isError} />
    </section>
    <section className="cx-thread fx-wrap" aria-live="polite">
      {turns.length === 0 && <div className="cx-suggest">
        {PROMPTS.map((prompt) => <button key={prompt.slug} type="button" className="cx-suggestion" disabled={blocked} onClick={() => send(prompt.objective)}>
          <span className="cx-suggest-tag">Tested prompt</span><strong>{prompt.title}</strong><span>“{prompt.objective}”</span><small>{prompt.hint}</small>
        </button>)}
      </div>}
      {turns.map((turn) => <MissionTurn key={turn.id} objective={turn.objective} replay={replay} model={model} onSettled={onSettled} />)}
      <div ref={bottom} />
    </section>
    <form className="cx-composer fx-wrap" onSubmit={submit}>
      {turns.length > 0 && <div className="cx-composer-chips">{PROMPTS.map((p) => <button key={p.slug} type="button" className="cx-chip" disabled={blocked} onClick={() => send(p.objective)}>{p.title}</button>)}</div>}
      <div className="cx-input">
        <label className="sr-only" htmlFor="cx-objective">Your objective</label>
        <textarea id="cx-objective" rows={1} value={draft} maxLength={1600} placeholder={replay ? "Replay mode: choose one of the tested prompts" : "Describe what needs to happen, e.g. “Which late submittals threaten Hall 2?”"}
          onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(draft); } }} disabled={replay} />
        <button type="submit" aria-label="Send objective" disabled={blocked || !draft.trim()}>{busy ? <Loader2 className="cx-spin" size={17} /> : <ArrowUp size={17} />}</button>
      </div>
      <small className="cx-foot">Synthetic data. Messages and orders go to a simulated outbox; nothing leaves this machine except the model call.</small>
    </form>
  </div>;
}
