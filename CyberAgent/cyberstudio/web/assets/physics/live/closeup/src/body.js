// One rigid body over a floor at y = 0, either held at a grip point or free.
// Held: the grip point follows the hand and a spring keeps the orientation, so a big
// object sags and swings about the fingers. Free: it falls, bounces and is nudged back
// towards the way it normally stands.
import * as T from '/assets/salon/three.js';

const H = 1 / 240, G = 9.81;
const V = () => new T.Vector3();
const t1 = V(), t2 = V(), t3 = V(), r = V(), w = V(), qi = new T.Quaternion(), dq = new T.Quaternion(), K = new T.Matrix3();

export class Body {
  /** points: xyz triples of the object's surface, object frame. mass in kg. */
  constructor(points, mass, { com = null, bounce = .22, friction = .55, upright = 5, exactFloor = false } = {}) {
    const box = new T.Box3();
    for (let i = 0; i < points.length; i += 3) box.expandByPoint(t1.set(points[i], points[i + 1], points[i + 2]));
    const s = box.getSize(V());
    this.com = com ? new T.Vector3(...com) : box.getCenter(V());
    this.mass = mass;
    this.inertia = new T.Vector3(s.y * s.y + s.z * s.z, s.x * s.x + s.z * s.z, s.x * s.x + s.y * s.y).multiplyScalar(mass / 12);
    this.size = s;
    this.hull = Body.#extremes(points, this.com);
    // The impulse solver keeps a compact hull. A vessel's actual lowest
    // point can sit between hull samples, especially at the rim.
    this.floorPoints = exactFloor ? points : null;
    if (exactFloor) {
      this.support = V();
      this.supportAt = new T.Quaternion(0, 0, 0, 0);
    }
    Object.assign(this, { bounce, friction, upright });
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
    for (const i of at) out.set(i, new T.Vector3(p[i], p[i + 1], p[i + 2]).sub(com));
    return [...out.values()];
  }

  /** Stand the object on the floor at (x, z) in orientation q. */
  stand(q, x = 0, z = 0) {
    this.q.copy(q); this.rest.copy(q);
    this.v.set(0, 0, 0); this.w.set(0, 0, 0);
    this.x.set(x, 0, z);
    this.x.y = -this.lowest();
    this.protectFloor();
    // x is the centre of mass; keep the object's own origin over (x, z).
    t1.copy(this.com).applyQuaternion(q);
    this.x.x += t1.x; this.x.z += t1.z;
    this.asleep = true;
    this.hold = null;
  }
  lowest() { let m = Infinity; for (const h of this.hull) m = Math.min(m, this.x.y + t1.copy(h).applyQuaternion(this.q).y); return m; }

  #support() {
    if (this.supportAt.equals(this.q)) return this.support;
    const p = this.floorPoints;
    const up = t1.set(0, 1, 0).applyQuaternion(qi.copy(this.q).conjugate());
    let low = Infinity, at = 0;
    for (let j = 0; j < p.length; j += 3) {
      const y = up.x * p[j] + up.y * p[j + 1] + up.z * p[j + 2];
      if (y < low) { low = y; at = j; }
    }
    this.supportAt.copy(this.q);
    return this.support.fromArray(p, at).sub(this.com).applyQuaternion(this.q);
  }

  protectFloor() {
    if (this.floorPoints) this.x.y += Math.max(0, .00004 - this.x.y - this.#support().y);
  }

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
    if (this.asleep && !this.hold) return;
    if (this.hold && this.#hangs(dt)) return;
    this.left = Math.min((this.left ?? 0) + dt, .06);
    while (this.left >= H) { this.left -= H; this.#sub(); }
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
    // Use that vertex in the impulse solve too, so a heel missed by the
    // coarse hull still transfers normal and friction forces to the floor.
    if (this.floorPoints) {
      const at = this.#support(), y = this.x.y + at.y;
      if (y < .0004 && !touch.some(c => c.at.distanceToSquared(at) < 1e-12))
        touch.push({ at: at.clone(), deep: -y, n: 0, tx: 0, tz: 0 });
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
    this.protectFloor();
    this.landed = !s && touch.length > 0;
    // Come to rest: hand over to a clean standing pose once slow and upright.
    if (!s && touch.length >= 2 && this.v.length() < .03 && this.w.length() < .22) {
      if ((this.calm = (this.calm ?? 0) + h) > .12) this.asleep = true;
    } else this.calm = 0;
  }
}
