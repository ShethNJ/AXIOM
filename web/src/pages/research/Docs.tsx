import { EmptyState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Num } from "@/components/Num";
import { DataTable } from "@/pages/workspace/common/bits";
import { RawValue } from "@/pages/workspace/common/RawValue";
import { Markdown } from "./Markdown";
import { isObj, mdSections, type BenchmarksOut, type DocText, type FileRecord } from "./parse";

/** PLAN.md (fixed before any model call) and its amendments / deviations, verbatim. */
export function PlanTab({ plan }: { plan: FileRecord | null | undefined }) {
  if (!plan || !plan.text)
    return <EmptyState title="No run plan" reason="results/cli_runs/PLAN.md is missing: the model-row runs have no committed plan." />;
  const sections = mdSections(plan.text);
  const amendments = sections.filter((s) => /amendment|deviation/i.test(s.title));
  return (
    <div className="flex flex-col gap-4">
      <code className="font-mono text-2xs text-fg-muted">{plan.file}</code>
      <section aria-label="Amendments and deviations" className="flex flex-col gap-3">
        <h3 className="text-sm font-semibold">Amendments and deviations ({amendments.length})</h3>
        {amendments.length === 0 ? (
          <EmptyState title="No amendments" reason="PLAN.md has no amendment or deviation section." />
        ) : (
          amendments.map((s) => (
            <article key={s.title} className="rounded-md border border-border px-4 py-3" data-testid="amendment">
              <h4 className="mb-1 text-sm font-semibold">{s.title}</h4>
              <Markdown text={s.body} label={s.title} />
            </article>
          ))
        )}
      </section>
      <details className="rounded-md border border-border px-4 py-3">
        <summary className="cursor-pointer text-sm font-medium focus-visible:outline-2 focus-visible:outline-ring">Full PLAN.md</summary>
        <div className="mt-3">
          <Markdown text={plan.text} label="PLAN.md" />
        </div>
      </details>
    </div>
  );
}

function Doc({ d }: { d: DocText }) {
  if (d.missing || !d.text) return <EmptyState title={`${d.file} is missing`} reason="The file is not in the repository at this commit." />;
  return (
    <details open className="rounded-md border border-border px-4 py-3">
      <summary className="cursor-pointer text-sm font-medium focus-visible:outline-2 focus-visible:outline-ring">{d.file}</summary>
      <div className="mt-3">
        <Markdown text={d.text} label={d.file} />
      </div>
    </details>
  );
}

export function LimitationsTab({ limitations, benchmarks }: { limitations: DocText; benchmarks: DocText }) {
  return (
    <div className="flex flex-col gap-4">
      <Doc d={limitations} />
      <Doc d={benchmarks} />
    </div>
  );
}

/** Run directories under results/runs with their manifests (exact model ids, effort, outcomes), plus the report files. */
export function RunsTab({ data }: { data: BenchmarksOut }) {
  const rep = data.runs_report;
  return (
    <div className="flex flex-col gap-4">
      {data.runs.length === 0 ? (
        <EmptyState title="No runs" reason="results/runs/ has no run directory." />
      ) : (
        <DataTable label="Runs">
          <thead>
            <tr>
              <th scope="col">run_id</th>
              <th scope="col">suite / split</th>
              <th scope="col">models (api_model_id · effort)</th>
              <th scope="col">records</th>
              <th scope="col">manifest (raw)</th>
            </tr>
          </thead>
          <tbody>
            {data.runs.map((r) => {
              const m = isObj(r.manifest?.content) ? (r.manifest!.content as Record<string, unknown>) : undefined;
              const models = m && isObj(m.models) ? (m.models as Record<string, Record<string, unknown>>) : {};
              return (
                <tr key={r.run_id} data-testid="run-row">
                  <td>
                    <code className="font-mono">{r.run_id}</code>
                    <div className="font-mono text-2xs text-fg-muted">{r.dir}</div>
                  </td>
                  <td className="whitespace-nowrap">
                    {String(m?.suite ?? "")} · {String(m?.split ?? "")}
                    {m?.dry_run === true && (
                      <Badge variant="neutral" className="ml-1 normal-case">
                        dry run
                      </Badge>
                    )}
                  </td>
                  <td>
                    {Object.entries(models).map(([id, v]) => (
                      <div key={id} className="whitespace-nowrap">
                        <code className="font-mono">{id}</code>
                        <span className="text-fg-muted">
                          {" "}
                          {v.api_model_id ? `· ${String(v.api_model_id)}` : `· ${String(v.kind ?? "")}`}
                          {isObj(v.reasoning) && v.reasoning.effort ? ` · effort ${String(v.reasoning.effort)}` : ""}
                        </span>
                      </div>
                    ))}
                    {r.manifest?.error && <span className="text-danger">manifest unreadable: {r.manifest.error}</span>}
                    {!r.manifest && <span className="text-fg-subtle">no manifest.json</span>}
                  </td>
                  <td>
                    {r.records_file ? (
                      <>
                        <code className="font-mono text-2xs">{r.records_file}</code>
                        <div className="text-fg-muted">
                          <Num value={r.records_bytes} unit="count" source={`${r.dir}.records_bytes`} /> bytes
                        </div>
                      </>
                    ) : (
                      <span className="text-fg-subtle">no records.jsonl</span>
                    )}
                  </td>
                  <td className="min-w-64">
                    <details>
                      <summary className="cursor-pointer text-2xs text-fg-muted focus-visible:outline-2 focus-visible:outline-ring">
                        manifest.json
                      </summary>
                      <RawValue value={r.manifest?.content ?? null} source={`${r.dir}/manifest.json`} />
                    </details>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </DataTable>
      )}
      {rep?.leaderboard?.text && (
        <details className="rounded-md border border-border px-4 py-3">
          <summary className="cursor-pointer text-sm font-medium focus-visible:outline-2 focus-visible:outline-ring">
            {rep.leaderboard.file} (generated from saved records)
          </summary>
          <div className="mt-3">
            <Markdown text={rep.leaderboard.text} label="Leaderboard" />
          </div>
        </details>
      )}
      {rep?.figures && rep.figures.length > 0 && (
        <div className="text-xs text-fg-muted">
          Figures committed with the report (files in the repository; the API does not serve images):
          <ul className="mt-1 list-disc pl-5 font-mono text-2xs">
            {rep.figures.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
