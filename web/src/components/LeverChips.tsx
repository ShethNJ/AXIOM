import type { ProjectState } from "@/api/types";
import { leverMap } from "@/lib/derive";
import { cn } from "@/lib/utils";

export function LeverChips({ ids, project, className }: { ids: string[] | undefined; project?: ProjectState; className?: string }) {
  if (!ids || ids.length === 0) return <span className={cn("text-xs text-fg-subtle", className)}>no levers</span>;
  const m = leverMap(project);
  return (
    <span className={cn("inline-flex flex-wrap gap-1", className)}>
      {ids.map((id) => (
        <span key={id} title={id} className="rounded border border-border-strong bg-surface-2 px-1.5 py-0.5 text-2xs">
          {m.get(id)?.name ?? id}
        </span>
      ))}
    </span>
  );
}
