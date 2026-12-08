import { useState } from "react";
import { formatMetric, type Split } from "./data";
import distributionRaw from "./records/distributions.json?raw";

type PolicyRow = [string, string, number, string];
type ScheduleRow = [string, string, number | null, boolean, boolean, string];
type Source<T> = { source: string; rows: T[] };
const raw = JSON.parse(distributionRaw) as { c5: Source<PolicyRow>; gaps: Record<"heldout" | "diagnostic", Source<ScheduleRow>> };
const benchmarks = { "baseline-greedy-one-step": "Greedy one-step", "baseline-act-now": "Act immediately", "ablation-no-reservations": "Without reservations" };
type Observation = { id: string; value: number; source: string; detail: string };

function policyItems(policy: keyof typeof benchmarks): Observation[] {
  const reference = new Map(raw.c5.rows.filter((row) => row[1] === "criticalpath-v5").map((row) => [row[0], row]));
  return raw.c5.rows.filter((row) => row[1] === policy).flatMap(([id, , regret, run]) => {
    const match = reference.get(id);
    return match ? [{ id, value: match[2] - regret, source: `${match[3]} / ${run}`, detail: `Axiom ${formatMetric(match[2], "regret")} · ${benchmarks[policy]} ${formatMetric(regret, "regret")}` }] : [];
  });
}

function scheduleItems(split: "heldout" | "diagnostic"): Observation[] {
  const data = raw.gaps[split];
  return data.rows.flatMap(([id, family, gap, verified, seenDuringDevelopment, dataset]) => {
    if (dataset !== "JSPLib" || !verified || gap === null || !Number.isFinite(gap) || (split === "heldout" && seenDuringDevelopment)) return [];
    return [{ id, value: gap, source: data.source, detail: `${family} family · verified schedule` }];
  });
}

export function Distribution({ kind, split }: { kind: "c5" | "scheduling"; split: Split }) {
  const [policy, setPolicy] = useState<keyof typeof benchmarks>("baseline-greedy-one-step");
  const [selection, setSelection] = useState<number>();
  const paired = kind === "c5";
  const sourceSplit = split === "diagnostic" ? "diagnostic" : "heldout";
  const observations = (paired ? policyItems(policy) : scheduleItems(sourceSplit)).sort((a, b) => a.value - b.value);
  if (!observations.length) return null;
  const activeIndex = Math.min(selection ?? Math.floor(observations.length / 2), observations.length - 1);
  const selected = observations[activeIndex];
  const threshold = paired ? 0 : .05;
  const lower = Math.min(0, observations[0].value);
  const upper = Math.max(threshold, observations.at(-1)!.value);
  const plotWidth = 768;
  const plotHeight = 172;
  const px = (index: number) => 13 + index * 742 / Math.max(1, observations.length - 1);
  const py = (value: number) => 150 - (value - lower) * 134 / (upper - lower || 1);
  const valueLabel = (value: number) => formatMetric(value, paired ? "regret" : "joint");
  const countBelow = observations.filter((item) => paired ? item.value < threshold : item.value <= threshold).length;
  const countEqual = observations.filter((item) => item.value === threshold).length;

  return (
    <article className="rx-distribution" aria-label={paired ? "Paired regret distribution" : "Makespan gap distribution"}>
      <div className="rx-dist-head">
        <div><p className="fx-eyebrow">Item-level results</p><h3>{paired ? "Where the policies differ" : "How far each schedule is from the reference"}</h3></div>
        {paired && <label>Comparator<select value={policy} onChange={(event) => { setPolicy(event.target.value as keyof typeof benchmarks); setSelection(undefined); }}>
          {Object.entries(benchmarks).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label>}
      </div>
      <p>{paired ? "Axiom’s modeled regret minus the comparator’s regret on the same held-out CIB C5 item. Negative differences favor Axiom." : `${sourceSplit === "heldout" ? "Unexposed held-out" : "Diagnostic"} JSPLib schedules that passed verification, ordered by their gap to the benchmark reference.`} Each dot is an observed item.</p>
      <div className="rx-dist-layout">
        <div>
          <div className="rx-dist-plot-row"><div className="rx-dist-axis" aria-hidden="true"><span>{valueLabel(upper)}</span><span>{valueLabel(lower)}</span></div>
          <svg viewBox={`0 0 ${plotWidth} ${plotHeight}`} preserveAspectRatio="none" role="img" aria-label="Observed items ordered by value" className="rx-dist-plot"
            onClick={(event) => { const rect = event.currentTarget.getBoundingClientRect(); const x = (event.clientX - rect.left) / rect.width * plotWidth; const place = Math.round((x - 13) / 742 * (observations.length - 1)); setSelection(Math.max(0, Math.min(place, observations.length - 1))); }}>
            {Array.from({ length: 4 }, (_, index) => 16 + index * 134 / 3).map((y) => <line key={y} x1="0" x2={plotWidth} y1={y} y2={y} className="rx-dist-grid" />)}
            <line x1="0" x2={plotWidth} y1={py(threshold)} y2={py(threshold)} className="rx-dist-threshold" />
            {observations.map((item, index) => <circle key={item.id} cx={px(index)} cy={py(item.value)} r={3} className={item.value > threshold ? "rx-dist-above" : "rx-dist-below"} />)}
            <line x1={px(activeIndex)} x2={px(activeIndex)} y1="0" y2={plotHeight} className="rx-dist-select" />
            <circle cx={px(activeIndex)} cy={py(selected.value)} r={5} className="rx-dist-active" />
          </svg></div>
          <label className="rx-dist-slider"><span>Inspect an observed item</span><input type="range" min="1" max={observations.length} value={activeIndex + 1} onChange={(event) => setSelection(event.target.valueAsNumber - 1)} /><output>{activeIndex + 1}/{observations.length}</output></label>
        </div>
        <div className="rx-dist-item" aria-live="polite">
          <p className="fx-eyebrow">{selected.id}</p><strong>{valueLabel(selected.value)}</strong><span>{selected.detail}</span>
          <small>{paired ? `${countBelow} lower, ${countEqual} tied, ${observations.length - countBelow - countEqual} higher` : `${countBelow} of ${observations.length} within ${valueLabel(threshold)}`}</small>
          <details><summary>{paired ? "Source run IDs" : "Source record file"}</summary><code>{selected.source}</code></details>
        </div>
      </div>
    </article>
  );
}
