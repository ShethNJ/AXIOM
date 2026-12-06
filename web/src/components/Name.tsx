import { useNamer } from "@/lib/names";
import { cn } from "@/lib/utils";

/**
 * A project id shown by its human name ("480 V switchgear fabrication"), with the id on hover and,
 * when `hint` is set, as a small monospace suffix. Unknown ids render as themselves.
 */
export function Name({ id, hint, className }: { id: string; hint?: boolean; className?: string }) {
  const n = useNamer();
  const known = n.known(id);
  return (
    <span className={className} title={known ? `id: ${id}` : undefined} data-id={id}>
      {n.name(id)}
      {hint && known && <span className="ml-1 font-mono text-2xs text-fg-subtle">{id}</span>}
    </span>
  );
}

/** A lever set as names joined by "+", ids on hover. */
export function LeverList({ ids, className }: { ids: string[] | undefined; className?: string }) {
  const n = useNamer();
  if (!ids || ids.length === 0) return <span className={cn("text-fg-subtle", className)}>no levers</span>;
  return (
    <span className={className}>
      {ids.map((id, i) => (
        <span key={id}>
          {i > 0 && " + "}
          <span title={`id: ${id}`}>{n.name(id)}</span>
        </span>
      ))}
    </span>
  );
}
