import { useEffect, useState } from "react";
import { researchUrl } from "../schema";
import type { InteractiveDataMap, InteractiveName } from "./types";

/** Schema id each replay file must carry (written by bench/research_lab/interactive). */
export const SCHEMAS: Record<InteractiveName, string> = {
  frontier: "axiom.research.interactive.frontier/v1",
  decision: "axiom.research.interactive.decision/v1",
  timeline: "axiom.research.interactive.timeline/v1",
};

/** Static path of one view's JSON (web/public/research/interactive; served the same in live and replay mode). */
export function interactiveUrl(name: InteractiveName, base?: string): string {
  if (base === undefined) return researchUrl(`interactive/${name}.json`);
  return `${base.endsWith("/") ? base : `${base}/`}research/interactive/${name}.json`;
}

export class InteractiveDataError extends Error {}
/** The replay file is not in this build (404, or the single-page-app fallback HTML). */
export class InteractiveMissingError extends InteractiveDataError {}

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
  const hint = "(run python -m bench.research_lab.interactive)";
  if (res.status === 404) throw new InteractiveMissingError(`${url} is not in this build ${hint}`);
  if (!res.ok) throw new InteractiveDataError(`GET ${url}: HTTP ${res.status} ${hint}`);
  const text = await res.text();
  if ((res.headers.get("content-type") ?? "").includes("text/html") || /^\s*<!doctype html/i.test(text))
    throw new InteractiveMissingError(`${url} is not in this build ${hint}`);
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new InteractiveDataError(`${url} is not valid JSON`);
  }
  return parseInteractive(name, raw);
}

export type InteractiveState<T> =
  | { status: "loading" }
  | { status: "missing"; error: Error }
  | { status: "error"; error: Error }
  | { status: "ready"; data: T };

/** React hook: the named view's data (replay file), with loading and error states. */
export function useInteractiveData<K extends InteractiveName>(name: K, base?: string): InteractiveState<InteractiveDataMap[K]> {
  const key = `${base ?? ""}|${name}`;
  const [got, setGot] = useState<{ key: string; state: InteractiveState<InteractiveDataMap[K]> } | null>(null);
  useEffect(() => {
    const ctl = new AbortController();
    loadInteractive(name, { signal: ctl.signal }, base).then(
      (data) => setGot({ key, state: { status: "ready", data } }),
      (error: unknown) => {
        if (ctl.signal.aborted) return;
        const e = error instanceof Error ? error : new Error(String(error));
        setGot({ key, state: { status: e instanceof InteractiveMissingError ? "missing" : "error", error: e } });
      },
    );
    return () => ctl.abort();
  }, [name, base, key]);
  return got && got.key === key ? got.state : { status: "loading" };
}
