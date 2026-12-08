import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { DataTable } from "@/pages/workspace/common/bits";
import { UnknownFields } from "@/pages/workspace/common/RawValue";
import { CiChart } from "./CiChart";
import { Markdown } from "./Markdown";
import { CLI_KNOWN, POSTHOC_KEY, cliRows, mdSections, mdTables, plannedWithoutRows, type BenchmarksOut, type CliRow } from "./parse";
import { EXPLAIN } from "./explain";
import { Term } from "@/components/Term";
import { Explain } from "./Term";
import { SplitBadge } from "./lab/badges";

function Pct({ v, source }: { v: number | undefined; source: string }) {
  return (
    <>
      <Num value={v} unit="none" source={source} />
      {v !== undefined && "%"}
    </>
  );
}

function Ci({ ci, source }: { ci: [number, number] | undefined; source: string }) {
  if (!ci) return <span className="text-fg-subtle">not recorded</span>;
  return (
    <span className="whitespace-nowrap">
      [<Pct v={ci[0]} source={`${source}[0]`} />, <Pct v={ci[1]} source={`${source}[1]`} />]
    </span>
  );
}

function SuiteTable({ suite, rows }: { suite: string; rows: CliRow[] }) {
  const anyPosthoc = rows.some((r) => r.posthoc);
  return (
    <section className="flex flex-col gap-3" aria-label={`Suite ${suite}`}>
      <h3 className="flex flex-wrap items-center gap-2 text-sm font-semibold">
        <span>
          Suite <code className="font-mono">{suite}</code>
        </span>
        {/* PLAN.md: model rows answer a held-out sample (results/cli_runs/sample.json) unless the record states its split. */}
        {[...new Set(rows.map((r) => (typeof r.raw.split === "string" ? r.raw.split : "held-out sample")))].map((s) => (
          <SplitBadge key={s} split={s} />
        ))}
      </h3>
      <DataTable label={`Model rows for ${suite}`}>
        <thead>
          <tr>
            <th scope="col">Row (record key)</th>
            <th scope="col">model (verbatim)</th>
            <th scope="col">attempted / planned</th>
            <th scope="col">correct</th>
            <th scope="col">
              official: <code className="font-mono">pct</code>
            </th>
            <th scope="col">
              <Term id="wilson">wilson95</Term>
            </th>
            {anyPosthoc && (
              <th scope="col">
                <Explain explain={EXPLAIN.posthoc}>post hoc</Explain>: <code className="font-mono">{POSTHOC_KEY}</code>
              </th>
            )}
            <th scope="col">file</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key} data-testid="cli-row">
              <td>
                <code className="font-mono">{r.key}</code>
              </td>
              <td className="min-w-48">{r.model ?? <span className="text-fg-subtle">not recorded</span>}</td>
              <td className="whitespace-nowrap">
                <Num value={r.n_attempted} unit="count" source={`${r.file}:${r.key}.n_attempted`} /> /{" "}
                <Num value={r.n_planned} unit="count" source={`${r.file}:${r.key}.n_planned`} />
              </td>
              <td>
                <Num value={r.correct} unit="count" source={`${r.file}:${r.key}.correct`} />
              </td>
              <td className="font-semibold">
                <Pct v={r.pct} source={`${r.file}:${r.key}.pct`} />
              </td>
              <td>
                <Ci ci={r.wilson95} source={`${r.file}:${r.key}.wilson95`} />
              </td>
              {anyPosthoc && (
                <td className="min-w-56" data-testid="posthoc-cell">
                  {r.posthoc ? (
                    <div className="flex flex-col gap-0.5">
                      <span>
                        <Badge variant="neutral" className="mr-1 normal-case">
                          post hoc
                        </Badge>
                        <Pct v={r.posthoc.pct} source={`${r.file}:${r.key}.${POSTHOC_KEY}.pct`} />{" "}
                        <Ci ci={r.posthoc.wilson95} source={`${r.file}:${r.key}.${POSTHOC_KEY}.wilson95`} />
                      </span>
                      {r.posthoc.rule && <span className="text-2xs text-fg-muted">rule: {r.posthoc.rule}</span>}
                    </div>
                  ) : (
                    <span className="text-fg-subtle">no post-hoc column for this row</span>
                  )}
                </td>
              )}
              <td>
                <code className="font-mono text-2xs">{r.file}</code>
              </td>
            </tr>
          ))}
        </tbody>
      </DataTable>
      {rows.map((r) => (
        <UnknownFields key={r.key} obj={r.raw} known={CLI_KNOWN} source={`${r.file}:${r.key}`} title={`${r.key}: other recorded fields`} />
      ))}
      <div className="grid gap-4 xl:grid-cols-2">
        <CiChart
          title={`${suite}: official pct with Wilson 95% interval`}
          unit="none"
          domain={[0, 100]}
          points={rows
            .filter((r) => r.pct !== undefined)
            .map((r) => ({ label: r.key, value: r.pct!, lo: r.wilson95?.[0], hi: r.wilson95?.[1], source: `${r.file}:${r.key}.pct` }))}
        />
        {anyPosthoc && (
          <CiChart
            title={`${suite}: post hoc ${POSTHOC_KEY}.pct (diagnostic, not the headline)`}
            unit="none"
            domain={[0, 100]}
            points={rows
              .filter((r) => r.posthoc?.pct !== undefined)
              .map((r) => ({
                label: r.key,
                value: r.posthoc!.pct!,
                lo: r.posthoc!.wilson95?.[0],
                hi: r.posthoc!.wilson95?.[1],
                source: `${r.file}:${r.key}.${POSTHOC_KEY}.pct`,
              }))}
          />
        )}
      </div>
    </section>
  );
}

/** Model rows run through vendor CLIs / subagents (results/cli_runs/summary*.json + PLAN.md). */
export function CliTab({ data }: { data: BenchmarksOut }) {
  const { rows, unreadable } = cliRows(data.cli_runs?.summaries);
  const planText = data.cli_runs?.plan?.text ?? null;
  const systems = planText ? mdSections(planText).find((s) => /systems/i.test(s.title)) : undefined;
  const systemsTable = systems ? mdTables(systems.body)[0] : undefined;
  const pending = plannedWithoutRows(planText, rows);
  const suites = [...new Set(rows.map((r) => r.suite ?? "(no suite)"))];
  return (
    <div className="flex flex-col gap-5">
      {systemsTable && (
        <section className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold">Systems: exact model ids, effort and transport (PLAN.md, “{systems!.title}”)</h3>
          <Markdown
            text={systems!.body
              .split(/\r?\n/)
              .filter((l) => l.trim().startsWith("|"))
              .join("\n")}
            label="Systems table"
          />
        </section>
      )}
      {unreadable.map((f) => (
        <div key={f.file} role="alert" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-xs">
          <code className="font-mono">{f.file}</code> could not be read: {f.error ?? "not a JSON object"}
        </div>
      ))}
      {rows.length === 0 ? (
        <EmptyState
          title="No model rows recorded"
          reason="results/cli_runs/ has no summary*.json with model rows: the vendor-CLI runs have not been scored yet."
        />
      ) : (
        suites.map((s) => <SuiteTable key={s} suite={s} rows={rows.filter((r) => (r.suite ?? "(no suite)") === s)} />)
      )}
      <section className="flex flex-col gap-2" aria-label="Planned rows without results">
        <h3 className="text-sm font-semibold">Planned in PLAN.md, no recorded row yet</h3>
        {pending.length === 0 ? (
          <p className="text-xs text-fg-muted">Every tagged row planned in PLAN.md has a row in the summary files.</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {pending.map((p) => (
              <li key={p.tag} data-testid="planned-pending">
                <EmptyState
                  title={`${p.tag}: not in results/cli_runs/summary*.json`}
                  reason={
                    <>
                      Planned in PLAN.md “{p.section}” (
                      {p.header
                        .slice(1)
                        .map((h, i) => `${h}: ${p.row[i + 1] ?? ""}`)
                        .join("; ")}
                      ). No scored row has been committed for it, so nothing is shown as a score. See the amendments for its status.
                    </>
                  }
                />
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
