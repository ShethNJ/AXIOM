/**
 * Test helpers for the wUI-pages pages (imported only by *.test.tsx). The API is mocked at the fetch boundary
 * with responses captured from the real backend (cpath.api.create_app via FastAPI's TestClient; see the
 * __fixtures__ folders), so the real client, hooks and error handling run unchanged.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { configure, render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";

// These page tests render whole pages (lazy charts, many queries). On a loaded machine (e.g. pytest running in
// parallel) the 1 s findBy and 5 s test defaults time out spuriously; the waits still end as soon as the UI is there.
configure({ asyncUtilTimeout: 5000 });
vi.setConfig({ testTimeout: 30000 });

export interface Reply {
  status?: number;
  body: unknown;
}
export type Handler =
  Reply | ((init: RequestInit | undefined, url: string) => Reply);

export interface FetchCall {
  method: string;
  url: string;
  body: unknown;
  headers: Record<string, string>;
}

/** Route "METHOD /api/path" (or "/api/path" for GET) to a reply. Unrouted requests answer 404 like FastAPI. */
export function mockFetch(routes: Record<string, Handler>) {
  const calls: FetchCall[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url =
      typeof input === "string"
        ? input
        : input instanceof URL
          ? input.pathname
          : input.url;
    const path = url.split("?")[0];
    const method = (init?.method ?? "GET").toUpperCase();
    let body: unknown = undefined;
    if (typeof init?.body === "string") {
      try {
        body = JSON.parse(init.body);
      } catch {
        body = init.body;
      }
    }
    calls.push({
      method,
      url,
      body,
      headers: (init?.headers as Record<string, string>) ?? {},
    });
    const h =
      routes[`${method} ${path}`] ??
      (method === "GET" ? routes[path] : undefined);
    const reply: Reply =
      h === undefined
        ? { status: 404, body: { detail: "Not Found" } }
        : typeof h === "function"
          ? h(init, url)
          : h;
    return new Response(JSON.stringify(reply.body), {
      status: reply.status ?? 200,
      headers: { "content-type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fn);
  return { fn, calls };
}

export function renderPage(
  ui: ReactElement,
  { route = "/" }: { route?: string } = {},
) {
  const qc = new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: Infinity },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

/**
 * Replay mode against the recorded fixtures in web/public/replay (written by `python -m cpath.api record`):
 * the real client resolves /replay/<file> through the manifest; this serves those files from disk.
 */
export async function mockReplayFetch() {
  const files = import.meta.glob("/public/replay/**/*.json", {
    query: "?raw",
    import: "default",
    eager: true,
  }) as Record<string, string>;
  const calls: string[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL) => {
    const url =
      typeof input === "string"
        ? input
        : input instanceof URL
          ? input.pathname
          : input.url;
    calls.push(url);
    const rel = url.split("?")[0].replace(/^.*?\/replay\//, "");
    const text = url.includes("/replay/")
      ? files[`/public/replay/${rel}`]
      : undefined;
    if (text === undefined) return new Response("not found", { status: 404 });
    return new Response(text, {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fn);
  window.sessionStorage.setItem("cp-replay", "1");
  return { fn, calls };
}
