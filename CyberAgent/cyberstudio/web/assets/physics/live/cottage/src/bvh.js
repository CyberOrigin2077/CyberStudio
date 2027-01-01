// Triangle BVH with closest-point and ray queries, built once per object in its own frame.
const LEAF = 4;
const RAYS = [[.267, .935, .234], [-.731, .553, .4], [.512, -.374, .773], [-.291, -.71, -.641], [.853, .127, -.506]].map(r => { const l = Math.hypot(...r); return r.map(x => x / l); });

export class Bvh {
  /** positions: xyz triples; index: triangle corners; normals: optional smooth vertex normals. */
  constructor(positions, index, normals = null) {
    const n = index.length / 3, order = new Uint32Array(n), mid = new Float32Array(n * 3);
    const box = new Float32Array(n * 6);
    for (let t = 0; t < n; t++) {
      order[t] = t;
      for (let k = 0; k < 3; k++) {
        const a = positions[index[3 * t] * 3 + k], b = positions[index[3 * t + 1] * 3 + k], c = positions[index[3 * t + 2] * 3 + k];
        box[6 * t + k] = Math.min(a, b, c);
        box[6 * t + 3 + k] = Math.max(a, b, c);
        mid[3 * t + k] = (box[6 * t + k] + box[6 * t + 3 + k]) / 2;
      }
    }
    const bounds = [], left = [], count = [];
    const build = (s, e) => {
      const id = left.length;
      const b = [Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity], m = b.slice();
      for (let i = s; i < e; i++) {
        const t = order[i];
        for (let k = 0; k < 3; k++) {
          b[k] = Math.min(b[k], box[6 * t + k]); b[k + 3] = Math.max(b[k + 3], box[6 * t + 3 + k]);
          m[k] = Math.min(m[k], mid[3 * t + k]); m[k + 3] = Math.max(m[k + 3], mid[3 * t + k]);
        }
      }
      bounds.push(...b); left.push(0); count.push(0);
      if (e - s <= LEAF) { left[id] = s; count[id] = e - s; return id; }
      let ax = 0;
      if (m[4] - m[1] > m[3] - m[0]) ax = 1;
      if (m[5] - m[2] > m[3 + ax] - m[ax]) ax = 2;
      const cut = (m[ax] + m[ax + 3]) / 2;
      let i = s, j = e - 1;
      while (i <= j) { if (mid[3 * order[i] + ax] < cut) i++; else { const t = order[i]; order[i] = order[j]; order[j] = t; j--; } }
      if (i === s || i === e) {
        order.subarray(s, e).sort((p, q) => mid[3 * p + ax] - mid[3 * q + ax]);
        i = (s + e) >> 1;
      }
      build(s, i);
      left[id] = -build(i, e);      // left child is id + 1; store the right child
      return id;
    };
    if (n) build(0, n);
    this.bounds = new Float32Array(bounds);
    this.left = new Int32Array(left);
    this.count = new Uint8Array(count);
    this.size = n;
    // Corners in leaf order keep queries cache-friendly.
    const tri = this.tri = new Float32Array(n * 9);
    this.nrm = normals ? new Float32Array(n * 9) : null;
    this.face = order;
    for (let i = 0; i < n; i++) for (let c = 0; c < 3; c++) for (let k = 0; k < 3; k++) {
      tri[9 * i + 3 * c + k] = positions[index[3 * order[i] + c] * 3 + k];
      if (normals) this.nrm[9 * i + 3 * c + k] = normals[index[3 * order[i] + c] * 3 + k];
    }
    this.#sheets(positions, index);
    this.stack = new Int32Array(96);
    this.dist = new Float32Array(96);
    // Result of the last query.
    this.x = this.y = this.z = this.nx = this.ny = this.nz = this.u = this.v = 0;
    this.hit = -1;
  }

  #box(i, x, y, z) {
    const b = this.bounds, k = 6 * i;
    const dx = x < b[k] ? b[k] - x : x > b[k + 3] ? x - b[k + 3] : 0;
    const dy = y < b[k + 1] ? b[k + 1] - y : y > b[k + 4] ? y - b[k + 4] : 0;
    const dz = z < b[k + 2] ? b[k + 2] - z : z > b[k + 5] ? z - b[k + 5] : 0;
    return dx * dx + dy * dy + dz * dz;
  }

  /**
   * Signed distance to the surface, or `limit` when nothing is closer. Fills x,y,z and the face normal.
   * With `slack`, the answer may be too large by that share, which is much cheaper far from the surface.
   * `side` is an earlier answer for the same point: it need not be found out twice whether that is inside a closed part.
   */
  distance(x, y, z, limit = Infinity, slack = 0, side = 0) {
    this.hit = -1;
    if (!this.size) return limit;
    const { tri, left, count, stack, dist } = this, keep = (1 - slack) * (1 - slack);
    let best = limit * limit, bx = 0, by = 0, bz = 0, bt = -1, top = 0, bu = 0, bv = 0;
    stack[0] = 0; dist[0] = this.#box(0, x, y, z); top = 1;
    while (top) {
      top--;
      if (dist[top] >= best * keep) continue;
      const id = stack[top];
      if (count[id]) {
        for (let i = left[id], e = i + count[id]; i < e; i++) {
          const o = 9 * i;
          const ax = tri[o], ay = tri[o + 1], az = tri[o + 2];
          const abx = tri[o + 3] - ax, aby = tri[o + 4] - ay, abz = tri[o + 5] - az;
          const acx = tri[o + 6] - ax, acy = tri[o + 7] - ay, acz = tri[o + 8] - az;
          const apx = x - ax, apy = y - ay, apz = z - az;
          const d1 = abx * apx + aby * apy + abz * apz, d2 = acx * apx + acy * apy + acz * apz;
          let u, v;
          if (d1 <= 0 && d2 <= 0) { u = 0; v = 0; } else {
            const bpx = apx - abx, bpy = apy - aby, bpz = apz - abz;
            const d3 = abx * bpx + aby * bpy + abz * bpz, d4 = acx * bpx + acy * bpy + acz * bpz;
            if (d3 >= 0 && d4 <= d3) { u = 1; v = 0; } else {
              const vc = d1 * d4 - d3 * d2;
              if (vc <= 0 && d1 >= 0 && d3 <= 0) { u = d1 / (d1 - d3); v = 0; } else {
                const cpx = apx - acx, cpy = apy - acy, cpz = apz - acz;
                const d5 = abx * cpx + aby * cpy + abz * cpz, d6 = acx * cpx + acy * cpy + acz * cpz;
                if (d6 >= 0 && d5 <= d6) { u = 0; v = 1; } else {
                  const vb = d5 * d2 - d1 * d6;
                  if (vb <= 0 && d2 >= 0 && d6 <= 0) { u = 0; v = d2 / (d2 - d6); } else {
                    const va = d3 * d6 - d5 * d4;
                    if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) { v = (d4 - d3) / (d4 - d3 + d5 - d6); u = 1 - v; } else {
                      const s = 1 / (va + vb + vc); u = vb * s; v = vc * s;
                    }
                  }
                }
              }
            }
          }
          const qx = ax + abx * u + acx * v, qy = ay + aby * u + acy * v, qz = az + abz * u + acz * v;
          const dx = x - qx, dy = y - qy, dz = z - qz, dd = dx * dx + dy * dy + dz * dz;
          if (dd < best) { best = dd; bx = qx; by = qy; bz = qz; bt = i; bu = u; bv = v; }
        }
      } else {
        const a = id + 1, b = -left[id], da = this.#box(a, x, y, z), db = this.#box(b, x, y, z);
        if (da < db) { stack[top] = b; dist[top++] = db; stack[top] = a; dist[top++] = da; }
        else { stack[top] = a; dist[top++] = da; stack[top] = b; dist[top++] = db; }
      }
    }
    if (bt < 0) return limit;
    this.x = bx; this.y = by; this.z = bz; this.u = bu; this.v = bv; this.hit = bt;
    this.#faceNormal(bt);
    const d = Math.sqrt(best);
    if ((x - bx) * this.nx + (y - by) * this.ny + (z - bz) * this.nz >= 0) return d;
    return d < .0015 || (side && !this.sheet?.[bt] ? side < 0 : this.#inside(x, y, z, bt)) ? -d : d;
  }

  // Near edges the nearest face can point the wrong way, so deep readings are confirmed:
  // closed parts by counting how many solids five rays leave, open sheets by looking at the
  // middle of the nearest face and checking that its back side shows.
  #inside(x, y, z, i) {
    const keep = [this.x, this.y, this.z, this.u, this.v, this.hit, this.nx, this.ny, this.nz];
    let yes;
    if (this.sheet?.[i]) {
      const t = this.tri, o = 9 * i;
      let dx = (t[o] + t[o + 3] + t[o + 6]) / 3 - x, dy = (t[o + 1] + t[o + 4] + t[o + 7]) / 3 - y, dz = (t[o + 2] + t[o + 5] + t[o + 8]) / 3 - z;
      const l = Math.hypot(dx, dy, dz) || 1;
      dx /= l; dy /= l; dz /= l;
      yes = this.ray(x, y, z, dx, dy, dz, l * 1.01) < Infinity && dx * this.nx + dy * this.ny + dz * this.nz > 0;
    } else {
      let votes = 0, asked = 0;
      for (const r of RAYS) { if (this.#leaving(x, y, z, r[0], r[1], r[2]) > 0) votes++; if (votes > 2 || ++asked - votes > 2) break; }
      yes = votes > 2;
    }
    [this.x, this.y, this.z, this.u, this.v, this.hit, this.nx, this.ny, this.nz] = keep;
    return yes;
  }

  // Solids left minus solids entered along a ray, over closed parts only.
  #leaving(ox, oy, oz, dx, dy, dz) {
    const { tri, left, count, stack, bounds, sheet } = this, ix = 1 / dx, iy = 1 / dy, iz = 1 / dz;
    let sum = 0, top = 1;
    stack[0] = 0;
    while (top) {
      const id = stack[--top], k = 6 * id;
      const x1 = (bounds[k] - ox) * ix, x2 = (bounds[k + 3] - ox) * ix, y1 = (bounds[k + 1] - oy) * iy, y2 = (bounds[k + 4] - oy) * iy;
      const z1 = (bounds[k + 2] - oz) * iz, z2 = (bounds[k + 5] - oz) * iz;
      const far = Math.min(Math.max(x1, x2), Math.max(y1, y2), Math.max(z1, z2));
      if (far < Math.max(0, Math.min(x1, x2), Math.min(y1, y2), Math.min(z1, z2))) continue;
      if (!count[id]) { stack[top++] = id + 1; stack[top++] = -left[id]; continue; }
      for (let i = left[id], e = i + count[id]; i < e; i++) {
        if (sheet?.[i]) continue;
        const o = 9 * i, e1x = tri[o + 3] - tri[o], e1y = tri[o + 4] - tri[o + 1], e1z = tri[o + 5] - tri[o + 2];
        const e2x = tri[o + 6] - tri[o], e2y = tri[o + 7] - tri[o + 1], e2z = tri[o + 8] - tri[o + 2];
        const px = dy * e2z - dz * e2y, py = dz * e2x - dx * e2z, pz = dx * e2y - dy * e2x, det = e1x * px + e1y * py + e1z * pz;
        if (Math.abs(det) < 1e-14) continue;
        const inv = 1 / det, tx = ox - tri[o], ty = oy - tri[o + 1], tz = oz - tri[o + 2];
        const u = (tx * px + ty * py + tz * pz) * inv;
        if (u < 0 || u > 1) continue;
        const qx = ty * e1z - tz * e1y, qy = tz * e1x - tx * e1z, qz = tx * e1y - ty * e1x, v = (dx * qx + dy * qy + dz * qz) * inv;
        if (v < 0 || u + v > 1) continue;
        // det is negative when the ray sees a back side, that is, when it leaves the solid.
        if ((e2x * qx + e2y * qy + e2z * qz) * inv > 0) sum += det < 0 ? 1 : -1;
      }
    }
    return sum;
  }

  // Mark triangles of connected parts that have open edges.
  #sheets(positions, index) {
    const n = this.size, nv = positions.length / 3, weld = new Int32Array(nv), min = [Infinity, Infinity, Infinity];
    let size = 0;
    for (let i = 0; i < nv * 3; i++) min[i % 3] = Math.min(min[i % 3], positions[i]);
    for (let i = 0; i < nv * 3; i++) size = Math.max(size, positions[i] - min[i % 3]);
    // Vertices closer than about 10 micrometres count as one.
    const q = 1 / Math.max(1e-5, size / 131000), seen = new Map(), par = [];
    for (let i = 0; i < nv; i++) {
      const k = (Math.round((positions[3 * i] - min[0]) * q) * 131072 + Math.round((positions[3 * i + 1] - min[1]) * q)) * 131072 + Math.round((positions[3 * i + 2] - min[2]) * q);
      let id = seen.get(k);
      if (id === undefined) { seen.set(k, id = par.length); par.push(id); }
      weld[i] = id;
    }
    const find = x => { while (par[x] !== x) x = par[x] = par[par[x]]; return x; };
    const m = par.length, edges = new Float64Array(n * 3);
    let e = 0;
    for (let i = 0; i < n; i++) {
      const a = weld[index[3 * i]], b = weld[index[3 * i + 1]], c = weld[index[3 * i + 2]];
      if (a === b || b === c || a === c) continue;
      par[find(a)] = find(b); par[find(b)] = find(c);
      edges[e++] = a < b ? a * m + b : b * m + a; edges[e++] = b < c ? b * m + c : c * m + b; edges[e++] = c < a ? c * m + a : a * m + c;
    }
    const sorted = edges.subarray(0, e).sort(), open = new Uint32Array(m), all = new Uint32Array(m);
    for (let i = 0; i < e;) {
      let j = i + 1;
      while (j < e && sorted[j] === sorted[i]) j++;
      const r = find(Math.floor(sorted[i] / m));
      all[r]++; if (j - i === 1) open[r]++;
      i = j;
    }
    this.sheet = new Uint8Array(n);
    for (let i = 0; i < n; i++) { const r = find(weld[index[3 * this.face[i]]]); if (open[r] > all[r] * .002) this.sheet[i] = 1; }
  }

  #faceNormal(i) {
    const t = this.tri, o = 9 * i;
    const ax = t[o + 3] - t[o], ay = t[o + 4] - t[o + 1], az = t[o + 5] - t[o + 2];
    const bx = t[o + 6] - t[o], by = t[o + 7] - t[o + 1], bz = t[o + 8] - t[o + 2];
    const x = ay * bz - az * by, y = az * bx - ax * bz, z = ax * by - ay * bx, l = Math.hypot(x, y, z) || 1;
    this.nx = x / l; this.ny = y / l; this.nz = z / l;
  }

  /** Interpolated vertex normal at the last hit, falling back to the face normal. */
  smooth(out) {
    const n = this.nrm, o = 9 * this.hit, { u, v } = this, w = 1 - u - v;
    if (!n || this.hit < 0) return out.set(this.nx, this.ny, this.nz);
    return out.set(n[o] * w + n[o + 3] * u + n[o + 6] * v, n[o + 1] * w + n[o + 4] * u + n[o + 7] * v, n[o + 2] * w + n[o + 5] * u + n[o + 8] * v).normalize();
  }

  /** Nearest ray hit distance along a unit direction, or Infinity. */
  ray(ox, oy, oz, dx, dy, dz, max = Infinity) {
    this.hit = -1;
    if (!this.size) return Infinity;
    const { tri, left, count, stack, bounds } = this;
    const ix = 1 / dx, iy = 1 / dy, iz = 1 / dz;
    let best = max, bt = -1, bu = 0, bv = 0, top = 1;
    stack[0] = 0;
    while (top) {
      const id = stack[--top], k = 6 * id;
      const x1 = (bounds[k] - ox) * ix, x2 = (bounds[k + 3] - ox) * ix, y1 = (bounds[k + 1] - oy) * iy, y2 = (bounds[k + 4] - oy) * iy;
      const z1 = (bounds[k + 2] - oz) * iz, z2 = (bounds[k + 5] - oz) * iz;
      const near = Math.max(Math.min(x1, x2), Math.min(y1, y2), Math.min(z1, z2));
      const far = Math.min(Math.max(x1, x2), Math.max(y1, y2), Math.max(z1, z2));
      if (far < Math.max(0, near) || near > best) continue;
      if (!count[id]) { stack[top++] = id + 1; stack[top++] = -left[id]; continue; }
      for (let i = left[id], e = i + count[id]; i < e; i++) {
        const o = 9 * i, e1x = tri[o + 3] - tri[o], e1y = tri[o + 4] - tri[o + 1], e1z = tri[o + 5] - tri[o + 2];
        const e2x = tri[o + 6] - tri[o], e2y = tri[o + 7] - tri[o + 1], e2z = tri[o + 8] - tri[o + 2];
        const px = dy * e2z - dz * e2y, py = dz * e2x - dx * e2z, pz = dx * e2y - dy * e2x, det = e1x * px + e1y * py + e1z * pz;
        if (Math.abs(det) < 1e-14) continue;
        const inv = 1 / det, tx = ox - tri[o], ty = oy - tri[o + 1], tz = oz - tri[o + 2];
        const u = (tx * px + ty * py + tz * pz) * inv;
        if (u < 0 || u > 1) continue;
        const qx = ty * e1z - tz * e1y, qy = tz * e1x - tx * e1z, qz = tx * e1y - ty * e1x, v = (dx * qx + dy * qy + dz * qz) * inv;
        if (v < 0 || u + v > 1) continue;
        const t = (e2x * qx + e2y * qy + e2z * qz) * inv;
        if (t > 1e-6 && t < best) { best = t; bt = i; bu = u; bv = v; }
      }
    }
    if (bt < 0) return Infinity;
    this.hit = bt; this.u = bu; this.v = bv;
    this.x = ox + dx * best; this.y = oy + dy * best; this.z = oz + dz * best;
    this.#faceNormal(bt);
    return best;
  }
}

/** Corners and normals of the meshes under `root`, in root space. */
function gather(root, keep, normals) {
  root.updateWorldMatrix(true, true);
  const inv = root.matrixWorld.clone().invert(), list = [];
  let nv = 0, ni = 0;
  // A coarse copy for shadows may follow the real triangles in the index: leave it out. The hairs and needles
  // of a pile share one mould, a metre long and in no particular place, which is no part of the object either.
  root.traverse(o => { if (o.isMesh && !o.geometry.isInstancedBufferGeometry && keep(o)) { const g = o.geometry, k = g.userData.coarse?.start ?? (g.index ? g.index.count : g.attributes.position.count); list.push([o, g, k]); nv += g.attributes.position.count; ni += k; } });
  const pos = new Float32Array(nv * 3), nor = normals ? new Float32Array(nv * 3) : null, idx = new Uint32Array(ni);
  let base = 0, at = 0;
  for (const [o, g, k] of list) {
    const m = inv.clone().multiply(o.matrixWorld), n3 = m.clone().invert().transpose().elements, e = m.elements, p = g.attributes.position, n = g.attributes.normal;
    for (let i = 0, w = 3 * base; i < p.count; i++, w += 3) {
      const x = p.getX(i), y = p.getY(i), z = p.getZ(i);
      pos[w] = e[0] * x + e[4] * y + e[8] * z + e[12]; pos[w + 1] = e[1] * x + e[5] * y + e[9] * z + e[13]; pos[w + 2] = e[2] * x + e[6] * y + e[10] * z + e[14];
      if (!nor) continue;
      const a = n.getX(i), b = n.getY(i), c = n.getZ(i);
      nor[w] = n3[0] * a + n3[4] * b + n3[8] * c; nor[w + 1] = n3[1] * a + n3[5] * b + n3[9] * c; nor[w + 2] = n3[2] * a + n3[6] * b + n3[10] * c;
    }
    for (let i = 0; i < k; i++) idx[at++] = base + (g.index ? g.index.array[i] : i);
    base += p.count;
  }
  return { pos, nor, idx };
}
/** Merge the collidable meshes under `root` into one BVH in root space. */
export function bvhOf(root, keep = () => true) {
  const { pos, nor, idx } = gather(root, keep, true);
  return new Bvh(pos, idx, nor);
}
/** Every vertex under `root`, for the rigid body's outline. */
export const pointsOf = (root, keep = () => true) => gather(root, keep, false).pos;
