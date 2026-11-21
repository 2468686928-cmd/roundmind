import { Ray, Triangle, Vector3 } from './vendor/three.module.min.js';

const cellSize = 64;
const cell = value => Math.floor(value / cellSize);
const key = (x, y, z) => (x + 1024) * 4194304 + (y + 1024) * 2048 + z + 1024;
const radius = 16;
const centers = [16, 34, 52];

export class CollisionWorld {
  constructor(vertices, indices) {
    this.vertices = vertices;
    this.indices = indices;
    this.cells = new Map();
    this.wideTriangles = [];
    this.triangle = new Triangle();
    this.point = new Vector3();
    this.closest = new Vector3();
    this.normal = new Vector3();
    for (let i = 0; i < indices.length; i += 3) {
      const a = indices[i] * 3, b = indices[i + 1] * 3, c = indices[i + 2] * 3;
      const minX = cell(Math.min(vertices[a], vertices[b], vertices[c]));
      const maxX = cell(Math.max(vertices[a], vertices[b], vertices[c]));
      const minY = cell(Math.min(vertices[a + 1], vertices[b + 1], vertices[c + 1]));
      const maxY = cell(Math.max(vertices[a + 1], vertices[b + 1], vertices[c + 1]));
      const minZ = cell(Math.min(vertices[a + 2], vertices[b + 2], vertices[c + 2]));
      const maxZ = cell(Math.max(vertices[a + 2], vertices[b + 2], vertices[c + 2]));
      if ((maxX - minX + 1) * (maxY - minY + 1) * (maxZ - minZ + 1) > 216) {
        this.wideTriangles.push(i);
        continue;
      }
      for (let x = minX; x <= maxX; x++) {
        for (let y = minY; y <= maxY; y++) {
          for (let z = minZ; z <= maxZ; z++) {
            const id = key(x, y, z);
            if (!this.cells.has(id)) this.cells.set(id, []);
            this.cells.get(id).push(i);
          }
        }
      }
    }
  }

  candidates(position, lower, upper) {
    const result = new Set(this.wideTriangles);
    for (let x = cell(position.x - radius); x <= cell(position.x + radius); x++) {
      for (let y = cell(position.y - radius); y <= cell(position.y + radius); y++) {
        for (let z = cell(position.z + lower - radius); z <= cell(position.z + upper + radius); z++) {
          for (const index of this.cells.get(key(x, y, z)) ?? []) result.add(index);
        }
      }
    }
    return result;
  }

  resolve(position, offsets = centers) {
    let grounded = false;
    let blocked = false;
    for (let pass = 0; pass < 3; pass++) {
      let pushed = false;
      for (const index of this.candidates(position, offsets[0], offsets.at(-1))) {
        const { a, b, c } = this.triangle;
        a.fromArray(this.vertices, this.indices[index] * 3);
        b.fromArray(this.vertices, this.indices[index + 1] * 3);
        c.fromArray(this.vertices, this.indices[index + 2] * 3);
        if (position.x + radius < Math.min(a.x,b.x,c.x) || position.x - radius > Math.max(a.x,b.x,c.x) ||
            position.y + radius < Math.min(a.y,b.y,c.y) || position.y - radius > Math.max(a.y,b.y,c.y) ||
            position.z + offsets.at(-1) + radius < Math.min(a.z,b.z,c.z) ||
            position.z + offsets[0] - radius > Math.max(a.z,b.z,c.z)) continue;
        for (const offset of offsets) {
          this.point.copy(position);
          this.point.z += offset;
          this.triangle.closestPointToPoint(this.point, this.closest);
          this.normal.subVectors(this.point, this.closest);
          const distanceSquared = this.normal.lengthSq();
          if (!Number.isFinite(distanceSquared) || distanceSquared >= radius * radius) continue;
          const distance = Math.sqrt(distanceSquared);
          if (distance > 1e-7) this.normal.multiplyScalar(1 / distance);
          else this.triangle.getNormal(this.normal);
          if (!this.normal.lengthSq()) continue;
          position.addScaledVector(this.normal, radius - distance + 0.001);
          grounded ||= this.normal.z > 0.55;
          blocked ||= Math.abs(this.normal.z) <= 0.55;
          pushed = true;
        }
      }
      if (!pushed) break;
    }
    return { grounded, blocked };
  }

  floorAt(position, depth) {
    const ray = new Ray(position, new Vector3(0, 0, -1));
    let floor;
    for (const index of this.candidates(position, -depth, 0)) {
      const { a, b, c } = this.triangle;
      a.fromArray(this.vertices, this.indices[index] * 3);
      b.fromArray(this.vertices, this.indices[index + 1] * 3);
      c.fromArray(this.vertices, this.indices[index + 2] * 3);
      if (position.x < Math.min(a.x, b.x, c.x) || position.x > Math.max(a.x, b.x, c.x) ||
          position.y < Math.min(a.y, b.y, c.y) || position.y > Math.max(a.y, b.y, c.y)) continue;
      if (Math.abs(this.triangle.getNormal(this.normal).z) < 0.55) continue;
      const contact = ray.intersectTriangle(a, b, c, false, this.closest);
      if (contact && contact.z >= position.z - depth && (floor === undefined || contact.z > floor)) {
        floor = contact.z;
      }
    }
    return floor;
  }

  /**
   * Nearest surface hit along a ray, walking the 64-unit grid cell by cell (3D DDA).
   * Returns the hit distance, or Infinity when nothing is hit within maxDistance.
   */
  raycast(origin, direction, maxDistance = 8192) {
    const ray = this.ray ??= new Ray();
    ray.origin.copy(origin);
    ray.direction.copy(direction).normalize();
    const { x: dx, y: dy, z: dz } = ray.direction;
    let cx = cell(origin.x), cy = cell(origin.y), cz = cell(origin.z);
    const stepX = Math.sign(dx), stepY = Math.sign(dy), stepZ = Math.sign(dz);
    const boundary = (start, delta, index, step) => delta === 0 ? Infinity :
      (((step > 0 ? index + 1 : index) * cellSize) - start) / delta;
    let tx = boundary(origin.x, dx, cx, stepX);
    let ty = boundary(origin.y, dy, cy, stepY);
    let tz = boundary(origin.z, dz, cz, stepZ);
    const deltaX = dx ? cellSize / Math.abs(dx) : Infinity;
    const deltaY = dy ? cellSize / Math.abs(dy) : Infinity;
    const deltaZ = dz ? cellSize / Math.abs(dz) : Infinity;
    const tested = this.tested ??= new Set();
    tested.clear();
    let best = Infinity;
    const hit = this.hitPoint ??= new Vector3();
    const test = index => {
      if (tested.has(index)) return;
      tested.add(index);
      const { a, b, c } = this.triangle;
      a.fromArray(this.vertices, this.indices[index] * 3);
      b.fromArray(this.vertices, this.indices[index + 1] * 3);
      c.fromArray(this.vertices, this.indices[index + 2] * 3);
      if (ray.intersectTriangle(a, b, c, false, hit)) {
        const distance = hit.distanceTo(origin);
        if (distance < best) best = distance;
      }
    };
    for (const index of this.wideTriangles) test(index);
    let travelled = 0;
    while (travelled <= Math.min(best, maxDistance)) {
      for (const index of this.cells.get(key(cx, cy, cz)) ?? []) test(index);
      // A hit inside the current cell cannot be beaten by a later cell.
      if (best <= travelled) break;
      if (tx <= ty && tx <= tz) { travelled = tx; tx += deltaX; cx += stepX; }
      else if (ty <= tz) { travelled = ty; ty += deltaY; cy += stepY; }
      else { travelled = tz; tz += deltaZ; cz += stepZ; }
      if (best <= travelled) break;
    }
    return best <= maxDistance ? best : Infinity;
  }

  /** True when the straight segment between two points crosses a surface. */
  blocked(from, to) {
    const direction = this.segment ??= new Vector3();
    direction.subVectors(to, from);
    const length = direction.length();
    return length > 0 && this.raycast(from, direction, length) < length;
  }

  move(position, displacement, walk) {
    const steps = Math.max(1, Math.ceil(displacement.length() / 6));
    const step = displacement.clone().divideScalar(steps);
    const offsets = walk ? centers : [0];
    let grounded = false;
    for (let i = 0; i < steps; i++) {
      const origin = position.clone();
      position.add(step);
      let hit = this.resolve(position, offsets);
      if (walk && hit.blocked && step.z <= 0 && (step.x || step.y)) {
        const raised = origin.clone();
        raised.z += 18;
        const ceiling = this.resolve(raised);
        if (!ceiling.blocked && raised.z >= origin.z + 17) {
          raised.x += step.x;
          raised.y += step.y;
          if (!this.resolve(raised).blocked) {
            for (let drop = 0; drop < 5; drop++) {
              raised.z -= 4;
              const landing = this.resolve(raised);
              if (landing.blocked) break;
              if (landing.grounded) {
                position.copy(raised);
                hit = landing;
                break;
              }
            }
          }
        }
      }
      grounded ||= hit.grounded;
    }
    return grounded;
  }
}

export function decodeMesh(buffer) {
  const header = new DataView(buffer);
  if (buffer.byteLength < 16 || header.getUint32(0) !== 0x41574d48 || header.getUint32(4, true) !== 1) {
    throw new Error('无法识别 Inferno 碰撞网格。');
  }
  const vertexCount = header.getUint32(8, true);
  const triangleCount = header.getUint32(12, true);
  if (!vertexCount || !triangleCount || 16 + 12 * (vertexCount + triangleCount) !== buffer.byteLength) {
    throw new Error('Inferno 碰撞网格长度有误。');
  }
  const vertices = new Float32Array(buffer, 16, vertexCount * 3);
  const indices = new Uint32Array(buffer, 16 + vertexCount * 12, triangleCount * 3);
  if (!vertices.every(Number.isFinite) || !indices.every(index => index < vertexCount)) {
    throw new Error('Inferno 碰撞网格坐标有误。');
  }
  return { vertices, indices };
}
