import { Grid2X2, Minus, Plus, RotateCcw, RotateCw, View } from "lucide-react";
import type { OrbitControls } from "./studio";

export function OrbitPanel({ controls, update, twoD, onToggle, flatLabel = "2D view" }: {
  controls: OrbitControls;
  update: (update: (controls: OrbitControls) => OrbitControls) => void;
  twoD: boolean;
  onToggle: () => void;
  flatLabel?: string;
}) {
  return <div className="ax-scene-controls" aria-label="Visualization controls">
    <button className="ax-scene-view-toggle" type="button" onClick={onToggle} aria-pressed={twoD}>
      {twoD ? <View aria-hidden="true" /> : <Grid2X2 aria-hidden="true" />}
      {twoD ? "3D view" : flatLabel}
    </button>
    {!twoD && <>
      <button type="button" title="Rotate left" aria-label="Rotate left" onClick={() => update((old) => ({ ...old, angle: old.angle - Math.PI / 12 }))}><RotateCcw aria-hidden="true" /></button>
      <button type="button" title="Rotate right" aria-label="Rotate right" onClick={() => update((old) => ({ ...old, angle: old.angle + Math.PI / 12 }))}><RotateCw aria-hidden="true" /></button>
      <button type="button" title="Zoom out" aria-label="Zoom out" disabled={controls.zoom <= 0.7} onClick={() => update((old) => ({ ...old, zoom: Math.max(0.7, old.zoom - 0.18) }))}><Minus aria-hidden="true" /></button>
      <button type="button" title="Zoom in" aria-label="Zoom in" disabled={controls.zoom >= 2} onClick={() => update((old) => ({ ...old, zoom: Math.min(2, old.zoom + 0.18) }))}><Plus aria-hidden="true" /></button>
      <button type="button" title="Reset view" aria-label="Reset view" onClick={() => update((old) => ({ angle: 0, zoom: 1, revision: old.revision + 1 }))}><span className="ax-scene-reset" aria-hidden="true" /></button>
    </>}
  </div>;
}
