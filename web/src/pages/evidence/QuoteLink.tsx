import { Quote } from "lucide-react";
import type { SourceRef } from "@/api/types";
import type { Focus } from "./DocumentText";

/** A cited quote; activating it opens the document with the span highlighted. */
export function QuoteLink({ source, onOpen }: { source: SourceRef | null | undefined; onOpen: (f: Focus) => void }) {
  if (!source) return <span className="text-xs text-fg-subtle">no source</span>;
  return (
    <button
      type="button"
      onClick={() => onOpen({ docId: source.doc_id, start: source.start, end: source.end })}
      className="group flex max-w-prose items-start gap-1 rounded-sm text-left text-xs hover:text-accent focus-visible:outline-2 focus-visible:outline-ring"
      title={`Open ${source.doc_id} at this quote`}
    >
      <Quote className="mt-0.5 size-3 shrink-0 text-fg-subtle group-hover:text-accent" aria-hidden />
      <span>
        <span className="italic">“{source.quote}”</span> <code className="font-mono text-2xs text-fg-subtle">{source.doc_id}</code>
      </span>
    </button>
  );
}
