import { AlertTriangle, CheckCircle2, CircleDashed, XCircle, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { toneText, type StatusTone } from "@/lib/status";
import { cn } from "@/lib/utils";

export type { StatusTone };

/**
 * Status vocabulary (fixed, never themed). Colour always travels with an icon and a word:
 *   late / at risk  -> amber  (warning)
 *   certified / ok  -> green  (success)
 *   failed          -> red    (danger)   reserved for failures, never for "late"
 *   info            -> neutral
 */
const ICON: Record<StatusTone, LucideIcon> = {
  warning: AlertTriangle,
  success: CheckCircle2,
  danger: XCircle,
  neutral: CircleDashed,
};

export function StatusLabel({
  tone,
  children,
  icon,
  className,
}: {
  tone: StatusTone;
  children: ReactNode;
  icon?: LucideIcon;
  className?: string;
}) {
  const Icon = icon ?? ICON[tone];
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-xs font-semibold", toneText[tone], className)}>
      <Icon className="size-3.5 shrink-0" aria-hidden />
      {children}
    </span>
  );
}

