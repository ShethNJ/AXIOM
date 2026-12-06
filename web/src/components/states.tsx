import { AlertTriangle, CircleSlash, Loader2, RefreshCw } from "lucide-react";
import type { ReactNode } from "react";
import { ApiError, ReplayMissError } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export function LoadingState({ label = "Loading", rows = 3, className }: { label?: string; rows?: number; className?: string }) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className={cn("flex flex-col gap-2 py-2", className)}>
      <div className="flex items-center gap-2 text-xs text-fg-muted">
        <Loader2 className="size-3.5 animate-spin motion-reduce:animate-none" aria-hidden />
        {label}
      </div>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-4" style={{ width: `${92 - i * 14}%` }} />
      ))}
    </div>
  );
}

/** Missing data: say what is missing and why. Never a default number. */
export function EmptyState({ title, reason, children, className }: { title: string; reason: ReactNode; children?: ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-col items-start gap-1.5 rounded-md border border-dashed border-border-strong px-4 py-4", className)} data-testid="empty-state">
      <div className="flex items-center gap-2 text-sm font-medium">
        <CircleSlash className="size-4 text-fg-subtle" aria-hidden />
        {title}
      </div>
      <div className="text-xs text-fg-muted">{reason}</div>
      {children}
    </div>
  );
}

function explain(error: unknown): { title: string; body: string } {
  if (error instanceof ReplayMissError) {
    return {
      title: "Not in the replay recording",
      body: `${error.path} was not recorded. Replay mode only shows responses recorded by python -m cpath.api record.`,
    };
  }
  if (error instanceof ApiError) {
    if (error.status === 404)
      return { title: "Endpoint not available", body: `${error.path} returned 404: this backend does not serve it (yet).` };
    return { title: `Request failed (HTTP ${error.status})`, body: error.message };
  }
  if (error instanceof TypeError) return { title: "Backend unreachable", body: "Start it with python -m cpath.cli serve, or open the app with ?replay=1." };
  return { title: "Something failed", body: error instanceof Error ? error.message : String(error) };
}

/** Failures stay visible (UI_BRIEF rule 4). */
export function ErrorState({ error, onRetry, className }: { error: unknown; onRetry?: () => void; className?: string }) {
  const e = explain(error);
  if (error instanceof ReplayMissError) {
    // Not a failure of the system: the recording simply does not contain this response.
    return <EmptyState title={e.title} reason={e.body} className={className} />;
  }
  return (
    <div role="alert" className={cn("flex flex-col items-start gap-1.5 rounded-md border border-danger/40 bg-danger-soft px-4 py-3", className)}>
      <div className="flex items-center gap-2 text-sm font-medium text-danger">
        <AlertTriangle className="size-4" aria-hidden />
        {e.title}
      </div>
      <div className="text-xs text-fg break-words">{e.body}</div>
      {onRetry && (
        <Button size="sm" variant="outline" onClick={onRetry} className="mt-1">
          <RefreshCw /> Retry
        </Button>
      )}
    </div>
  );
}

/** Convenience: render loading / error / children for one query. */
export function QueryBoundary<T>({
  query,
  label,
  children,
}: {
  query: { data: T | undefined; isLoading: boolean; isError: boolean; error: unknown; refetch: () => unknown };
  label?: string;
  children: (data: T) => ReactNode;
}) {
  if (query.isLoading) return <LoadingState label={label} />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  if (query.data === undefined) return <EmptyState title="No data" reason="The API returned an empty response." />;
  return <>{children(query.data)}</>;
}
