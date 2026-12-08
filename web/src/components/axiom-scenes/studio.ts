import {
  ACESFilmicToneMapping, AmbientLight, BufferGeometry, Color, DirectionalLight, Group,
  Line, LineBasicMaterial, LineSegments, Material, OrthographicCamera, Raycaster, Scene,
  Texture, Vector2, Vector3, WebGLRenderer,
  type ColorRepresentation, type Object3D,
} from "three";
import type { SceneContext } from "./SceneHost";

export const mint = "#8ae6b3";
export const amber = "#f4b66c";

interface StageSettings {
  span: number;
  camera?: Vector3;
  target?: Vector3;
  alpha?: boolean;
}

export function createStage<Options>(context: SceneContext<Options>, settings: StageSettings) {
  const { canvas } = context;
  const scene = new Scene();
  const renderer = new WebGLRenderer({ canvas, alpha: !!settings.alpha, antialias: true, powerPreference: "low-power" });
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.28;
  renderer.setClearColor(0x0a211b, settings.alpha ? 0 : 1);
  const camera = new OrthographicCamera(-1, 1, 1, -1, 0.1, 80);
  const cameraTarget = settings.target ?? new Vector3();
  camera.position.copy(settings.camera ?? new Vector3(0, 0, 16));
  camera.lookAt(cameraTarget);
  camera.updateMatrixWorld();
  const root = new Group();
  scene.add(root, new AmbientLight(0xc2e2d1, 1.4));
  const key = new DirectionalLight(0xe2fff0, 3.2);
  key.position.set(3, 6, 5);
  const edge = new DirectionalLight(0x80cba8, 1.1);
  edge.position.set(-4, 2, -3);
  const bounce = new DirectionalLight(0xf4b66c, 1.25);
  bounce.position.set(1, -4, 1);
  scene.add(key, edge, bounce);

  function resize(width: number, height: number) {
    const aspect = width / height;
    const vertical = Math.max(settings.span, settings.span * 1.18 / aspect);
    camera.left = -vertical * aspect / 2;
    camera.right = vertical * aspect / 2;
    camera.top = vertical / 2;
    camera.bottom = -vertical / 2;
    camera.updateProjectionMatrix();
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, width < 600 ? 1.35 : 1.75));
    renderer.setSize(width, height, false);
  }

  return {
    scene, root, camera, cameraTarget, resize,
    render: () => renderer.render(scene, camera),
    dispose() {
      release(scene);
      renderer.dispose();
    },
  };
}

export function release(object: Object3D) {
  const geometries = new Set<BufferGeometry>();
  const materials = new Set<Material>();
  const textures = new Set<Texture>();
  object.traverse((child) => {
    const renderable = child as Object3D & { geometry?: BufferGeometry; material?: Material | Material[] };
    if (renderable.geometry) geometries.add(renderable.geometry);
    for (const material of [renderable.material ?? []].flat()) materials.add(material);
  });
  for (const material of materials) {
    for (const value of Object.values(material)) if (value instanceof Texture) textures.add(value);
    material.dispose();
  }
  for (const texture of textures) texture.dispose();
  for (const geometry of geometries) geometry.dispose();
}

export function line(points: Vector3[], color: ColorRepresentation, opacity = 1) {
  return new Line(new BufferGeometry().setFromPoints(points), new LineBasicMaterial({ color, transparent: opacity < 1, opacity, depthWrite: false, toneMapped: false }));
}

export function segments(points: Vector3[], color: ColorRepresentation, opacity = 1) {
  return new LineSegments(new BufferGeometry().setFromPoints(points), new LineBasicMaterial({ color, transparent: opacity < 1, opacity, depthWrite: false, toneMapped: false }));
}

export function ellipse(horizontal: number, vertical: number, height = 0, count = 128) {
  return Array.from({ length: count + 1 }, (_, index) => {
    const angle = index / count * Math.PI * 2;
    return new Vector3(Math.cos(angle) * horizontal, Math.sin(angle) * vertical, height);
  });
}

export function color(value: ColorRepresentation, light = 1) {
  return new Color(value).multiplyScalar(light);
}

export function interaction<Options, Hit>(
  context: SceneContext<Options>,
  camera: OrthographicCamera,
  hit: (caster: Raycaster) => Hit | undefined,
  onHover: (target: Hit | undefined) => void,
  onSelect: (target: Hit) => void,
  orbit?: (dx: number, dy: number) => void,
) {
  const { canvas, invalidate } = context;
  const pointer = new Vector2();
  const caster = new Raycaster();
  let down: { id: number; x: number; y: number; moved: boolean } | undefined;
  let hovered: Hit | undefined;

  function sample(event: PointerEvent) {
    const bounds = canvas.getBoundingClientRect();
    pointer.set((event.clientX - bounds.left) / bounds.width * 2 - 1, 1 - (event.clientY - bounds.top) / bounds.height * 2);
    caster.setFromCamera(pointer, camera);
    return hit(caster);
  }

  function hover(target: Hit | undefined) {
    if (hovered !== target) {
      hovered = target;
      onHover(target);
    }
    canvas.style.cursor = target === undefined ? (orbit ? "grab" : "default") : "pointer";
    invalidate();
  }

  function move(event: PointerEvent) {
    if (down && event.pointerId === down.id) {
      const dx = event.clientX - down.x;
      const dy = event.clientY - down.y;
      if (orbit && (down.moved || Math.hypot(dx, dy) > 4)) {
        orbit(dx, dy);
        down = { id: down.id, x: event.clientX, y: event.clientY, moved: true };
        canvas.style.cursor = "grabbing";
        invalidate();
        return;
      }
    }
    if (event.pointerType !== "touch") hover(sample(event));
  }

  function start(event: PointerEvent) {
    if (down || event.button !== 0) return;
    down = { id: event.pointerId, x: event.clientX, y: event.clientY, moved: false };
    if (orbit) canvas.setPointerCapture(event.pointerId);
  }

  function finish(event: PointerEvent) {
    if (!down || event.pointerId !== down.id) return;
    if (!down.moved && Math.hypot(event.clientX - down.x, event.clientY - down.y) < 6) {
      const target = sample(event);
      if (target !== undefined) onSelect(target);
    }
    down = undefined;
    if (canvas.hasPointerCapture(event.pointerId)) canvas.releasePointerCapture(event.pointerId);
    hover(event.pointerType === "touch" ? undefined : sample(event));
  }

  function leave() {
    if (!orbit) down = undefined;
    pointer.set(0, 0);
    hover(undefined);
  }

  function cancel() {
    down = undefined;
    leave();
  }

  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerdown", start);
  canvas.addEventListener("pointerup", finish);
  canvas.addEventListener("pointercancel", cancel);
  canvas.addEventListener("pointerleave", leave);
  return {
    pointer,
    dispose() {
      canvas.removeEventListener("pointermove", move);
      canvas.removeEventListener("pointerdown", start);
      canvas.removeEventListener("pointerup", finish);
      canvas.removeEventListener("pointercancel", cancel);
      canvas.removeEventListener("pointerleave", leave);
    },
  };
}

export interface OrbitControls {
  angle: number;
  zoom: number;
  revision: number;
}

export function orbitView(camera: OrthographicCamera, target: Vector3, initialAngle: number, initialElevation: number) {
  let angle = initialAngle;
  let elevation = initialElevation;
  let revision = 0;
  const radius = 20;
  return {
    drag(dx: number, dy: number) {
      angle -= dx * 0.008;
      elevation = Math.max(0.18, Math.min(1.35, elevation + dy * 0.006));
    },
    update(controls: OrbitControls) {
      if (controls.revision !== revision) {
        revision = controls.revision;
        angle = initialAngle;
        elevation = initialElevation;
      }
      const nextAngle = angle + controls.angle;
      camera.position.set(
        target.x + Math.sin(nextAngle) * Math.cos(elevation) * radius,
        target.y + Math.sin(elevation) * radius,
        target.z + Math.cos(nextAngle) * Math.cos(elevation) * radius,
      );
      camera.lookAt(target);
      camera.updateMatrixWorld();
      if (camera.zoom !== controls.zoom) {
        camera.zoom = controls.zoom;
        camera.updateProjectionMatrix();
      }
    },
  };
}
