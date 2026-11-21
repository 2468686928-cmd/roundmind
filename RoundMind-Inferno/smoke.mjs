import * as THREE from 'three';

// Volumetric smoke modelled on how CS2 smokes behave:
//
// * The smoke fills a voxel volume from the detonation point outwards. It flows along floors and into the
//   shape of the room, never through walls, and climbs more slowly than it spreads (flood fill on a 16-unit
//   grid, constrained by the map's collision mesh, with a fixed voxel budget so a corridor gets a longer
//   cloud than an open square).
// * It blooms from the centre in about a second, stays opaque, then thins from the edges before the
//   `smokegrenade_expired` tick.
// * An HE grenade inside the cloud blows a hole that refills, and bullets punch short-lived tunnels.
// * It is rendered by ray marching a 3D texture against the scene depth, so walls in front of the smoke still
//   hide it and a camera inside the cloud sees grey.

export const VOXEL = 16;
const HALF_WIDTH = 20; // voxels each side horizontally (±320 units)
const BELOW = 4;
const ABOVE = 14;
const BUDGET = 2600; // ≈ a 140-unit radius sphere in the open, like the in-game cloud
const BLOOM = 1.15; // seconds to reach full size
const DISSIPATE = 2.6; // seconds of thinning before the expiry tick
export const HE_CLEAR = 2.2; // seconds an HE hole takes to close
const HE_RADIUS = 220;
export const BULLET_CLEAR = .9;
const BULLET_RADIUS = 9;
const MAX_HOLES = 4;
const MAX_BULLETS = 12;

class Heap {
  constructor() {
    this.items = [];
  }

  push(cost, value) {
    const items = this.items;
    items.push([cost, value]);
    let i = items.length - 1;
    while (i > 0) {
      const parent = (i - 1) >> 1;
      if (items[parent][0] <= cost) break;
      [items[i], items[parent]] = [items[parent], items[i]];
      i = parent;
    }
  }

  pop() {
    const items = this.items;
    const top = items[0];
    const last = items.pop();
    if (items.length) {
      items[0] = last;
      let i = 0;
      for (;;) {
        const left = i * 2 + 1;
        const right = left + 1;
        let smallest = i;
        if (left < items.length && items[left][0] < items[smallest][0]) smallest = left;
        if (right < items.length && items[right][0] < items[smallest][0]) smallest = right;
        if (smallest === i) break;
        [items[i], items[smallest]] = [items[smallest], items[i]];
        i = smallest;
      }
    }
    return top;
  }

  get size() {
    return this.items.length;
  }
}

/**
 * Flood-fill the smoke volume. Returns { data (RG8: density, arrival order), size, origin }.
 * The arrival order lets the shader grow the cloud outwards along the path the smoke actually took.
 */
export function fillSmoke(world, center) {
  const nx = HALF_WIDTH * 2 + 1;
  const ny = nx;
  const nz = BELOW + ABOVE + 1;
  const origin = new THREE.Vector3(
    center.x - HALF_WIDTH * VOXEL - VOXEL / 2,
    center.y - HALF_WIDTH * VOXEL - VOXEL / 2,
    center.z - BELOW * VOXEL - VOXEL / 2 + 8,
  );
  const index = (x, y, z) => x + nx * (y + ny * z);
  const cost = new Float64Array(nx * ny * nz).fill(Infinity);
  const filled = new Uint8Array(nx * ny * nz);
  const from = new THREE.Vector3();
  const to = new THREE.Vector3();
  const centerOf = (x, y, z, target) => target.set(
    origin.x + (x + .5) * VOXEL, origin.y + (y + .5) * VOXEL, origin.z + (z + .5) * VOXEL);
  const heap = new Heap();
  const start = [HALF_WIDTH, HALF_WIDTH, BELOW];
  cost[index(...start)] = 0;
  heap.push(0, start);
  // Spreading sideways costs 1, sinking 0.7, rising 1.6: the cloud hugs the floor and fills upwards.
  const steps = [[1, 0, 0, 1], [-1, 0, 0, 1], [0, 1, 0, 1], [0, -1, 0, 1], [0, 0, -1, .7], [0, 0, 1, 1.6]];
  let count = 0;
  let maxCost = 0;
  while (heap.size && count < BUDGET) {
    const [value, [x, y, z]] = heap.pop();
    const id = index(x, y, z);
    if (filled[id] || value > cost[id]) continue;
    filled[id] = 1;
    count++;
    maxCost = Math.max(maxCost, value);
    centerOf(x, y, z, from);
    for (const [dx, dy, dz, weight] of steps) {
      const X = x + dx, Y = y + dy, Z = z + dz;
      if (X < 0 || Y < 0 || Z < 0 || X >= nx || Y >= ny || Z >= nz) continue;
      const next = index(X, Y, Z);
      if (filled[next]) continue;
      // Keep the cloud round in open space: distance from the centre adds to the cost.
      const radial = Math.hypot(X - HALF_WIDTH, Y - HALF_WIDTH) * .5;
      // Rising gets harder with height, which caps the cloud at roughly two player heights.
      const lift = dz > 0 ? Math.max(0, Z - BELOW) * .3 : 0;
      const total = value + weight + lift + radial * .1;
      if (total >= cost[next]) continue;
      centerOf(X, Y, Z, to);
      if (world.blocked(from, to)) continue;
      cost[next] = total;
      heap.push(total, [X, Y, Z]);
    }
  }
  // One blur pass for soft edges; voxels outside the fill keep zero order so the shader ignores them.
  const data = new Uint8Array(nx * ny * nz * 2);
  for (let z = 0; z < nz; z++) {
    for (let y = 0; y < ny; y++) {
      for (let x = 0; x < nx; x++) {
        let sum = 0;
        let weight = 0;
        let nearest = Infinity;
        for (let dz = -1; dz <= 1; dz++) {
          for (let dy = -1; dy <= 1; dy++) {
            for (let dx = -1; dx <= 1; dx++) {
              const X = x + dx, Y = y + dy, Z = z + dz;
              if (X < 0 || Y < 0 || Z < 0 || X >= nx || Y >= ny || Z >= nz) continue;
              const w = dx || dy || dz ? .5 : 2;
              const neighbour = index(X, Y, Z);
              sum += filled[neighbour] * w;
              weight += w;
              if (filled[neighbour]) nearest = Math.min(nearest, cost[neighbour]);
            }
          }
        }
        const id = index(x, y, z);
        const density = filled[id] ? Math.max(.55, sum / weight) : sum / weight * .6;
        data[id * 2] = Math.round(density * 255);
        // Order of arrival 0..1. A soft edge voxel appears with its nearest filled neighbour.
        const arrival = filled[id] ? cost[id] : nearest;
        data[id * 2 + 1] = Number.isFinite(arrival) ? Math.round(Math.min(1, arrival / Math.max(1, maxCost)) * 255) : 255;
      }
    }
  }
  return { data, size: [nx, ny, nz], origin, count };
}

const vertexShader = /* glsl */`
out vec3 vWorld;
void main() {
  vec4 world = modelMatrix * vec4(position, 1.0);
  vWorld = world.xyz;
  gl_Position = projectionMatrix * viewMatrix * world;
}`;

const fragmentShader = /* glsl */`
precision highp float;
precision highp sampler3D;
in vec3 vWorld;
out vec4 outColor;
uniform sampler3D uVolume;
uniform sampler2D uDepth;
uniform vec3 uBoxMin;
uniform vec3 uBoxSize;
uniform vec3 uCamera;
uniform mat4 uInverseProjection;
uniform mat4 uCameraWorld;
uniform vec2 uResolution;
uniform float uTime;
uniform float uGrow;
uniform float uFade;
uniform vec3 uSun;
uniform vec3 uColor;
uniform vec3 uShadowColor;
uniform vec4 uHoles[${MAX_HOLES}];
uniform int uHoleCount;
uniform vec4 uBulletFrom[${MAX_BULLETS}];
uniform vec4 uBulletTo[${MAX_BULLETS}];
uniform int uBulletCount;

float hash(vec3 p) {
  p = fract(p * 0.3183099 + 0.1);
  p *= 17.0;
  return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}

float noise(vec3 x) {
  vec3 i = floor(x);
  vec3 f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1, 0, 0)), f.x), mix(hash(i + vec3(0, 1, 0)), hash(i + vec3(1, 1, 0)), f.x), f.y),
             mix(mix(hash(i + vec3(0, 0, 1)), hash(i + vec3(1, 0, 1)), f.x), mix(hash(i + vec3(0, 1, 1)), hash(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}

float fbm(vec3 p) {
  float value = 0.0;
  float amplitude = 0.55;
  for (int i = 0; i < 3; i++) {
    value += amplitude * noise(p);
    p = p * 2.07 + vec3(11.3, 7.1, 3.7);
    amplitude *= 0.45;
  }
  return value;
}

float segmentDistance(vec3 p, vec3 a, vec3 b) {
  vec3 ab = b - a;
  float t = clamp(dot(p - a, ab) / max(dot(ab, ab), 1e-3), 0.0, 1.0);
  return length(p - a - ab * t);
}

float density(vec3 p) {
  vec3 uvw = (p - uBoxMin) / uBoxSize;
  vec2 sampleValue = texture(uVolume, uvw).rg;
  float d = sampleValue.r;
  if (d < 0.01) return 0.0;
  // Bloom: a voxel shows once the front has reached it, with a soft leading edge.
  d *= 1.0 - smoothstep(uGrow - 0.12, uGrow, sampleValue.g);
  // Billowing detail, slowly rolling; stronger at the thin edges and while dissipating.
  float n = fbm(p * 0.018 + vec3(0.0, 0.0, -uTime * 0.05)) + 0.5 * fbm(p * 0.05 + vec3(uTime * 0.04));
  float erosion = mix(0.35, 0.95, uFade) + (1.0 - d) * 0.5;
  d *= smoothstep(erosion - 0.35, erosion + 0.15, n + d * 0.6);
  // Billows: the cloud is lumpy inside too, which is what gives CS2 smoke its rolling surface.
  d *= 0.3 + 0.95 * n;
  d *= 1.0 - uFade * 0.85;
  for (int i = 0; i < ${MAX_HOLES}; i++) {
    if (i >= uHoleCount) break;
    float r = uHoles[i].w;
    float distanceToHole = length(p - uHoles[i].xyz);
    d *= smoothstep(r * 0.7, r * 1.05 + 18.0 * n, distanceToHole);
  }
  for (int i = 0; i < ${MAX_BULLETS}; i++) {
    if (i >= uBulletCount) break;
    float r = uBulletFrom[i].w;
    float distanceToShot = segmentDistance(p, uBulletFrom[i].xyz, uBulletTo[i].xyz);
    d *= smoothstep(r * 0.5, r * 1.3 + 4.0 * n, distanceToShot);
  }
  return d;
}

void main() {
  vec2 screen = gl_FragCoord.xy / uResolution;
  float depth = texture(uDepth, screen).r;
  vec4 ndc = vec4(screen * 2.0 - 1.0, depth * 2.0 - 1.0, 1.0);
  vec4 view = uInverseProjection * ndc;
  view /= view.w;
  vec3 sceneWorld = (uCameraWorld * view).xyz;
  float sceneDistance = depth >= 1.0 ? 1e9 : distance(uCamera, sceneWorld);

  vec3 direction = normalize(vWorld - uCamera);
  vec3 inverse = 1.0 / direction;
  vec3 t0 = (uBoxMin - uCamera) * inverse;
  vec3 t1 = (uBoxMin + uBoxSize - uCamera) * inverse;
  vec3 near = min(t0, t1);
  vec3 far = max(t0, t1);
  float enter = max(max(near.x, near.y), max(near.z, 0.0));
  float leave = min(min(far.x, far.y), far.z);
  leave = min(leave, sceneDistance);
  if (leave <= enter) discard;

  float stepLength = max(5.0, (leave - enter) / 90.0);
  float t = enter + stepLength * hash(vec3(gl_FragCoord.xy, uTime * 60.0));
  float transmittance = 1.0;
  vec3 light = vec3(0.0);
  for (int i = 0; i < 90; i++) {
    if (t >= leave) break;
    vec3 p = uCamera + direction * t;
    float d = density(p);
    if (d > 0.002) {
      // Two samples toward the sun approximate self-shadowing: the lit top is brighter, the core darker.
      float occlusion = density(p + uSun * 18.0) + density(p + uSun * 44.0) + density(p + uSun * 90.0);
      float lit = exp(-occlusion * 1.4);
      // Sky light from above, darker toward the floor.
      float sky = clamp((p.z - uBoxMin.z) / uBoxSize.z * 0.8 + 0.3, 0.0, 1.0);
      vec3 color = mix(uShadowColor, uColor, clamp(lit * 0.75 + sky * 0.35, 0.0, 1.0));
      float extinction = d * 0.17;
      float absorbed = exp(-extinction * stepLength);
      light += transmittance * (1.0 - absorbed) * color;
      transmittance *= absorbed;
      if (transmittance < 0.01) break;
    }
    t += stepLength;
  }
  float alpha = 1.0 - transmittance;
  if (alpha < 0.003) discard;
  outColor = vec4(light, alpha);
}`;

export class SmokeSystem {
  constructor() {
    this.scene = new THREE.Scene();
    this.volumes = new Map();
    this.geometry = new THREE.BoxGeometry(1, 1, 1).translate(.5, .5, .5);
    this.sun = new THREE.Vector3(-.45, -.2, .87).normalize();
    this.world = null;
  }

  setWorld(world) {
    if (world === this.world) return;
    this.world = world;
    for (const volume of this.volumes.values()) this.release(volume);
    this.volumes.clear();
  }

  volume(key, x, y, z) {
    let volume = this.volumes.get(key);
    if (volume) return volume;
    const fill = fillSmoke(this.world, new THREE.Vector3(x, y, z));
    const texture = new THREE.Data3DTexture(fill.data, ...fill.size);
    texture.format = THREE.RGFormat;
    texture.type = THREE.UnsignedByteType;
    texture.minFilter = texture.magFilter = THREE.LinearFilter;
    texture.wrapS = texture.wrapT = texture.wrapR = THREE.ClampToEdgeWrapping;
    texture.unpackAlignment = 1;
    texture.needsUpdate = true;
    const size = new THREE.Vector3(...fill.size).multiplyScalar(VOXEL);
    const material = new THREE.ShaderMaterial({
      glslVersion: THREE.GLSL3,
      vertexShader,
      fragmentShader,
      uniforms: {
        uVolume: { value: texture },
        uDepth: { value: null },
        uBoxMin: { value: fill.origin.clone() },
        uBoxSize: { value: size },
        uCamera: { value: new THREE.Vector3() },
        uInverseProjection: { value: new THREE.Matrix4() },
        uCameraWorld: { value: new THREE.Matrix4() },
        uResolution: { value: new THREE.Vector2() },
        uTime: { value: 0 },
        uGrow: { value: 0 },
        uFade: { value: 0 },
        uSun: { value: this.sun },
        // Linear colours; CS2 smoke is a light, slightly warm grey with blue-grey shadows.
        uColor: { value: new THREE.Color(0.47, 0.465, 0.445) },
        uShadowColor: { value: new THREE.Color(0.15, 0.16, 0.175) },
        uHoles: { value: Array.from({ length: MAX_HOLES }, () => new THREE.Vector4()) },
        uHoleCount: { value: 0 },
        uBulletFrom: { value: Array.from({ length: MAX_BULLETS }, () => new THREE.Vector4()) },
        uBulletTo: { value: Array.from({ length: MAX_BULLETS }, () => new THREE.Vector4()) },
        uBulletCount: { value: 0 },
      },
      side: THREE.BackSide,
      transparent: true,
      depthTest: false,
      depthWrite: false,
      blending: THREE.CustomBlending,
      blendSrc: THREE.OneFactor,
      blendDst: THREE.OneMinusSrcAlphaFactor,
      blendSrcAlpha: THREE.OneFactor,
      blendDstAlpha: THREE.OneMinusSrcAlphaFactor,
    });
    const mesh = new THREE.Mesh(this.geometry, material);
    mesh.position.copy(fill.origin);
    mesh.scale.copy(size);
    mesh.frustumCulled = true;
    mesh.matrixAutoUpdate = false;
    mesh.updateMatrix();
    volume = { mesh, texture, material, min: fill.origin.clone(), max: fill.origin.clone().add(size) };
    this.volumes.set(key, volume);
    return volume;
  }

  release(volume) {
    this.scene.remove(volume.mesh);
    volume.texture.dispose();
    volume.material.dispose();
  }

  /** Smokes need the collision world; returns false when none are active. */
  update({ smokes, holes, bullets, time }) {
    if (!this.world) return false;
    const active = new Set();
    for (const smoke of smokes) {
      const volume = this.volume(smoke.key, smoke.x, smoke.y, smoke.z);
      active.add(smoke.key);
      const uniforms = volume.material.uniforms;
      uniforms.uGrow.value = Math.min(1.15, (smoke.age / BLOOM) ** .6 * 1.15);
      uniforms.uFade.value = THREE.MathUtils.clamp(1 - smoke.remaining / DISSIPATE, 0, 1);
      uniforms.uTime.value = time;
      let holeCount = 0;
      for (const hole of holes) {
        if (holeCount >= MAX_HOLES) break;
        if (!inside(volume, hole, HE_RADIUS)) continue;
        // The hole opens at once and closes from the edges.
        const radius = HE_RADIUS * (1 - THREE.MathUtils.smoothstep(hole.age, HE_CLEAR * .35, HE_CLEAR));
        if (radius < 4) continue;
        uniforms.uHoles.value[holeCount++].set(hole.x, hole.y, hole.z, radius);
      }
      uniforms.uHoleCount.value = holeCount;
      let bulletCount = 0;
      for (const bullet of bullets) {
        if (bulletCount >= MAX_BULLETS) break;
        if (!crosses(volume, bullet)) continue;
        const radius = BULLET_RADIUS * (1 - THREE.MathUtils.smoothstep(bullet.age, BULLET_CLEAR * .3, BULLET_CLEAR));
        if (radius < .5) continue;
        uniforms.uBulletFrom.value[bulletCount].set(bullet.from.x, bullet.from.y, bullet.from.z, radius);
        uniforms.uBulletTo.value[bulletCount++].set(bullet.to.x, bullet.to.y, bullet.to.z, 0);
      }
      uniforms.uBulletCount.value = bulletCount;
      if (!volume.mesh.parent) this.scene.add(volume.mesh);
    }
    for (const [key, volume] of this.volumes) {
      if (active.has(key)) continue;
      this.scene.remove(volume.mesh);
      // Keep a few recent volumes cached for scrubbing back and forth.
      if (this.volumes.size > 24) {
        this.release(volume);
        this.volumes.delete(key);
      }
    }
    return active.size > 0;
  }

  render(renderer, camera, depthTexture, target) {
    for (const mesh of this.scene.children) {
      const uniforms = mesh.material.uniforms;
      uniforms.uDepth.value = depthTexture;
      uniforms.uCamera.value.setFromMatrixPosition(camera.matrixWorld);
      uniforms.uInverseProjection.value.copy(camera.projectionMatrixInverse);
      uniforms.uCameraWorld.value.copy(camera.matrixWorld);
      uniforms.uResolution.value.set(target.width, target.height);
    }
    const previous = renderer.getRenderTarget();
    renderer.setRenderTarget(target);
    renderer.setClearColor(0x000000, 0);
    renderer.clear(true, false, false);
    renderer.render(this.scene, camera);
    renderer.setRenderTarget(previous);
  }

  dispose() {
    for (const volume of this.volumes.values()) this.release(volume);
    this.volumes.clear();
    this.geometry.dispose();
  }
}

function inside(volume, point, margin) {
  return point.x > volume.min.x - margin && point.x < volume.max.x + margin &&
    point.y > volume.min.y - margin && point.y < volume.max.y + margin &&
    point.z > volume.min.z - margin && point.z < volume.max.z + margin;
}

/** Cheap test whether a bullet segment passes through the volume's box. */
function crosses(volume, bullet) {
  let enter = 0;
  let leave = 1;
  for (const axis of ['x', 'y', 'z']) {
    const start = bullet.from[axis];
    const delta = bullet.to[axis] - start;
    if (Math.abs(delta) < 1e-6) {
      if (start < volume.min[axis] || start > volume.max[axis]) return false;
      continue;
    }
    let a = (volume.min[axis] - start) / delta;
    let b = (volume.max[axis] - start) / delta;
    if (a > b) [a, b] = [b, a];
    enter = Math.max(enter, a);
    leave = Math.min(leave, b);
    if (enter > leave) return false;
  }
  return true;
}
