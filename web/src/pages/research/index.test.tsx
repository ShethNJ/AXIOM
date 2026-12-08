import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ResearchPage from "./index";
import { mockFetch, renderPage, type Handler } from "../workspace/test-utils";
import benchmarks from "./__fixtures__/benchmarks.json";
import limitations from "./__fixtures__/limitations.json";
import meta from "./__fixtures__/meta.json";
import { cliRows, findScores, plannedWithoutRows, reportRows } from "./parse";

afterEach(() => vi.unstubAllGlobals());

function routes(extra: Record<string, Handler> = {}): Record<string, Handler> {
  return { "/api/meta": { body: meta }, "/api/benchmarks": { body: benchmarks }, "/api/limitations": { body: limitations }, ...extra };
}
const open = () => renderPage(<ResearchPage />, { route: "/research" });

describe("Research Lab", () => {
  it("public benchmark files: every recorded {accuracy, wilson95} with its record path and file", async () => {
    mockFetch(routes());
    open();
    const files = await screen.findAllByTestId("public-file");
    expect(files).toHaveLength(benchmarks.public.length);
    const f0 = benchmarks.public[0];
    expect(within(files[0]).getByText(f0.file)).toBeInTheDocument();
    expect(within(files[0]).getAllByTestId("score-row")).toHaveLength(findScores(f0.content).length);
    expect(within(files[0]).getByText(String((f0.content as { benchmark: string }).benchmark))).toBeInTheDocument();
    expect(screen.getByTestId("records-note")).toHaveTextContent(benchmarks.note);
  });

  it("model rows: official pct and the post-hoc column labelled with the record's own key and rule", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("tab", { name: "Model rows" }));
    const { rows } = cliRows(benchmarks.cli_runs.summaries);
    expect(await screen.findAllByTestId("cli-row")).toHaveLength(rows.length);
    expect(screen.getAllByText("format_normalised_posthoc").length).toBeGreaterThan(0);
    const withPh = rows.find((r) => r.posthoc)!;
    const row = screen.getAllByTestId("cli-row").find((tr) => within(tr).queryByText(withPh.key))!;
    expect(row).toHaveTextContent(withPh.model!);
    expect(row).toHaveTextContent(`${withPh.pct}%`);
    expect(within(row).getByTestId("posthoc-cell")).toHaveTextContent(`post hoc${withPh.posthoc!.pct}%`);
    expect(within(row).getByTestId("posthoc-cell")).toHaveTextContent(withPh.posthoc!.rule!);
    const without = rows.find((r) => !r.posthoc && rows.some((o) => o.suite === r.suite && o.posthoc))!;
    const row2 = screen.getAllByTestId("cli-row").find((tr) => within(tr).queryByText(without.key))!;
    expect(within(row2).getByTestId("posthoc-cell")).toHaveTextContent("no post-hoc column for this row");
  });

  it("tracks planned in PLAN.md without a recorded row get an explicit empty state", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("tab", { name: "Model rows" }));
    const expected = plannedWithoutRows(benchmarks.cli_runs.plan.text, cliRows(benchmarks.cli_runs.summaries).rows);
    expect(expected.length).toBeGreaterThan(0);
    const items = await screen.findAllByTestId("planned-pending");
    expect(items).toHaveLength(expected.length);
    expect(items[0]).toHaveTextContent(expected[0].tag);
  });

  it("unknown fields in a record are shown raw, never dropped", async () => {
    const b = structuredClone(benchmarks);
    const content = b.cli_runs.summaries[0].content as Record<string, Record<string, unknown>>;
    const key = Object.keys(content)[0];
    content[key].surprise_field = "kept verbatim";
    mockFetch(routes({ "/api/benchmarks": { body: b } }));
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("tab", { name: "Model rows" }));
    const extra = (await screen.findAllByTestId("unknown-fields")).find((e) => e.textContent?.includes("surprise_field"))!;
    expect(extra).toHaveTextContent("kept verbatim");
  });

  it("CIB tracks: pending rows keep their recorded status; an all-pending track says why", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    open();
    const coverage = within(await screen.findByRole("region", { name: "Capability coverage" }));
    const rows = reportRows(benchmarks.runs_report.summary.content);
    const pendingRow = rows.find((r) => r.status !== "scored")!;
    const statuses = (await coverage.findAllByTestId("row-status")).map((e) => e.textContent);
    expect(statuses).toContain(pendingRow.status);
    const allPending = [...new Set(rows.map((r) => `${r.suite} · ${r.split}`))].find((k) =>
      rows.filter((r) => `${r.suite} · ${r.split}` === k).every((r) => r.status !== "scored"),
    )!;
    await user.selectOptions(coverage.getByLabelText("Track"), allPending);
    expect(await coverage.findByText(`${allPending}: no scored row`)).toBeInTheDocument();
  });

  it("regret, ablations and cost records list the recorded rows, regret labelled modeled $", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    open();
    const rows = reportRows(benchmarks.runs_report.summary.content);
    expect((await screen.findAllByTestId("regret-row")).length).toBeGreaterThan(0);
    expect(screen.getByRole("columnheader", { name: "regret mean (modeled $)" })).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Ablations" }));
    expect(await screen.findAllByTestId("ablation-row")).toHaveLength(rows.filter((r) => r.model_id.startsWith("ablation-")).length);
    expect((await screen.findAllByTestId("cost-row")).length).toBe(
      rows.filter((r) => r.cost_usd_total !== undefined || r.latency_ms_mean !== undefined).length,
    );
  });

  it("PLAN.md amendments and LIMITATIONS.md are shown verbatim", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("tab", { name: "Plan & amendments" }));
    const am = await screen.findAllByTestId("amendment");
    expect(am.length).toBeGreaterThan(0);
    expect(am.some((a) => /Amendment/.test(a.textContent ?? ""))).toBe(true);
    expect(await screen.findByText(limitations.limitations.file)).toBeInTheDocument();
  });

  it("nothing recorded: every record view says so instead of showing numbers", async () => {
    const empty = { public: [], cli_runs: { summaries: [], plan: null }, runs: [], runs_report: null, note: benchmarks.note };
    mockFetch(
      routes({
        "/api/benchmarks": { body: empty },
        "/api/limitations": {
          body: {
            limitations: { file: "LIMITATIONS.md", text: null, missing: true },
            benchmarks: { file: "BENCHMARKS.md", text: null, missing: true },
          },
        },
      }),
    );
    const user = userEvent.setup();
    open();
    expect(await screen.findByText("No public benchmark results")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Model rows" }));
    expect(await screen.findByText("No model rows recorded")).toBeInTheDocument();
    expect(await screen.findByText("No CIB track report")).toBeInTheDocument();
    expect(await screen.findByText("No regret recorded")).toBeInTheDocument();
    expect(await screen.findByText("LIMITATIONS.md is missing")).toBeInTheDocument();
  });

  it("page structure: claims, reading guide, every section in order, model rows carry a split badge", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    open();
    expect(await screen.findAllByTestId("claim")).toHaveLength(5);
    const toc = screen.getByRole("navigation", { name: "Research Lab sections" });
    expect(within(toc).getAllByRole("link").map((a) => a.textContent)).toEqual([
      "Capability coverage",
      "Economic decisions",
      "Verification budgets",
      "Calibration",
      "Persistent memory",
      "Scheduling optimisation",
      "Public benchmarks",
      "Cost",
      "Interactive models",
      "Limitations and negative results",
      "Reproducibility",
    ]);
    for (const a of within(toc).getAllByRole("link")) expect(document.querySelector(a.getAttribute("href")!)).not.toBeNull();
    await user.click(await screen.findByRole("tab", { name: "Model rows" }));
    const suite = (await screen.findAllByRole("region", { name: /^Suite / }))[0];
    expect(within(suite).getAllByTestId("split-badge")[0]).toHaveAttribute("data-split", "held-out");
  });

  it("an API failure stays visible", async () => {
    mockFetch(routes({ "/api/benchmarks": { status: 500, body: { detail: "boom" } } }));
    open();
    const alerts = await screen.findAllByRole("alert");
    expect(alerts.length).toBeGreaterThan(0);
    for (const a of alerts) expect(a).toHaveTextContent("HTTP 500");
  });
});
