import { useMemo, useState, type CSSProperties, type KeyboardEvent } from "react";
import type { SweepCell } from "@/api/mission";
import { OrbitPanel } from "./OrbitPanel";
import { SceneHost } from "./SceneHost";
import { cellKey, policyColor, policyLabel, sweepValue, type DecisionLandscapeProps } from "./scene-types";
import { useOrbitControls } from "./useOrbitControls";
import "./scenes.css";

const loadLandscape = () => import("./landscape-model");
const decimal = new Intl.NumberFormat("en-US", { maximumFractionDigits: 3 });
const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });

function axisValue(value: number, label: string) {
  if (/probability|uncertainty/i.test(label)) return `${decimal.format(value * 100)}%`;
  return /usd|cost|penalty|consequence/i.test(label) ? dollars.format(value) : decimal.format(value);
}

function CellGrid({ cells, xLabel, yLabel, selected, onSelect }: DecisionLandscapeProps) {
  const xs = [...new Set(cells.map((item) => item.x))].sort((a, b) => a - b);
  const ys = [...new Set(cells.map((item) => item.y))].sort((a, b) => b - a);
  const index = new Map(cells.map((cell) => [cellKey(cell), cell]));
  const defaultCell = cells[0] && cellKey(cells[0]);
  const [focused, setFocused] = useState<string>();
  const focus = focused && index.has(focused) ? focused : selected && index.has(cellKey(selected)) ? cellKey(selected) : defaultCell;

  function move(event: KeyboardEvent<HTMLButtonElement>, row: number, column: number) {
    const direction = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] }[event.key];
    if (!direction) return;
    event.preventDefault();
    const next = cellKey({ x: xs[column + direction[1]], y: ys[row + direction[0]] });
    const table = event.currentTarget.closest("table");
    const button = table && [...table.querySelectorAll<HTMLButtonElement>("button[data-cell]")].find((item) => item.dataset.cell === next);
    if (button) {
      setFocused(next);
      button.focus();
    }
  }

  return <div className="ax-landscape-grid" tabIndex={0} aria-label="Decision sweep heatmap">
    <table>
      <caption>{yLabel} by {xLabel} · Use arrow keys to navigate cells.</caption>
      <thead><tr><th scope="col">{yLabel}</th>{xs.map((x) => <th scope="col" key={x}>{axisValue(x, xLabel)}</th>)}</tr></thead>
      <tbody>{ys.map((y, row) => <tr key={y}><th scope="row">{axisValue(y, yLabel)}</th>
        {xs.map((x, column) => {
          const key = cellKey({ x, y });
          const cell = index.get(key);
          const value = cell && sweepValue(cell);
          return <td key={x}>{cell && <button
            type="button"
            style={{ "--cell-tone": policyColor(cell) } as CSSProperties}
            data-cell={key}
            tabIndex={key === focus ? 0 : -1}
            title={policyLabel(cell)}
            aria-label={`${xLabel} ${axisValue(x, xLabel)}, ${yLabel} ${axisValue(y, yLabel)}, ${policyLabel(cell)}${value === undefined ? "" : ", " + dollars.format(value)}`}
            aria-pressed={!!selected && cellKey(selected) === key}
            onClick={() => onSelect?.(cell)}
            onFocus={() => setFocused(key)}
            onKeyDown={(event) => move(event, row, column)}
          ><span aria-hidden="true">{policyLabel(cell).slice(0, 1)}</span></button>}</td>;
        })}
      </tr>)}</tbody>
    </table>
  </div>;
}

export default function DecisionLandscape({ cells: rawCells, xLabel, yLabel, selected: controlled, onSelect }: DecisionLandscapeProps) {
  const cells = useMemo(() => [...new Map(rawCells.map((item) => [cellKey(item), item])).values()], [rawCells]);
  const [selection, setSelection] = useState<SweepCell>();
  const [hovered, setHovered] = useState<SweepCell>();
  const [twoD, setTwoD] = useState(false);
  const { controls, update } = useOrbitControls();
  const selected = cells.find((cell) => cell.x === (controlled ?? selection)?.x && cell.y === (controlled ?? selection)?.y);
  const active = cells.find((cell) => cell.x === hovered?.x && cell.y === hovered?.y) ?? selected ?? cells[0];
  const legend = [...new Map(cells.map((cell) => [policyLabel(cell), policyColor(cell)])).entries()];
  const value = active && sweepValue(active);
  const voc = active?.value_usd === undefined && active?.voc_usd !== undefined;
  const quantity = voc ? "Value of computation bound" : "Expected cost and loss";
  function select(cell: SweepCell) {
    setSelection(cell);
    onSelect?.(cell);
  }

  if (!active) return <div className="ax-scene-empty" role="status">Decision sweep data is unavailable.</div>;

  const grid = <CellGrid cells={cells} xLabel={xLabel} yLabel={yLabel} selected={selected} onSelect={select} />;
  return <div className="ax-analytical-scene">
    <div className="ax-scene-statusbar">
      <div className="ax-scene-legend" aria-label="Policy legend">
        {legend.map(([label, hue]) => <span key={label}><i style={{ backgroundColor: hue }} />{label}</span>)}
      </div>
      <span>{quantity}</span>
    </div>
    {twoD ? <div className="ax-scene ax-scene--flat">{grid}</div> : <SceneHost
      label="Decision Landscape. Height represents the modeled dollar value. Drag to orbit or use the view controls below."
      kind="landscape"
      load={loadLandscape}
      options={{ cells, xLabel, yLabel, selected: active, onSelect: select, orbit: controls, onHover: setHovered }}
      fallback={grid}
    />}
    <div className="ax-scene-foot">
      <OrbitPanel controls={controls} update={update} twoD={twoD} onToggle={() => { setTwoD(!twoD); setHovered(undefined); }} />
      <p>{twoD ? "Select a cell to inspect the computed result." : "Height shows modeled value. Each tile is one evaluated scenario."}</p>
    </div>
    <div className="ax-twin-inspector ax-landscape-inspector">
      <div><small>Recommended policy</small><strong>{policyLabel(active)}</strong></div>
      <dl>
        <div><dt>{xLabel}</dt><dd>{axisValue(active.x, xLabel)}</dd></div>
        <div><dt>{yLabel}</dt><dd>{axisValue(active.y, yLabel)}</dd></div>
        {value !== undefined && <div><dt>{quantity}</dt><dd>{dollars.format(value)}</dd></div>}
        {active.act_usd !== undefined && <div><dt>Act-now cost and loss</dt><dd>{dollars.format(active.act_usd)}</dd></div>}
        {active.cost_usd !== undefined && <div><dt>Model call cost</dt><dd>{dollars.format(active.cost_usd)}</dd></div>}
      </dl>
      {active.rationale && <p>{active.rationale}</p>}
    </div>
  </div>;
}

export type { DecisionLandscapeProps };
