import { MessageCircleQuestion, UserRound } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * needs_human as a first-class outcome (not an error): the backend declined to guess. Shows the reason and the
 * one clarifying question when the compiler produced one (cpath.ir.compile.NeedsHuman.question).
 */
export function NeedsHumanCallout({
  reason,
  question,
  title = "Needs a human",
  children,
  className,
}: {
  reason: string | null | undefined;
  question?: string | null;
  title?: string;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <section
      aria-label={title}
      data-testid="needs-human"
      className={cn(
        "flex flex-col gap-2 rounded-md border border-accent/50 bg-accent-soft px-4 py-3",
        className,
      )}
    >
      <div className="flex items-center gap-2 text-sm font-semibold text-accent">
        <UserRound className="size-4" aria-hidden />
        {title}
      </div>
      <div>
        <div className="text-2xs font-medium uppercase tracking-wide text-fg-muted">
          Reason
        </div>
        <p className="text-sm text-fg break-words">
          {reason || "The backend set needs_human without a reason."}
        </p>
      </div>
      {question ? (
        <div className="rounded-md border border-border-strong bg-surface px-3 py-2">
          <div className="flex items-center gap-1.5 text-2xs font-medium uppercase tracking-wide text-fg-muted">
            <MessageCircleQuestion className="size-3.5" aria-hidden />{" "}
            Clarifying question
          </div>
          <p
            className="mt-0.5 text-sm font-medium text-fg"
            data-testid="clarifying-question"
          >
            {question}
          </p>
        </div>
      ) : question === null ? (
        <p className="text-xs text-fg-muted">
          No clarifying question was produced; the reason says what the backend
          needs.
        </p>
      ) : null}
      {children}
    </section>
  );
}
