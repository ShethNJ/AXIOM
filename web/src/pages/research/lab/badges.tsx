import { CheckCircle2, CircleDashed, Eye, FlaskConical, ShieldCheck, Tag, XCircle } from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { splitKind, type FigureValidation, type SplitKind } from "./schema";

const SPLIT_STYLE: Record<SplitKind, { cls: string; icon: typeof Eye; word: string; explain: string }> = {
  "held-out": {
    cls: "border-solid border-fg/70 bg-surface text-fg",
    icon: ShieldCheck,
    word: "held-out",
    explain: "Held-out: items sealed before development; rules and code were not tuned on them.",
  },
  diagnostic: {
    cls: "border-dashed border-warning bg-warning-soft text-warning",
    icon: Eye,
    word: "diagnostic",
    explain:
      "Diagnostic: these items were exposed (visible) during development. A comparison on them is never a clean held-out result.",
  },
  dev: {
    cls: "border-dotted border-border-strong bg-surface-2 text-fg-muted",
    icon: FlaskConical,
    word: "dev",
    explain: "Dev: the items rules and parameters were written on. Shown for reference only.",
  },
  other: {
    cls: "border-solid border-border-strong bg-surface-2 text-fg-muted",
    icon: Tag,
    word: "split",
    explain: "Split as recorded in the data file.",
  },
};

/**
 * Split label (brief §1.3): held-out / diagnostic (items exposed during development) / dev. Distinct by icon,
 * word and border style (solid / dashed / dotted), never by colour alone. The recorded label is kept verbatim.
 */
export function SplitBadge({ split, compact = false, className }: { split: string; compact?: boolean; className?: string }) {
  const k = splitKind(split);
  const s = SPLIT_STYLE[k];
  const Icon = s.icon;
  const verbatim = split.trim();
  const showVerbatim = k === "other" || (!compact && verbatim.toLowerCase().replace(/[\s_]+/g, "-") !== s.word);
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          tabIndex={0}
          data-testid="split-badge"
          data-split={k}
          className={cn(
            "inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-2xs font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-ring",
            s.cls,
            className,
          )}
        >
          <Icon className="size-3" aria-hidden />
          {k === "diagnostic" ? (compact ? "diagnostic" : "diagnostic · items exposed") : k === "other" ? verbatim : s.word}
          {showVerbatim && k !== "other" && <span className="font-normal opacity-80">({verbatim})</span>}
        </span>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs">{s.explain}</TooltipContent>
    </Tooltip>
  );
}

export function SplitBadges({ splits, compact, empty = "split not stated" }: { splits: string[]; compact?: boolean; empty?: string }) {
  if (!splits.length)
    return (
      <span className="inline-flex items-center rounded-md border border-dashed border-danger/50 px-1.5 py-0.5 text-2xs text-danger" data-testid="split-missing">
        {empty}
      </span>
    );
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      {splits.map((s) => (
        <SplitBadge key={s} split={s} compact={compact} />
      ))}
    </span>
  );
}

/** Independent validation status of a figure's data rows (validation.json): pass / fail / not yet validated. */
export function ValidationBadge({ v }: { v: FigureValidation }) {
  const counts =
    v.checked !== undefined ? ` · ${v.failed !== undefined ? `${v.checked - v.failed}/${v.checked}` : v.checked} rows` : "";
  const cfg =
    v.status === "pass"
      ? { cls: "border-success/40 bg-success-soft text-success", icon: CheckCircle2, word: "validated" }
      : v.status === "fail"
        ? { cls: "border-danger/40 bg-danger-soft text-danger", icon: XCircle, word: "validation failed" }
        : { cls: "border-dashed border-border-strong bg-surface text-fg-muted", icon: CircleDashed, word: "not yet validated" };
  const Icon = cfg.icon;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          tabIndex={0}
          data-testid="validation-badge"
          data-status={v.status}
          className={cn(
            "inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-2xs font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-ring",
            cfg.cls,
          )}
        >
          <Icon className="size-3" aria-hidden />
          {cfg.word}
          {v.status !== "none" && counts}
        </span>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs">
        {v.status === "none"
          ? "No independent recomputation of this figure's data rows has been recorded (research/validation.json)."
          : v.status === "pass"
            ? "Every data row of this figure was recomputed independently from the raw records and matched within the stated tolerance."
            : "At least one data row did not match the independent recomputation. Treat this figure as unconfirmed."}
        {v.detail && <span className="mt-1 block text-fg-muted">{v.detail}</span>}
      </TooltipContent>
    </Tooltip>
  );
}
