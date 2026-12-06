import type { EvidenceResult, Fact, Reading } from "@/api/types";
import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { RawValue, UnknownFields } from "@/pages/workspace/common/RawValue";
import type { Focus } from "./DocumentText";
import { QuoteLink } from "./QuoteLink";

/** Every reading of an ambiguous value with its probability (bar width = the API's probability). */
export function Readings({ readings, source }: { readings: Reading[]; source: string }) {
  return (
    <ul className="flex flex-col gap-2" aria-label="Readings">
      {readings.map((r, i) => (
        <li key={i} className="flex flex-col gap-1" data-testid="reading">
          <div className="flex flex-wrap items-baseline gap-2 text-xs">
            <span className="text-sm font-semibold">
              <Num value={r.probability} unit="prob" source={`${source}[${i}].probability`} />
            </span>
            <RawValue value={r.value} source={`${source}[${i}].value`} depth={2} />
          </div>
          <div className="h-1.5 w-full max-w-md rounded-full bg-surface-2" aria-hidden>
            <div className="h-1.5 rounded-full bg-accent" style={{ width: `${Math.max(0, Math.min(1, r.probability)) * 100}%` }} />
          </div>
          {r.note && <p className="text-xs text-fg-muted">{r.note}</p>}
        </li>
      ))}
    </ul>
  );
}

const SHOWN = ["summary", "claims", "conflicts", "ambiguous", "stale", "needs_human_if_decision_relevant"] as const;

/** Ambiguities (both readings with probabilities), conflicts, stale claims, decision-relevant items for a human. */
export function AmbiguityPanel({
  evidence,
  facts,
  onOpen,
}: {
  evidence: EvidenceResult | undefined;
  facts: Fact[];
  onOpen: (f: Focus) => void;
}) {
  const amb = evidence?.ambiguous ?? [];
  const factAlts = facts.filter((f) => (f.alternatives ?? []).length > 1);
  const conflicts = evidence?.conflicts ?? [];
  const stale = Object.entries(evidence?.stale ?? {});
  const nh = evidence?.needs_human_if_decision_relevant ?? [];
  return (
    <div className="flex flex-col gap-5">
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">Ambiguous values ({amb.length})</h3>
        {amb.length === 0 ? (
          <EmptyState title="No ambiguous values" reason="The evidence compiler found no value with more than one plausible reading." />
        ) : (
          <ul className="flex flex-col gap-3">
            {amb.map((a, i) => (
              <li key={a.claim_id} className="flex flex-col gap-2 rounded-md border border-border px-3 py-2" data-testid="ambiguity">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-medium">{a.subject}</span>
                  <code className="font-mono text-2xs text-fg-muted">{a.attribute}</code>
                  {nh.includes(a.claim_id) && (
                    <Badge variant="accent" className="normal-case">
                      needs a human if decision-relevant
                    </Badge>
                  )}
                </div>
                <QuoteLink source={{ doc_id: a.doc_id, quote: a.quote, ...spanOf(evidence, a.claim_id) }} onOpen={onOpen} />
                <Readings readings={a.readings} source={`evidence.result.ambiguous[${i}].readings`} />
              </li>
            ))}
          </ul>
        )}
      </section>
      {factAlts.length > 0 && (
        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">
            Project facts with alternative readings ({factAlts.length})
          </h3>
          <ul className="flex flex-col gap-3">
            {factAlts.map((f) => (
              <li key={f.id} className="flex flex-col gap-2 rounded-md border border-border px-3 py-2">
                <code className="font-mono text-xs">{f.id}</code>
                <QuoteLink source={f.source} onOpen={onOpen} />
                <Readings readings={f.alternatives ?? []} source={`project.facts.${f.id}.alternatives`} />
              </li>
            ))}
          </ul>
        </section>
      )}
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">Conflicts ({conflicts.length})</h3>
        {conflicts.length === 0 ? (
          <EmptyState
            title="No conflicting claims"
            reason="No two sources disagree about the same value among the extracted claims. Schedule infeasibility conflicts are under Certificates."
          />
        ) : (
          <RawValue value={conflicts} source="evidence.result.conflicts" />
        )}
      </section>
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">Superseded (stale) claims ({stale.length})</h3>
        {stale.length === 0 ? (
          <EmptyState title="Nothing stale" reason="No claim is outranked by a newer or more authoritative source." />
        ) : (
          <ul className="flex flex-col gap-1 text-xs">
            {stale.map(([k, why]) => (
              <li key={k}>
                <code className="font-mono text-2xs">{k}</code>: {why}
              </li>
            ))}
          </ul>
        )}
      </section>
      <UnknownFields obj={evidence} known={SHOWN} source="evidence.result" title="Other evidence-compiler output (raw)" />
    </div>
  );
}

function spanOf(evidence: EvidenceResult | undefined, claimId: string): { start: number; end: number } {
  const c = evidence?.claims.find((x) => x.id === claimId);
  return c ? { start: c.source.start, end: c.source.end } : { start: 0, end: 0 };
}
