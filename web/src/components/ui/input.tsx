import { forwardRef, type InputHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(({ className, ...p }, ref) => (
  <input
    ref={ref}
    className={cn(
      "h-9 w-full rounded-md border border-border-strong bg-surface px-2.5 text-sm placeholder:text-fg-subtle focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50",
      className,
    )}
    {...p}
  />
));
Input.displayName = "Input";

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...p }, ref) => (
    <textarea
      ref={ref}
      className={cn(
        "min-h-20 w-full rounded-md border border-border-strong bg-surface px-2.5 py-2 text-sm placeholder:text-fg-subtle focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50",
        className,
      )}
      {...p}
    />
  ),
);
Textarea.displayName = "Textarea";
