import {
  ACESFilmicToneMapping, AmbientLight, AdditiveBlending, CatmullRomCurve3, DataTexture, DirectionalLight,
  Group, IcosahedronGeometry, MathUtils, Mesh, MeshBasicMaterial, MeshPhysicalMaterial, PerspectiveCamera,
  Plane, PlaneGeometry, PointLight, Raycaster, RGBAFormat, Scene, SpotLight, Sprite, SpriteMaterial,
  Vector2, Vector3, WebGLRenderer,
} from "three";
import { createBridgeKey, createBridgeLightShaft, createBridgeOptics } from "./bridge-optics";
import { createBridgeParticles } from "./bridge-particles";
import { createBridgeSculpture } from "./bridge-sculpture";
import type { SceneContext, SceneFrame } from "./SceneHost";
import type { CoreProps, CoreStage } from "./scene-types";
import { line, release } from "./studio";

const desktopParticles = 44_000;
const compactParticles = 24_000;

function glowTexture() {
  const width = 64;
  const data = new Uint8Array(width * width * 4);
  for (let i = 0; i < width * width; i++) {
    const radius = Math.hypot(i % width - 31.5, Math.floor(i / width) - 31.5) / 31.5;
    const offset = i * 4;
    data[offset] = data[offset + 1] = data[offset + 2] = 255;
    data[offset + 3] = Math.round(Math.max(0, Math.exp(-8 * radius * radius) - Math.exp(-8)) * 255);
  }
  const texture = new DataTexture(data, width, width, RGBAFormat);
  texture.needsUpdate = true;
  return texture;
}

export function buildScene(context: SceneContext<CoreProps>) {
  const { canvas, host, current, invalidate } = context;
  const renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "high-performance" });
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.12;
  renderer.setClearColor(0, 0);
  const scene = new Scene();
  const camera = new PerspectiveCamera(32, 1, .1, 40);
  const spin = new Group();
  spin.rotation.y = -.16;
  scene.add(spin, new AmbientLight(0xabd9c5, .67));

  const key = createBridgeKey();
  const optics = createBridgeOptics(key);
  const spotlight = new SpotLight(key.color, 142, key.reach, key.angle, key.penumbra);
  spotlight.position.copy(key.source);
  spotlight.target.position.copy(key.target);
  const rim = new DirectionalLight(0x75e4bd, 2.1);
  rim.position.set(4, 4, -3);
  const fill = new DirectionalLight(0xb4c6df, .7);
  fill.position.set(0, -1, 5);
  scene.add(spotlight, spotlight.target, rim, fill, createBridgeLightShaft(key, optics.viewport));
  const bridge = createBridgeSculpture(optics);
  spin.add(bridge.group);
  const floor = new Mesh(new PlaneGeometry(19, 17), optics.use(new MeshPhysicalMaterial({
    color: 0x315044, metalness: .59, roughness: .44, transparent: true, depthWrite: false,
  }), "floor"));
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -2.77;
  floor.renderOrder = -2;
  scene.add(floor);

  const glows = glowTexture();
  function halo(hue: string, size: number) {
    const sprite = new Sprite(new SpriteMaterial({
      map: glows, color: hue, opacity: .4, transparent: true, depthWrite: false,
      blending: AdditiveBlending, toneMapped: false,
    }));
    sprite.scale.setScalar(size);
    spin.add(sprite);
    return sprite;
  }
  const bridgeGlows = bridge.glowAnchors.map(({ position, strength, hue }) => {
    const glow = halo(hue, .2 + strength * 1.73);
    glow.position.copy(position).add(new Vector3(0, 0, .098));
    return { glow, strength };
  });
  const beaconLight = new PointLight(0x6cffac, 3.2, 5.5, 1.65);
  beaconLight.position.copy(bridge.apex).add(new Vector3(0, 0, .29));
  const spill = new PointLight(0x4aee94, 2.2, 5.4, 1.7);
  spill.position.set(.04, -1.07, .29);
  spin.add(beaconLight, spill);

  const routes = [
    { stage: "evidence", hue: "#ffc67d", points: [bridge.input, new Vector3(-1.62, -.81, .67), new Vector3(-.86, -.66, .63), bridge.junction] },
    { stage: "specialists", hue: "#61ffd0", points: [bridge.junction, new Vector3(-.44, -.27, .62), new Vector3(-.39, .18, .61), bridge.split] },
    { stage: "decision", hue: "#b5ffd5", points: [bridge.split, new Vector3(.17, .93, .60), new Vector3(-.11, 1.58, .58), bridge.apex] },
  ].map(({ stage, hue, points }) => {
    const curve = new CatmullRomCurve3(points);
    const track = line(curve.getPoints(38), hue, .2);
    const marker = new Mesh(new IcosahedronGeometry(.042, 0), new MeshBasicMaterial({
      color: hue, transparent: true, toneMapped: false,
    }));
    const light = halo(hue, .32);
    spin.add(track, marker);
    return { stage, curve, marker, light, track };
  });
  const { cloud, uniforms } = createBridgeParticles(bridge.surfaces, desktopParticles, key);
  cloud.renderOrder = 3;
  cloud.visible = false;
  spin.add(cloud);

  const screen = new Vector2();
  const ray = new Raycaster();
  const projectionPlane = new Plane(new Vector3(0, 0, 1), -.42);
  const worldPoint = new Vector3();
  const anchor = new Vector3(.12, -.36, .44);
  const position = anchor.clone();
  let inside = false;
  let hovered: CoreStage | undefined;
  let particles = 0;
  let time = 0;
  let lastState = "";

  function hover(target: CoreStage | undefined) {
    if (hovered === target) return;
    hovered = target;
    current().onHover?.(target);
  }

  function pick(event: PointerEvent) {
    const bounds = canvas.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return false;
    screen.set((event.clientX - bounds.left) / bounds.width * 2 - 1, 1 - (event.clientY - bounds.top) / bounds.height * 2);
    ray.setFromCamera(screen, camera);
    if (!ray.ray.intersectPlane(projectionPlane, worldPoint)) return false;
    spin.worldToLocal(anchor.copy(worldPoint));
    const halfWidth = MathUtils.lerp(3, .56, MathUtils.clamp((anchor.y + 2.62) / 5.3, 0, 1));
    return anchor.y > -2.68 && anchor.y < 2.66 && Math.abs(anchor.x) <= halfWidth + (inside ? .36 : .10);
  }

  function stageAt(): CoreStage {
    if (anchor.y > 1.36) return "decision";
    return anchor.x < -.70 && anchor.y < -.35 ? "evidence" : "specialists";
  }

  function move(event: PointerEvent) {
    if (event.pointerType === "touch") return;
    inside = pick(event);
    hover(inside ? stageAt() : undefined);
    canvas.style.cursor = inside ? "pointer" : "default";
    invalidate();
  }
  function leave() {
    inside = false;
    hover(undefined);
    canvas.style.cursor = "default";
    invalidate();
  }
  function tap(event: PointerEvent) {
    if (event.pointerType === "touch" && pick(event)) {
      current().onScatter?.();
      invalidate();
    }
  }
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerleave", leave);
  canvas.addEventListener("pointerup", tap);
  canvas.addEventListener("pointercancel", leave);

  return {
    resize(width: number, height: number) {
      camera.aspect = width / height;
      const distance = Math.max(11.45, 10.64 / camera.aspect);
      camera.position.set(.28, .51, distance);
      camera.lookAt(0, -.21, 0);
      camera.updateProjectionMatrix();
      camera.updateMatrixWorld();
      const ratio = Math.min(window.devicePixelRatio || 1, width < 520 ? 1.37 : 1.65);
      renderer.setPixelRatio(ratio);
      renderer.setSize(width, height, false);
      renderer.getDrawingBufferSize(optics.viewport);
      uniforms.density.value = ratio;
      cloud.geometry.setDrawRange(0, width < 520 ? compactParticles : desktopParticles);
    },
    frame({ delta, reduced }: SceneFrame) {
      const step = delta || 1 / 60;
      if (!reduced) time += step;
      const selected = hovered ?? current().active ?? "evidence";
      // Reduced-motion mode allows an explicit, static particle view.
      const target = current().scattered || (inside && !reduced) ? 1 : 0;
      particles = reduced ? target : MathUtils.damp(particles, target, target ? 9 : 7, step);
      if (Math.abs(particles - target) < .007) particles = target;
      const state = particles > .95 ? "scattered" : particles > .04 ? "moving" : "assembled";
      if (state !== lastState) {
        host.dataset.particles = state;
        lastState = state;
      }
      if (!reduced && inside) position.lerp(anchor, 1 - Math.exp(-step * 11));
      spin.rotation.y = reduced ? -.16 : MathUtils.damp(spin.rotation.y, -.16 + (inside ? screen.x * .16 : 0), 6, step);
      spin.rotation.x = reduced ? 0 : MathUtils.damp(spin.rotation.x, inside ? screen.y * -.085 : 0, 6, step);
      spin.updateMatrixWorld(true);
      optics.update(bridge.reflectors);
      optics.beacon.copy(bridge.apex).applyMatrix4(spin.matrixWorld);
      optics.focus.copy(position).applyMatrix4(spin.matrixWorld);
      optics.scatter.value = particles;
      uniforms.amount.value = particles;
      uniforms.time.value = time;
      uniforms.cursor.value.copy(position);
      cloud.visible = particles > .012;
      bridge.group.visible = particles < 1;
      const intact = 1 - particles;
      beaconLight.intensity = 2.6 + (selected === "decision" ? 3 : 0);
      for (const { glow, strength } of bridgeGlows) {
        const highlight = strength === 1 && selected === "decision" ? 1.22 : 1;
        glow.material.opacity = (.11 + strength * .46) * intact * highlight;
      }
      for (const [index, route] of routes.entries()) {
        const active = route.stage === selected;
        const t = reduced ? .67 : (time * (active ? .37 : .24) + index * .29) % 1;
        route.curve.getPoint(t, route.marker.position);
        route.light.position.copy(route.marker.position);
        route.light.material.opacity = (active ? .75 : .23) * intact;
        route.marker.material.opacity = (active ? 1 : .48) * intact;
        route.track.material.opacity = (active ? .58 : .14) * intact;
      }
      renderer.render(scene, camera);
      return !reduced;
    },
    dispose() {
      canvas.removeEventListener("pointermove", move);
      canvas.removeEventListener("pointerleave", leave);
      canvas.removeEventListener("pointerup", tap);
      canvas.removeEventListener("pointercancel", leave);
      canvas.style.cursor = "";
      delete host.dataset.particles;
      release(scene);
      renderer.dispose();
    },
  };
}
