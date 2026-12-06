import { useProject } from "@/api/hooks";
import type { ProjectState } from "@/api/types";

/** Human names for project ids (milestones, activities, submittals, levers, documents, questions), from GET /api/project. */
export function nameIndex(p: ProjectState | undefined): Map<string, string> {
  const m = new Map<string, string>();
  if (!p) return m;
  for (const a of p.activities ?? []) if (a.name) m.set(a.id, a.name);
  for (const s of (p.submittals ?? []) as { id?: string; title?: string }[])
    if (s.id && s.title) m.set(s.id, s.title);
  for (const l of p.levers ?? []) if (l.name) m.set(l.id, l.name);
  for (const q of (p.questions ?? []) as {
    id?: string;
    name?: string;
    latent?: string;
  }[])
    if (q.id && q.name) m.set(q.id, q.name);
  for (const d of p.documents ?? []) if (d.subject) m.set(d.doc_id, d.subject);
  for (const ms of p.milestones ?? []) if (ms.name) m.set(ms.id, ms.name); // milestones last: they share ids with their activity
  return m;
}

export function useNames() {
  const q = useProject();
  const index = nameIndex(q.data);
  return {
    name: (id: string | null | undefined) => (id ? index.get(id) : undefined),
    day0: q.data?.day0_date,
    project: q.data,
  };
}
