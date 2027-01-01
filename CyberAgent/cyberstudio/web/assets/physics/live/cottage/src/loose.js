// A part that comes off and stays off, such as the lid of a box. It lies wherever the hand puts it down; the rest can be
// carried away by itself then; and brought back over its place, the part goes on again and both move as one.
//
// The object's frame stays that of the rest. The part has a place `rel` in it, which is no shift at all while it is on.
// Its surface, its body and its grips are carried to that place, so that the play needs to know little of all this.
import * as T from '../vendor/three/three.module.js';
import { Body } from './body.js';
import { bvhOf, pointsOf } from './bvh.js';
import { Contact, bar } from './contact.js';

const { clamp, lerp, smoothstep } = T.MathUtils;
const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z), UP = v3(0, 1, 0), ONE = v3(1, 1, 1);
const GAP = .008;                                // metres between two parts that lie side by side
const yawOf = q => 2 * Math.atan2(q.y, q.w);
const about = a => new T.Quaternion().setFromAxisAngle(UP, a);

/** Several surfaces that answer as one, each { bvh, to, back }: `to` brings it from its own frame into the common one. */
export class Surfaces {
  constructor(...parts) { this.parts = parts; this.on = parts[0]; this.hit = -1; this.x = this.y = this.z = this.nx = this.ny = this.nz = 0; }
  get sheet() { return this.on.bvh.sheet; }
  #take(p) {
    const b = p.bvh, e = p.to?.elements;
    this.on = p; this.hit = b.hit;
    if (!e) { this.x = b.x; this.y = b.y; this.z = b.z; this.nx = b.nx; this.ny = b.ny; this.nz = b.nz; return; }
    this.x = e[0] * b.x + e[4] * b.y + e[8] * b.z + e[12]; this.y = e[1] * b.x + e[5] * b.y + e[9] * b.z + e[13]; this.z = e[2] * b.x + e[6] * b.y + e[10] * b.z + e[14];
    this.nx = e[0] * b.nx + e[4] * b.ny + e[8] * b.nz; this.ny = e[1] * b.nx + e[5] * b.ny + e[9] * b.nz; this.nz = e[2] * b.nx + e[6] * b.ny + e[10] * b.nz;
  }
  /** As in Bvh. An earlier answer for the same point does not say which part it was inside of, so it is not used. */
  distance(x, y, z, limit = Infinity, slack = 0) {
    let best = limit;
    this.hit = -1;
    for (const p of this.parts) {
      const e = p.back?.elements;
      const d = e ? p.bvh.distance(e[0] * x + e[4] * y + e[8] * z + e[12], e[1] * x + e[5] * y + e[9] * z + e[13], e[2] * x + e[6] * y + e[10] * z + e[14], Math.min(limit, Math.abs(best)), slack) : p.bvh.distance(x, y, z, limit, slack);
      if (p.bvh.hit < 0 || d >= best) continue;
      best = d; this.#take(p);
    }
    return best;
  }
  ray(ox, oy, oz, dx, dy, dz, max = Infinity) {
    let best = max;
    this.hit = -1;
    for (const p of this.parts) {
      const e = p.back?.elements;
      const t = e ? p.bvh.ray(e[0] * ox + e[4] * oy + e[8] * oz + e[12], e[1] * ox + e[5] * oy + e[9] * oz + e[13], e[2] * ox + e[6] * oy + e[10] * oz + e[14],
        e[0] * dx + e[4] * dy + e[8] * dz, e[1] * dx + e[5] * dy + e[9] * dz, e[2] * dx + e[6] * dy + e[10] * dz, best) : p.bvh.ray(ox, oy, oz, dx, dy, dz, best);
      if (t >= best) continue;
      best = t; this.#take(p);
    }
    return this.hit < 0 ? Infinity : best;
  }
  smooth(out) { this.on.bvh.smooth(out); return this.on.to ? out.transformDirection(this.on.to) : out; }
}

export class Loose {
  /**
   * `spec.loose`, in metres and in the frame of the whole:
   *   part       the node that comes off; the grips that take it name it as their `part`
   *   rest, own  outline of the rest and of the part from above, { half: [x, z], low, top }
   *   reach      how far off its place, sideways and in depth, the part still goes back on when it is let go
   *   body       what the rest is like as a body of its own, as in `spec.body`
   */
  constructor(item, hand) {
    const { root, spec } = item, fit = spec.loose, part = item.parts.get(fit.part), other = m => !part.has(m);
    Object.assign(this, { item, part, fit, on: true, over: false, rel: new T.Matrix4(), back: new T.Matrix4(), world: new T.Matrix4() });
    this.surface = { bvh: part.contact.bvh, to: this.rel, back: this.back };
    part.contact.bvh = new Surfaces(this.surface);
    item.bvh = new Surfaces({ bvh: bvhOf(root, m => other(m) && (spec.collide?.(m) ?? true)) }, this.surface);
    item.contact = new Contact(hand, item.bvh);
    this.whole = item.body;
    this.alone = new Body(pointsOf(root, other), this.whole.mass - part.body.mass, { ...spec.body, ...fit.body });
    // What belongs to the part, as it is with the part in its place.
    const { com, hull } = part.body, copy = x => x?.clone();
    this.home = { com: com.clone(), hull: hull.map(copy), nodes: part.own.map(o => o.rest.clone()) };
    for (const o of part.own) o.auto = false;
    this.grips = item.grips.filter(g => g.piece === part).map(g => ({ g, at: g.at.clone(), palmM: g.palmM.clone(), approach: g.approach.clone(), bars: g.bars, pivot: g.pivot && v3(...g.pivot), hinge: g.hinge && v3(...g.hinge.axis), gather: g.gather && { base: g.gather.base.clone(), up: g.gather.up.clone(), axis: g.gather.axis.clone() } }));
  }

  /** Back in its place. */
  reset() { this.on = this.round = true; this.over = false; this.rel.identity(); this.#carry(); this.item.body = this.item.whole = this.whole; }

  /** Lay the part down beside the rest, without a hand: its middle at x, z from the rest's, turned by `yaw` radians. */
  lay(play, x, z, yaw = 0) {
    this.on = false;
    this.world.compose(v3(x, -this.fit.own.low, z).applyMatrix4(play.world), new T.Quaternion().setFromRotationMatrix(play.world).multiply(about(yaw)), ONE);
    this.world.elements[13] = -this.fit.own.low;
    this.#apart(play.world);
  }

  #carry() {
    const { rel, back, part, home } = this, q = new T.Quaternion().setFromRotationMatrix(rel);
    back.copy(rel).invert();
    part.own.forEach((o, i) => { o.rest.copy(o.up).invert().multiply(rel).multiply(o.up).multiply(home.nodes[i]); });
    part.back();
    part.body.com.copy(home.com).applyMatrix4(rel);
    part.body.hull.forEach((p, i) => { p.copy(home.hull[i]).applyQuaternion(q); });
    for (const { g, at, palmM, approach, bars, pivot, hinge, gather } of this.grips) {
      g.at.copy(at).applyMatrix4(rel); g.palmM = palmM.clone().premultiply(rel); g.approach.copy(approach).applyQuaternion(q);
      if (bars) g.solids = bars.map(([a, b, r]) => bar(v3(...a).applyMatrix4(rel).toArray(), v3(...b).applyMatrix4(rel).toArray(), r));
      if (pivot) g.pivot = pivot.clone().applyMatrix4(rel);
      if (hinge) g.hinge = { ...g.hinge, axis: hinge.clone().applyQuaternion(q) };
      if (gather) { g.gather.base.copy(gather.base).applyMatrix4(rel); g.gather.up.copy(gather.up).applyQuaternion(q); g.gather.axis.copy(gather.axis).applyQuaternion(q); }
    }
  }
  // Both lie by themselves, the rest at `at`: from now on that is a body of its own.
  #apart(at) {
    this.rel.copy(at).invert().multiply(this.world);
    this.#carry();
    this.#stand(this.alone, at);
  }
  #stand(body, at) { this.item.body = this.item.whole = body; body.put(at); body.rest.identity(); body.x0 = null; }

  /** While the rest is on its way the part stays where it lies. */
  follow(world) { this.rel.copy(world).invert().multiply(this.world); this.#carry(); }

  /** Those of some grips that belong to the part the pointer is on; all of them if there are none or it is on neither. */
  pointed(play, grips) {
    const inv = play.world.clone().invert(), { ray } = play, { bvh } = this.item;
    ray.setFromCamera(play.pointer, play.studio.camera);
    const o = ray.ray.origin.clone().applyMatrix4(inv), d = ray.ray.direction.clone().transformDirection(inv);
    if (bvh.ray(o.x, o.y, o.z, d.x, d.y, d.z) === Infinity) return grips;
    const part = bvh.on === this.surface, own = grips.filter(g => (g.piece === this.part) === part);
    return own.length ? own : grips;
  }

  // ------------------------------------------------------------ in the hand

  // Who moves, and how that and the other one lie to each other: `d` from the middle of the other to that of the one in the
  // hand, `want` to where the hand would like to have it, both in the other's own frame; `wide` how far apart their
  // middles have to be to lie side by side; `need` how high the lowest point has to be to pass over.
  #sides(play, goal = null) {
    const { fit, rel } = this, mine = play.part === this.part, there = mine ? play.stood : this.world, back = there.clone().invert();
    const [me, it] = mine ? [fit.own, fit.rest] : [fit.rest, fit.own];
    const pose = mine ? play.world.clone().multiply(rel) : play.world.clone(), mid = v3(0, me.low, 0).applyMatrix4(pose), d = mid.clone().applyMatrix4(back);
    const yaw = yawOf(new T.Quaternion().setFromRotationMatrix(back.clone().multiply(pose))), c = Math.abs(Math.cos(yaw)), s = Math.abs(Math.sin(yaw));
    const wide = [it.half[0] + c * me.half[0] + s * me.half[1], it.half[1] + c * me.half[1] + s * me.half[0]];
    const base = v3().setFromMatrixPosition(there).y, need = base + it.top + .004;
    let want = d;
    if (goal) want = mid.add(goal).sub(play.item.body.hold.grip.clone().applyMatrix4(play.world)).applyMatrix4(back);
    return { mine, there, back, me, it, d, want, yaw, wide, need };
  }
  // How far apart two outlines are, or, negative, how deep one lies in the other.
  #gap(p, [x, z]) { const a = Math.abs(p.x) - x, b = Math.abs(p.z) - z; return a > 0 && b > 0 ? Math.hypot(a, b) : Math.max(a, b); }

  /** The least height of the held point: as if what it holds stood on the table, or on the rest while either it or the hand's wish is over that. */
  ground(play, goal) {
    if (play.part !== this.part) return play.ground;
    const { fit } = this, stood = this.on ? fit.own.low : 0, { d, want, wide } = this.#sides(play, goal);
    return play.ground - stood + fit.own.low * (1 - smoothstep(Math.min(this.#gap(want, wide), this.#gap(d, wide)), -.02, .012));
  }

  /** Correct where the hand would like to go: straight up out of the rest, over it and not through it, and drawn to its place when it is near. */
  guide(play, hold) {
    this.over = false;
    if (this.on && play.part !== this.part) return;
    const { mine, there, d, want, wide, need } = this.#sides(play, hold.goal), low = play.item.body.lowest(), g = play.grip.g;
    const turn = new T.Quaternion().setFromRotationMatrix(there), wish = v3(want.x, 0, want.z), under = low < need, inside = this.#gap(d, wide) < 0;
    hold.hz = g.hz ?? play.item.spec.hz ?? 7;
    if (this.round) { wish.set(0, 0, 0); hold.turn.copy(play.turn0); this.over = mine; }      // its rim still stands round the rest: there is only one way
    else {
      // Not high enough yet to pass over the other one: it waits beside it, and rises first.
      if (under && inside) wish.set(d.x, 0, d.z);
      else if (under) {
        const a = wide[0] + GAP, b = wide[1] + GAP;
        if (Math.abs(want.x) < a && Math.abs(want.z) < b) { if (Math.abs(d.x) / a >= Math.abs(d.z) / b) wish.x = a * Math.sign(d.x || 1); else wish.z = b * Math.sign(d.z || 1); }
      }
      const off = Math.max(Math.abs(want.x) / this.fit.reach[0], Math.abs(want.z) / this.fit.reach[1]), draw = mine && !under ? 1 - smoothstep(off, .45, 1) : 0;
      this.over = mine && off < 1 && !under;
      if (draw) {
        // Near its place it is drawn there, level and turned as the rest is.
        wish.x *= 1 - draw; wish.z *= 1 - draw;
        hold.turn.slerp(turn.clone().multiply(new T.Quaternion().setFromRotationMatrix(this.back)), draw);
        hold.hz = lerp(hold.hz, 6, draw);
      }
    }
    // Whatever the picture's upper edge says, over the other part it is high enough.
    if (inside || this.#gap(want, wide) < -.004) hold.goal.y = Math.max(hold.goal.y, v3().copy(hold.grip).applyMatrix4(play.world).y + need - low + .008);
    // Back to the held point, in the world.
    wish.sub(want).setY(0).applyQuaternion(turn);
    hold.goal.x += wish.x; hold.goal.z += wish.z;
  }

  /**
   * After what the hand holds has moved: as long as a rim stands round the rest it slides on it and neither tips nor shifts, and what is
   * too low to pass over the other part stops beside it.
   */
  keep(play, dt) {
    const { body } = play.item, { hold } = body;
    if (!hold) return;
    const sunk = body.lowest();
    if (sunk < 0) { body.x.y -= sunk; body.v.y = Math.max(0, body.v.y); }
    if (this.on && play.part !== this.part) return;
    if (!play.held) this.round = this.on;
    body.matrix(play.world);
    const { mine, there, d, wide, need } = this.#sides(play);
    const low = body.lowest();
    if (low >= need) this.round = false;
    else if (this.round) {
      const to = there.clone().multiply(this.back), at = body.com.clone().applyMatrix4(to);
      body.q.setFromRotationMatrix(to); body.w.set(0, 0, 0);
      body.x.set(at.x, Math.max(body.x.y, at.y), at.z); body.v.x = body.v.z = 0;
      this.over = mine;
    } else {
      const a = wide[0] + .002 - Math.abs(d.x), b = wide[1] + .002 - Math.abs(d.z);
      if (a <= 0 || b <= 0) return;
      if (Math.min(a, b) > .012) {                // right over it: up, and not all at once
        body.x.y += Math.min(need - low, 1.2 * dt); body.v.y = Math.max(0, body.v.y);
        return;
      }
      const out = (a < b ? v3(Math.sign(d.x) * a, 0, 0) : v3(0, 0, Math.sign(d.z) * b)).applyQuaternion(new T.Quaternion().setFromRotationMatrix(there)), n = out.clone().normalize();
      body.x.add(out); body.v.addScaledVector(n, Math.max(0, -body.v.dot(n)));
    }
  }

  // ------------------------------------------------------------ putting it down

  /** Where what the hand holds goes when it is let go: { world, on, clear }, the frame of the object, whether it is the part back in its place, and how high above that it has to be until it is there. */
  place(play) {
    const { fit, rel, back } = this, { body } = play.item, { hold } = body, mine = play.part === this.part, world = new T.Matrix4();
    // The hand was on its way somewhere: that is where it goes.
    const lead = hold.goal.clone().sub(hold.grip.clone().applyMatrix4(play.world)).setY(0).clampLength(0, .08), q = new T.Quaternion();
    const yaw = m => yawOf(q.setFromRotationMatrix(m)), at = body.x.clone().add(lead);
    if (mine && this.over) return { world: world.copy(play.stood).multiply(back), on: true, clear: fit.rest.top - fit.own.low + .003, aside: false };
    const com = mine ? this.home.com : body.com, pose = mine ? play.world.clone().multiply(rel) : play.world, turned = clamp(yaw(pose), -.35, .35);
    // Straight below its middle, level.
    at.sub(v3(com.x, 0, com.z).applyQuaternion(about(turned)));
    let aside = false;
    if (mine || !this.on) {
      const there = mine ? play.stood : this.world, inv = there.clone().invert(), p = at.clone().setY(0).applyMatrix4(inv), me = mine ? fit.own : fit.rest, it = mine ? fit.rest : fit.own;
      const c = Math.abs(Math.cos(turned - yaw(there))), s = Math.abs(Math.sin(turned - yaw(there))), a = it.half[0] + c * me.half[0] + s * me.half[1] + GAP, b = it.half[1] + c * me.half[1] + s * me.half[0] + GAP;
      if (Math.abs(p.x) < a && Math.abs(p.z) < b) {
        // It would lie on the other one: to the side it is nearer to, rather to the left or right than to the front or back.
        const x = a - Math.abs(p.x), z = b - Math.abs(p.z);
        if (x < 1.7 * z) p.x = a * Math.sign(p.x || -1); else p.z = b * Math.sign(p.z || 1);
        aside = true;
      }
      // Still partly over it, it moves clear before it goes down.
      const now = this.#sides(play);
      if (this.#gap(now.d, now.wide) < GAP) aside = true;
      // And not so far away that both would not fit into one picture.
      p.x = clamp(p.x, -FAR[0], FAR[0]); p.z = clamp(p.z, -FAR[1], FAR[1]);
      at.copy(p).applyMatrix4(there);
    }
    world.compose(at.setY(mine ? -fit.own.low : 0), about(turned), ONE);
    if (mine) world.multiply(back);
    return { world, on: false, clear: 0, aside };
  }
  /** How high the frame of what is held has to be above the table to pass over the other part. */
  height(play) { return play.part === this.part ? this.fit.rest.top - this.fit.own.low + .004 : this.fit.own.top - this.fit.own.low + .004; }

  /** The hand has put it down at play.world: both parts have new places. */
  settle(play, on) {
    const { rel } = this;
    this.over = false;
    if (play.part === this.part) {
      this.world.copy(play.world).multiply(rel);
      play.world.copy(play.stood);
      play.part = null;
      this.on = on;
      if (!on) return this.#apart(play.world);
      rel.identity(); this.#carry();
      return this.#stand(this.whole, play.world);
    }
    if (!this.on) return this.#apart(play.world);
    this.#stand(this.whole, play.world);
  }
}
const FAR = [.34, .27];
