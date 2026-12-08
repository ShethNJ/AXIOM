import { useQuery } from "@tanstack/react-query";
import { AlertCircle, ArrowUpRight, Database, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, ReplayMissError } from "@/api/client";
import { mode } from "@/api/hooks";
import { missions, type MissionMode } from "@/api/mission";
import type { Document, SourceRef } from "@/api/types";
import { Num } from "@/components/Num";
import { LoadingState, ErrorState } from "@/components/states";

export const missionLabels: Record<MissionMode, string> = {
  live: "Live inference", cache: "Cached inference", replay: "Recorded replay", deterministic: "Deterministic engines",
};
export const humanize = (s: string) => s.replaceAll("_", " ");
export const selectClass = "h-9 max-w-full rounded-md border border-border-strong bg-surface px-2.5 text-sm text-fg";
export const linkClass = "inline-flex items-center gap-1 font-medium text-accent hover:underline";

export function missionLink(path: string, id?: string) {
  return id ? path + "?mission=" + encodeURIComponent(id) : path;
}

export function unavailable(error: unknown) {
  return error instanceof ReplayMissError || (error instanceof ApiError && [404, 405, 501].includes(error.status));
}

export function useMissionSelection() {
  const [params, setParams] = useSearchParams();
  const list = useQuery({
    queryKey: [mode(), "v6", "missions"],
    queryFn: ({ signal }) => missions.list(signal),
    retry: false,
  });
  const objective = params.get("objective") ?? "";
  const id = params.get("mission") ?? (params.has("objective") ? "" : list.data?.[0]?.mission_id ?? "");
  const view = useQuery({
    queryKey: [mode(), "v6", "mission", id],
    queryFn: ({ signal }) => missions.view(id, signal),
    enabled: !!id,
    retry: false,
    refetchInterval: mode() === "live" ? 5000 : false,
  });
  const select = (next: string, clearObjective = false) => setParams((current) => {
    const updated = new URLSearchParams(current);
    if (next) updated.set("mission", next);
    else updated.delete("mission");
    if (clearObjective) updated.delete("objective");
    return updated;
  });
  return { list, view, id, objective, select, mission: view.data ?? list.data?.find((m) => m.mission_id === id) };
}

export function MissionPicker({ selection, disabled = false }: { selection: ReturnType<typeof useMissionSelection>; disabled?: boolean }) {
  if (!selection.list.data?.length) return null;
  return (
    <label className="flex min-w-0 flex-col gap-1 text-xs font-medium text-fg-muted">
      Active mission
      <select value={selection.id} onChange={(e) => selection.select(e.target.value)} className={selectClass + " w-full max-w-xs"} disabled={disabled}>
        {!selection.list.data.some((m) => m.mission_id === selection.id) && <option value={selection.id}>{selection.id || "Choose an existing mission"}</option>}
        {selection.list.data.map((m) => <option value={m.mission_id} key={m.mission_id}>{m.contract.summary || m.contract.objective_text}</option>)}
      </select>
    </label>
  );
}

export function Workspace({ title, description, icon: Icon, actions, children, className = "" }: {
  title: string; description: string; icon: LucideIcon; actions?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <div className={"mission-workspace mx-auto flex max-w-[1440px] flex-col gap-4 pb-10 lg:gap-5 " + className}>
      <div className="mission-title flex flex-wrap items-end justify-between gap-4 border-b border-border pb-5 pt-2">
        <div className="min-w-0">
          <div className="mb-3 grid size-10 place-items-center rounded-lg border border-border-strong bg-surface text-accent"><Icon size={20} aria-hidden /></div>
          <h1 className="text-[1.85rem] font-semibold leading-tight tracking-tight sm:text-4xl">{title}</h1>
          <p className="mt-2 max-w-2xl text-sm text-fg-muted">{description}</p>
        </div>
        {actions}
      </div>
      {children}
    </div>
  );
}

export function Panel({ title, detail, action, children }: { title: string; detail?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="min-w-0 rounded-xl border border-border bg-surface shadow-[0_1px_1px_rgb(0_0_0/0.03)]">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3.5 sm:px-5">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
          {detail && <p className="mt-0.5 text-xs text-fg-muted">{detail}</p>}
        </div>
        {action}
      </div>
      <div className="min-w-0 p-4 sm:p-5">{children}</div>
    </section>
  );
}

export function Empty({ title, children, danger = false }: { title: string; children?: ReactNode; danger?: boolean }) {
  const Icon = danger ? AlertCircle : Database;
  return (
    <div role={danger ? "alert" : "status"} className="flex items-start gap-3 rounded-lg border border-dashed border-border-strong bg-bg px-4 py-4">
      <Icon className={"mt-0.5 size-4 shrink-0 " + (danger ? "text-danger" : "text-fg-subtle")} aria-hidden />
      <div className="min-w-0 space-y-1"><p className="font-medium">{title}</p><div className="text-xs leading-relaxed text-fg-muted">{children}</div></div>
    </div>
  );
}

export function SourceState({ error, loading, subject, onRetry }: { error: unknown; loading?: boolean; subject: string; onRetry?: () => void }) {
  if (loading) return <LoadingState label={"Loading " + subject} rows={2} />;
  if (!error) return null;
  if (unavailable(error)) {
    return <Empty title={subject + (mode() === "replay" ? " not recorded" : " unavailable")}>
      {mode() === "replay" ? "This replay contains only recorded backend responses." : "This backend does not expose the required workspace endpoint."}
    </Empty>;
  }
  return <ErrorState error={error} onRetry={onRetry} />;
}

export function Metrics({ children }: { children: ReactNode }) {
  return <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border lg:grid-cols-4">{children}</dl>;
}
export function Metric({ label, children, detail }: { label: string; children: ReactNode; detail?: string }) {
  return <div className="min-w-0 bg-surface p-3 sm:p-4">
    <dt className="text-xs font-medium text-fg-muted">{label}</dt>
    <dd className="mt-1 break-words text-lg font-semibold tracking-tight sm:text-xl">{children}</dd>
    {detail && <p className="mt-0.5 text-xs text-fg-subtle">{detail}</p>}
  </div>;
}

export function Raw({ value }: { value: unknown }) {
  return <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-bg p-3 text-xs text-fg-muted">{JSON.stringify(value, null, 2)}</pre>;
}

export function Quote({ source, document }: { source: SourceRef; document?: Document }) {
  // Python span offsets count Unicode code points. JS string offsets count UTF-16 code units.
  const chars = document ? Array.from(document.text) : [];
  const selection = chars.slice(source.start, source.end).join("");
  const exact = !!document && source.start >= 0 && source.start < source.end && source.end <= chars.length && selection === source.quote;
  return (
    <div className="space-y-2 text-xs">
      <p className="font-mono text-fg-muted">{source.doc_id} · <Num value={source.start} unit="count" source="source.start" />–<Num value={source.end} unit="count" source="source.end" /></p>
      <blockquote className="whitespace-pre-wrap break-words border-l-2 border-accent pl-3 text-sm">{source.quote}</blockquote>
      {document && (exact ? (
        <details className="rounded-md border border-border bg-bg p-2.5">
          <summary className="cursor-pointer font-medium">Show exact span in document</summary>
          <p className="mt-2 max-h-60 overflow-auto whitespace-pre-wrap break-words">{chars.slice(0, source.start).join("")}<mark className="bg-accent-soft text-fg underline decoration-accent">{selection}</mark>{chars.slice(source.end).join("")}</p>
        </details>
      ) : <p role="alert" className="text-danger">The quote differs from the document at these offsets.</p>)}
    </div>
  );
}

export function WorkLink({ to, children }: { to: string; children: ReactNode }) {
  return <Link to={to} className={linkClass}>{children}<ArrowUpRight className="size-3.5" aria-hidden /></Link>;
}
