import * as THREE from 'three';
import {
  additive, flameTexture, glowTexture, muzzleStarTexture, puffTexture, ringTexture, scorchTexture, tracerTexture,
} from './fx-textures.mjs';
import { BULLET_CLEAR, HE_CLEAR, SmokeSystem } from './smoke.mjs';

// World effects driven by the demo: grenades in flight, smoke, fire, flashbangs, HE grenades, decoys, the
// planted C4, third-person muzzle flashes, bullet tracers and impacts.
//
// Everything is a pure function of the current tick, so pausing, scrubbing, slow motion and jumping between
// rounds all show the same picture. Only geometry that is expensive to build (smoke volumes, fire spread) is
// cached per effect.

const SECONDS = {
  flash: .45, // white burst of a flashbang
  he: 2.6, // fireball, shock ring and smoke of an HE grenade
  muzzle: .05,
  impact: .35,
  tracer: .25,
};
const FIRE_RADIUS = 150; // units the flames spread from the impact point
const FIRE_STEP = 26;
const FIRE_SPREAD = 260; // units per second
const TRACER_SPEED = 7800;
const TRACER_LENGTH = 180;
const C4_TIMER = 40;
// Automatic weapons draw a tracer every third bullet, others on every shot.
const TRACER_EVERY_THIRD = /ak47|m4a1|m4a4|famas|galil|aug|sg556|mp9|mp7|mp5|mac10|ump45|p90|bizon|negev|m249|cz75/;
const NO_TRACER = /knife|bayonet|karambit|dagger|grenade|flashbang|molotov|incendiary|decoy|c4|taser|healthshot/;
const GRENADE_MODELS = {
  smoke: 'weapon_smokegrenade', flash: 'weapon_flashbang', he: 'weapon_hegrenade', molotov: 'weapon_molotov',
  incendiary: 'weapon_incgrenade', decoy: 'weapon_decoy',
};
const GRENADE_COLORS = { smoke: 0x8a9a7a, flash: 0xb7bcc2, he: 0x5c6b45, molotov: 0x7a5a3a, incendiary: 0x6a6f77, decoy: 0x7c7f5a };

function seeded(seed) {
  const value = Math.sin(seed * 12.9898) * 43758.5453;
  return value - Math.floor(value);
}

/** A pool of objects of one kind; each frame takes as many as it needs and hides the rest. */
class Pool {
  constructor(parent, create) {
    this.parent = parent;
    this.create = create;
    this.items = [];
    this.used = 0;
  }

  begin() {
    this.used = 0;
  }

  take() {
    if (this.used === this.items.length) {
      const item = this.create();
      this.parent.add(item);
      this.items.push(item);
    }
    const item = this.items[this.used++];
    item.visible = true;
    return item;
  }

  end() {
    for (let i = this.used; i < this.items.length; i++) this.items[i].visible = false;
  }
}

const flameVertex = /* glsl */`
attribute vec4 aFlame; // xyz position, w = phase
attribute vec2 aSize; // width, height
uniform float uTime;
varying vec2 vUv;
varying float vFrame;
varying float vFade;
void main() {
  // Cylindrical billboard: always upright, turned toward the camera.
  vec3 base = aFlame.xyz;
  vec3 toCamera = cameraPosition - base;
  vec3 right = normalize(vec3(-toCamera.y, toCamera.x, 0.0) + vec3(1e-4, 0.0, 0.0));
  float flicker = 0.85 + 0.15 * sin(uTime * 13.0 + aFlame.w * 7.0) + 0.08 * sin(uTime * 29.0 + aFlame.w * 3.0);
  vec3 world = base + right * position.x * aSize.x + vec3(0.0, 0.0, 1.0) * position.y * aSize.y * flicker;
  vUv = uv;
  vFrame = floor(mod(uTime * 18.0 + aFlame.w * 16.0, 16.0));
  vFade = aSize.y > 0.0 ? 1.0 : 0.0;
  gl_Position = projectionMatrix * viewMatrix * vec4(world, 1.0);
}`;

const flameFragment = /* glsl */`
uniform sampler2D uMap;
uniform float uOpacity;
varying vec2 vUv;
varying float vFrame;
varying float vFade;
void main() {
  vec2 cell = vec2(mod(vFrame, 4.0), 3.0 - floor(vFrame / 4.0));
  // Stay inside the cell so neighbouring frames never bleed in at a distance.
  vec4 color = texture2D(uMap, (cell + 0.04 + vUv * 0.92) / 4.0);
  gl_FragColor = vec4(color.rgb * 1.6 * uOpacity * vFade, 1.0);
}`;

export class EffectsSystem {
  constructor(weaponLibrary) {
    this.group = new THREE.Group();
    this.group.name = 'effects';
    this.smoke = new SmokeSystem();
    this.world = null;
    this.weaponLibrary = weaponLibrary;
    this.grenadeModels = new Map();
    this.fireCache = new Map();
    this.shotCache = new Map();
    this.showTrails = false;
    const plane = new THREE.PlaneGeometry(1, 1);
    const glow = glowTexture();
    const puffs = [0, 1, 2].map(puffTexture);
    this.glows = new Pool(this.group, () => {
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
        map: glow, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, toneMapped: false, fog: false,
      }));
      sprite.renderOrder = 20;
      return sprite;
    });
    this.stars = new Pool(this.group, () => {
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
        map: muzzleStarTexture(1), blending: THREE.AdditiveBlending, depthWrite: false, transparent: true,
        toneMapped: false, fog: false,
      }));
      sprite.renderOrder = 21;
      return sprite;
    });
    this.puffs = new Pool(this.group, () => {
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
        map: puffs[this.puffs.items.length % 3], depthWrite: false, transparent: true, fog: true,
      }));
      sprite.renderOrder = 15;
      return sprite;
    });
    this.rings = new Pool(this.group, () => {
      const mesh = new THREE.Mesh(plane, additive(ringTexture(), 0xffd9b0));
      mesh.renderOrder = 19;
      return mesh;
    });
    const scorch = scorchTexture();
    this.scorches = new Pool(this.group, () => {
      const mesh = new THREE.Mesh(plane, new THREE.MeshBasicMaterial({
        map: scorch, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -4,
        polygonOffsetUnits: -4,
      }));
      mesh.renderOrder = 5;
      return mesh;
    });
    const tracer = tracerTexture();
    this.tracers = new Pool(this.group, () => {
      const mesh = new THREE.Mesh(plane, additive(tracer, 0xffe2b0));
      mesh.renderOrder = 22;
      mesh.frustumCulled = false;
      return mesh;
    });
    this.grenades = new Pool(this.group, () => new THREE.Group());
    this.trails = new Pool(this.group, () => {
      const line = new THREE.Line(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({
        color: 0xffffff, transparent: true, opacity: .55, depthWrite: false,
      }));
      line.frustumCulled = false;
      return line;
    });
    this.flameMaterial = new THREE.ShaderMaterial({
      vertexShader: flameVertex,
      fragmentShader: flameFragment,
      uniforms: { uTime: { value: 0 }, uMap: { value: flameTexture() }, uOpacity: { value: 1 } },
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    });
    this.flamePlane = new THREE.PlaneGeometry(1, 1).translate(0, .5, 0);
    this.fires = new Map();
    // A fixed set of lights: changing the number of lights would recompile every map material.
    this.lights = Array.from({ length: 3 }, () => {
      const light = new THREE.PointLight(0xffa050, 0, 700, 1.6);
      this.group.add(light);
      return light;
    });
    this.c4 = new THREE.Group();
    this.c4.visible = false;
    this.c4Light = new THREE.Sprite(new THREE.SpriteMaterial({
      map: glow, color: 0xff2a1a, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true,
      toneMapped: false,
    }));
    this.c4Light.scale.setScalar(10);
    this.c4.add(this.c4Light);
    this.group.add(this.c4);
    this.c4Model = null;
    this.vector = new THREE.Vector3();
    this.vector2 = new THREE.Vector3();
  }

  setWorld(world) {
    if (world === this.world) return;
    this.world = world;
    this.smoke.setWorld(world);
    this.fireCache.clear();
    this.shotCache.clear();
  }

  /** Spread fire over the floor around the impact, stopping at walls and ledges, like an inferno. */
  fireCells(key, x, y, z) {
    if (this.fireCache.has(key)) return this.fireCache.get(key);
    const cells = [];
    const world = this.world;
    const origin = new THREE.Vector3(x, y, z + 12);
    const startFloor = world ? world.floorAt(origin, 64) ?? z : z;
    const seen = new Set(['0,0']);
    const queue = [[0, 0, startFloor, 0]];
    const from = new THREE.Vector3();
    const to = new THREE.Vector3();
    while (queue.length && cells.length < 64) {
      const [i, j, floor, distance] = queue.shift();
      cells.push({
        x: x + i * FIRE_STEP + (seeded(i * 31 + j * 7 + key) - .5) * 10,
        y: y + j * FIRE_STEP + (seeded(i * 13 + j * 17 + key) - .5) * 10,
        z: floor, distance, phase: seeded(i * 5 + j * 11 + key),
      });
      for (const [di, dj] of [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [-1, -1], [1, -1], [-1, 1]]) {
        const I = i + di, J = j + dj;
        const id = `${I},${J}`;
        if (seen.has(id)) continue;
        const reach = Math.hypot(I, J) * FIRE_STEP;
        if (reach > FIRE_RADIUS) continue;
        seen.add(id);
        if (!world) {
          queue.push([I, J, floor, reach]);
          continue;
        }
        from.set(x + i * FIRE_STEP, y + j * FIRE_STEP, floor + 10);
        to.set(x + I * FIRE_STEP, y + J * FIRE_STEP, floor + 10);
        if (world.blocked(from, to)) continue;
        // Fire flows down small steps and slopes but not up walls or off high ledges.
        to.z = floor + 24;
        const next = world.floorAt(to, 60);
        if (next === undefined || next > floor + 18) continue;
        queue.push([I, J, next, reach]);
      }
    }
    this.fireCache.set(key, cells);
    return cells;
  }

  fireMesh(key, cells) {
    let fire = this.fires.get(key);
    if (fire) return fire;
    // Three flames per cell, offset slightly, as one instanced draw.
    const count = cells.length * 3;
    const geometry = new THREE.InstancedBufferGeometry().copy(this.flamePlane);
    const flames = new Float32Array(count * 4);
    const sizes = new Float32Array(count * 2);
    geometry.setAttribute('aFlame', new THREE.InstancedBufferAttribute(flames, 4));
    geometry.setAttribute('aSize', new THREE.InstancedBufferAttribute(sizes, 2));
    geometry.instanceCount = count;
    const mesh = new THREE.Mesh(geometry, this.flameMaterial);
    mesh.frustumCulled = false;
    mesh.renderOrder = 18;
    this.group.add(mesh);
    fire = { mesh, flames, sizes, cells };
    this.fires.set(key, fire);
    return fire;
  }

  grenadeModel(kind) {
    const id = GRENADE_MODELS[kind];
    if (!this.grenadeModels.has(kind)) {
      const fallback = new THREE.Mesh(
        new THREE.CapsuleGeometry(1.4, 3.2, 3, 8).rotateX(Math.PI / 2),
        new THREE.MeshStandardMaterial({ color: GRENADE_COLORS[kind] ?? 0x777777, roughness: .6, metalness: .3 }),
      );
      const entry = { model: fallback };
      this.grenadeModels.set(kind, entry);
      this.weaponLibrary?.load(id)?.then(model => {
        if (model) entry.model = model;
      }).catch(() => {});
    }
    return this.grenadeModels.get(kind).model;
  }

  /** Shooter eye, aim direction and impact point for one shot, cached per round. */
  shot(replay, round, index) {
    const cacheKey = `${round.number}:${index}`;
    if (this.shotCache.has(cacheKey)) return this.shotCache.get(cacheKey);
    const [tick, slot] = round.shots[index];
    const pose = replay.poseAt(slot, tick);
    let result = null;
    if (pose) {
      const eye = new THREE.Vector3(pose.x, pose.y, pose.z + 64 - 18 * pose.duck);
      // The bullet follows the eye angles plus the full recoil (aim punch); the camera shows only part of it.
      const pitch = pose.pitch + THREE.MathUtils.degToRad((pose.punchPitch ?? 0) * 2);
      const yaw = pose.yaw + THREE.MathUtils.degToRad((pose.punchYaw ?? 0) * 2);
      const direction = new THREE.Vector3(Math.cos(yaw) * Math.cos(pitch), Math.sin(yaw) * Math.cos(pitch), -Math.sin(pitch));
      const distance = this.world ? Math.min(this.world.raycast(eye, direction, 8192), 8192) : 4096;
      const hit = eye.clone().addScaledVector(direction, Number.isFinite(distance) ? distance : 4096);
      // Third-person muzzle: in front of the right hand, roughly where the barrel ends.
      const right = new THREE.Vector3(Math.sin(yaw), -Math.cos(yaw), 0);
      const muzzle = eye.clone().addScaledVector(direction, 26).addScaledVector(right, 5).add(new THREE.Vector3(0, 0, -7));
      result = { eye, direction, hit, muzzle, impact: Number.isFinite(distance) };
    }
    this.shotCache.set(cacheKey, result);
    if (this.shotCache.size > 4000) this.shotCache.delete(this.shotCache.keys().next().value);
    return result;
  }

  /**
   * Draw every effect alive at `tick`. `replay` provides poseAt(slot, tick) and the POV slot (whose own
   * muzzle flash is drawn by the view model instead).
   */
  update(round, tick, rate, camera, replay, time) {
    for (const pool of [this.glows, this.stars, this.puffs, this.rings, this.scorches, this.tracers, this.grenades, this.trails]) {
      pool.begin();
    }
    const lightQueue = [];
    const seconds = value => (tick - value) / rate;
    const smokes = [];
    const holes = [];
    const bullets = [];
    const activeFires = new Set();
    this.flameMaterial.uniforms.uTime.value = time;
    const effects = round.effects ?? [];
    for (const [kind, start, end, x, y, z, , id] of effects) {
      if (tick < start) continue;
      const age = seconds(start);
      const key = id ?? Math.round(start * 7 + x);
      if (kind === 'smoke' && tick < end) {
        smokes.push({ key: `${round.number}:${key}:${start}`, x, y, z, age, remaining: (end - tick) / rate });
      } else if (kind === 'fire' && tick < end + .6 * rate) {
        this.drawFire(`${round.number}:${key}:${start}`, x, y, z, age, (end - tick) / rate, activeFires, lightQueue);
      } else if (kind === 'flash' && age < SECONDS.flash) {
        this.drawFlash(x, y, z, age, lightQueue);
      } else if (kind === 'he') {
        if (age < HE_CLEAR) holes.push({ x, y, z, age });
        this.drawExplosion(x, y, z, age, 1, lightQueue);
      } else if (kind === 'decoy' && tick < end + rate) {
        this.drawDecoy(x, y, z, start, end, tick, rate, lightQueue);
      }
    }
    // Build upcoming smoke volumes ahead of time, one per frame, so a smoke never stalls the frame it pops.
    for (const [kind, start, , x, y, z, , id] of effects) {
      if (kind !== 'smoke' || start <= tick || start - tick > 3 * rate) continue;
      const key = `${round.number}:${id ?? Math.round(start * 7 + x)}:${start}`;
      if (this.smoke.volumes.has(key) || !this.world) continue;
      this.smoke.volume(key, x, y, z);
      break;
    }
    for (const [key, fire] of this.fires) {
      fire.mesh.visible = activeFires.has(key);
      if (!fire.mesh.visible && this.fires.size > 12) {
        this.group.remove(fire.mesh);
        fire.mesh.geometry.dispose();
        this.fires.delete(key);
      }
    }
    this.drawGrenades(round, tick, rate, time);
    this.drawShots(round, tick, rate, camera, replay, bullets);
    this.drawC4(round, tick, rate, replay, time, lightQueue);
    // Brightest lights win the three slots.
    lightQueue.sort((a, b) => b.intensity - a.intensity);
    this.lights.forEach((light, index) => {
      const entry = lightQueue[index];
      light.intensity = entry ? entry.intensity : 0;
      if (entry) {
        light.position.set(entry.x, entry.y, entry.z);
        light.color.setHex(entry.color);
        light.distance = entry.distance;
      }
    });
    for (const pool of [this.glows, this.stars, this.puffs, this.rings, this.scorches, this.tracers, this.grenades, this.trails]) {
      pool.end();
    }
    return this.smoke.update({ smokes, holes, bullets, time });
  }

  drawFire(key, x, y, z, age, remaining, active, lights) {
    const cells = this.fireCells(key.length + Math.round(x * 3 + y), x, y, z);
    const fire = this.fireMesh(key, cells);
    active.add(key);
    const ending = THREE.MathUtils.clamp(remaining / .6 + .0, 0, 1);
    let lit = 0;
    let index = 0;
    for (const cell of cells) {
      const born = cell.distance / FIRE_SPREAD;
      const grown = THREE.MathUtils.clamp((age - born) / .25, 0, 1) * (remaining > 0 ? 1 : ending);
      const flicker = .8 + .2 * Math.sin(age * 9 + cell.phase * 20);
      for (let k = 0; k < 3; k++) {
        const offset = (k - 1) * 7;
        fire.flames.set([cell.x + offset * Math.cos(cell.phase * 6), cell.y + offset * Math.sin(cell.phase * 6), cell.z,
          cell.phase + k * .31], index * 4);
        const height = grown * (k === 1 ? 46 : 30 + 10 * seeded(cell.phase * 100 + k)) * flicker * (remaining > 0 ? 1 : ending);
        fire.sizes.set([height * .75, height], index * 2);
        index++;
      }
      if (grown > 0) {
        lit++;
        // Scorched floor under the flames.
        const scorch = this.scorches.take();
        scorch.position.set(cell.x, cell.y, cell.z + .6);
        scorch.scale.setScalar(52);
        scorch.material.opacity = Math.min(1, grown * 1.2);
        // Low smoke rising off the fire.
        if (cell.phase < .35) {
          const lifetime = 2.2;
          const t = ((age + cell.phase * 7) % lifetime) / lifetime;
          const puff = this.puffs.take();
          puff.position.set(cell.x, cell.y, cell.z + 40 + t * 120);
          puff.scale.setScalar(40 + t * 90);
          puff.material.color.setRGB(.18, .16, .15);
          puff.material.opacity = .35 * Math.sin(Math.PI * t) * grown;
        }
      }
    }
    fire.mesh.geometry.getAttribute('aFlame').needsUpdate = true;
    fire.mesh.geometry.getAttribute('aSize').needsUpdate = true;
    if (lit) {
      lights.push({
        x, y, z: z + 40, color: 0xff8a3a, distance: 520,
        intensity: 2.4e3 * Math.min(1, lit / 12) * (.85 + .15 * Math.sin(age * 23)) * (remaining > 0 ? 1 : ending),
      });
    }
  }

  drawFlash(x, y, z, age, lights) {
    // A blinding white pop: big soft glow and a short star, gone within half a second.
    const t = age / SECONDS.flash;
    const glow = this.glows.take();
    glow.position.set(x, y, z);
    glow.scale.setScalar(160 + 420 * Math.sqrt(t));
    glow.material.color.setRGB(1, 1, .96);
    glow.material.opacity = (1 - t) ** 2.2 * 1.4;
    if (age < .12) {
      const star = this.stars.take();
      star.position.set(x, y, z);
      star.scale.setScalar(120 * (1 - age / .12) + 40);
      star.material.opacity = 1 - age / .12;
      star.material.rotation = x;
    }
    lights.push({ x, y, z, color: 0xf4f6ff, distance: 1100, intensity: 6e4 * Math.max(0, 1 - age / .2) ** 2 });
  }

  drawExplosion(x, y, z, age, size, lights) {
    if (age < 0) return;
    const floor = this.world?.floorAt(this.vector.set(x, y, z + 8), 160) ?? z;
    if (age < .55) {
      // Fireball: hot core that swells and cools to orange.
      const t = age / .55;
      for (let i = 0; i < 4; i++) {
        const glow = this.glows.take();
        const angle = i * 1.9 + x;
        const spread = 30 * size * t;
        glow.position.set(x + Math.cos(angle) * spread, y + Math.sin(angle) * spread, z + 10 * size + i * 6 * t);
        glow.scale.setScalar((90 + 200 * Math.sqrt(t)) * size * (1 - i * .12));
        glow.material.color.setRGB(1, .75 - .35 * t, .35 - .3 * t);
        glow.material.opacity = (1 - t) ** 1.5;
      }
    }
    if (age < .4) {
      const ring = this.rings.take();
      ring.position.set(x, y, floor + 2);
      ring.rotation.set(0, 0, 0);
      ring.scale.setScalar((40 + 700 * Math.sqrt(age / .4)) * size);
      ring.material.opacity = .7 * (1 - age / .4);
    }
    if (age < SECONDS.he * size) {
      // Dark smoke that rises and spreads after the blast.
      for (let i = 0; i < 7; i++) {
        const t = age / (SECONDS.he * size);
        const puff = this.puffs.take();
        const angle = i / 7 * Math.PI * 2 + x;
        const spread = (20 + 90 * Math.sqrt(t)) * size;
        puff.position.set(x + Math.cos(angle) * spread, y + Math.sin(angle) * spread, z + (10 + 70 * t) * size);
        puff.scale.setScalar((60 + 150 * Math.sqrt(t)) * size);
        const shade = .22 + .12 * t;
        puff.material.color.setRGB(shade, shade * .95, shade * .9);
        puff.material.opacity = .55 * Math.min(1, age / .12) * (1 - t) ** 1.2;
      }
    }
    const scorch = this.scorches.take();
    scorch.position.set(x, y, floor + .6);
    scorch.scale.setScalar(150 * size);
    scorch.material.opacity = .9;
    if (age < .35) {
      lights.push({ x, y, z: z + 30, color: 0xffa24a, distance: 900 * size, intensity: 3e4 * size * (1 - age / .35) ** 2 });
    }
  }

  drawDecoy(x, y, z, start, end, tick, rate, lights) {
    // The decoy fakes bursts of gunfire: short flashes on a pseudo-random rhythm, then a small pop.
    if (tick < end) {
      const elapsed = (tick - start) / rate;
      const slot = Math.floor(elapsed / .7);
      const local = elapsed - slot * .7;
      const burst = seeded(start + slot) < .55;
      const shots = 1 + Math.floor(seeded(start * 3 + slot) * 3);
      for (let i = 0; i < shots; i++) {
        const shotAge = local - i * .11;
        if (!burst || shotAge < 0 || shotAge > .05) continue;
        const star = this.stars.take();
        star.position.set(x, y, z + 6);
        star.scale.setScalar(26);
        star.material.opacity = 1 - shotAge / .05;
        lights.push({ x, y, z: z + 10, color: 0xffb060, distance: 300, intensity: 1.2e3 });
      }
    } else {
      this.drawExplosion(x, y, z, (tick - end) / rate, .35, lights);
    }
  }

  drawGrenades(round, tick, rate, time) {
    for (const [kind, slot, start, end, step, path] of round.nades ?? []) {
      // Smoke grenades rest on the floor until they go off, like the projectile in game.
      const resting = kind === 'smoke' ? this.restingUntil(round, end, path) : end;
      if (tick < start || tick > resting) continue;
      const points = path.length / 3;
      const position = Math.min(points - 1, (tick - start) / step);
      const index = Math.floor(position);
      const fraction = position - index;
      const next = Math.min(points - 1, index + 1);
      const group = this.grenades.take();
      const model = this.grenadeModel(kind === 'molotov' && this.isIncendiary(round, slot) ? 'incendiary' : kind);
      if (group.userData.model !== model) {
        group.clear();
        group.add(model.clone());
        group.userData.model = model;
      }
      group.position.set(
        THREE.MathUtils.lerp(path[index * 3], path[next * 3], fraction),
        THREE.MathUtils.lerp(path[index * 3 + 1], path[next * 3 + 1], fraction),
        THREE.MathUtils.lerp(path[index * 3 + 2], path[next * 3 + 2], fraction) + 2,
      );
      const moving = index < points - 1;
      if (moving) {
        const dx = path[next * 3] - path[index * 3];
        const dy = path[next * 3 + 1] - path[index * 3 + 1];
        group.rotation.set((tick - start) / rate * 14, 0, Math.atan2(dy, dx));
      } else {
        group.rotation.set(Math.PI / 2, 0, slot);
      }
      if (this.showTrails) {
        const trail = this.trails.take();
        const visible = Math.min(points, index + 2);
        const positions = new Float32Array(path.slice(0, visible * 3));
        positions[visible * 3 - 3] = group.position.x;
        positions[visible * 3 - 2] = group.position.y;
        positions[visible * 3 - 1] = group.position.z - 2;
        trail.geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
        trail.geometry.setDrawRange(0, visible);
        trail.material.color.setHex(GRENADE_COLORS[kind] ?? 0xffffff).offsetHSL(0, .2, .35);
      }
    }
    void time;
  }

  restingUntil(round, end, path) {
    const x = path.at(-3);
    const y = path.at(-2);
    const smoke = (round.effects ?? []).find(effect => effect[0] === 'smoke' && effect[1] >= end - 4 &&
      Math.hypot(effect[3] - x, effect[4] - y) < 64);
    return smoke ? smoke[2] : end;
  }

  isIncendiary(round, slot) {
    const row = round.frames[0]?.[1].find(item => item[0] === slot);
    return row?.[1] === 3;
  }

  drawShots(round, tick, rate, camera, replay, bullets) {
    const shots = round.shots ?? [];
    if (!shots.length) return;
    const window = Math.max(BULLET_CLEAR, SECONDS.tracer, SECONDS.impact);
    // Shots are sorted by tick: binary search for the first one inside the window.
    let low = 0;
    let high = shots.length;
    const first = tick - window * rate;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (shots[middle][0] < first) low = middle + 1;
      else high = middle;
    }
    const counts = new Map();
    for (let i = low; i < shots.length && shots[i][0] <= tick; i++) {
      const [shotTick, slot, weapon, silenced] = shots[i];
      if (NO_TRACER.test(weapon)) continue;
      const shot = this.shot(replay, round, i);
      if (!shot) continue;
      const age = (tick - shotTick) / rate;
      bullets.push({ from: shot.eye, to: shot.hit, age });
      const own = replay.povSlot === slot;
      if (age < SECONDS.muzzle && !own) {
        const strength = 1 - age / SECONDS.muzzle;
        const star = this.stars.take();
        star.position.copy(shot.muzzle);
        star.scale.setScalar((silenced ? 6 : 16) * (.8 + .4 * strength));
        star.material.opacity = strength;
        star.material.rotation = shotTick;
        const glow = this.glows.take();
        glow.position.copy(shot.muzzle);
        glow.scale.setScalar(silenced ? 10 : 34);
        glow.material.color.setRGB(1, .72, .4);
        glow.material.opacity = .6 * strength;
      }
      // Count this player's shots to pick every third bullet for automatic weapons.
      const shotNumber = (counts.get(slot) ?? this.shotIndex(round, i, slot)) + 1;
      counts.set(slot, shotNumber);
      const tracerShot = !TRACER_EVERY_THIRD.test(weapon) || shotNumber % 3 === 1;
      if (tracerShot && age < SECONDS.tracer) this.drawTracer(own ? this.povMuzzle(shot, camera) : shot.muzzle, shot.hit, age, camera);
      if (shot.impact && age < SECONDS.impact && age >= shot.hit.distanceTo(shot.eye) / TRACER_SPEED) {
        const t = age / SECONDS.impact;
        const puff = this.puffs.take();
        puff.position.copy(shot.hit).addScaledVector(shot.direction, -4);
        puff.scale.setScalar(8 + 26 * Math.sqrt(t));
        puff.material.color.setRGB(.55, .5, .44);
        puff.material.opacity = .6 * (1 - t);
        if (age < .04) {
          const spark = this.stars.take();
          spark.position.copy(puff.position);
          spark.scale.setScalar(7);
          spark.material.opacity = 1 - age / .04;
        }
      }
    }
  }

  /** Index of this shot among the player's shots in the round (cached on the round's shot list). */
  shotIndex(round, index, slot) {
    const shots = round.shots;
    if (!shots.ordinals) {
      const counter = new Map();
      shots.ordinals = shots.map(([, shooter]) => {
        const value = counter.get(shooter) ?? 0;
        counter.set(shooter, value + 1);
        return value;
      });
    }
    void slot;
    return shots.ordinals[index];
  }

  povMuzzle(shot, camera) {
    // From the first-person weapon: lower right of the screen.
    const origin = this.vector2.copy(camera.position);
    const right = this.vector.set(1, 0, 0).applyQuaternion(camera.quaternion);
    origin.addScaledVector(right, 6);
    const up = this.vector.set(0, 1, 0).applyQuaternion(camera.quaternion);
    origin.addScaledVector(up, -5);
    origin.addScaledVector(shot.direction, 24);
    return origin.clone();
  }

  drawTracer(from, to, age, camera) {
    const total = from.distanceTo(to);
    const head = Math.min(total, age * TRACER_SPEED);
    const tail = Math.max(0, head - TRACER_LENGTH);
    if (head <= tail + 1) return;
    const direction = this.vector.subVectors(to, from).normalize();
    const start = from.clone().addScaledVector(direction, tail);
    const end = from.clone().addScaledVector(direction, head);
    const mesh = this.tracers.take();
    mesh.position.addVectors(start, end).multiplyScalar(.5);
    // Face the camera while lying along the bullet's path.
    const toCamera = this.vector2.subVectors(camera.position, mesh.position).normalize();
    const side = new THREE.Vector3().crossVectors(direction, toCamera).normalize();
    const normal = new THREE.Vector3().crossVectors(direction, side).normalize();
    mesh.matrixAutoUpdate = true;
    mesh.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(direction, side, normal));
    mesh.scale.set(head - tail, 1.6, 1);
    mesh.material.opacity = .9;
  }

  drawC4(round, tick, rate, replay, time, lights) {
    const plant = round.plant;
    if (typeof plant !== 'number' || tick < plant) {
      this.c4.visible = false;
      return;
    }
    if (!round.c4Position) {
      const planter = round.actions?.findLast?.(([actionTick, , kind]) => kind === 'plant' && actionTick <= plant);
      const slot = planter?.[1] ?? null;
      const pose = slot !== null ? replay.poseAt(slot, plant) : null;
      round.c4Position = pose ? [pose.x + Math.cos(pose.yaw) * 14, pose.y + Math.sin(pose.yaw) * 14, pose.z, pose.yaw] : null;
    }
    if (!round.c4Position) {
      this.c4.visible = false;
      return;
    }
    const [x, y, z, yaw] = round.c4Position;
    const elapsed = (tick - plant) / rate;
    const exploded = round.winner === 'T' && round.end - plant >= (C4_TIMER - 1) * rate;
    if (exploded && elapsed >= C4_TIMER) {
      this.c4.visible = false;
      this.drawExplosion(x, y, z + 10, elapsed - C4_TIMER, 3.2, lights);
      return;
    }
    this.c4.visible = true;
    this.c4.position.set(x, y, z);
    this.c4.rotation.set(0, 0, yaw);
    if (!this.c4Model && this.weaponLibrary) {
      this.c4Model = 'loading';
      this.weaponLibrary.load('weapon_c4')?.then(model => {
        if (model) {
          const copy = model.clone();
          copy.rotation.set(0, 0, 0);
          this.c4.add(copy);
        }
      }).catch(() => {});
    }
    // The LED blinks faster as the timer runs out, as the beeps do.
    const ended = tick >= round.end;
    const remaining = Math.max(0, C4_TIMER - elapsed);
    const interval = THREE.MathUtils.clamp(.15 + .85 * (remaining / C4_TIMER) ** 1.5, .12, 1);
    const on = !ended && (elapsed % interval) < .08;
    this.c4Light.position.set(2, 0, 5);
    this.c4Light.material.opacity = on ? 1 : .12;
    if (on) lights.push({ x, y, z: z + 8, color: 0xff2010, distance: 120, intensity: 60 });
    void time;
  }

  dispose() {
    this.smoke.dispose();
    for (const fire of this.fires.values()) fire.mesh.geometry.dispose();
    this.fires.clear();
  }
}
