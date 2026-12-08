import { Minus, Plus, ScanLine } from "lucide-react";
import { useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export interface GraphNode {
  id: string;
  title: string;
  detail: string;
  column: number;
  accent?: boolean;
}
export interface GraphEdge { from: string; to: string; label?: string }

const width = 174;
const height = 44;
const gapX = 58;
const gapY = 12;
const margin = 14;

export function Graph({ nodes, edges, columns, selected, onSelect, label }: {
  nodes: GraphNode[]; edges: GraphEdge[]; columns: string[]; selected?: string; onSelect: (id: string) => void; label: string;
}) {
  const [zoom, setZoom] = useState(1);
  const viewport = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; left: number; top: number }>(null);
  const arrow = useId();
  const [focused, setFocused] = useState(false);
  const neighbors = new Set(edges.flatMap((edge) => edge.from === selected ? [edge.to] : edge.to === selected ? [edge.from] : []));
  const rows = Array.from({ length: columns.length }, () => 0);
  const positioned = nodes.map((n) => ({ ...n, x: margin + n.column * (width + gapX), y: 42 + rows[n.column]++ * (height + gapY) }));
  const positions = new Map(positioned.map((n) => [n.id, n]));
  const fullWidth = margin * 2 + columns.length * (width + gapX) - gapX;
  const fullHeight = 42 + Math.max(0, ...rows) * (height + gapY);
  const dim = (id: string) => focused && !!selected && selected !== id && !neighbors.has(id);

  return <div className="space-y-2">
    <div className="flex flex-wrap items-center gap-1.5">
      <Button variant="outline" size="icon" aria-label="Zoom out" disabled={zoom <= 0.6} onClick={() => setZoom((z) => Math.max(0.6, z - 0.2))}><Minus /></Button>
      <Button variant="outline" size="icon" aria-label="Zoom in" disabled={zoom >= 1.8} onClick={() => setZoom((z) => Math.min(1.8, z + 0.2))}><Plus /></Button>
      <Button variant="outline" size="sm" onClick={() => { setZoom(1); viewport.current?.scrollTo(0, 0); }}><ScanLine /> Reset view</Button>
      <Button variant={focused ? "secondary" : "outline"} size="sm" aria-pressed={focused} disabled={!selected} onClick={() => setFocused((v) => !v)}>Focus neighbors</Button>
      <span className="text-xs text-fg-muted">Drag the background or scroll to pan.</span>
    </div>
    <div ref={viewport} className="mission-grid relative min-h-36 max-h-[26rem] overflow-auto rounded-lg border border-border bg-bg"
      tabIndex={0} role="region" aria-label={label}
      onKeyDown={(e) => {
        if (e.target !== e.currentTarget || !e.key.startsWith("Arrow")) return;
        e.preventDefault();
        const step = 80;
        e.currentTarget.scrollBy(e.key === "ArrowLeft" ? -step : e.key === "ArrowRight" ? step : 0, e.key === "ArrowUp" ? -step : e.key === "ArrowDown" ? step : 0);
      }}
      onPointerDown={(e) => {
        if (e.button !== 0 || e.pointerType === "touch" || (e.target as Element).closest("button")) return;
        const el = e.currentTarget;
        if (e.clientX >= el.getBoundingClientRect().left + el.clientWidth || e.clientY >= el.getBoundingClientRect().top + el.clientHeight) return;
        drag.current = { x: e.clientX, y: e.clientY, left: el.scrollLeft, top: el.scrollTop };
        el.setPointerCapture(e.pointerId);
      }}
      onPointerUp={() => { drag.current = null; }}
      onLostPointerCapture={() => { drag.current = null; }}
      onPointerMove={(e) => {
        const d = drag.current;
        if (d) e.currentTarget.scrollTo(d.left + d.x - e.clientX, d.top + d.y - e.clientY);
      }}>
      <div className="relative overflow-hidden" style={{ width: fullWidth * zoom, height: fullHeight * zoom }}>
        <div className="absolute top-0 left-0 origin-top-left" style={{ width: fullWidth, height: fullHeight, transform: "scale(" + zoom + ")" }}>
          {columns.map((title, i) => <span key={i} className="absolute top-3 text-2xs font-semibold uppercase tracking-wide text-fg-muted" style={{ left: margin + i * (width + gapX) }}>{title}</span>)}
          <svg className="pointer-events-none absolute inset-0" width={fullWidth} height={fullHeight} aria-hidden>
            <defs><marker id={arrow} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0 L8 4 L0 8Z" fill="context-stroke" /></marker></defs>
            {edges.map((edge, i) => {
              const a = positions.get(edge.from);
              const b = positions.get(edge.to);
              if (!a || !b) return null;
              const forward = b.x >= a.x;
              const start = a.x + (forward ? width : 0);
              const end = b.x + (forward ? 0 : width);
              const middle = a.x === b.x ? start + gapX / 2 : (start + end) / 2;
              const y1 = a.y + height / 2;
              const y2 = b.y + height / 2;
              const active = selected === a.id || selected === b.id;
              return <path key={i} d={["M", start, y1, "C", middle, y1, middle, y2, end, y2].join(" ")}
                fill="none" stroke={active ? "var(--accent)" : "var(--chart-neutral)"} opacity={dim(a.id) || dim(b.id) ? 0.15 : 1}
                strokeWidth={active ? 2 : 1} markerEnd={"url(#" + arrow + ")"} />;
            })}
          </svg>
          {positioned.map((n) => <button type="button" key={n.id} title={n.title} aria-pressed={n.id === selected}
            onClick={() => onSelect(n.id)}
            className={cn("absolute flex flex-col justify-center rounded-md border border-border-strong bg-surface px-2.5 text-left transition-opacity hover:border-accent aria-pressed:border-accent aria-pressed:bg-accent-soft", n.accent && "border-l-4 border-l-accent", dim(n.id) && "opacity-55")}
            style={{ left: n.x, top: n.y, width, height }}>
            <span className="w-full truncate text-xs font-medium">{n.title}</span><span className="w-full truncate text-2xs text-fg-muted">{n.detail}</span>
          </button>)}
        </div>
      </div>
    </div>
  </div>;
}

export function connected(edges: GraphEdge[], id: string, direction: "downstream" | "upstream") {
  const seen = new Set([id]);
  const pending = [id];
  while (pending.length) {
    const current = pending.pop();
    for (const edge of edges) {
      const [from, to] = direction === "downstream" ? [edge.from, edge.to] : [edge.to, edge.from];
      if (from === current && !seen.has(to)) {
        seen.add(to);
        pending.push(to);
      }
    }
  }
  seen.delete(id);
  return seen;
}
