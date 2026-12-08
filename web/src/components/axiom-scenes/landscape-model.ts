import {
  BufferGeometry, BoxGeometry, Float32BufferAttribute, Group, Mesh, MeshBasicMaterial, MeshStandardMaterial,
  OctahedronGeometry, RingGeometry, Vector3,
} from "three";
import type { SweepCell } from "@/api/mission";
import type { SceneContext } from "./SceneHost";
import { cellKey, policyColor, sweepValue, type DecisionLandscapeProps } from "./scene-types";
import { color, createStage, interaction, line, orbitView, release, segments, type OrbitControls } from "./studio";

export interface LandscapeModelOptions extends DecisionLandscapeProps {
  orbit: OrbitControls;
  onHover: (cell: SweepCell | undefined) => void;
}

const width = 8.3;
const depth = 6.0;

function coordinates(samples: number[], extent: number) {
  const start = samples[0];
  const range = samples[samples.length - 1] - start;
  const inset = samples.length > 1 ? extent / samples.length : extent;
  const position = (value: number) => range ? ((value - start) / range - 0.5) * (extent - inset) : 0;
  return new Map(samples.map((value, index) => [
    value,
    {
      at: position(value),
      low: index === 0 ? -extent / 2 : position((value + samples[index - 1]) / 2),
      high: index === samples.length - 1 ? extent / 2 : position((value + samples[index + 1]) / 2),
    },
  ]));
}

function terrain(cells: readonly SweepCell[]) {
  const graph = new Group();
  const sample = new Map<string, { cell: SweepCell; target: Vector3 }>();
  const usable = [...new Map(cells.filter((cell) => sweepValue(cell) !== undefined).map((cell) => [cellKey(cell), cell])).values()];
  const limit = Math.max(1, ...usable.map((cell) => sweepValue(cell) ?? 0));
  const low = Math.min(0, ...usable.map((cell) => sweepValue(cell) ?? 0));
  const xs = [...new Set(usable.map((cell) => cell.x))].sort((a, b) => a - b);
  const ys = [...new Set(usable.map((cell) => cell.y))].sort((a, b) => a - b);
  const gridX = coordinates(xs, width);
  const gridY = coordinates(ys, depth);
  const tops: number[] = [];
  const topColors: number[] = [];
  const sides: number[] = [];
  const sideColors: number[] = [];
  const graticule: Vector3[] = [];
  const policyLines: Vector3[] = [];
  const byCell = new Map(usable.map((cell) => [cellKey(cell), cell]));
  const ground = -0.08;

  for (const cell of usable) {
    const x = gridX.get(cell.x);
    const y = gridY.get(cell.y);
    const value = sweepValue(cell);
    if (!x || !y || value === undefined) continue;
    const normalized = (value - low) / (limit - low);
    const height = 0.12 + normalized * 2.9;
    const hue = policyColor(cell);
    const paint = color(hue, 0.43 + normalized * 0.31);
    const glass = color(hue, 0.19 + normalized * 0.28);
    const shade = color("#0e2a23");
    const a = new Vector3(x.low, height, -y.low);
    const b = new Vector3(x.high, height, -y.low);
    const c = new Vector3(x.high, height, -y.high);
    const d = new Vector3(x.low, height, -y.high);
    sample.set(cellKey(cell), { cell, target: new Vector3(x.at, height, -y.at) });
    for (const p of [a, b, d, b, c, d]) {
      tops.push(p.x, p.y, p.z);
      topColors.push(paint.r, paint.g, paint.b);
    }
    const walls = [[a, b], [b, c], [c, d], [d, a]];
    for (const [index, [p, q]] of walls.entries()) {
      const below = p.clone().setY(ground);
      const belowNext = q.clone().setY(ground);
      for (const vertex of [p, below, q, q, below, belowNext]) {
        sides.push(vertex.x, vertex.y, vertex.z);
        const tint = vertex.y === ground ? shade : glass;
        sideColors.push(tint.r, tint.g, tint.b);
      }
      graticule.push(p.clone().add(new Vector3(0, 0.009, 0)), q.clone().add(new Vector3(0, 0.009, 0)));
      const next = index === 0 ? { x: cell.x, y: ys[ys.indexOf(cell.y) - 1] }
        : index === 1 ? { x: xs[xs.indexOf(cell.x) + 1], y: cell.y }
        : index === 2 ? { x: cell.x, y: ys[ys.indexOf(cell.y) + 1] }
        : { x: xs[xs.indexOf(cell.x) - 1], y: cell.y };
      const adjacent = byCell.get(cellKey(next));
      if (adjacent && adjacent.choice !== cell.choice) {
        policyLines.push(p.clone().add(new Vector3(0, 0.018, 0)), q.clone().add(new Vector3(0, 0.018, 0)));
      }
    }
  }

  function mesh(positions: number[], shades: number[]) {
    const geometry = new BufferGeometry();
    geometry.setAttribute("position", new Float32BufferAttribute(positions, 3));
    geometry.setAttribute("color", new Float32BufferAttribute(shades, 3));
    geometry.computeVertexNormals();
    return new Mesh(geometry, new MeshStandardMaterial({ vertexColors: true, metalness: 0.07, roughness: 0.86 }));
  }
  const top = mesh(tops, topColors);
  graph.add(mesh(sides, sideColors), top);
  graph.add(segments(graticule, "#d0efe0", 0.33), segments(policyLines, "#f6f4d8", 0.82));
  const base = new Mesh(new BoxGeometry(width + 0.55, 0.17, depth + 0.55), new MeshStandardMaterial({ color: "#173d32", roughness: 0.87 }));
  base.position.y = ground - 0.09;
  graph.add(base);
  graph.add(line([
    new Vector3(-4.42, ground, -3.27), new Vector3(-4.42, ground, 3.27),
    new Vector3(4.42, ground, 3.27), new Vector3(4.42, ground, -3.27), new Vector3(-4.42, ground, -3.27),
  ], "#638f7e", 0.53));
  const ticks = [...gridX.values()].flatMap(({ at }) => [new Vector3(at, ground, 3.27), new Vector3(at, ground, 3.45)]);
  ticks.push(...[...gridY.values()].flatMap(({ at }) => [new Vector3(-4.42, ground, -at), new Vector3(-4.61, ground, -at)]));
  graph.add(segments(ticks, "#bad8ca", 0.62));
  return { graph, top, usable, sample };
}

export function buildScene(context: SceneContext<LandscapeModelOptions>) {
  const stage = createStage(context, { span: 9.0, target: new Vector3(0, 0.93, 0) });
  const orbit = orbitView(stage.camera, stage.cameraTarget, 0.54, 0.65);
  let previous: readonly SweepCell[] | undefined;
  let data: ReturnType<typeof terrain> | undefined;
  let hovered: SweepCell | undefined;
  const marker = new Group();
  const ring = new Mesh(new RingGeometry(0.16, 0.19, 36), new MeshBasicMaterial({ color: "#ecffe7", toneMapped: false, depthTest: false }));
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = 0.024;
  const gem = new Mesh(new OctahedronGeometry(0.096, 0), new MeshBasicMaterial({ color: "#f1ffdf", toneMapped: false, depthTest: false }));
  gem.position.y = 0.48;
  marker.add(ring, gem, line([new Vector3(0, 0.03, 0), gem.position], "#f6ffed", 0.95));
  marker.renderOrder = 9;
  ring.renderOrder = 9;
  gem.renderOrder = 10;
  stage.root.add(marker);

  const pointer = interaction(context, stage.camera, (caster) => {
    if (!data) return undefined;
    const hit = caster.intersectObject(data.top)[0]?.faceIndex;
    return hit === undefined || hit === null ? undefined : data.usable[Math.floor(hit / 2)];
  }, (cell) => {
    hovered = cell;
    context.current().onHover(cell);
  }, (cell) => context.current().onSelect?.(cell), orbit.drag);

  return {
    resize: stage.resize,
    frame() {
      const options = context.current();
      if (previous !== options.cells) {
        if (data) {
          stage.root.remove(data.graph);
          release(data.graph);
        }
        data = terrain(options.cells);
        stage.root.add(data.graph);
        previous = options.cells;
      }
      orbit.update(options.orbit);
      const selected = hovered ?? options.selected;
      const at = selected && data?.sample.get(cellKey(selected));
      marker.visible = !!at;
      if (at) marker.position.copy(at.target);
      stage.render();
    },
    dispose() {
      pointer.dispose();
      stage.dispose();
    },
  };
}
