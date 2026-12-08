import { useId, useMemo, useState, type ReactNode } from "react";
import { LegendItem } from "@/components/charts/ChartFrame";
import { CHART } from "@/components/charts/palette";
import { useElementWidth } from "@/lib/useElementWidth";
import { cn } from "@/lib/utils";
import { clamp, leverList, niceMax, pct, subsetKey, usd, usdK } from "./fmt";
import { EvidenceList, ProvenanceNote, Segmented, TipBox, TipRow, ViewToggle } from "./shared";
import type { Claim, FrontierData, SubsetRow } from "./types";

export interface I1FrontierProps {
  /** frontier.json (bench/research_lab/interactive, cpath.engine.chance outputs). */
  data: FrontierData;
  /** Initial reliability target; defaults to the project's reliability_target fact (else the grid's middle). */
  initialTarget?: number;
  /** Initial toggled lever set; defaults to the engine's accepted set at the initial target. */
  initialLevers?: string[];
  /** Plot height in px (axis band added). */
  height?: number;
  className?: string;
}

const M = { top: 18, right: 20, bottom: 44, left: 54 };

/**
 * I1: cost-reliability Pareto frontier of the demo project's recovery levers, from the actual risk engine.
 * Every lever subset is a dot (modeled P(on time) on the search sample vs modeled cost); the engine's frontier is the
 * amber step line; dominated sets are hollow grey. The target slider shows the engine's chance-constrained answer at
 * that target (claims validated on fresh samples with a one-sided Wilson lower bound; "not accepted" kept visible).
 * The lever toggles select any of the subsets and show its in-sample, out-of-sample and exact reliability.
 */
export function I1Frontier({ data, initialTarget, initialLevers, height = 300, className }: I1FrontierProps) {
  const uid = useId();
  const [ref, measured] = useElementWidth<HTMLDivElement>();
  const width = measured || 720;
  const targets = data.targets;
  const defaultTarget = initialTarget ?? data.target_fact?.minimum ?? targets[Math.floor(targets.length / 2)]?.target;
  const nearestIdx = (t: number | undefined) =>
    t === undefined ? 0 : targets.reduce((best, r, i) => (Math.abs(r.target - t) < Math.abs(targets[best].target - t) ? i : best), 0);
  const [tIdx, setTIdx] = useState(() => nearestIdx(defaultTarget));
  const bySubset = useMemo(() => new Map(data.subsets.map((s) => [s.key, s])), [data.subsets]);
  const [levers, setLevers] = useState<string[]>(() => {
    if (initialLevers) return initialLevers;
    const acc = targets[nearestIdx(defaultTarget)]?.accepted_key;
    return acc ? (bySubset.get(acc)?.lever_ids ?? []) : [];
  });
  const contractIdx = Math.max(0, data.expected_loss.findIndex((e) => e.is_contract_fact));
  const [rateIdx, setRateIdx] = useState(contractIdx);
  const [hover, setHover] = useState<string | null>(null);
  const [table, setTable] = useState(false);

  const trow = targets[tIdx];
  const sel = bySubset.get(subsetKey(levers));
  const el = data.expected_loss[rateIdx];
  const det = data.deterministic_plan ? bySubset.get(data.deterministic_plan.key) : undefined;

  const plotW = Math.max(width - M.left - M.right, 240);
  const H = height + M.top + M.bottom;
  const xMax = niceMax(Math.max(...data.subsets.map((s) => s.cost_usd), 1) * 1.03);
  const x = (v: number) => M.left + (v / xMax) * plotW;
  const y = (p: number) => M.top + (1 - p) * height;
  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * xMax);
  const yTicks = [0, 0.25, 0.5, 0.75, 1];

  let step = "";
  data.frontier.forEach((p, i) => {
    step += i === 0 ? `M${x(p.cost_usd)},${y(p.p_on_time)}` : `H${x(p.cost_usd)}V${y(p.p_on_time)}`;
  });

  const toggle = (id: string) => setLevers((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));
  const hovered = hover ? bySubset.get(hover) : undefined;

  const claimMark = (c: Claim) => {
    const v = c.validation;
    const acc = c.verdict === "accepted";
    const cx = x(c.cost_usd);
    const s = 5.5;
    return (
      <g
        key={`claim-${c.rank}`}
        data-testid={`claim-${c.rank}`}
        tabIndex={0}
        role="img"
        aria-label={`Claim ${c.rank}: ${leverList(c.lever_ids)}, ${usd(c.cost_usd)} modeled, ${c.verdict}; validated ${pct(v.p_hat)} on time, one-sided lower bound ${pct(v.lcb)} on ${v.n} fresh samples`}
        onPointerEnter={() => setHover(c.key)}
        onPointerLeave={() => setHover(null)}
        onFocus={() => setHover(c.key)}
        onBlur={() => setHover(null)}
        onClick={() => setLevers(c.lever_ids)}
        className="cursor-pointer outline-none"
      >
        <line x1={cx} x2={cx} y1={y(v.lcb)} y2={y(v.p_hat)} stroke={CHART.whisker} strokeWidth={1.5} />
        <line x1={cx - 4} x2={cx + 4} y1={y(v.lcb)} y2={y(v.lcb)} stroke={CHART.whisker} strokeWidth={1.5} />
        <rect
          x={cx - s}
          y={y(v.p_hat) - s}
          width={2 * s}
          height={2 * s}
          transform={`rotate(45 ${cx} ${y(v.p_hat)})`}
          fill={acc ? CHART.accent : CHART.surface}
          stroke={CHART.whisker}
          strokeWidth={1.5}
        />
        <circle cx={cx} cy={y(v.p_hat)} r={13} fill="transparent" />
        <text x={cx + 9} y={y(v.p_hat) - 7} className="fill-fg text-[10px] font-medium">
          {c.rank}. {c.verdict === "accepted" ? "accepted" : c.passed ? "validated, costlier" : "not accepted"}
        </text>
      </g>
    );
  };

  const tipLeft = hovered ? clamp(x(hovered.cost_usd) + 14, 0, Math.max(width - 300, 0)) : 0;
  const tipTop = hovered ? clamp(y(hovered.search.p_on_time) - 20, 0, Math.max(H - 200, 0)) : 0;

  return (
    <figure className={cn("flex min-w-0 flex-col gap-3", className)} aria-labelledby={`${uid}-t`}>
      <figcaption className="flex flex-col gap-0.5">
        <div id={`${uid}-t`} className="t-section">
          How much reliability each modeled dollar buys
        </div>
        <div className="t-caption">
          Axiom risk engine (criticalpath-v5) on {data.project.name}, milestone {data.project.milestone_name} by day {data.project.required_day}: every one
          of {data.subsets.length} lever sets bought today, P(on time) on {data.subsets[0]?.search.n ?? "n/a"} search samples. Reliability is
          modeled under synthetic distributions for a fixed lever set, not an adaptive policy. All $ are modeled values.
        </div>
      </figcaption>

      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <label className="flex items-center gap-2 text-xs text-fg-muted" htmlFor={`${uid}-target`}>
          Reliability target
          <input
            id={`${uid}-target`}
            type="range"
            min={0}
            max={targets.length - 1}
            step={1}
            value={tIdx}
            onChange={(e) => setTIdx(Number(e.target.value))}
            aria-valuetext={trow ? pct(trow.target, 0) : undefined}
            className="w-44 accent-[var(--chart-accent)]"
          />
          <span className="w-10 font-semibold text-fg tabular">{trow ? pct(trow.target, 0) : "n/a"}</span>
        </label>
        {data.target_fact && (
          <button
            type="button"
            className="h-7 rounded-md border border-border-strong px-2 text-xs text-fg-muted hover:bg-surface-2"
            onClick={() => setTIdx(nearestIdx(data.target_fact?.minimum))}
          >
            Owner's target ({pct(data.target_fact.minimum, 0)}, {data.target_fact.fact_id})
          </button>
        )}
        {data.expected_loss.length > 0 && (
          <Segmented
            label="Delay cost for the expected-loss optimum"
            value={rateIdx}
            onChange={setRateIdx}
            options={data.expected_loss.map((e, i) => ({ value: i, label: `${usdK(e.usd_per_day)}/day${e.is_contract_fact ? " (contract)" : ""}` }))}
          />
        )}
      </div>

      <fieldset className="flex flex-wrap gap-1.5">
        <legend className="mb-1 text-xs text-fg-muted">Lever set (toggle to inspect any of the {data.subsets.length} sets)</legend>
        {data.levers.map((lv) => {
          const on = levers.includes(lv.id);
          return (
            <label
              key={lv.id}
              className={cn(
                "flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-1 text-xs",
                on ? "border-accent bg-accent-soft text-fg" : "border-border-strong bg-surface text-fg-muted",
              )}
              title={lv.evidence.map((e) => `“${e.quote}” (${e.fact_id}, ${e.doc_id})`).join("\n")}
            >
              <input type="checkbox" checked={on} onChange={() => toggle(lv.id)} className="accent-[var(--chart-accent)]" />
              <span className="font-medium">{lv.name}</span>
              <span className="tabular text-fg-subtle">{usd(lv.price_today_usd)}</span>
            </label>
          );
        })}
        <button type="button" className="h-7 rounded-md px-2 text-xs text-fg-muted hover:bg-surface-2" onClick={() => setLevers([])}>
          Clear
        </button>
      </fieldset>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-fg-muted">
        <LegendItem mark="line" color={CHART.accent}>
          Pareto frontier (search sample)
        </LegendItem>
        <LegendItem mark="ring" color={CHART.inkMuted}>
          dominated set
        </LegendItem>
        <LegendItem mark="diamond" color={CHART.whisker}>
          engine's claims at the target (whisker to the validated lower bound)
        </LegendItem>
        {el && !el.needs_human && (
          <LegendItem mark="bar" color={CHART.accent}>
            min cost + E[delay loss]
          </LegendItem>
        )}
        <ViewToggle table={table} onChange={setTable} />
      </div>

      {table ? (
        <SubsetTable data={data} selectedKey={sel?.key} />
      ) : (
        <div ref={ref} className="relative w-full" onPointerLeave={() => setHover(null)}>
          <svg width={width} height={H} role="group" aria-label="Cost versus modeled chance of finishing on time, one dot per lever set" className="block">
            {yTicks.map((t) => (
              <g key={`y${t}`}>
                <line x1={M.left} x2={M.left + plotW} y1={y(t)} y2={y(t)} stroke={CHART.grid} strokeWidth={1} />
                <text x={M.left - 6} y={y(t) + 3} textAnchor="end" className="fill-fg-subtle text-[10px] tabular">
                  {pct(t, 0)}
                </text>
              </g>
            ))}
            {xTicks.map((t) => (
              <text key={`x${t}`} x={x(t)} y={M.top + height + 16} textAnchor="middle" className="fill-fg-subtle text-[10px] tabular">
                {usdK(t)}
              </text>
            ))}
            <text x={M.left + plotW / 2} y={H - 6} textAnchor="middle" className="fill-fg-muted text-[11px]">
              Cost of the lever set bought today (modeled $)
            </text>
            <text transform={`translate(12 ${M.top + height / 2}) rotate(-90)`} textAnchor="middle" className="fill-fg-muted text-[11px]">
              Modeled P(on time)
            </text>
            {trow && (
              <g>
                <line x1={M.left} x2={M.left + plotW} y1={y(trow.target)} y2={y(trow.target)} stroke="var(--fg-muted)" strokeWidth={1} />
                <text x={M.left + 4} y={y(trow.target) - 4} className="fill-fg-muted text-[10px]">
                  target {pct(trow.target, 0)}
                </text>
              </g>
            )}
            {data.subsets
              .filter((s) => s.dominated)
              .map((s) => (
                <circle key={s.key} cx={x(s.cost_usd)} cy={y(s.search.p_on_time)} r={3.5} fill={CHART.surface} stroke={CHART.inkMuted} strokeWidth={1} opacity={0.8} />
              ))}
            <path d={step} fill="none" stroke={CHART.accent} strokeWidth={2} />
            {data.subsets
              .filter((s) => !s.dominated)
              .map((s) => (
                <circle key={s.key} cx={x(s.cost_usd)} cy={y(s.search.p_on_time)} r={4} fill={CHART.accent} stroke={CHART.surface} strokeWidth={2} />
              ))}
            {det && (
              <g>
                <circle cx={x(det.cost_usd)} cy={y(det.report.p_on_time)} r={6} fill={CHART.surface} stroke={CHART.ink} strokeWidth={1.5} />
                <text x={x(det.cost_usd) + 9} y={y(det.report.p_on_time) + 14} className="fill-fg text-[10px]">
                  on time on paper (nominal durations): {pct(det.report.p_on_time)} modeled
                </text>
              </g>
            )}
            {el && !el.needs_human && el.validation && el.cost_usd !== undefined && (
              <g>
                <rect x={x(el.cost_usd) - 6} y={y(el.validation.p_on_time) - 6} width={12} height={12} fill="none" stroke={CHART.accent} strokeWidth={2} />
                <text x={x(el.cost_usd) + 9} y={y(el.validation.p_on_time) - 8} className="fill-fg text-[10px]">
                  min E[loss] at {usdK(el.usd_per_day)}/day
                </text>
              </g>
            )}
            {trow?.claims.map(claimMark)}
            {sel && (
              <circle cx={x(sel.cost_usd)} cy={y(sel.search.p_on_time)} r={9} fill="none" stroke={CHART.ink} strokeWidth={2} data-testid="selected-ring" />
            )}
            {/* hit layer: 24px targets for every set (hover = tooltip, click = select) */}
            {data.subsets.map((s) => (
              <circle
                key={`hit-${s.key}`}
                cx={x(s.cost_usd)}
                cy={y(s.search.p_on_time)}
                r={12}
                fill="transparent"
                onPointerEnter={() => setHover(s.key)}
                onClick={() => setLevers(s.lever_ids)}
                className="cursor-pointer"
              />
            ))}
          </svg>
          {hovered && (
            <TipBox left={tipLeft} top={tipTop} width={300}>
              <SubsetTip s={hovered} />
            </TipBox>
          )}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <section aria-live="polite" aria-label="Selected lever set" className="rounded-md border border-border p-3 text-xs">
          <h4 className="mb-1.5 font-semibold text-fg">Selected: {leverList(levers)}</h4>
          {sel ? <SubsetTip s={sel} /> : <p className="text-fg-subtle">This combination is not in the exported candidate set.</p>}
        </section>
        <section aria-live="polite" aria-label="Engine answer at the target" className="rounded-md border border-border p-3 text-xs">
          {trow ? <TargetPanel row={trow} onPick={setLevers} bySubset={bySubset} /> : <p>No target exported.</p>}
          {el && !el.needs_human && el.validation && (
            <p className="mt-2 border-t border-border pt-2 text-fg-muted">
              <span className="font-medium text-fg">Expected-loss optimum at {usd(el.usd_per_day)}/day</span>
              {el.is_contract_fact && data.delay_cost_fact ? ` (contract fact ${data.delay_cost_fact.fact_id})` : ""}: {leverList(el.lever_ids)},{" "}
              {usd(el.cost_usd)} + expected delay loss {usd(el.validation.expected_delay_loss_usd)} = {usd(el.validation.expected_loss_usd)} expected total (fresh n ={" "}
              {el.validation.n}), {pct(el.validation.p_on_time)} on time. Modeled $.
            </p>
          )}
          {el?.needs_human && <p className="mt-2 text-danger">Expected-loss optimum not computed: {el.reason}</p>}
        </section>
      </div>
      {(data.target_fact || data.delay_cost_fact) && (
        <div className="grid gap-3 text-xs md:grid-cols-2">
          {data.target_fact && (
            <div>
              <div className="mb-1 text-fg-muted">Owner's reliability target ({data.target_fact.fact_id})</div>
              <EvidenceList items={[data.target_fact]} />
            </div>
          )}
          {data.delay_cost_fact && (
            <div>
              <div className="mb-1 text-fg-muted">Delay cost ({data.delay_cost_fact.fact_id})</div>
              <EvidenceList items={[data.delay_cost_fact]} />
            </div>
          )}
        </div>
      )}
      <ProvenanceNote provenance={data.provenance} />
    </figure>
  );
}

function SubsetTip({ s }: { s: SubsetRow }) {
  const ci = (c?: [number, number] | null) => (c ? ` (95% ${pct(c[0])} to ${pct(c[1])})` : "");
  return (
    <div className="space-y-0.5">
      <div className="mb-1 font-medium text-fg">{leverList(s.lever_ids)}</div>
      <TipRow strong value={usd(s.cost_usd)} label="cost (modeled $)" />
      <TipRow value={`${pct(s.search.p_on_time)}${ci(s.search.p_on_time_ci95)}`} label={`on time, search sample n = ${s.search.n}`} />
      <TipRow value={`${pct(s.report.p_on_time)}${ci(s.report.p_on_time_ci95)}`} label={`on time, fresh samples n = ${s.report.n} (out of sample)`} />
      {s.exact && <TipRow value={pct(s.exact.p_on_time, 2)} label="on time, exact enumeration" />}
      <TipRow value={`day ${s.new_earliest_day}`} label="earliest finish at nominal durations" />
      <TipRow value={s.report.expected_days_late?.toFixed(2) ?? "n/a"} label="expected days late (fresh samples)" />
      {s.report.expected_total_loss_usd != null && <TipRow value={usd(s.report.expected_total_loss_usd)} label="cost + expected delay loss (contract rate)" />}
      <div className="pt-1 text-fg-subtle">{s.dominated ? "Dominated: another set costs no more and is on time at least as often." : "On the Pareto frontier."}</div>
    </div>
  );
}

function TargetPanel({ row, onPick, bySubset }: { row: FrontierData["targets"][number]; onPick: (ids: string[]) => void; bySubset: Map<string, SubsetRow> }) {
  const acc = row.claims.find((c) => c.verdict === "accepted");
  let head: ReactNode;
  if (acc) head = <>Accepted at {pct(row.target, 0)}: {leverList(acc.lever_ids)}, {usd(acc.cost_usd)} (modeled)</>;
  else if (row.status === "unreachable") head = <>Unreachable at {pct(row.target, 0)}: no lever set reaches it on the search sample</>;
  else head = <>No candidate validated at {pct(row.target, 0)}</>;
  return (
    <div>
      <h4 className={cn("mb-1.5 font-semibold", acc ? "text-fg" : "text-danger")}>{head}</h4>
      {row.claims.length > 0 && (
        <table className="w-full tabular">
          <caption className="sr-only">Candidates fixed before validation</caption>
          <thead className="text-left text-fg-subtle">
            <tr>
              <th className="font-medium">#</th>
              <th className="font-medium">Cost</th>
              <th className="font-medium">Search</th>
              <th className="font-medium">Fresh</th>
              <th className="font-medium">LCB</th>
              <th className="font-medium">Verdict</th>
            </tr>
          </thead>
          <tbody>
            {row.claims.map((c) => (
              <tr key={c.rank} className="border-t border-border">
                <td>
                  <button type="button" className="underline-offset-2 hover:underline" onClick={() => onPick(c.lever_ids)} title={leverList(c.lever_ids)}>
                    {c.rank}
                  </button>
                </td>
                <td>{usd(c.cost_usd)}</td>
                <td>{pct(c.p_on_time_search)}</td>
                <td>{pct(c.validation.p_hat)}</td>
                <td>{pct(c.validation.lcb)}</td>
                <td className={cn(!c.passed && "font-medium text-danger")}>{c.passed ? c.verdict : `✕ ${c.verdict}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {row.claims[0] && (
        <p className="mt-1.5 text-fg-subtle">
          The {row.claims.length} cheapest distinct candidates on the search sample were fixed before validation; each was re-estimated on its own {row.claims[0].validation.n}{" "}
          fresh samples with a one-sided Wilson lower bound at alpha {row.claims[0].validation.alpha.toFixed(4)} (Bonferroni, k = {row.claims[0].validation.k}).
        </p>
      )}
      {row.status === "unreachable" && row.best_achievable.validation && (
        <p className="mt-1 text-fg-muted">
          Best achievable: {leverList(row.best_achievable.lever_ids)} ({usd(row.best_achievable.cost_usd)}), {pct(row.best_achievable.validation.p_hat)} on fresh samples, lower bound{" "}
          {pct(row.best_achievable.validation.lcb)}.
        </p>
      )}
      {row.notes.map((n) => (
        <p key={n} className="mt-1 text-fg-muted">
          {n}
        </p>
      ))}
      {acc && !bySubset.has(acc.key) && <p className="text-danger">Accepted set missing from the subset table.</p>}
    </div>
  );
}

function SubsetTable({ data, selectedKey }: { data: FrontierData; selectedKey?: string }) {
  const ci = (c?: [number, number] | null) => (c ? `${pct(c[0])} to ${pct(c[1])}` : "");
  return (
    <div className="max-h-[28rem] overflow-auto">
      <table className="w-full text-xs tabular">
        <caption className="sr-only">Every lever set: cost and modeled chance of finishing on time</caption>
        <thead className="sticky top-0 bg-surface text-left text-fg-subtle">
          <tr className="border-b border-border">
            <th className="py-1.5 pr-2 font-medium">Lever set</th>
            <th className="px-2 font-medium">Cost (modeled $)</th>
            <th className="px-2 font-medium">P search</th>
            <th className="px-2 font-medium">P fresh (95% CI)</th>
            <th className="px-2 font-medium">P exact</th>
            <th className="px-2 font-medium">Finish (nominal)</th>
            <th className="px-2 font-medium">Frontier</th>
          </tr>
        </thead>
        <tbody>
          {data.subsets.map((s) => (
            <tr key={s.key} className={cn("border-b border-border", s.key === selectedKey && "bg-accent-soft")}>
              <td className="py-1 pr-2">{leverList(s.lever_ids)}</td>
              <td className="px-2">{usd(s.cost_usd)}</td>
              <td className="px-2">{pct(s.search.p_on_time)}</td>
              <td className="px-2">
                {pct(s.report.p_on_time)} <span className="text-fg-subtle">{ci(s.report.p_on_time_ci95)}</span>
              </td>
              <td className="px-2">{s.exact ? pct(s.exact.p_on_time, 2) : "n/a"}</td>
              <td className="px-2">day {s.new_earliest_day}</td>
              <td className="px-2">{s.dominated ? "dominated" : "frontier"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
