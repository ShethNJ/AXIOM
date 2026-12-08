import { useEffect, useState } from "react";
import type { InteractiveDataMap, InteractiveName } from "./types";

/** Schema id each replay file must carry (written by bench/research_lab/interactive). */
export const SCHEMAS: Record<InteractiveName, string> = {
  frontier: "axiom.research.interactive.frontier/v1",
  decision: "axiom.research.interactive.decision/v1",
  timeline: "axiom.research.interactive.timeline/v1",
};

/** Static replay path of one view's JSON (served from web/public; works with no backend). */
export function interactiveUrl(name: InteractiveName, base: string = import.meta.env.BASE_URL ?? "/"): string {
  return `${base.endsWith("/") ? base : `${base}/`}research/interactive/${name}.json`;
}

export class InteractiveDataError extends Error {}

/** Throws InteractiveDataError unless `raw` is the named view's JSON with provenance. */
export function parseInteractive<K extends InteractiveName>(name: K, raw: unknown): InteractiveDataMap[K] {
  if (typeof raw !== "object" || raw === null) throw new InteractiveDataError(`${name}.json is not a JSON object`);
  const o = raw as Record<string, unknown>;
  if (o.schema !== SCHEMAS[name]) throw new InteractiveDataError(`${name}.json has schema ${String(o.schema)}, expected ${SCHEMAS[name]}`);
  const prov = o.provenance as Record<string, unknown> | undefined;
  if (!prov || typeof prov.git_commit !== "string" || !Array.isArray(prov.engine_functions))
    throw new InteractiveDataError(`${name}.json has no provenance (git commit, engine functions)`);
  return raw as InteractiveDataMap[K];
}

/** Fetch and validate one view's replay JSON. */
export async function loadInteractive<K extends InteractiveName>(name: K, init?: RequestInit, base?: string): Promise<InteractiveDataMap[K]> {
  const url = interactiveUrl(name, base);
  const res = await fetch(url, init);
  if (!res.ok) throw new InteractiveDataError(`GET ${url}: HTTP ${res.status} (run python -m bench.research_lab.interactive)`);
  return parseInteractive(name, await res.json());
}

export type InteractiveState<T> = { status: "loading" } | { status: "error"; error: Error } | { status: "ready"; data: T };

/** React hook: the named view's data (replay file), with loading and error states. */
export function useInteractiveData<K extends InteractiveName>(name: K, base?: string): InteractiveState<InteractiveDataMap[K]> {
  const key = `${base ?? ""}|${name}`;
  const [got, setGot] = useState<{ key: string; state: InteractiveState<InteractiveDataMap[K]> } | null>(null);
  useEffect(() => {
    const ctl = new AbortController();
    loadInteractive(name, { signal: ctl.signal }, base).then(
      (data) => setGot({ key, state: { status: "ready", data } }),
      (error: unknown) => {
        if (!ctl.signal.aborted) setGot({ key, state: { status: "error", error: error instanceof Error ? error : new Error(String(error)) } });
      },
    );
    return () => ctl.abort();
  }, [name, base, key]);
  return got && got.key === key ? got.state : { status: "loading" };
}
