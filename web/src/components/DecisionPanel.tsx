import type { ReactNode } from "react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";

/** One decision panel (WHY / ASK / RESERVE / SPEND / VERIFY / ACT): a verdict line, the evidence, the reasoning. */
export function DecisionPanel({
  id,
  tag,
  title,
  verdict,
  description,
  children,
  className,
}: {
  id: string;
  tag: string;
  title: ReactNode;
  verdict?: ReactNode;
  description?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <Card id={id} className={cn("scroll-mt-20", className)} aria-labelledby={`${id}-title`}>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="rounded bg-fg px-1.5 py-0.5 text-2xs font-bold tracking-widest text-bg">{tag}</span>
          <CardTitle id={`${id}-title`} className="text-base">
            {title}
          </CardTitle>
        </div>
        {verdict && <div className="mt-1 text-sm">{verdict}</div>}
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent className="flex flex-col gap-4">{children}</CardContent>
    </Card>
  );
}
