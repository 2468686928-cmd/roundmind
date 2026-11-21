import * as THREE from 'three';

// Procedural sprites shared by the first-person view and the world effects. They are drawn once on a
// canvas, so the viewer needs no extra image files and the offline HTML stays self-contained.

const cache = new Map();

function canvasTexture(key, size, draw, srgb = true) {
  if (cache.has(key)) return cache.get(key);
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const context = canvas.getContext('2d');
  draw(context, size);
  const texture = new THREE.CanvasTexture(canvas);
  if (srgb) texture.colorSpace = THREE.SRGBColorSpace;
  texture.generateMipmaps = true;
  texture.minFilter = THREE.LinearMipmapLinearFilter;
  cache.set(key, texture);
  return texture;
}

function random(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

/** Soft radial glow, white core. */
export function glowTexture() {
  return canvasTexture('glow', 128, (context, size) => {
    const gradient = context.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    gradient.addColorStop(0, 'rgba(255,255,255,1)');
    gradient.addColorStop(.18, 'rgba(255,250,235,.85)');
    gradient.addColorStop(.45, 'rgba(255,220,170,.28)');
    gradient.addColorStop(1, 'rgba(255,200,150,0)');
    context.fillStyle = gradient;
    context.fillRect(0, 0, size, size);
  });
}

/**
 * Side view of a rifle muzzle flash: a hot core and a few uneven tongues of flame. Each variant uses a
 * different seed, so consecutive shots do not look identical, as in the game.
 */
export function muzzleTexture(variant = 0) {
  return canvasTexture(`muzzle-${variant}`, 256, (context, size) => {
    const next = random(91 + variant * 17);
    context.globalCompositeOperation = 'lighter';
    const middle = size / 2;
    for (let i = 0; i < 9; i++) {
      const angle = (next() - .5) * .9;
      const length = size * (.22 + next() * .28);
      const width = size * (.035 + next() * .05);
      context.save();
      context.translate(middle * .55, middle);
      context.rotate(angle);
      const gradient = context.createLinearGradient(0, 0, length, 0);
      gradient.addColorStop(0, 'rgba(255,245,210,.95)');
      gradient.addColorStop(.35, 'rgba(255,190,90,.75)');
      gradient.addColorStop(1, 'rgba(255,110,30,0)');
      context.fillStyle = gradient;
      context.beginPath();
      context.moveTo(0, -width);
      context.quadraticCurveTo(length * .55, -width * 1.4, length, 0);
      context.quadraticCurveTo(length * .55, width * 1.4, 0, width);
      context.fill();
      context.restore();
    }
    const core = context.createRadialGradient(middle * .55, middle, 0, middle * .55, middle, size * .18);
    core.addColorStop(0, 'rgba(255,255,240,1)');
    core.addColorStop(.5, 'rgba(255,215,140,.7)');
    core.addColorStop(1, 'rgba(255,160,60,0)');
    context.fillStyle = core;
    context.fillRect(0, 0, size, size);
  });
}

/** Front view of the flash: a star with 4–6 irregular spikes. */
export function muzzleStarTexture(variant = 0) {
  return canvasTexture(`star-${variant}`, 256, (context, size) => {
    const next = random(7 + variant * 31);
    const middle = size / 2;
    context.globalCompositeOperation = 'lighter';
    const spikes = 4 + Math.floor(next() * 3);
    const offset = next() * Math.PI;
    for (let i = 0; i < spikes; i++) {
      const angle = offset + i / spikes * Math.PI * 2 + (next() - .5) * .5;
      const length = size * (.24 + next() * .22);
      context.save();
      context.translate(middle, middle);
      context.rotate(angle);
      const gradient = context.createLinearGradient(0, 0, length, 0);
      gradient.addColorStop(0, 'rgba(255,240,200,.95)');
      gradient.addColorStop(.5, 'rgba(255,170,70,.55)');
      gradient.addColorStop(1, 'rgba(255,120,40,0)');
      context.fillStyle = gradient;
      context.beginPath();
      context.moveTo(0, -size * .045);
      context.lineTo(length, 0);
      context.lineTo(0, size * .045);
      context.fill();
      context.restore();
    }
    const core = context.createRadialGradient(middle, middle, 0, middle, middle, size * .2);
    core.addColorStop(0, 'rgba(255,255,245,1)');
    core.addColorStop(1, 'rgba(255,190,90,0)');
    context.fillStyle = core;
    context.fillRect(0, 0, size, size);
  });
}

/** Bright streak for bullet tracers; the head is at u = 1. */
export function tracerTexture() {
  return canvasTexture('tracer', 128, (context, size) => {
    const gradient = context.createLinearGradient(0, 0, size, 0);
    gradient.addColorStop(0, 'rgba(255,190,90,0)');
    gradient.addColorStop(.7, 'rgba(255,215,140,.55)');
    gradient.addColorStop(1, 'rgba(255,250,225,1)');
    context.fillStyle = gradient;
    const vertical = context.createLinearGradient(0, 0, 0, size);
    context.fillRect(0, 0, size, size);
    context.globalCompositeOperation = 'destination-in';
    vertical.addColorStop(0, 'rgba(0,0,0,0)');
    vertical.addColorStop(.5, 'rgba(0,0,0,1)');
    vertical.addColorStop(1, 'rgba(0,0,0,0)');
    context.fillStyle = vertical;
    context.fillRect(0, 0, size, size);
  });
}

/** Soft, lumpy puff used for dust, explosion smoke and fire smoke. Alpha only matters. */
export function puffTexture(variant = 0) {
  return canvasTexture(`puff-${variant}`, 128, (context, size) => {
    const next = random(301 + variant * 13);
    for (let i = 0; i < 22; i++) {
      const radius = size * (.12 + next() * .2);
      const distance = next() * size * .22;
      const angle = next() * Math.PI * 2;
      const x = size / 2 + Math.cos(angle) * distance;
      const y = size / 2 + Math.sin(angle) * distance;
      const gradient = context.createRadialGradient(x, y, 0, x, y, radius);
      gradient.addColorStop(0, 'rgba(255,255,255,.22)');
      gradient.addColorStop(1, 'rgba(255,255,255,0)');
      context.fillStyle = gradient;
      context.fillRect(0, 0, size, size);
    }
  });
}

/**
 * Flame flipbook: 4×4 frames of a licking flame, read with an animated UV offset. Hot yellow core, orange
 * body, dark red tips, transparent background, drawn for additive blending.
 */
export function flameTexture() {
  const texture = canvasTexture('flame', 512, (context, size) => {
    const cell = size / 4;
    for (let frame = 0; frame < 16; frame++) {
      const next = random(1000 + frame * 7);
      const left = (frame % 4) * cell;
      const top = Math.floor(frame / 4) * cell;
      context.save();
      context.beginPath();
      context.rect(left, top, cell, cell);
      context.clip();
      context.globalCompositeOperation = 'lighter';
      const phase = frame / 16 * Math.PI * 2;
      for (let tongue = 0; tongue < 7; tongue++) {
        const x = left + cell * (.5 + (next() - .5) * .34 + Math.sin(phase + tongue) * .05);
        const height = cell * (.45 + next() * .42);
        const width = cell * (.1 + next() * .12);
        const base = top + cell * .95;
        const sway = Math.sin(phase * 2 + tongue * 1.7) * width * .9;
        const gradient = context.createLinearGradient(0, base, 0, base - height);
        gradient.addColorStop(0, 'rgba(255,240,170,.85)');
        gradient.addColorStop(.25, 'rgba(255,170,50,.7)');
        gradient.addColorStop(.7, 'rgba(230,80,20,.35)');
        gradient.addColorStop(1, 'rgba(120,20,5,0)');
        context.fillStyle = gradient;
        context.beginPath();
        context.moveTo(x - width, base);
        context.bezierCurveTo(x - width * 1.1, base - height * .45, x + sway - width * .4, base - height * .7,
          x + sway, base - height);
        context.bezierCurveTo(x + sway + width * .4, base - height * .7, x + width * 1.1, base - height * .45,
          x + width, base);
        context.closePath();
        context.fill();
      }
      context.restore();
    }
  });
  // Mipmaps would mix neighbouring frames of the flipbook.
  texture.generateMipmaps = false;
  texture.minFilter = THREE.LinearFilter;
  return texture;
}

/** Scorched ground left under fire and explosions. */
export function scorchTexture() {
  return canvasTexture('scorch', 256, (context, size) => {
    const next = random(77);
    for (let i = 0; i < 40; i++) {
      const x = size / 2 + (next() - .5) * size * .5;
      const y = size / 2 + (next() - .5) * size * .5;
      const radius = size * (.08 + next() * .16);
      const gradient = context.createRadialGradient(x, y, 0, x, y, radius);
      gradient.addColorStop(0, 'rgba(20,14,10,.32)');
      gradient.addColorStop(1, 'rgba(20,14,10,0)');
      context.fillStyle = gradient;
      context.fillRect(0, 0, size, size);
    }
  });
}

/** Ring used for the HE shock wave. */
export function ringTexture() {
  return canvasTexture('ring', 256, (context, size) => {
    const gradient = context.createRadialGradient(size / 2, size / 2, size * .3, size / 2, size / 2, size / 2);
    gradient.addColorStop(0, 'rgba(255,255,255,0)');
    gradient.addColorStop(.75, 'rgba(255,240,220,.55)');
    gradient.addColorStop(1, 'rgba(255,240,220,0)');
    context.fillStyle = gradient;
    context.fillRect(0, 0, size, size);
  });
}

/** Additive sprite material; each user gets its own instance so opacity can differ. */
export function additive(map, color = 0xffffff) {
  return new THREE.MeshBasicMaterial({
    map, color, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false,
    fog: false, side: THREE.DoubleSide,
  });
}
