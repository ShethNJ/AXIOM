import { useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useElementWidth } from "@/lib/useElementWidth";
import { cn } from "@/lib/utils";
import { classStyle } from "./classes";
import { axisValue, clamp, leverList, usd } from "./fmt";
import { EvidenceList, ProvenanceNote, Segmented, TipBox, TipRow, ViewToggle } from "./shared";
import type { DecisionData, Sweep } from "./types";

export interface I2DecisionMapProps {
  /** decision.json (bench/research_lab/interactive, one cpath.engine.voi.rank_questions call per cell). */
  data: DecisionData;
  /** Sweep id to show first ("prior_cost" or "rate_day"); default: the first sweep. */
  initialSweep?: string;
  /** Facet index to show first, or "all" for small multiples; default: the facet holding the project's own value. */
  initialFacet?: number | "all";
  className?: string;
}

type Cell = Sweep["cells"][number];
const LEFT = 64;
const BOTTOM = 40;
const TOP = 22;

function baseFacet(sw: Sweep): number {
  const i = sw.facet.values.findIndex((v) => sw.facet.base_value != null && v === sw.facet.base_value);
  return i >= 0 ? i : 0;
}

/**
 * I2: where the decision engine chooses to act now, ask, reserve + ask or wait. Each cell is one engine call over a
 * two-parameter grid; a third parameter is a facet (selector, or all facets as small multiples). Hover or focus a cell
 * (arrow keys move) for every option's expected total cost and each question's net value of information.
 */
export function I2DecisionMap({ data, initialSweep, initialFacet, className }: I2DecisionMapProps) {
  const uid = useId();
  const [ref, measured] = useElementWidth<HTMLDivElement>();
  const width = measured || 720;
  const [sweepId, setSweepId] = useState(initialSweep && data.sweeps.some((s) => s.id === initialSweep) ? initialSweep : data.sweeps[0]?.id);
  const sw = data.sweeps.find((s) => s.id === sweepId) ?? data.sweeps[0];
  const [facetSel, setFacetSel] = useState<number | "all">(initialFacet ?? (sw ? baseFacet(sw) : 0));
  const [active, setActive] = useState<{ f: number; xi: number; yi: number } | null>(null);
  const [hover, setHover] = useState<{ f: number; xi: number; yi: number } | null>(null);
  const [table, setTable] = useState(false);
  const svgRef = useRef<SVGSVGElement>(null);

  const index = useMemo(() => {
    const m = new Map<string, Cell>();
    for (const c of sw?.cells ?? []) m.set(`${c.f}:${c.xi}:${c.yi}`, c);
    return m;
  }, [sw]);

  if (!sw) return <p className="text-xs text-fg-subtle">decision.json has no sweeps.</p>;
  const nx = sw.x.values.length;
  const ny = sw.y.values.length;
  const facets = facetSel === "all" ? sw.facet.values.map((_, i) => i) : [Math.min(facetSel, sw.facet.values.length - 1)];
  const cols = facets.length;
  const gap = 20;
  const panelW = Math.max((width - LEFT - gap * (cols - 1)) / cols, 120);
  const cell = Math.max(Math.min(panelW / nx, 40), 8);
  const panelH = cell * ny;
  const H = TOP + panelH + BOTTOM;
  const bx = sw.x.base_value != null ? sw.x.values.indexOf(sw.x.base_value) : -1;
  const by = sw.y.base_value != null ? sw.y.values.indexOf(sw.y.base_value) : -1;
  const bf = baseFacet(sw);
  const shownPos = hover ?? active ?? (bx >= 0 && by >= 0 ? { f: bf, xi: bx, yi: by } : { f: facets[0], xi: 0, yi: 0 });
  const focusPos = active ?? { f: facets[0], xi: bx >= 0 ? bx : 0, yi: by >= 0 ? by : 0 };
  const shown = index.get(`${shownPos.f}:${shownPos.xi}:${shownPos.yi}`);
  const used = [...new Set(sw.cells.filter((c) => facets.includes(c.f)).map((c) => c.class))];
  const order = data.classes.filter((c) => used.includes(c)).concat(used.filter((c) => !data.classes.includes(c)));

  const panelX = (k: number) => LEFT + k * (panelW + gap);
  const cx = (k: number, xi: number) => panelX(k) + xi * cell;
  const cy = (yi: number) => TOP + (ny - 1 - yi) * cell; // y grows upwards

  const moveFocus = (pos: { f: number; xi: number; yi: number }) => {
    setActive(pos);
    const el = svgRef.current?.querySelector<SVGGElement>(`[data-cell="${pos.f}:${pos.xi}:${pos.yi}"]`);
    el?.focus();
  };
  const onKey = (e: KeyboardEvent<SVGGElement>, c: Cell) => {
    const d: Record<string, [number, number]> = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] };
    const step = d[e.key];
    if (!step) return;
    e.preventDefault();
    moveFocus({ f: c.f, xi: clamp(c.xi + step[0], 0, nx - 1), yi: clamp(c.yi + step[1], 0, ny - 1) });
  };
  const describe = (c: Cell) =>
    `${sw.x.label} ${axisValue(sw.x.values[c.xi], sw.x.unit)}, ${sw.y.label} ${axisValue(sw.y.values[c.yi], sw.y.unit)}, ${sw.facet.label} ${axisValue(sw.facet.values[c.f], sw.facet.unit)}: ${classStyle(c.class).label}, expected total ${usd(c.value)} (modeled)`;

  const hoverCell = hover ? index.get(`${hover.f}:${hover.xi}:${hover.yi}`) : undefined;
  const tipK = hover ? facets.indexOf(hover.f) : -1;
  const tipLeft = hover && tipK >= 0 ? clamp(cx(tipK, hover.xi) + cell + 8, 0, Math.max(width - 320, 0)) : 0;
  const tipTop = hover ? clamp(cy(hover.yi) - 40, 0, Math.max(H - 120, 0)) : 0;

  return (
    <figure className={cn("flex min-w-0 flex-col gap-3", className)} aria-labelledby={`${uid}-t`}>
      <figcaption className="flex flex-col gap-0.5">
        <div id={`${uid}-t`} className="t-section">
          When asking, reserving or acting is the engine's choice
        </div>
        <div className="t-caption">
          Each cell is one call of the Axiom decision engine (criticalpath-v5, voi.rank_questions: joint belief, {data.baseline.belief}) on {data.project.name}. The
          colour is the action it chooses; hover or focus a cell for the expected total cost of every option and the value of each question. Grid axes are ordinal (not to
          scale). All $ are modeled values.
        </div>
      </figcaption>

      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        {data.sweeps.length > 1 && (
          <Segmented
            label="Sweep"
            value={sw.id}
            onChange={(v) => {
              setSweepId(v);
              const next = data.sweeps.find((s) => s.id === v);
              setFacetSel(next ? baseFacet(next) : 0);
              setActive(null);
              setHover(null);
            }}
            options={data.sweeps.map((s) => ({ value: s.id, label: s.title }))}
          />
        )}
        <Segmented
          label={sw.facet.label}
          value={facetSel}
          onChange={(v) => {
            setFacetSel(v);
            setActive(null);
            setHover(null);
          }}
          options={[
            ...sw.facet.values.map((v, i) => ({ value: i as number | "all", label: `${axisValue(v, sw.facet.unit)}${i === bf ? " (project)" : ""}` })),
            { value: "all" as const, label: "all (small multiples)" },
          ]}
        />
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-fg-muted" aria-label="Legend">
        {order.map((c) => {
          const s = classStyle(c);
          return (
            <span key={c} className="inline-flex items-center gap-1.5">
              <svg width="18" height="14" aria-hidden>
                <rect x="1" y="1" width="16" height="12" rx="2" fill={s.fill} />
                <text x="9" y="10.5" textAnchor="middle" fontSize="8" fontWeight="600" fill={s.ink}>
                  {s.glyph}
                </text>
              </svg>
              {s.label}
            </span>
          );
        })}
        <span className="inline-flex items-center gap-1.5">
          <svg width="18" height="14" aria-hidden>
            <rect x="1.5" y="1.5" width="15" height="11" rx="2" fill="none" stroke="var(--fg)" strokeWidth="2" />
          </svg>
          project's own parameters
        </span>
        <span className="inline-flex items-center gap-1.5">
          <svg width="10" height="10" aria-hidden>
            <circle cx="5" cy="5" r="3" fill="var(--fg)" />
          </svg>
          decided by the two-step lookahead
        </span>
        <ViewToggle table={table} onChange={setTable} />
      </div>

      {table ? (
        <DecisionTable sw={sw} facets={facets} />
      ) : (
        <div ref={ref} className="relative w-full" onPointerLeave={() => setHover(null)}>
          <svg ref={svgRef} width={width} height={H} role="group" aria-label={`${sw.title}: the engine's chosen action per cell`} className="block">
            <text transform={`translate(12 ${TOP + panelH / 2}) rotate(-90)`} textAnchor="middle" className="fill-fg-muted text-[11px]">
              {sw.y.label}
            </text>
            {facets.map((f, k) => (
              <g key={f}>
                <text x={panelX(k)} y={TOP - 8} className="fill-fg text-[11px] font-medium">
                  {sw.facet.label}: {axisValue(sw.facet.values[f], sw.facet.unit)}
                </text>
                {k === 0 &&
                  sw.y.values.map((v, yi) =>
                    ny <= 14 || yi % Math.ceil(ny / 12) === 0 ? (
                      <text key={yi} x={LEFT - 6} y={cy(yi) + cell / 2 + 3} textAnchor="end" className="fill-fg-subtle text-[10px] tabular">
                        {axisValue(v, sw.y.unit)}
                      </text>
                    ) : null,
                  )}
                {sw.x.values.map((v, xi) =>
                  cell >= 26 || xi % Math.ceil(26 / cell) === 0 ? (
                    <text key={xi} x={cx(k, xi) + cell / 2} y={TOP + panelH + 14} textAnchor="middle" className="fill-fg-subtle text-[10px] tabular">
                      {axisValue(v, sw.x.unit)}
                    </text>
                  ) : null,
                )}
                <text x={panelX(k) + (nx * cell) / 2} y={TOP + panelH + 32} textAnchor="middle" className="fill-fg-muted text-[11px]">
                  {sw.x.label}
                </text>
                {sw.cells
                  .filter((c) => c.f === f)
                  .map((c) => {
                    const s = classStyle(c.class);
                    const isFocus = focusPos.f === f && focusPos.xi === c.xi && focusPos.yi === c.yi;
                    const isShown = shownPos.f === f && shownPos.xi === c.xi && shownPos.yi === c.yi;
                    const isBase = f === bf && c.xi === bx && c.yi === by;
                    const X = cx(k, c.xi);
                    const Y = cy(c.yi);
                    return (
                      <g
                        key={`${c.xi}:${c.yi}`}
                        data-cell={`${f}:${c.xi}:${c.yi}`}
                        data-class={c.class}
                        role="img"
                        tabIndex={isFocus ? 0 : -1}
                        aria-label={describe(c)}
                        onPointerEnter={() => setHover({ f, xi: c.xi, yi: c.yi })}
                        onFocus={() => setActive({ f, xi: c.xi, yi: c.yi })}
                        onKeyDown={(e) => onKey(e, c)}
                        className="outline-none"
                      >
                        <rect x={X + 1} y={Y + 1} width={cell - 2} height={cell - 2} rx={2} fill={s.fill} opacity={isShown ? 0.82 : 1} />
                        {cell >= 16 && (
                          <text x={X + cell / 2} y={Y + cell / 2 + 3.5} textAnchor="middle" fontSize={Math.min(10, cell / 2.6)} fontWeight={600} fill={s.ink}>
                            {s.glyph}
                          </text>
                        )}
                        {c.rule === "two-step" && <circle cx={X + cell - 5} cy={Y + 5} r={2} fill="var(--fg)" />}
                        {isBase && <rect x={X + 1} y={Y + 1} width={cell - 2} height={cell - 2} rx={2} fill="none" stroke="var(--fg)" strokeWidth={2} />}
                        {isShown && <rect x={X} y={Y} width={cell} height={cell} rx={3} fill="none" stroke="var(--ring)" strokeWidth={2} />}
                      </g>
                    );
                  })}
              </g>
            ))}
          </svg>
          {hoverCell && (
            <TipBox left={tipLeft} top={tipTop} width={312}>
              <CellDetails sw={sw} c={hoverCell} compact />
            </TipBox>
          )}
        </div>
      )}

      <section aria-live="polite" aria-label="Cell details" className="rounded-md border border-border p-3 text-xs" data-testid="cell-details">
        {shown ? <CellDetails sw={sw} c={shown} /> : <p className="text-fg-subtle">No cell selected.</p>}
      </section>
      <div className="grid gap-3 text-xs md:grid-cols-2">
        {data.questions.map((q) => (
          <div key={q.id}>
            <div className="mb-1 text-fg-muted">
              {q.id}: reveals {q.latent} ({q.owner_role}); project cost {usd(q.cost_usd)}, answer after {q.delay_days} d
            </div>
            <EvidenceList items={q.evidence} />
          </div>
        ))}
      </div>
      <ProvenanceNote provenance={data.provenance} />
    </figure>
  );
}

function CellDetails({ sw, c, compact }: { sw: Sweep; c: Cell; compact?: boolean }) {
  const s = classStyle(c.class);
  const opts = [...c.options].sort((a, b) => (a.value ?? Infinity) - (b.value ?? Infinity));
  return (
    <div className="space-y-1">
      <div className="text-fg-muted">
        {sw.x.label} <span className="font-medium text-fg tabular">{axisValue(sw.x.values[c.xi], sw.x.unit)}</span> · {sw.y.label}{" "}
        <span className="font-medium text-fg tabular">{axisValue(sw.y.values[c.yi], sw.y.unit)}</span> · {sw.facet.label}{" "}
        <span className="font-medium text-fg tabular">{axisValue(sw.facet.values[c.f], sw.facet.unit)}</span>
      </div>
      <div className="font-semibold text-fg">
        Engine chooses: {s.label}
        {c.question_id ? ` (${c.question_id})` : ""}
        {c.reserve.length ? `, hold ${c.reserve.join(", ")}` : ""}
        {c.lever_ids_now.length ? `, buy ${leverList(c.lever_ids_now)}` : ""}
        {c.rule === "two-step" ? " · two-step rule" : ""}
      </div>
      <div className="text-fg-muted">Expected total cost per option (purchases + question + hold + expected delay loss, modeled $):</div>
      {opts.map((o) => (
        <TipRow key={o.option} strong={o.chosen} value={usd(o.value)} label={`${o.option}${o.chosen ? " (chosen)" : ""}${!compact && o.detail ? `: ${o.detail}` : ""}`} />
      ))}
      {c.two_step && <TipRow value={usd(c.two_step.value)} label="two-step lookahead value" />}
      <div className="pt-1 text-fg-muted">Value of information (net = cost of acting now minus best ask; gross ignores the question's price):</div>
      {c.questions.map((q) => (
        <TipRow
          key={q.question_id}
          value={usd(q.net_value)}
          label={`net, ${q.question_id}${compact ? "" : ` · gross ${usd(q.gross_value)} · if free and instant ${usd(q.value_if_free_and_instant)} · answer day ${q.answer_day}`}${q.dont_chase ? ` · not worth chasing: ${q.dont_chase}` : ""}`}
        />
      ))}
      {c.needs_human_reason && <p className="text-danger">Needs a human: {c.needs_human_reason}</p>}
    </div>
  );
}

function DecisionTable({ sw, facets }: { sw: Sweep; facets: number[] }) {
  const rows = sw.cells.filter((c) => facets.includes(c.f));
  const qids = [...new Set(rows.flatMap((c) => c.questions.map((q) => q.question_id)))];
  return (
    <div className="max-h-[28rem] overflow-auto">
      <table className="w-full text-xs tabular">
        <caption className="sr-only">{sw.title}: chosen action per grid point</caption>
        <thead className="sticky top-0 bg-surface text-left text-fg-subtle">
          <tr className="border-b border-border">
            <th className="py-1.5 pr-2 font-medium">{sw.facet.label}</th>
            <th className="px-2 font-medium">{sw.y.label}</th>
            <th className="px-2 font-medium">{sw.x.label}</th>
            <th className="px-2 font-medium">Chosen action</th>
            <th className="px-2 font-medium">Expected total (modeled $)</th>
            <th className="px-2 font-medium">Act now (modeled $)</th>
            {qids.map((q) => (
              <th key={q} className="px-2 font-medium">
                Net value {q}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((c) => (
            <tr key={`${c.f}:${c.xi}:${c.yi}`} className="border-b border-border">
              <td className="py-1 pr-2">{axisValue(sw.facet.values[c.f], sw.facet.unit)}</td>
              <td className="px-2">{axisValue(sw.y.values[c.yi], sw.y.unit)}</td>
              <td className="px-2">{axisValue(sw.x.values[c.xi], sw.x.unit)}</td>
              <td className="px-2">
                {classStyle(c.class).label}
                {c.rule === "two-step" ? " (two-step)" : ""}
              </td>
              <td className="px-2">{usd(c.value)}</td>
              <td className="px-2">{usd(c.act.value)}</td>
              {qids.map((q) => (
                <td key={q} className="px-2">
                  {usd(c.questions.find((x) => x.question_id === q)?.net_value)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
