import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { DataTable } from "@/pages/workspace/common/bits";
import { RawValue } from "@/pages/workspace/common/RawValue";
import { CiChart } from "./CiChart";
import { findScores, isObj, recordArrays, stringFields, type FileRecord } from "./parse";
import { EXPLAIN } from "./explain";
import { Term } from "./Term";

function PublicFile({ f }: { f: FileRecord }) {
  if (f.error || !isObj(f.content)) {
    return (
      <div role="alert" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-xs">
        <code className="font-mono">{f.file}</code> could not be read: {f.error ?? "content is not a JSON object"}
      </div>
    );
  }
  const scores = findScores(f.content);
  const strings = stringFields(f.content);
  const recs = recordArrays(f.content);
  const other = Object.fromEntries(Object.entries(f.content).filter(([k, v]) => typeof v !== "string" && !k.startsWith("records")));
  const title = strings.find(([k]) => k === "benchmark")?.[1] ?? f.file;
  return (
    <article className="flex flex-col gap-3 rounded-md border border-border px-4 py-3" data-testid="public-file">
      <div className="flex flex-col gap-0.5">
        <h3 className="text-sm font-semibold">{title}</h3>
        <code className="font-mono text-2xs text-fg-muted">{f.file}</code>
      </div>
      <dl className="grid gap-x-3 gap-y-1 text-xs sm:grid-cols-[max-content_1fr]">
        {strings
          .filter(([k]) => k !== "benchmark")
          .map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="font-mono text-2xs text-fg-muted">{k}</dt>
              <dd className="break-words">{v}</dd>
            </div>
          ))}
      </dl>
      {scores.length === 0 ? (
        <EmptyState
          title="No scored proportion in this file"
          reason="It has no {accuracy, wilson95} object; its fields are shown raw below."
        />
      ) : (
        <>
          <DataTable label={`${title} scores`}>
            <thead>
              <tr>
                <th scope="col">Record path</th>
                <th scope="col">k / n</th>
                <th scope="col">accuracy</th>
                <th scope="col">
                  <Term explain={EXPLAIN.wilson}>wilson95</Term>
                </th>
              </tr>
            </thead>
            <tbody>
              {scores.map((s) => (
                <tr key={s.path} data-testid="score-row">
                  <td>
                    <code className="font-mono">{s.path}</code>
                  </td>
                  <td>
                    <Num value={s.k} unit="count" source={`${f.file}:${s.path}.k`} /> /{" "}
                    <Num value={s.n} unit="count" source={`${f.file}:${s.path}.n`} />
                  </td>
                  <td className="font-medium">
                    <Num value={s.accuracy} unit="prob" source={`${f.file}:${s.path}.accuracy`} />
                  </td>
                  <td>
                    [<Num value={s.lo} unit="prob" source={`${f.file}:${s.path}.wilson95[0]`} />,{" "}
                    <Num value={s.hi} unit="prob" source={`${f.file}:${s.path}.wilson95[1]`} />]
                  </td>
                </tr>
              ))}
            </tbody>
          </DataTable>
          <CiChart
            title={`${title}: accuracy with Wilson 95% interval`}
            unit="prob"
            domain={[0, 1]}
            points={scores.map((s) => ({ label: s.path, value: s.accuracy, lo: s.lo, hi: s.hi, source: `${f.file}:${s.path}` }))}
          />
        </>
      )}
      {recs.length > 0 && (
        <p className="text-xs text-fg-muted">
          Per-item records in the file (not listed here):{" "}
          {recs.map(([k, n]) => (
            <Badge key={k} variant="neutral" className="mr-1 normal-case">
              {k}: <Num value={n} unit="count" source={`${f.file}:${k}.length`} />
            </Badge>
          ))}
        </p>
      )}
      <details className="rounded-md border border-border bg-surface-2/40 px-3 py-2">
        <summary className="cursor-pointer text-xs font-medium text-fg-muted focus-visible:outline-2 focus-visible:outline-ring">
          All other fields of the record (raw)
        </summary>
        <div className="mt-2">
          <RawValue value={other} source={f.file} />
        </div>
      </details>
    </article>
  );
}

/** Public benchmark result files (results/public/*.json), as committed. */
export function PublicTab({ files }: { files: FileRecord[] }) {
  if (!files.length)
    return (
      <EmptyState
        title="No public benchmark results"
        reason="results/public/ has no JSON result file: no public benchmark has been run and committed yet."
      />
    );
  return (
    <div className="flex flex-col gap-4">
      {files.map((f) => (
        <PublicFile key={f.file} f={f} />
      ))}
    </div>
  );
}
