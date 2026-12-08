import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * The plumbing behind a card (API paths, analyzer names, run ids, raw certificate text, check ids), collapsed
 * by default so the primary UI reads in plain language. Native <details>: keyboard and screen-reader ready.
 */
export function TechnicalDetails({
  children,
  label = "Technical details",
  className,
}: {
  children: ReactNode;
  label?: string;
  className?: string;
}) {
  return (
    <details className={cn("group rounded-md text-xs text-fg-muted", className)}>
      <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded px-1 py-0.5 text-fg-subtle select-none hover:text-fg [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-3.5 transition-transform group-open:rotate-90" aria-hidden />
        {label}
      </summary>
      <div className="mt-2 flex flex-col gap-2 border-l-2 border-border pl-3">{children}</div>
    </details>
  );
}

/** One "key: value" line inside TechnicalDetails, value in monospace. */
export function TechRow({ k, children }: { k: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap gap-x-2">
      <span className="text-fg-subtle">{k}</span>
      <span className="min-w-0 font-mono text-2xs break-all text-fg-muted">{children}</span>
    </div>
  );
}
