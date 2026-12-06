import * as L from "@radix-ui/react-label";
import { cn } from "@/lib/utils";

export function Label({ className, ...p }: L.LabelProps) {
  return <L.Root className={cn("text-xs font-medium text-fg-muted", className)} {...p} />;
}
