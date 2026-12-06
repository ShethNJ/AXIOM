/**
 * Human names for project ids. The API speaks in ids (SWGR-FAB, ENERGIZE-H2, L-UPS-AIR, Q-XFMR-WITNESS);
 * people read names ("480 V switchgear fabrication", "Hall 2 energization"). Every name comes from the
 * project state (GET /api/project); an id the project does not know is shown as itself.
 */
import { useMemo } from "react";
import { useProject } from "@/api/hooks";
import type { ProjectState } from "@/api/types";

export type IdKind = "milestone" | "activity" | "lever" | "question" | "document" | "unknown";

export interface Namer {
  /** The human name for an id (milestone before activity, so "Hall 2 energization" wins). */
  name(id: string): string;
  kind(id: string): IdKind;
  known(id: string): boolean;
  /** A question as an action a person can take: "Ask the UPS vendor logistics desk about Ship UPS to site". */
  question(id: string): string;
  /** "A + B + C" for a lever set; "no levers" for an empty one. */
  levers(ids: string[] | undefined): string;
  /** Replaces every known id inside a sentence from the API with its name, and drops "Name (Name)" echoes. */
  humanize(text: string | null | undefined): string;
  /** "SWGR-FAB.f" -> "480 V switchgear fabrication finishes". */
  node(node: string): string;
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Lower-cases the first letter of an activity name used mid-sentence, unless it starts with an acronym or digit. */
export function midSentence(name: string): string {
  if (/^[A-Z0-9]{2,}/.test(name) || /^\d/.test(name)) return name;
  return name.charAt(0).toLowerCase() + name.slice(1);
}

export function makeNamer(project?: ProjectState): Namer {
  const names = new Map<string, string>();
  const kinds = new Map<string, IdKind>();
  const put = (id: string, name: string | undefined, kind: IdKind) => {
    if (!id || !name || names.has(id)) return;
    names.set(id, name);
    kinds.set(id, kind);
  };
  for (const m of project?.milestones ?? []) put(m.id, m.name, "milestone");
  for (const a of project?.activities ?? []) put(a.id, a.name, "activity");
  for (const l of project?.levers ?? []) put(l.id, l.name, "lever");
  for (const d of project?.documents ?? []) {
    const subject = (d as { subject?: unknown }).subject;
    put(d.doc_id, typeof subject === "string" && subject ? subject : undefined, "document");
  }
  const questions = new Map((project?.questions ?? []).map((q) => [q.id, q]));
  for (const q of project?.questions ?? []) {
    const about = names.get(q.latent) ?? q.latent;
    put(q.id, `Ask the ${q.owner_role.replace(/\s*\(.*\)\s*$/, "")} about ${midSentence(about)}`, "question");
    kinds.set(q.id, "question");
  }
  const ids = [...names.keys()].sort((a, b) => b.length - a.length);
  const re = ids.length ? new RegExp(`(?<![A-Za-z0-9-])(${ids.map(escapeRe).join("|")})(?![A-Za-z0-9-])`, "g") : null;

  const name = (id: string) => names.get(id) ?? id;
  return {
    name,
    kind: (id) => kinds.get(id) ?? "unknown",
    known: (id) => names.has(id),
    question: (id) => {
      const q = questions.get(id);
      return q ? name(id) : id;
    },
    levers: (lids) => (!lids || lids.length === 0 ? "no levers" : lids.map(name).join(" + ")),
    humanize: (text) => {
      if (!text) return "";
      if (!re) return text;
      let out = text.replace(re, (id) => name(id));
      // "Hall 2 energization (Hall 2 energization)" -> "Hall 2 energization"
      out = out.replace(/([^()]+?) \(\s*\1\s*\)/g, "$1");
      // "{milestone: Hall 2 energization}"-style machine tags read as noise in prose
      out = out.replace(/\s*\{[a-z_]+: [^{}]*\}/g, "");
      return out.trim();
    },
    node: (node) => {
      if (node === "Z") return "Day 0";
      const m = node.match(/^(.*)\.(s|f)$/);
      if (!m) return name(node);
      return `${name(m[1])} ${m[2] === "s" ? "starts" : "finishes"}`;
    },
  };
}

/** The namer for the current project (falls back to ids while the project loads). */
export function useNamer(): Namer {
  const project = useProject();
  return useMemo(() => makeNamer(project.data), [project.data]);
}

/** Drops long parenthetical asides ("(binding chain stays A -> B -> C ...)") for a one-sentence summary. */
export function dropLongAsides(text: string, max = 50): string {
  return text.replace(/\s*\(([^()]*)\)/g, (m, inner: string) => (inner.length > max ? "" : m)).trim();
}
