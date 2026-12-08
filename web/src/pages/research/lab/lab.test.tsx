/**
 * Research Lab figure gallery: manifest loading, split and validation badges, missing-figure states, the CSV-driven
 * interactive views. All inputs are the labelled fixtures in ../__fixtures__/lab (made-up values, never results).
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ResearchPage from "../index";
import { renderPage } from "../../workspace/test-utils";
import benchmarks from "../__fixtures__/benchmarks.json";
import limitations from "../__fixtures__/limitations.json";
import meta from "../__fixtures__/meta.json";
import manifest from "../__fixtures__/lab/manifest.json";
import validation from "../__fixtures__/lab/validation.json";
import f01 from "../__fixtures__/lab/F01_fixture.csv?raw";
import f08 from "../__fixtures__/lab/F08_fixture.csv?raw";
import f12 from "../__fixtures__/lab/F12_bad.csv?raw";
import { parseCsvRecords, parseDataCsv } from "./csv";
import { outcomeKind, unitInfo } from "./present";
import { parseManifest, splitKind, validationFor } from "./schema";

afterEach(() => vi.unstubAllGlobals());

type Files = Record<string, unknown>;

/** API JSON plus static research files (raw text for CSV); anything else is a 404, like a missing file. */
function stubFetch(files: Files = {}) {
  const api: Files = { "/api/meta": meta, "/api/benchmarks": benchmarks, "/api/limitations": limitations };
  const fn = vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.pathname : input.url;
    const p = url.split("?")[0];
    const body = p in api ? api[p] : files[p];
    if (body === undefined) return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
    if (typeof body === "string") return new Response(body, { status: 200, headers: { "content-type": "text/csv" } });
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

const allFiles: Files = {
  "/research/manifest.json": manifest,
  "/research/validation.json": validation,
  "/research/data/F01_fixture.csv": f01,
  "/research/data/F08_fixture.csv": f08,
  "/research/data/F12_bad.csv": f12,
};

const open = () => renderPage(<ResearchPage />, { route: "/research" });
const card = async (id: string) => (await screen.findAllByTestId("figure-card")).find((c) => c.dataset.figure === id)!;

describe("schema readers", () => {
  it("split labels normalise to held-out / diagnostic / dev; exposure wins over held-out", () => {
    expect(splitKind("heldout")).toBe("held-out");
    expect(splitKind("held_out")).toBe("held-out");
    expect(splitKind("v2 held-out primary (unexposed JSPLib)")).toBe("held-out");
    expect(splitKind("diagnostic (items exposed during development)")).toBe("diagnostic");
    expect(splitKind("held-out, but exposed")).toBe("diagnostic");
    expect(splitKind("dev")).toBe("dev");
    expect(splitKind("all 1000 (reference)")).toBe("other");
  });

  it("manifest entries keep their fields; web paths come from the sync block or the file names", () => {
    const m = parseManifest([{ id: "F02", title: "t", files: ["results/research_lab/figures/F02_x.svg"], data_csv: "results/research_lab/data/F02_x.csv", split_labels: { a: "dev" } }]);
    expect(m.figures[0].web).toEqual({ svg: "figures/F02_x.svg", csv: "data/F02_x.csv" });
    expect(m.figures[0].splitLabels).toEqual(["dev"]);
    expect(parseManifest(manifest).figures.map((f) => f.id)).toEqual(["F01", "F08", "F13", "F12"]);
    expect(parseManifest({ nonsense: true }).figures).toEqual([]);
  });

  it("validation verdicts: per-figure map, per-figure list, row level; absent is never a pass", () => {
    expect(validationFor(validation, "F01")).toMatchObject({ status: "pass", checked: 6, failed: 0 });
    expect(validationFor(validation, "F08").status).toBe("fail");
    expect(validationFor(validation, "F13").status).toBe("none");
    expect(validationFor(null, "F01").status).toBe("none");
    expect(validationFor({ figures: [{ figure_id: "F02", passed: true }] }, "F02").status).toBe("pass");
    expect(validationFor({ rows: [{ figure_id: "F03", pass: true }, { figure_id: "F03", pass: false }] }, "F03")).toMatchObject({ status: "fail", checked: 2, failed: 1 });
    expect(validationFor([{ figure_id: "F04", status: "PASS" }], "F04").status).toBe("pass");
    expect(validationFor({ rows: [{ figure_id: "F05" }] }, "F05").status).toBe("none");
  });

  it("CSV: quoted fields, empty values are 'not run' (undefined, never 0), missing contract columns are reported", () => {
    expect(parseCsvRecords('a,"b,c","d ""q"""\r\n1,2,3\n')).toEqual([["a", "b,c", 'd "q"'], ["1", "2", "3"]]);
    const p = parseDataCsv(f01);
    expect(p.missing).toEqual([]);
    const pending = p.rows.find((r) => r.series === "fixture pending, quoted")!;
    expect(pending.value).toBeUndefined();
    expect(pending.source_ids).toEqual(["pending: no credentials"]);
    expect(parseDataCsv(f12).missing).toContain("split");
  });

  it("money is always labelled modeled or API-equivalent; outcome categories keep quota stops apart", () => {
    const row = (unit: string, metric: string) => ({ ...parseDataCsv(f01).rows[0], unit, metric });
    expect(unitInfo([row("USD", "regret")]).label).toBe("regret (modeled $)");
    expect(unitInfo([row("USD (API-equivalent)", "cost")]).label).toMatch(/API-equivalent \$, not money spent/);
    expect(unitInfo([row("proportion", "accuracy")]).unit).toBe("prob");
    expect(outcomeKind("feasible-suboptimal")).toBe("sub");
    expect(outcomeKind("infeasible")).toBe("invalid");
    expect(outcomeKind("not attempted (quota)")).toBe("na");
    expect(outcomeKind("no answer (timeout)")).toBe("noans");
    expect(outcomeKind("near-optimal (gap <= 5%)")).toBe("near");
  });
});

describe("Research Lab figure gallery", () => {
  it("renders one card per manifest figure, and names planned figures that are missing", async () => {
    stubFetch(allFiles);
    open();
    const cards = await screen.findAllByTestId("figure-card");
    expect(cards.map((c) => c.dataset.figure).sort()).toEqual(["F01", "F08", "F12", "F13"]);
    const missing = screen.getAllByTestId("figure-missing").map((m) => m.dataset.figure);
    expect(missing).toContain("F02");
    expect(missing).not.toContain("F01");
    expect(screen.getAllByTestId("figure-missing").find((m) => m.dataset.figure === "F02")).toHaveTextContent("Not generated yet");
  });

  it("split badges are visible and distinct per split; validation badges read validation.json", async () => {
    stubFetch(allFiles);
    open();
    const c01 = await card("F01");
    const splits = within(c01).getAllByTestId("split-badge").map((b) => b.dataset.split);
    expect(splits).toEqual(expect.arrayContaining(["held-out", "dev"]));
    const c08 = await card("F08");
    expect(within(c08).getAllByTestId("split-badge")[0]).toHaveAttribute("data-split", "diagnostic");
    expect(within(c08).getAllByTestId("split-badge")[0]).toHaveTextContent("diagnostic · items exposed");
    expect(within(c01).getByTestId("validation-badge")).toHaveAttribute("data-status", "pass");
    expect(within(c08).getByTestId("validation-badge")).toHaveAttribute("data-status", "fail");
    expect(within(await card("F13")).getByTestId("validation-badge")).toHaveAttribute("data-status", "none");
    expect(within(await card("F13")).getByTestId("validation-badge")).toHaveTextContent("not yet validated");
  });

  it("without validation.json every figure reads 'not yet validated'", async () => {
    const { ["/research/validation.json"]: _v, ...rest } = allFiles;
    stubFetch(rest);
    open();
    await card("F01");
    for (const b of await screen.findAllByTestId("validation-badge")) expect(b).toHaveAttribute("data-status", "none");
    expect(screen.getByTestId("validation-summary")).toHaveTextContent("not in this build");
  });

  it("static figure: SVG first, PNG fallback, then a missing-file state; downloads and data link", async () => {
    stubFetch(allFiles);
    const user = userEvent.setup();
    open();
    const c01 = await card("F01");
    await user.click(within(c01).getByRole("button", { name: "Figure" }));
    const img = within(c01).getByTestId("figure-img");
    expect(img).toHaveAttribute("src", "/research/figures/F01_fixture.svg");
    fireEvent.error(img);
    expect(within(c01).getByTestId("figure-img")).toHaveAttribute("src", "/research/figures/F01_fixture.png");
    fireEvent.error(within(c01).getByTestId("figure-img"));
    expect(within(c01).getByText("Figure file missing")).toBeInTheDocument();
    const links = within(c01).getByTestId("figure-links");
    expect(within(links).getByRole("link", { name: "F01 data (CSV)" })).toHaveAttribute("href", "/research/data/F01_fixture.csv");
    expect(within(links).getByRole("link", { name: "F01 PDF" })).toHaveAttribute("href", "/research/figures/F01_fixture.pdf");
    expect(within(links).getByRole("link", { name: "F01 SVG" })).toHaveAttribute("download");
  });

  it("F01 opens on its interactive view from the CSV: one chart per split, engine rows apart from model rows, 'not run' listed", async () => {
    stubFetch(allFiles);
    open();
    const c01 = await card("F01");
    const splits = await within(c01).findAllByTestId("estimate-split");
    expect(splits.map((s) => s.dataset.split)).toEqual(["heldout", "dev"]);
    expect(within(splits[0]).getByText(/deterministic engine and policy rows/)).toBeInTheDocument();
    expect(within(splits[0]).getByText(/vendor-model rows/)).toBeInTheDocument();
    expect(within(splits[0]).getByTestId("not-run")).toHaveTextContent("fixture pending, quoted");
    expect(within(c01).getByTestId("figure-n")).toHaveTextContent("n = 8 to 10");
    expect(within(c01).getByTestId("figure-sources")).toHaveTextContent("results/runs/fixture-run/records.jsonl");
  });

  it("data table view lists every CSV row with its split, empty values as 'not run'", async () => {
    stubFetch(allFiles);
    const user = userEvent.setup();
    open();
    const c01 = await card("F01");
    await user.click(within(c01).getByRole("button", { name: "Data table" }));
    const rows = await within(c01).findAllByTestId("data-row");
    expect(rows).toHaveLength(parseDataCsv(f01).rows.length);
    expect(rows.at(-1)).toHaveTextContent("not run");
    for (const r of rows) expect(within(r).getByTestId("split-badge")).toBeInTheDocument();
  });

  it("F08 outcome stacks: a row per system, engine and model groups, quota stops as 'not attempted'", async () => {
    stubFetch(allFiles);
    const user = userEvent.setup();
    open();
    const c08 = await card("F08");
    expect(await within(c08).findByTestId("outcome-stack")).toBeInTheDocument();
    await user.click(within(c08).getByRole("button", { name: "Show table" }));
    const t = within(c08).getByTestId("outcome-table");
    expect(within(t).getAllByRole("row")).toHaveLength(1 + 3);
    expect(t).toHaveTextContent("not attempted (quota)");
  });

  it("missing CSV and a CSV that breaks the contract are reported, not drawn", async () => {
    stubFetch(allFiles);
    const user = userEvent.setup();
    open();
    const c13 = await card("F13");
    expect(await within(c13).findByText("Data file missing")).toBeInTheDocument();
    const c12 = await card("F12");
    await user.click(within(c12).getByRole("button", { name: "Data table" }));
    expect(await within(c12).findByRole("alert")).toHaveTextContent("missing column(s)");
  });

  it("no manifest: one page-level notice, planned figures are not faked, record views still render", async () => {
    stubFetch({});
    open();
    expect(await screen.findByText("No figure manifest in this build")).toBeInTheDocument();
    expect(screen.queryAllByTestId("figure-card")).toHaveLength(0);
    expect(await screen.findAllByTestId("public-file")).toHaveLength(benchmarks.public.length);
    // claims still point at their figures and say they are not generated
    expect(within(screen.getByTestId("claims")).getAllByText("not generated yet").length).toBeGreaterThan(0);
  });

  it("the dev-server HTML fallback for a missing file counts as missing, not as data", async () => {
    stubFetch({ "/research/manifest.json": "<!doctype html><html></html>" });
    open();
    expect(await screen.findByText("No figure manifest in this build")).toBeInTheDocument();
  });

  it("negative results and the spend statement are always visible", async () => {
    stubFetch(allFiles);
    open();
    expect((await screen.findAllByTestId("negative-result")).length).toBeGreaterThanOrEqual(5);
    expect(screen.getByTestId("cost-facts")).toHaveTextContent("Actual spend$0");
    expect(screen.getByTestId("cost-facts")).toHaveTextContent("never shown as spend");
  });

  it("interactive models: I1-I3 read their replay JSON; a missing file is stated, never drawn", async () => {
    // the committed engine output for I1 (web/public/research/interactive); I2 and I3 are left out (404)
    const frontier = JSON.parse(readFileSync(join(process.cwd(), "public/research/interactive/frontier.json"), "utf-8"));
    stubFetch({ ...allFiles, "/research/interactive/frontier.json": frontier });
    open();
    const slots = await screen.findAllByTestId("interactive-slot");
    expect(slots.map((s) => s.dataset.figure)).toEqual(["I1", "I2", "I3"]);
    expect(await within(slots[0]).findByRole("region", { name: "Engine answer at the target" }, { timeout: 5000 })).toBeInTheDocument();
    expect(await within(slots[1]).findByText("I2 data is not in this build")).toBeInTheDocument();
    expect(await within(slots[2]).findByText("I3 data is not in this build")).toBeInTheDocument();
  });
});
