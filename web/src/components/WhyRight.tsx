import { Lightbulb } from "lucide-react";
import type { ReactNode } from "react";

/** "Why this is right": the economics / maths behind a recommendation, with the API's own numbers. */
export function WhyRight({ children, title = "Why this is right" }: { children: ReactNode; title?: string }) {
  return (
    <section className="rounded-md border border-border bg-surface-2 px-4 py-3" aria-label={title}>
      <div className="mb-1.5 flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wide text-fg-muted">
        <Lightbulb className="size-3.5" aria-hidden /> {title}
      </div>
      <div className="space-y-1.5 text-sm leading-relaxed">{children}</div>
    </section>
  );
}
