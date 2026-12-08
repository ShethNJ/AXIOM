import {
  AdditiveBlending, BufferAttribute, BufferGeometry, Points, ShaderMaterial, Vector3, type Color,
} from "three";
import type { createBridgeKey } from "./bridge-optics";

type Surface = { geometry: BufferGeometry; color: Color };

export function createBridgeParticles(surfaces: Surface[], count: number, key: ReturnType<typeof createBridgeKey>) {
  let seed = 419;
  const random = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  const a = new Vector3(), b = new Vector3(), c = new Vector3();
  const ab = new Vector3(), ac = new Vector3(), point = new Vector3();
  const positions = new Float32Array(count * 3);
  const colors = new Float32Array(count * 3);
  const directions = new Float32Array(count * 3);
  const sizes = new Float32Array(count);
  const triangles: { attribute: BufferAttribute; index: number; total: number; color: Color }[] = [];
  let total = 0;
  for (const { geometry, color } of surfaces) {
    const attribute = geometry.getAttribute("position") as BufferAttribute;
    for (let index = 0; index < attribute.count; index += 3) {
      a.fromBufferAttribute(attribute, index);
      b.fromBufferAttribute(attribute, index + 1);
      c.fromBufferAttribute(attribute, index + 2);
      const area = ab.subVectors(b, a).cross(ac.subVectors(c, a)).length() * .5;
      if (area > 0) {
        total += area;
        triangles.push({ attribute, index, total, color });
      }
    }
  }
  for (let i = 0; i < count; i++) {
    const pick = random() * total;
    let left = 0, right = triangles.length - 1;
    while (left < right) {
      const middle = (left + right) >>> 1;
      if (triangles[middle].total < pick) left = middle + 1;
      else right = middle;
    }
    const { attribute, index, color } = triangles[left];
    a.fromBufferAttribute(attribute, index);
    b.fromBufferAttribute(attribute, index + 1);
    c.fromBufferAttribute(attribute, index + 2);
    const root = Math.sqrt(random());
    const across = random();
    point.copy(a).multiplyScalar(1 - root).addScaledVector(b, root * (1 - across)).addScaledVector(c, root * across);
    const offset = i * 3;
    point.toArray(positions, offset);
    color.toArray(colors, offset);
    directions[offset] = random() * 2 - 1;
    directions[offset + 1] = random() * 2 - 1;
    directions[offset + 2] = random() * 2 - 1;
    sizes[i] = random();
  }

  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new BufferAttribute(positions, 3));
  geometry.setAttribute("tone", new BufferAttribute(colors, 3));
  geometry.setAttribute("drift", new BufferAttribute(directions, 3));
  geometry.setAttribute("seed", new BufferAttribute(sizes, 1));
  const uniforms = {
    amount: { value: 0 },
    time: { value: 0 },
    density: { value: 1 },
    cursor: { value: new Vector3() },
    keySource: { value: key.source },
    keyAxis: { value: key.axis },
    keyColor: { value: key.color },
    keyCone: { value: key.cone },
  };
  const material = new ShaderMaterial({
    uniforms, transparent: true, depthWrite: false, blending: AdditiveBlending,
    vertexShader: /* glsl */ `
      attribute vec3 tone, drift;
      attribute float seed;
      uniform float amount, time, density;
      uniform vec3 cursor;
      uniform vec3 keySource, keyAxis, keyColor;
      uniform vec2 keyCone;
      varying vec3 vTone;
      varying float vAlpha;
      void main() {
        vec3 from = position - cursor;
        float local = exp(-.42 * dot(from.xy, from.xy));
        vec2 tangent = normalize(vec2(-from.y, from.x) + vec2(.001));
        float wave = sin(time * 1.75 + seed * 24.);
        vec3 displacement = drift * (.20 + 1.34 * local) * (.45 + .55 * seed);
        displacement.xy += local * (from.xy * .28 + tangent * (.24 + .13 * wave));
        displacement.z += local * (.43 + .24 * wave);
        vec3 p = position + displacement * amount;
        vec4 mv = modelViewMatrix * vec4(p, 1.);
        gl_Position = projectionMatrix * mv;
        gl_PointSize = clamp((1.0 + 2.0 * pow(seed, 4.)) * density * 9.3 / -mv.z, 1., 4.6);
        vAlpha = smoothstep(.015, .72, amount) * (.17 + seed * .46);
        vec3 fromKey = normalize((modelMatrix * vec4(p, 1.)).xyz - keySource);
        float lit = smoothstep(keyCone.y, keyCone.x, dot(fromKey, keyAxis));
        vTone = tone * (.63 + .43 * local) + keyColor * lit * (.012 + .105 * seed * seed);
      }
    `,
    fragmentShader: /* glsl */ `
      varying vec3 vTone;
      varying float vAlpha;
      void main() {
        float distanceToCenter = length(gl_PointCoord - .5);
        float falloff = 1. - smoothstep(.17, .51, distanceToCenter);
        gl_FragColor = vec4(vTone, falloff * vAlpha);
        #include <colorspace_fragment>
      }
    `,
  });
  const cloud = new Points(geometry, material);
  cloud.frustumCulled = false;
  return { cloud, uniforms };
}
