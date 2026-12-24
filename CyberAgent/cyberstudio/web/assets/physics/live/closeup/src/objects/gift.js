// Gift box: 23.5 cm wide, wrapped in snowflake paper and tied with gold ribbon. +Z faces the viewer.
//
// The bow is cloth. Every loop and tail is a strip of points that keeps its own shape, gives way
// to the fingers and springs back; under load the knot rises and draws the ribbons off the lid.
import * as T from '/assets/salon/three.js';
import { bvhOf } from '../bvh.js';
import { pinchAt, pose } from '../grips.js';
import { hook } from '../studio.js';

const { clamp, degToRad, smoothstep } = T.MathUtils;
const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);
const KNOT = v3(0, .1152, 0);                    // middle of the knot
// Lowest place for the middle of a loose ribbon: just over the paper, or over the flat ribbons on it.
const floor = (x, z) => Math.abs(x) < .0115 || Math.abs(z) < .0115 ? .1110 : .1105;
const STEP = 1 / 120;
const PRESS = { paper: -.0009, bow: -.014 };     // how far a pressing hand goes in: a little on the box, a lot on the loops

// The carton under the paper stops fingers that push the loops down.
const CARTON = {
  distance(x, y, z) {
    const c = [clamp(x, -.1124, .1124), clamp(y, .0035, .1065), clamp(z, -.0745, .0745)], d = [x - c[0], y - c[1], z - c[2]], r = .0034;
    let l = Math.hypot(...d);
    if (l < 1e-9) {                              // inside: out through the nearest face
      const room = [.1124 - Math.abs(x), Math.min(y - .0035, .1065 - y), .0745 - Math.abs(z)], k = room.indexOf(Math.min(...room));
      d[k] = k === 1 ? (y > .055 ? 1 : -1) : Math.sign([x, y, z][k]) || 1; l = -room[k];
      Object.assign(this, { nx: d[0], ny: d[1], nz: d[2], x, y, z });
      return l - r;
    }
    Object.assign(this, { nx: d[0] / l, ny: d[1] / l, nz: d[2] / l, x: c[0] + d[0] / l * r, y: c[1] + d[1] / l * r, z: c[2] + d[2] / l * r });
    return l - r;
  },
};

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
    const e = m.elements;
    this.a.copy(this.cap.a).applyMatrix4(m); this.d.copy(this.cap.b).applyMatrix4(m).sub(this.a);
    this.k = 1 / Math.max(this.d.lengthSq(), 1e-9); this.r = this.cap.r + .006;
    DIRS.forEach((d, i) => {
      const x = e[0] * d.x + e[4] * d.y + e[8] * d.z, y = e[1] * d.x + e[5] * d.y + e[9] * d.z, z = e[2] * d.x + e[6] * d.y + e[10] * d.z;
      this.at.set([x, y, z, this.planes[i] + x * e[12] + y * e[13] + z * e[14]], 4 * i);
    });
    const tip = this.a.clone().add(this.d), far = tip.distanceTo(this.was);
    this.was.copy(tip);
    return far;
  }
  near(at, r) { return at.distanceTo(v3().copy(this.d).multiplyScalar(clamp(v3().copy(at).sub(this.a).dot(this.d) * this.k, 0, 1)).add(this.a)) < r + this.r; }
}

// ---------------------------------------------------------------- one strip of ribbon

class Strip {
  /** `mesh` carries its rest lattice, three points across and `rows` along, from tools/export/gift.py. */
  constructor(mesh) {
    const { rows, length, lattice } = mesh.userData, n = rows * 3;
    this.mesh = mesh; this.rows = rows; this.loop = mesh.name.startsWith('Loop');
    this.rest = Float32Array.from(lattice);
    this.p = this.rest.slice(); this.q = this.rest.slice(); this.goal = this.rest.slice();
    this.v = new Float32Array(n * 3);
    this.tied = new Float32Array(n);             // 1 where the knot holds it
    this.fast = new Float32Array(n);             // the same with what the fingers hold
    for (let i = 0; i < n; i++) { const r = Math.floor(i / 3); if (r < 2 || (this.loop && r > rows - 3)) this.tied[i] = 1; }
    this.fast.set(this.tied);
    // Threads along, across and on the bias. A ribbon does not stretch, but it buckles easily.
    const link = [], add = (a, b, pull, push) => link.push([3 * a, 3 * b, this.#gap(a, b), pull, push]);
    for (let r = 0; r < rows; r++) for (let c = 0; c < 3; c++) {
      const i = 3 * r + c;
      if (r + 1 < rows) add(i, i + 3, 1, .5);
      if (r + 2 < rows) add(i, i + 6, 0, .2);
      if (c < 2) add(i, i + 1, 1, .8);
      if (c === 0) add(i, i + 2, 1, .1);
      if (r + 1 < rows && c < 2) { add(i, i + 4, .35, .25); add(i + 1, i + 3, .35, .25); }
    }
    this.links = link;
    if (this.loop) this.#fold();
    this.#skin(length);
  }
  #gap(a, b) { const p = this.rest; return Math.hypot(p[3 * a] - p[3 * b], p[3 * a + 1] - p[3 * b + 1], p[3 * a + 2] - p[3 * b + 2]); }
  point(r, c, from = this.rest) { return v3().fromArray(from, 9 * r + 3 * c); }

  // How a loop goes when a hand gathers the bow: turned towards its side, folded up, flattened.
  #fold() {
    const n = this.rows - 1, c = [0, 1, n - 1, n].reduce((s, r) => s.add(this.point(r, 1)), v3()).multiplyScalar(.25);
    const d = this.point(n / 2, 1).sub(c).normalize(), across = this.point(n / 2, 2).sub(this.point(n / 2, 0)).normalize();
    const back = /_B/.test(this.mesh.name), side = Math.sign(c.x);
    this.root = c; this.thick = v3().crossVectors(d, across).normalize();
    this.head = Math.atan2(-d.z, d.x * side);                     // from the box's long axis towards the back
    this.turn = degToRad(back ? 24 : 8) - this.head;
    this.up = degToRad(back ? 80 : 60) - Math.asin(d.y);
    this.side = side;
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
  /** Write the bent shape into the mesh. */
  show() {
    this.#frames(this.p);
    const g = this.mesh.geometry, P = g.attributes.position, N = g.attributes.normal, p = P.array, m = N.array, { own: o, frame: f, spot } = this;
    for (let i = 0, n = P.count; i < n; i++) {
      const j = 12 * spot[i], k = 6 * i, a = o[k], b = o[k + 1], c = o[k + 2], x = o[k + 3], y = o[k + 4], z = o[k + 5];
      p[3 * i] = f[j] + a * f[j + 3] + b * f[j + 6] + c * f[j + 9]; p[3 * i + 1] = f[j + 1] + a * f[j + 4] + b * f[j + 7] + c * f[j + 10]; p[3 * i + 2] = f[j + 2] + a * f[j + 5] + b * f[j + 8] + c * f[j + 11];
      m[3 * i] = x * f[j + 3] + y * f[j + 6] + z * f[j + 9]; m[3 * i + 1] = x * f[j + 4] + y * f[j + 7] + z * f[j + 10]; m[3 * i + 2] = x * f[j + 5] + y * f[j + 8] + z * f[j + 11];
    }
    P.needsUpdate = N.needsUpdate = true;
  }

  /** Advance by h seconds. `keep`: how strongly it holds its shape (1/s2); `pull`: an acceleration. */
  step(h, keep, drag, pull, links, core) {
    const { p, q, v, goal, fast, links: threads } = this, n = fast.length, fade = Math.exp(-drag * h);
    for (let i = 0; i < n; i++) {
      const f = fast[i];
      for (let j = 3 * i, k = 0; k < 3; j++, k++) {
        q[j] = p[j];
        if (f >= 1) { p[j] = goal[j]; v[j] = 0; continue; }
        v[j] = clamp((v[j] + h * (keep * (goal[j] - p[j]) + pull[k])) * fade, -1.6, 1.6);
        p[j] += h * v[j];
        if (f) p[j] += (goal[j] - p[j]) * f;
      }
    }
    for (let pass = 0; pass < 6; pass++) {
      for (const [i, j, rest, pullK, pushK] of threads) {
        const x = p[j] - p[i], y = p[j + 1] - p[i + 1], z = p[j + 2] - p[i + 2], d = Math.sqrt(x * x + y * y + z * z) || 1e-9;
        const wa = 1 - fast[i / 3], wb = 1 - fast[j / 3], w = wa + wb;
        if (w < 1e-3) continue;
        const f = (d - rest) / d / Math.max(w, .3) * (d > rest ? pullK : pushK);
        p[i] += x * f * wa; p[i + 1] += y * f * wa; p[i + 2] += z * f * wa;
        p[j] -= x * f * wb; p[j + 1] -= y * f * wb; p[j + 2] -= z * f * wb;
      }
      if (pass > 1) this.#clear(links, core);
    }
    for (let i = 0; i < n; i++) if (fast[i] < 1) for (let k = 0; k < 3; k++) v[3 * i + k] = (p[3 * i + k] - q[3 * i + k]) / h;
  }
  // Out of the knot, off the lid, and last of all out of the fingers.
  #clear(links, core) {
    const { p, fast, rows } = this;
    for (let i = 0; i < fast.length; i++) {
      if (fast[i] >= 1) continue;
      const j = 3 * i, r = Math.floor(i / 3);
      if (r > 3 && (!this.loop || r < rows - 4)) {
        const x = p[j] - core.x, y = p[j + 1] - core.y, z = p[j + 2] - core.z, d = Math.sqrt(x * x + y * y + z * z), R = .0088;
        if (d < R) { const f = R / (d || 1e-9) - 1; p[j] += x * f; p[j + 1] += y * f; p[j + 2] += z * f; }
      }
      const low = floor(p[j], p[j + 2]);
      if (p[j + 1] < low) p[j + 1] = low;
      for (const l of links) {
        const x = p[j] - l.a.x, y = p[j + 1] - l.a.y, z = p[j + 2] - l.a.z, t = clamp((x * l.d.x + y * l.d.y + z * l.d.z) * l.k, 0, 1);
        const ex = x - l.d.x * t, ey = y - l.d.y * t, ez = z - l.d.z * t, d2 = ex * ex + ey * ey + ez * ez;
        if (d2 >= l.r * l.r) continue;
        if (l.palm) { const d = Math.sqrt(d2) || 1e-9, R = l.r - .006; if (d < R) { const f = R / d - 1; p[j] += ex * f; p[j + 1] += ey * f; p[j + 2] += ez * f; } continue; }
        const a = l.at;
        let best = -1, k = 0;
        for (let m = 0; m < a.length; m += 4) {
          const d = a[m] * p[j] + a[m + 1] * p[j + 1] + a[m + 2] * p[j + 2] - a[m + 3];
          if (d > best) { best = d; k = m; if (d > .0007) break; }
        }
        const push = .0007 - best;
        if (push > 0) { p[j] += a[k] * push; p[j + 1] += a[k + 1] * push; p[j + 2] += a[k + 2] * push; }
      }
    }
  }
}

// ---------------------------------------------------------------- the whole bow

const SPARE = new T.Matrix4(), Y = v3(0, 1), SOLID = [CARTON], TIPS = [6, 10, 14, 18, 22];

class Bow {
  constructor(root) {
    this.strips = [];
    // Where each finger tip sinks into the paper and how deep, and which way is out there.
    this.dimple = TIPS.map(() => new T.Vector4(9, 9, 9, 0)); this.out = TIPS.map(() => v3(0, 1));
    root.traverse(o => { if (o.isMesh && o.userData.lattice) this.strips.push(new Strip(o)); });
    this.knot = root.getObjectByName('Knot');
    this.lift = v3(); this.rise = v3();          // how far the knot is off its place, and its speed
    this.turn = v3(); this.spin = v3();          // the same for its rotation, as a rotation vector
    this.crush = 0; this.nip = 0;                // how far the bow is gathered; how firmly one loop is pinched
    this.pull = [0, 0, 0]; this.was = v3(); this.speed = v3(); this.force = 0;
    this.quiet = 0; this.asleep = true;
    this.#bands(root.getObjectByName('Bands'));
    // A stroking hand feels the bow. A gripping one goes through its rest shape, because the
    // ribbon itself moves out of the way.
    root.updateMatrixWorld(true);
    this.all = bvhOf(root);
  }

  // The flat ribbons on the lid, from the corner of the box up to the knot.
  #bands(mesh) {
    const g = mesh.geometry, P = g.attributes.position, N = g.attributes.normal, use = [];
    for (let i = 0; i < P.count; i++) {
      const x = P.getX(i), y = P.getY(i), z = P.getZ(i);
      if (y < .1) continue;
      const along = Math.abs(x) > Math.abs(z), r = Math.abs(along ? x : z), end = along ? .1125 : .075, len = end - .007;
      const u = clamp((end - r) / len, 0, 1), e = .12, w = (u < e ? u * u / (2 * e) : u - e / 2) / (1 - e / 2);
      if (w > 0) use.push([3 * i, w, u < 1 ? (u < e ? u / e : 1) / (1 - e / 2) / len * -Math.sign(along ? x : z) : 0, along ? 0 : 2]);
    }
    P.setUsage(T.DynamicDrawUsage); N.setUsage(T.DynamicDrawUsage);
    mesh.frustumCulled = false;
    this.band = { P, N, p0: P.array.slice(), n0: N.array.slice(), use };
  }
  #tent() {
    const { P, N, p0, n0, use } = this.band, { x, y, z } = this.lift, p = P.array, n = N.array;
    for (const [j, w, slope, k] of use) {
      p[j] = p0[j] + x * w; p[j + 1] = p0[j + 1] + y * w; p[j + 2] = p0[j + 2] + z * w;
      n[j] = n0[j]; n[j + 1] = n0[j + 1]; n[j + 2] = n0[j + 2];
      n[j + k] -= slope * y * n0[j + 1];
      const l = 1 / Math.hypot(n[j], n[j + 1], n[j + 2]);
      n[j] *= l; n[j + 1] *= l; n[j + 2] *= l;
    }
    P.needsUpdate = N.needsUpdate = true;
  }

  // Under a pinch the ribbon folds into a pleat between the finger pads.
  #pleat(s, nip) {
    const { row, axis } = nip;
    return [row - 1, row, row + 1].flatMap(r => {
      const c = s.point(r, 1), along = s.point(r + 1, 1).sub(s.point(r - 1, 1)).normalize(), a = v3(...axis), n = v3();
      a.addScaledVector(along, -a.dot(along)).normalize(); n.crossVectors(a, along); if (n.y < 0) n.negate();
      const way = Math.sign(s.point(r, 2).sub(s.point(r, 0)).dot(a));
      return [-1, 0, 1].map(k => ({ i: 3 * r + 1 + k, at: k ? c.clone().addScaledVector(a, .0019 * k * way).addScaledVector(n, -.0040) : c.clone().addScaledVector(n, .0042) }));
    });
  }

  update(dt, play) {
    if (dt <= 0) return !this.asleep;
    const { item } = play, solid = play.mode === 'touch' ? this.all : this.hard ?? item.bvh;
    this.hard ??= item.bvh;
    if (item.bvh !== solid) item.bvh = item.contact.bvh = solid;
    const giving = this.#press(dt, play);
    const { state } = play, g = play.grip?.g, inv = play.world.clone().invert(), held = state === 'hold';
    const l0 = this.lift.clone(), a0 = this.turn.clone(), c0 = this.crush, n0 = this.nip;
    // How far the hand has moved within the box's frame since it took hold.
    const hand = held ? inv.clone().multiply(play.palm).multiply(play.grip.lifted.palm.clone().invert()) : null;
    const nip = g?.nip && this.strips.find(s => s.mesh.name === g.nip.strip);

    // The knot goes with the hand, or is drawn after it by the loop; let go, it drops back and shivers.
    if (hand && !nip) {
      const q = new T.Quaternion().setFromRotationMatrix(hand);
      this.#knotTo(KNOT.clone().applyMatrix4(hand).sub(KNOT), v3(q.x, q.y, q.z).multiplyScalar(2), dt);
    } else if (hand) {
      const from = nip.point(0, 1), to = nip.point(g.nip.row, 1).applyMatrix4(hand).sub(from), far = to.length();
      this.#knotTo(to.multiplyScalar(Math.max(0, far - g.nip.slack) / far), v3(), dt);
    } else for (let i = 0; i < 4; i++) {
      const h = dt / 4;
      this.rise.addScaledVector(this.lift, -1500 * h).multiplyScalar(Math.exp(-22 * h)); this.lift.addScaledVector(this.rise, h);
      this.spin.addScaledVector(this.turn, -1500 * h).multiplyScalar(Math.exp(-22 * h)); this.turn.addScaledVector(this.spin, h);
      if (this.lift.y < 0) { this.lift.y = 0; this.rise.y *= -.2; }
    }
    if (!hand && this.lift.length() < 2e-5 && this.rise.length() < 2e-3) { this.lift.set(0, 0, 0); this.rise.set(0, 0, 0); }
    if (!hand && this.turn.length() < 1e-3 && this.spin.length() < .02) { this.turn.set(0, 0, 0); this.spin.set(0, 0, 0); }

    // Fingers closing, and letting go.
    const shut = state === 'reach' ? smoothstep(play.t, nip ? .3 : .15, nip ? .68 : .52) : held ? 1 : 0, off = Math.exp(-dt * 17);
    this.crush = nip || !g || !shut ? this.crush * off : Math.max(shut, this.crush * off);
    if (nip && shut) { this.nip = Math.max(shut, this.nip * off); this.nipped = { s: nip, pins: this.#pleat(nip, g.nip) }; } else this.nip *= Math.exp(-dt * 30);
    if (this.crush < .002) this.crush = 0;
    if (this.nip < .02) this.nip = 0;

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
    let stir = this.lift.distanceTo(l0) + this.turn.distanceTo(a0) * .03 + Math.abs(this.crush - c0) * .03 + Math.abs(this.nip - n0) * .01;
    const links = this.links.filter(l => { const far = l.move(inv, SPARE), on = l.near(KNOT, .07); if (on) stir = Math.max(stir, far); return on; });
    if (this.asleep && stir < 6e-5 && Math.abs(force - this.force) < .12) return giving;
    this.asleep = false; this.force = force;

    const spin = new T.Quaternion(), th = this.turn.length(), n = Math.max(1, Math.round(dt / STEP)), h = dt / n, core = KNOT.clone().add(this.lift);
    if (th > 1e-6) spin.setFromAxisAngle(v3().copy(this.turn).divideScalar(th), th);
    let most = 0;
    for (const s of this.strips) {
      this.#goal(s, spin, hand);
      for (let i = 0; i < n; i++) s.step(h, 1100, 22, this.pull, links, core);
      for (let i = 0; i < s.v.length; i++) most = Math.max(most, Math.abs(s.v[i]));
      s.show();
    }
    if (this.lift.distanceTo(l0) > 0) this.#tent();
    this.knot.quaternion.copy(spin); this.knot.position.copy(KNOT).applyQuaternion(spin).negate().add(core);
    this.knot.updateMatrixWorld(true);
    this.quiet = most < .005 && stir < 6e-5 ? this.quiet + 1 : 0;
    if (this.quiet > 6) { this.asleep = true; for (const s of this.strips) s.v.fill(0); }
    return giving || !this.asleep;
  }

  // Stroking and pressing: the paper gives a little under each finger tip, the loops a lot.
  // Returns whether the paper is still moving.
  #press(dt, play) {
    const { item, world } = play, { contact, spec } = item, on = play.mode === 'touch', inv = SPARE.copy(world).invert();
    if (on) {
      const p = play.depth?.clone().applyMatrix4(inv), bow = p ? smoothstep(p.y, .1125, .117) * (1 - smoothstep(Math.hypot(p.x, p.z), .05, .062)) : 0;
      this.over = T.MathUtils.damp(this.over ?? 0, bow, 12, dt);
      spec.soft.press = T.MathUtils.lerp(PRESS.paper, PRESS.bow, this.over);
      contact.solids = SOLID;
    } else if (contact.solids === SOLID) contact.solids = null;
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
  #goal(s, spin, hand) {
    const { rest, goal, rows, tied, fast } = s, c = this.crush, p = v3(), yaw = new T.Quaternion(), tip = new T.Quaternion(), axis = v3();
    fast.set(tied);
    for (let r = 0; r < rows; r++) {
      const w = c && s.loop ? c * smoothstep(Math.min(r, rows - 1 - r), .5, 4.5) : 0;
      if (w) {
        yaw.setFromAxisAngle(Y, s.turn * w * s.side);
        const to = s.head + s.turn * w;
        axis.set(Math.sin(to), 0, s.side * Math.cos(to));       // level, across the way the loop now points
        tip.setFromAxisAngle(axis, s.up * w);
      }
      for (let k = 0; k < 3; k++) {
        const i = 3 * r + k;
        p.fromArray(rest, 3 * i);
        if (w) { p.sub(s.root); p.addScaledVector(s.thick, -.4 * w * p.dot(s.thick)).applyQuaternion(yaw).applyQuaternion(tip).add(s.root); }
        const drop = s.loop ? 1 : 1 - .4 * (r / (rows - 1)) ** 1.5;     // the tails' ends stay behind
        p.sub(KNOT).applyQuaternion(spin).add(KNOT).addScaledVector(this.lift, drop).toArray(goal, 3 * i);
      }
    }
    if (this.nip && this.nipped?.s === s) for (const { i, at } of this.nipped.pins) {
      const w = this.nip;
      p.copy(at); if (hand) p.applyMatrix4(hand); else p.add(this.lift);
      for (let k = 0; k < 3; k++) goal[3 * i + k] += (p.getComponent(k) - goal[3 * i + k]) * w;
      fast[i] = Math.max(fast[i], w > .995 ? 1 : w * w * .6);
    }
  }
}

// ---------------------------------------------------------------- materials

// Satin: its threads run along the ribbon, so a highlight spreads across it and stays crisp along
// it. Averages the reflections of normals leaning to both sides.
const satin = hook('gift-satin', s => {
  s.fragmentShader = s.fragmentShader.replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
    #if defined( USE_ENVMAP ) && defined( RE_IndirectSpecular )
    {
      vec3 sum = vec3(0.);
      float all = 0., tight = material.roughness * .72;
      for (int i = -2; i <= 2; i++) {
        float lean = float(i) * .2, w = exp(-lean * lean * 7.);
        vec3 n = normalize(geometryNormal + tbn[ 0 ] * lean);
        sum += w * (open * getIBLRadiance(geometryViewDir, n, tight) + softboxes(geometryViewDir, n, tight, lit[ 0 ], lit[ 1 ]));
        all += w;
      }
      radiance = sum / all;
    }
    #endif`);
});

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

// ---------------------------------------------------------------- the object

const LOOP = [-.0173, .1372, -.0182], ACROSS = [.92, 0, -.36];   // top of the back loop on the viewer's left

export default {
  key: 'gift', name: 'Gift box', thumb: { yaw: .45, pitch: .45, room: 1 }, url: 'assets/objects/gift.glb',
  tips: {
    hold: 'Lifts the box by its bow. The loops close and the ribbon draws tight.',
    pinch: 'Pinches one loop into a pleat, and the whole box swings from it.',
    touch: 'Strokes the paper and rises over the ribbon. Press the bow and it springs back.',
  },
  mass: .35, scale: .17, snap: .035,
  view: { yaw: .32, pitch: .31, dist: .8, target: [0, .09, 0] },
  lifted: { yaw: .3, pitch: .16, dist: 1.02, target: [0, .2, 0] },
  body: { com: [0, .055, 0] },
  collide: m => !m.userData.lattice,
  soft: { touch: .0004, press: PRESS.paper, grip: -.0008 },
  stroke: { tilt: 14, smooth: .02 },
  grips: [
    // The loops are swept together from both sides and held between the thumb and the other fingers.
    {
      mode: 'hold', at: [0, .131, -.008], hover: .032, lift: .1, hz: 1.4, damp: .4, hinge: { axis: [0, 0, 1], free: 1, drag: 2.6 }, approach: [0, -1, 0],
      palm: { pos: [-.0998, .1961, -.041], fingers: [.955, .036, .295], palm: [.071, -.991, -.109] },
      start: pose({ wrist: [0, -18], thumb: [-90, 3, -58, -14, 18], index: [-27, 8, 6, -3], middle: [-31, 3, 7, -4], ring: [-30, 1, 7, -4], little: [-26, -2, 8, -5] }),
      goal: pose({ wrist: [0, -18], thumb: [-90, 3, 0, -11, 24], index: [-37, 2.4, 56, -20], middle: [-43, -2, 60, -26], ring: [-42, 1, 59, -23], little: [-42, -.5, 60, -27] }),
      gather: { base: [0, .131, -.008], axis: [1, 0, 0], height: 0, stretch: .016 },
      bars: [[[0, .131, -.016], [0, .131, .010], .006]],     // as long as the gathered ribbon really is
    },
    // One loop folded into a pleat between thumb and forefinger; the box hangs from it.
    pinchAt({
      at: LOOP, axis: ACROSS, dir: [.05, -1, .12], width: .0045, wrist: [0, -18], hz: .6, damp: .3, lift: .1, hinge: { axis: [0, 0, 1], free: 1, drag: 1.3 },
      others: { middle: [-20, -2, 40, -20], ring: [-14, -4, 38, -18], little: [-8, -8, 36, -16] },
      gather: { base: LOOP, up: [.69, 0, .725], axis: [1, 0, 0], height: 0, stretch: .026 },
      nip: { strip: 'Loop_BL', row: 8, axis: ACROSS, slack: .029 },
      bars: [[[-.0158, .1369, -.0145], [-.0188, .1375, -.0219], .0024]],
    }),
  ],
  finish(m) {
    if (m.normalMap) m.normalMap.anisotropy = 8;
    if (m.name === 'Paper') {
      // Thin gloss over the print; the creases show in it.
      m.map.anisotropy = 8;
      m.normalScale.multiplyScalar(1.6);
      m.roughness = .55; m.clearcoat = .32; m.clearcoatRoughness = .34;
      m.clearcoatNormalMap = m.normalMap; m.clearcoatNormalScale.copy(m.normalScale);
    }
    if (m.name === 'Ribbon') { m.sheen = .3; m.sheenRoughness = .5; m.sheenColor = new T.Color(.75, .5, .18); }
  },
  build({ root }) {
    const bow = new Bow(root), hooks = new Map();
    root.traverse(o => {
      if (!o.isMesh) return;
      const flat = o.name === 'Paper' || o.name === 'Bands';
      hooks.set(o, [...(o.material.name === 'Ribbon' ? [satin] : []), ...(flat ? [dimples(bow)] : [])]);
      // Shadows need the real mesh: a simplified one pokes out of anything as thin as ribbon.
      o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };
    });
    return { bow, hooks, update: (dt, play) => bow.update(dt, play) };
  },
};
