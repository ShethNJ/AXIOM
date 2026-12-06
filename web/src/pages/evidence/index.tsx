import { useMemo, useState } from "react";
import { useCard, useProject } from "@/api/hooks";
import type { Document, EvidenceResult, Fact, DiagnoseResult } from "@/api/types";
import { PageHeader } from "@/components/PageHeader";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";
import { Section } from "@/pages/workspace/common/bits";
import { AmbiguityPanel } from "./Ambiguity";
import { CertificatesPanel, ChainsPanel } from "./Chains";
import { ClaimsPanel } from "./Claims";
import { DocumentText, type Focus } from "./DocumentText";
import { EvidencePreview } from "./Preview";
import { collectSpans } from "./spans";

function spansFor(doc: Document, facts: Fact[], evidence: EvidenceResult | undefined, diagnose: DiagnoseResult | undefined) {
  const items: Parameters<typeof collectSpans>[0] = [];
  for (const f of facts) items.push({ source: f.source, id: f.id, kind: "fact" });
  for (const c of evidence?.claims ?? [])
    items.push({ source: c.source, id: c.id, kind: "claim", label: c.subject ? `${c.subject}.${c.attribute}` : c.attribute });
  for (const m of diagnose?.milestones ?? [])
    for (const c of m.binding_chain)
      for (const s of c.sources) items.push({ source: s, id: `${m.milestone_id}: ${c.description}`, kind: "constraint" });
  return collectSpans(items, doc.doc_id);
}

function Documents({
  docs,
  facts,
  evidence,
  diagnose,
  focus,
  setFocus,
}: {
  docs: Document[];
  facts: Fact[];
  evidence?: EvidenceResult;
  diagnose?: DiagnoseResult;
  focus: Focus | null;
  setFocus: (f: Focus) => void;
}) {
  const [picked, setPicked] = useState<string | null>(null);
  const docId = focus?.docId ?? picked ?? docs[0]?.doc_id;
  const doc = docs.find((d) => d.doc_id === docId);
  const spans = useMemo(() => (doc ? spansFor(doc, facts, evidence, diagnose) : []), [doc, facts, evidence, diagnose]);
  if (!docs.length)
    return (
      <EmptyState title="No documents" reason="The project has no source documents (GET /api/project returned an empty documents list)." />
    );
  return (
    <div className="grid gap-4 lg:grid-cols-[16rem_minmax(0,1fr)]">
      <ul className="flex max-h-[36rem] flex-col gap-1 overflow-auto" aria-label="Documents">
        {docs.map((d) => (
          <li key={d.doc_id}>
            <button
              type="button"
              aria-current={d.doc_id === docId ? "true" : undefined}
              onClick={() => {
                setPicked(d.doc_id);
                setFocus({ docId: d.doc_id, start: -1, end: -1 });
              }}
              className={cn(
                "flex w-full flex-col rounded-md border px-2.5 py-1.5 text-left text-xs hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-ring",
                d.doc_id === docId ? "border-accent/60 bg-surface-2" : "border-border",
              )}
            >
              <code className="font-mono text-2xs text-fg-subtle">
                {d.doc_id} · {d.kind}
              </code>
              <span className="line-clamp-2 font-medium">{d.subject || d.sender}</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="min-w-0">
        {doc ? (
          <DocumentText doc={doc} spans={spans} focus={focus} onFocus={setFocus} source={`project.documents.${doc.doc_id}`} />
        ) : (
          <EmptyState title="Document not found" reason={`${docId} is cited but not in the project's documents.`} />
        )}
      </div>
    </div>
  );
}

/** Evidence Explorer (/evidence): documents and quotes, claims, ambiguity, binding chains, certificates, preview. */
export default function EvidencePage() {
  const project = useProject();
  const card = useCard();
  const [tab, setTab] = useState("documents");
  const [focus, setFocusState] = useState<Focus | null>(null);
  const open = (f: Focus) => {
    setFocusState(f);
    setTab("documents");
  };
  const evidence = card.data?.evidence?.result;
  const diagnose = card.data?.diagnose?.result;
  const facts = project.data?.facts ?? [];

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-5">
      <PageHeader
        title="Evidence Explorer"
        description="Every number the engines use comes from a quoted span of a source document. Follow any claim, constraint or certificate back to its exact words."
      />
      {card.isError && <ErrorState error={card.error} onRetry={() => void card.refetch()} />}
      {card.data?.evidence?.needs_human && (
        <div className="rounded-md border border-accent/50 bg-accent-soft px-3 py-2 text-sm">
          <span className="font-semibold text-accent">Evidence needs a human: </span>
          {card.data.evidence.reason}
        </div>
      )}
      <Section title="Evidence" description="GET /api/project (documents, facts) and GET /api/card (evidence and diagnose envelopes).">
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList aria-label="Evidence views">
            <TabsTrigger value="documents">Documents</TabsTrigger>
            <TabsTrigger value="claims">Claims & facts</TabsTrigger>
            <TabsTrigger value="ambiguity">Ambiguity & conflicts</TabsTrigger>
            <TabsTrigger value="chains">Binding chains</TabsTrigger>
            <TabsTrigger value="certificates">Certificates</TabsTrigger>
            <TabsTrigger value="preview">Preview a document</TabsTrigger>
          </TabsList>
          <TabsContent value="documents">
            {project.isLoading ? (
              <LoadingState label="Loading documents" rows={6} />
            ) : project.isError ? (
              <ErrorState error={project.error} onRetry={() => void project.refetch()} />
            ) : (
              <Documents
                docs={project.data?.documents ?? []}
                facts={facts}
                evidence={evidence}
                diagnose={diagnose}
                focus={focus}
                setFocus={setFocusState}
              />
            )}
          </TabsContent>
          <TabsContent value="claims">
            {card.isLoading || project.isLoading ? (
              <LoadingState label="Loading claims" rows={6} />
            ) : (
              <ClaimsPanel evidence={evidence} facts={facts} onOpen={open} />
            )}
          </TabsContent>
          <TabsContent value="ambiguity">
            {card.isLoading ? (
              <LoadingState label="Loading evidence" rows={4} />
            ) : (
              <AmbiguityPanel evidence={evidence} facts={facts} onOpen={open} />
            )}
          </TabsContent>
          <TabsContent value="chains">
            {card.isLoading ? <LoadingState label="Loading diagnosis" rows={4} /> : <ChainsPanel diagnose={diagnose} onOpen={open} />}
          </TabsContent>
          <TabsContent value="certificates">
            {card.isLoading ? (
              <LoadingState label="Loading certificates" rows={4} />
            ) : (
              <CertificatesPanel diagnose={diagnose} checks={card.data?.diagnose?.checks ?? []} onOpen={open} />
            )}
          </TabsContent>
          <TabsContent value="preview">
            <EvidencePreview />
          </TabsContent>
        </Tabs>
      </Section>
    </div>
  );
}
