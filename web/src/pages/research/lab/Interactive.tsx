import { Component, Suspense, lazy, type ComponentType, type ErrorInfo, type LazyExoticComponent, type ReactNode } from "react";
import { EmptyState, LoadingState } from "@/components/states";
import { INTERACTIVE } from "./interactiveSpec";

/**
 * The interactive models I1–I3 live in ./interactive/ (owned by wRL-INT, merged by H1). They are discovered with
 * import.meta.glob, so this page builds and runs whether or not that directory exists yet; each one is lazy-loaded
 * behind an error boundary, so a failing model never takes the Research Lab down with it. A module may export the
 * component as default or under its own name (I1Frontier, I2DecisionMap, I3Timeline).
 */
type Mod = Record<string, unknown>;
const MODULES = import.meta.glob<Mod>(["./interactive/*.tsx", "!./interactive/*.test.tsx"]);


function resolve(name: string): LazyExoticComponent<ComponentType> | null {
  const imp = MODULES[`./interactive/${name}.tsx`];
  if (!imp) return null;
  return lazy(async () => {
    const m = await imp();
    const C = (m.default ?? m[name]) as ComponentType | undefined;
    if (typeof C !== "function" && (typeof C !== "object" || C === null)) throw new Error(`./interactive/${name}.tsx exports no component`);
    return { default: C };
  });
}

const LOADED = Object.fromEntries(INTERACTIVE.map((i) => [i.id, resolve(i.name)])) as Record<string, LazyExoticComponent<ComponentType> | null>;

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

/** One interactive model, or a plain statement that it is not part of this build. */
export function InteractiveSlot({ id }: { id: string }) {
  const spec = INTERACTIVE.find((i) => i.id === id)!;
  const C = LOADED[id];
  return (
    <article
      id={`fig-${id}`}
      className="flex scroll-mt-20 flex-col gap-3 rounded-lg border border-border bg-surface p-4"
      data-testid="interactive-slot"
      data-figure={id}
      data-available={C ? "true" : "false"}
    >
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-baseline gap-2">
          <span className="rounded-sm bg-surface-2 px-1.5 py-0.5 font-mono text-2xs text-fg-muted">{id}</span>
          <h3 className="text-sm font-semibold">{spec.title}</h3>
        </div>
        <p className="max-w-3xl text-xs text-fg-muted">{spec.what}</p>
      </header>
      {C ? (
        <LabErrorBoundary label={`${id} (${spec.name})`}>
          <Suspense fallback={<LoadingState label={`Loading ${id}`} />}>
            <C />
          </Suspense>
        </LabErrorBoundary>
      ) : (
        <EmptyState
          title={`${id} is not in this build`}
          reason="The interactive model has not been merged into this branch yet. Nothing is drawn in its place."
        />
      )}
    </article>
  );
}
