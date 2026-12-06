import type { Document, SourceRef } from "@/api/types";

/** One highlighted character range of a document and everything that cites it. */
export interface Span {
  start: number;
  end: number;
  quote?: string;
  refs: { id: string; kind: "fact" | "claim" | "constraint" | "preview"; label?: string }[];
}

export interface Segment {
  start: number;
  end: number;
  text: string;
  spans: Span[];
  quoted: boolean;
}

/** Merge citations of the same [start, end) range. */
export function collectSpans(
  items: { source: SourceRef | null | undefined; id: string; kind: Span["refs"][number]["kind"]; label?: string }[],
  docId: string,
): Span[] {
  const by = new Map<string, Span>();
  for (const it of items) {
    const s = it.source;
    if (!s || s.doc_id !== docId || !(s.end > s.start)) continue;
    const k = `${s.start}:${s.end}`;
    const cur = by.get(k) ?? { start: s.start, end: s.end, quote: s.quote, refs: [] };
    if (!cur.refs.some((r) => r.id === it.id && r.kind === it.kind)) cur.refs.push({ id: it.id, kind: it.kind, label: it.label });
    by.set(k, cur);
  }
  return [...by.values()].sort((a, b) => a.start - b.start || b.end - a.end);
}

/** Split the text at every span boundary; each segment knows which spans cover it. Out-of-range spans are clipped. */
export function segment(text: string, spans: Span[], quoted: [number, number][] = []): Segment[] {
  const n = text.length;
  const cuts = new Set<number>([0, n]);
  for (const s of spans) {
    cuts.add(Math.max(0, Math.min(n, s.start)));
    cuts.add(Math.max(0, Math.min(n, s.end)));
  }
  for (const [a, b] of quoted) {
    cuts.add(Math.max(0, Math.min(n, a)));
    cuts.add(Math.max(0, Math.min(n, b)));
  }
  const pts = [...cuts].sort((a, b) => a - b);
  const out: Segment[] = [];
  for (let i = 0; i + 1 < pts.length; i++) {
    const a = pts[i];
    const b = pts[i + 1];
    if (b <= a) continue;
    out.push({
      start: a,
      end: b,
      text: text.slice(a, b),
      spans: spans.filter((s) => s.start <= a && s.end >= b),
      quoted: quoted.some(([qa, qb]) => qa <= a && qb >= b),
    });
  }
  return out;
}

/** Does the quote equal document.text[start:end]? (The backend's evidence:quotes_exact check, re-done for display.) */
export function quoteMatches(doc: Pick<Document, "text">, s: Pick<Span, "start" | "end" | "quote">): boolean | null {
  if (s.quote === undefined) return null;
  return doc.text.slice(s.start, s.end) === s.quote;
}
