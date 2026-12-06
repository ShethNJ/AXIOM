import * as S from "@radix-ui/react-slider";
import { forwardRef, type ComponentPropsWithoutRef, type ElementRef } from "react";
import { cn } from "@/lib/utils";

export const Slider = forwardRef<ElementRef<typeof S.Root>, ComponentPropsWithoutRef<typeof S.Root>>(
  ({ className, ...props }, ref) => (
    <S.Root
      ref={ref}
      className={cn("relative flex h-5 w-full touch-none select-none items-center", className)}
      {...props}
    >
      <S.Track className="relative h-1.5 w-full grow overflow-hidden rounded-full bg-surface-2 border border-border">
        <S.Range className="absolute h-full bg-accent-fill" />
      </S.Track>
      <S.Thumb
        aria-label={props["aria-label"]}
        className="block size-4 rounded-full border-2 border-accent-fill bg-surface shadow focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
      />
    </S.Root>
  ),
);
Slider.displayName = "Slider";
