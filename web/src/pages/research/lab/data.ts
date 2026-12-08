/**
 * Loaders for the synced static research files (web/public/research). They are plain static files, served the same
 * way in live and replay mode. A missing file (404, or the single-page-app fallback HTML) is `null`: the page says
 * it is missing; it is never replaced by a number.
 */
import { useQuery } from "@tanstack/react-query";
import { parseDataCsv, type ParsedCsv } from "./csv";
import { parseManifest, researchUrl, type LabManifest } from "./schema";

export class StaticFileError extends Error {
  readonly path: string;
  constructor(path: string, message: string) {
    super(`${path}: ${message}`);
    this.name = "StaticFileError";
    this.path = path;
  }
}

async function fetchStatic(rel: string, signal?: AbortSignal): Promise<string | null> {
  const url = researchUrl(rel);
  const res = await fetch(url, { signal });
  if (res.status === 404) return null;
  if (!res.ok) throw new StaticFileError(url, `HTTP ${res.status}`);
  const ct = res.headers.get("content-type") ?? "";
  const text = await res.text();
  // The dev server and the backend answer unknown paths with index.html: that is "missing", not data.
  if (ct.includes("text/html") || /^\s*<!doctype html/i.test(text)) return null;
  return text;
}

async function fetchJson(rel: string, signal?: AbortSignal): Promise<unknown | null> {
  const text = await fetchStatic(rel, signal);
  if (text === null) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    throw new StaticFileError(researchUrl(rel), "not valid JSON");
  }
}

const opts = { staleTime: Infinity, retry: false } as const;

/** research/manifest.json (null: not synced yet). */
export function useLabManifest() {
  return useQuery<LabManifest | null>({
    queryKey: ["research-lab", "manifest"],
    queryFn: async ({ signal }) => {
      const raw = await fetchJson("manifest.json", signal);
      return raw === null ? null : parseManifest(raw);
    },
    ...opts,
  });
}

/** research/validation.json as written by the validator (null: not validated yet). */
export function useLabValidation() {
  return useQuery<unknown | null>({
    queryKey: ["research-lab", "validation"],
    queryFn: ({ signal }) => fetchJson("validation.json", signal),
    ...opts,
  });
}

/** One figure's data CSV (null: the file is missing). */
export function useFigureCsv(rel: string | undefined) {
  return useQuery<ParsedCsv | null>({
    queryKey: ["research-lab", "csv", rel],
    enabled: !!rel,
    queryFn: async ({ signal }) => {
      const text = await fetchStatic(rel!, signal);
      return text === null ? null : parseDataCsv(text);
    },
    ...opts,
  });
}
