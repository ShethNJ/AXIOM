import type { ReactNode } from "react";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { SECTIONS, type SectionSpec } from "./content";
import { useLabManifest, useLabValidation } from "./data";
import type { FigureEntry, LabManifest } from "./schema";

export interface LabData {
  manifest: LabManifest | null | undefined;
  validation: unknown;
  byId: Map<string, FigureEntry>;
  state: ReactNode | null;
}

/** Manifest + validation, loaded once for the whole page. `state` is the page-level notice when figures are absent. */
export function useLabData(): LabData {
  const m = useLabManifest();
  const v = useLabValidation();
  const byId = new Map((m.data?.figures ?? []).map((f) => [f.id, f]));
  const state = m.isLoading ? (
    <LoadingState label="Loading research/manifest.json" />
  ) : m.isError ? (
    <ErrorState error={m.error} onRetry={() => void m.refetch()} />
  ) : m.data === null ? (
    <EmptyState
      title="No figure manifest in this build"
      reason="research/manifest.json is missing: the figures have not been generated and synced yet (make figures, then npm run sync:research in web/). Record-based views below still work; no figure is drawn in its place."
    />
  ) : m.data && m.data.figures.length === 0 ? (
    <EmptyState title="The figure manifest is empty" reason="research/manifest.json lists no figure." />
  ) : null;
  return { manifest: m.data, validation: v.data ?? null, byId, state };
}

export const TOC: { id: string; title: string }[] = [
  ...SECTIONS.map((s) => ({ id: s.id, title: s.title })),
  { id: "interactive", title: "Interactive models" },
  { id: "limitations", title: "Limitations and negative results" },
  { id: "reproducibility", title: "Reproducibility" },
];

/** Manifest figures no section claims (e.g. F15+ additions), placed by their `section` field or listed here. */
export function extraFigures(lab: LabData, sectionId: string): string[] {
  const claimed = new Set([...SECTIONS.flatMap((s) => s.figures), "I1", "I2", "I3"]);
  const known = new Set([...SECTIONS.map((s) => s.id), "interactive", "limitations", "reproducibility"]);
  return [...lab.byId.values()]
    .filter((f) => !claimed.has(f.id))
    .filter((f) => (f.section && known.has(f.section) ? f.section === sectionId : sectionId === "additional"))
    .map((f) => f.id);
}

export function sectionFigures(s: SectionSpec, lab: LabData): string[] {
  return [...s.figures, ...extraFigures(lab, s.id)];
}

