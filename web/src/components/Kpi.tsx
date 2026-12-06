import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** A stat tile: one headline backend value, a label and a sub-line. */
export function Kpi({
  label,
  value,
  sub,
  tone = "neutral",
  className,
}: {
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  tone?: "neutral" | "danger" | "success" | "accent";
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col gap-1 rounded-lg border border-border bg-surface px-4 py-3.5", className)}>
      <div className="text-2xs font-medium uppercase tracking-wide text-fg-subtle">{label}</div>
      <div
        className={cn(
          "text-2xl font-semibold tracking-tight tabular",
          tone === "danger" && "text-danger",
          tone === "success" && "text-success",
          tone === "accent" && "text-accent",
        )}
      >
        {value}
      </div>
      {sub && <div className="text-xs text-fg-muted">{sub}</div>}
    </div>
  );
}
