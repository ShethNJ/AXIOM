import {
  BufferGeometry, Color, ExtrudeGeometry, Group, IcosahedronGeometry, Mesh, MeshPhysicalMaterial,
  Object3D, Shape, SphereGeometry, TorusGeometry, Vector3, type MaterialParameters,
} from "three";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import type { createBridgeOptics } from "./bridge-optics";

type Optics = ReturnType<typeof createBridgeOptics>;
type Side = -1 | 1;
type Surface = { material: MeshPhysicalMaterial; color: Color };
const up = new Vector3(0, 1, 0);

function chamferedBeam() {
  const shape = new Shape();
  const corners = [[-.5, -.31], [-.31, -.5], [.31, -.5], [.5, -.31], [.5, .31], [.31, .5], [-.31, .5], [-.5, .31]];
  corners.forEach(([x, y], i) => i === 0 ? shape.moveTo(x, y) : shape.lineTo(x, y));
  shape.closePath();
  return new ExtrudeGeometry(shape, { depth: 1, bevelEnabled: false }).rotateX(-Math.PI / 2).translate(0, -.5, 0);
}

function leg(side: Side, t: number, lane: number, z: number) {
  const outside = 2.83 - 2.57 * t;
  const gap = .86 - .6 * t;
  return new Vector3(side * (outside - gap * lane), -2.56 + t * 4.85, z * (1 - .32 * t));
}

export function createBridgeSculpture(optics: Optics) {
  const group = new Group();
  const temporary = new Set<BufferGeometry>();
  const buckets = new Map<Surface, BufferGeometry[]>();
  const reflectors: Array<{ mesh: Object3D; color: Color }> = [];
  const piece = new Object3D();
  const axis = new Vector3();
  const beam = chamferedBeam();
  const fastener = new SphereGeometry(1, 10, 6);
  const jewel = new IcosahedronGeometry(1, 1);
  const smallJewel = new IcosahedronGeometry(1, 0);
  const glowAnchors: { position: Vector3; strength: number; hue: string }[] = [];
  temporary.add(beam).add(fastener).add(jewel).add(smallJewel);

  function material(color: string, particles: string, role: Parameters<Optics["use"]>[1], extra: MaterialParameters & { roughness?: number; metalness?: number; emissive?: string; emissiveIntensity?: number; clearcoat?: number }) {
    const surface = {
      material: optics.use(new MeshPhysicalMaterial({ color, ...extra }), role),
      color: new Color(particles),
    };
    buckets.set(surface, []);
    return surface;
  }
  const steel = material("#7c8c84", "#b6ded2", "metal", { metalness: .81, roughness: .29, clearcoat: .45 });
  const polished = material("#b5bdb2", "#d4fff0", "metal", { metalness: .78, roughness: .19, clearcoat: .64 });
  const dark = material("#253b34", "#3b8f72", "detail", { metalness: .62, roughness: .42, emissive: "#10261e", emissiveIntensity: .19 });
  const glass = material("#0b956a", "#43dfa4", "glass", { metalness: .48, roughness: .15, clearcoat: .96, emissive: "#054335", emissiveIntensity: .52, transparent: true, depthWrite: false, opacity: .88 });
  const tintedGlass = material("#12563f", "#279f71", "glass", { metalness: .45, roughness: .23, clearcoat: .78, emissive: "#064632", emissiveIntensity: .33 });
  const green = material("#70f8b3", "#8affc6", "detail", { roughness: .32, emissive: "#39ffb1", emissiveIntensity: 1.2 });
  const warm = material("#e9c996", "#ffdd99", "detail", { roughness: .32, emissive: "#ffc078", emissiveIntensity: 1.15 });
  const white = material("#e6ffef", "#ebfff1", "detail", { roughness: .18, emissive: "#a8ffd4", emissiveIntensity: 2.9 });

  function add(geometry: BufferGeometry, surface: Surface, mirror?: string) {
    piece.updateMatrix();
    const baked = (geometry.index ? geometry.toNonIndexed() : geometry.clone()).applyMatrix4(piece.matrix);
    baked.deleteAttribute("uv");
    buckets.get(surface)?.push(baked);
    if (mirror) {
      const proxy = new Object3D();
      proxy.position.copy(piece.position);
      proxy.quaternion.copy(piece.quaternion);
      proxy.scale.copy(piece.scale);
      group.add(proxy);
      reflectors.push({ mesh: proxy, color: new Color(mirror) });
    }
  }

  function strut(a: Vector3, b: Vector3, width: number, depth: number, surface: Surface, mirror?: string) {
    axis.subVectors(b, a);
    const length = axis.length();
    piece.position.copy(a).lerp(b, .5);
    piece.quaternion.setFromUnitVectors(up, axis.divideScalar(length));
    piece.scale.set(width, length, depth);
    add(beam, surface, mirror);
  }

  function ornament(position: Vector3, x: number, y: number, z: number, geometry: BufferGeometry, surface: Surface, roll = 0) {
    piece.position.copy(position);
    piece.rotation.set(0, 0, roll);
    piece.scale.set(x, y, z);
    add(geometry, surface);
  }

  for (const side of [-1, 1] as const) {
    const x = side * 2.36;
    const at = (y: number, z = 0) => new Vector3(x, y, z);
    strut(at(-2.75), at(-2.59), 1.19, 1.55, steel, "#718e7f");
    strut(at(-2.6), at(-2.54), 1.06, 1.38, polished);
    strut(at(-2.55), at(-2.43), .86, 1.09, dark);
    strut(at(-2.537, .64), at(-2.52, .64), .95, .019, green);
    for (const z of [-.46, .46]) {
      for (const lane of [0, 1]) {
        strut(leg(side, 0, lane, z), leg(side, 1, lane, z), lane ? .21 : .18, .20,
          z > 0 ? polished : steel, z > 0 ? "#a1bcb0" : undefined);
        strut(leg(side, .025, lane, z + .107), leg(side, .91, lane, z + .073), .018, .022, lane ? tintedGlass : green);
      }
    }
    for (let index = 0; index < 11; index++) {
      const t = index / 11, next = (index + 1) / 11;
      const front = .46, back = -.46;
      const metal = index % 3 === 0 ? steel : dark;
      strut(leg(side, t, 0, front), leg(side, t, 0, back), .083, .057, metal);
      strut(leg(side, t, 1, front), leg(side, t, 1, back), .08, .057, metal);
      strut(leg(side, t, 0, back), leg(side, t, 1, back), .062, .081, steel);
      strut(leg(side, t, 0, front), leg(side, next, 1, back), .052, .061, metal);
      strut(leg(side, t, 1, front), leg(side, next, 0, back), .05, .05, tintedGlass);
      if (side === -1) {
        const mid = t + .021;
        const paneA = leg(side, mid, .49, .54 + ((index % 3) * .042));
        const paneB = leg(side, next - .005, .56, .58);
        strut(paneA, paneB, .49 - t * .32, .065, index % 3 ? glass : tintedGlass);
        strut(leg(side, mid, .22, .62), leg(side, next - .009, .22, .62), .018, .018, green);
        strut(leg(side, mid, .65, .64), leg(side, mid, .27, .64), .023, .025, polished);
        strut(leg(side, mid + .022, .29, .634), leg(side, mid + .022, .5, .634), .014, .014, polished);
      } else {
        strut(leg(side, t, 0, front), leg(side, t, 1, front), .062, .072, polished);
        strut(leg(side, t, index % 2, front), leg(side, next, 1 - index % 2, front), .070, .059, steel);
        strut(leg(side, t + .019, .54, back + .08), leg(side, next - .004, .46, back + .08),
          .43 - t * .29, .040, tintedGlass);
      }
      const pin = leg(side, t, index % 2, .62);
      ornament(pin, .053, .053, .025, fastener, steel);
      ornament(pin.clone().add(new Vector3(0, 0, .022)), .024, .024, .012, smallJewel, index % 2 ? green : white);
      if (index % 2 === 0 && index > 0) glowAnchors.push({ position: pin, strength: .13, hue: "#69f5af" });
    }
  }

  const height = -.60, lower = -.94;
  for (const z of [-.32, .36]) {
    strut(new Vector3(-1.69, height, z), new Vector3(1.69, height, z), .115, .179, polished, z > 0 ? "#98b9a9" : undefined);
    strut(new Vector3(-1.76, lower, z), new Vector3(1.76, lower, z), .129, .184, steel, z > 0 ? "#6da38b" : undefined);
    strut(new Vector3(-1.64, -.691, z + .056), new Vector3(1.64, -.691, z + .056), .025, .023, green);
    for (let i = 0; i < 8; i++) {
      const x = -1.6 + i * .4;
      strut(new Vector3(x, height, z), new Vector3(x, lower, z), .052, .073, dark);
      strut(new Vector3(x, i % 2 ? lower : height, z), new Vector3(x + .4, i % 2 ? height : lower, z), .051, .059, i % 3 ? steel : polished);
      if (z > 0) ornament(new Vector3(x, -.765, .422), .028, .028, .011, smallJewel, green);
    }
  }
  for (const side of [-1, 1] as const) {
    strut(leg(side, .217, 1, .32), new Vector3(side * .89, -.96, .36), .10, .148, steel);
    strut(new Vector3(side * 1.0, -.60, .473), new Vector3(0, -.8, .487), .091, .091, polished);
    strut(new Vector3(side * 1.02, -.91, .473), new Vector3(0, -.8, .487), .098, .091, polished);
  }

  const apex = new Vector3(0, 2.18, .42);
  const input = new Vector3(-1.83, -1.33, .65);
  const junction = new Vector3(0, -.79, .57);
  const split = new Vector3(0, .50, .49);
  const wireNodes = [split, new Vector3(0, -.29, .48), new Vector3(-.66, .10, .47), new Vector3(.68, .10, .47)];
  for (const node of wireNodes.slice(1)) {
    strut(wireNodes[0], node, .012, .014, polished);
    strut(node, junction, .013, .014, green);
  }
  strut(split, apex.clone().add(new Vector3(0, -.35, 0)), .015, .014, polished);
  for (const node of wireNodes) ornament(node, .033, .033, .025, jewel, green);
  const rim = new TorusGeometry(.315, .032, 10, 54);
  const smallRim = new TorusGeometry(.237, .012, 8, 48);
  const ring = new TorusGeometry(.423, .038, 9, 60);
  temporary.add(rim).add(smallRim).add(ring);
  for (const offset of [-.42, -.11, .08]) {
    ornament(apex.clone().add(new Vector3(0, 0, offset)), 1, 1, 1, offset < -.3 ? ring : rim, offset < -.3 ? steel : polished);
  }
  ornament(apex.clone().add(new Vector3(0, 0, .109)), 1, 1, 1, smallRim, green);
  ornament(apex, .174, .174, .164, jewel, green);
  ornament(apex.clone().add(new Vector3(0, 0, .124)), .107, .107, .082, jewel, white);
  for (let i = 0; i < 8; i++) {
    const angle = i * Math.PI / 4;
    const n = new Vector3(Math.cos(angle), Math.sin(angle), 0);
    const point = apex.clone().addScaledVector(n, .30);
    strut(apex.clone().addScaledVector(n, .116), point, i % 2 ? .028 : .053, .071, i % 2 ? polished : green);
    ornament(point, .028, .028, .031, jewel, white);
  }
  for (const side of [-1, 1] as const) {
    strut(leg(side, .793, 0, .44), apex.clone().add(new Vector3(side * .141, .289, -.11)), .095, .152, polished);
  }
  ornament(junction, .083, .083, .035, fastener, polished);
  ornament(junction.clone().add(new Vector3(0, 0, .034)), .052, .052, .04, jewel, green);
  ornament(input, .082, .082, .043, fastener, steel);
  ornament(input.clone().add(new Vector3(0, 0, .035)), .052, .052, .026, jewel, warm);
  glowAnchors.push(
    { position: input, strength: .35, hue: "#ffc782" },
    { position: junction, strength: .39, hue: "#73ffb4" },
    { position: apex, strength: 1, hue: "#94ffbf" },
  );

  const surfaces = Array.from(buckets, ([surface, pieces]) => {
    const geometry = mergeGeometries(pieces);
    pieces.forEach((part) => part.dispose());
    const mesh = new Mesh(geometry, surface.material);
    group.add(mesh);
    return { geometry, color: surface.color };
  });
  temporary.forEach((geometry) => geometry.dispose());
  return { group, reflectors, surfaces, glowAnchors, apex, input, junction, split };
}
