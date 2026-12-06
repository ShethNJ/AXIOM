import type { ReactNode } from "react";
import { Num } from "@/components/Num";
import { dayToDate } from "@/lib/derive";
import { cn } from "@/lib/utils";
import { useNames } from "./names";

/** "Switchgear fabrication (SWGR-FAB)": the human name first, the id as small secondary text. Unknown ids show the id. */
export function Named({
  id,
  className,
}: {
  id: string | null | undefined;
  className?: string;
}) {
  const { name } = useNames();
  if (!id) return <span className="text-fg-subtle">none</span>;
  const n = name(id);
  if (!n)
    return (
      <code className={cn("font-mono text-[0.92em]", className)}>{id}</code>
    );
  return (
    <span className={className}>
      {n} <span className="font-mono text-2xs text-fg-subtle">({id})</span>
    </span>
  );
}

/** "day 95 (12 Mar 2027)": the project day via <Num> plus its calendar date from the project's day-0 date. */
export function DayDate({
  day,
  source,
}: {
  day: number | null | undefined;
  source: string;
}) {
  const { day0 } = useNames();
  const date = typeof day === "number" ? dayToDate(day, day0) : null;
  return (
    <span>
      <Num value={day} unit="day" source={source} />
      {date && <span className="text-fg-muted"> ({date})</span>}
    </span>
  );
}

/** Plumbing (API paths, ids, hashes, raw JSON) kept out of the primary UI, one click away. */
export function TechDetails({
  children,
  label = "Technical details",
  className,
}: {
  children: ReactNode;
  label?: string;
  className?: string;
}) {
  return (
    <details className={cn("group text-xs", className)}>
      <summary className="inline-flex cursor-pointer select-none items-center gap-1 rounded text-fg-muted hover:text-fg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">
        {label}
      </summary>
      <div className="mt-2 flex flex-col gap-2 border-l-2 border-border pl-3 text-fg-muted">
        {children}
      </div>
    </details>
  );
}
