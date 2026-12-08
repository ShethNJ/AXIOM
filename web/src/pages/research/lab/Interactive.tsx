import { Component, Suspense, lazy, type ErrorInfo, type ReactNode } from "react";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { INTERACTIVE } from "./interactiveSpec";
import { interactiveUrl, useInteractiveData } from "./interactive/loader";
import type { InteractiveName } from "./interactive/types";

/**
 * The interactive models I1–I3 (./interactive). Each reads its replay JSON from research/interactive/<name>.json,
 * written by `python -m bench.research_lab.interactive` from the real engines. A missing file says so plainly
 * (nothing is drawn in its place); each model is lazy-loaded behind an error boundary, so a failing model never
 * takes the Research Lab down with it.
 */
const I1Frontier = lazy(() => import("./interactive/I1Frontier").then((m) => ({ default: m.I1Frontier })));
const I2DecisionMap = lazy(() => import("./interactive/I2DecisionMap").then((m) => ({ default: m.I2DecisionMap })));
const I3Timeline = lazy(() => import("./interactive/I3Timeline").then((m) => ({ default: m.I3Timeline })));

const FILE: Record<string, InteractiveName> = { I1: "frontier", I2: "decision", I3: "timeline" };

export class LabErrorBoundary extends Component<{ children: ReactNode; label: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    if (import.meta.env.DEV) console.error(`${this.props.label} failed`, error, info.componentStack);
  }
  render() {
    if (this.state.error)
      return (
        <div role="alert" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-xs" data-testid="interactive-error">
          {this.props.label} could not be shown: {this.state.error.message}
        </div>
      );
    return this.props.children;
  }
}

function Model({ id }: { id: string }) {
  const name = FILE[id];
  const st = useInteractiveData(name);
  if (st.status === "loading") return <LoadingState label={`Loading ${interactiveUrl(name)}`} />;
  if (st.status === "missing")
    return (
      <EmptyState
        title={`${id} data is not in this build`}
        reason={`${interactiveUrl(name)} is missing: run python -m bench.research_lab.interactive. Nothing is drawn in its place.`}
      />
    );
  if (st.status === "error") return <ErrorState error={st.error} />;
  const d = st.data;
  return (
    <Suspense fallback={<LoadingState label={`Loading ${id}`} />}>
      {d.schema === "axiom.research.interactive.frontier/v1" ? (
        <I1Frontier data={d} />
      ) : d.schema === "axiom.research.interactive.decision/v1" ? (
        <I2DecisionMap data={d} />
      ) : (
        <I3Timeline data={d} />
      )}
    </Suspense>
  );
}

/** One interactive model with its title and what it shows. */
export function InteractiveSlot({ id }: { id: string }) {
  const spec = INTERACTIVE.find((i) => i.id === id)!;
  return (
    <article
      id={`fig-${id}`}
      className="flex scroll-mt-20 flex-col gap-3 rounded-lg border border-border bg-surface p-4"
      data-testid="interactive-slot"
      data-figure={id}
    >
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-baseline gap-2">
          <span className="rounded-sm bg-surface-2 px-1.5 py-0.5 font-mono text-2xs text-fg-muted">{id}</span>
          <h3 className="text-sm font-semibold">{spec.title}</h3>
        </div>
        <p className="max-w-3xl text-xs text-fg-muted">{spec.what}</p>
      </header>
      <LabErrorBoundary label={`${id} (${spec.name})`}>
        <Model id={id} />
      </LabErrorBoundary>
    </article>
  );
}
