import { useMutation } from "@tanstack/react-query";
import { FlaskConical, Loader2 } from "lucide-react";
import { useId, useMemo, useState, type FormEvent } from "react";
import { apiPost } from "@/api/client";
import type { Document, DocumentKind, EvidenceClaim } from "@/api/types";
import { Num } from "@/components/Num";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { DataTable, VerdictBadge } from "@/pages/workspace/common/bits";
import { RawValue } from "@/pages/workspace/common/RawValue";
import { useEvidenceSamples } from "@/pages/workspace/jobsApi";
import { Readings } from "./Ambiguity";
import { ClaimsTable } from "./Claims";
import { DocumentText, type Focus } from "./DocumentText";
import { collectSpans } from "./spans";

/** POST /api/evidence/preview response (cpath/api.py PreviewOut). */
export interface PreviewOut {
  document: Document;
  claims: EvidenceClaim[];
  conflicts: unknown[];
  ambiguous: {
    claim_id: string;
    subject: string;
    attribute: string;
    quote: string;
    doc_id: string;
    readings: { value: unknown; probability: number; note?: string }[];
  }[];
  changed_analyzers: string[];
  diff: Record<
    string,
    { n_changed: number; changed: { path: string; before: unknown; after: unknown; status: string }[]; truncated: boolean }
  >;
  evidence_needs_human?: boolean | null;
  note: string;
}

const KINDS: DocumentKind[] = [
  "email",
  "submittal_log",
  "schedule",
  "po",
  "note",
  "contract",
  "shipping_notice",
  "quote",
  "spec_sheet",
  "inspection_report",
];
const selectCls =
  "h-9 w-full rounded-md border border-border-strong bg-surface px-2 text-sm focus-visible:outline-2 focus-visible:outline-ring";
const PASTE = "__paste__";

function PreviewResult({ r }: { r: PreviewOut }) {
  const [focus, setFocus] = useState<Focus | null>(null);
  const spans = useMemo(
    () =>
      collectSpans(
        r.claims.map((c) => ({ source: c.source, id: c.id, kind: "preview" as const, label: `${c.subject}.${c.attribute}` })),
        r.document.doc_id,
      ),
    [r],
  );
  const changed = Object.entries(r.diff).filter(([, d]) => d.n_changed > 0);
  return (
    <div className="flex flex-col gap-4" data-testid="preview-result">
      <p className="text-xs text-fg-muted">{r.note}</p>
      {r.evidence_needs_human && (
        <div className="rounded-md border border-accent/50 bg-accent-soft px-3 py-2 text-sm text-accent">
          The evidence compiler flags this document for a human.
        </div>
      )}
      <DocumentText doc={r.document} spans={spans} focus={focus} onFocus={setFocus} source="preview.document" />
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">Claims from this document ({r.claims.length})</h3>
        <ClaimsTable claims={r.claims} onOpen={setFocus} source="preview.claims" label="Preview claims" />
      </section>
      {r.ambiguous.length > 0 && (
        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">Ambiguous values ({r.ambiguous.length})</h3>
          {r.ambiguous.map((a, i) => (
            <div key={a.claim_id} className="mb-2 flex flex-col gap-1 rounded-md border border-border px-3 py-2">
              <div className="text-xs font-medium">
                {a.subject} · {a.attribute}
              </div>
              <p className="text-xs italic">“{a.quote}”</p>
              <Readings readings={a.readings} source={`preview.ambiguous[${i}].readings`} />
            </div>
          ))}
        </section>
      )}
      {r.conflicts.length > 0 && (
        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">Conflicts ({r.conflicts.length})</h3>
          <RawValue value={r.conflicts} source="preview.conflicts" />
        </section>
      )}
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">Which analyzer outputs change</h3>
        <div className="mb-2 flex flex-wrap gap-1.5">
          {Object.entries(r.diff).map(([a, d]) => (
            <VerdictBadge key={a} passed={d.n_changed === 0}>
              {a}:{" "}
              {d.n_changed === 0 ? (
                "unchanged"
              ) : (
                <>
                  <Num value={d.n_changed} unit="count" source={`preview.diff.${a}.n_changed`} /> changed
                </>
              )}
            </VerdictBadge>
          ))}
        </div>
        {changed.length === 0 ? (
          <EmptyState title="No analyzer output changes" reason="Adding this document leaves every decision on the card as it was." />
        ) : (
          changed.map(([a, d]) => (
            <div key={a} className="mb-3">
              <div className="mb-1 text-xs font-medium">
                {a}
                {d.truncated && (
                  <span className="ml-2 text-fg-muted">(first {d.changed.length} of the changes shown; the API truncated the list)</span>
                )}
              </div>
              <DataTable label={`${a} changes`}>
                <thead>
                  <tr>
                    <th scope="col">Path</th>
                    <th scope="col">Status</th>
                    <th scope="col">Before</th>
                    <th scope="col">After</th>
                  </tr>
                </thead>
                <tbody>
                  {d.changed.map((c, i) => (
                    <tr key={i}>
                      <td>
                        <code className="font-mono break-all">{c.path}</code>
                      </td>
                      <td>{c.status}</td>
                      <td>
                        <RawValue value={c.before} source={`preview.diff.${a}.changed[${i}].before`} depth={2} />
                      </td>
                      <td>
                        <RawValue value={c.after} source={`preview.diff.${a}.changed[${i}].after`} depth={2} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </div>
          ))
        )}
      </section>
    </div>
  );
}

/** Evidence preview: choose a prepared SYNTHETIC document or paste one -> POST /api/evidence/preview. */
export function EvidencePreview() {
  const id = useId();
  const samples = useEvidenceSamples();
  const [choice, setChoice] = useState<string>("");
  const [draft, setDraft] = useState({ doc_id: "", kind: "email" as DocumentKind, sender: "", sent_day: "", subject: "", text: "" });
  const m = useMutation({ mutationFn: (document: Record<string, unknown>) => apiPost<PreviewOut>("/api/evidence/preview", { document }) });
  const list = (samples.data?.samples ?? []).filter((s) => s.document);
  const current = choice === PASTE ? null : (list.find((s) => s.id === choice) ?? list[0] ?? null);
  const paste = choice === PASTE || (!samples.isLoading && list.length === 0);
  const dayInvalid = draft.sent_day.trim() !== "" && !/^-?\d+$/.test(draft.sent_day.trim());
  const draftOk = draft.doc_id.trim() && draft.sender.trim() && draft.text.trim() && draft.sent_day.trim() && !dayInvalid;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (paste) {
      if (!draftOk) return;
      const doc: Record<string, unknown> = {
        doc_id: draft.doc_id.trim(),
        kind: draft.kind,
        sender: draft.sender.trim(),
        sent_day: Number(draft.sent_day),
        text: draft.text,
      };
      if (draft.subject.trim()) doc.subject = draft.subject.trim();
      m.mutate(doc);
    } else if (current?.document) {
      m.mutate(current.document); // sent exactly as the backend prepared it
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <form onSubmit={submit} className="flex flex-col gap-3">
        <div className="flex flex-col gap-1">
          <Label htmlFor={`${id}-sample`}>Document</Label>
          {samples.isLoading ? (
            <LoadingState label="Loading prepared documents" rows={1} />
          ) : (
            <select
              id={`${id}-sample`}
              className={selectCls}
              value={paste ? PASTE : (current?.id ?? "")}
              onChange={(e) => {
                setChoice(e.target.value);
                m.reset();
              }}
            >
              {list.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.id}: {s.description}
                </option>
              ))}
              <option value={PASTE}>Paste my own document…</option>
            </select>
          )}
          {samples.isError && <ErrorState error={samples.error} />}
          {samples.data?.label && <p className="text-xs text-fg-muted">{samples.data.label}</p>}
        </div>
        {!paste && current && (
          <div className="flex flex-col gap-1 rounded-md border border-border bg-surface-2/40 px-3 py-2 text-xs" data-testid="sample">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="accent" className="normal-case">
                {current.label}
              </Badge>
              {!current.applies_to_project && (
                <Badge variant="neutral" className="normal-case">
                  not about this project: claims will not change its decisions
                </Badge>
              )}
            </div>
            <div className="font-medium">{String((current.document as { subject?: string }).subject ?? "")}</div>
            <p className="whitespace-pre-wrap">{String((current.document as { text?: string }).text ?? "")}</p>
          </div>
        )}
        {paste && (
          <fieldset className="grid gap-3 sm:grid-cols-2">
            <legend className="sr-only">Your document</legend>
            <div className="flex flex-col gap-1">
              <Label htmlFor={`${id}-docid`}>Document id</Label>
              <Input id={`${id}-docid`} value={draft.doc_id} onChange={(e) => setDraft({ ...draft, doc_id: e.target.value })} />
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor={`${id}-kind`}>Kind</Label>
              <select
                id={`${id}-kind`}
                className={selectCls}
                value={draft.kind}
                onChange={(e) => setDraft({ ...draft, kind: e.target.value as DocumentKind })}
              >
                {KINDS.map((k) => (
                  <option key={k} value={k}>
                    {k}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor={`${id}-sender`}>Sender</Label>
              <Input id={`${id}-sender`} value={draft.sender} onChange={(e) => setDraft({ ...draft, sender: e.target.value })} />
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor={`${id}-day`}>Sent on project day</Label>
              <Input
                id={`${id}-day`}
                inputMode="numeric"
                value={draft.sent_day}
                onChange={(e) => setDraft({ ...draft, sent_day: e.target.value })}
                aria-invalid={dayInvalid || undefined}
              />
            </div>
            <div className="flex flex-col gap-1 sm:col-span-2">
              <Label htmlFor={`${id}-subject`}>Subject (optional)</Label>
              <Input id={`${id}-subject`} value={draft.subject} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} />
            </div>
            <div className="flex flex-col gap-1 sm:col-span-2">
              <Label htmlFor={`${id}-text`}>Text</Label>
              <Textarea id={`${id}-text`} rows={6} value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} />
            </div>
          </fieldset>
        )}
        <Button type="submit" variant="accent" className="self-start" disabled={m.isPending || (paste ? !draftOk : !current)}>
          {m.isPending ? <Loader2 className="animate-spin motion-reduce:animate-none" aria-hidden /> : <FlaskConical aria-hidden />}
          Preview evidence
        </Button>
        <p className="text-xs text-fg-muted">Runs on a deep copy of the project: nothing is written.</p>
      </form>
      <div aria-live="polite">
        {m.isError && <ErrorState error={m.error} />}
        {m.data && <PreviewResult r={m.data} />}
      </div>
    </div>
  );
}
