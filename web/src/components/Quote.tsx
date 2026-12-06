import type { SourceRef } from "@/api/types";
import { cn } from "@/lib/utils";

/** A source quote: exact text from a document span (checked by code in the backend). */
export function Quote({ s, className }: { s: SourceRef; className?: string }) {
  return (
    <blockquote className={cn("border-l-2 border-accent pl-2.5 text-xs", className)}>
      <span className="text-fg">“{s.quote}”</span>
      <span className="ml-1.5 whitespace-nowrap text-2xs text-fg-subtle">
        {s.doc_id} [{s.start}:{s.end}]
      </span>
    </blockquote>
  );
}
