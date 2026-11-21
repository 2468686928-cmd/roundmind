import * as THREE from 'three';
import { GLTFLoader } from './vendor/addons/loaders/GLTFLoader.js';
import { clone as cloneSkinned } from './vendor/addons/utils/SkeletonUtils.js';
import { additive, glowTexture, muzzleStarTexture, muzzleTexture } from './fx-textures.mjs';

// First-person weapon ("view model").
//
// With the official export (export-viewmodels.py + pack-viewmodels.py) the weapon's own skeleton plays the
// game's animation clips (draw, idle, shoot, reload, inspect, throw ...) and the shared arms model is
// bone-merged onto it every frame, which is how CS2 draws the view model. Without that export the viewer
// falls back to the static models and animates them procedurally.
//
// Both paths add the same per-frame motion the game layers on top: walk bob, view lag (sway), landing dip,
// muzzle flash, ejected casings, and the viewmodel_fov / viewmodel_offset_* view settings.

const INCH = 1 / 0.0254;
const VIEWMODELS = 'assets/viewmodels/';
export const DEFAULT_VIEW = Object.freeze({ fov: 68, x: 2.5, y: 0, z: -1.5 });
// Source FOV values are horizontal at 4:3. three.js cameras take the vertical angle.
export const verticalFov = horizontal =>
  THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(horizontal) / 2) * .75));

const SNIPERS = /awp|ssg08|scar20|g3sg1/;
const NO_EJECT = /knife|bayonet|karambit|dagger|grenade|flashbang|molotov|incendiary|decoy|c4|taser|healthshot|nova|xm1014|mag7|sawedoff|awp|ssg08/;
// Weapons whose shots fire slower than this many seconds apart cycle a bolt or pump; the procedural fallback
// keeps the recoil a little longer for them.
const BOLT = /awp|ssg08|nova|mag7|sawedoff|deagle|revolver/;

function easeOutCubic(t) {
  return 1 - (1 - t) ** 3;
}

function damp(current, target, lambda, dt) {
  return THREE.MathUtils.lerp(current, target, 1 - Math.exp(-lambda * dt));
}

/** Second-order spring: the view model's lag and kick settle like a damped mass, not a linear fade. */
class Spring {
  constructor(stiffness, damping) {
    this.k = stiffness;
    this.c = damping;
    this.x = 0;
    this.v = 0;
  }

  step(target, dt) {
    const steps = Math.max(1, Math.ceil(dt / (1 / 240)));
    const h = dt / steps;
    for (let i = 0; i < steps; i++) {
      this.v += (-this.k * (this.x - target) - this.c * this.v) * h;
      this.x += this.v * h;
    }
    return this.x;
  }

  reset() {
    this.x = this.v = 0;
  }
}

class OfficialLibrary {
  constructor(catalog) {
    this.catalog = catalog;
    this.loader = new GLTFLoader();
    this.cache = new Map();
  }

  static async open() {
    try {
      const response = await fetch(VIEWMODELS + 'catalog.json');
      if (!response.ok) return null;
      const catalog = await response.json();
      return catalog.version === 1 ? new OfficialLibrary(catalog) : null;
    } catch {
      return null;
    }
  }

  has(id) {
    return !!this.catalog.models[id];
  }

  load(id) {
    if (!this.has(id)) return Promise.resolve(null);
    if (!this.cache.has(id)) {
      this.cache.set(id, this.loader.loadAsync(VIEWMODELS + id + '.glb').catch(error => {
        this.cache.delete(id);
        throw error;
      }));
    }
    return this.cache.get(id);
  }
}

/** Plays official clips on one weapon and keeps the arms bone-merged onto its skeleton. */
class OfficialRig {
  constructor(weaponGltf, armsGltf, info) {
    this.object = new THREE.Group();
    this.weapon = cloneSkinned(weaponGltf.scene);
    this.object.add(this.weapon);
    this.arms = armsGltf ? cloneSkinned(armsGltf.scene) : null;
    if (this.arms) this.object.add(this.arms);
    for (const root of [this.weapon, this.arms]) {
      root?.traverse(part => {
        if (!part.isMesh) return;
        part.frustumCulled = false;
        part.renderOrder = 999;
        if (part.material) part.material.envMapIntensity = .6;
      });
    }
    this.mixer = new THREE.AnimationMixer(this.weapon);
    this.clips = new Map(weaponGltf.animations.map(clip => [clip.name, clip]));
    this.roles = info.clips ?? {};
    this.current = null;
    this.queue = [];
    this.pairs = [];
    if (this.arms) {
      const bones = new Map();
      this.weapon.traverse(part => {
        if (part.isBone) bones.set(part.name, part);
      });
      this.arms.traverse(part => {
        if (part.isBone && bones.has(part.name)) this.pairs.push([part, bones.get(part.name)]);
      });
    }
    this.shootIndex = 0;
    this.muzzle = this.findMuzzle();
  }

  /** The bone nearest to the front of the weapon in its rest pose carries the muzzle flash. */
  findMuzzle() {
    const named = [];
    this.weapon.traverse(part => {
      if (/muzzle|flash/i.test(part.name)) named.push(part);
    });
    if (named.length) return { node: named[0], offset: new THREE.Vector3() };
    this.weapon.updateMatrixWorld(true);
    const box = new THREE.Box3();
    this.weapon.traverse(part => {
      if (part.isMesh && !/arm|hand|glove|sleeve/i.test(part.name)) box.expandByObject(part, true);
    });
    if (box.isEmpty()) return null;
    // glTF +Z is the game's forward axis.
    const front = new THREE.Vector3((box.min.x + box.max.x) / 2, box.max.y - (box.max.y - box.min.y) * .35, box.max.z);
    let nearest = this.weapon;
    let distance = Infinity;
    const position = new THREE.Vector3();
    this.weapon.traverse(part => {
      if (!part.isBone || /arm|hand|finger|clav|wrist|elbow/i.test(part.name)) return;
      part.getWorldPosition(position);
      const d = position.distanceToSquared(front);
      if (d < distance) {
        distance = d;
        nearest = part;
      }
    });
    const offset = nearest.worldToLocal(front.clone());
    return { node: nearest, offset };
  }

  clip(role, pick = 0) {
    const names = this.roles[role];
    if (!names?.length) return null;
    return this.clips.get(names[pick % names.length]) ?? null;
  }

  has(role) {
    return !!this.clip(role);
  }

  play(role, { loop = false, fade = .08, pick = 0, then = 'idle' } = {}) {
    const clip = this.clip(role, pick);
    if (!clip) return false;
    const action = this.mixer.clipAction(clip);
    action.reset();
    action.setLoop(loop ? THREE.LoopRepeat : THREE.LoopOnce, Infinity);
    action.clampWhenFinished = !loop;
    action.enabled = true;
    action.setEffectiveWeight(1);
    if (this.current && this.current !== action && fade > 0) action.crossFadeFrom(this.current, fade, false);
    else if (this.current && this.current !== action) this.current.stop();
    action.play();
    this.current = action;
    this.currentRole = role;
    this.then = loop ? null : then;
    return true;
  }

  draw() {
    this.mixer.stopAllAction();
    this.current = null;
    if (!this.play('draw', { fade: 0 })) this.play('idle', { loop: true, fade: 0 });
  }

  shoot(last) {
    if (last && this.play('shoot_last', { fade: .03 })) return;
    if (this.play('shoot', { fade: .03, pick: this.shootIndex++ })) return;
    this.play('heavy', { fade: .03 });
  }

  reload() {
    if (this.has('reload')) {
      this.play('reload', { fade: .12 });
      return;
    }
    // Shotguns: start, one insert per missing shell, end. The demo does not say how many shells, so use three.
    if (this.play('reload_start', { fade: .1, then: null })) {
      this.queue = ['reload_loop', 'reload_loop', 'reload_loop', 'reload_end'];
    }
  }

  update(dt) {
    this.mixer.update(dt);
    const action = this.current;
    if (action && !action.isRunning() && action.loop === THREE.LoopOnce) {
      const next = this.queue.shift();
      if (next) this.play(next, { fade: .05, then: this.queue.length ? null : 'idle' });
      else if (this.then === 'idle') this.play('idle', { loop: true, fade: .18 });
    }
    this.merge();
  }

  /** Copy the weapon skeleton's pose onto the arms, bone by bone (the game's bone merge). */
  merge() {
    if (!this.pairs.length) return;
    this.object.updateMatrixWorld(true);
    const local = OfficialRig.local ??= new THREE.Matrix4();
    const inverse = OfficialRig.inverse ??= new THREE.Matrix4();
    for (const [bone, source] of this.pairs) {
      inverse.copy(bone.parent.matrixWorld).invert();
      local.multiplyMatrices(inverse, source.matrixWorld);
      local.decompose(bone.position, bone.quaternion, bone.scale);
      bone.matrix.copy(local);
      bone.matrixWorld.multiplyMatrices(bone.parent.matrixWorld, local);
    }
  }

  dispose() {
    this.mixer.stopAllAction();
    this.mixer.uncacheRoot(this.weapon);
  }
}

/** Static model from the existing library, animated procedurally. */
class FallbackRig {
  constructor(model) {
    this.object = new THREE.Group();
    const frame = new THREE.Group();
    // Game axes (X forward, Y left, Z up) to camera axes (−Z forward, +X right, +Y up).
    frame.quaternion.setFromRotationMatrix(new THREE.Matrix4().set(
      0, -1, 0, 0,
      0, 0, 1, 0,
      -1, 0, 0, 0,
      0, 0, 0, 1,
    ));
    this.object.add(frame);
    const category = model.weapon.userData.category;
    // Muzzle: the front of the weapon's bounding box in its own (game) axes, measured before it is mounted.
    model.weapon.removeFromParent();
    model.weapon.position.set(0, 0, 0);
    model.weapon.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(model.weapon, true);
    this.muzzle = box.isEmpty() ? null : {
      node: model.weapon,
      offset: new THREE.Vector3(box.max.x, (box.min.y + box.max.y) / 2, box.max.z - (box.max.z - box.min.z) * .3),
    };
    if (model.arms) {
      model.arms.scale.setScalar(.46);
      model.arms.position.set(-2.5, -22, -9);
      frame.add(model.arms);
    }
    frame.add(model.weapon);
    this.object.traverse(part => {
      if (part.isMesh) {
        part.renderOrder = 999;
        part.frustumCulled = false;
      }
    });
    // Hold positions tuned for the static models (camera space, inches).
    const hold = {
      pistol: [3.1, -5.4, -8.5], knife: [4.5, -8.8, -10], grenade: [4.5, -5.6, -9.5],
    }[category] ?? [4.6, -7.0, -18];
    this.object.position.fromArray(hold);
    this.hold = this.object.position.clone();
    this.category = category;
    this.weaponId = model.weapon.userData.weaponId ?? '';
    this.kick = new Spring(520, 30);
    this.tilt = new Spring(380, 24);
    this.action = null;
  }

  draw() {
    this.action = { kind: 'draw', age: 0, duration: this.category === 'knife' ? .55 : .7 };
  }

  shoot() {
    if (this.category === 'knife') this.action = { kind: 'slash', age: 0, duration: .45 };
    else if (this.category === 'grenade') this.action = { kind: 'throw', age: 0, duration: .55 };
    else {
      const heavy = BOLT.test(this.weaponId);
      this.kick.v += heavy ? 70 : 38;
      this.tilt.v += heavy ? 7 : 3.4;
      if (heavy) this.action = { kind: 'cycle', age: 0, duration: 1.1 };
    }
  }

  reload() {
    if (this.category === 'long' || this.category === 'pistol') {
      this.action = { kind: 'reload', age: 0, duration: this.category === 'pistol' ? 2.1 : 2.5 };
    }
  }

  update(dt) {
    const object = this.object;
    object.position.copy(this.hold);
    object.rotation.set(0, 0, 0);
    const back = this.kick.step(0, dt);
    const up = this.tilt.step(0, dt);
    object.position.z += back * .05;
    object.rotation.x += up * .012;
    const action = this.action;
    if (!action) return;
    action.age += dt;
    const t = Math.min(1, action.age / action.duration);
    if (action.kind === 'draw') {
      const e = easeOutCubic(t);
      object.position.y -= (1 - e) * 7;
      object.rotation.x -= (1 - e) * .9;
      object.rotation.z += (1 - e) * .25;
    } else if (action.kind === 'reload' || action.kind === 'cycle') {
      // Lower, roll toward the off hand, hold, and come back, like the magazine change silhouette.
      const curve = Math.sin(Math.PI * Math.min(1, t * 1.15)) ** .7;
      object.position.y -= curve * (action.kind === 'reload' ? 2.6 : 1.1);
      object.rotation.z += curve * (action.kind === 'reload' ? .42 : .18);
      object.rotation.x -= curve * .18;
    } else if (action.kind === 'slash') {
      const swing = Math.sin(Math.PI * t);
      object.rotation.y += swing * .9;
      object.rotation.z -= swing * .5;
      object.position.x -= swing * 3;
      object.position.z -= swing * 2;
    } else if (action.kind === 'throw') {
      const swing = Math.sin(Math.PI * Math.min(1, t * 1.3));
      object.position.z -= swing * 6;
      object.position.y += swing * 3;
      object.rotation.x += swing * .6;
      object.visible = t < .55 || t > .98;
    }
    if (t >= 1) {
      this.action = null;
      object.visible = true;
    }
  }

  dispose() {}
}

/** Short-lived additive flash at the muzzle: side flame, front star and a light on the hands. */
class MuzzleFlash {
  constructor(parent) {
    this.group = new THREE.Group();
    this.group.visible = false;
    this.side = [0, 1, 2].map(variant => additive(muzzleTexture(variant)));
    this.front = [0, 1, 2].map(variant => additive(muzzleStarTexture(variant)));
    const plane = new THREE.PlaneGeometry(1, 1);
    this.sideMesh = new THREE.Mesh(plane, this.side[0]);
    this.sideMesh2 = new THREE.Mesh(plane, this.side[0]);
    this.frontMesh = new THREE.Mesh(plane, this.front[0]);
    this.glow = new THREE.Mesh(plane, additive(glowTexture(), 0xffc47a));
    for (const mesh of [this.sideMesh, this.sideMesh2, this.frontMesh, this.glow]) {
      mesh.renderOrder = 1001;
      mesh.frustumCulled = false;
      this.group.add(mesh);
    }
    this.light = new THREE.PointLight(0xffb565, 0, 40, 2);
    this.group.add(this.light);
    parent.add(this.group);
    this.age = Infinity;
  }

  fire(silenced) {
    this.age = 0;
    this.silenced = silenced;
    const variant = Math.floor(Math.random() * 3);
    this.sideMesh.material = this.sideMesh2.material = this.side[variant];
    this.frontMesh.material = this.front[variant];
    this.frontMesh.rotation.z = Math.random() * Math.PI;
  }

  /** `anchor` is the muzzle position and `forward` the barrel direction, both in the view model's space. */
  update(dt, anchor, forward) {
    this.age += dt;
    // The flash lasts about two frames at 64 tick; fade it with the age so slow motion stays correct.
    const life = this.silenced ? .03 : .05;
    const strength = this.age < life ? 1 - this.age / life : 0;
    this.group.visible = strength > 0 && !!anchor;
    if (!this.group.visible) {
      this.light.intensity = 0;
      return;
    }
    const scale = this.silenced ? .35 : 1;
    this.group.position.copy(anchor);
    this.group.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, -1), forward);
    const length = 7 * scale * (.8 + .4 * strength);
    for (const [mesh, roll] of [[this.sideMesh, 0], [this.sideMesh2, Math.PI / 2]]) {
      mesh.scale.set(length, length * .55, 1);
      mesh.position.set(0, 0, -length * .32);
      mesh.rotation.set(0, Math.PI / 2, roll);
      mesh.material.opacity = strength;
    }
    this.frontMesh.scale.setScalar(4.2 * scale);
    this.frontMesh.material.opacity = strength;
    this.glow.scale.setScalar(9 * scale);
    this.glow.material.opacity = .5 * strength;
    this.light.intensity = 260 * strength * scale;
  }
}

/** Brass casings thrown out of the ejection port; simple ballistic arcs in camera space. */
class Casings {
  constructor(parent) {
    this.parent = parent;
    this.geometry = new THREE.CylinderGeometry(.11, .11, .75, 8).rotateZ(Math.PI / 2);
    this.material = new THREE.MeshStandardMaterial({ color: 0xc8a050, metalness: .9, roughness: .35 });
    this.items = [];
  }

  eject(origin) {
    const mesh = this.items.length >= 12 ? this.items.shift().mesh : new THREE.Mesh(this.geometry, this.material);
    mesh.renderOrder = 1000;
    mesh.position.copy(origin);
    this.parent.add(mesh);
    this.items.push({
      mesh, age: 0,
      velocity: new THREE.Vector3(55 + Math.random() * 25, 38 + Math.random() * 18, 6 + Math.random() * 8),
      spin: new THREE.Vector3(Math.random() * 30, Math.random() * 30, Math.random() * 30),
    });
  }

  update(dt) {
    for (let i = this.items.length - 1; i >= 0; i--) {
      const item = this.items[i];
      item.age += dt;
      item.velocity.y -= 386 * dt;
      item.mesh.position.addScaledVector(item.velocity, dt);
      item.mesh.rotation.x += item.spin.x * dt;
      item.mesh.rotation.y += item.spin.y * dt;
      item.mesh.rotation.z += item.spin.z * dt;
      if (item.age > .7) {
        this.parent.remove(item.mesh);
        this.items.splice(i, 1);
      }
    }
  }

  clear() {
    for (const item of this.items) this.parent.remove(item.mesh);
    this.items.length = 0;
  }
}

export class ViewModel {
  constructor(scene, camera) {
    this.scene = scene;
    this.camera = camera;
    this.root = new THREE.Group();
    scene.add(this.root);
    this.settings = { ...DEFAULT_VIEW };
    this.rig = null;
    this.key = null;
    this.flash = new MuzzleFlash(this.root);
    this.casings = new Casings(scene);
    this.bobPhase = 0;
    this.bobAmount = 0;
    this.lagYaw = new Spring(90, 14);
    this.lagPitch = new Spring(90, 14);
    this.land = new Spring(160, 16);
    this.lastYaw = null;
    this.lastPitch = null;
    this.official = null;
    this.ready = OfficialLibrary.open().then(library => {
      this.official = library;
      return library;
    });
    this.anchor = new THREE.Vector3();
    this.forward = new THREE.Vector3();
    this.eject = new THREE.Vector3();
  }

  /** Model name for a demo weapon name, from the official catalog (used when the static library is absent). */
  resolve(name, side) {
    const aliases = this.official?.catalog.aliases;
    if (!aliases) return null;
    const key = String(name ?? '').normalize('NFKD').toLowerCase().replace(/[^a-z0-9]/g, '');
    const id = aliases[key];
    if (id === 'team-knife') {
      const team = `weapon_knife_default_${side === 2 ? 't' : 'ct'}`;
      return this.official.has(team) ? team : Object.keys(this.official.catalog.models).find(model => /knife/.test(model)) ?? null;
    }
    return id ?? null;
  }

  get usesOfficial() {
    return this.rig instanceof OfficialRig;
  }

  /** Horizontal viewmodel_fov converted for this camera. Official models are built for it; the fallback ones for 68° vertical. */
  get fov() {
    return this.usesOfficial ? verticalFov(this.settings.fov) : 68;
  }

  /**
   * Show the given weapon. `fallback` is the static model ({ weapon, arms }) from the existing library; it is
   * used immediately, and replaced by the official rig once that loads.
   */
  setWeapon(id, fallback) {
    const key = id ?? null;
    if (key === this.key && (this.rig || !fallback)) return;
    const changed = key !== this.key;
    this.key = key;
    if (!key) {
      this.setRig(null);
      return;
    }
    if (this.official?.has(key)) {
      const armsId = this.official.catalog.arms;
      Promise.all([this.official.load(key), armsId ? this.official.load(armsId) : null]).then(([weapon, arms]) => {
        if (this.key !== key || !weapon) return;
        this.setRig(new OfficialRig(weapon, arms, this.official.catalog.models[key]));
      }).catch(error => console.warn('第一人称官方模型读取失败', error));
      if (!changed && this.rig) return;
    }
    if (fallback && (!this.rig || changed)) this.setRig(new FallbackRig(fallback));
  }

  setRig(rig) {
    if (this.rig) {
      this.root.remove(this.rig.object);
      this.rig.dispose();
    }
    this.rig = rig;
    if (rig) {
      if (rig instanceof OfficialRig) {
        rig.object.rotation.y = Math.PI;
        rig.object.scale.setScalar(INCH);
      }
      this.root.add(rig.object);
      rig.draw();
    }
    this.casings.clear();
  }

  /** Viewmodel events in demo order: shoot, reload, draw, inspect. */
  trigger(kind, detail = {}) {
    const rig = this.rig;
    if (!rig) return;
    if (kind === 'draw') rig.draw();
    else if (kind === 'reload') rig.reload();
    else if (kind === 'inspect') rig.play?.('inspect', { fade: .15 });
    else if (kind === 'shoot') {
      rig.shoot(detail.last);
      const category = rig.category ?? this.official?.catalog.models[this.key]?.category;
      if (category !== 'knife' && category !== 'grenade') {
        this.flash.fire(!!detail.silenced);
        this.pendingEject = !NO_EJECT.test(this.key ?? '');
      }
    }
  }

  reset() {
    this.flash.age = Infinity;
    this.casings.clear();
    this.lagYaw.reset();
    this.lagPitch.reset();
    this.land.reset();
    this.lastYaw = this.lastPitch = null;
  }

  /**
   * Advance one frame. `state`: speed (horizontal units/s), verticalSpeed, landed (bool), yaw/pitch (rad),
   * hidden (scoped snipers hide the model, as in game).
   */
  update(dt, state) {
    this.root.visible = !!this.rig && !state.hidden;
    if (!this.rig) {
      this.casings.update(dt);
      return;
    }
    // Walk bob, after the game's cl_bob* defaults: lateral 0.4, vertical 0.25, cycle 0.98 s at full speed.
    const speed = Math.min(1.3, (state.speed ?? 0) / 250);
    this.bobAmount = damp(this.bobAmount, speed, 8, dt);
    this.bobPhase += dt * (2 * Math.PI / .98) * Math.max(.15, speed);
    const lateral = Math.sin(this.bobPhase) * .4 * this.bobAmount * 1.6;
    const vertical = Math.sin(this.bobPhase * 2) * .25 * this.bobAmount * 1.6;
    // View lag: the model trails quick turns and springs back.
    let yawRate = 0;
    let pitchRate = 0;
    if (this.lastYaw !== null && dt > 0) {
      yawRate = THREE.MathUtils.euclideanModulo(state.yaw - this.lastYaw + Math.PI, 2 * Math.PI) - Math.PI;
      pitchRate = state.pitch - this.lastPitch;
      yawRate = THREE.MathUtils.clamp(yawRate / dt, -12, 12);
      pitchRate = THREE.MathUtils.clamp(pitchRate / dt, -12, 12);
    }
    this.lastYaw = state.yaw;
    this.lastPitch = state.pitch;
    const lagYaw = this.lagYaw.step(yawRate * .006, dt);
    const lagPitch = this.lagPitch.step(pitchRate * .006, dt);
    if (state.landed) this.land.v -= Math.min(60, Math.abs(state.landingSpeed ?? 300) * .12);
    const dip = this.land.step(0, dt);
    const settings = this.settings;
    const usesOfficial = this.usesOfficial;
    const root = this.root;
    // viewmodel_offset_x/y/z: right, forward, up in game units (inches).
    root.position.set(
      (usesOfficial ? settings.x : 0) + lateral,
      (usesOfficial ? settings.z : 0) + vertical - this.bobAmount * .35 + dip * .02,
      -(usesOfficial ? settings.y : 0),
    );
    root.rotation.set(lagPitch, lagYaw, lateral * .01);
    this.rig.update(dt);
    // Muzzle flash anchor in root space.
    const muzzle = this.rig.muzzle;
    if (muzzle && this.flash.age < .1) {
      root.updateMatrixWorld(true);
      this.anchor.copy(muzzle.offset);
      muzzle.node.localToWorld(this.anchor);
      root.worldToLocal(this.anchor);
      this.forward.set(0, 0, -1);
      this.flash.update(dt, this.anchor, this.forward);
      if (this.pendingEject) {
        this.pendingEject = false;
        // Ejection port: a little behind the muzzle on the right side.
        this.eject.copy(this.anchor);
        this.eject.z += usesOfficial ? 9 : 8;
        this.eject.x += .6;
        this.eject.y += .6;
        root.localToWorld(this.eject);
        this.casings.eject(this.eject);
      }
    } else {
      this.flash.update(dt, null, this.forward);
    }
    this.casings.update(dt);
  }

  get isSniper() {
    return SNIPERS.test(this.key ?? '');
  }
}
