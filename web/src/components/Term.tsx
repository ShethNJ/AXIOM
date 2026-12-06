import type { ReactNode } from "react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { GLOSSARY, type GlossaryId } from "@/lib/glossary";
import { cn } from "@/lib/utils";

/** A term of art with its glossary definition on hover and keyboard focus. */
export function Term({ id, children, className }: { id: GlossaryId; children?: ReactNode; className?: string }) {
  const g = GLOSSARY[id];
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          className={cn(
            "cursor-help border-b border-dotted border-fg-subtle text-left decoration-transparent hover:border-accent focus-visible:outline-2 focus-visible:outline-ring",
            className,
          )}
          aria-label={`${g.term}: ${g.short}`}
          data-glossary={id}
        >
          {children ?? g.term}
        </button>
      </TooltipTrigger>
      <TooltipContent className="max-w-md">
        <div className="font-semibold">{g.term}</div>
        <div className="mt-1 text-fg-muted">{g.short}</div>
        <div className="mt-1.5 whitespace-pre-line">{g.body}</div>
        {"formula" in g && g.formula && <div className="mt-1.5 rounded bg-surface-2 px-2 py-1 font-mono text-2xs">{g.formula}</div>}
      </TooltipContent>
    </Tooltip>
  );
}
