import {
  AdditiveBlending, Color, Matrix4, Mesh, PlaneGeometry, ShaderMaterial, Vector2, Vector3,
  type Object3D, type MeshPhysicalMaterial,
} from "three";

const MAX_REFLECTORS = 12;

export function createBridgeKey() {
  const source = new Vector3(-4.7, 5.45, 2.15);
  const target = new Vector3(.56, -.52, .15);
  const axis = target.clone().sub(source).normalize();
  const angle = .43;
  const penumbra = .52;
  return {
    source, target, axis, angle, penumbra,
    reach: 12.4,
    color: new Color("#ffe1ae"),
    tangent: new Vector3().crossVectors(axis, new Vector3(0, 1, 0)).normalize(),
    cone: new Vector2(Math.cos(angle * (1 - penumbra)), Math.cos(angle)),
  };
}

type BridgeKey = ReturnType<typeof createBridgeKey>;

function bridgeKeyUniforms(key: BridgeKey) {
  return {
    uKeySource: { value: key.source },
    uKeyAxis: { value: key.axis },
    uKeyColor: { value: key.color },
    uKeyTangent: { value: key.tangent },
    uKeyCone: { value: key.cone },
    uKeyReach: { value: key.reach },
  };
}

const keySource = /* glsl */ `
  uniform vec3 uKeySource, uKeyAxis, uKeyColor, uKeyTangent;
  uniform vec2 uKeyCone;
  uniform float uKeyReach;

  float keyCone(vec3 fromSource) {
    float along = dot(fromSource, uKeyAxis);
    float reach = 1. - smoothstep(uKeyReach * .81, uKeyReach, along);
    return smoothstep(uKeyCone.y, uKeyCone.x, along / max(length(fromSource), .001)) * reach;
  }
`;

export function createBridgeLightShaft(key: BridgeKey, viewport: Vector2) {
  const material = new ShaderMaterial({
    uniforms: { ...bridgeKeyUniforms(key), uShaftViewport: { value: viewport } },
    transparent: true, depthWrite: false, blending: AdditiveBlending, toneMapped: false,
    vertexShader: /* glsl */ `
      varying vec3 vShaftPosition;
      void main() {
        vShaftPosition = (modelMatrix * vec4(position, 1.)).xyz;
        gl_Position = projectionMatrix * viewMatrix * vec4(vShaftPosition, 1.);
      }
    `,
    fragmentShader: keySource + /* glsl */ `
      varying vec3 vShaftPosition;
      uniform vec2 uShaftViewport;
      void main() {
        vec3 ray = normalize(vShaftPosition - cameraPosition);
        vec3 offset = cameraPosition - uKeySource;
        float rayAxis = dot(ray, uKeyAxis);
        float offsetAxis = dot(offset, uKeyAxis);
        float cosSquared = uKeyCone.y * uKeyCone.y;
        float a = rayAxis * rayAxis - cosSquared;
        float b = rayAxis * offsetAxis - cosSquared * dot(ray, offset);
        float c = offsetAxis * offsetAxis - cosSquared * dot(offset, offset);
        float discriminant = b * b - a * c;
        if (discriminant <= 0. || a >= -.001) discard;
        float root = sqrt(discriminant);
        float start = max(0., (-b + root) / a);
        float end = min(26., (-b - root) / a);
        if (end <= start) discard;
        float stepSize = (end - start) / 8.;
        float haze = 0.;
        for (int i = 0; i < 8; i++) {
          vec3 fromSource = offset + ray * (start + (float(i) + .5) * stepSize);
          float depth = dot(fromSource, uKeyAxis);
          float heading = depth / max(length(fromSource), .001);
          float core = smoothstep(uKeyCone.y + .03, uKeyCone.x, heading);
          haze += keyCone(fromSource) * (.52 + .48 * core) * smoothstep(0., .68, depth) * exp(-.16 * max(depth, 0.));
        }
        float glow = 1. - exp(-haze * stepSize * .14);
        vec2 screen = gl_FragCoord.xy / uShaftViewport;
        float fade = smoothstep(0., .12, screen.x) * (1. - smoothstep(.83, 1., screen.x))
          * smoothstep(0., .14, screen.y) * (1. - smoothstep(.77, 1., screen.y));
        gl_FragColor = vec4(mix(vec3(.48, .73, .63), uKeyColor, .48), glow * fade * .66);
        #include <colorspace_fragment>
      }
    `,
  });
  const shaft = new Mesh(new PlaneGeometry(19, 15), material);
  shaft.position.z = -2.25;
  shaft.renderOrder = -3;
  return shaft;
}

const trace = /* glsl */ `
  varying vec3 vBridgePosition;
  uniform float uBridgeScatter;
  uniform vec3 uBridgeFocus;
  uniform vec2 uBridgeViewport;

  float bridgeNoise(vec3 p) {
    p = fract(p * .1031);
    p += dot(p, p.yzx + 33.33);
    return fract((p.x + p.y) * p.z);
  }

  #ifdef BRIDGE_REFLECTION
    uniform int uReflectorCount;
    uniform mat4 uReflectorInverse[${MAX_REFLECTORS}];
    uniform vec3 uReflectorColor[${MAX_REFLECTORS}];
    uniform vec3 uBridgeBeacon;

    // Slab intersection in an oriented, unit-size box. The local direction is
    // deliberately left unnormalized so distance remains in world units.
    float boxHit(vec3 o, vec3 d) {
      vec3 safe = mix(vec3(-1.), vec3(1.), step(vec3(0.), d)) * max(abs(d), vec3(.00001));
      vec3 a = (-.5 - o) / safe;
      vec3 b = ( .5 - o) / safe;
      vec3 low = min(a, b), high = max(a, b);
      float nearHit = max(low.x, max(low.y, low.z));
      float farHit = min(high.x, min(high.y, high.z));
      return nearHit > .022 && nearHit <= farHit ? nearHit : 1e4;
    }

    float boxEdgeDistance(vec3 hit) {
      vec3 edges = .5 - abs(hit);
      return max(min(edges.x, edges.y), min(max(edges.x, edges.y), edges.z));
    }

    float lightCard(vec3 o, vec3 d, vec3 at, vec3 n, vec3 u, vec2 size) {
      float divisor = dot(d, n);
      if (divisor >= -.001) return 0.;
      float t = dot(at - o, n) / divisor;
      if (t <= .02) return 0.;
      vec3 offset = o + t * d - at;
      vec2 bounds = abs(vec2(dot(offset, u), dot(offset, cross(n, u)))) / size;
      return (1. - smoothstep(.76, 1.18, bounds.x)) * (1. - smoothstep(.69, 1.2, bounds.y));
    }

    float lightSphere(vec3 o, vec3 d, vec3 at, float falloff) {
      vec3 offset = at - o;
      float t = dot(offset, d);
      vec3 miss = offset - d * max(t, 0.);
      return step(.04, t) * exp(-dot(miss, miss) * falloff);
    }

    vec3 traceBridgeKey(vec3 origin, vec3 ray, float obstruction) {
      float heading = dot(ray, uKeyAxis);
      if (heading >= -.001) return vec3(0.);
      float distanceToLight = dot(uKeySource - origin, uKeyAxis) / heading;
      if (distanceToLight >= obstruction) return vec3(0.);
      float emitter = lightCard(origin, ray, uKeySource, uKeyAxis, uKeyTangent, vec2(.82, 1.32));
      return uKeyColor * emitter * keyCone(origin - uKeySource) * 2.25;
    }

    float keyVisibility(vec3 point, vec3 ray, float distanceToLight) {
      float blocked = 0.;
      for (int i = 0; i < ${MAX_REFLECTORS}; i++) {
        if (i >= uReflectorCount) break;
        mat4 inverseBox = uReflectorInverse[i];
        vec3 localOrigin = (inverseBox * vec4(point, 1.)).xyz;
        vec3 localRay = (inverseBox * vec4(ray, 0.)).xyz;
        float t = boxHit(localOrigin, localRay);
        if (t < distanceToLight) {
          float penumbra = mix(.08, .38, smoothstep(.18, 3.5, t));
          blocked = max(blocked, smoothstep(0., penumbra, boxEdgeDistance(localOrigin + localRay * t)));
        }
      }
      return 1. - .68 * blocked * (1. - uBridgeScatter);
    }

    vec3 traceBridgeReflection(vec3 origin, vec3 r, bool floorSurface) {
      float nearest = 35.;
      vec3 reflected = vec3(0.);
      for (int i = 0; i < ${MAX_REFLECTORS}; i++) {
        if (i >= uReflectorCount) break;
        mat4 inverseBox = uReflectorInverse[i];
        float t = boxHit((inverseBox * vec4(origin, 1.)).xyz, (inverseBox * vec4(r, 0.)).xyz);
        if (t < nearest) {
          nearest = t;
          vec3 point = origin + r * t;
          float lamp = exp(-.48 * length(point - uBridgeBeacon));
          vec3 localHit = (inverseBox * vec4(point, 1.)).xyz;
          float clarity = floorSurface ? .16 + .84 * smoothstep(0., .17, boxEdgeDistance(localHit)) : 1.;
          vec3 face = abs(localHit);
          vec3 localNormal = face.x > face.y && face.x > face.z ? vec3(sign(localHit.x), 0., 0.) :
            face.y > face.z ? vec3(0., sign(localHit.y), 0.) : vec3(0., 0., sign(localHit.z));
          vec3 normal = normalize(transpose(mat3(inverseBox)) * localNormal);
          vec3 toKey = uKeySource - point;
          float incidence = max(dot(normal, normalize(toKey)), 0.);
          vec3 fromKey = uKeyColor * keyCone(-toKey) * incidence * .92;
          reflected = uReflectorColor[i] * (vec3(.23 + .55 * lamp) + fromKey) * clarity;
        }
      }
      float solid = 1. - uBridgeScatter;
      vec3 keyHighlight = traceBridgeKey(origin, r, solid > .65 ? nearest : 35.);
      if (floorSurface) {
        float bloom = lightSphere(origin, r, uBridgeBeacon, 17.);
        return vec3(.30, 1., .55) * bloom * .69 + reflected * solid * .67 + keyHighlight;
      }
      vec3 room = vec3(.022, .05, .044);
      room += vec3(1., .94, .79) * lightCard(origin, r, vec3(-3.8, 3.9, 3.), vec3(1.,0.,0.), vec3(0.,1.,0.), vec2(3.1, 2.55)) * .57;
      room += vec3(.45, .86, .69) * lightCard(origin, r, vec3(3.4, 2.1, -1.), vec3(-1.,0.,0.), vec3(0.,1.,0.), vec2(2.9, 2.35)) * .76;
      room += vec3(.76, 1., .92) * lightCard(origin, r, vec3(-.6, 5.5, .1), vec3(0.,-1.,0.), vec3(1.,0.,0.), vec2(3.5, 1.9));
      room += vec3(.52, 1., .81) * lightCard(origin, r, vec3(0., 1.15, 6.8), vec3(0.,0.,-1.), vec3(1.,0.,0.), vec2(3.5, 1.22)) * .82;
      room += vec3(.18, 1., .52) * lightSphere(origin, r, uBridgeBeacon, 9.) * 1.05;
      room += vec3(.25, .84, .58) * lightSphere(origin, r, uBridgeFocus + vec3(0.,0.,1.6), 2.6) * .33;
      if (r.y < -.02) {
        float t = (-2.77 - origin.y) / r.y;
        vec3 p = origin + t * r;
        if (t > 0.) room += exp(-.20 * dot(p.xz, p.xz)) * vec3(.031, .11, .07);
      }
      return keyHighlight + (nearest < 35. ? mix(room, reflected, solid * .76) : room);
    }
  #endif
`;

export function createBridgeOptics(key: BridgeKey) {
  const inverse = Array.from({ length: MAX_REFLECTORS }, () => new Matrix4());
  const colors = Array.from({ length: MAX_REFLECTORS }, () => new Color());
  const count = { value: 0 };
  const scatter = { value: 0 };
  const beacon = new Vector3();
  const focus = new Vector3();
  const viewport = new Vector2(1, 1);
  const uniforms = {
    ...bridgeKeyUniforms(key),
    uReflectorCount: count,
    uReflectorInverse: { value: inverse },
    uReflectorColor: { value: colors },
    uBridgeBeacon: { value: beacon },
    uBridgeFocus: { value: focus },
    uBridgeScatter: scatter,
    uBridgeViewport: { value: viewport },
  };

  function use(material: MeshPhysicalMaterial, role: "metal" | "glass" | "detail" | "floor") {
    material.customProgramCacheKey = () => "axiom-bridge-optics-" + role;
    material.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, uniforms);
      const reflect = role !== "detail";
      shader.vertexShader = "varying vec3 vBridgePosition;\n" + shader.vertexShader.replace(
        "#include <project_vertex>",
        "#include <project_vertex>\n vBridgePosition = (modelMatrix * vec4(transformed, 1.)).xyz;",
      );
      const breakup = role === "floor" ? "" : `
        float grain = bridgeNoise(floor(vBridgePosition * 72.));
        if (grain < uBridgeScatter) discard;
      `;
      const finish = role === "floor" ? `
        outgoingLight *= .22 + .64 * exp(-.12 * dot(vBridgePosition.xz, vBridgePosition.xz));
        vec3 lightRay = uKeySource - vBridgePosition;
        float spotlight = keyCone(-lightRay);
        if (spotlight > .006) {
          float travel = length(lightRay);
          float visibility = keyVisibility(vBridgePosition + vec3(0., .016, 0.), lightRay / travel, travel);
          outgoingLight += uKeyColor * .064 * spotlight * visibility;
          outgoingLight *= mix(.77, 1., visibility);
        }
        outgoingLight += bridgeRadiance * (.85 + .26 * pow(1. - bridgeAngle, 3.));
        float contact = exp(-3.1 * (pow(abs(vBridgePosition.x) - 2.32, 2.) + .42 * pow(vBridgePosition.z, 2.)));
        outgoingLight *= 1. - contact * .49 * (1. - uBridgeScatter);
        diffuseColor.a *= 1. - smoothstep(2.8, 6.5, length(vBridgePosition.xz * vec2(1., .82)));
        vec2 screen = gl_FragCoord.xy / uBridgeViewport;
        diffuseColor.a *= smoothstep(0., .15, screen.y) * smoothstep(.01, .18, screen.x)
          * (1. - smoothstep(.82, .99, screen.x));
      ` : `
        outgoingLight += bridgeRadiance * (${role === "metal" ? ".53" : ".19"} + .26 * pow(1. - bridgeAngle, 4.));
      `;
      const reflection = reflect ? `
        vec3 bridgeNormal = transformDirectionByInverseViewMatrix(normal, viewMatrix);
        vec3 bridgeView = normalize(cameraPosition - vBridgePosition);
        float bridgeAngle = clamp(dot(bridgeNormal, bridgeView), 0., 1.);
        vec3 bridgeRay = reflect(-bridgeView, bridgeNormal);
        vec3 bridgeRadiance = traceBridgeReflection(vBridgePosition + bridgeNormal * .012, bridgeRay, ${role === "floor"});
        ${finish}
      ` : "";
      shader.fragmentShader = (reflect ? "#define BRIDGE_REFLECTION\n" + keySource : "") + trace + shader.fragmentShader.replace(
        "#include <opaque_fragment>", breakup + reflection + "\n#include <opaque_fragment>",
      );
    };
    return material;
  }

  function update(reflectors: Array<{ mesh: Object3D; color: Color }>) {
    count.value = Math.min(reflectors.length, MAX_REFLECTORS);
    for (let i = 0; i < count.value; i++) {
      inverse[i].copy(reflectors[i].mesh.matrixWorld).invert();
      colors[i].copy(reflectors[i].color);
    }
  }

  return { use, update, scatter, beacon, focus, viewport };
}
