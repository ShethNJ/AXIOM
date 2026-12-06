/** Status tone -> text / soft background classes (see components/Status.tsx for the vocabulary). */
export type StatusTone = "warning" | "success" | "danger" | "neutral";

export const toneText: Record<StatusTone, string> = {
  warning: "text-warning",
  success: "text-success",
  danger: "text-danger",
  neutral: "text-fg-muted",
};

export const toneSoft: Record<StatusTone, string> = {
  warning: "bg-warning-soft",
  success: "bg-success-soft",
  danger: "bg-danger-soft",
  neutral: "bg-surface-2",
};

