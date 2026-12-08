import { Quote } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import type { Evidence, Provenance } from "./types";

/** Verbatim evidence: fact id, document id, character span and the quote. Optional `onOpen` links to the document. */
export function EvidenceList({
  items,
  documents,
  onOpen,
  empty = "No source quote recorded by the engine for this item.",
}: {
  items: Evidence[];
  documents?: Record<string, { subject: string; sender: string; sent_day: number }>;
  onOpen?: (e: Evidence) => void;
  empty?: string;
}) {
  if (items.length === 0) return <p className="text-xs text-fg-subtle">{empty}</p>;
  return (
    <ul className="space-y-2" aria-label="Evidence">
      {items.map((e, i) => {
        const doc = documents?.[e.doc_id];
        const body = (
          <>
            <Quote className="mt-0.5 size-3 shrink-0 text-fg-subtle" aria-hidden />
            <span className="min-w-0">
              <span className="italic text-fg">“{e.quote}”</span>
              <span className="mt-0.5 block font-mono text-2xs text-fg-subtle">
                {e.fact_id ? `${e.fact_id} · ` : ""}
                {e.doc_id} [{e.start}:{e.end}]
              </span>
              {doc && (
                <span className="block text-2xs text-fg-subtle">
                  {doc.sender}, day {doc.sent_day}: {doc.subject}
                </span>
              )}
            </span>
          </>
        );
        return (
          <li key={`${e.doc_id}:${e.start}:${i}`} data-fact-id={e.fact_id ?? undefined} data-doc-id={e.doc_id}>
            {onOpen ? (
              <button
                type="button"
                onClick={() => onOpen(e)}
                className="flex items-start gap-1.5 rounded-sm text-left text-xs hover:text-accent focus-visible:outline-2 focus-visible:outline-ring"
                title={`Open ${e.doc_id} at this quote`}
              >
                {body}
              </button>
            ) : (
              <div className="flex items-start gap-1.5 text-xs">{body}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** Collapsible provenance: git commit, generation time, engine functions, parameters, seeds, notes. */
export function ProvenanceNote({ provenance, children }: { provenance: Provenance; children?: ReactNode }) {
  return (
    <details className="text-2xs text-fg-subtle">
      <summary className="cursor-pointer select-none">
        Provenance: commit <code className="font-mono">{provenance.git_commit.slice(0, 10)}</code>, generated {provenance.generated_at}
      </summary>
      <div className="mt-1.5 space-y-1">
        {children}
        <div>
          Engine functions: <code className="font-mono">{provenance.engine_functions.join(", ")}</code>
        </div>
        <div>
          Seeds: <code className="font-mono">{JSON.stringify(provenance.seeds)}</code>
        </div>
        <div>
          Exporter: <code className="font-mono">{provenance.exporter}</code> · project <code className="font-mono">{provenance.project.path}</code> sha256{" "}
          <code className="font-mono">{provenance.project.sha256.slice(0, 12)}</code>
          {provenance.runtime_s != null ? ` · ${provenance.runtime_s} s` : ""}
        </div>
        <ul className="list-disc pl-4">
          {provenance.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      </div>
    </details>
  );
}

/** A small segmented control (radio group semantics) for one-row filters above a chart. */
export function Segmented<T extends string | number>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label: ReactNode }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap items-center gap-1">
      <span className="mr-1 text-xs text-fg-muted">{label}</span>
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          onClick={() => onChange(o.value)}
          className={cn(
            "h-7 rounded-md border px-2 text-xs tabular focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
            o.value === value ? "border-accent bg-accent-soft font-medium text-fg" : "border-border-strong bg-surface text-fg-muted hover:bg-surface-2",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Floating tooltip box (positioned by the chart; pointer-events none so it never steals hover). */
export function TipBox({ left, top, width = 288, children }: { left: number; top: number; width?: number; children: ReactNode }) {
  return (
    <div
      role="tooltip"
      className="pointer-events-none absolute z-10 rounded-md border border-border-strong bg-surface p-2.5 text-xs shadow-lg"
      style={{ left, top, width }}
    >
      {children}
    </div>
  );
}

/** Value-first tooltip row: the value is strong, the label secondary; a short line key when given. */
export function TipRow({ label, value, color, strong }: { label: ReactNode; value: ReactNode; color?: string; strong?: boolean }) {
  return (
    <div className="flex items-baseline gap-2">
      {color && (
        <svg width="12" height="6" aria-hidden className="shrink-0">
          <line x1="0" x2="12" y1="3" y2="3" stroke={color} strokeWidth="2" />
        </svg>
      )}
      <span className={cn("tabular", strong ? "font-semibold text-fg" : "font-medium text-fg")}>{value}</span>
      <span className="text-fg-muted">{label}</span>
    </div>
  );
}

/** Chart / table switch (the table is the accessible twin of every view). */
export function ViewToggle({ table, onChange }: { table: boolean; onChange: (t: boolean) => void }) {
  return (
    <button
      type="button"
      aria-pressed={table}
      onClick={() => onChange(!table)}
      className="ml-auto h-7 rounded-md px-2 text-xs text-fg-muted hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-ring"
    >
      {table ? "Show chart" : "Show table"}
    </button>
  );
}
