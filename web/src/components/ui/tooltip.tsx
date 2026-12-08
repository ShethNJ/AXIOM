import * as T from "@radix-ui/react-tooltip";
import { forwardRef, type ComponentPropsWithoutRef, type ElementRef } from "react";
import { cn } from "@/lib/utils";

export const TooltipProvider = T.Provider;
export const Tooltip = T.Root;
export const TooltipTrigger = T.Trigger;

export const TooltipContent = forwardRef<ElementRef<typeof T.Content>, ComponentPropsWithoutRef<typeof T.Content>>(
  ({ className, sideOffset = 6, ...props }, ref) => (
    <T.Portal>
      <T.Content
        ref={ref}
        sideOffset={sideOffset}
        className={cn(
          "z-50 max-w-sm rounded-md border border-border-strong bg-surface px-3 py-2 text-xs leading-relaxed text-fg shadow-md",
          className,
        )}
        {...props}
      />
    </T.Portal>
  ),
);
TooltipContent.displayName = "TooltipContent";
