import type { ReactNode } from "react";
import { StatusLabel } from "@/components/Status";
import { toneText, type StatusTone } from "@/lib/status";
import { cn } from "@/lib/utils";

/**
 * Stat tile (dataviz figure contract): label (sentence case) · value (proportional figures, semibold) ·
 * status (icon + word, optional) · one sub-line. No border box inside a card: tiles sit on the page plane.
 */
export function Kpi({
  label,
  value,
  sub,
  tone: toneIn = "neutral",
  status,
  size = "stat",
  className,
}: {
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  /** "accent" is kept for older call sites and means warning (amber). */
  tone?: StatusTone | "accent";
  /** Word shown with the status icon, e.g. "Late", "Certified". Required for colour to carry meaning. */
  status?: ReactNode;
  size?: "stat" | "hero";
  className?: string;
}) {
  const tone: StatusTone = toneIn === "accent" ? "warning" : toneIn;
  return (
    <div className={cn("flex min-w-0 flex-col gap-1.5 rounded-lg border border-border bg-surface px-5 py-4", className)}>
      <div className="text-xs font-medium text-fg-muted">{label}</div>
      <div className={cn("figure", size === "hero" ? "t-hero" : "t-stat", tone !== "neutral" && toneText[tone])}>{value}</div>
      {status && <StatusLabel tone={tone}>{status}</StatusLabel>}
      {sub && <div className="text-xs leading-relaxed text-fg-muted">{sub}</div>}
    </div>
  );
}
