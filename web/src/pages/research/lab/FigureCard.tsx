import { Database, Download, FileWarning } from "lucide-react";
import { useState } from "react";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { cn } from "@/lib/utils";
import { SplitBadges, ValidationBadge } from "./badges";
import { summarise, type DataRow } from "./csv";
import { useFigureCsv } from "./data";
import { DataRowsTable } from "./DataRowsTable";
import { fmt } from "./present";
import { EstimateChart } from "./EstimateChart";
import { OutcomeStack } from "./OutcomeStack";
import { researchUrl, sortSplits, type FigureEntry, type FigureValidation } from "./schema";

type View = "figure" | "interactive" | "table";

/** Figures whose interactive twin is the default view (the brief asks for these to be explored, not just read). */
const INTERACTIVE_FIRST = new Set(["F01", "F08"]);
const isStack = (e: FigureEntry) => e.id === "F08" || /outcome stack/i.test(e.title);

function StaticFigure({ entry }: { entry: FigureEntry }) {
  const candidates = [entry.web.svg, entry.web.png].filter((x): x is string => !!x);
  const [i, setI] = useState(0);
  if (i >= candidates.length)
    return (
      <EmptyState
        title="Figure file missing"
        reason={
          candidates.length
            ? `None of ${candidates.map((c) => `research/${c}`).join(", ")} could be loaded. Run npm run sync:research after the figures are generated.`
            : "The manifest lists no SVG or PNG for this figure."
        }
      />
    );
  return (
    // Static figures are print-style (light paper) by design; in dark mode they sit on a paper card.
    <div className="rounded-md border border-border bg-white p-2">
      <img
        src={researchUrl(candidates[i])}
        alt={`${entry.id}: ${entry.title}. Static figure; the data table view lists every plotted number.`}
        className="mx-auto block h-auto max-w-full"
        loading="lazy"
        onError={() => setI((k) => k + 1)}
        data-testid="figure-img"
      />
    </div>
  );
}

function ViewToggle({ value, onChange, options }: { value: View; onChange: (v: View) => void; options: { v: View; label: string }[] }) {
  return (
    <div role="group" aria-label="Figure view" className="inline-flex rounded-md border border-border-strong p-0.5">
      {options.map((o) => (
        <button
          key={o.v}
          type="button"
          aria-pressed={value === o.v}
          onClick={() => onChange(o.v)}
          className={cn(
            "rounded-sm px-2.5 py-1 text-xs text-fg-muted hover:text-fg focus-visible:outline-2 focus-visible:outline-ring",
            value === o.v && "bg-surface-2 font-medium text-fg",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function Meta({ entry, rows }: { entry: FigureEntry; rows: DataRow[] | undefined }) {
  const s = rows ? summarise(rows) : undefined;
  const sources = [...new Set([...(s?.sources ?? []), ...entry.sources.map((x) => x.path)])];
  const sha = new Map(entry.sources.map((x) => [x.path, x.sha256]));
  return (
    <dl className="grid gap-x-4 gap-y-1.5 text-xs sm:grid-cols-[max-content_1fr]">
      {s && (
        <>
          <dt className="text-fg-subtle">n</dt>
          <dd data-testid="figure-n">
            {s.nMin === undefined
              ? "not stated in the data rows"
              : s.nMin === s.nMax
                ? `n = ${fmt(s.nMin)} per estimate`
                : `n = ${fmt(s.nMin)} to ${fmt(s.nMax)} (per row; see the table)`}
            {s.notRun > 0 && <span className="text-fg-muted"> · {s.notRun} row(s) not run</span>}
          </dd>
          <dt className="text-fg-subtle">Metric</dt>
          <dd>{s.metrics.join("; ") || "not stated"}</dd>
          <dt className="text-fg-subtle">Interval</dt>
          <dd>{s.ciMethods.join("; ") || "none (no interval supported for these values)"}</dd>
        </>
      )}
      {entry.definition && (
        <>
          <dt className="text-fg-subtle">Definition</dt>
          <dd>{entry.definition}</dd>
        </>
      )}
      {entry.notes.length > 0 && (
        <>
          <dt className="text-fg-subtle">Notes</dt>
          <dd>
            <ul className="flex flex-col gap-0.5">
              {entry.notes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          </dd>
        </>
      )}
      <dt className="text-fg-subtle">Sources</dt>
      <dd>
        {sources.length === 0 ? (
          <span className="text-danger">no source ids recorded</span>
        ) : (
          <details>
            <summary className="cursor-pointer text-fg-muted focus-visible:outline-2 focus-visible:outline-ring">
              {sources.length} source{sources.length === 1 ? "" : "s"} (run ids and files)
            </summary>
            <ul className="mt-1 flex flex-col gap-0.5 font-mono text-2xs break-all" data-testid="figure-sources">
              {sources.map((p) => (
                <li key={p}>
                  {p}
                  {sha.get(p) && <span className="text-fg-subtle"> · sha256 {sha.get(p)!.slice(0, 12)}…</span>}
                </li>
              ))}
            </ul>
          </details>
        )}
      </dd>
      {(entry.script || entry.gitCommit || entry.generatedAt) && (
        <>
          <dt className="text-fg-subtle">Generated</dt>
          <dd className="text-fg-muted">
            {entry.script && <code className="font-mono text-2xs">{entry.script}</code>}
            {entry.gitCommit && <> at commit <code className="font-mono text-2xs">{entry.gitCommit.slice(0, 10)}</code></>}
            {entry.generatedAt && <> · {entry.generatedAt}</>}
          </dd>
        </>
      )}
    </dl>
  );
}

function Links({ entry }: { entry: FigureEntry }) {
  const link = (rel: string | undefined, label: string, icon = Download) => {
    if (!rel) return null;
    const Icon = icon;
    return (
      <a
        key={label}
        href={researchUrl(rel)}
        download
        className="inline-flex items-center gap-1 rounded-md border border-border-strong px-2 py-1 text-xs text-fg-muted hover:bg-surface-2 hover:text-fg focus-visible:outline-2 focus-visible:outline-ring"
        aria-label={`${entry.id} ${label}`}
      >
        <Icon className="size-3.5" aria-hidden />
        {label}
      </a>
    );
  };
  return (
    <div className="flex flex-wrap items-center gap-1.5" data-testid="figure-links">
      {link(entry.web.csv, "data (CSV)", Database)}
      {link(entry.web.png, "PNG")}
      {link(entry.web.svg, "SVG")}
      {link(entry.web.pdf, "PDF")}
    </div>
  );
}

/**
 * One manifest figure: the static publication figure (SVG, PNG fallback), its split and validation badges, the facts
 * read from its data CSV (n, metric, interval, sources), an interactive twin drawn from the same CSV, the table view,
 * and download links. Nothing here is typed in by hand.
 */
export function FigureCard({ entry, validation }: { entry: FigureEntry; validation: FigureValidation }) {
  const csv = useFigureCsv(entry.web.csv);
  const rows = csv.data?.rows;
  const hasRows = !!rows && rows.length > 0;
  const hasImage = !!(entry.web.svg || entry.web.png);
  const [viewSel, setView] = useState<View | null>(null);
  // No image: open on the data (or on why it is missing) rather than on an empty frame.
  const preferred: View = hasRows && (INTERACTIVE_FIRST.has(entry.id) || !hasImage) ? "interactive" : hasImage ? "figure" : "table";
  const view = viewSel ?? preferred;
  const splits = sortSplits([...entry.splitLabels, ...(rows ?? []).map((r) => r.split)]);
  const csvPath = entry.web.csv ? `research/${entry.web.csv}` : "";

  const options: { v: View; label: string }[] = [
    { v: "figure", label: "Figure" },
    ...(hasRows ? [{ v: "interactive" as View, label: "Interactive" }] : []),
    { v: "table", label: "Data table" },
  ];

  const dataState = !entry.web.csv ? (
    <EmptyState title="No data file" reason="The manifest lists no data_csv for this figure, so its numbers cannot be shown or checked." />
  ) : csv.isLoading ? (
    <LoadingState label={`Loading ${csvPath}`} />
  ) : csv.isError ? (
    <ErrorState error={csv.error} onRetry={() => void csv.refetch()} />
  ) : csv.data === null ? (
    <EmptyState title="Data file missing" reason={`${csvPath} is not in this build. Run npm run sync:research.`} />
  ) : csv.data && csv.data.missing.length > 0 ? (
    <div role="alert" className="flex items-start gap-2 rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-xs">
      <FileWarning className="mt-0.5 size-4 shrink-0 text-danger" aria-hidden />
      <span>
        <code className="font-mono">{csvPath}</code> does not follow the data contract: missing column(s) {csv.data.missing.join(", ")}.
      </span>
    </div>
  ) : null;

  return (
    <article
      id={`fig-${entry.id}`}
      className="flex scroll-mt-20 flex-col gap-3 rounded-lg border border-border bg-surface p-4"
      data-testid="figure-card"
      data-figure={entry.id}
      aria-labelledby={`fig-${entry.id}-title`}
    >
      <header className="flex flex-col gap-1.5">
        <div className="flex flex-wrap items-baseline gap-2">
          <span className="rounded-sm bg-surface-2 px-1.5 py-0.5 font-mono text-2xs text-fg-muted">{entry.id}</span>
          <h3 id={`fig-${entry.id}-title`} className="min-w-0 flex-1 text-sm font-semibold">
            {entry.title}
          </h3>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <SplitBadges splits={splits} />
          <ValidationBadge v={validation} />
        </div>
      </header>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <ViewToggle value={view} onChange={setView} options={options} />
        <Links entry={entry} />
      </div>
      <div className="min-w-0">
        {view === "figure" ? (
          <StaticFigure entry={entry} />
        ) : dataState ? (
          dataState
        ) : view === "table" ? (
          <DataRowsTable rows={rows ?? []} caption={`${entry.id} data rows`} />
        ) : hasRows && isStack(entry) ? (
          <OutcomeStack rows={rows!} csvPath={csvPath} />
        ) : hasRows ? (
          <EstimateChart rows={rows!} csvPath={csvPath} />
        ) : (
          <EmptyState title="No data rows" reason={`${csvPath} has a header but no rows.`} />
        )}
      </div>
      <Meta entry={entry} rows={rows} />
    </article>
  );
}

/** A figure the brief plans but the manifest does not (yet) contain: said plainly, nothing drawn in its place. */
export function MissingFigure({ id, title }: { id: string; title: string }) {
  return (
    <article
      id={`fig-${id}`}
      className="flex scroll-mt-20 flex-col gap-1 rounded-lg border border-dashed border-border-strong bg-surface-2/40 p-4"
      data-testid="figure-missing"
      data-figure={id}
    >
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="rounded-sm bg-surface-2 px-1.5 py-0.5 font-mono text-2xs text-fg-muted">{id}</span>
        <h3 className="text-sm font-semibold text-fg-muted">{title}</h3>
      </div>
      <p className="text-xs text-fg-muted">
        Not generated yet: research/manifest.json has no entry for {id}. Nothing is shown in its place.
      </p>
    </article>
  );
}
