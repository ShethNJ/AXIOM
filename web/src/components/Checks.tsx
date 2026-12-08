import { CheckCircle2, XCircle } from "lucide-react";
import type { Verdict } from "@/api/types";
import { cn } from "@/lib/utils";

/** Independent checker verdicts: pass/fail with icon + word, never colour alone. */
export function Checks({ checks, className, compact }: { checks: Verdict[]; className?: string; compact?: boolean }) {
  if (!checks.length) return <div className={cn("text-xs text-fg-subtle", className)}>No checker verdict in this response.</div>;
  return (
    <ul className={cn("flex flex-col gap-1", className)}>
      {checks.map((c) => (
        <li key={c.check} className="flex items-start gap-1.5 text-xs">
          {c.passed ? (
            <CheckCircle2 className="mt-px size-3.5 shrink-0 text-success" aria-hidden />
          ) : (
            <XCircle className="mt-px size-3.5 shrink-0 text-danger" aria-hidden />
          )}
          <span>
            <span className={cn("font-medium", !c.passed && "text-danger")}>{c.passed ? "passed" : "FAILED"}</span>{" "}
            <span className="font-mono text-2xs text-fg-muted">{c.check}</span>
            {!compact && c.detail && <span className="block text-fg-muted">{c.detail}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}
