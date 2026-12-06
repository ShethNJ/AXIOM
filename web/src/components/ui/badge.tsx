import { cva, type VariantProps } from "class-variance-authority";
import type { HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

// eslint-disable-next-line react-refresh/only-export-components
export const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-2xs font-medium uppercase tracking-wide whitespace-nowrap",
  {
    variants: {
      variant: {
        neutral: "border-border-strong bg-surface-2 text-fg-muted",
        accent: "border-accent/40 bg-accent-soft text-accent",
        danger: "border-danger/40 bg-danger-soft text-danger",
        success: "border-success/40 bg-success-soft text-success",
        outline: "border-border-strong text-fg",
      },
    },
    defaultVariants: { variant: "neutral" },
  },
);

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement>, VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...p }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...p} />;
}
