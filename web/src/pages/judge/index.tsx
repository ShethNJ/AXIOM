import { PageHeader } from "@/components/PageHeader";
import { EmptyState } from "@/components/states";

/** Placeholder route. Owned by wUI-pages (OWNERSHIP.md "UI wave"): replace this component. */
export default function JudgePage() {
  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-5">
      <PageHeader title="Judge Mode" description="Change the deadline, target, levers, prices, delay cost or evidence and watch the decision recompute." />
      <EmptyState title="Not built yet" reason="This page is being built by the pages worker (wUI-pages)." />
    </div>
  );
}
