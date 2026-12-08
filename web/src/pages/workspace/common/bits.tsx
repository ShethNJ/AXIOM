import {
  AlertTriangle,
  CheckCircle2,
  CircleDashed,
  Clock,
  HelpCircle,
  XCircle,
} from "lucide-react";
import { useId, type ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

const STATUS: Record<
  string,
  {
    variant: "neutral" | "accent" | "danger" | "success" | "outline";
    icon: typeof Clock;
  }
> = {
  done: { variant: "success", icon: CheckCircle2 },
  needs_human: { variant: "danger", icon: AlertTriangle },
  waiting_approval: { variant: "accent", icon: Clock },
  waiting_event: { variant: "neutral", icon: Clock },
  running: { variant: "neutral", icon: CircleDashed },
  pending: { variant: "neutral", icon: CircleDashed },
  unreadable: { variant: "danger", icon: XCircle },
};

/** Job / outbox status with an icon and its label (never colour alone). Unknown values are shown verbatim. */
export function StatusBadge({
  status,
  className,
}: {
  status: string | null | undefined;
  className?: string;
}) {
  const s = status ?? "unknown";
  const m = STATUS[s] ?? { variant: "outline" as const, icon: HelpCircle };
  const Icon = m.icon;
  return (
    <Badge
      variant={m.variant}
      className={cn("normal-case", className)}
      data-status={s}
    >
      <Icon className="size-3" aria-hidden />
      {s.replace(/_/g, " ")}
    </Badge>
  );
}

/** A pass / fail verdict with icon + word. */
export function VerdictBadge({
  passed,
  children,
}: {
  passed: boolean;
  children?: ReactNode;
}) {
  return (
    <Badge variant={passed ? "success" : "danger"} className="normal-case">
      {passed ? (
        <CheckCircle2 className="size-3" aria-hidden />
      ) : (
        <XCircle className="size-3" aria-hidden />
      )}
      {children ?? (passed ? "passed" : "failed")}
    </Badge>
  );
}

/** A hash in monospace: the prefix (first 8) is emphasised because that is what a human types to approve. */
export function Hash({
  value,
  full = false,
  className,
}: {
  value: string | null | undefined;
  full?: boolean;
  className?: string;
}) {
  if (!value)
    return <span className="font-mono text-xs text-fg-subtle">none</span>;
  const head = value.slice(0, 8);
  const tail = value.slice(8);
  return (
    <code
      className={cn("font-mono text-xs break-all", className)}
      title={value}
    >
      <span className="font-semibold text-fg">{head}</span>
      {full ? (
        <span className="text-fg-muted">{tail}</span>
      ) : tail ? (
        <span className="text-fg-subtle">…</span>
      ) : null}
    </code>
  );
}

export function Section({
  title,
  description,
  actions,
  children,
  className,
  id,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  id?: string;
}) {
  const hid = useId();
  return (
    <section
      aria-labelledby={hid}
      className={cn("rounded-lg border border-border bg-surface", className)}
      id={id}
    >
      <header className="flex flex-wrap items-start justify-between gap-2 px-5 pt-5 pb-3">
        <div className="min-w-0">
          <h2 id={hid} className="text-lg font-semibold tracking-tight">
            {title}
          </h2>
          {description && (
            <p className="mt-1 max-w-3xl text-sm text-fg-muted">
              {description}
            </p>
          )}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </header>
      <div className="px-5 pb-5">{children}</div>
    </section>
  );
}

/** ISO timestamp from the API, shown as recorded (UTC). */
export function Timestamp({ iso }: { iso: string | null | undefined }) {
  if (!iso) return <span className="text-fg-subtle">no timestamp</span>;
  const d = new Date(iso);
  const text = Number.isNaN(d.getTime())
    ? iso
    : d.toISOString().slice(0, 19).replace("T", " ") + " UTC";
  return (
    <time dateTime={iso} className="tabular text-xs text-fg-muted">
      {text}
    </time>
  );
}

/** Small table wrapper: horizontal scroll on narrow screens, consistent cell styles. */
export function DataTable({
  children,
  label,
  className,
}: {
  children: ReactNode;
  label: string;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "overflow-x-auto rounded-md border border-border",
        className,
      )}
    >
      <table
        className="w-full border-collapse text-left text-xs [&_td]:border-t [&_td]:border-border [&_td]:px-2.5 [&_td]:py-1.5 [&_td]:align-top [&_th]:bg-surface-2 [&_th]:px-2.5 [&_th]:py-1.5 [&_th]:font-medium [&_th]:text-fg-muted"
        aria-label={label}
      >
        {children}
      </table>
    </div>
  );
}
