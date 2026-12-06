/**
 * Shared helpers for the integration tests: a fetch stub that records every request and answers from a route
 * table, and a way to put the page in live or replay mode before (re)importing the API modules.
 * The values in these tests are fakes, not demo figures.
 */
import { vi } from "vitest";

export interface Call {
  url: string;
  method: string;
  headers: Record<string, string>;
  body: unknown;
  credentials?: RequestCredentials;
}

export type Route = (call: Call) => Response | undefined;

export function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });
}

export function html(text = "<!doctype html><div id=root></div>"): Response {
  return new Response(text, { status: 200, headers: { "content-type": "text/html" } });
}

export function notFound(): Response {
  return new Response("not found", { status: 404, headers: { "content-type": "text/plain" } });
}

function headersOf(init?: RequestInit): Record<string, string> {
  const out: Record<string, string> = {};
  const h = init?.headers;
  if (!h) return out;
  if (h instanceof Headers) h.forEach((v, k) => (out[k.toLowerCase()] = v));
  else if (Array.isArray(h)) for (const [k, v] of h) out[k.toLowerCase()] = v;
  else for (const [k, v] of Object.entries(h)) out[k.toLowerCase()] = String(v);
  return out;
}

/** Stub global fetch. `routes` maps an exact URL (or "METHOD URL") to a response factory. Unknown URL -> 404. */
export function stubFetch(routes: Record<string, (call: Call) => Response>): Call[] {
  const calls: Call[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const method = (init?.method ?? "GET").toUpperCase();
    let body: unknown = undefined;
    if (typeof init?.body === "string") {
      try {
        body = JSON.parse(init.body);
      } catch {
        body = init.body;
      }
    }
    const call: Call = { url, method, headers: headersOf(init), body, credentials: init?.credentials };
    calls.push(call);
    const r = routes[`${method} ${url}`] ?? routes[url];
    return r ? r(call) : notFound();
  });
  vi.stubGlobal("fetch", fn);
  return calls;
}

/** Put the page at `search` (e.g. "?replay=1") with clean storage, then import fresh API modules. */
export async function freshClient(search: "" | "?replay=1" | "?replay=0" = "", opts: { keepStorage?: boolean } = {}) {
  if (!opts.keepStorage) {
    window.sessionStorage.clear();
    window.localStorage.clear();
  }
  window.history.replaceState({}, "", `/${search}`);
  vi.resetModules();
  const client = await import("@/api/client");
  const config = await import("@/api/config");
  return { ...client, ...config };
}

/** Every string currently in web storage and document.cookie (to prove a secret is not persisted). */
export function persistedText(): string {
  const parts: string[] = [document.cookie];
  for (const s of [window.localStorage, window.sessionStorage]) {
    for (let i = 0; i < s.length; i++) {
      const k = s.key(i)!;
      parts.push(k, s.getItem(k) ?? "");
    }
  }
  return parts.join("\n");
}
