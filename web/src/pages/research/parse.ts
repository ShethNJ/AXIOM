/**
 * Defensive readers for GET /api/benchmarks (cpath/runtime/records.py): the committed result files, as they are.
 * Nothing here computes a score; it only finds and reshapes what the records contain. Anything a reader does
 * not recognise stays available to the page, which shows it raw.
 */

export type Json = unknown;
export type Obj = Record<string, unknown>;

export const isObj = (v: unknown): v is Obj => !!v && typeof v === "object" && !Array.isArray(v);
export const num = (v: unknown): number | undefined => (typeof v === "number" && Number.isFinite(v) ? v : undefined);
export const str = (v: unknown): string | undefined => (typeof v === "string" ? v : undefined);
export const pair = (v: unknown): [number, number] | undefined =>
  Array.isArray(v) && v.length === 2 && num(v[0]) !== undefined && num(v[1]) !== undefined ? [v[0] as number, v[1] as number] : undefined;

export interface FileRecord {
  file: string;
  content?: Json;
  text?: string | null;
  error?: string | null;
  missing?: boolean;
}

export interface BenchmarksOut {
  public: FileRecord[];
  cli_runs: { summaries?: FileRecord[]; plan?: FileRecord | null; [k: string]: unknown };
  runs: {
    run_id: string;
    dir: string;
    manifest?: FileRecord | null;
    records_file?: string | null;
    records_bytes?: number | null;
    [k: string]: unknown;
  }[];
  runs_report?: { summary?: FileRecord | null; leaderboard?: FileRecord | null; figures?: string[]; [k: string]: unknown } | null;
  note: string;
  [k: string]: unknown;
}

export interface DocText {
  file: string;
  text: string | null;
  missing: boolean;
}

export interface LimitationsOut {
  limitations: DocText;
  benchmarks: DocText;
}

/** A proportion with its Wilson interval as written in a record ({n, k?, accuracy, wilson95: [lo, hi]}). */
export interface ScoreRow {
  path: string;
  n?: number;
  k?: number;
  accuracy: number;
  lo: number;
  hi: number;
  raw: Obj;
}

/** Find every {accuracy, wilson95} object in a public result file (records arrays are skipped and counted). */
export function findScores(content: Json, path = ""): ScoreRow[] {
  const out: ScoreRow[] = [];
  const walk = (v: Json, p: string) => {
    if (!isObj(v)) return;
    const acc = num(v.accuracy);
    const ci = pair(v.wilson95);
    if (acc !== undefined && ci)
      out.push({ path: p || "(top level)", n: num(v.n), k: num(v.k), accuracy: acc, lo: ci[0], hi: ci[1], raw: v });
    for (const [k, x] of Object.entries(v)) {
      if (k.startsWith("records")) continue;
      if (isObj(x)) walk(x, p ? `${p}.${k}` : k);
    }
  };
  walk(content, path);
  return out;
}

/** Top-level string fields of a record (benchmark, revision, system, scoring, notes): shown verbatim. */
export function stringFields(content: Json): [string, string][] {
  return isObj(content) ? (Object.entries(content).filter(([, v]) => typeof v === "string") as [string, string][]) : [];
}

/** Arrays of per-item records in a file: their names and lengths (not rendered item by item). */
export function recordArrays(content: Json): [string, number][] {
  return isObj(content)
    ? Object.entries(content)
        .filter(([k, v]) => k.startsWith("records") && Array.isArray(v))
        .map(([k, v]) => [k, (v as unknown[]).length])
    : [];
}

// ------------------------------------------------------------------ results/cli_runs/summary*.json

export interface CliRow {
  key: string;
  file: string;
  model?: string;
  suite?: string;
  n_planned?: number;
  n_attempted?: number;
  correct?: number;
  pct?: number;
  wilson95?: [number, number];
  posthoc?: { correct?: number; pct?: number; wilson95?: [number, number]; rule?: string; raw: Obj };
  raw: Obj;
}

export const CLI_KNOWN = ["model", "suite", "n_planned", "n_attempted", "correct", "pct", "wilson95", "format_normalised_posthoc"] as const;
export const POSTHOC_KEY = "format_normalised_posthoc";

export function cliRows(summaries: FileRecord[] | undefined): { rows: CliRow[]; unreadable: FileRecord[] } {
  const rows: CliRow[] = [];
  const unreadable: FileRecord[] = [];
  for (const f of summaries ?? []) {
    if (f.error || !isObj(f.content)) {
      unreadable.push(f);
      continue;
    }
    for (const [key, v] of Object.entries(f.content)) {
      if (!isObj(v)) continue;
      const ph = isObj(v[POSTHOC_KEY]) ? (v[POSTHOC_KEY] as Obj) : undefined;
      rows.push({
        key,
        file: f.file,
        model: str(v.model),
        suite: str(v.suite) ?? key.split("/").slice(1).join("/"),
        n_planned: num(v.n_planned),
        n_attempted: num(v.n_attempted),
        correct: num(v.correct),
        pct: num(v.pct),
        wilson95: pair(v.wilson95),
        posthoc: ph ? { correct: num(ph.correct), pct: num(ph.pct), wilson95: pair(ph.wilson95), rule: str(ph.rule), raw: ph } : undefined,
        raw: v,
      });
    }
  }
  return { rows, unreadable };
}

// ------------------------------------------------------------------ markdown (PLAN.md, LIMITATIONS.md, BENCHMARKS.md)

export interface MdTable {
  header: string[];
  rows: string[][];
}

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());

/** Every pipe table in a markdown text. */
export function mdTables(text: string): MdTable[] {
  const lines = text.split(/\r?\n/);
  const out: MdTable[] = [];
  for (let i = 0; i + 1 < lines.length; i++) {
    if (lines[i].trim().startsWith("|") && /^\s*\|?\s*:?-{3,}/.test(lines[i + 1])) {
      const header = cells(lines[i]);
      const rows: string[][] = [];
      let j = i + 2;
      while (j < lines.length && lines[j].trim().startsWith("|")) rows.push(cells(lines[j++]));
      out.push({ header, rows });
      i = j - 1;
    }
  }
  return out;
}

/** Sections of a markdown text split at headings of the given level ("## " by default). */
export function mdSections(text: string, level = 2): { title: string; body: string }[] {
  const re = new RegExp(`^${"#".repeat(level)} (.+)$`, "gm");
  const out: { title: string; body: string }[] = [];
  const marks = [...text.matchAll(re)];
  marks.forEach((m, i) => {
    const start = (m.index ?? 0) + m[0].length;
    const end = i + 1 < marks.length ? marks[i + 1].index : text.length;
    out.push({ title: m[1].trim(), body: text.slice(start, end).trim() });
  });
  return out;
}

/** Tracks planned in PLAN.md amendment tables ("| Tag | ..." rows) that have no row in any summary file. */
export function plannedWithoutRows(
  planText: string | null | undefined,
  rows: CliRow[],
): { tag: string; section: string; row: string[]; header: string[] }[] {
  if (!planText) return [];
  const out: { tag: string; section: string; row: string[]; header: string[] }[] = [];
  for (const sec of mdSections(planText)) {
    for (const t of mdTables(sec.body)) {
      if ((t.header[0] ?? "").toLowerCase() !== "tag") continue;
      for (const r of t.rows) {
        const tag = r[0];
        if (tag && !rows.some((x) => x.key === tag || x.key.startsWith(`${tag}/`)))
          out.push({ tag, section: sec.title, row: r, header: t.header });
      }
    }
  }
  return out;
}

// ------------------------------------------------------------------ results/runs/_report/summary.json (CIB tracks)

export interface ReportRow {
  suite: string;
  split: string;
  model_id: string;
  kind: string;
  status: string;
  n_items?: number;
  n_scored?: number;
  accuracy?: number;
  wilson_lo?: number;
  wilson_hi?: number;
  cluster_lo?: number;
  cluster_hi?: number;
  cost_usd_total?: number;
  cost_estimated?: boolean;
  latency_ms_mean?: number;
  latency_ms_p50?: number;
  latency_ms_p90?: number;
  runs: string[];
  regret?: { mean?: number; lo?: number; hi?: number; raw: Obj };
  diff?: { diff?: number; lo?: number; hi?: number; reference?: string };
  raw: Obj;
}

export const REPORT_KNOWN = [
  "suite",
  "split",
  "model_id",
  "kind",
  "status",
  "n_items",
  "n_scored",
  "accuracy",
  "wilson_lo",
  "wilson_hi",
  "cluster_lo",
  "cluster_hi",
  "cost_usd_total",
  "cost_estimated",
  "latency_ms_mean",
  "latency_ms_p50",
  "latency_ms_p90",
  "runs",
] as const;

export function reportRows(content: Json): ReportRow[] {
  if (!Array.isArray(content)) return [];
  return content.filter(isObj).map((r) => {
    const reg = isObj(r.regret) ? r.regret : undefined;
    const d = isObj(r.diff_vs_reference) ? r.diff_vs_reference : undefined;
    return {
      suite: str(r.suite) ?? "(no suite)",
      split: str(r.split) ?? "(no split)",
      model_id: str(r.model_id) ?? "(no model id)",
      kind: str(r.kind) ?? "",
      status: str(r.status) ?? "(no status)",
      n_items: num(r.n_items),
      n_scored: num(r.n_scored),
      accuracy: num(r.accuracy),
      wilson_lo: num(r.wilson_lo),
      wilson_hi: num(r.wilson_hi),
      cluster_lo: num(r.cluster_lo),
      cluster_hi: num(r.cluster_hi),
      cost_usd_total: num(r.cost_usd_total),
      cost_estimated: typeof r.cost_estimated === "boolean" ? r.cost_estimated : undefined,
      latency_ms_mean: num(r.latency_ms_mean),
      latency_ms_p50: num(r.latency_ms_p50),
      latency_ms_p90: num(r.latency_ms_p90),
      runs: Array.isArray(r.runs) ? r.runs.filter((x): x is string => typeof x === "string") : [],
      regret: reg ? { mean: num(reg.mean), lo: num(reg.lo), hi: num(reg.hi), raw: reg } : undefined,
      diff: d ? { diff: num(d.diff), lo: num(d.lo), hi: num(d.hi), reference: str(d.reference) } : undefined,
      raw: r,
    };
  });
}

export const isScored = (r: ReportRow) => r.status === "scored";
export const isAblation = (r: ReportRow) => r.model_id.startsWith("ablation-");
export const isPolicy = (r: ReportRow) => /^(baseline-|policy-|reference-policy)/.test(r.model_id);

/** Group rows by "suite · split", keeping the record order. */
export function byTrack(rows: ReportRow[]): Map<string, ReportRow[]> {
  const m = new Map<string, ReportRow[]>();
  for (const r of rows) {
    const k = `${r.suite} · ${r.split}`;
    m.set(k, [...(m.get(k) ?? []), r]);
  }
  return m;
}
