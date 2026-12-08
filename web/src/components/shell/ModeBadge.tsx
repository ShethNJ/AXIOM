import { isReplay } from "@/api/config";
import { useMeta } from "@/api/hooks";
import { Badge } from "@/components/ui/badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

function shortCommit(c: string | undefined): string {
  return c ? c.slice(0, 7) : "unknown commit";
}

function recordedDate(iso: string | null | undefined): string {
  if (!iso) return "unknown date";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

/**
 * Global LIVE / REPLAY badge (UI_BRIEF rule 2). Replay is decided by the client flag (?replay=1 / VITE_REPLAY=1)
 * OR the meta document saying mode=replay, so a recorded fixture can never be shown as live.
 */
export function ModeBadge() {
  const { data, isLoading, isError, error } = useMeta();
  const replay = isReplay() || data?.mode === "replay";

  if (isLoading) {
    return (
      <Badge variant="neutral" aria-live="polite" className="shrink-0">
        {replay ? "REPLAY" : "Connecting"}
      </Badge>
    );
  }
  if (isError || !data) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <Badge variant="danger" tabIndex={0} data-testid="mode-badge" className="max-w-24 truncate sm:max-w-none">
            {replay ? "REPLAY · no recording found" : "OFFLINE · backend unreachable"}
          </Badge>
        </TooltipTrigger>
        <TooltipContent>
          {replay
            ? "No replay fixtures were found in web/public/replay. Record them with python -m cpath.api record --out web/public/replay."
            : `GET /api/meta failed: ${error instanceof Error ? error.message : "unknown error"}. Start the backend with python -m cpath.cli serve, or open ?replay=1.`}
        </TooltipContent>
      </Tooltip>
    );
  }
  const text = replay
    ? `REPLAY · recorded ${recordedDate(data.recorded_at)} at ${shortCommit(data.commit)}`
    : `LIVE · backend ${shortCommit(data.commit)}`;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant={replay ? "accent" : "success"} tabIndex={0} data-testid="mode-badge" data-mode={replay ? "replay" : "live"} className="max-w-24 shrink-0 normal-case tracking-normal md:max-w-none">
          <span aria-hidden className={replay ? "size-1.5 shrink-0 rounded-full bg-accent" : "size-1.5 shrink-0 rounded-full bg-success"} />
          <span className="truncate">{text}</span>
        </Badge>
      </TooltipTrigger>
      <TooltipContent>
        {replay
          ? "Every figure on screen was recorded from the real API by python -m cpath.api record. Nothing is live; approvals are disabled."
          : "Every figure on screen comes from the local CriticalPath backend at this commit."}
        <span className="mt-1 block text-fg-muted">schema v{data.schema_version} · day 0 = {data.day0_date}</span>
      </TooltipContent>
    </Tooltip>
  );
}
