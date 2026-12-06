import { useEffect, useMemo, useRef } from "react";
import type { Document } from "@/api/types";
import { Num } from "@/components/Num";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { VerdictBadge } from "@/pages/workspace/common/bits";
import { quoteMatches, segment, type Span } from "./spans";

export interface Focus {
  docId: string;
  start: number;
  end: number;
}

const kindLabel: Record<Span["refs"][number]["kind"], string> = {
  fact: "fact",
  claim: "claim",
  constraint: "constraint",
  preview: "claim",
};

/**
 * A document's text with every cited span highlighted at its character offsets. Spans are also listed as
 * buttons below the text (keyboard access); choosing one highlights and scrolls to it.
 */
export function DocumentText({
  doc,
  spans,
  focus,
  onFocus,
  source,
}: {
  doc: Document;
  spans: Span[];
  focus?: Focus | null;
  onFocus?: (f: Focus) => void;
  source: string;
}) {
  const segs = useMemo(() => segment(doc.text, spans, (doc.quoted_spans ?? []) as [number, number][]), [doc, spans]);
  const focused = useRef<HTMLElement | null>(null);
  const isFocus = (s: { start: number; end: number }) =>
    !!focus && focus.docId === doc.doc_id && s.start >= focus.start && s.end <= focus.end;
  useEffect(() => {
    focused.current?.scrollIntoView?.({ block: "center", behavior: "auto" });
  }, [focus]);
  const mismatches = spans.filter((s) => quoteMatches(doc, s) === false);
  const firstFocus = segs.findIndex((g) => g.spans.length > 0 && isFocus(g));

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-muted">
        <Badge variant="outline" className="normal-case">
          {doc.kind}
        </Badge>
        <span className="break-all">from {doc.sender}</span>
        <span>
          sent <Num value={doc.sent_day} unit="day" source={`${source}.sent_day`} />
        </span>
        {doc.version != null && (
          <span>
            version <Num value={doc.version} unit="count" source={`${source}.version`} />
          </span>
        )}
        {doc.supersedes && <span>supersedes {doc.supersedes}</span>}
      </div>
      {doc.subject && <h3 className="text-sm font-semibold">{doc.subject}</h3>}
      <div
        className="max-h-[28rem] overflow-auto rounded-md border border-border bg-surface-2/40 px-3 py-2"
        tabIndex={0}
        aria-label={`Text of ${doc.doc_id}`}
      >
        <p className="whitespace-pre-wrap font-mono text-xs leading-relaxed" data-testid="document-text">
          {segs.map((g, gi) => {
            const hit = g.spans.length > 0;
            const f = hit && isFocus(g);
            const ref = gi === firstFocus ? (el: HTMLElement | null) => void (focused.current = el) : undefined;
            if (!hit && !g.quoted) return <span key={g.start}>{g.text}</span>;
            return (
              <mark
                key={g.start}
                ref={ref}
                data-span={hit ? `${g.spans[0].start}-${g.spans[0].end}` : undefined}
                data-focus={f || undefined}
                title={
                  hit
                    ? g.spans.flatMap((s) => s.refs.map((r) => `${kindLabel[r.kind]} ${r.id}`)).join("\n")
                    : "quoted text from an earlier message"
                }
                className={cn(
                  "rounded-sm text-fg",
                  hit ? "bg-accent-soft underline decoration-accent decoration-1 underline-offset-2" : "bg-transparent",
                  g.quoted && "italic text-fg-muted",
                  f && "bg-accent-fill text-accent-fill-fg outline outline-1 outline-accent",
                )}
              >
                {g.text}
              </mark>
            );
          })}
        </p>
      </div>
      {mismatches.length > 0 && (
        <div role="alert" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger">
          {mismatches.length} quote{mismatches.length === 1 ? " does" : "s do"} not equal the document text at the recorded offsets.
        </div>
      )}
      {spans.length > 0 && onFocus && (
        <div>
          <div className="mb-1 text-2xs font-medium uppercase tracking-wide text-fg-muted">Cited spans ({spans.length})</div>
          <ul className="flex flex-col gap-1">
            {spans.map((s) => {
              const ok = quoteMatches(doc, s);
              return (
                <li key={`${s.start}-${s.end}`}>
                  <button
                    type="button"
                    onClick={() => onFocus({ docId: doc.doc_id, start: s.start, end: s.end })}
                    aria-pressed={isFocus(s)}
                    className="flex w-full flex-col gap-0.5 rounded-md border border-border px-2 py-1 text-left text-xs hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-ring aria-pressed:border-accent/60 aria-pressed:bg-surface-2"
                  >
                    <span className="flex flex-wrap items-center gap-1.5">
                      <code className="font-mono text-2xs text-fg-subtle">
                        [<Num value={s.start} unit="none" source="span.start" />, <Num value={s.end} unit="none" source="span.end" />)
                      </code>
                      {ok !== null && <VerdictBadge passed={ok}>{ok ? "quote exact" : "quote mismatch"}</VerdictBadge>}
                      {s.refs.map((r) => (
                        <Badge
                          key={`${r.kind}${r.id}`}
                          variant="neutral"
                          className="max-w-full truncate normal-case font-mono"
                          title={r.id}
                        >
                          {kindLabel[r.kind]} {r.label ?? r.id}
                        </Badge>
                      ))}
                    </span>
                    <span className="line-clamp-2">“{doc.text.slice(s.start, s.end)}”</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
