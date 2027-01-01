// Closing the fingers on an object's real surface.
//
// Every finger moves from a start pose towards a goal pose. The gap between the hand's
// surface samples and the object bounds how far a joint may turn without touching, so the
// finger advances by that much, repeatedly, until a link rests on the surface. The joints
// before that link then stop and the ones after it keep curling, which is how a
// tendon-driven finger wraps. Distances are metres, angles degrees.
import * as T from '../vendor/three/three.module.js';
import { CHAINS, FINGERS } from './hand.js';

const TOUCH = .00035, D = Math.PI / 180;

// How a finger opens out of the way, step by step: the thumb first straightens, then swings out sideways; the others only straighten.
const WAYS = [() => [{ 3: -14, 4: -50, 6: 18 }, { 2: -20 }, { 3: -40, 4: -60 }], c => [{ [c[0]]: 12, [c[2]]: 0, [c[3]]: 0 }, { [c[0]]: 28 }]];

/** How far each sample was when last measured. `travel` bounds how far each link has moved since the start. */
export const memo = () => ({ travel: new Float64Array(32), of: [] });

/** A rounded bar the fingers can close on although no mesh has that shape, such as a gathered fold of cloth. */
export function bar(a, b, r) {
  const [ax, ay, az] = a, dx = b[0] - ax, dy = b[1] - ay, dz = b[2] - az, dd = dx * dx + dy * dy + dz * dz || 1e-12;
  return {
    distance(x, y, z) {
      const t = Math.min(1, Math.max(0, ((x - ax) * dx + (y - ay) * dy + (z - az) * dz) / dd));
      const ex = x - ax - dx * t, ey = y - ay - dy * t, ez = z - az - dz * t, l = Math.hypot(ex, ey, ez) || 1e-9;
      this.nx = ex / l; this.ny = ey / l; this.nz = ez / l;
      this.x = x - this.nx * (l - r); this.y = y - this.ny * (l - r); this.z = z - this.nz * (l - r);
      return l - r;
    },
  };
}

export class Contact {
  constructor(hand, bvh) {
    this.hand = hand;
    this.bvh = bvh;
    this.floor = null;                           // optional { n, d }: the paper, in object space
    this.solids = null;                          // optional list of bar()s, in object space
    this.away = new T.Vector3();
    // Bounding sphere and reach of every link's samples, to skip links that are clearly clear.
    this.ball = hand.points.map(p => {
      const c = new T.Vector3(), n = p.length / 6;
      for (let i = 0; i < p.length; i += 6) c.add({ x: p[i], y: p[i + 1], z: p[i + 2] });
      if (n) c.multiplyScalar(1 / n);
      let r = 0;
      for (let i = 0; i < p.length; i += 6) r = Math.max(r, Math.hypot(p[i] - c.x, p[i + 1] - c.y, p[i + 2] - c.z));
      return { c, r };
    });
  }

  /**
   * Smallest signed gap between a link and the object, given the link's matrix in object space.
   * `skin` widens (+) or lets the link sink into (-) the surface. `step` thins the samples.
   * With a `memo()`, only samples that may have come closer than the nearest one are measured
   * again; add every move to `travel[link]`.
   */
  gap(link, m, limit = .03, skin = 0, step = 1, memo = null) {
    const pts = this.hand.points[link], e = m.elements, { c, r } = this.ball[link], b = this.bvh;
    if (!pts.length) return limit;
    const cx = e[0] * c.x + e[4] * c.y + e[8] * c.z + e[12], cy = e[1] * c.x + e[5] * c.y + e[9] * c.z + e[13], cz = e[2] * c.x + e[6] * c.y + e[10] * c.z + e[14];
    let best = limit;
    const fl = this.floor;
    if (fl) for (let i = 0; i < pts.length; i += 6 * step) {
      const p = pts[i], q = pts[i + 1], s = pts[i + 2];
      const x = e[0] * p + e[4] * q + e[8] * s + e[12], y = e[1] * p + e[5] * q + e[9] * s + e[13], z = e[2] * p + e[6] * q + e[10] * s + e[14];
      const d = fl.n.x * x + fl.n.y * y + fl.n.z * z + fl.d;
      if (d < best) { best = d; this.#at(x, y, z, fl.n.x, fl.n.y, fl.n.z); }
    }
    for (const o of this.solids ?? []) {
      if (o.distance(cx, cy, cz) - r >= best) continue;
      for (let i = 0; i < pts.length; i += 6 * step) {
        const p = pts[i], q = pts[i + 1], s = pts[i + 2];
        const d = o.distance(e[0] * p + e[4] * q + e[8] * s + e[12], e[1] * p + e[5] * q + e[9] * s + e[13], e[2] * p + e[6] * q + e[10] * s + e[14]);
        if (d < best) { best = d; this.#at(o.x, o.y, o.z, o.nx, o.ny, o.nz); }
      }
    }
    // Far from the surface a lower bound is enough; close to it the exact distance counts.
    const T = memo ? memo.travel[link] : 0, slack = memo ? .2 : 0, sure = 1 - slack;
    let seen = memo?.of[link];
    if (!seen) {
      // Deep inside a closed part is not far away; behind an open sheet there is no inside.
      const mid = b.distance(cx, cy, cz, (limit + r + Math.abs(skin)) / sure, slack), far = (mid < 0 && !b.sheet?.[b.hit] ? mid : Math.abs(mid) * sure) - r - skin;
      if (memo) seen = memo.of[link] = new Float64Array(pts.length / 6).fill(far >= limit ? far + T : -Infinity);
      if (far >= limit) return best;
    }
    for (let i = 0, k = 0; i < pts.length; i += 6 * step, k += step) {
      if (seen && seen[k] - T >= best) continue;
      const p = pts[i], q = pts[i + 1], s = pts[i + 2];
      const x = e[0] * p + e[4] * q + e[8] * s + e[12], y = e[1] * p + e[5] * q + e[9] * s + e[13], z = e[2] * p + e[6] * q + e[10] * s + e[14];
      const h = b.distance(x, y, z, Math.max(best + skin, .02) / sure, slack);
      let d = (h > 0 ? h * sure : h) - skin;
      if (slack && d < .002 && h !== 0) d = b.distance(x, y, z, Math.abs(h) * 1.0001 + 1e-6, 0, h) - skin;
      if (seen) seen[k] = d + T;
      if (d < best) { best = d; this.#at(b.x, b.y, b.z, b.nx, b.ny, b.nz); }
    }
    return best;
  }

  #at(px, py, pz, nx, ny, nz) { Object.assign(this, { px, py, pz, nx, ny, nz }); }

  /**
   * Smallest gap of the hand, or of the palm and some fingers, at the given palm pose and angles.
   * `this.where` names the part and `this.away` is the way out of the surface there.
   */
  clearance(palm, deg, { skin = 0, limit = .03, links = 9, step = 1, fingers = FINGERS, seen = null } = {}) {
    let best = limit;
    this.where = '';
    const look = (link, m, name) => {
      const g = this.gap(link, m, limit, skin, step, seen);
      if (g < best) { best = g; this.where = name; this.away.set(this.nx, this.ny, this.nz); }
    };
    look(1, palm, 'palm');
    for (const f of fingers) this.hand.chain(f, deg).forEach((l, k) => { if (k < links) look(CHAINS[f][k], new T.Matrix4().multiplyMatrices(palm, l), f); });
    return best;
  }

  /** Move the palm along `dir` (object space) until something touches, at most `reach`. Backs out first if needed. */
  seat(palm, deg, dir, reach, opt = {}) {
    const m = palm.clone(), at = new T.Vector3().setFromMatrixPosition(palm);
    let s = 0;
    const put = () => m.setPosition(at.x + dir.x * s, at.y + dir.y * s, at.z + dir.z * s);
    for (let i = 0; i < 60; i++) { put(); if (this.clearance(m, deg, opt) > 0) break; s -= .0015; }
    for (let i = 0; i < 40 && s < reach; i++) {
      put();
      const g = this.clearance(m, deg, opt);
      if (g < TOUCH) break;
      s = Math.min(reach, s + Math.max(g * .95, TOUCH));
    }
    put();
    return m;
  }

  /** Open a finger further than its start pose until it is clear of the object, or else as clear as it gets. */
  unclench(finger, palm, start, skin = 0) {
    const chain = CHAINS[finger], a = Array.from(start), m = new T.Matrix4(), ms = [];
    const gap = k => this.gap(chain[k], m.multiplyMatrices(palm, ms[k]), .01, skin), clear = () => { this.hand.chain(finger, a, ms); return chain.every((_, k) => gap(k) > TOUCH); };
    const all = () => { this.hand.chain(finger, a, ms); return Math.min(...chain.map((_, k) => gap(k))); };
    const open = done => {
      start.forEach((x, i) => { a[i] = x; });
      for (const wide of WAYS[finger === 'thumb' ? 0 : 1](chain)) {
        const from = a.slice();
        for (let t = 0; t <= 1.001; t += .1) {
          for (const j in wide) a[j] = from[j] + (wide[j] - from[j]) * t;
          if (done()) return true;
        }
      }
    };
    if (open(clear)) return a;
    let best = a.slice(), most = -Infinity;
    open(() => { const g = all(); if (g > most + 1e-4) { most = g; best = a.slice(); } });
    return best;
  }

  /**
   * The least a finger has to straighten from `deg` so that it sinks no deeper than `deep`: its angles,
   * or null if it is fine as it is or no way is better. Changes smoothly with the palm, so it can be used on the way.
   */
  dodge(finger, palm, deg, skin = 0, deep = 0) {
    const chain = CHAINS[finger], a = Array.from(deg), m = new T.Matrix4(), ms = [], seen = memo(), reach = this.#reach(finger);
    const room = () => { this.hand.chain(finger, a, ms); let g = .004; chain.forEach((j, k) => { g = Math.min(g, this.gap(j, m.multiplyMatrices(palm, ms[k]), g, skin, 2, seen)); }); return g + deep; };
    const now = room();
    if (now > 0) return null;
    let most = now + .002, best = null;
    for (const wide of WAYS[finger === 'thumb' ? 0 : 1](chain)) {
      const from = a.slice(), to = t => {
        const was = chain.map(j => a[j]);
        for (const j in wide) a[j] = from[j] + (wide[j] - from[j]) * t;
        chain.forEach((l, k) => { for (let j = 0; j <= k; j++) seen.travel[l] += Math.abs(a[chain[j]] - was[j]) * D * reach[j][k]; });
        return room();
      };
      let inner = 0, out = 0, g = 0;
      while (out < 1 && (g = to(out = Math.min(1, out + .125))) <= 0) {
        // A finger that only grazes something is not sent right through it, or through the table.
        if (now > -.004 && g < now - .002) return best;
        inner = out;
        if (g > most) { most = g; best = a.slice(); }
      }
      if (g <= 0) continue;
      for (let i = 0; i < 4; i++) { const t = (inner + out) / 2; if (to(t) > 0) out = t; else inner = t; }
      to(out);
      return a;
    }
    return best;
  }

  /**
   * Close one finger from `start` towards `goal`. Writes the result into `deg` and returns the
   * contacts. `skip` begins that far along the way (0 to 1) if the finger is still clear there;
   * `this.first` tells where it first touched.
   */
  close(finger, palm, deg, start, goal, { skin = 0, step = 1, tries = 60, from = 0, skip = 0, grain = .0003 } = {}) {
    const chain = CHAINS[finger], n = chain.length, a = chain.map(j => start[j]), hits = [];
    const span = chain.map((j, k) => goal[j] - a[k]), live = chain.map(() => true);
    const reach = this.#reach(finger);
    const out = deg.slice ? deg.slice() : Array.from(deg), ms = [], m = new T.Matrix4(), rate = new Float64Array(n);
    let seen = memo(), t = 0;
    this.first = 1;
    const move = dt => { t += dt; for (let k = 0; k < n; k++) if (live[k]) a[k] += span[k] * dt; };
    move(skip);
    for (let iter = 0; iter < tries; iter++) {
      chain.forEach((j, k) => { out[j] = a[k]; });
      this.hand.chain(finger, out, ms);
      // How fast each link can move at most, per unit of t, with the joints that still turn.
      for (let k = 0; k < n; k++) { rate[k] = 0; for (let j = 0; j <= k; j++) if (live[j]) rate[k] += Math.abs(span[j]) * D * reach[j][k]; }
      let stop = -1, info = null, dt = 1 - t;
      for (let k = Math.max(from, live.indexOf(true)); k < n; k++) {
        const g = this.gap(chain[k], m.multiplyMatrices(palm, ms[k]), .05, skin, step, seen);
        if (g < TOUCH) { stop = k; info = { finger, link: chain[k], point: new T.Vector3(this.px, this.py, this.pz), normal: new T.Vector3(this.nx, this.ny, this.nz), gap: g }; }
        else if (rate[k] > 1e-6) dt = Math.min(dt, g * .9 / rate[k]);
      }
      if (stop >= 0) {
        // Skipped into the surface: take the whole way instead.
        if (skip && !iter) { skip = 0; t = 0; chain.forEach((j, k) => { a[k] = start[j]; }); seen = memo(); continue; }
        // Everything up to the touching link is held by the object; the rest keeps curling.
        for (let k = 0; k <= stop; k++) live[k] = false;
        hits.push(info);
        this.first = Math.min(this.first, t);
      }
      if (t >= 1 || !live.some(Boolean)) break;
      // As far as no surface point can cross its gap, but at least so that the fastest moves by `grain`.
      dt = Math.min(1 - t, Math.max(dt, grain / Math.max(...rate)));
      for (let k = 0; k < n; k++) seen.travel[chain[k]] += rate[k] * dt;
      move(dt);
    }
    chain.forEach((j, k) => { deg[j] = a[k]; });
    return hits;
  }

  // reach[j][k]: how far the farthest sample of link k can be from joint j.
  #reach(finger) { return (this.levers ??= {})[finger] ??= this.#levers(CHAINS[finger]); }
  #levers(chain) {
    const at = chain.map(j => this.hand.joints[j].at.length()), r = chain.map(j => Math.max(0, ...this.#xs(j)));
    return chain.map((_, j) => chain.map((_, k) => at.slice(j + 1, k + 1).reduce((s, x) => s + x, r[k])));
  }
  *#xs(link) { const p = this.hand.points[link]; for (let i = 0; i < p.length; i += 6) yield Math.hypot(p[i], p[i + 1], p[i + 2]); }

  /**
   * Solve a whole grip. `palm` is the nominal palm pose in object space.
   *   start, goal   23 joint angles; every finger stops where it meets the surface
   *   approach      direction the palm comes in along (object space)
   *   seat          how much further than nominal the palm may go to find the surface
   */
  grip({ palm, start, goal, approach, seat = 0, skin = 0, order = FINGERS }) {
    // Only the palm and knuckles decide how close the hand sits; loose fingers open out of the way.
    const pose = approach ? this.seat(palm, start, approach, seat, { skin, links: 1 }) : palm.clone();
    const deg = Float32Array.from(start), contacts = [], from = Float32Array.from(start);
    for (const f of order) {
      const a = this.unclench(f, pose, start, skin);
      for (const j of CHAINS[f]) from[j] = a[j];
      contacts.push(...this.close(f, pose, deg, a, goal, { skin }));
    }
    return { palm: pose, angles: deg, start: from, contacts };
  }
}
