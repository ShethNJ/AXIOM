import { useMutation, useQuery } from "@tanstack/react-query";
import { FileSearch, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { mode, useCard, useProject } from "@/api/hooks";
import { missions, nodeKinds, type ActionCertificate, type WorldGraph, type WorldNode } from "@/api/mission";
import type { Card, ProjectState, SourceRef } from "@/api/types";
import { Num } from "@/components/Num";
import { VerifyCertificate } from "@/components/VerifyCertificate";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { connected, Graph } from "./graph";
import { Empty, humanize, missionLink, MissionPicker, Panel, Quote, Raw, selectClass, SourceState, useMissionSelection, Workspace, WorkLink } from "./shared";

function projectGraph(project: ProjectState, card: Card): WorldGraph {
  const nodes = new Map<string, WorldNode>();
  const edges: WorldGraph["edges"] = [];
  const chain = card.diagnose?.result.milestones?.[0]?.binding_chain ?? [];
  for (const [i, constraint] of chain.entries()) {
    const id = "chain:" + i;
    nodes.set(id, { id, label: constraint.description, kind: "constraint", data: { kind: constraint.kind, params: { ...constraint }, derived_from: [], hard: true } });
    for (const span of constraint.sources) {
      const doc = project.documents.find((d) => d.doc_id === span.doc_id);
      const fact = project.facts.find((f) => f.source.doc_id === span.doc_id && f.source.start === span.start && f.source.end === span.end);
      const claimId = fact?.id ?? span.doc_id + ":" + span.start + ":" + span.end;
      nodes.set(claimId, {
        id: claimId, kind: "claim", label: span.quote,
        data: { doc_id: span.doc_id, span, subject: fact?.subject ?? "", attribute: fact?.attribute ?? "", value: fact?.value, authority: fact?.authority ?? "", trust: "untrusted", superseded_by: null, readings: fact?.alternatives?.map((r) => ({ ...r })) ?? [] },
      });
      if (doc && !nodes.has(doc.doc_id)) nodes.set(doc.doc_id, { id: doc.doc_id, kind: "document", label: doc.subject || doc.doc_id, data: doc });
      if (doc && !edges.some((e) => e.from === doc.doc_id && e.to === claimId)) edges.push({ from: doc.doc_id, to: claimId, kind: "cites" });
      edges.push({ from: claimId, to: id, kind: "supports" });
    }
  }
  return { version: project.belief_version ?? 0, nodes: [...nodes.values()], edges };
}

function ActionCheck({ id, certificate }: { id: string; certificate: ActionCertificate }) {
  const verify = useMutation({ mutationFn: () => missions.verify(id, certificate) });
  return <div className="space-y-2 rounded-lg border border-border bg-bg p-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="break-all text-xs font-medium">{humanize(certificate.action_kind)} · {certificate.action_id}</p>
      <Button size="sm" variant="outline" disabled={verify.isPending} onClick={() => verify.mutate()}><ShieldCheck /> Verify action certificate</Button>
    </div>
    <SourceState error={verify.error} subject="Action certificate verification" />
    {verify.data && <p role="status" className={verify.data.passed ? "text-success" : "text-danger"}>{verify.data.passed ? "Verified" : "Rejected"} · {verify.data.detail}</p>}
    <details><summary className="cursor-pointer text-xs font-medium">Certificate payload</summary><Raw value={certificate} /></details>
  </div>;
}

function Inspector({ node, graph, project }: { node: WorldNode; graph: WorldGraph; project?: ProjectState }) {
  const upstream = connected(graph.edges, node.id, "upstream");
  const claims = graph.nodes.filter((n) => n.kind === "claim" && (n.id === node.id || upstream.has(n.id)));
  const spans = claims.flatMap((n) => n.kind === "claim" ? [n.data.span] : []);
  const [active, setActive] = useState(0);
  const quote: SourceRef | undefined = spans[active] ?? spans[0];
  const doc = graph.nodes.find((n) => n.kind === "document" && n.data.doc_id === quote?.doc_id);
  const data = doc?.kind === "document" ? doc.data : project?.documents.find((d) => d.doc_id === quote?.doc_id);
  const downstream = connected(graph.edges, node.id, "downstream");
  return <div className="space-y-3">
    <Badge variant="neutral">{node.kind}</Badge>
    <p className="break-words font-medium">{node.label}</p>
    <p className="break-all font-mono text-xs text-fg-muted">{node.id}</p>
    {node.kind === "claim" && <p className="text-xs text-fg-muted">{node.data.authority || "Authority unstated"} · {node.data.trust}{node.data.superseded_by && " · Superseded by " + node.data.superseded_by}</p>}
    {node.kind === "belief" && <>
      <p className="text-xs text-fg-muted">{humanize(node.data.method)}</p>
      <ul className="space-y-1 text-xs">{node.data.support.map((value, i) => <li key={i} className="flex gap-2"><span className="break-all">{JSON.stringify(value)}</span><Num value={node.data.probs[i]} unit="prob" source="world.belief.probs" /></li>)}</ul>
      {node.data.conflicts.length > 0 && <Empty title="Conflicting sources" danger>
        <ul className="space-y-1">{node.data.conflicts.map((id) => <li key={id} className="break-words">{graph.nodes.find((n) => n.id === id)?.label ?? id}</li>)}</ul>
      </Empty>}
    </>}
    {spans.length > 1 && <label className="block text-xs font-medium">Source excerpt
      <select className={selectClass + " mt-1 block w-full"} value={active} onChange={(e) => setActive(Number(e.target.value))}>
        {spans.map((s, i) => <option key={i} value={i}>{s.doc_id} · {s.quote.slice(0, 50)}</option>)}
      </select>
    </label>}
    {quote && <Quote source={quote} document={data} />}
    {node.kind === "document" ? <div className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-bg p-3 text-xs">{node.data.text}</div>
      : <details><summary className="cursor-pointer text-xs font-medium">Node record</summary><Raw value={node.data} /></details>}
    {downstream.size > 0 && <details><summary className="cursor-pointer text-xs font-medium">Downstream records</summary>
      <ul className="mt-2 list-disc space-y-1 pl-4 text-xs">{graph.nodes.filter((n) => downstream.has(n.id)).map((n) => <li key={n.id}>{n.label}</li>)}</ul>
    </details>}
  </div>;
}

export default function TrustCenter() {
  const selection = useMissionSelection();
  const { id, mission } = selection;
  const project = useProject();
  const card = useCard();
  const world = useQuery({
    queryKey: [mode(), "v6", "world", id, mission?.world_version],
    queryFn: ({ signal }) => missions.world(id, signal), enabled: !!id, retry: false,
  });
  const graph = id ? world.data : project.data && card.data ? projectGraph(project.data, card.data) : undefined;
  const [selected, setSelected] = useState("");
  const node = graph?.nodes.find((n) => n.id === selected) ?? graph?.nodes.find((n) => n.kind === "constraint") ?? graph?.nodes[0];
  const types = id ? nodeKinds : nodeKinds.filter((kind) => graph?.nodes.some((n) => n.kind === kind));
  const certificate = card.data?.diagnose?.result.milestones?.[0]?.certificate;

  return <Workspace title="Evidence & Trust Center" description="Trace decisions back to their constraints, conflicting claims, and exact source text." icon={FileSearch} actions={<MissionPicker selection={selection} />}>
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_21rem]">
      <Panel title={id ? "Mission world graph" : "Project evidence graph"}
        detail={id ? "Documents → claims → beliefs → constraints → decisions → approvals → actions" : "Recorded binding constraints linked to project facts and cited documents."}
        action={id && graph && <Badge variant="neutral">World v<Num value={graph.version} unit="count" source="world.version" /></Badge>}>
        <SourceState subject={id ? "Mission world graph" : "Project evidence"} error={id ? world.error : project.error || card.error}
          loading={id ? world.isPending : project.isPending || card.isPending} onRetry={id ? () => void world.refetch() : undefined} />
        {graph && graph.nodes.length > 0 && <Graph label="Evidence dependency graph" columns={types.map((kind) => kind[0].toUpperCase() + kind.slice(1) + "s")}
          nodes={graph.nodes.map((n) => ({ id: n.id, title: n.label || n.id, detail: n.id, column: Math.max(0, types.indexOf(n.kind)), accent: n.kind === "constraint" }))}
          edges={graph.edges} selected={node?.id} onSelect={setSelected} />}
        {graph && !graph.nodes.length && <Empty title="No evidence nodes">The mission has yet to publish a world graph.</Empty>}
      </Panel>
      <Panel title="Evidence inspector" detail="Select a record to see its support and downstream effects.">
        {node && graph ? <Inspector key={node.id} node={node} graph={graph} project={project.data} /> : <Empty title="Select an evidence record" />}
      </Panel>
    </div>
    <div className="grid items-start gap-4 xl:grid-cols-2">
      <Panel title="Certificates" detail="Check consequential actions or the project’s binding-chain proof.">
        {mission?.certificates.length ? <div className="space-y-2">{mission.certificates.map((cert) => <ActionCheck key={cert.hash} id={id} certificate={cert} />)}</div>
          : !id && certificate ? <div className="space-y-3"><p className="text-sm">{certificate.claim}</p><VerifyCertificate certificate={certificate} /></div>
            : <Empty title="No mission certificates returned" />}
      </Panel>
      <Panel title="Audit history" detail="Recorded mission trace, including events and human decisions.">
        {mission?.trace.length ? <ol className="max-h-64 space-y-2 overflow-auto">
          {[...mission.trace].reverse().map((s) => <li className="rounded-md border border-border bg-bg p-2 text-xs" key={s.seq}>
            <span className="capitalize text-fg-muted">{humanize(s.phase)} · {s.actor} · <Num value={s.day} unit="day" source="mission.trace.day" /></span>
            <p className="break-words font-medium">{s.summary}</p>
          </li>)}
        </ol> : <Empty title="No mission audit entries"><WorkLink to={missionLink("/missions", id)}>Open Mission Control</WorkLink></Empty>}
      </Panel>
    </div>
  </Workspace>;
}
