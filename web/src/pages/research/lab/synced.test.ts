/**
 * Integration check of the synced build files (web/public/research, written by npm run sync:research). When nothing is
 * synced yet the checks are vacuous; once figures are synced, a broken link, a CSV outside the data contract or a
 * row without a split label fails the web test suite.
 */
import { describe, expect, it } from "vitest";
import { CSV_COLUMNS, parseDataCsv } from "./csv";
import { parseManifest, splitKind } from "./schema";

const raw = import.meta.glob("/public/research/*.json", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const csvs = import.meta.glob("/public/research/data/*.csv", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const files = new Set(Object.keys(import.meta.glob("/public/research/**/*", { query: "?url", import: "default" })));
const manifestText = raw["/public/research/manifest.json"];

describe("synced research files (web/public/research)", () => {
  it.runIf(!!manifestText)("every manifest path exists, every figure has a data CSV and a split label", () => {
    const m = parseManifest(JSON.parse(manifestText));
    expect(m.figures.length).toBeGreaterThan(0);
    for (const f of m.figures) {
      for (const p of Object.values(f.web)) expect(files.has(`/public/research/${p}`), `${f.id}: research/${p}`).toBe(true);
      expect(f.web.csv, `${f.id} has no data CSV`).toBeTruthy();
      expect(f.web.svg ?? f.web.png, `${f.id} has no SVG or PNG`).toBeTruthy();
    }
  });

  it.runIf(Object.keys(csvs).length > 0)("every data CSV follows the contract and labels the split of every row", () => {
    for (const [path, text] of Object.entries(csvs)) {
      const p = parseDataCsv(text);
      expect(p.missing, `${path} missing columns`).toEqual([]);
      expect(p.rows.length, `${path} has no rows`).toBeGreaterThan(0);
      for (const r of p.rows) expect(r.split, `${path} line ${r.line} has no split`).not.toBe("");
    }
    expect(CSV_COLUMNS).toHaveLength(13);
  });

  it.runIf(!!raw["/public/research/validation.json"])("validation.json is valid JSON", () => {
    expect(() => JSON.parse(raw["/public/research/validation.json"])).not.toThrow();
  });

  it("split vocabulary used by the badges", () => {
    expect(["held-out", "diagnostic", "dev"].map(splitKind)).toEqual(["held-out", "diagnostic", "dev"]);
  });
});
