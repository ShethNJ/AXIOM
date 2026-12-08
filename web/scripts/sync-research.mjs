#!/usr/bin/env node
/**
 * Sync the Research Lab outputs into the web build (owned by wRL-FE).
 *
 *   npm run sync:research                       # from web/: results/research_lab -> web/public/research
 *   node scripts/sync-research.mjs --src <dir>  # another results/research_lab (read-only), e.g. a worker's worktree
 *   node scripts/sync-research.mjs --dry-run    # report what would be copied, write nothing
 *
 * Copies, read-only on the source:
 *   <src>/figures/*        -> public/research/figures/   (replaced wholesale, so removed figures do not linger)
 *   <src>/data/*.csv       -> public/research/data/      (replaced wholesale)
 *   <src>/validation.json  -> public/research/validation.json (removed from the build when the source has none)
 *   <src>/manifest.json    -> public/research/manifest.json, every entry kept verbatim plus a `web` block with the
 *                             served paths ({svg, png, pdf, csv}, relative to research/) of files that exist.
 * public/research/interactive/ belongs to wRL-INT and is never touched. Numbers are never edited: files are copied
 * byte for byte, and the manifest only gains paths. Output is deterministic (no timestamps), so a re-sync of the same
 * source is a no-op diff.
 */
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";

const WEB = path.resolve(import.meta.dirname, "..");
const REPO = path.resolve(WEB, "..");

function arg(name, fallback) {
  const i = process.argv.indexOf(name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
const SRC = path.resolve(arg("--src", path.join(REPO, "results", "research_lab")));
const DEST = path.resolve(arg("--dest", path.join(WEB, "public", "research")));
const DRY = process.argv.includes("--dry-run");

const rel = (p) => path.relative(REPO, p).split(path.sep).join("/");
const sha256 = (p) => createHash("sha256").update(readFileSync(p)).digest("hex");
const log = (...a) => console.log(...a);
const warnings = [];
const warn = (m) => {
  warnings.push(m);
  console.warn(`warning: ${m}`);
};

function fail(m) {
  console.error(`sync-research: ${m}`);
  process.exit(1);
}

const manifestPath = path.join(SRC, "manifest.json");
if (!existsSync(manifestPath)) fail(`no manifest at ${manifestPath}: generate the figures first (make figures).`);

let raw;
try {
  raw = JSON.parse(readFileSync(manifestPath, "utf8"));
} catch (e) {
  fail(`${manifestPath} is not valid JSON: ${e.message}`);
}
const entries = Array.isArray(raw) ? raw : Array.isArray(raw?.figures) ? raw.figures : fail("manifest.json is neither a list nor {figures: [...]}");

function listFiles(dir, filter = () => true) {
  if (!existsSync(dir)) return [];
  return readdirSync(dir)
    .filter((f) => statSync(path.join(dir, f)).isFile() && filter(f))
    .sort();
}
const figFiles = listFiles(path.join(SRC, "figures"));
const dataFiles = listFiles(path.join(SRC, "data"), (f) => f.toLowerCase().endsWith(".csv"));
const figSet = new Set(figFiles);
const dataSet = new Set(dataFiles);

const flat = (v) => (typeof v === "string" ? [v] : Array.isArray(v) ? v.flatMap(flat) : v && typeof v === "object" ? Object.values(v).flatMap(flat) : []);
const base = (p) => String(p).replace(/\\/g, "/").split("/").pop();

const outEntries = entries.map((e) => {
  const id = e?.id ?? e?.figure_id ?? "(no id)";
  const web = {};
  for (const f of flat(e?.files)) {
    const b = base(f);
    const x = b.split(".").pop().toLowerCase();
    if (!["svg", "png", "pdf"].includes(x)) continue;
    if (figSet.has(b)) web[x] = `figures/${b}`;
    else warn(`${id}: ${f} is listed in the manifest but not in ${rel(path.join(SRC, "figures"))}`);
  }
  if (typeof e?.data_csv === "string") {
    const b = base(e.data_csv);
    if (dataSet.has(b)) web.csv = `data/${b}`;
    else warn(`${id}: data_csv ${e.data_csv} is not in ${rel(path.join(SRC, "data"))}`);
  } else warn(`${id}: no data_csv`);
  return { ...e, web };
});

const validationSrc = path.join(SRC, "validation.json");
const hasValidation = existsSync(validationSrc);
if (hasValidation) {
  try {
    JSON.parse(readFileSync(validationSrc, "utf8"));
  } catch (e) {
    fail(`${validationSrc} is not valid JSON: ${e.message}`);
  }
}

const out = {
  schema: "research-lab-web/1",
  source_dir: rel(SRC),
  source_manifest_sha256: sha256(manifestPath),
  figures: outEntries,
};

log(`source      ${SRC}`);
log(`destination ${DEST}`);
log(`figures     ${outEntries.length} manifest entries, ${figFiles.length} figure files, ${dataFiles.length} data CSVs`);
log(`validation  ${hasValidation ? "validation.json present" : "none (figures will read 'not yet validated')"}`);
if (DRY) {
  log("dry run: nothing written");
  process.exit(0);
}

for (const sub of ["figures", "data"]) {
  rmSync(path.join(DEST, sub), { recursive: true, force: true });
  mkdirSync(path.join(DEST, sub), { recursive: true });
}
for (const f of figFiles) copyFileSync(path.join(SRC, "figures", f), path.join(DEST, "figures", f));
for (const f of dataFiles) copyFileSync(path.join(SRC, "data", f), path.join(DEST, "data", f));
if (hasValidation) copyFileSync(validationSrc, path.join(DEST, "validation.json"));
else rmSync(path.join(DEST, "validation.json"), { force: true });
writeFileSync(path.join(DEST, "manifest.json"), `${JSON.stringify(out, null, 2)}\n`);

log(`wrote ${rel(path.join(DEST, "manifest.json"))}${warnings.length ? ` with ${warnings.length} warning(s)` : ""}`);
