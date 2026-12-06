import { useId, useMemo, useState } from "react";
import type { EvidenceClaim, EvidenceResult, Fact } from "@/api/types";
import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { DataTable } from "@/pages/workspace/common/bits";
import { RawValue } from "@/pages/workspace/common/RawValue";
import type { Focus } from "./DocumentText";
import { QuoteLink } from "./QuoteLink";

function matches(q: string, ...xs: unknown[]) {
  if (!q) return true;
  const s = q.toLowerCase();
  return xs.some((x) => (typeof x === "string" ? x : JSON.stringify(x ?? "")).toLowerCase().includes(s));
}

export function ClaimsTable({
  claims,
  onOpen,
  source,
  label = "Extracted claims",
}: {
  claims: EvidenceClaim[];
  onOpen: (f: Focus) => void;
  source: string;
  label?: string;
}) {
  if (!claims.length) return <EmptyState title="No claims" reason="The evidence compiler extracted no claim from these documents." />;
  return (
    <DataTable label={label}>
      <thead>
        <tr>
          <th scope="col">Subject · attribute</th>
          <th scope="col">Value</th>
          <th scope="col">Role / authority</th>
          <th scope="col">Confidence</th>
          <th scope="col">Quote</th>
        </tr>
      </thead>
      <tbody>
        {claims.map((c, i) => (
          <tr key={c.id} data-testid="claim-row">
            <td>
              <div className="font-medium">{c.subject || <span className="text-fg-subtle">no subject</span>}</div>
              <code className="font-mono text-2xs text-fg-muted">{c.attribute}</code>
              {(c.flags ?? []).map((f) => (
                <Badge key={f} variant="neutral" className="ml-1 normal-case">
                  {f}
                </Badge>
              ))}
            </td>
            <td className="min-w-40">
              <RawValue value={c.value} source={`${source}[${i}].value`} depth={1} />
            </td>
            <td>
              {c.role}
              {c.authority && <div className="text-fg-muted">{c.authority}</div>}
            </td>
            <td>
              <Num value={c.confidence} unit="prob" source={`${source}[${i}].confidence`} />
            </td>
            <td className="min-w-64">
              <QuoteLink source={c.source} onOpen={onOpen} />
            </td>
          </tr>
        ))}
      </tbody>
    </DataTable>
  );
}

/** Extracted claims (evidence analyzer) and the project's curated facts, filterable, each linked to its quote. */
export function ClaimsPanel({
  evidence,
  facts,
  onOpen,
}: {
  evidence: EvidenceResult | undefined;
  facts: Fact[];
  onOpen: (f: Focus) => void;
}) {
  const id = useId();
  const [q, setQ] = useState("");
  const claims = useMemo(
    () => (evidence?.claims ?? []).filter((c) => matches(q, c.id, c.subject, c.attribute, c.value, c.source?.quote)),
    [evidence, q],
  );
  const fs = useMemo(() => facts.filter((f) => matches(q, f.id, f.value, f.source?.quote, f.role)), [facts, q]);
  return (
    <div className="flex flex-col gap-4">
      {evidence?.summary && (
        <dl className="flex flex-wrap gap-x-5 gap-y-2 text-xs" aria-label="Evidence summary">
          {Object.entries(evidence.summary).map(([k, v]) => (
            <div key={k}>
              <dt className="text-fg-muted">{k.replace(/_/g, " ")}</dt>
              <dd className="text-base font-semibold">
                <Num value={v} unit="count" source={`evidence.result.summary.${k}`} />
              </dd>
            </div>
          ))}
        </dl>
      )}
      <div className="flex flex-col gap-1">
        <Label htmlFor={`${id}-q`}>Filter claims and facts</Label>
        <Input id={`${id}-q`} value={q} onChange={(e) => setQ(e.target.value)} placeholder="subject, value, quote…" className="max-w-sm" />
      </div>
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">
          Claims extracted by the evidence compiler ({claims.length})
        </h3>
        <ClaimsTable claims={claims} onOpen={onOpen} source="evidence.result.claims" />
      </section>
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">Project facts the engines use ({fs.length})</h3>
        {fs.length === 0 ? (
          <EmptyState title="No facts" reason="The project has no facts matching this filter." />
        ) : (
          <DataTable label="Project facts">
            <thead>
              <tr>
                <th scope="col">Fact</th>
                <th scope="col">Value</th>
                <th scope="col">Role / authority</th>
                <th scope="col">Confidence</th>
                <th scope="col">Quote</th>
              </tr>
            </thead>
            <tbody>
              {fs.map((f, i) => (
                <tr key={f.id} data-testid="fact-row">
                  <td>
                    <code className="font-mono">{f.id}</code>
                  </td>
                  <td className="min-w-40">
                    <RawValue value={f.value} source={`project.facts[${i}].value`} depth={1} />
                  </td>
                  <td>
                    {f.role}
                    {f.authority && <div className="text-fg-muted">{f.authority}</div>}
                  </td>
                  <td>
                    <Num value={f.confidence} unit="prob" source={`project.facts[${i}].confidence`} />
                  </td>
                  <td className="min-w-64">
                    <QuoteLink source={f.source} onOpen={onOpen} />
                  </td>
                </tr>
              ))}
            </tbody>
          </DataTable>
        )}
      </section>
    </div>
  );
}
