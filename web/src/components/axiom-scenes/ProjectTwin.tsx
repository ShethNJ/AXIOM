import { useState } from "react";
import { OrbitPanel } from "./OrbitPanel";
import { SceneHost } from "./SceneHost";
import type { ProjectTwinProps, TwinNode } from "./scene-types";
import { activityKind, adjacentNodes, finishShift } from "./twin-data";
import { useOrbitControls } from "./useOrbitControls";
import "./scenes.css";

const loadTwin = () => import("./twin-model");

function ScheduleList({ nodes, selected, onSelect }: { nodes: readonly TwinNode[]; selected?: string; onSelect: (id: string) => void }) {
  const groups = [...new Set(nodes.map((node) => node.group || "Project"))];
  return <div className="ax-scene-schedule" tabIndex={0} aria-label="Project activity list">
    {groups.map((group) => <div key={group}>
      <h3>{group}</h3>
      <ul>
        {nodes.filter((node) => (node.group || "Project") === group).map((node) => {
          const difference = finishShift(node);
          return <li key={node.id}><button type="button"
            data-tone={difference && difference > 0 ? "late" : node.critical ? "binding" : "baseline"}
            aria-pressed={node.id === selected} onClick={() => onSelect(node.id)}>
            <i aria-hidden="true" />
            <span>{node.label}</span>
            {node.finish !== undefined && <small>Day {node.finish}</small>}
          </button></li>;
        })}
      </ul>
    </div>)}
  </div>;
}

export default function ProjectTwin({ nodes, edges, selected: controlled, onSelect }: ProjectTwinProps) {
  const [selected, setSelected] = useState<string>();
  const [hovered, setHovered] = useState<string>();
  const [twoD, setTwoD] = useState(false);
  const { controls, update } = useOrbitControls();
  const selection = controlled ?? selected;
  const detail = nodes.find((node) => node.id === (hovered ?? selection));
  const shift = detail ? finishShift(detail) : undefined;
  const linkedFrom = detail ? adjacentNodes(edges, detail.id, "upstream") : undefined;
  const linkedTo = detail ? adjacentNodes(edges, detail.id, "downstream") : undefined;

  if (!nodes.length) return <div className="ax-scene-empty" role="status">Project schedule data is unavailable.</div>;

  function select(id: string) {
    setSelected(id);
    onSelect?.(id);
  }

  const list = <ScheduleList nodes={nodes} selected={selection} onSelect={select} />;
  return <div className="ax-analytical-scene">
    <div className="ax-scene-statusbar">
      <div className="ax-scene-legend" aria-label="Dependencies legend">
        <span><i data-tone="binding" />Binding</span>
        <span><i data-tone="late" />Delayed</span>
        <span><i data-tone="baseline" />Other activities</span>
      </div>
      <span>Project dependencies</span>
    </div>
    {twoD ? <div className="ax-scene ax-scene--flat">{list}</div> : <SceneHost
      label="Project Digital Twin. Drag to orbit, or use the view controls below."
      kind="twin"
      load={loadTwin}
      options={{ nodes, edges, selected: selection, onSelect: select, orbit: controls, onHover: setHovered }}
      fallback={list}
    />}
    <div className="ax-scene-foot">
      <OrbitPanel controls={controls} update={update} twoD={twoD} onToggle={() => { setTwoD(!twoD); setHovered(undefined); }} flatLabel="Activity list" />
      <p>{twoD ? "Select an activity to trace its dependencies." : "Drag to orbit. Select an activity to trace dependencies."}</p>
    </div>
    <div className="ax-twin-inspector">
      {detail ? <>
        <div><small>{detail.group ?? "Activity"} · {activityKind(detail)}</small><strong>{detail.label}</strong></div>
        <dl>
          {detail.start !== undefined && <div><dt>Starts</dt><dd>Day {detail.start}</dd></div>}
          {detail.finish !== undefined && <div><dt>Finishes</dt><dd>Day {detail.finish}</dd></div>}
          {shift !== undefined && <div><dt>Finish shift</dt><dd data-tone={shift > 0 ? "late" : undefined}>{shift === 0 ? "Unchanged" : `${shift > 0 ? "+" : ""}${shift}d`}</dd></div>}
          <div><dt>Dependencies</dt><dd>{linkedFrom?.size ?? 0} upstream · {linkedTo?.size ?? 0} downstream</dd></div>
        </dl>
      </> : <p>Scheduled activities follow their dependency order. Raised activities finish later than in the baseline schedule.</p>}
    </div>
  </div>;
}

export type { TwinEdge, TwinNode } from "./scene-types";
