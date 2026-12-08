import { useId, useState } from "react";
import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { DataTable } from "@/pages/workspace/common/bits";
import { RawValue } from "@/pages/workspace/common/RawValue";
import { CiChart } from "./CiChart";
import { EXPLAIN } from "./explain";
import { REPORT_KNOWN, byTrack, isAblation, isPolicy, isScored, type ReportRow } from "./parse";
import { Term } from "@/components/Term";
import { Explain } from "./Term";
import { SplitBadge } from "./lab/badges";

const selectCls = "h-9 rounded-md border border-border-strong bg-surface px-2 text-sm focus-visible:outline-2 focus-visible:outline-ring";

function StatusCell({ r }: { r: ReportRow }) {
  return isScored(r) ? (
    <Badge variant="success" className="normal-case">
      {r.status}
    </Badge>
  ) : (
    <Badge variant="neutral" className="max-w-64 whitespace-normal normal-case" data-testid="row-status">
      {r.status}
    </Badge>
  );
}

function Extra({ r, source }: { r: ReportRow; source: string }) {
  const rest = Object.fromEntries(Object.entries(r.raw).filter(([k]) => !(REPORT_KNOWN as readonly string[]).includes(k)));
  if (!Object.keys(rest).length) return null;
  return (
    <details>
      <summary className="cursor-pointer text-2xs text-fg-muted focus-visible:outline-2 focus-visible:outline-ring">
        {Object.keys(rest).join(", ")}
      </summary>
      <div className="mt-1 min-w-72">
        <RawValue value={rest} source={source} />
      </div>
    </details>
  );
}

function rowSrc(r: ReportRow) {
  return `results/runs/_report/summary.json:${r.suite}/${r.split}/${r.model_id}`;
}

/** Track picker shared by the report-based tabs. */
function useTrack(rows: ReportRow[], pick?: (r: ReportRow) => boolean) {
  const groups = byTrack(pick ? rows.filter(pick) : rows);
  const keys = [...groups.keys()];
  const [sel, setSel] = useState<string | null>(null);
  const key = sel && groups.has(sel) ? sel : (keys[0] ?? null);
  return { groups, keys, key, setSel };
}

function TrackSelect({
  keys,
  value,
  onChange,
  label,
}: {
  keys: string[];
  value: string | null;
  onChange: (k: string) => void;
  label: string;
}) {
  const id = useId();
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Label htmlFor={id}>{label}</Label>
      <select id={id} className={selectCls} value={value ?? ""} onChange={(e) => onChange(e.target.value)}>
        {keys.map((k) => (
          <option key={k} value={k}>
            {k}
          </option>
        ))}
      </select>
    </div>
  );
}

/** CIB C-tracks from results/runs/_report/summary.json: every row, pending ones with their status verbatim. */
export function TracksTab({ rows }: { rows: ReportRow[] }) {
  const { groups, keys, key, setSel } = useTrack(rows);
  if (!rows.length)
    return (
      <EmptyState
        title="No CIB track report"
        reason="results/runs/_report/summary.json is missing or empty: no CriticalPath Interaction Benchmark run has been reported."
      />
    );
  const list = groups.get(key!) ?? [];
  const scored = list.filter((r) => isScored(r) && r.accuracy !== undefined);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <TrackSelect keys={keys} value={key} onChange={setSel} label="Track" />
        {list[0] && <SplitBadge split={list[0].split} />}
      </div>
      {scored.length === 0 && (
        <EmptyState
          title={`${key}: no scored row`}
          reason={<>Every row of this track is unscored. Statuses as recorded: {[...new Set(list.map((r) => r.status))].join("; ")}.</>}
        />
      )}
      <DataTable label={`${key} rows`}>
        <thead>
          <tr>
            <th scope="col">model_id</th>
            <th scope="col">kind</th>
            <th scope="col">status</th>
            <th scope="col">scored / items</th>
            <th scope="col">accuracy</th>
            <th scope="col">
              <Term id="wilson">Wilson 95%</Term>
            </th>
            <th scope="col">
              <Explain explain={EXPLAIN.cluster}>cluster 95%</Explain>
            </th>
            <th scope="col">runs</th>
            <th scope="col">other fields</th>
          </tr>
        </thead>
        <tbody>
          {list.map((r) => (
            <tr key={r.model_id} data-testid="track-row">
              <td>
                <code className="font-mono">{r.model_id}</code>
              </td>
              <td>{r.kind}</td>
              <td>
                <StatusCell r={r} />
              </td>
              <td className="whitespace-nowrap">
                <Num value={r.n_scored} unit="count" source={`${rowSrc(r)}.n_scored`} /> /{" "}
                <Num value={r.n_items} unit="count" source={`${rowSrc(r)}.n_items`} />
              </td>
              <td className="font-medium">
                {isScored(r) ? (
                  <Num value={r.accuracy} unit="prob" source={`${rowSrc(r)}.accuracy`} />
                ) : (
                  <span className="text-fg-subtle">pending</span>
                )}
              </td>
              <td className="whitespace-nowrap">
                {r.wilson_lo !== undefined ? (
                  <>
                    [<Num value={r.wilson_lo} unit="prob" source={`${rowSrc(r)}.wilson_lo`} />,{" "}
                    <Num value={r.wilson_hi} unit="prob" source={`${rowSrc(r)}.wilson_hi`} />]
                  </>
                ) : (
                  <span className="text-fg-subtle">none</span>
                )}
              </td>
              <td className="whitespace-nowrap">
                {r.cluster_lo !== undefined ? (
                  <>
                    [<Num value={r.cluster_lo} unit="prob" source={`${rowSrc(r)}.cluster_lo`} />,{" "}
                    <Num value={r.cluster_hi} unit="prob" source={`${rowSrc(r)}.cluster_hi`} />]
                  </>
                ) : (
                  <span className="text-fg-subtle">none</span>
                )}
              </td>
              <td>
                {r.runs.map((x) => (
                  <code key={x} className="block font-mono text-2xs">
                    {x}
                  </code>
                ))}
              </td>
              <td>
                <Extra r={r} source={rowSrc(r)} />
              </td>
            </tr>
          ))}
        </tbody>
      </DataTable>
      <CiChart
        title={`${key}: accuracy of scored rows with Wilson 95% interval`}
        unit="prob"
        domain={[0, 1]}
        points={scored.map((r) => ({
          label: r.model_id,
          value: r.accuracy!,
          lo: r.wilson_lo,
          hi: r.wilson_hi,
          source: `${rowSrc(r)}.accuracy`,
        }))}
      />
    </div>
  );
}

/** Decision regret of policies and baselines (rows that record `regret`), in USD vs the reference policy. */
export function RegretTab({ rows }: { rows: ReportRow[] }) {
  const { groups, keys, key, setSel } = useTrack(rows, (r) => !!r.regret);
  if (!keys.length)
    return (
      <EmptyState
        title="No regret recorded"
        reason="No row of results/runs/_report/summary.json records a `regret` field: the decision-policy tracks have not been run."
      />
    );
  const list = groups.get(key!) ?? [];
  return (
    <div className="flex flex-col gap-4">
      <p className="text-xs text-fg-muted">
        <Term id="regret">Regret</Term> per policy in modeled dollars (synthetic worlds, not money), with the cluster-bootstrap interval as recorded. Policies, baselines and ablations are
        named by their model_id.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <TrackSelect keys={keys} value={key} onChange={setSel} label="Track" />
        {list[0] && <SplitBadge split={list[0].split} />}
      </div>
      <DataTable label={`${key} regret`}>
        <thead>
          <tr>
            <th scope="col">model_id</th>
            <th scope="col">group</th>
            <th scope="col">regret mean (modeled $)</th>
            <th scope="col">95% interval</th>
            <th scope="col">accuracy</th>
            <th scope="col">regret_diff_vs_reference</th>
          </tr>
        </thead>
        <tbody>
          {list.map((r) => (
            <tr key={r.model_id} data-testid="regret-row">
              <td>
                <code className="font-mono">{r.model_id}</code>
              </td>
              <td>{isAblation(r) ? "ablation" : isPolicy(r) ? "policy / baseline" : r.kind}</td>
              <td className="font-medium">
                <Num value={r.regret?.mean} unit="usd" source={`${rowSrc(r)}.regret.mean`} />
              </td>
              <td className="whitespace-nowrap">
                [<Num value={r.regret?.lo} unit="usd" source={`${rowSrc(r)}.regret.lo`} />,{" "}
                <Num value={r.regret?.hi} unit="usd" source={`${rowSrc(r)}.regret.hi`} />]
              </td>
              <td>
                <Num value={r.accuracy} unit="prob" source={`${rowSrc(r)}.accuracy`} />
              </td>
              <td className="min-w-56">
                <RawValue value={r.raw.regret_diff_vs_reference ?? null} source={`${rowSrc(r)}.regret_diff_vs_reference`} depth={1} />
              </td>
            </tr>
          ))}
        </tbody>
      </DataTable>
      <CiChart
        title={`${key}: mean regret (modeled $) with its recorded 95% interval`}
        unit="usd"
        domain={[0, "auto"]}
        ciLabel="95%"
        points={list
          .filter((r) => r.regret?.mean !== undefined)
          .map((r) => ({
            label: r.model_id,
            value: r.regret!.mean!,
            lo: r.regret!.lo,
            hi: r.regret!.hi,
            source: `${rowSrc(r)}.regret.mean`,
          }))}
      />
    </div>
  );
}

/** Ablations: CriticalPath with one component removed, compared with the full system on the same items. */
export function AblationsTab({ rows }: { rows: ReportRow[] }) {
  const abl = rows.filter(isAblation);
  if (!abl.length)
    return (
      <EmptyState
        title="No ablations recorded"
        reason="No row of results/runs/_report/summary.json has a model_id starting with “ablation-”."
      />
    );
  return (
    <DataTable label="Ablations">
      <thead>
        <tr>
          <th scope="col">track</th>
          <th scope="col">model_id</th>
          <th scope="col">status</th>
          <th scope="col">accuracy</th>
          <th scope="col">
            <Explain explain={EXPLAIN.diff}>diff vs reference</Explain>
          </th>
          <th scope="col">
            <Explain explain={EXPLAIN.mcnemar}>McNemar</Explain>
          </th>
          <th scope="col">regret mean (modeled $)</th>
        </tr>
      </thead>
      <tbody>
        {abl.map((r) => {
          const mc = r.raw.mcnemar_vs_reference as { p_value?: number; method?: string } | undefined;
          return (
            <tr key={`${r.suite}/${r.split}/${r.model_id}`} data-testid="ablation-row">
              <td className="whitespace-nowrap">
                {r.suite} · {r.split}
              </td>
              <td>
                <code className="font-mono">{r.model_id}</code>
              </td>
              <td>
                <StatusCell r={r} />
              </td>
              <td>
                <Num value={r.accuracy} unit="prob" source={`${rowSrc(r)}.accuracy`} />
              </td>
              <td className="whitespace-nowrap">
                {r.diff ? (
                  <>
                    <Num value={r.diff.diff} unit="ratio" source={`${rowSrc(r)}.diff_vs_reference.diff`} /> [
                    <Num value={r.diff.lo} unit="ratio" source={`${rowSrc(r)}.diff_vs_reference.lo`} />,{" "}
                    <Num value={r.diff.hi} unit="ratio" source={`${rowSrc(r)}.diff_vs_reference.hi`} />] vs {r.diff.reference}
                  </>
                ) : (
                  <span className="text-fg-subtle">not recorded</span>
                )}
              </td>
              <td className="whitespace-nowrap">
                {mc ? (
                  <>
                    p = <Num value={mc.p_value} unit="none" source={`${rowSrc(r)}.mcnemar_vs_reference.p_value`} />{" "}
                    <span className="text-fg-muted">({mc.method})</span>
                  </>
                ) : (
                  <span className="text-fg-subtle">not recorded</span>
                )}
              </td>
              <td>
                <Num value={r.regret?.mean} unit="usd" source={`${rowSrc(r)}.regret.mean`} />
              </td>
            </tr>
          );
        })}
      </tbody>
    </DataTable>
  );
}

/** Cost and latency where the records have them (estimated costs are flagged as the records flag them). */
export function CostTab({ rows, publicCosts }: { rows: ReportRow[]; publicCosts: { file: string; usd: number | undefined }[] }) {
  const withCost = rows.filter((r) => r.cost_usd_total !== undefined || r.latency_ms_mean !== undefined);
  return (
    <div className="flex flex-col gap-4">
      {publicCosts.length > 0 && (
        <DataTable label="Public benchmark inference cost">
          <thead>
            <tr>
              <th scope="col">file</th>
              <th scope="col">inference_cost_usd (as recorded; engine pipelines, local CPU)</th>
            </tr>
          </thead>
          <tbody>
            {publicCosts.map((c) => (
              <tr key={c.file}>
                <td>
                  <code className="font-mono">{c.file}</code>
                </td>
                <td>
                  <Num value={c.usd} unit="usd" source={`${c.file}:inference_cost_usd`} />
                </td>
              </tr>
            ))}
          </tbody>
        </DataTable>
      )}
      {withCost.length === 0 ? (
        <EmptyState
          title="No cost or latency recorded"
          reason="No report row has cost_usd_total or latency fields: unscored rows do not record them."
        />
      ) : (
        <DataTable label="Cost and latency per row">
          <thead>
            <tr>
              <th scope="col">track (suite · split)</th>
              <th scope="col">model_id</th>
              <th scope="col">cost_usd_total (as recorded; not money spent)</th>
              <th scope="col">latency mean</th>
              <th scope="col">p50</th>
              <th scope="col">p90</th>
            </tr>
          </thead>
          <tbody>
            {withCost.map((r) => (
              <tr key={`${r.suite}/${r.split}/${r.model_id}`} data-testid="cost-row">
                <td className="whitespace-nowrap">
                  {r.suite} · {r.split}
                </td>
                <td>
                  <code className="font-mono">{r.model_id}</code>
                </td>
                <td>
                  <Num value={r.cost_usd_total} unit="usd" source={`${rowSrc(r)}.cost_usd_total`} digits={4} />
                  {r.cost_estimated && (
                    <Badge variant="neutral" className="ml-1 normal-case">
                      estimated
                    </Badge>
                  )}
                </td>
                <td>
                  <Num value={r.latency_ms_mean} unit="none" source={`${rowSrc(r)}.latency_ms_mean`} /> ms
                </td>
                <td>
                  <Num value={r.latency_ms_p50} unit="none" source={`${rowSrc(r)}.latency_ms_p50`} /> ms
                </td>
                <td>
                  <Num value={r.latency_ms_p90} unit="none" source={`${rowSrc(r)}.latency_ms_p90`} /> ms
                </td>
              </tr>
            ))}
          </tbody>
        </DataTable>
      )}
    </div>
  );
}
