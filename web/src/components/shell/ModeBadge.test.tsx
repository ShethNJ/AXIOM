import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ModeBadge } from "./ModeBadge";

function renderBadge() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <ModeBadge />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

// Shape of a recorded meta.json (values are test inputs, not demo figures).
const META = {
  mode: "replay",
  commit: "abcdef0123456789",
  schema_version: 2,
  project_id: "test-project",
  project_name: "Test project",
  today: 0,
  day0_date: "2026-01-01",
  recorded_at: "2026-01-02T03:04:05+00:00",
};

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  window.history.pushState({}, "", "/");
});

describe("<ModeBadge>", () => {
  it("shows REPLAY with the recording date and commit when ?replay=1", async () => {
    window.history.pushState({}, "", "/?replay=1");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("replay/manifest.json")) return new Response("", { status: 404 });
      if (url.endsWith("replay/meta.json")) return jsonResponse(META);
      throw new Error(`unexpected fetch ${url}`);
    });
    renderBadge();
    const badge = await screen.findByTestId("mode-badge");
    expect(badge).toHaveAttribute("data-mode", "replay");
    expect(badge.textContent).toMatch(/^REPLAY · recorded 2026-01-02 03:04 UTC at abcdef0$/);
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/api/"))).toBe(false); // replay never calls the backend
  });

  it("shows REPLAY even if a fixture claims live, when the client is in replay mode", async () => {
    window.history.pushState({}, "", "/?replay=1");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) =>
      String(input).endsWith("meta.json") ? jsonResponse({ ...META, mode: "live" }) : new Response("", { status: 404 }),
    );
    renderBadge();
    expect((await screen.findByTestId("mode-badge")).textContent).toMatch(/^REPLAY/);
  });

  it("shows LIVE with the backend commit in live mode", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) =>
      String(input) === "/api/meta" ? jsonResponse({ ...META, mode: "live", recorded_at: null }) : new Response("", { status: 404 }),
    );
    renderBadge();
    const badge = await screen.findByTestId("mode-badge");
    expect(badge).toHaveAttribute("data-mode", "live");
    expect(badge.textContent).toBe("LIVE · backend abcdef0");
  });

  it("says the backend is unreachable instead of pretending", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    renderBadge();
    expect((await screen.findByTestId("mode-badge")).textContent).toMatch(/OFFLINE/);
  });
});
