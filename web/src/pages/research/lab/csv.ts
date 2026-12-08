/**
 * The figure data CSVs (brief §3): long format, one row per plotted number, columns exactly CSV_COLUMNS. This module
 * parses them (RFC 4180 quoting) and reshapes them; it computes no statistic. Empty value = not run / not reported,
 * never zero.
 */
import { sortSplits, splitKind, type SplitKind } from "./schema";

export const CSV_COLUMNS = [
  "figure_id",
  "panel",
  "series",
  "x",
  "metric",
  "value",
  "ci_lo",
  "ci_hi",
  "n",
  "unit",
  "split",
  "ci_method",
  "source_ids",
] as const;

export interface DataRow {
  figure_id: string;
  panel: string;
  series: string;
  x: string;
  metric: string;
  /** undefined when the cell is empty or not a number (not run / pending): shown as such, never as 0. */
  value?: number;
  valueRaw: string;
  ci_lo?: number;
  ci_hi?: number;
  n?: number;
  unit: string;
  split: string;
  splitKind: SplitKind;
  ci_method: string;
  source_ids: string[];
  /** 1-based data line in the file, for the table and error messages. */
  line: number;
}

export interface ParsedCsv {
  rows: DataRow[];
  /** Contract columns absent from the header (the file then does not follow the data contract). */
  missing: string[];
  /** Columns beyond the contract (kept in nothing; listed so the reader knows). */
  extra: string[];
}

/** RFC 4180 records: quoted fields, doubled quotes, CRLF or LF, trailing newline optional. */
export function parseCsvRecords(text: string): string[][] {
  const out: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  let i = 0;
  const src = text.replace(/^\uFEFF/, "");
  while (i < src.length) {
    const c = src[i];
    if (quoted) {
      if (c === '"') {
        if (src[i + 1] === '"') {
          field += '"';
          i += 2;
          continue;
        }
        quoted = false;
        i++;
        continue;
      }
      field += c;
      i++;
      continue;
    }
    if (c === '"' && field === "") {
      quoted = true;
      i++;
    } else if (c === ",") {
      row.push(field);
      field = "";
      i++;
    } else if (c === "\r" || c === "\n") {
      row.push(field);
      field = "";
      out.push(row);
      row = [];
      i += c === "\r" && src[i + 1] === "\n" ? 2 : 1;
    } else {
      field += c;
      i++;
    }
  }
  if (field !== "" || row.length) {
    row.push(field);
    out.push(row);
  }
  return out.filter((r) => !(r.length === 1 && r[0] === ""));
}

const toNum = (s: string | undefined): number | undefined => {
  if (s === undefined) return undefined;
  const t = s.trim();
  if (!t || /^(nan|none|null|na|n\/a)$/i.test(t)) return undefined;
  const v = Number(t);
  return Number.isFinite(v) ? v : undefined;
};

export function parseDataCsv(text: string): ParsedCsv {
  const recs = parseCsvRecords(text);
  if (!recs.length) return { rows: [], missing: [...CSV_COLUMNS], extra: [] };
  const header = recs[0].map((h) => h.trim());
  const idx = Object.fromEntries(header.map((h, i) => [h, i]));
  const missing = CSV_COLUMNS.filter((c) => !(c in idx));
  const extra = header.filter((h) => !(CSV_COLUMNS as readonly string[]).includes(h));
  const get = (r: string[], c: string) => (c in idx ? (r[idx[c]] ?? "") : "");
  const rows = recs.slice(1).map((r, i): DataRow => {
    const split = get(r, "split").trim();
    return {
      figure_id: get(r, "figure_id").trim(),
      panel: get(r, "panel").trim(),
      series: get(r, "series").trim(),
      x: get(r, "x").trim(),
      metric: get(r, "metric").trim(),
      value: toNum(get(r, "value")),
      valueRaw: get(r, "value").trim(),
      ci_lo: toNum(get(r, "ci_lo")),
      ci_hi: toNum(get(r, "ci_hi")),
      n: toNum(get(r, "n")),
      unit: get(r, "unit").trim(),
      split,
      splitKind: splitKind(split),
      ci_method: get(r, "ci_method").trim(),
      source_ids: get(r, "source_ids")
        .split(";")
        .map((s) => s.trim())
        .filter(Boolean),
      line: i + 2,
    };
  });
  return { rows, missing, extra };
}

const uniq = <T,>(xs: T[]) => [...new Set(xs)];

/** Facts a figure card states, read off its rows (nothing estimated). */
export function summarise(rows: DataRow[]) {
  const ns = uniq(rows.map((r) => r.n).filter((n): n is number => n !== undefined));
  return {
    rows: rows.length,
    nMin: ns.length ? Math.min(...ns) : undefined,
    nMax: ns.length ? Math.max(...ns) : undefined,
    metrics: uniq(rows.map((r) => (r.metric ? (r.unit ? `${r.metric} (${r.unit})` : r.metric) : "")).filter(Boolean)),
    splits: sortSplits(rows.map((r) => r.split)),
    ciMethods: uniq(rows.map((r) => r.ci_method).filter(Boolean)),
    sources: uniq(rows.flatMap((r) => r.source_ids)),
    notRun: rows.filter((r) => r.value === undefined).length,
  };
}

// ------------------------------------------------------------------ series roles (one system across all charts)

/** Axiom (criticalpath-v5, SCHEDBench `e2e`): the amber series. Its ablations and the legacy engine are comparators. */
export function isAxiom(series: string): boolean {
  return /axiom|criticalpath-v5|^e2e\b/i.test(series) && !/ablation|legacy|no-|without|one-step|greedy/i.test(series);
}

export function isReference(series: string): boolean {
  return /oracle|reference|exact[- ]dp|best[- ]known|\bbks\b/i.test(series);
}

/** Vendor-model rows (model in the loop) vs deterministic engine / policy rows: never on one chart without a divider. */
export function isModelRow(series: string): boolean {
  return /gpt|gemini|opus|claude|sonnet|haiku|neon|astra|\bsol\b|llm|codex|antigravity/i.test(series);
}
