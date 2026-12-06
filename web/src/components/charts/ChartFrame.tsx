import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/**
 * Chart container (dataviz Tier 0): optional title and caption, the legend row, and the table-view toggle
 * (the accessibility twin every chart ships). Grows with its content: no fixed height, no nested scroll.
 *
 * Shared with every page: import { ChartFrame, LegendItem } from "@/components/charts/ChartFrame".
 */
export function ChartFrame({
  title,
  caption,
  legend,
  table,
  children,
  className,
  defaultView = "chart",
}: {
  title?: ReactNode;
  caption?: ReactNode;
  /** LegendItem elements. Always pass one per series when there are two or more series. */
  legend?: ReactNode;
  /** The same values as a table: required. */
  table: ReactNode;
  children: ReactNode;
  className?: string;
  defaultView?: "chart" | "table";
}) {
  const [view, setView] = useState(defaultView);
  return (
    <figure className={cn("flex min-w-0 flex-col gap-3", className)}>
      {(title || caption) && (
        <figcaption className="flex flex-col gap-0.5">
          {title && <div className="t-section">{title}</div>}
          {caption && <div className="t-caption">{caption}</div>}
        </figcaption>
      )}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-fg-muted">
        {legend}
        <Button
          size="sm"
          variant="ghost"
          className="ml-auto text-fg-muted"
          onClick={() => setView((v) => (v === "chart" ? "table" : "chart"))}
          aria-pressed={view === "table"}
        >
          {view === "table" ? "Show chart" : "Show table"}
        </Button>
      </div>
      {view === "table" ? <div className="overflow-x-auto">{table}</div> : children}
    </figure>
  );
}

export type LegendMark = "line" | "bar" | "dot" | "ring" | "diamond" | "whisker";

/** One legend entry: the mark mirrors the chart's mark (line for lines, rect for bars, dot for dots). */
export function LegendItem({ mark, color, children }: { mark: LegendMark; color: string; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <svg width="20" height="12" viewBox="0 0 20 12" aria-hidden className="shrink-0">
        {mark === "line" && <line x1="1" x2="19" y1="6" y2="6" stroke={color} strokeWidth="2" strokeLinecap="round" />}
        {mark === "bar" && <rect x="2" y="2" width="16" height="8" rx="2" fill={color} />}
        {mark === "dot" && <circle cx="10" cy="6" r="4.5" fill={color} />}
        {mark === "ring" && <circle cx="10" cy="6" r="4" fill="var(--surface)" stroke={color} strokeWidth="2" />}
        {mark === "diamond" && (
          <rect x="6" y="2" width="8" height="8" transform="rotate(45 10 6)" fill="var(--surface)" stroke={color} strokeWidth="2" />
        )}
        {mark === "whisker" && (
          <g stroke={color} strokeWidth="2" strokeLinecap="round">
            <line x1="3" x2="17" y1="6" y2="6" />
            <line x1="3" x2="3" y1="2" y2="10" />
            <line x1="17" x2="17" y1="2" y2="10" />
          </g>
        )}
      </svg>
      {children}
    </span>
  );
}
