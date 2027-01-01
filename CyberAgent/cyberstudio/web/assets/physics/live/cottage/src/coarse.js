// Lighter indices over the same vertices, used where the full mesh cannot be seen: a coarse one
// for shadow passes and for the hand far away, and a finer one for the hand in moving pictures,
// where a triangle of the full mesh covers less than a pixel.
import * as T from '../vendor/three/three.module.js';

/** For cloth on bones: which bone moves a vertex most, and how much. Only alike vertices may merge. */
function mover(g) {
  const { skinIndex: S, skinWeight: W } = g.attributes;
  if (!W) return () => 0;
  return i => {
    let k = 0;
    for (let c = 1; c < 4; c++) if (W.getComponent(i, c) > W.getComponent(i, k)) k = c;
    return 5 * S.getComponent(i, k) + Math.floor(4 * W.getComponent(i, k));
  };
}

/**
 * Merge vertices that share a cell of `size` metres and face the same way; returns the surviving
 * triangles. The two sides of a groove or a fold stay apart, or they would bridge it with shadow.
 */
function cluster(g, size) {
  const p = g.attributes.position, N = g.attributes.normal, ix = g.index, n = ix ? ix.count : p.count, by = mover(g), seen = new Map(), to = new Uint32Array(p.count), out = [];
  g.boundingBox ?? g.computeBoundingBox();
  const { min } = g.boundingBox;
  for (let i = 0; i < p.count; i++) {
    const side = N ? (N.getX(i) > 0 ? 1 : 0) + (N.getY(i) > 0 ? 2 : 0) + (N.getZ(i) > 0 ? 4 : 0) : 0;
    const k = 8 * (Math.floor((p.getX(i) - min.x) / size) + 2048 * (Math.floor((p.getY(i) - min.y) / size) + 2048 * (Math.floor((p.getZ(i) - min.z) / size) + 2048 * by(i)))) + side;
    const at = seen.get(k);
    if (at === undefined) { seen.set(k, i); to[i] = i; } else to[i] = at;
  }
  const id = ix ? i => ix.array[i] : i => i;
  for (let i = 0; i < n; i += 3) {
    const a = to[id(i)], b = to[id(i + 1)], c = to[id(i + 2)];
    if (a !== b && b !== c && a !== c) out.push(a, b, c);
  }
  return out;
}

/** Numbers equal rows of three integers alike: 0, 1, 2 ... in order of appearance. */
function rank(rows, n) {
  const mask = (1 << Math.ceil(Math.log2(n * 2 + 2))) - 1, slot = new Int32Array(mask + 1), first = new Uint32Array(n), id = new Uint32Array(n);
  let many = 0;
  for (let i = 0; i < n; i++) {
    const a = rows[3 * i], b = rows[3 * i + 1], c = rows[3 * i + 2];
    let h = Math.imul(a, 0x9e3779b1) ^ Math.imul(b, 0x85ebca77) ^ Math.imul(c, 0xc2b2ae3d);
    h = (h ^ (h >>> 15)) & mask;
    for (;; h = (h + 1) & mask) {
      const k = slot[h] - 1;
      if (k < 0) { slot[h] = many + 1; first[many] = i; id[i] = many++; break; }
      const j = 3 * first[k];
      if (rows[j] === a && rows[j + 1] === b && rows[j + 2] === c) { id[i] = k; break; }
    }
  }
  return { id, many };
}

/**
 * The same idea for a mesh that is looked at. Vertices merge only along the surface, never across
 * a seam of the texture; where two patches meet, both keep the same point, so no crack opens.
 */
function thin(g, size) {
  const P = g.attributes.position, N = g.attributes.normal, ix = g.index.array, n = g.index.count, many = P.count;
  const by = mover(g), p = new Float32Array(3 * many), q = new Float32Array(3 * many), patch = new Uint32Array(many), rows = new Int32Array(3 * many);
  for (let i = 0; i < many; i++) {
    p[3 * i] = P.getX(i); p[3 * i + 1] = P.getY(i); p[3 * i + 2] = P.getZ(i);
    q[3 * i] = N.getX(i); q[3 * i + 1] = N.getY(i); q[3 * i + 2] = N.getZ(i);
    patch[i] = i;
  }
  const root = i => { while (patch[i] !== i) i = patch[i] = patch[patch[i]]; return i; };
  for (let i = 0; i < n; i += 3) { const a = root(ix[i]); patch[root(ix[i + 1])] = a; patch[root(ix[i + 2])] = a; }
  for (let i = 0; i < many; i++) patch[i] = root(i);
  // Points that two patches share.
  const spots = rank(new Int32Array(p.buffer), many), owner = new Int32Array(spots.many).fill(-1), shared = new Uint8Array(spots.many);
  for (let i = 0; i < many; i++) { const s = spots.id[i]; if (owner[s] < 0) owner[s] = patch[i]; else if (owner[s] !== patch[i]) shared[s] = 1; }
  // The point each cell keeps: a shared one if it has any, and the most central of those.
  for (let i = 0; i < 3 * many; i++) rows[i] = Math.floor(p[i] / size);
  const cells = rank(rows, many), mid = new Float32Array(4 * cells.many), has = new Uint8Array(cells.many), keep = new Int32Array(cells.many).fill(-1), near = new Float32Array(cells.many).fill(Infinity);
  for (let i = 0; i < many; i++) if (shared[spots.id[i]]) has[cells.id[i]] = 1;
  const counts = i => !has[cells.id[i]] || shared[spots.id[i]];
  for (let i = 0; i < many; i++) if (counts(i)) { const c = 4 * cells.id[i]; mid[c] += p[3 * i]; mid[c + 1] += p[3 * i + 1]; mid[c + 2] += p[3 * i + 2]; mid[c + 3]++; }
  for (let i = 0; i < many; i++) if (counts(i)) {
    const c = cells.id[i], k = 1 / mid[4 * c + 3], d = (p[3 * i] - mid[4 * c] * k) ** 2 + (p[3 * i + 1] - mid[4 * c + 1] * k) ** 2 + (p[3 * i + 2] - mid[4 * c + 2] * k) ** 2;
    if (d < near[c]) { near[c] = d; keep[c] = i; }
  }
  // Within a cell every patch and every direction keeps its own vertex, as close to that point as it has
  // one. With 27 directions a bevel stays apart from the flat faces it joins, which keep their shading.
  const way = x => x > .38 ? 2 : x < -.38 ? 1 : 0;
  for (let i = 0; i < many; i++) { rows[3 * i] = cells.id[i]; rows[3 * i + 1] = patch[i]; rows[3 * i + 2] = way(q[3 * i]) + 3 * way(q[3 * i + 1]) + 9 * way(q[3 * i + 2]) + 27 * by(i); }
  const groups = rank(rows, many), to = new Uint32Array(groups.many), best = new Float32Array(groups.many).fill(Infinity), out = [];
  for (let i = 0; i < many; i++) {
    const k = 3 * keep[cells.id[i]], c = groups.id[i], d = (p[3 * i] - p[k]) ** 2 + (p[3 * i + 1] - p[k + 1]) ** 2 + (p[3 * i + 2] - p[k + 2]) ** 2;
    if (d < best[c]) { best[c] = d; to[c] = i; }
  }
  for (let i = 0; i < n; i += 3) {
    const a = to[groups.id[ix[i]]], b = to[groups.id[ix[i + 1]]], c = to[groups.id[ix[i + 2]]];
    if (a === b || b === c || a === c) continue;
    // Merging can turn a small triangle over; turn it back, or it would be a hole.
    const A = 3 * a, B = 3 * b, C = 3 * c, ux = p[B] - p[A], uy = p[B + 1] - p[A + 1], uz = p[B + 2] - p[A + 2], vx = p[C] - p[A], vy = p[C + 1] - p[A + 1], vz = p[C + 2] - p[A + 2];
    const face = (uy * vz - uz * vy) * (q[A] + q[B] + q[C]) + (uz * vx - ux * vz) * (q[A + 1] + q[B + 1] + q[C + 1]) + (ux * vy - uy * vx) * (q[A + 2] + q[B + 2] + q[C + 2]);
    if (face < 0) out.push(a, c, b); else out.push(a, b, c);
  }
  return out;
}

/**
 * Append the coarse index, `size` metres of the scene, and with `live` also the finer one.
 * `draw(mesh, part)` chooses what the camera sees: 'all', 'live' or 'far'.
 */
export function coarsen(mesh, size, live = 0) {
  const g = mesh.geometry;
  if (g.isInstancedBufferGeometry || g.userData.coarse) return;
  const n = g.index ? g.index.count : g.attributes.position.count;
  if (n < 9000) return;
  mesh.updateWorldMatrix(true, false);
  const unit = 1 / mesh.matrixWorld.getMaxScaleOnAxis(), few = cluster(g, size * unit);
  if (few.length > n * .7) return;
  const some = live && g.index ? thin(g, live * unit) : [], less = some.length && some.length < n * .8;
  const all = new Uint32Array(n + few.length + (less ? some.length : 0));
  if (g.index) all.set(g.index.array); else for (let i = 0; i < n; i++) all[i] = i;
  all.set(few, n);
  if (less) all.set(some, n + few.length);
  g.setIndex(new T.BufferAttribute(all, 1));
  g.setDrawRange(0, n);
  g.userData.coarse = { start: n, count: few.length };
  mesh.parts = { all: [0, n], far: [n, few.length], live: less ? [n + few.length, some.length] : [0, n] };
  mesh.part = 'all';
  mesh.onBeforeShadow = () => g.setDrawRange(...mesh.parts.far);
  mesh.onAfterShadow = () => g.setDrawRange(...mesh.parts[mesh.part]);
}
export function draw(mesh, part) {
  if (!mesh.parts || mesh.part === part) return;
  mesh.part = part;
  mesh.geometry.setDrawRange(...mesh.parts[part]);
}
