// What the hand does: hover, reach, close, hold, let go, and stroke.
//
// A grip may `gather` cloth: { base, up, axis, height, width, squeeze, stretch }. The fold is
// drawn out of the surface as the fingers close, stretches as the load comes on, and the
// object hangs from it.
import * as T from '/assets/salon/three.js';
import { CHAINS, FINGERS, POSES } from './hand.js';
import { Contact, bar, memo } from './contact.js';
import { bvhOf, pointsOf } from './bvh.js';
import { Body } from './body.js';
import { palmBasis, pose } from './grips.js';

const { clamp, smoothstep } = T.MathUtils;
const ease = (a, b, x) => smoothstep(x, a, b);
const v3 = (a = 0, b = 0, c = 0) => new T.Vector3(a, b, c);
const ONE = v3(1, 1, 1);

// Stroking: how the hand looks in the air, and where each finger starts from and curls to.
const LAID = pose({ thumb: [-14, -6, 4, -2, -6], index: [-16, 3, 20, -10], middle: [-18, 0, 20, -10], ring: [-18, -3, 20, -10], little: [-15, -7, 20, -10] });
const REACH = pose({ thumb: [-10, -8, -6, 0, 4], index: [8, 3, 4, -2], middle: [8, 0, 4, -2], ring: [8, -3, 4, -2], little: [8, -7, 4, -2] });
const CURL = pose({ thumb: [-22, -2, 26, -4, -22], index: [-46, 2, 46, -26], middle: [-48, 0, 46, -26], ring: [-50, -2, 48, -26], little: [-50, -5, 50, -28] });
const LONG = ['index', 'middle', 'ring', 'little'];

export class Play {
  constructor(studio, hand) {
    this.studio = studio;
    this.hand = hand;
    studio.piles.add(hand);                      // it, too, looks different in motion and in the still
    this.mode = 'hold';
    this.state = 'free';
    this.clock = 0;
    this.pointer = new T.Vector2(.35, .3);
    this.palm = new T.Matrix4();                 // displayed palm pose, world
    this.pos = v3(.3, .5, .2); this.rot = new T.Quaternion();
    this.angles = Float32Array.from(POSES.rest);
    this.world = new T.Matrix4();                // object to world
    this.place = new T.Matrix4();                // where it stands, or will once it has settled
    this.capsules = hand.capsules.map(c => ({ ...c, A: v3(), B: v3() }));
    this.ray = new T.Raycaster();
    this.lift = 0;
    this.contacts = [];
  }

  /** Swap in a loaded object: { spec, root, extras }. */
  use(item) {
    this.item?.root.removeFromParent();
    this.item = item;
    const { spec, root } = item;
    root.matrixAutoUpdate = false;
    this.studio.scene.add(root);
    if (!item.bvh) {
      root.matrix.identity(); root.updateMatrixWorld(true);
      item.bvh = bvhOf(root, spec.collide ?? (() => true));
      item.contact = new Contact(this.hand, item.bvh);
      item.body = new Body(pointsOf(root), spec.mass ?? .3, { ...spec.body, exactFloor: !!item.liquid });
      item.grips = spec.grips.map(g => ({
        ...g, palmM: g.palmM ?? palmBasis(g.palm), at: v3(...g.at),
        approach: g.approach ? v3(...g.approach).normalize() : null, solids: g.bars?.map(b => bar(...b)) ?? null,
        gather: g.gather ? { width: .09, squeeze: .6, stretch: .04, height: .05, ...g.gather, base: v3(...g.gather.base), up: v3(...(g.gather.up ?? [0, 1, 0])).normalize(), axis: v3(...g.gather.axis).normalize() } : null,
      }));
      for (const g of item.grips) g.approach ??= v3().setFromMatrixColumn(g.palmM, 2);
    }
    item.liquid?.reset(item.body);
    this.home();
    this.openingGrip = false;
    this.settled = true;
    this.state = 'free'; this.grip = null; this.held = 0; this.contacts = [];
    this.pressed = false; this.near = this.last = null; this.tug = null; this.rising = null;
    this.squeeze = 0; this.depth = this.lastN = this.heading = this.face = this.way = null; this.stroking = this.push = this.sinkIn = 0; this.air = 1; this.sight = null; this.touched = {};
  }

  home() {
    const { spec, body, root } = this.item;
    body.stand(new T.Quaternion().setFromEuler(new T.Euler(...(spec.rest?.euler ?? [0, 0, 0]).map(T.MathUtils.degToRad))), ...(spec.rest?.at ?? [0, 0]));
    body.matrix(this.world);
    this.place.copy(this.world);
    root.matrix.copy(this.world); root.updateMatrixWorld(true);
  }

  setMode(mode) {
    if (mode === this.mode) return;
    if (this.state === 'hold' || this.state === 'reach') this.release();
    this.mode = mode;
  }

  // ------------------------------------------------------------ input

  /** Pointer in normalised device coordinates. */
  move(x, y) { this.pointer.set(x, y); }
  /** Is the pointer on the object, or close enough to a grip to take it? */
  over() {
    if (this.mode !== 'touch') { const b = this.#nearest(); if (b && b.px < (b.g.catch ?? 170)) return true; }
    const inv = this.world.clone().invert();
    this.ray.setFromCamera(this.pointer, this.studio.camera);
    const o = this.ray.ray.origin.clone().applyMatrix4(inv), d = this.ray.ray.direction.clone().transformDirection(inv);
    return this.item.bvh.ray(o.x, o.y, o.z, d.x, d.y, d.z) < Infinity;
  }
  /** Close on the grip nearest to the pointer. */
  press() {
    this.pressed = true;
    if (this.mode === 'touch') return;
    this.wanted = this.state !== 'free' || !this.settled;    // take hold as soon as the hand is free and the object stands
    const g = this.wanted ? null : this.#nearest()?.g;
    if (g) this.#begin(g);
  }
  release() {
    this.pressed = this.wanted = false;
    if (this.state === 'hold') this.#drop();
    else if (this.state === 'reach') { this.state = 'open'; this.t = 0; this.from = this.#snapshot(); }
  }

  #snapshot() { return { pos: this.pos.clone(), rot: this.rot.clone(), angles: this.angles.slice() }; }

  // Solve in object space, then act the solution out.
  #begin(g) {
    const { contact, spec, body } = this.item, inv = this.world.clone().invert(), skin = g.skin ?? spec.soft?.grip ?? 0, floor = this.#table(inv);
    contact.floor = null; contact.solids = g.solids;
    const t0 = performance.now();
    const lifted = contact.grip({ palm: g.palmM, start: g.start, goal: g.goal, approach: g.approach, seat: g.seat ?? 0, skin });
    contact.floor = floor;
    const low = contact.grip({ palm: lifted.palm, start: g.start, goal: g.goal, skin });
    contact.floor = contact.solids = null;
    // A finger that keeps pulling once the object is up, such as on a trigger.
    let pulled = null;
    if (g.squeeze) {
      pulled = Float32Array.from(lifted.angles);
      contact.close(g.squeeze.finger, lifted.palm, pulled, lifted.angles, g.goal, { skin: skin - g.squeeze.depth });
    }
    this.solveMs = performance.now() - t0;
    this.grip = { g, lifted, low, pulled, start: lifted.start, back: v3().copy(g.approach).negate() };
    this.contacts = lifted.contacts;
    if (g.gather) this.tug = { ...g.gather, k: 0, speed: 0, load: 0, to: v3(), extra: v3() };
    this.from = this.#snapshot();
    this.state = 'reach';
    this.t = 0;
    body.asleep = true;
  }

  // The paper as a plane in object space, a hair above where it is drawn.
  #table(inv) {
    const n = v3(0, 1, 0).transformDirection(inv);
    return { n, d: -n.dot(v3(0, .0012, 0).applyMatrix4(inv)) };
  }

  #attach() {
    const { spec, body } = this.item, { g, lifted } = this.grip, at = v3(...(g.pivot ?? g.at));
    const p = at.clone().applyMatrix4(this.world);
    this.aim = p.clone();
    this.seen = this.pointer.clone();
    body.hold = {
      grip: at, goal: p.clone(), turn: body.q.clone(), hz: g.hz ?? spec.hz ?? 7, damp: g.damp ?? spec.damp ?? .8,
      pull: g.pull ?? spec.pull ?? 11, hinge: g.hinge ? { ...g.hinge, axis: v3(...g.hinge.axis).normalize() } : null, speed: spec.speed,
    };
    body.asleep = false;
    this.turn0 = body.q.clone();
    const e = g.present ?? spec.present;
    // Present relative to the camera's heading so the user sees the good side.
    this.turn1 = e ? new T.Quaternion().setFromEuler(new T.Euler(e[0] * Math.PI / 180, e[1] * Math.PI / 180, e[2] * Math.PI / 180, 'YXZ')) : body.q.clone();
    this.state = 'hold';
    this.held = 0;
    this.ground = p.y;
    this.offset = lifted.palm;
  }

  #drop() {
    const { body } = this.item;
    // On deep wraps the handle can catch a fingertip if gravity starts before
    // the fingers have opened. Keep the grip during the initial opening arc.
    this.openingGrip = !!(this.item.spec.openBeforeDrop || this.item.liquid) && !!body.hold;
    if (this.openingGrip) {
      body.hold.goal.copy(body.hold.grip).applyMatrix4(this.world);
      body.hold.turn.copy(body.q);
      body.v.setScalar(0); body.w.setScalar(0);
    } else body.hold = null;
    body.asleep = false;
    this.squeeze = 0;
    if (body.v.length() > 2.4) body.v.setLength(2.4);
    this.state = 'open';
    this.t = 0;
    this.from = this.#snapshot();
    this.contacts = [];
  }

  // ------------------------------------------------------------ per frame

  #onPlane(through, out) {
    const cam = this.studio.camera;
    this.ray.setFromCamera(this.pointer, cam);
    const n = cam.getWorldDirection(v3()), d = this.ray.ray.direction, o = this.ray.ray.origin;
    const t = through.clone().sub(o).dot(n) / d.dot(n);
    return out.copy(o).addScaledVector(d, t);
  }

  /** Advance everything; returns the largest motion on set (metres) so the caller knows when it is still. */
  update(dt) {
    const { item } = this;
    if (!item) return 0;
    this.clock += dt; this.t = (this.t ?? 0) + dt;
    const before = this.#snapshot(), w0 = this.world.clone();
    this[`_${this.state}`](dt);
    this.#pull(dt);
    item.body.step(dt);
    this.#recover(dt);
    if (this.rising) item.body.protectFloor();
    if (!item.body.asleep || item.body.hold || this.rising) item.body.matrix(this.world);
    this.settled = item.body.asleep && !item.body.hold && !this.rising;
    this.place.copy(this.settled || this.state !== 'free' ? this.world : this.#standing().world);
    if (this.state === 'hold') this.#ride();
    if (item.spec.guardContacts || item.liquid) this.#guardContacts();
    item.root.matrix.copy(this.world);
    item.root.updateMatrixWorld(true);
    this.palm.compose(this.pos, this.rot, ONE);
    this.hand.setAngles(this.angles);
    this.hand.place(this.palm);
    this.#caps();
    this.busy = this.#touchSoft(dt);
    if (item.liquid) this.busy = item.liquid.update(dt, this) || this.busy;
    let moved = before.pos.distanceTo(this.pos) + .1 * before.rot.angleTo(this.rot);
    for (let i = 0; i < 23; i++) moved = Math.max(moved, Math.abs(before.angles[i] - this.angles[i]) * .0012);
    for (let i = 0; i < 16; i++) moved = Math.max(moved, Math.abs(w0.elements[i] - this.world.elements[i]) * (i < 12 ? .3 : 1));
    return this.busy ? Math.max(moved, .001) : moved;
  }

  // Check the final, interpolated finger positions against the surface and
  // support. Pose interpolation between two valid grasps may cross a rim.
  #guardContacts() {
    const { contact } = this.item, inv = this.world.clone().invert(), at = new T.Matrix4();
    // Keep the fingers clear of the tabletop while backing away from a
    // tilted rim. A correction along the approach alone can point downward.
    const floor = this.item.liquid ? this.#handFloor() : -Infinity;
    this.pos.y = Math.max(this.pos.y, floor);
    contact.floor = this.#table(inv);
    contact.floor.d += .001; // leave 0.2 mm above the tabletop
    try {
      for (let i = 0; i < 4; ++i) {
        at.compose(this.pos, this.rot, ONE).premultiply(inv);
        const gap = contact.clearance(at, this.angles, { limit: .002 });
        if (gap >= .00005) return;
        this.pos.addScaledVector(contact.away.transformDirection(this.world), .0002 - gap);
        this.pos.y = Math.max(this.pos.y, floor);
      }
      // Along a thin rim normals on adjacent fingers can oppose one
      // another. Back out along the approach rather than switching sides.
      const retreat = this.grip?.back.clone().transformDirection(this.world)
        ?? (this.mode === 'touch' ? this.lastN : null)
        ?? this.last?.approach.clone().transformDirection(this.world).negate()
        ?? v3(0, 1, 0);
      for (let i = 0; i < 32; ++i) {
        at.compose(this.pos, this.rot, ONE).premultiply(inv);
        const gap = contact.clearance(at, this.angles, { limit: .002 });
        if (gap >= .00005) return;
        this.pos.addScaledVector(retreat, clamp(.0004 - gap, .0006, .0025));
        this.pos.y = Math.max(this.pos.y, floor);
      }
      if (this.item.liquid) {
        // A hand wedged between two walls needs a direction which exits
        // both. A vertical lift is always clear above the object's top.
        const top = this.item.body.x.y + this.item.body.size.length();
        while (this.pos.y < top + floor) {
          at.compose(this.pos, this.rot, ONE).premultiply(inv);
          const gap = contact.clearance(at, this.angles, { limit: .002 });
          if (gap >= .00005) break;
          this.pos.y += clamp(.001 - gap, .001, .005);
        }
      }
    } finally {
      contact.floor = null;
    }
  }

  // Lowest sampled point of this articulated pose, relative to the palm.
  #handFloor() {
    const palm = new T.Matrix4().makeRotationFromQuaternion(this.rot), tmp = new T.Matrix4();
    let low = 0;
    const test = (link, matrix) => {
      const p = this.hand.points[link], e = matrix.elements;
      for (let i = 0; i < p.length; i += 6)
        low = Math.min(low, e[1] * p[i] + e[5] * p[i + 1] + e[9] * p[i + 2] + e[13]);
    };
    test(1, palm);
    for (const f of FINGERS) this.hand.chain(f, this.angles).forEach((m, k) => {
      test(CHAINS[f][k], tmp.multiplyMatrices(palm, m));
    });
    return .00035 - low;
  }

  // A toppled object hops back onto its feet, so every grip stays reachable.
  #recover(dt) {
    const { body } = this.item;
    if (this.state !== 'free' || body.hold) { this.rising = null; return; }
    if (!body.asleep && !this.rising) return;
    if (!this.rising) {
      const to = this.#standing();
      if (to.up > .995) return;
      this.rising = { t: -.35, x0: body.x.clone(), q0: body.q.clone(), x1: to.x, q1: to.q };
    }
    const r = this.rising;
    r.t += dt / .55;
    const u = ease(0, 1, r.t);
    body.x.lerpVectors(r.x0, r.x1, u); body.x.y += Math.sin(Math.PI * u) * this.item.spec.scale * .18;
    body.q.copy(r.q0).slerp(r.q1, u);
    if (r.t >= 1) { this.rising = null; body.matrix(this.world); }
  }

  // Upright at its present place. It keeps the heading it fell with, limited so that its good
  // side still faces the camera.
  #standing() {
    const { body } = this.item, up = v3(0, 1, 0).applyQuaternion(body.rest.clone().invert()).applyQuaternion(body.q);
    const o = v3().setFromMatrixPosition(this.world), keep = { x: body.x.clone(), q: body.q.clone(), v: body.v.clone(), w: body.w.clone(), rest: body.rest.clone(), asleep: body.asleep, hold: body.hold };
    const d = new T.Quaternion().setFromUnitVectors(up, v3(0, 1, 0)).multiply(body.q).multiply(body.rest.clone().invert());
    const q = body.rest.clone().premultiply(new T.Quaternion().setFromAxisAngle(v3(0, 1, 0), clamp(2 * Math.atan2(d.y, d.w), -.5, .5)));
    body.stand(q, o.x, o.z);
    const out = { up: up.y, x: body.x.clone(), q, world: body.matrix(new T.Matrix4()) };
    body.x.copy(keep.x); body.q.copy(keep.q); body.v.copy(keep.v); body.w.copy(keep.w); body.rest.copy(keep.rest);
    body.asleep = keep.asleep; body.hold = keep.hold;
    return out;
  }

  #caps() {
    for (const c of this.capsules) {
      const m = this.hand.joints[c.link].node.matrixWorld;
      c.A.copy(c.a).applyMatrix4(m); c.B.copy(c.b).applyMatrix4(m);
    }
  }

  // Pile, cushions and anything else that reacts to the fingers.
  #touchSoft(dt) {
    const x = this.item.extras;
    if (!x) return false;
    const pressing = this.state === 'hold' || this.state === 'reach' ? 1 : this.mode === 'touch' ? (this.push ?? 0) * (this.stroking ?? 0) : 0;
    this.sinkIn = T.MathUtils.damp(this.sinkIn ?? 0, pressing, 12, dt);
    const d = x.dent ?? {}, g = this.tug;
    for (const u of new Set([...(x.piles ?? []).map(p => p.press), ...(x.press ? [x.press] : [])])) {
      if (!g) { u.pullTo.value.set(0, 0, 0); continue; }
      u.pullAt.value.copy(g.base); u.pullTo.value.copy(g.to); u.pullAxis.value.copy(g.axis);
      u.pullShape.value.set(g.width, g.squeeze * clamp(g.k, 0, 1));
    }
    for (const p of x.piles ?? []) p.update(this.studio.renderer, this.capsules, this.world, this.studio.camera, dt, { dent: (d.depth ?? 0) * this.sinkIn, width: d.width ?? .03 });
    // A steady flame ('glow') may go on burning over a finished still; anything else keeps the picture live.
    const busy = x.update?.(dt, this);
    return !!busy && busy !== 'glow';
  }

  // The hand is welded to the object while it holds it, so contact never slips.
  #ride() {
    const { hold, q } = this.item.body, m = this.world.clone();
    if (hold?.hinge) {
      // The object turns about the fingertips; undo that part so the hand itself stays put.
      const a = hold.hinge.axis, r = this.turn0.clone().conjugate().multiply(q), th = 2 * Math.atan2(r.x * a.x + r.y * a.y + r.z * a.z, r.w), p = hold.grip;
      m.multiply(new T.Matrix4().makeTranslation(p.x, p.y, p.z)).multiply(new T.Matrix4().makeRotationAxis(a, -th)).multiply(new T.Matrix4().makeTranslation(-p.x, -p.y, -p.z));
    }
    m.multiply(this.offset).decompose(this.pos, this.rot, v3());
    if (this.tug) this.pos.add(this.tug.extra.clone().applyQuaternion(this.item.body.q));
    const { low, lifted } = this.grip, rise = ease(.004, .035, this.item.body.lowest());
    this.rise = Math.max(this.rise ?? 0, rise);
    const { squeeze } = this.grip.g, full = this.grip.pulled ?? lifted.angles;
    this.squeeze = squeeze ? ease(squeeze.after, squeeze.after + (squeeze.time ?? .22), this.held) : 0;
    for (let i = 0; i < 23; i++) {
      const up = lifted.angles[i] + (full[i] - lifted.angles[i]) * this.squeeze;
      this.angles[i] = low.angles[i] + (up - low.angles[i]) * this.rise;
    }
  }

  #follow(pos, rot, angles, dt, speed = 13) {
    const a = 1 - Math.exp(-dt * speed * 1.15);
    this.#glide(pos, rot, dt, speed);
    for (let i = 0; i < 23; i++) this.angles[i] += (angles[i] - this.angles[i]) * a;
  }

  #glide(pos, rot, dt, speed) {
    const k = 1 - Math.exp(-dt * speed);
    this.pos.lerp(pos, k);
    this.rot.slerp(rot, k);
  }

  _free(dt) {
    if (this.mode === 'touch') return this.#stroke(dt);
    this.stroking = 0;
    const cam = this.studio.camera, best = this.#nearest();
    this.near = null;
    if (!best) return;
    const { g, at, px } = best, m = this.place.clone().multiply(g.palmM), pos = v3(), rot = new T.Quaternion();
    m.decompose(pos, rot, v3());
    const d = this.#onPlane(at, v3()).sub(at), r = g.snap ?? this.item.spec.snap ?? .035;
    const away = d.length();
    d.multiplyScalar(1 - Math.exp(-((away / r) ** 2)));
    const back = v3().copy(g.approach).transformDirection(this.place).negate();
    pos.add(d).addScaledVector(back, (g.hover ?? .05) + .25 * Math.min(away, .1));
    const angles = Float32Array.from(g.start);
    const open = clamp(away / (r * 5), 0, 1);
    for (let i = 0; i < 23; i++) angles[i] += (POSES.rest[i] - angles[i]) * open;
    this.#clear(pos, rot, angles, back);
    this.#follow(pos, rot, angles, dt);
    if (px < (g.catch ?? 170)) this.near = g;
    if (this.wanted && this.settled) { this.wanted = false; this.#begin(g); }
  }

  // Closest grip to the pointer on screen, with a little loyalty to the current one.
  #nearest() {
    const cam = this.studio.camera, w = this.studio.renderer.domElement.clientWidth / 2, h = this.studio.renderer.domElement.clientHeight / 2;
    let best = null;
    for (const g of this.item.grips) {
      if (g.mode !== this.mode) continue;
      const at = g.at.clone().applyMatrix4(this.place), s = at.clone().project(cam);
      const px = Math.hypot((s.x - this.pointer.x) * w, (s.y - this.pointer.y) * h) - (g === this.last ? 40 : 0);
      if (!best || px < best.px) best = { g, at, px };
    }
    this.last = best?.g;
    return best;
  }

  // Keep a hovering hand from passing through the object.
  #clear(pos, rot, angles, back) {
    const { contact } = this.item, inv = this.world.clone().invert(), m = new T.Matrix4();
    for (let i = 0; i < 4; i++) {
      m.compose(pos, rot, ONE).premultiply(inv);
      const g = contact.clearance(m, angles, { limit: .02, step: 7 });
      if (g > .006) break;
      pos.addScaledVector(back, .009 - g);
    }
    // and through the paper.
    pos.y += this.#sunk(m.compose(pos, rot, ONE), angles);
  }
  // How far below the table a palm pose (world) would put the finger joints.
  #sunk(palm, angles) {
    let low = palm.elements[13] - .02;
    for (const f of FINGERS) for (const k of this.hand.chain(f, angles)) low = Math.min(low, v3().setFromMatrixPosition(k).applyMatrix4(palm).y - .012);
    return Math.max(0, -low);
  }

  _reach(dt) {
    const { g, lifted, low, back } = this.grip, t = this.t, A = g.reachTime ?? .34, B = g.closeTime ?? .36;
    const m = this.world.clone().multiply(lifted.palm), p1 = v3(), q1 = new T.Quaternion();
    m.decompose(p1, q1, v3());
    const p0 = v3().copy(p1).addScaledVector(back.clone().transformDirection(this.world), .045);
    const u = ease(0, A, t), f = this.from;
    // Swing in through the pre-grasp point so the fingers straddle the object first.
    const a = f.pos.clone().lerp(p0, u), b = p0.lerp(p1, u);
    this.pos.copy(a.lerp(b, u));
    this.rot.copy(f.rot).slerp(q1, ease(0, A * .8, t));
    FINGERS.forEach((name, i) => {
      const open = ease(0, A * .7, t), s = A * .78 + (g.stagger ?? .025) * i, shut = ease(s, s + B, t);
      for (const j of CHAINS[name]) {
        const pre = f.angles[j] + (this.grip.start[j] - f.angles[j]) * open;
        this.angles[j] = pre + (low.angles[j] - pre) * shut;
      }
    });
    for (const j of [0, 1]) this.angles[j] = f.angles[j] + (g.start[j] - f.angles[j]) * u;
    if (t >= A * .78 + (g.stagger ?? .025) * 4 + B) { this.rise = 0; this.#attach(); }
  }

  _hold(dt) {
    const { body, spec } = this.item, { g } = this.grip, s = body.hold;
    this.held += dt;
    // Follow the pointer's movement, not its position, so a moving camera never drags the object along.
    const now = this.pointer.clone(), to = this.#onPlane(this.aim, v3());
    this.pointer.copy(this.seen);
    this.aim.add(to.sub(this.#onPlane(this.aim, v3())));
    this.pointer.copy(now); this.seen.copy(now);
    const lift = (g.lift ?? spec.lift ?? .05) * ease(g.gather ? .3 : 0, g.gather ? 1.3 : .5, this.held);
    s.goal.copy(this.aim);
    s.goal.y = Math.max(s.goal.y, this.ground) + lift;
    this.#frame(s.goal);
    // Cropping a very small part can move the projected target below the
    // table. Camera framing must never pull a held part through its support.
    if (spec.guardContacts || this.item.liquid) s.goal.y = Math.max(s.goal.y, this.ground + lift);
    s.turn.copy(this.turn0).slerp(this.turn1, ease(.05, .9, this.held));
    this.item.liquid?.steer(this, dt, s);
  }

  // Wherever the pointer goes, the held spot, the palm and the middle of the object stay in the picture.
  #frame(goal) {
    const cam = this.studio.camera, { body } = this.item, now = body.hold.grip.clone().applyMatrix4(this.world), to = goal.clone().project(cam), lo = [-9, -9], hi = [9, 9];
    for (const [p, l, r, b, t] of [[now, -.8, .8, -.75, .7], [this.pos, -.8, .86, -.75, .8], [body.x, -.7, .7, -.85, .8]]) {
      const s = p.clone().sub(now).add(goal).project(cam);
      lo[0] = Math.max(lo[0], l - s.x); hi[0] = Math.min(hi[0], r - s.x); lo[1] = Math.max(lo[1], b - s.y); hi[1] = Math.min(hi[1], t - s.y);
    }
    const [x, y] = lo.map((a, i) => a > hi[i] ? (a + hi[i]) / 2 : clamp(0, a, hi[i]));
    if (!x && !y) return;
    const p = this.pointer.clone();
    this.pointer.set(to.x + x, to.y + y);
    this.#onPlane(goal.clone(), goal);
    this.pointer.copy(p);
  }

  // The gathered fold: rises with the closing fingers, stretches under load, springs back when let go.
  #pull(dt) {
    const g = this.tug;
    if (!g) return;
    const on = this.state === 'reach' ? ease(.2, .62, this.t) : this.state === 'hold' ? 1 : 0;
    if (on >= g.k || this.state === 'reach') { g.k = on; g.speed = 0; }
    else {
      for (let i = 0; i < 4; i++) { g.speed += (-240 * g.k - 13 * g.speed) * dt / 4; g.k += g.speed * dt / 4; }
      if (Math.abs(g.k) < .004 && Math.abs(g.speed) < .05) { this.tug = null; g.k = 0; }
    }
    g.load = this.state === 'hold' ? ease(0, .7, this.held) : T.MathUtils.damp(g.load, 0, 14, dt);
    // Under load the fold points along the pull, which is up.
    const up = v3(0, 1, 0).transformDirection(this.world.clone().invert());
    g.to.copy(g.up).lerp(up, .7 * g.load).normalize().multiplyScalar(g.height * g.k + g.stretch * g.load);
    g.extra.copy(g.to).addScaledVector(g.up, -g.height);
    if (this.item.body.hold) this.item.body.hold.grip.copy(g.base).add(g.to);
  }

  _open(dt) {
    if (this.openingGrip && this.t >= .155) {
      this.item.body.hold = null;
      this.item.body.asleep = false;
      this.openingGrip = false;
    }
    const g = this.grip?.g, f = this.from, t = this.t;
    if (!g) { this.state = 'free'; return; }
    const u = ease(0, .2, t), back = this.grip.back.clone().transformDirection(this.world);
    for (let i = 0; i < 23; i++) this.angles[i] = f.angles[i] + (this.grip.start[i] - f.angles[i]) * u;
    this.pos.copy(f.pos).addScaledVector(back, .06 * ease(.08, .36, t));
    if (t > .36) { this.state = 'free'; this.grip = null; }
  }

  // ------------------------------------------------------------ stroking

  #stroke(dt) {
    const { spec, bvh, contact } = this.item, cam = this.studio.camera, opt = spec.stroke ?? {};
    // Once the pointer rests, so does the hand.
    const e = cam.matrixWorld.elements, w = this.world.elements, sight = [this.pointer.x, this.pointer.y, this.pressed ? 1 : 0, e[8], e[9], e[12], e[13], e[14], w[0], w[12], w[13], w[14]];
    this.resting = this.sight?.every((x, i) => Math.abs(x - sight[i]) < 1e-5) ? this.resting + dt : 0;
    this.sight = sight;
    if (this.resting > 1.2) return;
    const inv = this.world.clone().invert();
    this.ray.setFromCamera(this.pointer, cam);
    const o = this.ray.ray.origin.clone().applyMatrix4(inv), d = this.ray.ray.direction.clone().transformDirection(inv);
    const t = bvh.ray(o.x, o.y, o.z, d.x, d.y, d.z);
    const on = t < Infinity, p = v3(), n = v3();
    if (on) {
      p.set(bvh.x, bvh.y, bvh.z);
      this.#normal(p, opt.smooth ?? .03, n, d);
      this.depth = p.clone().applyMatrix4(this.world);
      this.lastN = n.clone().transformDirection(this.world);
    } else {
      p.copy(this.#onPlane(this.depth ?? v3(0, .1, 0), v3())).applyMatrix4(inv);
      n.copy(this.lastN ?? v3(0, .5, .8)).transformDirection(inv);
    }
    this.stroking = T.MathUtils.damp(this.stroking ?? 0, on ? 1 : 0, 9, dt);
    // The forearm comes in from the upper left, out of the viewer's way. Where there is no room
    // for that, such as close to the table, the hand turns.
    const right = v3().setFromMatrixColumn(cam.matrixWorld, 0), up = v3().setFromMatrixColumn(cam.matrixWorld, 1), fwd = cam.getWorldDirection(v3());
    const lean = opt.lean ?? [.65, -.7, .3];
    const want = right.multiplyScalar(lean[0]).addScaledVector(up, lean[1]).addScaledVector(fwd, lean[2]);
    const nW = n.clone().transformDirection(this.world), pW = p.clone().applyMatrix4(this.world);
    if (!this.way || (this.tick = (this.tick ?? 0) + 1) % 3 === 0) this.way = this.#approach(pW, nW, want, opt.tilt ?? 16, inv, cam.position);
    const f = v3(), dir = v3(), tilt = this.way.tilt;
    this.#lay(this.way, nW, want, n, f);
    this.face ??= n.clone(); this.heading ??= f.clone();
    // An unhurried wrist: quick to follow small changes, at most half a turn per second for big ones.
    const turn = (from, to) => Math.min(1 - Math.exp(-dt * 8), 3.1 * dt / Math.max(from.angleTo(to), 1e-3));
    // It arrives, and turns, a little above the surface and then comes down.
    const lag = Math.max(this.face.angleTo(n), this.heading.angleTo(f)), high = clamp(Math.max(1 - this.stroking, (lag - .25) / .8), 0, 1);
    this.air = T.MathUtils.damp(this.air ?? 1, high, high > (this.air ?? 1) ? 18 : 9, dt);
    this.tilt = T.MathUtils.damp(this.tilt ?? tilt, tilt, 8, dt);
    n.copy(this.face.lerp(n, turn(this.face, n)).normalize()).transformDirection(inv);
    this.heading.lerp(f, turn(this.heading, f)).addScaledVector(this.face, -this.heading.dot(this.face)).normalize();
    f.copy(this.heading).transformDirection(inv);
    dir.copy(f).multiplyScalar(Math.cos(this.tilt)).addScaledVector(n, -Math.sin(this.tilt));
    const face = n.clone().multiplyScalar(-Math.cos(this.tilt)).addScaledVector(f, -Math.sin(this.tilt));
    this.push = T.MathUtils.damp(this.push ?? 0, this.pressed ? 1 : 0, 10, dt);
    const skin = T.MathUtils.lerp(spec.soft?.touch ?? 0, spec.soft?.press ?? 0, this.push);
    const shape = opt.pose ?? LAID, ready = on ? REACH : shape, room = on ? 0 : .005;
    const palm = new T.Matrix4().makeBasis(dir, v3().crossVectors(face, dir), face);
    const pad = this.#pad(shape);
    const at = p.clone().addScaledVector(n, (on ? skin : 0) + .05 * this.air).sub(pad.clone().transformDirection(palm).multiplyScalar(pad.length()));
    palm.setPosition(at);
    const lift = this.#sunk(palm.clone().premultiply(this.world), ready);
    if (lift) palm.setPosition(at.addScaledVector(v3(0, 1, 0).transformDirection(inv), lift));
    this.#backOff(palm, at, ready, n, { skin, room, reach: .15 });
    // The palm follows smoothly, and keeps to the outside when it only just brushes the object on the way.
    const pos = v3(), rot = new T.Quaternion(), deg = Float32Array.from(shape);
    palm.premultiply(this.world).decompose(pos, rot, v3());
    // Quick to come nearer to the viewer and slow to go back, so it passes in front of an edge and not through it.
    const eye = v3().copy(cam.position).sub(this.pos).normalize(), near = pos.clone().sub(this.pos).dot(eye);
    this.#glide(pos, rot, dt, 17);
    this.pos.addScaledVector(eye, near * (Math.exp(-dt * 17) - Math.exp(-dt * (near > 0 ? 45 : 8))));
    const now = palm.compose(this.pos, this.rot, ONE).premultiply(inv);
    if (this.pos.distanceTo(pos) < .03 && this.#backOff(now, at.setFromMatrixPosition(now), ready, n, { skin, room: 0, reach: .012, limit: .01 })) this.pos.copy(at).applyMatrix4(this.world);
    // The fingers are laid on the surface from wherever the palm is now.
    this.contacts = [];
    if (on) {
      contact.floor = this.#table(inv);
      // Begin a little before the point where each finger touched in the last frame.
      const last = this.touched ??= {}, bend = CURL.map((c, i) => REACH[i] + (c - REACH[i]) * (1 - .75 * this.air));
      for (const name of FINGERS) {
        const start = name === 'thumb' ? contact.unclench(name, now, REACH, skin) : REACH;
        this.contacts.push(...contact.close(name, now, deg, start, bend, { skin, step: 4, tries: 16, grain: .0008, from: 1, skip: last[name] < 1 ? Math.max(0, last[name] - .1) : 0 }));
        last[name] = contact.first;
      }
      contact.floor = null;
    }
    // Curling in is smooth, but making way for the surface is immediate.
    const soft = 1 - Math.exp(-dt * (on ? 26 : 18)), fast = 1 - Math.exp(-dt * 150);
    for (let i = 0; i < 23; i++) { const d = deg[i] - this.angles[i]; this.angles[i] += d * (on && d * (CURL[i] - REACH[i]) < 0 ? fast : soft); }
  }

  // Move a palm pose (object space, position `at`) out of the object, first met first. Gives up beyond `reach`.
  #backOff(palm, at, angles, n, { skin, room, reach, limit = .04 }) {
    const { contact } = this.item, near = memo(), from = at.clone();
    let moved = false;
    for (let i = 0; i < 10; i++) {
      const g = contact.clearance(palm, angles, { skin, limit, step: 6, seen: near }), by = room + .0004 - g;
      if (g > room) return moved;
      at.addScaledVector(contact.away.dot(n) > -.3 ? contact.away : n, by);
      if (at.distanceTo(from) > reach) { palm.setPosition(at.copy(from)); return false; }
      palm.setPosition(at);
      for (let k = 0; k < near.travel.length; k++) near.travel[k] += by;
      moved = true;
    }
    return moved;
  }

  // Face and finger direction for one way of reaching a point.
  #lay({ bias, turn }, nW, want, n, f) {
    n.copy(nW).lerp(v3(0, 1, 0), bias).normalize();
    f.copy(want).addScaledVector(n, -want.dot(n)).normalize().applyAxisAngle(n, turn);
  }

  #approach(p, nW, want, tilt0, inv, eye) {
    const { bvh } = this.item, n = v3(), f = v3(), dir = v3(), q = v3(), back = v3(), view = eye.clone().sub(p).normalize();
    let best = null;
    for (const bias of nW.y > .85 ? [0] : [0, .45, .9]) for (const turn of [0, .6, -.6, 1.2, -1.2, 2, -2]) {
      this.#lay({ bias, turn }, nW, want, n, f);
      for (const more of [0, 22, 45]) {
        const tilt = (tilt0 + more) * Math.PI / 180, old = this.way;
        dir.copy(f).multiplyScalar(Math.cos(tilt)).addScaledVector(n, -Math.sin(tilt));
        let cost = bias * .5 + Math.abs(turn) * .3 + more * .008 + Math.max(0, -dir.dot(view) - .35) * 1.5;
        if (old && old.bias === bias && old.turn === turn && old.more === more) cost -= .2;
        if (best && cost >= best.cost) continue;
        // From the fingertips back to the elbow the way must be open: deep inside, distances cannot tell in from out.
        const o = q.copy(p).addScaledVector(n, .022).applyMatrix4(inv), d = back.copy(dir).negate().transformDirection(inv), open = bvh.ray(o.x, o.y, o.z, d.x, d.y, d.z);
        if (open < .42) { cost += 2 + (.42 - open) * 5; if (best && cost >= best.cost) continue; }
        // Palm, wrist and forearm as four balls behind the fingertips.
        for (const [s, r] of [[.1, .028], [.18, .042], [.27, .05], [.36, .05]]) {
          q.copy(p).addScaledVector(dir, -s).addScaledVector(n, .022);
          let room = q.y - r;
          if (room > 0) { const o = q.clone().applyMatrix4(inv); room = Math.min(room, bvh.distance(o.x, o.y, o.z, r + .02) - r); }
          cost += Math.max(0, .008 - room) * 30;
          if (best && cost >= best.cost) break;
        }
        if (!best || cost < best.cost) best = { cost, bias, turn, more, tilt };
      }
    }
    return best;
  }

  #pad(shape) {
    if (this.padOf === shape) return this.padAt;
    const out = v3();
    for (const f of ['index', 'middle']) out.addScaledVector(v3(.014, 0, 0).applyMatrix4(this.hand.chain(f, shape)[3]).add(v3(0, 0, .0062)), .5);
    this.padOf = shape;
    return (this.padAt = out);
  }

  // Average the surface normal over a patch about the size of the finger pads.
  #normal(p, r, out, d) {
    const { bvh } = this.item, n = v3(), u = v3(), v = v3(), s = v3();
    bvh.smooth(out);
    if (out.dot(d) > 0) out.negate();
    u.crossVectors(out, Math.abs(out.y) > .9 ? v3(1, 0, 0) : v3(0, 1, 0)).normalize(); v.crossVectors(out, u);
    const sum = out.clone();
    for (let i = 0; i < 10; i++) {
      const a = i * 2.39996, q = r * Math.sqrt((i + .5) / 10);
      s.copy(p).addScaledVector(u, q * Math.cos(a)).addScaledVector(v, q * Math.sin(a)).addScaledVector(out, r * .3);
      bvh.distance(s.x, s.y, s.z, r * 2);
      if (bvh.hit < 0) continue;
      bvh.smooth(n);
      if (n.dot(out) > -.2) sum.add(n);
    }
    return out.copy(sum).normalize();
  }
}
