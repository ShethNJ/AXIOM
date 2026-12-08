/**
 * Research Lab data contract (orchestration/RESEARCH_LAB_BRIEF.md §3), as the web reads it after
 * `npm run sync:research` copied results/research_lab/ into web/public/research/:
 *
 *   research/manifest.json     [{id, title, files, data_csv, script, sources: [{path, sha256}], split_labels, notes,
 *                                git_commit, generated_at, web: {png, svg, pdf, csv}}]   (or {figures: [...]})
 *   research/figures/F##_*.{svg,png,pdf}
 *   research/data/F##_*.csv    one row per plotted number (CSV_COLUMNS)
 *   research/validation.json   written by the independent validator (optional; shapes accepted: see validationFor)
 *
 * Every reader here is defensive: it reshapes what the files contain and never invents a value. A field the page
 * does not know stays in `raw`.
 */
import { REPLAY_BASE } from "@/api/config";

export type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => !!v && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string | undefined => (typeof v === "string" && v.trim() ? v : undefined);

/** Static research files are served next to the replay fixtures (web/public/research), in live and replay mode. */
export const RESEARCH_BASE = REPLAY_BASE.replace(/replay\/$/, "research/");
export const researchUrl = (rel: string) => `${RESEARCH_BASE}${rel.replace(/^\/+/, "").replace(/^research\//, "")}`;

// ------------------------------------------------------------------ splits

export type SplitKind = "held-out" | "diagnostic" | "dev" | "other";

/**
 * Normalise a split label. "Diagnostic" (items exposed during development) wins over "held-out" when a label
 * says both, so an exposed comparison is never shown as a clean held-out one.
 */
export function splitKind(label: string): SplitKind {
  const t = label.toLowerCase().replace(/[\s_]+/g, "-");
  if (/diagnostic|(?<!un)exposed|(?<!in)visible|old-?80/.test(t)) return "diagnostic";
  if (/held-?out|unexposed|sealed|primary/.test(t)) return "held-out";
  if (/(^|[^a-z])dev([^a-z]|$)|development/.test(t)) return "dev";
  return "other";
}

export const SPLIT_ORDER: SplitKind[] = ["held-out", "diagnostic", "dev", "other"];

/** Unique split labels in display order (held-out first). */
export function sortSplits(labels: Iterable<string>): string[] {
  const u = [...new Set([...labels].filter((s) => s.trim()))];
  return u.sort((a, b) => SPLIT_ORDER.indexOf(splitKind(a)) - SPLIT_ORDER.indexOf(splitKind(b)) || a.localeCompare(b));
}

/** Every string inside a manifest `split_labels` value (array, string, or {panel: label} map). */
export function collectSplits(v: unknown): string[] {
  if (typeof v === "string") return v.trim() ? [v] : [];
  if (Array.isArray(v)) return v.flatMap(collectSplits);
  if (isObj(v)) return Object.values(v).flatMap(collectSplits);
  return [];
}

// ------------------------------------------------------------------ manifest

export interface FigureFiles {
  svg?: string;
  png?: string;
  pdf?: string;
  csv?: string;
}

export interface FigureEntry {
  id: string;
  title: string;
  /** Web paths relative to research/ (from the synced `web` block, else derived from the file names). */
  web: FigureFiles;
  /** Repository paths as the generator wrote them. */
  repoFiles: string[];
  dataCsv?: string;
  script?: string;
  sources: { path: string; sha256?: string }[];
  splitLabels: string[];
  notes: string[];
  /** Optional free-text metric definition / caption if the generator wrote one. */
  definition?: string;
  section?: string;
  gitCommit?: string;
  generatedAt?: string;
  raw: Obj;
}

export interface LabManifest {
  figures: FigureEntry[];
  syncedAt?: string;
  sourceDir?: string;
  raw: unknown;
}

const base = (p: string) => p.replace(/\\/g, "/").split("/").pop() ?? p;
const ext = (p: string) => (base(p).match(/\.([a-z0-9]+)$/i)?.[1] ?? "").toLowerCase();

function fileList(v: unknown): string[] {
  if (typeof v === "string") return [v];
  if (Array.isArray(v)) return v.flatMap(fileList);
  if (isObj(v)) return Object.values(v).flatMap(fileList);
  return [];
}

function notesOf(v: unknown): string[] {
  if (typeof v === "string") return v.trim() ? [v] : [];
  if (Array.isArray(v)) return v.flatMap(notesOf);
  if (isObj(v)) return Object.entries(v).flatMap(([k, x]) => notesOf(x).map((n) => `${k}: ${n}`));
  return [];
}

export function parseFigure(e: Obj): FigureEntry | null {
  const id = str(e.id) ?? str(e.figure_id);
  if (!id) return null;
  const repoFiles = fileList(e.files);
  const dataCsv = str(e.data_csv);
  const web: FigureFiles = {};
  const w = isObj(e.web) ? e.web : {};
  for (const k of ["svg", "png", "pdf", "csv"] as const) if (str(w[k])) web[k] = str(w[k]);
  // Derive web paths when the manifest was not written by the sync script (same file names, synced layout).
  for (const f of repoFiles) {
    const x = ext(f);
    if ((x === "svg" || x === "png" || x === "pdf") && !web[x]) web[x] = `figures/${base(f)}`;
  }
  if (dataCsv && !web.csv) web.csv = `data/${base(dataCsv)}`;
  const sources = (Array.isArray(e.sources) ? e.sources : [])
    .map((s) => (typeof s === "string" ? { path: s } : isObj(s) && str(s.path) ? { path: s.path as string, sha256: str(s.sha256) } : null))
    .filter((s): s is { path: string; sha256?: string } => !!s);
  return {
    id,
    title: str(e.title) ?? id,
    web,
    repoFiles,
    dataCsv,
    script: str(e.script),
    sources,
    splitLabels: sortSplits(collectSplits(e.split_labels ?? e.splits ?? e.split)),
    notes: notesOf(e.notes),
    definition: str(e.metric_definition) ?? str(e.definition) ?? str(e.caption) ?? str(e.subtitle),
    section: str(e.section),
    gitCommit: str(e.git_commit),
    generatedAt: str(e.generated_at),
    raw: e,
  };
}

export function parseManifest(raw: unknown): LabManifest {
  const list = Array.isArray(raw) ? raw : isObj(raw) && Array.isArray(raw.figures) ? raw.figures : [];
  const figures = list.filter(isObj).map(parseFigure).filter((f): f is FigureEntry => !!f);
  const meta = isObj(raw) ? raw : {};
  return { figures, syncedAt: str(meta.synced_at), sourceDir: str(meta.source_dir), raw };
}

/** F02 < F10 < F15 < I1: figure ids in reading order. */
export function compareIds(a: string, b: string): number {
  const pa = a.match(/^([A-Za-z]+)(\d+)/);
  const pb = b.match(/^([A-Za-z]+)(\d+)/);
  if (pa && pb && pa[1] === pb[1]) return Number(pa[2]) - Number(pb[2]) || a.localeCompare(b);
  return a.localeCompare(b);
}

// ------------------------------------------------------------------ validation

export type ValidationStatus = "pass" | "fail" | "none";

export interface FigureValidation {
  status: ValidationStatus;
  checked?: number;
  failed?: number;
  detail?: string;
}

const numOf = (...vs: unknown[]) => vs.find((v): v is number => typeof v === "number" && Number.isFinite(v));

function verdict(o: Obj): boolean | undefined {
  for (const k of ["pass", "passed", "ok", "valid", "match"]) if (typeof o[k] === "boolean") return o[k] as boolean;
  const s = str(o.status) ?? str(o.result) ?? str(o.verdict);
  if (s) {
    if (/^(pass|passed|ok|green|valid|match)/i.test(s)) return true;
    if (/^(fail|failed|red|invalid|mismatch|error)/i.test(s)) return false;
  }
  const failed = numOf(o.rows_failed, o.n_failed, o.n_fail, o.failed, o.failures);
  const checked = numOf(o.rows_checked, o.n_rows, o.n_checked, o.checked, o.rows);
  if (failed !== undefined && checked !== undefined) return failed === 0 && checked > 0;
  return undefined;
}

function figureIdOf(o: Obj): string | undefined {
  return str(o.figure_id) ?? str(o.id) ?? str(o.figure);
}

/**
 * Validation verdict for one figure. Accepted validation.json shapes (wRL-STAT owns the file):
 *   {figures: {F01: {status|pass|passed, rows_checked, rows_failed, ...}}}
 *   {figures: [{id|figure_id, status|pass|passed, ...}]}
 *   {rows|results|checks: [{figure_id, pass|passed|status, ...}]}   (row level: any failing row fails the figure)
 *   [{figure_id, pass|passed|status}]
 * Anything else, or no entry for the figure: "none" (not yet validated). Never inferred as a pass.
 */
export function validationFor(raw: unknown, id: string): FigureValidation {
  if (raw === null || raw === undefined) return { status: "none" };
  const root = isObj(raw) ? raw : {};
  const figs = root.figures;
  let entry: Obj | undefined;
  if (isObj(figs) && isObj(figs[id])) entry = figs[id] as Obj;
  else if (Array.isArray(figs)) entry = figs.filter(isObj).find((f) => figureIdOf(f) === id);
  if (entry) {
    const v = verdict(entry);
    const checked = numOf(entry.rows_checked, entry.n_rows, entry.n_checked, entry.checked, entry.rows);
    const failed = numOf(entry.rows_failed, entry.n_failed, entry.n_fail, entry.failed, entry.failures);
    return {
      status: v === undefined ? "none" : v ? "pass" : "fail",
      checked,
      failed,
      detail: str(entry.detail) ?? str(entry.message) ?? str(entry.note),
    };
  }
  const rows = (Array.isArray(raw) ? raw : (["rows", "results", "checks"].map((k) => root[k]).find(Array.isArray) as unknown[] | undefined) ?? [])
    .filter(isObj)
    .filter((r) => figureIdOf(r) === id);
  if (!rows.length) return { status: "none" };
  const vs = rows.map(verdict);
  if (vs.some((v) => v === undefined)) return { status: "none", checked: rows.length, detail: "some rows carry no verdict" };
  const failed = vs.filter((v) => v === false).length;
  return { status: failed ? "fail" : "pass", checked: rows.length, failed };
}

/** Top-level facts of validation.json shown in the Reproducibility section. */
export function validationMeta(raw: unknown): { generatedAt?: string; gitCommit?: string; command?: string; tolerance?: string } {
  if (!isObj(raw)) return {};
  const tol = raw.tolerance ?? raw.tolerances;
  return {
    generatedAt: str(raw.generated_at),
    gitCommit: str(raw.git_commit),
    command: str(raw.command) ?? str(raw.script),
    tolerance: typeof tol === "string" ? tol : isObj(tol) ? JSON.stringify(tol) : undefined,
  };
}
