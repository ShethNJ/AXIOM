import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChartNoAxesCombined } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { Link } from "react-router-dom";
import { isReplay } from "@/api/config";
import { missions, type Sweep, type SweepCell } from "@/api/mission";
import { useDebounced } from "@/lib/useDebounced";
import { money, pct, readAsset } from "./data";

const DecisionLandscape = lazy(() => import("@/components/axiom-scenes/DecisionLandscape"));
const STANDARD_COST = 0.05;
const descriptions: Record<string, string> = {
  "act now": "Buy the recovery the engine selected at this project day and delay cost.",
  "reserve+ask": "Hold transport capacity while confirming the transformer date. The answer determines whether to buy the option.",
  ask: "Get the answer first, then choose a recovery based on what the supplier confirms.",
  wait: "Defer action at this point in the modeled project.",
  "do nothing": "Accept the modeled delay loss at this point rather than paying for a recovery.",
  invoke_llm: "The modeled upper bound on the value of a second interpretation meets the specified call cost.",
  skip: "The modeled upper bound on a second interpretation is below the specified call cost.",
};
const choiceLabel = (choice: string) => ({ "reserve+ask": "Reserve and ask", invoke_llm: "Consider a model call", skip: "Skip the model call" }[choice] ?? choice);

export function DecisionExperience({ embedded = false }: { embedded?: boolean }) {
  const [kind, setKind] = useState<"project" | "voc">("project");
  const [selected, setSelected] = useState<SweepCell>();
  const [cost, setCost] = useState(STANDARD_COST);
  const debouncedCost = useDebounced(cost, 300);
  const isProject = kind === "project";
  const sweepCost = isProject ? STANDARD_COST : debouncedCost;
  const replay = isReplay();
  const data = useQuery({ queryKey: ["flagship", "sweep", kind, sweepCost, replay], staleTime: 60_000, retry: false, placeholderData: keepPreviousData,
    queryFn: async ({ signal }) => {
      try {
        const sweep = isProject
          ? await missions.sweep("day", "delay_cost_usd_per_day", {}, signal)
          : await missions.sweep("p_misinterpretation", "consequence_usd", { model_cost_usd: sweepCost }, signal);
        return { sweep, kind, recorded: replay };
      } catch (error) {
        if (signal.aborted || sweepCost !== STANDARD_COST) throw error;
        const saved = await readAsset<Record<"project" | "voc", Sweep>>("v6/flagship-sweeps.json", signal);
        return { sweep: saved[kind], kind, recorded: true };
      }
    } });
  const asset = data.data?.kind === kind ? data.data : undefined;
  const cells = asset?.sweep.cells ?? [];
  const preferred = isProject ? cells.find((cell) => cell.choice === "reserve+ask") : cells[Math.floor(cells.length / 2)];
  const point = cells.find((cell) => cell.x === selected?.x && cell.y === selected?.y) ?? preferred ?? cells[0];
  const xs = asset?.sweep.xs ?? [];
  const ys = asset?.sweep.ys ?? [];
  const xText = isProject ? "Project day" : "Interpretation uncertainty";
  const yText = isProject ? "Cost of delay per day" : "Consequence of a wrong decision";
  const formatX = (x: number) => isProject ? `Day ${x}` : pct(x);
  function changeAxis(axis: "x" | "y", value: number) {
    if (!point) return;
    const next = cells.find((cell) => cell.x === (axis === "x" ? value : point.x) && cell.y === (axis === "y" ? value : point.y));
    if (next) setSelected(next);
  }
  return <section id="decision-landscape" className={embedded ? "fx-landscape fx-landscape-embedded" : "fx-wrap fx-section fx-landscape"}>
    <div className="fx-section-head"><div><p className="fx-eyebrow"><ChartNoAxesCombined size={15} /> Decision Landscape</p><h2>When does the best move change?</h2></div><p>{isProject ? "Explore the relationship between timing and delay cost. Height shows modeled cost and loss, and color shows the selected action." : "Explore whether another model call could be worth its cost. Height shows the modeled value bound, and color shows which side of the threshold each point falls on."}</p></div>
    <div className="fx-lab-layout">
      <div className="fx-lab-visual"><div className="fx-lab-visual-top"><span>{isProject ? "Project economics" : "Value of computation"}</span><span>{asset?.recorded ? "Recorded engine sweep" : asset ? "Live engine sweep" : "Decision boundary"}</span></div>
        {cells.length ? <Suspense fallback={<div className="fx-scene-wait">Loading decision landscape…</div>}><DecisionLandscape cells={cells} xLabel={xText} yLabel={yText} selected={point} onSelect={setSelected} /></Suspense> : <div className="fx-scene-wait" role="status">{data.isError ? "The decision sweep could not be loaded." : "Calculating the decision landscape…"}</div>}
      </div>
      <aside className="fx-lab-controls"><div className="fx-lab-title"><div><p className="fx-eyebrow">Model assumptions</p><h3>Choose a point</h3></div></div>
        <div className="fx-switcher" aria-label="Decision model"><button type="button" aria-pressed={isProject} onClick={() => { setKind("project"); setSelected(undefined); }}>Project</button><button type="button" aria-pressed={!isProject} onClick={() => { setKind("voc"); setSelected(undefined); }}>Model calls</button></div>
        <label className="fx-range"><span>{xText}</span><output>{point ? formatX(point.x) : "—"}</output><input type="range" aria-label={xText} min={0} max={Math.max(xs.length - 1, 0)} value={point ? xs.indexOf(point.x) : 0} disabled={!point} onChange={(event) => changeAxis("x", xs[Number(event.target.value)])} aria-valuetext={point ? formatX(point.x) : undefined} /></label>
        <label className="fx-range"><span>{yText}</span><output>{point ? money(point.y) : "—"}</output><input type="range" aria-label={yText} min={0} max={Math.max(ys.length - 1, 0)} value={point ? ys.indexOf(point.y) : 0} disabled={!point} onChange={(event) => changeAxis("y", ys[Number(event.target.value)])} aria-valuetext={point ? money(point.y) : undefined} /></label>
        {!isProject && <label className="fx-range"><span>Model call cost</span><output>{cost.toLocaleString("en-US", { style: "currency", currency: "USD" })}</output><input type="range" aria-label="Model call cost" min={0.05} max={5} step={0.05} value={cost} disabled={asset?.recorded} onChange={(event) => setCost(Number(event.target.value))} /></label>}
        <div className="fx-point-report" aria-live="polite">
          {point && <><h4>{choiceLabel(point.choice)}</h4><p>{descriptions[point.choice]}</p><dl>
            {point.value_usd != null && <div><dt>Expected cost and loss</dt><dd>{money(point.value_usd)}</dd></div>}
            {point.act_usd != null && <div><dt>Act immediately</dt><dd>{money(point.act_usd)}</dd></div>}
            {point.voc_usd != null && <div><dt>Value bound</dt><dd>{money(point.voc_usd)}</dd></div>}
          </dl></>}
        </div>
        {data.isError && <button className="fx-text-link" type="button" onClick={() => { void data.refetch(); }}>Retry sweep</button>}
      </aside>
    </div>
    <div className="fx-lab-foot"><p className="fx-note">{isProject ? "Exact joint enumeration under synthetic Project Alpha assumptions. Region boundaries follow the sampled engine points." : "The controller compares its value-of-computation bound with model cost. This sweep sends no model requests."}</p>{!embedded && <Link to="/decision-intelligence" className="fx-text-link">Inspect decision records</Link>}</div>
  </section>;
}
