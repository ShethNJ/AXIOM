import {
  BoxGeometry, CylinderGeometry, EdgesGeometry, Group, LineBasicMaterial, LineSegments, Mesh,
  MeshBasicMaterial, MeshStandardMaterial, OctahedronGeometry, RingGeometry, Vector3,
  type BufferGeometry, type ColorRepresentation, type Object3D,
} from "three";
import type { SceneContext, SceneFrame } from "./SceneHost";
import type { ProjectTwinProps, TwinEdge, TwinNode } from "./scene-types";
import { amber, createStage, interaction, line, mint, orbitView, release, segments, type OrbitControls } from "./studio";
import { activityKind, adjacentNodes, finishShift } from "./twin-data";

export interface TwinModelOptions extends ProjectTwinProps {
  orbit: OrbitControls;
  onHover: (id: string | undefined) => void;
}

function architecture(nodes: readonly TwinNode[], edges: readonly TwinEdge[]) {
  const lanes = [...new Set(nodes.map((node) => node.group || "Project"))];
  const depth = new Map<string, number>();
  const incoming = new Map<string, string[]>();
  const ids = new Set(nodes.map((node) => node.id));
  for (const edge of edges) {
    if (ids.has(edge.from) && ids.has(edge.to)) incoming.set(edge.to, [...(incoming.get(edge.to) ?? []), edge.from]);
  }
  for (let pass = 0; pass < nodes.length && depth.size < nodes.length; pass++) {
    for (const { id } of nodes) {
      const upstream = incoming.get(id) ?? [];
      if (!depth.has(id) && upstream.every((id) => depth.has(id))) {
        depth.set(id, upstream.length ? Math.max(...upstream.map((id) => depth.get(id) ?? 0)) + 1 : 0);
      }
    }
  }
  const maxDepth = Math.max(2, ...depth.values());
  const laneWidth = 0.78;
  const step = 1.73;
  const used = new Map<string, number>();
  const positions = nodes.map((node) => {
    const group = node.group || "Project";
    const rank = depth.get(node.id) ?? 0;
    const lane = lanes.indexOf(group);
    const samePosition = group + ":" + rank;
    const duplicate = used.get(samePosition) ?? 0;
    used.set(samePosition, duplicate + 1);
    const z = activityKind(node) === "milestone" ? 0 : (lane - (lanes.length - 1) / 2) * laneWidth + duplicate * 0.56;
    return new Vector3((rank - maxDepth / 2) * step - duplicate * 0.26, 0.12, z);
  });
  return { positions, width: maxDepth * step + 1.92, depth: Math.max(3, lanes.length * laneWidth + 0.95) };
}

function chip(geometry: BufferGeometry, material: MeshStandardMaterial, x: number, y: number, z: number) {
  const mesh = new Mesh(geometry, material);
  mesh.position.set(x, y, z);
  return mesh;
}

function model(node: TwinNode) {
  const object = new Group();
  const kind = activityKind(node);
  const body = new MeshStandardMaterial({ color: "#4e8270", emissive: "#2d6450", emissiveIntensity: 0.18, metalness: 0.38, roughness: 0.53 });
  const light = new MeshStandardMaterial({ color: "#92d7b6", emissive: "#5d9e86", emissiveIntensity: 0.3, metalness: 0.39, roughness: 0.47 });
  const support = new MeshStandardMaterial({ color: "#193e34", metalness: 0.45, roughness: 0.65 });
  object.add(chip(new BoxGeometry(0.7, 0.09, 0.56), support, 0, -0.037, 0));
  if (kind === "review") {
    const papers = new BoxGeometry(0.37, 0.055, 0.33);
    object.add(chip(papers, body, -0.08, 0.07, -0.05), chip(papers, light, 0.04, 0.14, 0.05));
    object.add(segments([
      new Vector3(-0.08, 0.17, 0.04), new Vector3(0.16, 0.17, 0.04),
      new Vector3(-0.08, 0.17, 0.10), new Vector3(0.10, 0.17, 0.10),
    ], "#174735", 0.8));
  } else if (kind === "delivery") {
    object.add(chip(new BoxGeometry(0.43, 0.19, 0.27), body, -0.05, 0.19, 0));
    object.add(chip(new BoxGeometry(0.19, 0.15, 0.26), light, 0.20, 0.16, 0));
    const axle = new CylinderGeometry(0.059, 0.059, 0.35, 8);
    for (const at of [-0.17, 0.17]) {
      const wheel = chip(axle, support, at, 0.081, 0);
      wheel.rotation.x = Math.PI / 2;
      object.add(wheel);
    }
  } else if (kind === "install") {
    const upright = new BoxGeometry(0.075, 0.39, 0.075);
    object.add(chip(upright, body, -0.20, 0.21, 0), chip(upright, body, 0.20, 0.21, 0));
    object.add(chip(new BoxGeometry(0.5, 0.07, 0.17), light, 0, 0.42, 0));
    object.add(chip(new BoxGeometry(0.16, 0.17, 0.18), light, 0.07, 0.20, 0));
  } else if (kind === "milestone") {
    object.add(chip(new CylinderGeometry(0.35, 0.40, 0.14, 6), body, 0, 0.10, 0));
    object.add(chip(new CylinderGeometry(0.23, 0.28, 0.19, 6), light, 0, 0.23, 0));
    const flag = chip(new OctahedronGeometry(0.21), light, 0, 0.52, 0);
    flag.rotation.y = Math.PI / 4;
    object.add(flag);
  } else {
    const kit = chip(new BoxGeometry(0.41, 0.30, 0.32), body, 0, 0.18, 0);
    kit.add(new LineSegments(new EdgesGeometry(kit.geometry), new LineBasicMaterial({ color: "#bedfd0", transparent: true, opacity: 0.4, toneMapped: false })));
    object.add(kit, chip(new BoxGeometry(0.28, 0.045, 0.25), light, 0, 0.36, 0));
  }
  const ringMaterial = new MeshBasicMaterial({ color: mint, transparent: true, opacity: 0, depthWrite: false, toneMapped: false });
  const ring = new Mesh(new RingGeometry(0.38, 0.42, 36), ringMaterial);
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = 0.015;
  object.add(ring);
  const pick = new Mesh(new BoxGeometry(0.73, kind === "milestone" ? 0.92 : 0.69, 0.66), new MeshBasicMaterial({ visible: false }));
  pick.position.y = 0.26;
  pick.userData.id = node.id;
  object.add(pick);
  return { object, body, light, ringMaterial, pick };
}

function slab(width: number, depth: number) {
  const group = new Group();
  group.add(chip(new BoxGeometry(width, 0.11, depth), new MeshStandardMaterial({
    color: "#112e27", metalness: 0.21, roughness: 0.86,
  }), 0, -0.21, 0));
  const blueprint: Vector3[] = [];
  const base = -0.148;
  const hW = width / 2;
  const hD = depth / 2;
  for (let x = -hW + 0.19; x < hW; x += 0.38) blueprint.push(new Vector3(x, base, -hD), new Vector3(x, base, hD));
  for (let z = -hD + 0.19; z < hD; z += 0.38) blueprint.push(new Vector3(-hW, base, z), new Vector3(hW, base, z));
  group.add(segments(blueprint, "#80b59b", 0.18));
  const perimeter = [
    new Vector3(-hW, base, -hD), new Vector3(hW, base, -hD),
    new Vector3(hW, base, hD), new Vector3(-hW, base, hD), new Vector3(-hW, base, -hD),
  ];
  group.add(line(perimeter, "#76b49a", 0.46));
  return group;
}

function cablePoints(from: Vector3, to: Vector3) {
  const a = new Vector3(from.x + 0.28, from.y + 0.02, from.z);
  const b = new Vector3(to.x - 0.28, to.y + 0.02, to.z);
  const mid = a.x + (b.x - a.x) * 0.59;
  return [a, new Vector3(mid, a.y, a.z), new Vector3(mid, b.y, b.z), b];
}

interface ModuleInstance {
  data: TwinNode;
  marker: ReturnType<typeof model>;
  base: Vector3;
  stem: ReturnType<typeof line>;
}

function tone(mod: ModuleInstance, hue: ColorRepresentation, hot: boolean, faded: boolean) {
  mod.marker.body.color.set(hue).multiplyScalar(faded ? 0.31 : 0.46);
  mod.marker.body.emissive.copy(mod.marker.body.color);
  mod.marker.light.color.set(hue).multiplyScalar(faded ? 0.39 : 0.83);
  mod.marker.light.emissive.copy(mod.marker.light.color);
  mod.marker.ringMaterial.color.set(hue);
  mod.marker.ringMaterial.opacity = hot ? 0.95 : 0;
  mod.stem.material.color.set(hue);
}

export function buildScene(context: SceneContext<TwinModelOptions>) {
  const stage = createStage(context, { span: 8.8, target: new Vector3(0, 0.2, 0) });
  const orbit = orbitView(stage.camera, stage.cameraTarget, 0.37, 0.63);
  const { root } = stage;
  let graph = new Group();
  let parts = new Map<string, ModuleInstance>();
  let wires: { edge: TwinEdge; object: ReturnType<typeof line>; binding: boolean }[] = [];
  let targets: Object3D[] = [];
  let hovered: string | undefined;
  let previousSignature = "";
  let previousNodes: readonly TwinNode[] | undefined;
  let previousEdges: readonly TwinEdge[] | undefined;

  function graphFrom(nodes: readonly TwinNode[], edges: readonly TwinEdge[]) {
    root.remove(graph);
    release(graph);
    graph = new Group();
    root.add(graph);
    const map = architecture(nodes, edges);
    parts = new Map();
    targets = [];
    wires = [];
    graph.add(slab(map.width, map.depth));
    nodes.forEach((data, index) => {
      const marker = model(data);
      const base = map.positions[index];
      marker.object.position.copy(base);
      const stem = line([base.clone().setY(-0.13), base], mint, 0.44);
      graph.add(marker.object, stem);
      targets.push(marker.pick);
      parts.set(data.id, { data, marker, base, stem });
    });
    for (const edge of edges) {
      const from = parts.get(edge.from);
      const to = parts.get(edge.to);
      if (!from || !to) continue;
      const object = line(cablePoints(from.base, to.base), mint, 0.24);
      object.frustumCulled = false;
      graph.add(object);
      wires.push({ edge, object, binding: false });
    }
  }

  const controller = interaction(context, stage.camera,
    (caster) => caster.intersectObjects(targets, false)[0]?.object.userData.id as string | undefined,
    (id) => { hovered = id; context.current().onHover(id); },
    (id) => context.current().onSelect?.(id),
    orbit.drag,
  );

  return {
    resize: stage.resize,
    frame({ delta, reduced }: SceneFrame) {
      const { nodes, edges, selected, orbit: controls } = context.current();
      if (nodes !== previousNodes || edges !== previousEdges) {
        const signature = JSON.stringify([nodes.map(({ id, group, kind }) => [id, group, kind]), edges.map(({ from, to }) => [from, to])]);
        if (signature !== previousSignature) {
          graphFrom(nodes, edges);
          previousSignature = signature;
        }
        for (const node of nodes) {
          const part = parts.get(node.id);
          if (part) part.data = node;
        }
        for (const wire of wires) {
          const from = parts.get(wire.edge.from)?.data;
          const to = parts.get(wire.edge.to)?.data;
          const edge = edges.find((edge) => edge.from === wire.edge.from && edge.to === wire.edge.to);
          wire.binding = edge?.binding ?? (!!from?.critical && !!to?.critical && from.finish === to.start);
        }
        previousNodes = nodes;
        previousEdges = edges;
      }
      orbit.update(controls);
      const focus = hovered ?? selected;
      const upstream = focus ? adjacentNodes(edges, focus, "upstream") : new Set<string>();
      const downstream = focus ? adjacentNodes(edges, focus, "downstream") : new Set<string>();
      let changing = false;
      for (const [id, item] of parts) {
        const change = finishShift(item.data) ?? 0;
        const lift = item.base.y + Math.min(1.10, Math.max(0, change) * 0.1);
        const y = item.marker.object.position.y;
        const step = reduced || Math.abs(lift - y) < 0.005 ? lift : y + (lift - y) * Math.max(0.03, Math.min(1, delta * 7));
        item.marker.object.position.y = step;
        changing ||= step !== lift;
        const stems = item.stem.geometry.getAttribute("position");
        stems.setY(1, step);
        stems.needsUpdate = true;
        const related = !focus || id === focus || downstream.has(id) || upstream.has(id);
        tone(item, change > 0 ? amber : change < 0 ? "#a9f0ab" : item.data.critical ? mint : "#659c89", id === focus, !related);
      }
      for (const wire of wires) {
        const a = parts.get(wire.edge.from);
        const b = parts.get(wire.edge.to);
        if (!a || !b) continue;
        const points = cablePoints(a.marker.object.position, b.marker.object.position);
        const attributes = wire.object.geometry.getAttribute("position");
        points.forEach((p, i) => attributes.setXYZ(i, p.x, p.y, p.z));
        attributes.needsUpdate = true;
        const binding = wire.binding;
        const related = !!focus && (wire.edge.from === focus || wire.edge.to === focus ||
          (upstream.has(wire.edge.from) && upstream.has(wire.edge.to)) ||
          (downstream.has(wire.edge.from) && downstream.has(wire.edge.to)));
        wire.object.material.color.set((finishShift(a.data) ?? 0) > 0 && (finishShift(b.data) ?? 0) > 0 ? amber : binding ? mint : "#7ca392");
        wire.object.material.opacity = related || binding ? 0.84 : 0.19;
      }
      stage.render();
      return changing;
    },
    dispose() {
      controller.dispose();
      stage.dispose();
    },
  };
}
