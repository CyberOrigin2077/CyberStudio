// Wrapped gifts: a carton in paper or white fleece, two flat ribbons round it and a tied bow on top,
// made by tools/export/kit_gift.py. An object file only says what is its own:
//
//   export default gift({ key, name, tips, view, lifted, grips, ... })
//
// The bow is cloth. Every loop and tail is a strip of points that keeps its own shape, gives way
// to the fingers and springs back; under load the knot rises and draws the ribbons off the lid.
import * as T from '../../vendor/three/three.module.js';
import { bvhOf } from '../bvh.js';
import { DENT, Pile, softDepth, softHook } from '../fur.js';
import { pinchAt, pose } from '../grips.js';
import { hook } from '../studio.js';
import { NOISE } from './noise.js';

const { clamp, degToRad, radToDeg, smoothstep } = T.MathUtils;
const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);
const STEP = 1 / 120;
const PRESS = { paper: -.0009, fleece: -.0026, bow: -.014 };     // how far a pressing hand goes in: a little on the box, a lot on the loops

// How much of the knot's way a flat ribbon goes with it: `u` runs from the edge of the lid, where it starts gently, to the knot.
const drawnUp = u => (u < .12 ? u * u / .24 : u - .06) / .94;

/** The wrapped carton, from the measurements that come with the model. It stops fingers that push the loops down. */
class Box {
  constructor({ half: [x, z], lid, band, knot, size, nap = 0, round: r = .0034 }) {
    // How much higher a loose ribbon lies beside the flat ones than on them. Once it moves, it rides on
    // the tips of the longest fibres: they are cut short only where it lay at first, see fleece.
    this.nap = nap && nap + .0016;
    Object.assign(this, { lid, size, r });
    this.knot = v3(...knot); this.wide = band + .001;
    this.strap = null;                           // the flat ribbon while fingers hold it up
    this.lift = v3();                            // how far the knot has drawn the others up
    const turn = .0025 + .74 * (r - .0034);
    this.edge = [x - turn, z - turn];            // where the flat ribbons turn down
    this.lo = [r - .0008 - x, r + .0001, r - .0004 - z]; this.hi = [x - r + .0008, lid - r, z - r + .0004];
  }
  /** Lowest place for the middle of a loose ribbon: just over the box, or over the flat ribbons on it. */
  floor(x, z) {
    const { knot, lid, lift, wide, nap } = this, dx = x - knot.x, dz = z - knot.z, ax = Math.abs(dx), az = Math.abs(dz), beside = Math.min(ax, az) - wide;
    let low = lid + (beside < 0 ? .0011 : .0006 + nap * smoothstep(beside, 0, .009));
    if (lift.y > 0) {                            // those fall away beside them: a step would make the ribbon tremble
      const k = ax > az ? 0 : 1, w = drawnUp(clamp((this.edge[k] - Math.max(ax, az)) / (this.edge[k] - .007), 0, 1));
      if (w > 0) low = Math.max(low, lid + .0011 + 1.03 * lift.y * w - .5 * Math.max(0, Math.abs(k ? dx - lift.x * w : dz - lift.z * w) - wide - .002));
    }
    return this.strap ? Math.max(low, this.strap.top(x, z)) : low;
  }
  /**
   * The same for what is drawn: into the pile if it lies there, but over both flat ribbons just as they
   * are bent and over the thicker place where they cross, up to a little past their edges.
   */
  over(x, z) {
    const { knot, lid, lift, edge, strap } = this, wide = this.wide + .0015, dx = x - knot.x, dz = z - knot.z;
    let low = lid + .0006;
    for (let k = 0; k < 2; k++) {
      const r = k ? dz : dx, back = r < 0 ? 1 : 0, end = edge[k] - Math.abs(r), len = edge[k] - .007;
      if (end < 0) continue;
      const tall = this.tall[2 * k + back], u = Math.abs(r) / edge[k] * 48, i = Math.min(47, Math.floor(u)), h = tall[i] + (tall[i + 1] - tall[i]) * (u - i);
      let w = 0;
      if (strap && strap.arm === 2 * k + back) low = Math.max(low, strap.top(x, z, .0025) + Math.max(0, h - .0019));
      else w = drawnUp(clamp((end + (k ? lift.z : lift.x) * (back ? -1 : 1) * drawnUp(Math.min(1, end / len))) / len, 0, 1));      // it slides along itself, too
      low = Math.max(low, lid + Math.max(.0011, h) + lift.y * w - 1.5 * Math.max(0, Math.abs(k ? dx - lift.x * w : dz - lift.z * w) - wide));
    }
    return low;
  }
  /** No flat ribbon is higher than this. */
  get high() { return this.lid + .003 + Math.max(1.03 * this.lift.y, this.strap ? Math.max(...this.strap.tops) - this.lid : 0); }
  /** Has a point left the lid? */
  past(x, z) { return x < this.lo[0] || x > this.hi[0] || z < this.lo[2] || z > this.hi[2]; }
  distance(x, y, z) {
    const { lo, hi, r } = this, cx = clamp(x, lo[0], hi[0]), cy = clamp(y, lo[1], hi[1]), cz = clamp(z, lo[2], hi[2]), l = Math.hypot(x - cx, y - cy, z - cz);
    if (l > 1e-9) {
      this.nx = (x - cx) / l; this.ny = (y - cy) / l; this.nz = (z - cz) / l;
      this.x = cx + this.nx * r; this.y = cy + this.ny * r; this.z = cz + this.nz * r;
      return l - r;
    }
    // Inside: out through the nearest face.
    const p = [x, y, z], room = p.map((a, k) => Math.min(a - lo[k], hi[k] - a)), k = room.indexOf(Math.min(...room)), n = [0, 0, 0];
    n[k] = p[k] * 2 > lo[k] + hi[k] ? 1 : -1;
    [this.nx, this.ny, this.nz] = n; [this.x, this.y, this.z] = p;
    return -room[k] - r;
  }
}

// ---------------------------------------------------------------- finger surfaces

// A finger link as the convex solid around its own surface samples: one plane per direction.
const DIRS = (() => {
  const g = new T.IcosahedronGeometry(1, 1).attributes.position, seen = new Map();
  for (let i = 0; i < g.count; i++) { const d = v3().fromBufferAttribute(g, i).normalize(); seen.set(d.toArray().map(x => x.toFixed(2)).join(), d); }
  return [...seen.values()];
})();
class Link {
  constructor(hand, cap) {
    const pts = hand.points[cap.link], palmar = hand.palmar[cap.link];
    this.cap = cap; this.node = hand.joints[cap.link].node; this.palm = cap.finger === 'palm';
    this.planes = DIRS.map(d => {
      let h = d.dot(palmar) < -.2 ? Math.max(cap.a.dot(d), cap.b.dot(d)) + cap.r * .95 : -1;   // samples cover the gripping side only
      for (let i = 0; i < pts.length; i += 6) h = Math.max(h, pts[i] * d.x + pts[i + 1] * d.y + pts[i + 2] * d.z);
      return h;
    });
    this.at = new Float32Array(DIRS.length * 4);
    this.a = v3(); this.d = v3(); this.was = v3(9, 9, 9);
  }
  /** Bring the solid into the object's frame. Returns how far the link moved since last time. */
  move(inv, m) {
    m.multiplyMatrices(inv, this.node.matrixWorld);
    const e = m.elements, { at, planes } = this;
    this.a.copy(this.cap.a).applyMatrix4(m); this.d.copy(this.cap.b).applyMatrix4(m).sub(this.a);
    this.k = 1 / Math.max(this.d.lengthSq(), 1e-9); this.r = this.cap.r + .006;
    for (let i = 0; i < DIRS.length; i++) {
      const d = DIRS[i], x = e[0] * d.x + e[4] * d.y + e[8] * d.z, y = e[1] * d.x + e[5] * d.y + e[9] * d.z, z = e[2] * d.x + e[6] * d.y + e[10] * d.z;
      at[4 * i] = x; at[4 * i + 1] = y; at[4 * i + 2] = z; at[4 * i + 3] = planes[i] + x * e[12] + y * e[13] + z * e[14];
    }
    const tip = this.a.clone().add(this.d), far = tip.distanceTo(this.was);
    this.was.copy(tip);
    return far;
  }
  /** Is a point within `r` of the bone? Keeps the way there from the bone's middle line. */
  close(x, y, z, r = this.r) {
    const { a, d } = this, px = x - a.x, py = y - a.y, pz = z - a.z, u = (px * d.x + py * d.y + pz * d.z) * this.k, t = u < 0 ? 0 : u > 1 ? 1 : u;
    const ex = this.ex = px - d.x * t, ey = this.ey = py - d.y * t, ez = this.ez = pz - d.z * t;
    this.d2 = ex * ex + ey * ey + ez * ez;
    return this.d2 < r * r;
  }
  /** How far a point has to move to be `off` outside the solid: along the plane that starts at `this.way` in `this.at`. */
  deep(x, y, z, off) {
    const { at } = this;
    let best = -1, k = 0;
    for (let m = 0; m < at.length; m += 4) {
      const d = at[m] * x + at[m + 1] * y + at[m + 2] * z - at[m + 3];
      if (d > best) { best = d; k = m; if (d > off) break; }
    }
    this.way = k;
    return off - best;
  }
}

// ---------------------------------------------------------------- one strip of ribbon

class Strip {
  /** `mesh` carries its rest lattice, three points across and `rows` along, from tools/export/kit_gift.py. */
  constructor(mesh, box) {
    const { rows, length, lattice } = mesh.userData, n = rows * 3;
    this.mesh = mesh; this.box = box; this.rows = rows; this.loop = mesh.name.startsWith('Loop'); this.wide = box.size > 1;
    this.rest = Float32Array.from(lattice);
    this.p = this.rest.slice(); this.q = this.rest.slice(); this.goal = this.rest.slice();
    this.v = new Float32Array(n * 3);
    this.off = this.loose = .0007 + .003 * Math.max(0, box.size - 1);   // how far it keeps off the fingers: more if its points are far apart
    this.tied = new Float32Array(n);             // 1 where the knot holds it
    this.fast = new Float32Array(n);             // the same with what the fingers hold
    for (let i = 0; i < n; i++) { const r = Math.floor(i / 3); if (r < 2 || (this.loop && r > rows - 3)) this.tied[i] = 1; }
    this.fast.set(this.tied);
    // Threads along, across and on the bias. A ribbon does not stretch, but it buckles easily.
    const ends = [], ties = [], add = (a, b, pull, push) => { ends.push(3 * a, 3 * b); ties.push(this.#gap(a, b), pull, push); };
    for (let r = 0; r < rows; r++) for (let c = 0; c < 3; c++) {
      const i = 3 * r + c;
      if (r + 1 < rows) add(i, i + 3, 1, .5);
      if (r + 2 < rows) add(i, i + 6, 0, .2);
      if (c < 2) add(i, i + 1, 1, .8);
      if (c === 0) add(i, i + 2, 1, .1);
      if (r + 1 < rows && c < 2) { add(i, i + 4, .35, .25); add(i + 1, i + 3, .35, .25); }
    }
    this.ends = Uint16Array.from(ends); this.ties = Float64Array.from(ties);     // where each starts and stops; its length, and how firmly it holds when pulled and pushed
    this.brink = rows - 1;                       // where it leaves the lid, if it is long enough
    for (let r = rows - 1; r > 2 && box.past(lattice[9 * r + 3], lattice[9 * r + 5]); r--) this.brink = r;
    this.arc = [0];                              // length along the middle up to every row
    for (let r = 1; r < rows; r++) this.arc.push(this.arc[r - 1] + this.#gap(3 * r - 2, 3 * r + 1));
    this.#skin(length);
  }
  #gap(a, b) { const p = this.rest; return Math.hypot(p[3 * a] - p[3 * b], p[3 * a + 1] - p[3 * b + 1], p[3 * a + 2] - p[3 * b + 2]); }
  point(r, c, from = this.rest) { return v3().fromArray(from, 9 * r + 3 * c); }

  /** What becomes of the loop when fingers take the flat ribbon under it, see Strap: nothing, unless it is in their way. */
  yield({ arm: [x, z], clear, aside }) {
    const d = this.point((this.rows - 1) / 2, 1).sub(this.box.knot).setY(0), far = d.x * x + d.z * z;
    if (far < Math.max(clear, .5 * d.length())) return { fold: null };
    return aside ? { turn: [-aside], fold: 22 } : { turn: null, fold: radToDeg(Math.acos(clear / far)) };
  }

  // How a loop goes when a hand gathers the bow: turned towards its side, folded up, flattened.
  // `axis` is the way the hand squeezes; `turn` how far from it the loops at the sides and at the
  // back end up, or null if they only fold upwards; `fold` how steep, one angle for all or again for
  // the sides and the back, or null to leave them alone.
  fold({ axis, turn = [8, 24], fold = [60, 80] }) {
    this.folds = !!fold;
    if (!fold) return;
    const n = this.rows - 1, c = [0, 1, n - 1, n].reduce((s, r) => s.add(this.point(r, 1)), v3()).multiplyScalar(.25);
    const d = this.point(n / 2, 1).sub(c).normalize(), across = this.point(n / 2, 2).sub(this.point(n / 2, 0)).normalize();
    const back = /_B/.test(this.mesh.name) ? 1 : 0;
    this.root = c; this.thick = v3().crossVectors(d, across).normalize();
    this.base = Math.atan2(-axis.z, axis.x);
    d.applyAxisAngle(Y, -this.base);
    this.side = Math.sign(turn ? c.clone().sub(this.box.knot).applyAxisAngle(Y, -this.base).x : d.x);
    this.head = Math.atan2(-d.z, d.x * this.side);                // from that axis towards the back
    this.turn = turn ? degToRad(turn[back] ?? turn[0]) - this.head : 0;
    this.up = degToRad(fold[back] ?? fold) - Math.asin(d.y);
  }

  // Every vertex remembers where it sits on the lattice and its offset in the lattice's own frame.
  #skin(length) {
    const g = this.mesh.geometry, P = g.attributes.position, N = g.attributes.normal, uv = g.attributes.uv, n = P.count, rows = new Map(), spots = new Map();
    this.own = new Float32Array(n * 6); this.spot = new Uint16Array(n);
    const s = [], at = [];
    for (let i = 0; i < n; i++) {
      const k = Math.round(clamp((1 - uv.getY(i)) / length, 0, 1) * (this.rows - 1) * 512), t = Math.round((uv.getX(i) * 2 - 1) * 1024), key = k * 4096 + t + 1024;
      if (!rows.has(k)) { rows.set(k, s.length); s.push(k / 512); }
      if (!spots.has(key)) { spots.set(key, at.length / 2); at.push(rows.get(k), t / 1024); }
      this.spot[i] = spots.get(key);
    }
    this.s = Float32Array.from(s); this.at = Float32Array.from(at);
    this.grid = Uint16Array.from([...spots.values()].sort((a, b) => s[at[2 * a]] - s[at[2 * b]] || at[2 * a + 1] - at[2 * b + 1]));      // row by row
    this.rise = new Float32Array(this.grid.length);
    this.line = new Float32Array(s.length * 18); this.frame = new Float32Array(at.length * 6);
    P.setUsage(T.DynamicDrawUsage); N.setUsage(T.DynamicDrawUsage);
    this.mesh.frustumCulled = false;
    this.#frames(this.rest);
    const f = this.frame;
    for (let i = 0; i < n; i++) {
      const o = 12 * this.spot[i], x = P.getX(i) - f[o], y = P.getY(i) - f[o + 1], z = P.getZ(i) - f[o + 2], a = N.getX(i), b = N.getY(i), c = N.getZ(i);
      for (let k = 0; k < 3; k++) {
        const u = f[o + 3 * k + 3], v = f[o + 3 * k + 4], w = f[o + 3 * k + 5];
        this.own[6 * i + k] = x * u + y * v + z * w;
        this.own[6 * i + k + 3] = a * u + b * v + c * w;
      }
    }
  }
  /**
   * Split the squares of both sides along the same diagonals. They come split along opposite ones, and
   * where a square is pulled out of its plane the underside would show through the top.
   */
  match() {
    const { s, at, spot } = this, a = this.mesh.geometry.index.array, along = i => s[at[2 * spot[i]]], across = i => at[2 * spot[i] + 1];
    for (let t = 0; t < a.length; t += 6) {
      const [i, j, , , , l] = a.subarray(t, t + 6), k = a[t + (a[t + 3] === i ? 2 : 4)];
      a.set((along(i) - along(k)) * (across(i) - across(k)) > 0 ? [i, j, k, i, k, l] : [i, j, l, j, k, l], t);
    }
  }
  // Point and frame (across, along, normal) at every spot of the bent sheet: Catmull-Rom along,
  // a parabola across.
  #frames(p) {
    const { s, line: L, rows, at, frame: f } = this;
    for (let k = 0; k < s.length; k++) {
      const r = Math.min(rows - 2, Math.floor(s[k])), t = s[k] - r, t2 = t * t, t3 = t2 * t, a = Math.max(0, r - 1), d = Math.min(rows - 1, r + 2);
      const w0 = -.5 * t3 + t2 - .5 * t, w1 = 1.5 * t3 - 2.5 * t2 + 1, w2 = -1.5 * t3 + 2 * t2 + .5 * t, w3 = .5 * t3 - .5 * t2;
      const e0 = -1.5 * t2 + 2 * t - .5, e1 = 4.5 * t2 - 5 * t, e2 = -4.5 * t2 + 4 * t + .5, e3 = 1.5 * t2 - t;
      for (let c = 0; c < 9; c++) {
        const p0 = p[9 * a + c], p1 = p[9 * r + c], p2 = p[9 * r + 9 + c], p3 = p[9 * d + c];
        L[18 * k + c] = w0 * p0 + w1 * p1 + w2 * p2 + w3 * p3;
        L[18 * k + 9 + c] = e0 * p0 + e1 * p1 + e2 * p2 + e3 * p3;
      }
    }
    for (let i = 0, n = at.length / 2; i < n; i++) {
      const o = 18 * at[2 * i], t = at[2 * i + 1], j = 12 * i, a = .5 * t * (t - 1), b = 1 - t * t, c = .5 * t * (t + 1), da = t - .5, db = -2 * t, dc = t + .5;
      let ax = da * L[o] + db * L[o + 3] + dc * L[o + 6], ay = da * L[o + 1] + db * L[o + 4] + dc * L[o + 7], az = da * L[o + 2] + db * L[o + 5] + dc * L[o + 8];
      const sx = a * L[o + 9] + b * L[o + 12] + c * L[o + 15], sy = a * L[o + 10] + b * L[o + 13] + c * L[o + 16], sz = a * L[o + 11] + b * L[o + 14] + c * L[o + 17];
      let l = 1 / (Math.sqrt(ax * ax + ay * ay + az * az) || 1);
      ax *= l; ay *= l; az *= l;
      let nx = sy * az - sz * ay, ny = sz * ax - sx * az, nz = sx * ay - sy * ax;
      l = 1 / (Math.sqrt(nx * nx + ny * ny + nz * nz) || 1);
      nx *= l; ny *= l; nz *= l;
      f[j] = a * L[o] + b * L[o + 3] + c * L[o + 6]; f[j + 1] = a * L[o + 1] + b * L[o + 4] + c * L[o + 7]; f[j + 2] = a * L[o + 2] + b * L[o + 5] + c * L[o + 8];
      f[j + 3] = ax; f[j + 4] = ay; f[j + 5] = az;
      f[j + 6] = ny * az - nz * ay; f[j + 7] = nz * ax - nx * az; f[j + 8] = nx * ay - ny * ax;
      f[j + 9] = nx; f[j + 10] = ny; f[j + 11] = nz;
    }
  }
  // Between its points a flat ribbon's edge could come through: keep it above those there, too, with a gentle rise towards such a place.
  #over() {
    const { frame: f, at, grid, rise, box } = this, { high } = box, n = grid.length, cols = n / this.s.length;
    let any = 0;
    for (let g = 0; g < n; g++) {
      const j = 12 * grid[g];
      any = Math.max(any, rise[g] = f[j + 1] < high && !box.past(f[j], f[j + 2]) ? box.over(f[j], f[j + 2]) - f[j + 1] : 0);
    }
    if (!any) return;
    const from = (g, other, less) => { if (rise[other] - less > rise[g]) rise[g] = rise[other] - less; }, gap = g => .0025 * (at[2 * grid[g] + 1] - at[2 * grid[g - 1] + 1]);
    for (let g = 1; g < n; g++) { if (g % cols) from(g, g - 1, gap(g)); if (g >= cols) from(g, g - cols, .0005); }
    for (let g = n - 2; g >= 0; g--) { if ((g + 1) % cols) from(g, g + 1, gap(g + 1)); if (g + cols < n) from(g, g + cols, .0005); }
    for (let g = 0; g < n; g++) if (rise[g] > 0) f[12 * grid[g] + 1] += rise[g];
  }
  /** Write the bent shape into the mesh. `over`: keep all of it above the flat ribbons. */
  show(over) {
    this.#frames(this.p);
    const g = this.mesh.geometry, P = g.attributes.position, N = g.attributes.normal, p = P.array, m = N.array, { own: o, frame: f, spot } = this;
    if (over) this.#over();
    for (let i = 0, n = P.count; i < n; i++) {
      const j = 12 * spot[i], k = 6 * i, a = o[k], b = o[k + 1], c = o[k + 2], x = o[k + 3], y = o[k + 4], z = o[k + 5];
      p[3 * i] = f[j] + a * f[j + 3] + b * f[j + 6] + c * f[j + 9]; p[3 * i + 1] = f[j + 1] + a * f[j + 4] + b * f[j + 7] + c * f[j + 10]; p[3 * i + 2] = f[j + 2] + a * f[j + 5] + b * f[j + 8] + c * f[j + 11];
      m[3 * i] = x * f[j + 3] + y * f[j + 6] + z * f[j + 9]; m[3 * i + 1] = x * f[j + 4] + y * f[j + 7] + z * f[j + 10]; m[3 * i + 2] = x * f[j + 5] + y * f[j + 8] + z * f[j + 11];
    }
    P.needsUpdate = N.needsUpdate = true;
  }

  /** Advance by h seconds. `keep`: how strongly it holds its shape (1/s2), but never by more than `most` (m/s2); `pull`: an acceleration. */
  step(h, keep, most, drag, pull, links, core) {
    const { p, q, v, goal, fast, ends, ties } = this, n = fast.length, fade = Math.exp(-drag * h), near = this.#near(links);
    for (let i = 0; i < n; i++) {
      const f = fast[i];
      for (let j = 3 * i, k = 0; k < 3; j++, k++) {
        q[j] = p[j];
        if (f >= 1) { p[j] = goal[j]; v[j] = 0; continue; }
        const a = keep * (goal[j] - p[j]), w = (v[j] + h * ((a > most ? most : a < -most ? -most : a) + pull[k])) * fade;
        v[j] = w < -1.6 ? -1.6 : w > 1.6 ? 1.6 : w;
        p[j] += h * v[j];
        if (f) p[j] += (goal[j] - p[j]) * f;
      }
    }
    for (let pass = 0; pass < 6; pass++) {
      for (let e = 0, t = 0; e < ends.length; e += 2, t += 3) {
        const i = ends[e], j = ends[e + 1], wa = 1 - fast[i / 3], wb = 1 - fast[j / 3], w = wa + wb;
        if (w < 1e-3) continue;
        const x = p[j] - p[i], y = p[j + 1] - p[i + 1], z = p[j + 2] - p[i + 2], d = Math.sqrt(x * x + y * y + z * z) || 1e-9, rest = ties[t];
        const f = (d - rest) / d / Math.max(w, .3) * (d > rest ? ties[t + 1] : ties[t + 2]);
        p[i] += x * f * wa; p[i + 1] += y * f * wa; p[i + 2] += z * f * wa;
        p[j] -= x * f * wb; p[j + 1] -= y * f * wb; p[j + 2] -= z * f * wb;
      }
      if (pass > 1) this.#clear(near, core);
    }
    for (let i = 0; i < n; i++) if (fast[i] < 1) for (let k = 0; k < 3; k++) v[3 * i + k] = (p[3 * i + k] - q[3 * i + k]) / h;
  }
  // The links that any part of it could reach in one step.
  #near(links) {
    const { p } = this, lo = [9, 9, 9], hi = [-9, -9, -9];
    for (let i = 0; i < p.length; i++) { const k = i % 3; if (p[i] < lo[k]) lo[k] = p[i]; if (p[i] > hi[k]) hi[k] = p[i]; }
    const [x, y, z] = lo.map((a, k) => (a + hi[k]) / 2), r = Math.hypot(hi[0] - x, hi[1] - y, hi[2] - z) + .03;
    return links.filter(l => l.close(x, y, z, l.r + r));
  }
  // Out of the knot, off the box, and last of all out of the fingers.
  #clear(links, core) {
    const { p, fast, rows, box } = this;
    for (let i = 0; i < fast.length; i++) {
      if (fast[i] >= 1) continue;
      const j = 3 * i, r = Math.floor(i / 3);
      if (r > 3 && (!this.loop || r < rows - 4)) {
        const x = p[j] - core.x, y = p[j + 1] - core.y, z = p[j + 2] - core.z, d = Math.sqrt(x * x + y * y + z * z), R = .0088 * box.size;
        if (d < R) { const f = R / (d || 1e-9) - 1; p[j] += x * f; p[j + 1] += y * f; p[j + 2] += z * f; }
      }
      if (box.past(p[j], p[j + 2])) {
        const by = .0008 + box.nap - box.distance(p[j], p[j + 1], p[j + 2]);
        if (by > 0) { p[j] += box.nx * by; p[j + 1] += box.ny * by; p[j + 2] += box.nz * by; }
      } else p[j + 1] = Math.max(p[j + 1], box.floor(p[j], p[j + 2]));
      for (const l of links) {
        if (!l.close(p[j], p[j + 1], p[j + 2])) continue;
        if (l.palm) { const d = Math.sqrt(l.d2) || 1e-9, R = l.r - .006; if (d < R) { const f = R / d - 1; p[j] += l.ex * f; p[j + 1] += l.ey * f; p[j + 2] += l.ez * f; } continue; }
        const push = l.deep(p[j], p[j + 1], p[j + 2], this.off), a = l.at, k = l.way;
        if (push > 0) { p[j] += a[k] * push; p[j + 1] += a[k + 1] * push; p[j + 2] += a[k + 2] * push; }
      }
    }
    if (this.wide) this.#clearBetween(links);
  }
  // A finger tip fits between two of a wide ribbon's three points: feel halfway between them, too.
  #clearBetween(links) {
    const { p, fast, rows, off } = this;
    if (links.length) for (let r = 1; r < rows - 1; r++) for (let c = 0; c < 3; c += 2) {
      const e = 9 * r + 3 * c, m = 9 * r + 3, far = 9 * r + 6 - 3 * c, we = .375 * (1 - fast[e / 3]), wm = .75 * (1 - fast[m / 3]), w = .375 * we + .75 * wm;
      if (w < .1) continue;
      for (const l of links) {
        if (l.palm) continue;
        // On the parabola through all three.
        const x = .375 * p[e] + .75 * p[m] - .125 * p[far], y = .375 * p[e + 1] + .75 * p[m + 1] - .125 * p[far + 1], z = .375 * p[e + 2] + .75 * p[m + 2] - .125 * p[far + 2];
        if (!l.close(x, y, z)) continue;
        const push = l.deep(x, y, z, off) / w, { at, way } = l;
        if (push > 0) for (let k = 0; k < 3; k++) { p[e + k] += at[way + k] * push * we; p[m + k] += at[way + k] * push * wm; }
      }
    }
  }
}

// ---------------------------------------------------------------- a flat ribbon held up

/**
 * One arm of the flat ribbons on the lid, with fingers hooked under it or two of them pinching it:
 * straight from the edge of the box to the fingers, level over them, and on to the knot.
 *   arm            which one: the way it leaves the knot, x and z
 *   at, span       the middle of the part that is held, from the knot, and half its length
 *   rise           how far the fingers raise it before the box hangs from it
 *   narrow, cup    half its width there, and how much higher than its middle its edges stand
 *   clear          how near the hand comes to the knot. Loops that reach further go `aside`, that many
 *                  degrees to the front, or if that is not given stand up
 */
class Strap {
  constructor({ lid, knot, edge, wide }, band, { arm: [x, z], at, span, rise, narrow, cup }) {
    const half = wide - .001, off = knot.x * x + knot.z * z, k = x ? 0 : 1;
    Object.assign(this, { at, span, rise, cup, half, knot, name: [x, z].join(), arm: 2 * k + (x + z < 0 ? 1 : 0), slim: 1 - narrow / half });
    this.a = v3(x, 0, z); this.b = v3(-z, 0, x); this.mid = lid + .0007;
    this.end = edge[k] - off; this.back = edge[k] + off;          // from the knot to both edges of the lid
    this.outer = v3(); this.inner = v3(); this.tie = v3();        // how far both ends of the held part and the knot are off their places
    this.load = this.firm = 0;                   // how much hangs from it, and how far the fingers have closed on it
    // Its vertices, sorted into rows across: how far along, how far across, height, and the normal.
    const { p0, n0, arms } = band, rows = new Map();
    for (const [j] of arms.get(this.name)) {
      const q = v3().fromArray(p0, j).sub(knot), n = v3().fromArray(n0, j), r = q.dot(this.a), key = Math.round(r * 1e5);
      if (!rows.has(key)) rows.set(key, { r, on: [] });
      rows.get(key).on.push([j, q.dot(this.b), p0[j + 1] - this.mid, n.dot(this.a), n.y, n.dot(this.b)]);
    }
    this.rows = [...rows.values()];
    this.tops = new Float32Array(49).fill(-9);                    // its height, evenly from the knot to the edge
  }
  /** `k`: how far the fingers have come; `hand`: where they have carried it since; `load`: how much hangs from it. */
  follow(k, hand, load) {
    this.load = load; this.firm = k;
    for (const [d, r] of [[this.outer, this.at + this.span], [this.inner, this.at - this.span]]) {
      const p = v3().copy(this.a).multiplyScalar(r).add(this.knot).setY(this.mid + this.rise * k), y = this.mid;
      d.copy(p); if (hand) d.applyMatrix4(hand);
      d.sub(p.setY(y));
    }
  }
  relax(k) { this.outer.multiplyScalar(k); this.inner.multiplyScalar(k); this.firm *= k; }
  /** The knot goes some of the way to the straight line between the fingers and the far edge. */
  lift() { return v3().copy(this.inner).multiplyScalar((.55 + .3 * this.load) * this.back / (this.back + this.at - this.span)); }
  tilt() { return v3().copy(this.b).multiplyScalar(Math.atan(((this.inner.y - this.tie.y) / (this.at - this.span) + this.tie.y / this.back) / 2)); }
  #line(r, out) {
    const { end, back, inner, outer, tie } = this, o = this.at + this.span, i = this.at - this.span;
    if (r >= end) return out.set(0, 0, 0);
    if (r >= o) return out.copy(outer).multiplyScalar((end - r) / (end - o));
    if (r >= i) return out.lerpVectors(inner, outer, (r - i) / (o - i));
    if (r >= 0) return out.lerpVectors(tie, inner, r / i);
    return out.copy(tie).multiplyScalar(1 + r / back);
  }
  // The same with its corners rounded: the average over a stretch, piece by straight piece.
  #way(r) {
    const e = clamp(this.end - r, 1e-6, .007), sum = v3(), q = v3();
    let from = r - e;
    for (const to of [0, this.at - this.span, this.at + this.span, r + e]) if (to > from) {
      const on = Math.min(to, r + e);
      sum.addScaledVector(this.#line((from + on) / 2, q), (on - from) / 2 / e); from = on;
    }
    return sum;
  }
  #grip(r) { return this.firm * (1 - smoothstep(Math.abs(r - this.at), this.span, this.span + .026)); }
  /** Bend the arm's vertices. `tie`: how far the knot is off its place. */
  bend(p, n, tie) {
    const { a, b, half, slim, cup, mid, knot } = this;
    this.tie.copy(tie);
    for (let i = 0; i < 49; i++) { const r = i / 48 * this.end; this.tops[i] = mid + this.#way(r).y + Math.max(0, cup * this.#grip(r)); }
    for (const { r, on } of this.rows) {
      const g = this.#grip(r), d = this.#way(r), t = this.#way(r + .002).sub(this.#way(r - .002)).multiplyScalar(250).add(a).normalize(), thin = 1 - slim * g, c = 2 * cup * g / half ** 2;
      for (const [j, s, h, na, ny, nb] of on) {
        const e = v3().copy(b).multiplyScalar(thin); e.y += c * s; e.normalize();
        const u = v3().crossVectors(e, t).normalize();
        const q = v3().copy(a).multiplyScalar(r).addScaledVector(b, s * thin).add(d).addScaledVector(u, h);
        p[j] = knot.x + q.x; p[j + 1] = mid + q.y + c * s * s / 2; p[j + 2] = knot.z + q.z;
        q.copy(t).multiplyScalar(na).addScaledVector(u, ny).addScaledVector(e, nb).normalize().toArray(n, j);
      }
    }
  }
  /** Lowest place for a loose ribbon that lies on it. It falls away `more` beside it: a step would make the ribbon tremble. */
  top(x, z, more = .001) {
    const dx = x - this.knot.x, dz = z - this.knot.z, r = dx * this.a.x + dz * this.a.z, s = Math.abs(dx * this.b.x + dz * this.b.z);
    if (r < 0 || r > this.end) return -9;
    const u = r / this.end * 48, i = Math.min(47, Math.floor(u)), beside = Math.max(0, .008 - r, s - this.half * (1 - this.slim * this.#grip(r)) - more);
    return this.tops[i] + (this.tops[i + 1] - this.tops[i]) * (u - i) + .0012 - 1.5 * beside;
  }
}

// ---------------------------------------------------------------- the whole bow

const SPARE = new T.Matrix4(), Y = v3(0, 1), Z = v3(0, 0, 1), TIPS = [6, 10, 14, 18, 22];

export class Bow {
  /**
   * `droop`: how much of the knot's rise the tails' ends miss. If all of it, the ribbon is limp: tails
   * stay on the box or come to rest on the ribbons that the knot draws up, and nothing snaps back.
   */
  constructor(root, droop) {
    this.droop = droop; this.spring = droop === 1 ? 35 : 1e9;
    let wrap;
    root.traverse(o => { if (o.userData.box) wrap = o; });
    this.box = new Box(wrap.userData.box);
    this.solid = [this.box];
    this.strips = [];
    // Where each finger tip sinks into the paper and how deep, and which way is out there.
    this.dimple = TIPS.map(() => new T.Vector4(9, 9, 9, 0)); this.out = TIPS.map(() => v3(0, 1));
    root.traverse(o => { if (o.isMesh && o.userData.lattice) this.strips.push(new Strip(o, this.box)); });
    this.knot = root.getObjectByName('Knot');
    this.lift = v3(); this.rise = v3();          // how far the knot is off its place, and its speed
    if (droop === 1) this.box.lift = this.lift;
    this.turn = v3(); this.spin = v3();          // the same for its rotation, as a rotation vector
    this.crush = 0; this.nip = 0; this.hook = 0; // how far the bow is gathered; how firmly ribbon is pinched; how far the fingers are under a flat one
    this.nips = []; this.reach = .07 * this.box.size;
    this.pull = [0, 0, 0]; this.was = v3(); this.speed = v3(); this.force = 0;
    this.quiet = 0; this.asleep = true;
    this.#bands(root.getObjectByName('Bands'));
    if (droop === 1) for (const s of this.strips) { s.match(); s.show(true); }
    // A stroking hand feels the bow. A gripping one goes through its rest shape, because the
    // ribbon itself moves out of the way.
    root.updateMatrixWorld(true);
    this.all = bvhOf(root);
    for (const s of this.strips) for (let i = 0; i < s.rest.length; i += 3) this.reach = Math.max(this.reach, v3().fromArray(s.rest, i).distanceTo(this.box.knot) + .003);
  }

  // A new grip: what it does to the ribbons.
  #take(g) {
    this.grip = g;
    this.nips = [g.nip ?? []].flat().map(n => {
      const s = this.strips.find(s => s.mesh.name === n.strip), to = n.to ? v3(...n.to) : s.point(n.row, 1);
      return { ...n, s, to, drawn: !!n.to, slack: n.slack ?? s.arc[n.row] * .985, ...(n.flat ? flatNip(s, n, to) : { pins: this.#pins(s, n, to) }) };
    });
    const { strap } = g;
    this.box.strap = strap ? new Strap(this.box, this.band, strap) : null;
    this.gathers = g.gather && !g.nip;
    // A loop drawn tight round a finger bends more sharply than its points are close.
    for (const s of this.strips) s.off = this.nips.some(n => n.flat && n.s === s) ? .0018 : s.loose;
    if (this.gathers) for (const s of this.strips) if (s.loop) s.fold(strap ? { axis: g.gather.axis, ...s.yield(strap) } : g.gather);
  }

  // The flat ribbons on the lid, from the corner of the box up to the knot.
  #bands(mesh) {
    const { lid, knot, edge } = this.box, g = mesh.geometry, P = g.attributes.position, N = g.attributes.normal, arms = new Map([['1,0', []], ['-1,0', []], ['0,1', []], ['0,-1', []]]);
    for (let i = 0; i < P.count; i++) {
      const x = P.getX(i) - knot.x, y = P.getY(i), z = P.getZ(i) - knot.z;
      if (y < lid - .0099) continue;
      const along = Math.abs(x) > Math.abs(z), r = Math.abs(along ? x : z), way = (along ? x : z) < 0 ? -1 : 1, end = along ? edge[0] - way * knot.x : edge[1] - way * knot.z, len = end - .007;
      const u = clamp((end - r) / len, 0, 1), w = drawnUp(u);
      if (w > 0) arms.get(along ? `${way},0` : `0,${way}`).push([3 * i, w, u < 1 ? Math.min(1, u / .12) / .94 / len * -way : 0, along ? 0 : 2]);
    }
    P.setUsage(T.DynamicDrawUsage); N.setUsage(T.DynamicDrawUsage);
    mesh.frustumCulled = false;
    this.band = { P, N, p0: P.array.slice(), n0: N.array.slice(), arms };
    // How high each arm's upper side lies over the lid, evenly from the knot to the edge.
    this.box.tall = [...arms.values()].map((use, n) => {
      const k = n >> 1, tall = new Float32Array(49);
      for (const [j] of use) { const i = Math.min(48, Math.round(Math.abs(P.array[j + 2 * k] - knot.getComponent(2 * k)) / edge[k] * 48)); tall[i] = Math.max(tall[i], P.array[j + 1] - lid); }
      return tall.map((h, i) => Math.max(h, tall[i - 1] ?? 0, tall[i + 1] ?? 0));      // its rows are further apart than that
    });
  }
  #tent() {
    const { P, N, p0, n0, arms } = this.band, { x, y, z } = this.lift, p = P.array, n = N.array, { strap } = this.box;
    for (const [name, use] of arms) {
      if (this.hook && name === strap.name) { strap.bend(p, n, this.lift); continue; }
      for (const [j, w, slope, k] of use) {
        p[j] = p0[j] + x * w; p[j + 1] = p0[j + 1] + y * w; p[j + 2] = p0[j + 2] + z * w;
        n[j] = n0[j]; n[j + 1] = n0[j + 1]; n[j + 2] = n0[j + 2];
        n[j + k] -= slope * y * n0[j + 1];
        const l = 1 / Math.hypot(n[j], n[j + 1], n[j + 2]);
        n[j] *= l; n[j + 1] *= l; n[j + 2] *= l;
      }
    }
    P.needsUpdate = N.needsUpdate = true;
  }

  // Three rows of a strip folded into a pleat between the finger pads, `to` being the middle.
  // `axis` is the way the fingers press.
  #pins(s, { row, axis }, to) {
    const { size } = this.box;
    return [row - 1, row, row + 1].flatMap(r => {
      const c = s.point(r, 1), along = s.point(r + 1, 1).sub(s.point(r - 1, 1)).normalize(), a = v3(...axis), n = v3(), wide = s.point(r, 2).sub(s.point(r, 0));
      c.sub(s.point(row, 1)).add(to);
      a.addScaledVector(along, -a.dot(along)).normalize(); n.crossVectors(a, along);
      if (n.y < 0) n.negate();
      const way = Math.sign(wide.dot(a));
      return [-1, 0, 1].map(k => ({ i: 3 * r + 1 + k, at: k ? c.clone().addScaledVector(a, .0019 * k * way).addScaledVector(n, -.0040 * size) : c.clone().addScaledVector(n, .0042 * size) }));
    });
  }

  update(dt, play) {
    if (dt <= 0) return !this.asleep;
    const { item } = play, KNOT = this.box.knot, solid = play.mode === 'touch' ? this.all : this.hard ?? item.bvh;
    this.hard ??= item.bvh;
    if (item.bvh !== solid) item.bvh = item.contact.bvh = solid;
    const giving = this.#press(dt, play);
    const { state } = play, g = play.grip?.g, inv = play.world.clone().invert(), held = state === 'hold', closing = state === 'reach';
    if (g && g !== this.grip) this.#take(g);
    const l0 = this.lift.clone(), a0 = this.turn.clone(), c0 = this.crush, n0 = this.nip, h0 = this.hook, { nips, box: { strap } } = this;

    // Fingers closing, and letting go.
    const shut = (a, b) => closing ? smoothstep(play.t, a, b) : held ? 1 : 0, off = Math.exp(-dt * 17);
    const bunch = !this.gathers ? 0 : strap ? shut(0, .26) : shut(.15, .52), nip = nips.length ? shut(.3, .68) : 0, hook = strap ? shut(.14, .4) : 0;
    this.crush = Math.max(bunch, this.crush * (strap ? Math.exp(-dt * 6) : off));     // loops pushed aside wait until the fingers are gone
    this.nip = Math.max(nip, this.nip * (nip ? off : Math.exp(-dt * 30))); // A new grip can detach the ribbon before the previous pull has settled.
    this.hook = strap ? Math.max(hook, this.hook * off) : 0;
    if (this.crush < .002) this.crush = 0;
    if (this.nip < .02) this.nip = 0;
    if (this.hook < .002) { this.hook = 0; strap?.tops.fill(-9); }
    // How far the hand has moved within the box's frame since it took hold.
    const hand = held ? inv.clone().multiply(play.palm).multiply(play.grip.lifted.palm.clone().invert()) : closing && this.nip ? new T.Matrix4() : null;
    if (hook) strap.follow(this.hook, hand, play.tug?.load ?? 0); else if (strap) strap.relax(off);

    // The knot goes with the hand, or is drawn after it by the ribbon; let go, it drops back and shivers.
    if (hook) this.#knotTo(strap.lift(), strap.tilt(), dt);
    else if (hand && !nips.length) {
      const q = new T.Quaternion().setFromRotationMatrix(hand);
      this.#knotTo(KNOT.clone().applyMatrix4(hand).sub(KNOT), v3(q.x, q.y, q.z).multiplyScalar(2), dt);
    } else if (hand) {
      const pull = nips.map(({ s, to, row, slack, finger }) => {
        const from = s.point(0, 1), held = to.clone().applyMatrix4(hand), now = carried(finger, hand), back = s.rows - 1;
        const far = Math.max(0, taut(from, held, now).length - slack, now ? taut(s.point(back, 1), held, now, -1).length - (s.arc[back] - s.arc[row]) * .985 : 0);
        return held.sub(from).setLength(far * this.nip);
      });
      this.#knotTo(pull.reduce((a, b) => (b.lengthSq() > a.lengthSq() ? b : a)), v3(), dt);
    } else for (let i = 0; i < 4; i++) {
      const h = dt / 4;
      this.rise.addScaledVector(this.lift, -1500 * h).multiplyScalar(Math.exp(-22 * h)); this.lift.addScaledVector(this.rise, h);
      this.spin.addScaledVector(this.turn, -1500 * h).multiplyScalar(Math.exp(-22 * h)); this.turn.addScaledVector(this.spin, h);
      if (this.lift.y < 0) { this.lift.y = 0; this.rise.y *= -.2; }
    }
    if (!hand && !hook && this.lift.length() < 2e-5 && this.rise.length() < 2e-3) { this.lift.set(0, 0, 0); this.rise.set(0, 0, 0); }
    if (!hand && !hook && this.turn.length() < 1e-3 && this.spin.length() < .02) { this.turn.set(0, 0, 0); this.spin.set(0, 0, 0); }

    // Hanging from the end of a tail, the box swings in under the fingers, which are then `hang` above the knot:
    // in its own frame the held point goes there, and the palm with it.
    if (held && g.hang) {
      const { base } = g.gather, to = KNOT.clone().addScaledVector(Y, g.hang).sub(base).multiplyScalar(smoothstep(play.held + dt, 0, .7));
      play.tug.base = base.clone().add(to);
      play.offset = new T.Matrix4().makeTranslation(to).multiply(play.grip.lifted.palm);
    }

    // Weight and inertia as the ribbon feels them in the box's own frame.
    const at = KNOT.clone().applyMatrix4(play.world), v = at.clone().sub(this.was).divideScalar(dt), a = v.clone().sub(this.speed).divideScalar(dt).clampLength(0, 14);
    if (!this.began) { v.set(0, 0, 0); a.set(0, 0, 0); this.began = true; }
    this.was.copy(at); this.speed.copy(v);
    a.set(-a.x, -9.8 - a.y, -a.z);
    const f = a.length();
    a.transformDirection(inv).multiplyScalar(f); a.y += 9.8;
    const k = 1 - Math.exp(-dt * 25);
    for (let i = 0; i < 3; i++) this.pull[i] += (a.getComponent(i) * .55 - this.pull[i]) * k;
    const force = Math.hypot(...this.pull);

    // Finger links near the bow.
    this.links ??= play.hand.capsules.map(c => new Link(play.hand, c));
    let stir = this.lift.distanceTo(l0) + this.turn.distanceTo(a0) * .03 + Math.abs(this.crush - c0) * .03 + Math.abs(this.nip - n0) * .01 + Math.abs(this.hook - h0) * .02;
    const links = this.links.filter(l => { const far = l.move(inv, SPARE), on = l.close(KNOT.x, KNOT.y, KNOT.z, l.r + this.reach); if (on) stir = Math.max(stir, far); return on; });
    if (this.asleep && stir < 6e-5 && Math.abs(force - this.force) < .12) return giving;
    this.asleep = false; this.force = force;

    const spin = new T.Quaternion(), th = this.turn.length(), n = Math.max(1, Math.round(dt / STEP)), h = dt / n, core = KNOT.clone().add(this.lift);
    if (th > 1e-6) spin.setFromAxisAngle(v3().copy(this.turn).divideScalar(th), th);
    let most = 0;
    for (const s of this.strips) {
      this.#goal(s, spin, hand, closing || held);
      const pull = this.hook && !s.loop ? this.#unfurl(s) : this.pull;
      for (let i = 0; i < n; i++) s.step(h, 1100, this.spring, 22, pull, links, core);
      for (let i = 0; i < s.v.length; i++) most = Math.max(most, Math.abs(s.v[i]));
    }
    if (this.lift.distanceTo(l0) > 0 || this.hook || h0) this.#tent();
    for (const s of this.strips) s.show(this.droop === 1);
    this.knot.quaternion.copy(spin); this.knot.position.copy(KNOT).applyQuaternion(spin).negate().add(core);
    this.knot.updateMatrixWorld(true);
    this.quiet = most < .005 && stir < 6e-5 ? this.quiet + 1 : 0;
    if (this.quiet > 6) { this.asleep = true; for (const s of this.strips) s.v.fill(0); }
    return giving || !this.asleep;
  }

  // Stroking and pressing: the paper gives a little under each finger tip, the loops a lot.
  // Returns whether the paper is still moving.
  #press(dt, play) {
    const { item, world } = play, { contact, spec } = item, { lid, knot } = this.box, on = play.mode === 'touch', inv = SPARE.copy(world).invert();
    if (on) {
      const p = play.depth?.clone().applyMatrix4(inv), bow = p ? smoothstep(p.y, lid + .0026, lid + .0071) * (1 - smoothstep(Math.hypot(p.x - knot.x, p.z - knot.z), .05, .062)) : 0;
      this.over = T.MathUtils.damp(this.over ?? 0, bow, 12, dt);
      spec.soft.press = T.MathUtils.lerp(this.box.nap ? PRESS.fleece : PRESS.paper, PRESS.bow, this.over);
      contact.solids = this.solid;
    } else if (contact.solids === this.solid) contact.solids = null;
    const m = new T.Matrix4(), bvh = contact.bvh, solids = contact.solids, k = 1 - Math.exp(-dt * 22);
    let moving = false;
    contact.bvh = this.hard; contact.solids = null;
    TIPS.forEach((link, i) => {
      const d = this.dimple[i], n = this.out[i];
      const gap = on ? contact.gap(link, m.multiplyMatrices(inv, play.hand.joints[link].node.matrixWorld), .002) : .002, deep = clamp(.0001 - gap, 0, .0022);
      if (deep > 0) {
        const f = d.w ? k : 1;                   // a new dimple starts where the finger is
        d.x += (contact.px - d.x) * f; d.y += (contact.py - d.y) * f; d.z += (contact.pz - d.z) * f;
        n.x += (contact.nx - n.x) * f; n.y += (contact.ny - n.y) * f; n.z += (contact.nz - n.z) * f;
      }
      if (Math.abs(deep - d.w) > 1e-5) { d.w += (deep - d.w) * k; moving = true; } else d.w = deep;
    });
    contact.bvh = bvh; contact.solids = solids;
    return moving;
  }

  #knotTo(lift, turn, dt) {
    if (lift.y < 0) lift.y = 0;
    this.rise.copy(lift).sub(this.lift).divideScalar(dt).clampLength(0, 1.2); this.lift.copy(lift);
    this.spin.copy(turn).sub(this.turn).divideScalar(dt).clampLength(0, 20); this.turn.copy(turn);
  }

  // Where each point would like to be: its own place, carried by the knot, gathered in the fist
  // or held between two fingers.
  #goal(s, spin, hand, on) {
    const { rest, goal, rows, tied, fast } = s, KNOT = this.box.knot, c = this.crush, p = v3(), yaw = new T.Quaternion(), tip = new T.Quaternion(), axis = v3();
    fast.set(tied);
    for (let r = 0; r < rows; r++) {
      const w = c && s.folds ? c * smoothstep(Math.min(r, rows - 1 - r), .5, 4.5) : 0;
      if (w) {
        yaw.setFromAxisAngle(Y, s.turn * w * s.side);
        const to = s.head + s.turn * w;
        axis.set(Math.sin(to), 0, s.side * Math.cos(to)).applyAxisAngle(Y, s.base);   // level, across the way the loop now points
        tip.setFromAxisAngle(axis, s.up * w);
      }
      for (let k = 0; k < 3; k++) {
        const i = 3 * r + k;
        p.fromArray(rest, 3 * i);
        if (w) { p.sub(s.root); p.addScaledVector(s.thick, -.4 * w * p.dot(s.thick)).applyQuaternion(yaw).applyQuaternion(tip).add(s.root); }
        const drop = s.loop ? 1 : 1 - this.droop * Math.min(1, r / s.brink) ** 1.5;
        p.sub(KNOT).applyQuaternion(spin).add(KNOT).addScaledVector(this.lift, drop).toArray(goal, 3 * i);
      }
    }
    if (this.nip) for (const n of this.nips) if (n.s === s) {
      const carry = q => (hand ? q.applyMatrix4(hand) : q.add(this.lift)), w = this.nip;
      if (n.flat || !s.loop) this.#leg(s, n, carry(n.to.clone()), carried(n.finger, hand), w);
      for (const { i, at } of n.pins) {
        carry(p.copy(at));
        for (let k = 0; k < 3; k++) goal[3 * i + k] += (p.getComponent(k) - goal[3 * i + k]) * w;
        if (on || n.flat || !n.drawn) fast[i] = Math.max(fast[i], w > .995 ? 1 : w * w * (n.drawn ? 1 : .6));
      }
    }
  }

  // A flat ribbon held up tips the knot, and a tail on that side points upwards. Its end lags behind
  // and its weight leans on the knot, but ribbon gets no shorter: lay its places out at full length,
  // and return the weight without the part that would only crumple it.
  #unfurl({ goal, rows, arc }) {
    const at = r => v3().fromArray(goal, 9 * r + 3), root = at(1), shift = v3(), d = v3();
    for (let r = 2, was = root.clone(); r < rows; r++) {
      const now = at(r), far = Math.max(1e-6, d.subVectors(now, was).length());
      shift.addScaledVector(d, Math.max(0, (arc[r] - arc[r - 1]) / far - 1) * this.hook);
      for (let k = 0; k < 9; k++) goal[9 * r + k] += shift.getComponent(k % 3);
      was = now;
    }
    d.copy(at(rows - 1)).sub(root).normalize();
    return v3(...this.pull).addScaledVector(d, -Math.min(0, d.dot(v3(...this.pull))) * this.hook).toArray();
  }

  // Ribbon between the knot and the fingers, which are at `held`: it keeps its own curve while there
  // is slack and takes the shortest way when there is none. What is beyond the fingers goes with them.
  #leg({ rest, goal, rows, arc, loop }, { row, finger }, held, now, w) {
    const at = r => v3().fromArray(rest, 9 * r + 3), whole = arc[rows - 1], run = (root, length, side) => {
      const a = at(root), b = v3().fromArray(goal, 9 * root + 3), was = taut(a, at(row), finger, side), is = taut(b, held, now, side);
      const play = way => Math.sqrt(Math.max(1e-4, 1 - (way.length / length) ** 2)), slack = Math.min(1, play(is) / play(was));
      const turn = new T.Quaternion().setFromUnitVectors(at(row).sub(a).normalize(), held.clone().sub(b).normalize());
      return [turn, (r, u) => {
        const p = at(r).sub(was.at(u)).multiplyScalar(slack).applyQuaternion(turn).add(is.at(u));
        return is.out ? p.addScaledVector(is.out, .0024 * (1 - slack) * smoothstep(u, 0, .12) * (1 - u)) : p;     // both sides of a loop end in one place
      }];
    };
    const [turnA, one] = run(0, arc[row], 1), [turnB, two] = loop ? run(rows - 1, whole - arc[row], -1) : [null, r => at(r).sub(at(row)).add(held)], q = v3();
    for (let r = 1; r < rows; r++) {
      if (loop && r === rows - 1) break;
      const c = r <= row ? one(r, arc[r] / arc[row]) : two(r, (whole - arc[r]) / (whole - arc[row])), old = at(r), turn = r <= row ? turnA : turnB;
      for (let k = 0; k < 3; k++) {
        const i = 9 * r + 3 * k;
        q.fromArray(rest, i).sub(old);
        if (turn) q.applyQuaternion(turn);
        q.add(c);
        for (let a = 0; a < 3; a++) goal[i + a] += (q.getComponent(a) - goal[i + a]) * w;
      }
    }
  }
}

// A loop pinched flat at its `row`, with a finger inside it: the way to that finger's middle, the way
// the first half of the loop leaves over it, and the places of the three rows between the pads.
function flatNip(s, { row, axis }, to) {
  const a = v3(...axis).normalize(), over = s.point(row - 1, 1).sub(s.point(row + 1, 1));
  over.addScaledVector(a, -over.dot(a)).normalize();
  const n = v3().crossVectors(over, a), wide = s.point(row, 2).sub(s.point(row, 0)), half = wide.length() / 2 * Math.sign(wide.dot(n));
  return {
    finger: { axis: a, over },
    pins: [-1, 0, 1].flatMap(r => [-1, 0, 1].map(k => ({ i: 3 * (row + r) + 1 + k, at: to.clone().addScaledVector(over, s.arc[row] - s.arc[row + r]).addScaledVector(n, half * k) }))),
  };
}
const carried = (finger, hand) => finger && hand ? { axis: finger.axis.clone().transformDirection(hand), over: finger.over.clone().transformDirection(hand) } : finger;

// The shortest way for ribbon from `a` to the finger pads at `b`, by the fraction covered: straight,
// or round the finger, over it (`side` 1) or under it (-1).
const FINGER = .0098;
function taut(a, b, finger, side = 1) {
  if (finger) {
    const { axis, over } = finger, c = b.clone().addScaledVector(axis, FINGER), d = a.clone().sub(c), x = d.dot(axis), y = d.dot(over) * side, far = Math.hypot(x, y);
    const turn = Math.PI - Math.atan2(y, x) - Math.acos(Math.min(1, FINGER / far)), bend = turn * FINGER;
    if (turn > 0) {
      const flat = bend + Math.sqrt(Math.max(0, far * far - FINGER * FINGER));
      d.addScaledVector(axis, -x).addScaledVector(over, -y * side);
      const out = v3().addScaledVector(axis, -Math.cos(turn)).addScaledVector(over, Math.sin(turn) * side);     // away from the finger where the ribbon leaves it
      return { length: Math.hypot(flat, d.length()), out, at(u) {
        const s = (1 - u) * flat, t = Math.PI - Math.min(s, bend) / FINGER, on = Math.max(0, s - bend), cos = Math.cos(t), sin = Math.sin(t);
        return c.clone().addScaledVector(axis, FINGER * cos + on * sin).addScaledVector(over, (FINGER * sin - on * cos) * side).addScaledVector(d, 1 - u);
      } };
    }
  }
  return { length: a.distanceTo(b), at: u => v3().lerpVectors(a, b, u) };
}

// ---------------------------------------------------------------- fleece

/**
 * The short pile on a box covered in fleece. None grows under the tight ribbons, and whatever else
 * of the bow rests on it keeps it down.
 */
function fleece(mesh, { box, strips }) {
  const { knot, lid, wide, lo, hi, r } = box, TALL = .0045;                    // how high the longest fibres stand
  const pile = new Pile(mesh, {
    count: 400000, length: .0072, width: .00064, lean: .58, unruly: 3, root: [.70, .69, .67], tip: [.76, .75, .73], shade: .86, tint: null, chunks: 4, map: 512, recover: 3, remember: 24,
    mask: (x, y, z, n) => (Math.min(Math.abs(x - knot.x), Math.abs(z - knot.z)) < wide - .0012 ? 0 : n.y < -.9 ? .4 : 1),
  });
  // How much room there is over the box under every loose ribbon, by the place below it, in 3 mm cells.
  const room = new Map(), cell = (x, y, z) => Math.round(x / .003) + 200 + 400 * (Math.round(y / .003) + 200 + 400 * (Math.round(z / .003) + 200));
  const p = v3(), c = v3(), q = v3(), low = v3(...lo), high = v3(...hi);
  for (const s of strips) for (let i = 0; i < 2 * s.rows - 1; i++) for (let k = 0; k <= 8; k++) {
    const [a, b] = [Math.floor(i / 2), Math.ceil(i / 2)].map(j => (k < 4 ? s.point(j, 0).lerp(s.point(j, 1), k / 4) : s.point(j, 1).lerp(s.point(j, 2), k / 4 - 1)));
    p.lerpVectors(a, b, .5); c.copy(p).clamp(low, high);
    const far = p.distanceTo(c), over = far - r - .0016;
    if (over > TALL) continue;
    p.sub(c).multiplyScalar(r / (far || 1)).add(c);
    for (let x = -1; x <= 1; x++) for (let y = -1; y <= 1; y++) for (let z = -1; z <= 1; z++) {
      const at = cell(p.x + .003 * x, p.y + .003 * y, p.z + .003 * z);
      room.set(at, Math.min(over, room.get(at) ?? 1));
    }
  }
  for (const m of pile.group.children) {
    // The outline of the falling body is taken from the corners of every mesh, and a fibre's are only
    // unit coordinates: have them all lie inside the box.
    Object.assign(m.geometry.attributes.position, { getX: () => 0, getY: () => lid / 2, getZ: () => 0 });
    const g = m.geometry, at = g.attributes.iPos, cut = new Float32Array(at.count), all = g.instanceCount;
    for (let i = 0; i < at.count; i++) {
      p.fromBufferAttribute(at, i); c.copy(p).clamp(low, high);
      q.copy(p).sub(c).setLength(r).add(c);
      const beside = Math.min(Math.abs(p.x - knot.x), Math.abs(p.z - knot.z)) - wide;
      cut[i] = Math.min(.62 + .38 * smoothstep(beside, 0, .007), clamp((room.get(cell(q.x, q.y, q.z)) ?? 1) / TALL, .12, 1));
    }
    g.setAttribute('iCut', new T.InstancedBufferAttribute(cut, 1));
    // In stills only some of it throws shadows, or every gap between the white fibres turns grey.
    m.onBeforeShadow = () => { g.instanceCount = Math.ceil(all * .15); };
    m.onAfterShadow = () => { g.instanceCount = all; };
  }
  for (const m of [pile.material, pile.depth]) {
    const was = m.onBeforeCompile, key = m.customProgramCacheKey();
    m.onBeforeCompile = (s, r) => { was.call(m, s, r); s.vertexShader = 'attribute float iCut;\n' + s.vertexShader.replace('float len = pileLength *', 'float len = pileLength * iCut *'); };
    m.customProgramCacheKey = () => key + '|gift-cut';
  }
  return pile;
}

/**
 * The flat ribbons sink with the cloth under them. Their two sides face opposite ways but have to
 * move together, and where they are held up nothing sinks.
 */
function sinking(mesh, box, { press }) {
  const P = mesh.geometry.attributes.position, out = new Float32Array(P.count * 3);
  for (let i = 0; i < P.count; i++) { box.distance(P.getX(i), P.getY(i), P.getZ(i)); out.set([box.nx, box.ny, box.nz], 3 * i); }
  mesh.geometry.setAttribute('wayOut', new T.BufferAttribute(out, 3));
  const sink = s => {
    Object.assign(s.uniforms, press, { lid: { value: box.lid } });
    s.vertexShader = `attribute vec3 wayOut; uniform float lid;${DENT}\n` + s.vertexShader.replace('#include <begin_vertex>', 'vec3 transformed = position - wayOut * dent(position) * (1. - smoothstep(.003, .006, position.y - lid));');
  };
  mesh.customDepthMaterial = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
  mesh.customDepthMaterial.customProgramCacheKey = () => 'gift-sink';
  mesh.customDepthMaterial.onBeforeCompile = sink;
  return hook('gift-sink', sink);
}

// ---------------------------------------------------------------- materials

// Woven cloth spreads a highlight one way and keeps it crisp the other: satin, whose threads run
// along the ribbon, across it; grosgrain, ribbed straight across, along it. Averages the
// reflections of normals leaning to both sides.
const woven = across => hook(across ? 'gift-satin' : 'gift-ribs', s => {
  s.fragmentShader = s.fragmentShader.replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
    #if defined( USE_ENVMAP ) && defined( RE_IndirectSpecular )
    {
      vec3 sum = vec3(0.);
      float all = 0., tight = material.roughness * .72;
      for (int i = -2; i <= 2; i++) {
        float lean = float(i) * ${across ? '.2' : '.3'}, w = exp(-lean * lean * ${across ? '7.' : '3.'});
        vec3 n = normalize(geometryNormal + tbn[ ${across ? 0 : 1} ] * lean);
        sum += w * (open * getIBLRadiance(geometryViewDir, n, tight) + softboxes(geometryViewDir, n, tight, lit[ 0 ], lit[ 1 ]));
        all += w;
      }
      radiance = sum / all;
    }
    #endif`);
});

// Satin close up: long threads lie side by side, no two quite alike, and the ribbon is never dead
// flat. `glow` is the colour of what light comes through where there is no box behind it.
const threads = (contrast, glow) => hook(`gift-threads ${contrast} ${glow}`, s => {
  s.fragmentShader = `${NOISE}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `#include <color_fragment>
    vec2 mm = vNormalMapUv * 20.;
    {
      float fine = cloud(vec3(mm * vec2(4.5, .15), 3.)), broad = cloud(vec3(mm * vec2(.7, .025), 7.));
      diffuseColor.rgb *= 1. + ${contrast} * ((fine - .5) * (1. - smoothstep(.07, .25, fwidth(mm.x))) + .5 * (broad - .5));
    }`)
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
    normal = normalize(normal + tbn[ 1 ] * .22 * (cloud(vec3(mm * vec2(.05, .09), 5.)) - .5) + tbn[ 0 ] * .16 * (cloud(vec3(mm * vec2(.11, .03), 9.)) - .5));`)
    .replace('#include <opaque_fragment>', !glow ? '#include <opaque_fragment>' : `
    for (int i = 0; i < 2; i++) outgoingLight += diffuseColor.rgb * vec3(${glow}) * directionalLights[ i ].color * max(0., -dot(normal, directionalLights[ i ].direction));
    #include <opaque_fragment>`);
});

// Kraft paper: coarse and dull, with fibres standing out of the surface.
const fibres = hook('gift-fibres', s => {
  s.vertexShader = 'varying vec3 vPulp;\n' + s.vertexShader.replace('#include <uv_vertex>', '#include <uv_vertex>\nvPulp = position * 1000.;');
  s.fragmentShader = `varying vec3 vPulp; uniform mat3 normalMatrix;${NOISE}\n` + s.fragmentShader.replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
    {
      vec3 foot = fwidth(vPulp); float px = max(foot.x, max(foot.y, foot.z));
      vec3 lean = .012 * swell(vPulp, 1.1) * (1. - smoothstep(.8, 3., px));
      if (px < .5) lean += .05 * (vec3(cloud(vPulp * 3.4), cloud(vPulp * 3.4 + 9.), cloud(vPulp * 3.4 + 17.)) - .5) * (1. - smoothstep(.1, .5, px));
      lean = normalMatrix * lean;
      normal = normalize(normal - lean + normal * dot(lean, normal));
    }`);
});

// Velvet: no gloss of its own. The pile is brushed one way here and another way there, so it
// catches the light in soft patches, and every tuft has a dark side.
const brushed = hook('gift-velvet', s => {
  s.fragmentShader = `float nap; ${NOISE}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `#include <color_fragment>
    {
      vec2 mm = vNormalMapUv * 20.; float px = max(fwidth(mm.x), fwidth(mm.y));
      nap = smoothstep(.1, .9, cloud(vec3(mm * vec2(.11, .05), 3.)) * .75 + cloud(vec3(mm * vec2(.4, .16), 7.)) * .25);
      float tuft = mix(.5, cloud(vec3(mm * 4.5, 1.)), 1. - smoothstep(.08, .4, px));
      diffuseColor.rgb *= (.85 + .3 * nap) * (.55 + .9 * tuft); nap *= .4 + 1.2 * tuft;
    }`)
    .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
    material.sheenColor *= .65 + .7 * nap;`);
});

// How the kinds of paper take the light: gloss over the print, and how much the creases show.
const PAPER = {
  print: { roughness: .55, clearcoat: .32, clearcoatRoughness: .34, relief: 1.6 },
  matt: { roughness: .6, clearcoat: .1, clearcoatRoughness: .45, relief: 2.4 },
  gloss: { roughness: .5, clearcoat: .42, clearcoatRoughness: .29, relief: 1.5 },
  kraft: { roughness: .78, clearcoat: 0, relief: 2.6 },
};
// And the kinds of ribbon. `body` scales the scene's colour, `gleam` tints what dyed threads reflect,
// `contrast` says how much they differ, `glow` what light comes through between them.
const RIBBON = {
  gold: { body: 1, sheen: .3, sheenRoughness: .5, tint: [.75, .5, .18] },
  satin: { body: 1.28, metalness: .4, ior: 2.1, gleam: [1, .5, .45], sheen: .25, sheenRoughness: .4, tint: [.9, .16, .12], contrast: .44, glow: [.05, .05, .05] },
  cream: { body: .95, metalness: .12, roughness: .3, ior: 2.1, gleam: [1, .94, .86], relief: .6, sheen: .3, sheenRoughness: .5, tint: [.8, .76, .7], contrast: .12, glow: [.1, .085, .063] },
  white: { body: .92, metalness: .26, relief: .6, sheen: .2, sheenRoughness: .5, tint: [.8, .76, .7] },     // with a print on it, see gift-tower.js
  grosgrain: { body: 1, ior: 1.7, sheen: .5, sheenRoughness: .55, tint: [.10, .10, .115] },
  velvet: { body: .5, specularIntensity: .15, sheen: 1, sheenRoughness: .42, tint: [.10, .25, .15] },
};

// Shallow dimples under the finger tips: a bell-shaped push against the way out at each of them.
const dimples = ({ dimple, out }) => hook('gift-dimples', s => {
  Object.assign(s.uniforms, { dimple: { value: dimple }, dimpleOut: { value: out } });
  s.vertexShader = `uniform vec4 dimple[ 5 ]; uniform vec3 dimpleOut[ 5 ];
    vec3 dimpled(vec3 p, inout vec3 n) {
      vec3 q = p, lean = vec3(0.);
      for (int i = 0; i < 5; i++) {
        vec3 d = p - dimple[ i ].xyz;
        float sink = dimple[ i ].w * exp(-dot(d, d) * 12000.);
        q -= dimpleOut[ i ] * sink;
        lean += d * (sink * 24000. * dot(dimpleOut[ i ], n));
      }
      n = normalize(n - lean);
      return q;
    }
    ` + s.vertexShader
    .replace('#include <beginnormal_vertex>', 'vec3 objectNormal = normal, dimpleP = dimpled(position, objectNormal);')
    .replace('#include <begin_vertex>', 'vec3 transformed = dimpleP;');
});

// ---------------------------------------------------------------- ways to take hold

// Every one of these returns a grip; whatever else it is given goes into that grip. Metres, in the
// object's frame, and degrees.

const SWING = { axis: [0, 0, 1], free: 1, drag: 2.6 }, DANGLE = { ...SWING, drag: 1.3 }, FOLDED = [-60, -5, 80, -50];
// Fingers that have nothing to do must not hide the two that have: folded away, or fanned out over them.
const IDLE = { middle: [-60, 0, 80, -50], ring: [-60, 0, 80, -50], little: FOLDED }, FANNED = { middle: [-2, 0, 15, -7], ring: [9, -2, 12, -6], little: [17, -6, 10, -5] };

/**
 * The bow in the whole hand: palm over it, thumb on one side, four fingers on the other. `at` is the
 * middle of the held ribbon, `thick` its radius there. `from` says where the forearm is: 0 to the
 * viewer's left, 90 behind the box, 180 to the right; `up` how far it is raised. `open`: how much wider
 * the fingers are to come down, round long loops. `turn` and `fold` say what becomes of the loops.
 */
export function sweepAt({ at, from = 0, up = 0, open = 0, turn, fold, thick = .006, ...grip }) {
  const round = p => v3(...p).applyAxisAngle(Y, -degToRad(from)).toArray(), way = p => round(v3(...p).applyAxisAngle(Z, -degToRad(up)).toArray()), to = p => p.map((x, i) => x + at[i]);
  return {
    mode: 'hold', at, hover: .032, approach: [0, -1, 0], hinge: SWING,
    palm: { pos: to(way([-.0998, .0651, -.033])), fingers: way([.955, .036, .295]), palm: way([.071, -.991, -.109]) },
    start: pose({ wrist: [0, -18], thumb: [-90, 3, -58, -14, 18], index: [open - 27, 8, 6, -3], middle: [open - 31, 3, 7, -4], ring: [open - 30, 1, 7, -4], little: [open - 26, -2, 8, -5] }),
    goal: pose({ wrist: [0, -18], thumb: [-90, 3, 0, -11, 24], index: [-37, 2.4, 56, -20], middle: [-43, -2, 60, -26], ring: [-42, 1, 59, -23], little: [-42, -.5, 60, -27] }),
    gather: { base: at, axis: round([1, 0, 0]), height: 0, stretch: .016, turn, fold },
    bars: [[to(round([0, 0, -.008])), to(round([0, 0, .018])), thick]],
    ...grip,
  };
}

/**
 * Fingers hooked under the flat ribbon beside the bow, the way a parcel is carried by its string:
 * the palm above it faces the viewer, the forearm goes up and the thumb presses from above. `lid` is
 * the height of the lid, `edge` how far from the knot the ribbon turns down, `at` where the fingers
 * go, from the knot towards the viewer's right, or left if negative. `lean` tips the forearm back.
 */
export function hookAt({ lid, edge, at, fingers = 3, lean = 10, ...grip }) {
  const c = Math.cos(degToRad(lean)), s = Math.sin(degToRad(lean)), y = lid + .0242, way = Math.sign(at), far = Math.abs(at), two = fingers === 2, span = two ? .023 : .034;
  const line = [[edge, lid + .001], [far + span, y], [far - span, y], [.004, lid + .009]];
  return {
    mode: 'hold', at: [at, y, 0], hover: .066, approach: [0, -.5, .85], hinge: SWING,
    palm: { pos: [at - (two ? .0115 : 0), y + .1055 * c - .0405 * s, -.1055 * s - .0405 * c], fingers: [0, -c, s], palm: [0, s, c] },
    start: pose({ thumb: [-90, 16, -60, 0, 20], index: [-27, 2, 64, -30], middle: [-33, 0, 64, -30], ring: two ? FOLDED : [-22, -2, 64, -30], little: FOLDED }),
    goal: pose({ thumb: [-90, 16, 30, 0, 0], index: [-29, 2, 95, -60], middle: [-35, 0, 95, -68], ring: two ? FOLDED : [-24, -2, 95, -60], little: FOLDED }),
    gather: { base: [at, y, 0], axis: [1, 0, 0], height: 0, stretch: .016 },
    strap: { arm: [way, 0], at: far, span, rise: .0224, narrow: .007, cup: .009, clear: far - span - .004, aside: 52 },
    bars: [
      ...[-.004, 0, .004].flatMap(z => line.slice(1).map(([x, h], i) => [[way * line[i][0], line[i][1], z], [way * x, h, z], .0015])),
      [[at - span, y + .008, .0065], [at + span, y + .008, .0065], .001],
    ],
    ...grip,
  };
}

// Finger tips that come down from above, `from` and `up` as for sweepAt: a raised forearm keeps the thumb off the lid.
const tips = (from, up) => { const a = degToRad(from), b = degToRad(up); return { axis: [Math.cos(a) * Math.cos(b), -Math.sin(b), Math.sin(a) * Math.cos(b)], dir: [0, -1, 0] }; };

/** The flat ribbon beside the bow plucked up between thumb and forefinger. `lid` and `at` as for hookAt. */
export const pluckAt = ({ lid, at, from = 90, up = 24, ...grip }) => pinchAt({
  at: [at, lid + .0165, 0], ...tips(from, up), width: .0056, others: FANNED, hinge: DANGLE,
  gather: { base: [at, lid + .0165, 0], axis: [1, 0, 0], height: 0, stretch: .016 },
  strap: { arm: [Math.sign(at), 0], at: Math.abs(at), span: .007, rise: .0215, narrow: .0026, cup: -.010, clear: Math.abs(at) - .019 },
  bars: [[[at - .008, lid + .0165, 0], [at + .008, lid + .0165, 0], .0028]], ...grip,
});

/**
 * The forefinger through a loop from behind and the thumb on top of it, forearm up. `at` is the
 * outer shoulder of a loop on the viewer's right, where its `row` is or slips to; `axis` runs from
 * outside into it, `dir` is the way the finger points. The box ends up `hang` below, as from a tail.
 */
export const loopAt = ({ strip, row = 12, at, axis = [-.45, -.87, .1], dir = [.1, .1, .95], ...grip }) => pinchAt({
  at, axis, dir, others: IDLE, width: .003, hinge: DANGLE,
  start: pose({ ...IDLE, thumb: [-88, -3, -38, -15, -10], index: [-23, 5, 64, -19] }),     // the finger passes between the ribbon and the lid
  gather: { base: at, axis, height: 0, stretch: 0 }, nip: { strip, row, axis, flat: true, to: at },
  bars: [[-.007, .007].map(t => at.map((x, i) => x + dir[i] * t)).concat(.0015)], ...grip,
});

/** Two loops taken together by their tops. `strips` names them, the one on the thumb's side first. */
export const pairAt = ({ at, strips, row = 9, from, up = 15, ...grip }) => {
  const { axis, dir } = tips(from, up), flat = v3(axis[0], 0, axis[2]).normalize().toArray();
  return pinchAt({
    at, axis, dir, width: .009, others: FANNED, hinge: DANGLE, gather: { base: at, axis: flat, height: 0, stretch: .03 },
    nip: strips.map((strip, i) => ({ strip, row, axis: flat, to: at.map((x, k) => x + (i ? .0022 : -.0022) * flat[k]), slack: .03 })),
    bars: [[[at[0], at[1] - .004, at[2]], [at[0], at[1] + .004, at[2]], .0046]], ...grip,
  });
};

/** A tail folded between two finger tips that take its `row` to `at`; the box swings in under them and hangs `hang` lower. */
export const tailAt = ({ strip, row, at, from, up = 24, ...grip }) => {
  const { axis, dir } = tips(from, up);
  return pinchAt({
    at, axis, dir, width: .0045, others: FANNED, hinge: DANGLE, gather: { base: at, axis, height: 0, stretch: 0 }, nip: { strip, row, axis, to: at },
    bars: [[[at[0], at[1] - .004, at[2]], [at[0], at[1] + .004, at[2]], .0024]], ...grip,
  });
};

// ---------------------------------------------------------------- the object

/**
 * What every gift has in common; `own` adds to it and overrides it. `paper` and `ribbon` name the
 * kinds above; `paper` may also be 'fleece'. `droop` below 1 is for stiff ribbon, see Bow. Beyond what
 * play.js reads, a grip says what the hand does to the bow:
 *   gather            sweeps the loops together, see Strip.fold for `turn` and `fold`
 *   nip               ribbon between the finger pads, or a list: { strip, row, axis }, `to` where the
 *                     fingers take that row, `flat` or folded into a pleat, `slack` before the knot follows
 *   hang              the box ends up that far below the fingers, on a tail or a loop drawn tight
 *   strap             a flat ribbon held up, see Strap
 * With none of them the hand has the knot itself.
 */
export function gift({ paper = 'print', ribbon = 'gold', droop = 1, ...own }) {
  return {
    url: `assets/objects/${own.key}.glb`,
    mass: .35, snap: .035,
    collide: m => !m.userData.lattice && !m.userData.pile,
    soft: { touch: .0004, press: PRESS[paper] ?? PRESS.paper, grip: -.0008 },
    stroke: { tilt: 14, smooth: .02 },
    finish(m) {
      if (m.normalMap) m.normalMap.anisotropy = 8;
      if (m.name === 'Paper') {
        const { relief, ...gloss } = PAPER[paper];
        m.map.anisotropy = 8;
        m.normalScale.multiplyScalar(relief);
        Object.assign(m, gloss);
        if (m.clearcoat) { m.clearcoatNormalMap = m.normalMap; m.clearcoatNormalScale.copy(m.normalScale); }
      }
      if (m.name === 'Fleece') { m.color.setScalar(.95); m.envMapIntensity = .6; }
      if (m.name === 'Ribbon') {
        const { body, tint, gleam = [1, 1, 1], relief = 1, contrast, glow, ...cloth } = RIBBON[ribbon];
        Object.assign(m, cloth);
        m.normalScale.multiplyScalar(relief);
        m.color.multiplyScalar(body);
        m.sheenColor = new T.Color(...tint); m.specularColor = new T.Color(...gleam);
        if (m.map) m.map.anisotropy = 8;
      }
    },
    build({ root }) {
      const bow = new Bow(root, droop), hooks = new Map(), { contrast, glow } = RIBBON[ribbon], weave = ribbon === 'velvet' ? brushed : woven(ribbon !== 'grosgrain'), cloth = root.getObjectByName('Fleece'), pile = cloth && fleece(cloth, bow);
      root.traverse(o => {
        if (!o.isMesh || o.userData.pile) return;
        const flat = o.name === 'Paper' || o.name === 'Bands', give = o === cloth ? [softHook(pile.press)] : !flat ? [] : [pile ? sinking(o, bow.box, pile) : dimples(bow)];
        hooks.set(o, [...(o.material.name === 'Ribbon' ? [weave, ...(contrast ? [threads(contrast, o.name === 'Bands' ? '' : glow.join())] : [])] : []), ...(paper === 'kraft' && o.name === 'Paper' ? [fibres] : []), ...give]);
        if (o === cloth) o.customDepthMaterial = softDepth(pile.press);
        // Shadows need the real mesh: a simplified one pokes out of anything as thin as ribbon.
        o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };
      });
      if (!pile) return { bow, hooks, update: (dt, play) => bow.update(dt, play) };
      return {
        bow, hooks, piles: [pile], dent: { depth: .0028, width: .012 },
        update(dt, play) {
          pile.press.pullTo.value.set(0, 0, 0);  // the hand draws up ribbon here, not the cloth
          return bow.update(dt, play);
        },
      };
    },
    ...own,
  };
}
