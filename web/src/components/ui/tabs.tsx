import * as T from "@radix-ui/react-tabs";
import { forwardRef, type ComponentPropsWithoutRef, type ElementRef } from "react";
import { cn } from "@/lib/utils";

export const Tabs = T.Root;
export const TabsList = forwardRef<ElementRef<typeof T.List>, ComponentPropsWithoutRef<typeof T.List>>(
  ({ className, ...p }, ref) => (
    <T.List ref={ref} className={cn("inline-flex flex-wrap items-center gap-1 border-b border-border", className)} {...p} />
  ),
);
TabsList.displayName = "TabsList";
export const TabsTrigger = forwardRef<ElementRef<typeof T.Trigger>, ComponentPropsWithoutRef<typeof T.Trigger>>(
  ({ className, ...p }, ref) => (
    <T.Trigger
      ref={ref}
      className={cn(
        "-mb-px border-b-2 border-transparent px-3 py-2 text-sm font-medium text-fg-muted hover:text-fg data-[state=active]:border-accent-fill data-[state=active]:text-fg focus-visible:outline-2 focus-visible:outline-ring",
        className,
      )}
      {...p}
    />
  ),
);
TabsTrigger.displayName = "TabsTrigger";
export const TabsContent = forwardRef<ElementRef<typeof T.Content>, ComponentPropsWithoutRef<typeof T.Content>>(
  ({ className, ...p }, ref) => <T.Content ref={ref} className={cn("pt-4 focus-visible:outline-none", className)} {...p} />,
);
TabsContent.displayName = "TabsContent";
