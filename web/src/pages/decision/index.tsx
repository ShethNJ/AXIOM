import { PageHeader } from "@/components/PageHeader";
import { EmptyState } from "@/components/states";

/** Placeholder route. Owned by wUI-pages (OWNERSHIP.md "UI wave"): replace this component. */
export default function DecisionPage() {
  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-5">
      <PageHeader title="Decision Intelligence" description="Why, ask, reserve, spend, verify, act: each with the reasoning behind it." />
      <EmptyState title="Not built yet" reason="This page is being built by the pages worker (wUI-pages)." />
    </div>
  );
}
