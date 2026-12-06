/**
 * Global LIVE / REPLAY badge (UI_BRIEF rule 2): "LIVE · backend <commit>" or "REPLAY · recorded <date> at
 * <commit>", present on every route, never LIVE for a recorded fixture or an unreachable backend.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { json, notFound, stubFetch } from "./helpers";

const META = {
  mode: "live",
  commit: "1a2b3c4d5e6f",
  schema_version: 2,
  project_id: "proj-test",
  project_name: "Test project",
  today: 0,
  day0_date: "2026-01-01",
  recorded_at: null,
};

afterEach(() => {
  window.sessionStorage.clear();
  window.history.replaceState({}, "", "/");
});

async function renderBadge(search: "" | "?replay=1" = "") {
  window.sessionStorage.clear();
  window.history.replaceState({}, "", `/${search}`);
  vi.resetModules();
  const { ModeBadge } = await import("@/components/shell/ModeBadge");
  const { TooltipProvider } = await import("@/components/ui/tooltip");
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <ModeBadge />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return screen.findByTestId("mode-badge");
}

describe("<ModeBadge>", () => {
  it("live: LIVE · backend <7-char commit>", async () => {
    stubFetch({ "/api/meta": () => json(META) });
    const b = await renderBadge();
    expect(b).toHaveTextContent("LIVE · backend 1a2b3c4");
    expect(b).toHaveAttribute("data-mode", "live");
    expect(b).not.toHaveTextContent(/REPLAY/);
  });

  it("?replay=1: REPLAY · recorded <date> at <commit>, from the recorded meta", async () => {
    const calls = stubFetch({
      "/replay/meta.json": () => json({ ...META, mode: "replay", recorded_at: "2026-12-06T17:30:00Z" }),
    });
    const b = await renderBadge("?replay=1");
    expect(b).toHaveTextContent("REPLAY · recorded 2026-12-06 17:30 UTC at 1a2b3c4");
    expect(b).toHaveAttribute("data-mode", "replay");
    expect(calls.some((c) => c.url.startsWith("/api"))).toBe(false);
  });

  it("a meta document saying mode=replay is shown as REPLAY even without the URL flag", async () => {
    stubFetch({ "/api/meta": () => json({ ...META, mode: "replay", recorded_at: "2026-12-06T17:30:00Z" }) });
    const b = await renderBadge();
    expect(b).toHaveTextContent(/^REPLAY/);
    expect(b).not.toHaveTextContent(/LIVE/);
  });

  it("backend unreachable: an OFFLINE badge, never LIVE", async () => {
    stubFetch({ "/api/meta": () => json({ detail: "boom" }, 500) });
    const b = await renderBadge();
    expect(b).toHaveTextContent(/OFFLINE/);
    expect(b).not.toHaveTextContent(/LIVE/);
  });

  it("replay with no recording: says so, never LIVE", async () => {
    stubFetch({ "/replay/meta.json": () => notFound() });
    const b = await renderBadge("?replay=1");
    expect(b).toHaveTextContent(/REPLAY/);
    expect(b).toHaveTextContent(/no recording/i);
  });

  it("missing recorded_at / commit are labelled unknown, not invented", async () => {
    stubFetch({ "/replay/meta.json": () => json({ ...META, mode: "replay", commit: "", recorded_at: null }) });
    const b = await renderBadge("?replay=1");
    expect(b).toHaveTextContent("REPLAY · recorded unknown date at unknown commit");
  });
});

describe("the badge is global: every route of the shell shows it", () => {
  const PATHS = ["/", "/workspace", "/decision", "/judge", "/evidence", "/research", "/activity", "/no-such-page"];

  it.each(PATHS)("%s", async (path) => {
    stubFetch({ "/api/meta": () => json(META) });
    window.sessionStorage.clear();
    window.history.replaceState({}, "", "/");
    vi.resetModules();
    const { createMemoryRouter, RouterProvider } = await import("react-router-dom");
    const { routes } = await import("@/router");
    const { TooltipProvider } = await import("@/components/ui/tooltip");
    const { ThemeProvider } = await import("@/lib/theme");
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const router = createMemoryRouter(routes, { initialEntries: [path] });
    render(
      <ThemeProvider>
        <QueryClientProvider client={qc}>
          <TooltipProvider>
            <RouterProvider router={router} />
          </TooltipProvider>
        </QueryClientProvider>
      </ThemeProvider>,
    );
    const header = await screen.findByRole("banner");
    const b = await within(header).findByTestId("mode-badge");
    expect(b).toHaveTextContent("LIVE · backend 1a2b3c4");
  });
});
