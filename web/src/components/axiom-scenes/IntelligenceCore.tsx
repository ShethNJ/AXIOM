import { useState } from "react";
import { Box, Sparkles } from "lucide-react";
import { SceneHost } from "./SceneHost";
import { stages, type CoreProps, type CoreStage } from "./scene-types";
import "./scenes.css";

const loadCore = () => import("./core-model");

export default function IntelligenceCore({ active: controlled, onSelect, onHover }: CoreProps) {
  const [selected, setSelected] = useState<CoreStage>("evidence");
  const [hovered, setHovered] = useState<CoreStage>();
  const [scattered, setScattered] = useState(false);
  const active = controlled ?? selected;
  function select(stage: CoreStage) {
    setSelected(stage);
    onSelect?.(stage);
  }
  function hover(stage: CoreStage | undefined) {
    setHovered(stage);
    onHover?.(stage);
  }
  const display = stages.find((item) => item.id === (hovered ?? active)) ?? stages[0];
  function toggleScatter() {
    setScattered((value) => !value);
  }
  return <div className="ax-core-experience" role="group" aria-label="Intelligence Core">
    <SceneHost
      label="Emerald bridge sculpture"
      kind="core"
      load={loadCore}
      options={{ active: hovered ?? active, onHover: hover, scattered, onScatter: toggleScatter }}
      fallback={<img className="ax-bridge-poster" src={`${import.meta.env.BASE_URL}emerald-bridge.webp`} alt="" width={840} height={660} />}
    >
      <button type="button" className="ax-bridge-toggle" onClick={toggleScatter} aria-pressed={scattered}>
        {scattered ? <Box size={16} /> : <Sparkles size={16} />}
        {scattered ? "Reassemble" : "Scatter particles"}
      </button>
      <p className="ax-bridge-hint">Move your pointer over the bridge</p>
    </SceneHost>
    <div className="ax-core-labels" aria-label="How Axiom reaches a decision">
      {stages.map((stage) => <button
        type="button"
        key={stage.id}
        data-stage={stage.id}
        data-highlight={display.id === stage.id}
        aria-pressed={active === stage.id}
        onClick={() => select(stage.id)}
        onPointerEnter={(event) => { if (event.pointerType === "mouse") hover(stage.id); }}
        onPointerLeave={() => hover(undefined)}
        onFocus={() => hover(stage.id)}
        onBlur={() => hover(undefined)}
      ><i aria-hidden="true" />{stage.title}</button>)}
    </div>
    <p className="fx-core-caption" aria-live="polite">{display.description}</p>
  </div>;
}

export type { CoreStage };
