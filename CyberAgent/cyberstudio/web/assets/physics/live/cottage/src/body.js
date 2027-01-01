// One rigid body over a floor at y = 0, either held at a grip point or free.
// Held: the grip point follows the hand and a spring keeps the orientation, so a big
// object sags and swings about the fingers. Free: it falls, bounces and is nudged back
// towards the way it normally stands.
import * as T from '../vendor/three/three.module.js';

const H = 1 / 240, G = 9.81;
const V = () => new T.Vector3();
const t1 = V(), t2 = V(), t3 = V(), r = V(), w = V(), qi = new T.Quaternion(), dq = new T.Quaternion(), K = new T.Matrix3();

export class Body {
  /**
   * points: xyz triples of the object's surface, object frame. mass in kg.
   * steady: for tall light things on a wide foot, which this solver would keep trembling. They
   * touch the floor at twelve points, all as low as the lowest, and end the last bit of rocking as a damped spring.
   */
  constructor(points, mass, { com = null, bounce = .22, friction = .55, upright = 5, steady = false } = {}) {
    const box = new T.Box3();
    for (let i = 0; i < points.length; i += 3) box.expandByPoint(t1.set(points[i], points[i + 1], points[i + 2]));
    const s = box.getSize(V());
    this.com = com ? new T.Vector3(...com) : box.getCenter(V());
    this.mass = mass;
    this.inertia = new T.Vector3(s.y * s.y + s.z * s.z, s.x * s.x + s.z * s.z, s.x * s.x + s.y * s.y).multiplyScalar(mass / 12);
    this.size = s;
    this.hull = Body.#extremes(points, this.com);
    if (steady) {
      const low = Math.min(...this.hull.map(p => p.y)), foot = this.hull.filter(p => p.y < low + 1e-3), far = i => (a, b) => ((b.x - a.x) * Math.cos(i * Math.PI / 6) + (b.z - a.z) * Math.sin(i * Math.PI / 6) > 0 ? b : a);
      this.hull = [...[...new Set(Array.from({ length: 12 }, (_, i) => foot.reduce(far(i))))].map(p => p.clone().setY(low)), ...this.hull.filter(p => p.y > low + .004)];
    }
    Object.assign(this, { bounce, friction, upright, steady });
    this.x = V(); this.v = V(); this.w = V();
    this.q = new T.Quaternion(); this.rest = new T.Quaternion();
    this.hold = null;
    this.asleep = true;
  }

  // Farthest surface points in many directions stand in for the convex hull.
  static #extremes(p, com) {
    const dirs = [], out = new Map();
    for (let i = 0; i < 90; i++) {
      const y = 1 - 2 * (i + .5) / 90, q = Math.sqrt(1 - y * y), a = i * 2.39996323;
      dirs.push(q * Math.cos(a), y, q * Math.sin(a));
    }
    for (let i = 0; i < 24; i++) { const a = i / 24 * Math.PI * 2; dirs.push(.35 * Math.cos(a), -1, .35 * Math.sin(a), .06 * Math.cos(a), -1, .06 * Math.sin(a)); }
    const best = new Float32Array(dirs.length / 3).fill(-Infinity), at = new Int32Array(best.length), stride = Math.max(1, Math.floor(p.length / 3 / 30000)) * 3;
    for (let i = 0; i < p.length; i += stride) for (let d = 0, k = 0; k < best.length; k++, d += 3) {
      const s = p[i] * dirs[d] + p[i + 1] * dirs[d + 1] + p[i + 2] * dirs[d + 2];
      if (s > best[k]) { best[k] = s; at[k] = i; }
    }
    let low = 0;
    for (let i = 3; i < p.length; i += 3) if (p[i + 1] < p[low + 1]) low = i;
    for (const i of [low, ...at]) out.set(i, new T.Vector3(p[i], p[i + 1], p[i + 2]).sub(com));
    return [...out.values()];
  }

  /** Stand the object on the floor at (x, z) in orientation q. */
  stand(q, x = 0, z = 0) {
    this.q.copy(q); this.rest.copy(q);
    this.v.set(0, 0, 0); this.w.set(0, 0, 0);
    this.x.set(x, 0, z);
    this.x.y = -this.lowest();
    // x is the centre of mass; keep the object's own origin over (x, z).
    t1.copy(this.com).applyQuaternion(q);
    this.x.x += t1.x; this.x.z += t1.z;
    this.asleep = true;
    this.hold = null;
  }
  /** Put it where a matrix says, at rest: a piece that lies or stands on something else. */
  put(m) {
    m.decompose(t2, this.q, t3);
    this.rest.copy(this.q);
    this.x.copy(this.com).applyQuaternion(this.q).add(t2);
    this.x0 = this.x.clone();
    this.v.set(0, 0, 0); this.w.set(0, 0, 0);
    this.asleep = true;
    this.hold = null;
  }
  lowest() { let m = Infinity; for (const h of this.hull) m = Math.min(m, this.x.y + t1.copy(h).applyQuaternion(this.q).y); return m; }

  matrix(out) {
    t1.copy(this.com).applyQuaternion(this.q);
    return out.compose(t2.copy(this.x).sub(t1), this.q, t3.set(1, 1, 1));
  }

  #invI(v, out) {
    qi.copy(this.q).conjugate();
    out.copy(v).applyQuaternion(qi);
    out.set(out.x / this.inertia.x, out.y / this.inertia.y, out.z / this.inertia.z);
    return out.applyQuaternion(this.q);
  }
  #push(at, impulse) {
    this.v.addScaledVector(impulse, 1 / this.mass);
    this.w.add(this.#invI(t3.crossVectors(at, impulse), t3));
  }

  /**
   * hold = { grip: object-space point, goal: world point, turn: world quaternion,
   *          hz, damp: orientation spring, pull: how fast the grip follows (1/s),
   *          hinge: optional { axis: object-space unit vector, free: 0..1 } }
   */
  step(dt) {
    if (this.hold || this.asleep) this.rock = null;
    if (this.asleep && !this.hold) return;
    if (this.hold && this.#hangs(dt)) return;
    if (this.steady && !this.hold && this.#settles(dt)) return;
    this.left = Math.min((this.left ?? 0) + dt, .06);
    while (this.left >= H) { this.left -= H; this.#sub(); }
  }

  // On its foot, all but upright and slow: from here on it is a damped spring about the foot.
  #settles(dt) {
    const up = t1.set(0, 1, 0);
    if (!this.rock) {
      if (!this.landed) return false;
      const k = Math.exp(-dt * 2.5);
      this.v.multiplyScalar(k); this.w.multiplyScalar(k);
      const lean = t2.copy(up).applyQuaternion(qi.copy(this.rest).conjugate()).applyQuaternion(this.q);
      if (lean.y < .9993 || this.v.length() > .35 || this.w.length() > .35) return false;
      this.rock = {
        q: new T.Quaternion().setFromUnitVectors(lean, up).multiply(this.q), base: V().copy(this.com).applyQuaternion(this.q).negate().add(this.x),
        a: V().crossVectors(up, lean), w: this.w.clone().setY(0), v: this.v.clone().sub(V().crossVectors(this.w, V().copy(this.com).applyQuaternion(this.q))).setY(0),
      };
    }
    const s = this.rock, f = 13, n = 4, h = dt / n;
    for (let i = 0; i < n; i++) { s.w.addScaledVector(s.a, -f * f * h).multiplyScalar(1 / (1 + 2 * f * h)); s.a.addScaledVector(s.w, h); }
    s.v.multiplyScalar(Math.exp(-dt * 14)); s.base.addScaledVector(s.v, dt);
    const done = s.a.length() < 2e-5 && s.w.length() < 1e-3 && s.v.length() < 1e-3, a = done ? 0 : s.a.length();
    this.q.setFromAxisAngle(a > 1e-9 ? t3.copy(s.a).normalize() : t1.set(0, 1, 0), a).multiply(s.q);
    this.x.copy(this.com).applyQuaternion(this.q).add(s.base);
    this.x.y -= this.lowest();
    this.v.set(0, 0, 0); this.w.set(0, 0, 0);
    if (done) { this.rock = null; this.asleep = true; }
    return true;
  }

  /** How it ends up once it hangs quietly from the hand: `q` its turn, `centre` the way from the grip to its centre. */
  quiet() {
    const s = this.hold, q = s.turn.clone(), centre = V().copy(this.com).sub(s.grip).applyQuaternion(q), l = centre.length(), aside = Math.hypot(centre.x, centre.z);
    if (aside < 1e-4) return { q, centre };
    // It sags about this axis until the spring of the grip carries its weight.
    const axis = V().set(centre.z / aside, 0, -centre.x / aside).applyQuaternion(qi.copy(q).conjugate()), free = s.hinge ? s.hinge.free * axis.dot(s.hinge.axis) ** 2 : 0;
    const weight = this.mass * G * l / (axis.multiply(axis).dot(this.inertia) + this.mass * l * l), was = centre.clone().divideScalar(l);
    centre.copy(was).multiplyScalar((2 * Math.PI * s.hz) ** 2 * (1 - free)).y -= weight;
    centre.normalize();
    q.premultiply(qi.setFromUnitVectors(was, centre));
    centre.multiplyScalar(l);
    return { q, centre };
  }

  // Held in one place and all but still: stop there, so the picture can refine.
  #hangs(dt) {
    const s = this.hold, a = this.last ??= { goal: V(), grip: V(), turn: new T.Quaternion() };
    const same = a.goal.distanceTo(s.goal) + a.grip.distanceTo(s.grip) < 2e-6 && Math.abs(a.turn.dot(s.turn)) > 1 - 1e-11;
    a.goal.copy(s.goal); a.grip.copy(s.grip); a.turn.copy(s.turn);
    this.still = same && this.v.length() < .004 && this.w.length() < .02 ? (this.still ?? 0) + dt : 0;
    if (this.still < .4) return false;
    this.v.set(0, 0, 0); this.w.set(0, 0, 0);
    return true;
  }

  #sub() {
    const h = H, s = this.hold;
    this.v.y -= G * h;
    if (s) {
      // Orientation spring, scaled by the inertia felt at the grip.
      r.copy(s.grip).sub(this.com).applyQuaternion(this.q);
      dq.copy(s.turn);
      if (s.hinge) {
        // The goal turns with the object about the hinge, so only the tilt away from it is corrected.
        const a = s.hinge.axis;
        qi.copy(s.turn).conjugate().multiply(this.q);
        dq.multiply(qi.setFromAxisAngle(a, 2 * Math.atan2(qi.x * a.x + qi.y * a.y + qi.z * a.z, qi.w) * s.hinge.free));
      }
      dq.multiply(qi.copy(this.q).conjugate());
      if (dq.w < 0) { dq.x *= -1; dq.y *= -1; dq.z *= -1; dq.w *= -1; }
      const a = 2 * Math.acos(Math.min(1, dq.w)), n = Math.hypot(dq.x, dq.y, dq.z) || 1, f = 2 * Math.PI * s.hz;
      t1.set(dq.x, dq.y, dq.z).multiplyScalar(a / n * f * f).addScaledVector(this.w, -2 * s.damp * f);
      if (s.hinge) {
        w.copy(s.hinge.axis).applyQuaternion(this.q);
        const along = t1.dot(w), spin = this.w.dot(w);
        t1.addScaledVector(w, -along * s.hinge.free - spin * (s.hinge.drag ?? 1.2) * s.hinge.free);
      }
      // Friction in the grip: small swings die out instead of ringing on.
      t1.addScaledVector(this.w, -5 * (1 - T.MathUtils.smoothstep(this.w.length(), .05, .5)));
      // The torque that turns the object about the grip at this rate, whatever its shape.
      t2.copy(t1).multiplyScalar(r.lengthSq()).addScaledVector(r, -r.dot(t1)).multiplyScalar(this.mass);
      t1.applyQuaternion(qi.copy(this.q).conjugate()).multiply(this.inertia).applyQuaternion(this.q).add(t2).multiplyScalar(h);
      this.w.add(this.#invI(t1, t2));
      // Grip point velocity.
      t1.copy(s.grip).sub(this.com).applyQuaternion(this.q).add(this.x);
      w.copy(s.goal).sub(t1).multiplyScalar(s.pull);
      const top = s.speed ?? 2.5; if (w.length() > top) w.setLength(top);
      s.vel ??= V();
      s.vel.lerp(w, 1 - Math.exp(-h * (s.pull * 2.2)));
    } else {
      // Ease back towards the usual way up while falling or rocking.
      t1.set(0, 1, 0).applyQuaternion(qi.copy(this.rest).conjugate()).applyQuaternion(this.q);
      t2.crossVectors(t1, t3.set(0, 1, 0));
      if (t1.y < -.98) t2.set(1, 0, 0);
      const f = this.upright;
      this.w.addScaledVector(t2, f * f * h).multiplyScalar(1 - Math.min(.9, f * .55 * h));
    }
    const touch = [];
    for (const p of this.hull) {
      t1.copy(p).applyQuaternion(this.q);
      const y = this.x.y + t1.y;
      if (y < .0004) touch.push({ at: t1.clone(), deep: -y, n: 0, tx: 0, tz: 0 });
    }
    if (touch.length > 14) { touch.sort((a, b) => b.deep - a.deep); touch.length = 14; }
    for (const c of touch) {
      t2.crossVectors(this.w, c.at).add(this.v);
      c.want = (t2.y < -.35 ? -this.bounce * t2.y : 0) + Math.min(.6, Math.max(0, c.deep - .0004) * .18 / h);
      const inv = d => 1 / this.mass + t1.crossVectors(this.#invI(t3.crossVectors(c.at, d), t3), c.at).dot(d);
      c.ky = inv(w.set(0, 1, 0)); c.kx = inv(w.set(1, 0, 0)); c.kz = inv(w.set(0, 0, 1));
    }
    for (let it = 0; it < 8; it++) {
      if (s) {
        r.copy(s.grip).sub(this.com).applyQuaternion(this.q);
        const cols = [[1, 0, 0], [0, 1, 0], [0, 0, 1]].map(e => {
          t1.set(...e);
          return this.#invI(t3.crossVectors(r, t1), V()).cross(r).addScaledVector(t1, 1 / this.mass);
        });
        K.set(cols[0].x, cols[1].x, cols[2].x, cols[0].y, cols[1].y, cols[2].y, cols[0].z, cols[1].z, cols[2].z).invert();
        t1.crossVectors(this.w, r).add(this.v);
        t2.copy(s.vel).sub(t1).applyMatrix3(K);
        this.#push(r, t2.clone());
      }
      for (const c of touch) {
        t2.crossVectors(this.w, c.at).add(this.v);
        let d = (c.want - t2.y) / c.ky;
        const n = Math.max(0, c.n + d); d = n - c.n; c.n = n;
        this.#push(c.at, w.set(0, d, 0));
        t2.crossVectors(this.w, c.at).add(this.v);
        const lim = this.friction * c.n;
        const fx = T.MathUtils.clamp(c.tx - t2.x / c.kx, -lim, lim), fz = T.MathUtils.clamp(c.tz - t2.z / c.kz, -lim, lim);
        w.set(fx - c.tx, 0, fz - c.tz); c.tx = fx; c.tz = fz;
        this.#push(c.at, w.clone());
      }
    }
    if (this.w.length() > 30) this.w.setLength(30);
    this.x.addScaledVector(this.v, h);
    const a = this.w.length() * h;
    if (a > 1e-9) this.q.premultiply(dq.setFromAxisAngle(t1.copy(this.w).normalize(), a)).normalize();
    this.landed = !s && touch.length > 0;
    // Come to rest: hardly anywhere else than a quarter of a second ago, or for two seconds too slow to be going anywhere.
    // In balance on a round side, or on a flat foot, the solver lets it tremble and creep round for ever.
    const m = this.mark ??= { x: V(), q: new T.Quaternion(), still: 0, slow: 0 };
    if (m.x.distanceTo(this.x) > .001 || Math.abs(m.q.dot(this.q)) < 1 - 4e-6) { m.x.copy(this.x); m.q.copy(this.q); m.still = 0; } else m.still += h;
    m.slow = this.v.length() < .08 && this.w.length() < .6 ? m.slow + h : 0;
    if (s) m.still = m.slow = 0;
    else if (m.still > .25 || m.slow > 2) { this.asleep = true; m.still = m.slow = 0; }
  }
}
