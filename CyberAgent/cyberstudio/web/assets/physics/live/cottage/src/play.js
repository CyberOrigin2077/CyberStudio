// What the hand does: hover, reach, close, hold, let go, and stroke.
//
// A grip may `gather` cloth: { base, up, axis, height, width, squeeze, stretch }. The fold is
// drawn out of the surface as the fingers close, stretches as the load comes on, and the
// object hangs from it.
import * as T from '../vendor/three/three.module.js';
import { CHAINS, FINGERS, POSES } from './hand.js';
import { Contact, bar, memo } from './contact.js';
import { bvhOf, pointsOf } from './bvh.js';
import { Body } from './body.js';
import { Part } from './part.js';
import { Loose } from './loose.js';
import { reflect } from './mirror.js';
import { palmBasis, pose } from './grips.js';

const { clamp, smoothstep } = T.MathUtils;
const ease = (a, b, x) => smoothstep(x, a, b);
// The open hand and the start of the forearm as a few balls in the frame of the palm: place, radius.
const BALLS = [[.15, .02, .012, .03], [.14, -.03, .022, .03], [.1, -.045, .03, .03], [.07, .055, .045, .036], [.035, .082, .06, .018], [.05, 0, .012, .058], [-.04, 0, 0, .042], [-.13, 0, 0, .042]];
const v3 = (a = 0, b = 0, c = 0) => new T.Vector3(a, b, c);
const ONE = v3(1, 1, 1);
const DEEP = .0008, FAST = 2.4, CALM = 1.4, WRIST = 10;      // metres: how deep a finger may sink in on its way without making room; metres per second in the air, and on the way over to stroke; radians per second

// Stroking: how the hand looks in the air, and where each finger starts from and curls to.
const LAID = pose({ thumb: [-14, -6, 4, -2, -6], index: [-16, 3, 20, -10], middle: [-18, 0, 20, -10], ring: [-18, -3, 20, -10], little: [-15, -7, 20, -10] });
const REACH = pose({ thumb: [-10, -8, -6, 0, 4], index: [8, 3, 4, -2], middle: [8, 0, 4, -2], ring: [8, -3, 4, -2], little: [8, -7, 4, -2] });
const CURL = pose({ thumb: [-22, -2, 26, -4, -22], index: [-46, 2, 46, -26], middle: [-48, 0, 46, -26], ring: [-50, -2, 48, -26], little: [-50, -5, 50, -28] });
const LONG = ['index', 'middle', 'ring', 'little'];

/** Turn direction `a` by the share `t` of its angle to `b`: about `axis` if that is more than `round`, else the short way. */
function swing(a, b, t, axis, round = 3.1) {
  const w = a.angleTo(b);
  return w < 1e-4 ? a.copy(b) : a.applyAxisAngle(w > round ? axis : v3().crossVectors(a, b).normalize(), w * t).normalize();
}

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
    this.stood = new T.Matrix4();                 // where the rest of it stands while one piece is away
    this.part = null;                            // that piece
    this.capsules = hand.capsules.map(c => ({ ...c, A: v3(), B: v3() }));
    this.give = new Float32Array(23); this.slip = v3();      // how far fingers and palm make room on their way
    this.ray = new T.Raycaster();
    this.lift = 0;
    this.contacts = [];
  }

  /** Work out what touching and lifting an object takes. Slow, so best done while something else is in the picture. */
  prepare(item) {
    if (item.bvh) return;
    const { spec, root } = item;
    root.matrixAutoUpdate = false;
    root.matrix.identity(); root.updateMatrixWorld(true);
    item.contact = new Contact(this.hand, bvhOf(root, spec.collide ?? (() => true)));
    item.body = item.whole = new Body(pointsOf(root), spec.mass ?? .3, spec.body);
    item.parts = new Map();
    item.grips = spec.grips.map(g => ({
      ...g, palmM: g.palmM ?? palmBasis(g.palm), at: v3(...g.at),
      approach: g.approach ? v3(...g.approach).normalize() : null, solids: g.bars?.map(b => bar(...b)) ?? null,
      gather: g.gather ? { width: .09, squeeze: .6, stretch: .04, height: .05, ...g.gather, base: v3(...g.gather.base), up: v3(...(g.gather.up ?? [0, 1, 0])).normalize(), axis: v3(...g.gather.axis).normalize() } : null,
    }));
    for (const g of item.grips) {
      g.approach ??= v3().setFromMatrixColumn(g.palmM, 2);
      if (!g.part) continue;
      const names = [g.part].flat(), id = names.join();
      if (!item.parts.has(id)) item.parts.set(id, new Part(root, names, this.hand, { mass: g.mass, collide: spec.collide, ...g.body }));
      g.piece = item.parts.get(id);
    }
    item.bvh = item.contact.bvh;
    if (spec.loose) item.loose = new Loose(item, this.hand);
  }

  /** Swap in a loaded object: { spec, root, extras }. */
  use(item) {
    this.#returned();
    this.item?.root.removeFromParent();
    this.item = item;
    const { spec, root } = item;
    this.prepare(item);
    this.studio.scene.add(root);
    this.home();
    this.settled = true;
    this.state = 'free'; this.grip = null; this.held = 0; this.contacts = [];
    this.pressed = this.wanted = false; this.near = this.last = null; this.tug = null; this.rising = this.down = null;
    this.pacing = { mean: v3(), size: 0 };
    this.round = { k: 0, first: 0, flow: 1, stuck: 0, tries: 0, out: v3(), at: v3(), was: v3(), way: v3() };
    this.give.fill(0); this.slip.set(0, 0, 0);
    this.squeeze = 0; this.depth = this.lastN = this.heading = this.face = this.way = null; this.stroking = this.push = this.sinkIn = 0; this.air = 1; this.sight = null; this.touched = {};
  }

  home() {
    this.item.loose?.reset();
    const { spec, body, root } = this.item;
    body.stand(new T.Quaternion().setFromEuler(new T.Euler(...(spec.rest?.euler ?? [0, 0, 0]).map(T.MathUtils.degToRad))), ...(spec.rest?.at ?? [0, 0]));
    body.matrix(this.world);
    this.place.copy(this.world);
    root.matrix.copy(this.world); root.updateMatrixWorld(true);
  }

  setMode(mode) {
    if (mode === this.mode) return;
    if (this.state === 'hold' || this.state === 'reach' || this.mode === 'touch') this.release();
    else if (this.state === 'free' && mode === 'touch' && this.settled && this.last) this.#withdraw(this.last);
    this.mode = mode;
    this.sight = null;
    this.coming = mode === 'touch' ? 1e-3 : 0;   // seconds on its way over from another pose
    this.pace = CALM;
  }

  // Waiting close about the object, the hand leaves the way it would have come in, before it does something else.
  #withdraw(g) {
    const m = new T.Matrix4().compose(this.pos, this.rot, ONE).premultiply(this.world.clone().invert());
    if (this.item.contact.clearance(m, this.angles, { limit: .04, step: 7 }) > .03) return;
    this.grip = { g, start: this.angles.slice(), back: v3().copy(g.approach).negate() };
    this.state = 'away'; this.t = 0; this.from = this.#snapshot();
  }
  _away(dt) { if (this.t > .22) this.t = 1; this._open(dt); }

  // ------------------------------------------------------------ input

  /** Pointer in normalised device coordinates. */
  move(x, y) { this.pointer.set(x, y); }
  /** Is the pointer on the object, or close enough to a grip to take it? */
  over() {
    const away = this.part && this.state === 'hold', m = this.part && !away ? this.stood : this.world, inv = m.clone().invert();
    if (away) {
      const { clientWidth: w, clientHeight: h } = this.studio.renderer.domElement, s = this.part.body.hold.grip.clone().applyMatrix4(m).project(this.studio.camera);
      if (Math.hypot((s.x - this.pointer.x) * w / 2, (s.y - this.pointer.y) * h / 2) < (this.grip.g.catch ?? 170)) return true;
    } else if (this.mode !== 'touch') { const b = this.#nearest(); if (b && b.px < (b.g.catch ?? 170)) return true; }
    this.ray.setFromCamera(this.pointer, this.studio.camera);
    const o = this.ray.ray.origin.clone().applyMatrix4(inv), d = this.ray.ray.direction.clone().transformDirection(inv);
    return (away ? this.part.contact : this.item).bvh.ray(o.x, o.y, o.z, d.x, d.y, d.z) < Infinity;
  }
  /** Close on the grip nearest to the pointer: at once, or as soon as the hand is free and there and the object stands. */
  press() {
    this.pressed = true;
    if (this.mode === 'touch') return;
    this.wanted = true; this.waited = 0;
    if (this.state === 'free' && this.settled) this._free(0);
  }
  release() {
    this.pressed = this.wanted = false;
    if (this.state === 'hold') this.item.loose ? this.#putDown() : this.#drop();
    else if (this.state === 'reach') { this.state = 'open'; this.t = 0; this.#returned(); this.from = this.#snapshot(); }
  }

  #snapshot() { return { pos: this.pos.clone(), rot: this.rot.clone(), angles: this.angles.slice(), world: this.world.clone(), x: this.item.body.x.clone() }; }

  /** Where palm and fingers end up for a grip, in object space: `lifted` in the air, `low` while everything stands on the table. */
  solve(g) {
    const { contact: all, spec } = this.item, own = g.piece?.contact ?? all, skin = g.skin ?? spec.soft?.grip ?? 0;
    own.floor = null; own.solids = g.solids;
    const lifted = own.grip({ palm: g.palmM, start: g.start, goal: g.goal, approach: g.approach, seat: g.seat ?? 0, skin });
    all.floor = this.#table(this.world.clone().invert()); all.solids = g.solids;
    const low = all.grip({ palm: lifted.palm, start: g.start, goal: g.goal, skin });
    all.floor = all.solids = null;
    this.#wait(g, low, lifted);
    // A finger that keeps pulling once the object is up, such as on a trigger.
    let pulled = null;
    if (g.squeeze) {
      pulled = Float32Array.from(lifted.angles);
      own.close(g.squeeze.finger, lifted.palm, pulled, lifted.angles, g.goal, { skin: skin - g.squeeze.depth });
    }
    own.solids = null;
    return { lifted, low, pulled };
  }

  // Fingers that go under a thing have no room there while it stands on the table: till it rises they wait in a pose of their own.
  #wait(g, low, lifted = null) { if (g.resting) for (const a of [low.angles, low.start, lifted?.start]) a?.set(g.resting.slice(7), 7); }

  // Solve in object space, then act the solution out.
  #begin(g) {
    const t0 = performance.now(), { lifted, low, pulled } = this.solve(g);
    this.solveMs = performance.now() - t0;
    if (g.piece) {
      this.part = g.piece;
      this.stood.copy(this.world);
      this.part.body.put(this.world);
      this.item.body = this.part.body;
    }
    const { body } = this.item;
    this.grip = { g, lifted, low, pulled, start: (g.piece ? low : lifted).start, back: v3().copy(g.approach).negate() };
    this.contacts = lifted.contacts;
    this.tug = g.gather ? { ...g.gather, k: 0, speed: 0, load: 0, to: v3(), extra: v3() } : null;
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
    this.aim = p.clone(); this.owed = v3();
    this.seen = this.pointer.clone();
    body.hold = {
      grip: at, goal: p.clone(), turn: body.q.clone(), hz: g.hz ?? spec.hz ?? 7, damp: g.damp ?? spec.damp ?? .8,
      pull: g.pull ?? spec.pull ?? 11, hinge: g.hinge ? { ...g.hinge, axis: v3(...g.hinge.axis).normalize() } : null, speed: spec.speed,
    };
    body.asleep = false;
    this.turn0 = body.q.clone();
    const e = g.present ?? spec.present;
    // Present the good side. Without one it turns back to the way it faced at first: put down askew again and again,
    // it would else end up with its back to the viewer.
    this.turn1 = e ? new T.Quaternion().setFromEuler(new T.Euler(e[0] * Math.PI / 180, e[1] * Math.PI / 180, e[2] * Math.PI / 180, 'YXZ')) : body.rest.clone();
    this.state = 'hold';
    this.held = 0;
    this.ground = p.y;
    this.offset = lifted.palm;
  }

  #drop() {
    const { body } = this.item;
    body.hold = null; body.asleep = !!this.part;
    this.squeeze = 0;
    if (body.v.length() > 2.4) body.v.setLength(2.4);
    if (this.part) this.#sendBack();
    this.state = 'open';
    this.t = 0;
    this.from = this.#snapshot();
    this.contacts = [];
  }

  // ------------------------------------------------------------ putting down

  // Something with a loose part is not dropped: the hand takes it over to its place, down, and only then opens.
  #putDown() {
    const { item } = this, { body, loose } = item, { hold } = body, { g, lifted } = this.grip, to = loose.place(this);
    const x1 = body.com.clone().applyMatrix4(to.world), q1 = new T.Quaternion().setFromRotationMatrix(to.world), side = Math.hypot(x1.x - body.x.x, x1.z - body.x.z), turn = body.q.angleTo(q1);
    // Over the other part it stays high until it is where it goes down.
    const high = to.on ? x1.y + to.clear : to.aside ? Math.max(body.x.y, x1.y + loose.height(this) + .5 * body.size.x * Math.sin(Math.min(turn, .5))) : null;
    const over = high === null ? 0 : clamp(.16 + 2.2 * side + .22 * turn, .18, .5), fall = (high ?? body.x.y) - x1.y;
    this.down = { ...to, hold, x0: body.x.clone(), q0: body.q.clone(), x1, q1, v: body.v.clone().clampLength(0, 1.2), w: body.w.clone().clampLength(0, 6), high, over, level: Math.max(over, clamp(.14 + .3 * turn, .16, .34)), time: over + clamp(.17 + 1.5 * fall, .2, .46) };
    this.down.v.y = Math.max(0, this.down.v.y);
    body.hold = null; body.asleep = true;
    this.squeeze = 0;
    // The fingers make room for what it will stand on.
    const { contact } = item, inv = to.world.clone().invert(), solids = contact.solids;
    contact.floor = this.#table(inv); contact.solids = g.solids;
    this.grip.low = contact.grip({ palm: lifted.palm, start: g.start, goal: g.goal, skin: g.skin ?? item.spec.soft?.grip ?? 0 });
    contact.floor = null; contact.solids = solids;
    this.#wait(g, this.grip.low);
    this.state = 'lay'; this.t = 0;
  }
  _lay(dt) {
    const { body } = this.item, d = this.down, t = this.t, soft = t * Math.exp(-28 * t), { x0, x1 } = d;
    const a = d.over ? ease(0, d.over, t) : ease(0, d.time, t), b = ease(d.over, d.time, t), top = d.high ?? x0.y;
    body.x.set(x0.x + (x1.x - x0.x) * a, d.over ? top + (x1.y - top) * b + (x0.y - top) * (1 - ease(0, d.over, t)) : top + (x1.y - top) * b, x0.z + (x1.z - x0.z) * a).addScaledVector(d.v, soft);
    body.q.copy(d.q0).slerp(d.q1, ease(0, d.level, t));
    const w = d.w.length();
    if (w > 1e-4) body.q.premultiply(new T.Quaternion().setFromAxisAngle(v3().copy(d.w).divideScalar(w), w * soft));
    if (!d.on) body.x.y += Math.max(0, -body.lowest());          // no corner through the table while it is not level yet
    d.left = body.x.y - x1.y;
    if (t < d.time) return body.matrix(this.world);
    // Down. What the hand held is a thing lying there now, and the frame is that of the rest again.
    this.world.copy(d.world);
    this.from = this.#snapshot();
    this.from.back = this.grip.back.clone().transformDirection(this.world);
    this.item.loose.settle(this, d.on);
    this.from.x.copy(this.item.body.x);
    this.state = 'open'; this.t = 0;
    this.down = null; this.contacts = [];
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
    if (this.state !== 'free' || this.part) this.sight = null;
    this[`_${this.state}`](dt);
    this.#pull(dt);
    item.body.step(dt);
    item.loose?.keep(this, dt);
    this.#recover(dt);
    if (!item.body.asleep || item.body.hold || this.rising) item.body.matrix(this.world);
    if (item.loose && !item.loose.on && !this.part && (item.body.hold || this.state === 'lay')) item.loose.follow(this.world);
    this.settled = item.body.asleep && !item.body.hold && !this.rising && this.state !== 'lay';
    this.place.copy(this.part ? this.stood : this.settled || this.state !== 'free' ? this.world : this.#standing().world);
    if (this.state === 'hold' || this.state === 'lay') this.#ride(dt);
    else if (this.state === 'open' || this.state === 'away') this.#leave(dt);
    else if (this.part) this.#outside(dt);       // a piece on its way back has the right of way
    this.part?.move(this.stood, this.world);
    item.root.matrix.copy(this.part ? this.stood : this.world);
    item.root.updateMatrixWorld(true);
    this.palm.compose(this.pos, this.rot, ONE);
    this.hand.setAngles(this.angles);
    this.hand.place(this.palm);
    this.#caps();
    reflect(this);
    const at = this.pos.clone();
    this.busy = this.#touchSoft(dt);
    // An object that keeps the free hand clear of itself does not make it leap either.
    if (this.state === 'free' && this.pos.distanceTo(at) > this.#pace() * dt) { this.pos.sub(at).setLength(this.#pace() * dt).add(at); this.hand.place(this.palm.setPosition(this.pos)); this.#caps(); }
    let moved = before.pos.distanceTo(this.pos) + .1 * before.rot.angleTo(this.rot);
    for (let i = 0; i < 23; i++) moved = Math.max(moved, Math.abs(before.angles[i] - this.angles[i]) * .0012);
    for (let i = 0; i < 16; i++) moved = Math.max(moved, Math.abs(w0.elements[i] - this.world.elements[i]) * (i < 12 ? .3 : 1));
    this.moved = moved;
    return this.busy ? Math.max(moved, .001) : moved;
  }

  /** Which way a mesh of the object has gone: with the hand, or not at all while only a piece is away. */
  worldOf(mesh) { return this.part && !this.part.has(mesh) ? this.stood : this.world; }
  /** How far what the hand holds is off its place, in metres. */
  raised() { const { body } = this.item; return this.part ? body.x.y - body.x0.y : body.lowest(); }

  // A piece goes back to its place by itself: across, then down.
  #sendBack() {
    const b = this.part.body, far = Math.hypot(b.x.x - b.x0.x, b.x.z - b.x0.z);
    this.rising = { t: -.2, time: .3 + Math.min(.5, .8 * far), x: b.x.clone(), q: b.q.clone() };       // the fingers open first
  }
  #comeBack(dt) {
    const r = this.rising, b = this.part.body, u = clamp((r.t += dt) / r.time, 0, 1), over = ease(0, .72, u), down = Math.max(0, (u - .3) / .7) ** 2;
    b.x.set(r.x.x + (b.x0.x - r.x.x) * over, r.x.y + (b.x0.y - r.x.y) * down, r.x.z + (b.x0.z - r.x.z) * over);
    b.q.copy(r.q).slerp(b.rest, ease(0, .85, u));
    b.matrix(this.world);
    if (u >= 1) this.#returned();
  }
  #returned() {
    if (!this.part) return;
    this.part.back();
    this.world.copy(this.stood);
    this.item.body = this.item.whole;
    this.part = this.rising = null;
  }

  // A toppled object hops back onto its feet, so every grip stays reachable.
  #recover(dt) {
    if (this.part) { if (this.rising) this.#comeBack(dt); return; }
    const { body } = this.item;
    if (this.state !== 'free' || body.hold) { this.rising = null; return; }
    if (!body.asleep && !this.rising) return;
    if (!this.rising) {
      const to = this.#standing();
      if (to.up > .999) return;
      this.rising = { t: -.35, x0: body.x.clone(), q0: body.q.clone(), x1: to.x, q1: to.q };
    }
    const r = this.rising;
    r.t += dt / .55;
    const u = ease(0, 1, r.t);
    body.x.lerpVectors(r.x0, r.x1, u); body.x.y += Math.sin(Math.PI * u) * this.item.spec.scale * .18;
    body.q.copy(r.q0).slerp(r.q1, u);
    body.x.y += Math.max(0, -body.lowest());                 // no corner through the paper on the way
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
    for (const p of x.piles ?? []) p.update(this.studio.renderer, this.capsules, this.worldOf(p.mesh), this.studio.camera, dt, { dent: (d.depth ?? 0) * this.sinkIn, width: d.width ?? .03 });
    // A steady flame ('glow') may go on burning over a finished still; anything else keeps the picture live.
    const busy = x.update?.(dt, this);
    return !!busy && busy !== 'glow';
  }

  // An object on a hinge turns about the fingertips: what undoes that part of its turn `q`, so the hand itself stays put.
  #loose(q) {
    const { axis: a } = (this.item.body.hold ?? this.down.hold).hinge, r = this.turn0.clone().conjugate().multiply(q);
    return r.setFromAxisAngle(a, -2 * Math.atan2(r.x * a.x + r.y * a.y + r.z * a.z, r.w));
  }

  // The hand is welded to the object while it holds it, so contact never slips.
  #ride(dt) {
    const { q } = this.item.body, hold = this.item.body.hold ?? this.down?.hold, m = this.world.clone(), fade = Math.exp(-dt * 40);
    if (hold?.hinge) {
      const p = hold.grip;
      m.multiply(new T.Matrix4().makeTranslation(p.x, p.y, p.z)).multiply(new T.Matrix4().makeRotationFromQuaternion(this.#loose(q))).multiply(new T.Matrix4().makeTranslation(-p.x, -p.y, -p.z));
    }
    m.multiply(this.offset).decompose(this.pos, this.rot, v3());
    if (this.tug) this.pos.add(this.tug.extra.clone().applyQuaternion(this.item.body.q));
    this.pos.add(this.slip.multiplyScalar(fade));
    // Lifted at one side a thing tips up there first, and that is where the fingers go under it.
    const { low, lifted } = this.grip, { resting } = this.grip.g, up = resting && hold ? v3().copy(hold.grip).applyMatrix4(this.world).y - this.ground : this.raised(), rise = resting ? ease(.008, .032, up) : ease(.004, .035, up);
    this.rise = this.down ? Math.min(this.rise, ease(.004, .035, (this.down.left ?? 1) - (this.down.on ? .02 : 0))) : Math.max(this.rise ?? 0, rise);
    const { squeeze } = this.grip.g, full = this.grip.pulled ?? lifted.angles;
    this.squeeze = squeeze ? ease(squeeze.after, squeeze.after + (squeeze.time ?? .22), this.held) : 0;
    for (let i = 0; i < 23; i++) {
      const up = lifted.angles[i] + (full[i] - lifted.angles[i]) * this.squeeze;
      this.angles[i] = low.angles[i] + (up - low.angles[i]) * this.rise + (this.give[i] *= fade);
    }
  }

  #follow(pos, rot, angles, dt, speed = 13) {
    const a = 1 - Math.exp(-dt * speed * 1.15);
    this.#glide(pos, rot, dt, speed, WRIST);
    for (let i = 0; i < 23; i++) this.angles[i] += (angles[i] - this.angles[i]) * a;
  }

  #glide(pos, rot, dt, speed, most = Infinity) {
    const k = 1 - Math.exp(-dt * speed);
    this.pos.lerp(pos, k);
    this.rot.slerp(rot, Math.min(k, most * dt / Math.max(this.rot.angleTo(rot), 1e-6)));
  }

  // Once the pointer, the view and the object have been still for so long, the hand is too:
  // the last small corrections could go on undoing each other for ever.
  #rests(dt, after) {
    const e = this.studio.camera.matrixWorld.elements, w = this.world.elements;
    const sight = [this.pointer.x, this.pointer.y, this.pressed ? 1 : 0, e[8], e[9], e[12], e[13], e[14], w[0], w[12], w[13], w[14]];
    this.resting = this.sight?.every((x, i) => Math.abs(x - sight[i]) < 1e-5) ? this.resting + dt : 0;
    this.sight = sight;
    return this.resting > after;
  }

  _free(dt) {
    if (this.part) return;                       // until it is back in its place
    if (this.mode === 'touch') return this.#stroke(dt);
    this.stroking = 0;
    if (this.#rests(dt, this.moved < 5e-4 ? 1 : 4) && this.settled && !this.wanted) return;
    const cam = this.studio.camera, best = this.#nearest();
    this.near = null;
    if (!best) return;
    const { g, at, px } = best, m = this.place.clone().multiply(g.palmM), pos = v3(), rot = new T.Quaternion();
    m.decompose(pos, rot, v3());
    // It stays with the pointer; told to close, it first goes to the grip.
    const d = this.wanted ? v3() : this.#onPlane(at, v3()).sub(at), r = g.snap ?? this.item.spec.snap ?? .035, pace = this.wanted ? FAST + .9 * this.#big() : FAST;
    const away = d.length(), off = 1 - Math.exp(-((away / r) ** 2));
    d.multiplyScalar(off);
    const back = v3().copy(g.approach).transformDirection(this.place).negate();
    pos.add(d).addScaledVector(back, (g.hover ?? .05) + .25 * Math.min(away, .1));
    const angles = Float32Array.from(g.start);
    if (g.resting) angles.set(g.resting.slice(7), 7);
    const open = clamp(away / (r * 5), 0, 1);
    for (let i = 0; i < 23; i++) angles[i] += (POSES.rest[i] - angles[i]) * open;
    this.#clear(pos, rot, angles, back);
    const big = this.#big() > .5;
    if (big) this.#before(pos, rot, ease(.1, .6, off));
    const left = this.pos.distanceTo(pos), goal = pos.clone(), was = this.pos.clone(), turn = this.rot.clone(), bent = this.angles.slice();
    // From grip to grip the hand goes in an arc, outwards first.
    this.#detour(pos.addScaledVector(back, .5 * clamp(left - .05, 0, .3)), left);
    const far = pos.sub(this.pos).length(), share = Math.min(1, pace * dt / (far * (1 - Math.exp(-dt * 13)) + 1e-9)), way = pos.clone().multiplyScalar(share * (1 - Math.exp(-dt * 13)));
    pos.multiplyScalar(share).add(this.pos);
    this.#follow(pos, rot, angles, dt);
    const passing = big && this.#passing(was, goal, off, dt);
    this.#outside(dt);
    this.#overPaper();
    if (passing) this.round.k = 0; else this.#goRound(was, way, goal, left, dt);
    this.#calm(was, turn, bent, dt);
    if (px < (g.catch ?? 170)) this.near = g;
    if (this.wanted && this.settled && (left < .12 || (this.waited += dt) > 2.5)) { this.wanted = false; this.#begin(g); }
  }

  // A while after the pointer stopped, what still goes back and forth without getting anywhere fades away.
  #calm(was, turn, bent, dt) {
    const step = v3().copy(this.pos).sub(was), { mean } = this.pacing, a = 1 - Math.exp(-6 * dt), late = ease(.8, 1.3, this.resting);
    mean.lerp(step, a); this.pacing.size += (step.length() - this.pacing.size) * a;
    if (!late) return;
    const keep = 1 - late * (1 - clamp(1.5 * mean.length() / (this.pacing.size + 1e-6) - .5, 0, 1));
    this.pos.lerpVectors(was, this.pos, keep); this.rot.slerpQuaternions(turn, this.rot, keep);
    for (let i = 0; i < 23; i++) this.angles[i] = bent[i] + (this.angles[i] - bent[i]) * keep;
  }

  // Level with a grip, but away from it, may be inside a big thing or behind it. There the hand stays on the viewer's side:
  // it comes forward for what is at its goal and for what is on the way, in good time. Only close to its grip may it reach
  // around an edge.
  #before(goal, rot, share) {
    const sight = v3().copy(this.studio.camera.position).sub(goal), far = Math.min(sight.length() - .4, 2 * this.#big()), aside = v3().copy(this.pos).sub(goal);
    aside.addScaledVector(sight.normalize(), -aside.dot(sight));
    const wide = aside.length();
    let lift = share && share * this.#cover(goal, rot, sight, far, .012);
    for (const ahead of [.05, .14, .3]) {
      const part = ease(.1, .25, wide - ahead);
      if (part) lift = Math.max(lift, part * this.#cover(v3().copy(goal).addScaledVector(aside, 1 - ahead / wide), rot, sight, far, .012, lift));
    }
    goal.addScaledVector(sight, lift);
  }
  // On its way it waits with going sideways until it is far enough out.
  #passing(was, goal, off, dt) {
    const sight = v3().copy(this.studio.camera.position).sub(this.pos), far = Math.min(sight.length() - .4, 2 * this.#big()), to = v3().copy(goal).sub(this.pos), most = 3.4 * dt;
    const share = Math.max(ease(.1, .6, off), ease(.1, .25, to.addScaledVector(sight.normalize(), -to.dot(sight)).length())), s = share && share * this.#cover(this.pos, this.rot, sight, far, .006);
    if (s > most) this.pos.copy(was).addScaledVector(sight, most); else this.pos.addScaledVector(sight, s);
    return share > .9;
  }
  // How much nearer to the viewer a hand there is clear of everything it would be in or behind, looked for from the viewer's side.
  #cover(pos, rot, sight, far, room, most = 0) {
    const { bvh } = this.item, inv = this.world.clone().invert(), m = new T.Matrix4().compose(pos, rot, ONE).premultiply(inv), d = v3().copy(sight).transformDirection(inv), p = v3();
    for (const [x, y, z, r] of BALLS) {
      p.set(x, y, z).applyMatrix4(m);
      const gap = t => bvh.distance(p.x + d.x * t, p.y + d.y * t, p.z + d.z * t, .3, .2) - r - room;
      for (let t = far, free = far; t > most;) {
        const g = gap(t);
        if (g < 0) { for (let i = 0; i < 5; i++) { const half = (t + free) / 2; if (gap(half) < 0) t = half; else free = half; } most = free; break; }
        free = t; t -= Math.max(g, .01);
      }
    }
    return most;
  }

  #big() { const { size } = this.item.body; return Math.min(1.2, Math.max(size.x, size.y, size.z)); }
  /** Metres per second that still look like a movement and not like a leap: the view is wider about a big thing. */
  #pace() { return 3 + 3 * this.#big(); }

  #detour(pos, left) { const r = this.round; pos.lerp(this.pos, r.first).addScaledVector(r.out, r.k * clamp(left / .15, 0, 1)); }

  // On its way the hand may run into the object and hang there. Then it first draws back, towards the viewer and the side
  // it has to go to, and passes round the outside; further out each time that is not enough.
  #goRound(was, way, goal, left, dt) {
    // What counts is where it was a frame ago, after the object too had its say.
    const r = this.round, step = r.way.length(), done = r.way.dot(v3().copy(was).sub(r.was));
    r.k *= Math.exp(-3.5 * dt); r.first *= Math.exp(-6 * dt);
    r.was.copy(was); r.way.copy(way);
    if (left < .06 || r.at.distanceTo(goal) > .15) r.tries = 0;
    r.flow = step > 1e-3 ? T.MathUtils.damp(r.flow, clamp(done / (step * step), -1, 1), 14, dt) : 1;
    r.stuck = left > .15 && r.first < .25 && r.flow < .4 ? r.stuck + dt : 0;
    if (r.stuck < .05 || r.tries > 4) return;
    const { body } = this.item, mid = v3().copy(body.com).applyMatrix4(this.world), flat = p => v3().copy(p).sub(mid).setY(0).divideScalar(.5 * Math.hypot(body.size.x, body.size.z)).clampLength(0, 1);
    r.k = clamp(.45 * Math.max(body.size.x, body.size.y, body.size.z), .05, .4) * (1 + .5 * r.tries++); r.first = 1;
    const out = flat(this.pos).normalize();
    r.out.copy(this.studio.camera.position).sub(mid).normalize().add(flat(goal));
    r.out.addScaledVector(out, .7 - Math.min(0, r.out.dot(out))).normalize();          // never through the middle
    r.stuck = 0; r.flow = 1; r.at.copy(goal);
  }

  // Closest grip to the pointer on screen, with a little loyalty to the current one.
  #nearest() {
    const cam = this.studio.camera, w = this.studio.renderer.domElement.clientWidth / 2, h = this.studio.renderer.domElement.clientHeight / 2;
    const { loose } = this.item, some = this.item.grips.filter(g => g.mode === this.mode && (g.when === undefined || (g.when === 'on') === loose.on));
    // Of two parts it takes the one that is pointed at, if there is a way to.
    const own = loose ? loose.pointed(this, some) : some, all = own.map(g => {
      const at = g.at.clone().applyMatrix4(this.place), s = at.clone().project(cam), x = (s.x - this.pointer.x) * w, y = (s.y - this.pointer.y) * h;
      return { g, at, x, y, px: Math.hypot(x, y) };
    });
    let best = all.reduce((a, b) => a && a.px <= b.px ? a : b, null);
    // The one in use keeps a lead, but never so much that a close neighbour could not be reached.
    const last = all.find(b => b.g === this.last);
    if (last) {
      const lead = last === best ? 40 : Math.min(40, .35 * Math.hypot(last.x - best.x, last.y - best.y));
      if (last.px - lead <= best.px) { best = last; best.px -= lead; }
    }
    this.last = best?.g;
    return best;
  }

  // A hand under way in the air slides around the object: what it would pass through pushes it aside.
  #outside(dt) {
    const { contact } = this.part ?? this.item, m = new T.Matrix4(), inv = this.world.clone().invert(), at = () => m.compose(this.pos, this.rot, ONE).premultiply(inv), was = this.pos.clone();
    for (let i = 0; i < 3; i++) {
      const g = contact.gap(1, at(), .02, 0, 3);
      if (g > 0) break;
      this.pos.addScaledVector(v3(contact.nx, contact.ny, contact.nz).transformDirection(this.world), .002 - g);
    }
    at();
    for (const f of FINGERS) {
      const free = contact.dodge(f, m, this.angles, 0, 0);
      if (free) for (const j of CHAINS[f]) this.angles[j] += clamp(free[j] - this.angles[j], -840 * dt, 840 * dt);
    }
    for (let i = 0; i < 4; i++) {
      const g = contact.clearance(at(), this.angles, { limit: .02, step: 4 });
      if (g > -.001) break;
      this.pos.addScaledVector(contact.away.transformDirection(this.world), .001 - g);
    }
    this.pos.sub(was).clampLength(0, 3 * dt).add(was);      // quickly, but it does not leap
  }

  // The free hand stays above the paper as well. Stroking low down, only the finger that hangs into it makes way,
  // at the knuckle and just as far as it takes, so that the others stay where they are.
  #overPaper(stroking = false) {
    const { hand, angles } = this, m = new T.Matrix4().compose(this.pos, this.rot, ONE), low = hand.lowest(m, angles);
    if (low >= (stroking ? 0 : .002)) return;
    if (stroking) {
      const { contact } = this.item, inv = this.world.clone().invert(), n = v3(0, 1, 0).transformDirection(inv), at = m.clone().premultiply(inv);
      contact.floor = { n, d: -n.dot(v3().applyMatrix4(inv)) };
      for (const finger of FINGERS) {
        // The thumb goes in front of the palm: opened out it would hang lower.
        const [j] = CHAINS[finger], from = angles[j], to = finger === 'thumb' ? -85 : 28;
        const sinks = t => { angles[j] = from + (to - from) * t; return contact.clearance(at, angles, { fingers: [finger], limit: .004, step: 2 }) <= 0; };
        let less = 0, more = 0;
        while (more < 1 && sinks(more)) { less = more; more += .125; }
        if (more === 1) more = 0;                // no way out: then the whole hand goes up
        else if (more) for (let i = 0; i < 6; i++) { const t = (less + more) / 2; if (sinks(t)) less = t; else more = t; }
        angles[j] = from + (to - from) * more;
      }
      contact.floor = null;
    }
    this.pos.y += Math.max(0, (stroking ? 0 : .002) - hand.lowest(m, angles));
  }

  // Keep a hovering hand from passing through the object.
  #clear(pos, rot, angles, back) {
    const { contact } = this.item, inv = this.world.clone().invert(), m = new T.Matrix4();
    for (let k = 0; k < 2; k++) {
      for (let i = 0; i < 9; i++) {
        m.compose(pos, rot, ONE).premultiply(inv);
        const g = contact.clearance(m, angles, { limit: .04, step: 7 });
        if (g > .006) break;
        pos.addScaledVector(back, .009 - g);
      }
      // and through the paper.
      const up = Math.max(0, .002 - this.hand.lowest(m.compose(pos, rot, ONE), angles));
      pos.y += up; if (up < .001) break;
    }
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
    this.#yield(dt, g.solids);
    if (t >= A * .78 + (g.stagger ?? .025) * 4 + B) { this.rise = 0; this.#attach(); }
  }

  // What would pass through the object or the table on its way makes room, and comes back once it is past:
  // a finger straightens, the hand as a whole moves aside. Called with the pose the hand would like to have.
  #yield(dt, solids = null) {
    const { spec } = this.item, { contact } = this.state === 'open' && this.part || this.item, skin = this.grip?.g.skin ?? spec.soft?.grip ?? 0, m = new T.Matrix4(), want = this.angles.slice(), inv = this.world.clone().invert();
    const quick = 1 - Math.exp(-dt * 150), slow = 1 - Math.exp(-dt * 40), most = 840 * dt, out = v3();
    contact.solids = solids;
    m.compose(this.pos, this.rot, ONE);
    out.y = Math.max(0, .0008 - this.hand.lowest(m, want));
    const deep = contact.gap(1, m.premultiply(inv), .02, skin, 2);
    if (deep < -DEEP) out.addScaledVector(v3(contact.nx, contact.ny, contact.nz).transformDirection(this.world), -deep);
    this.slip.lerp(out, out.length() > this.slip.length() ? quick : slow);
    m.compose(this.pos.add(this.slip), this.rot, ONE).premultiply(inv);
    contact.floor = this.#table(inv);
    for (const f of FINGERS) {
      const free = contact.dodge(f, m, want, skin, DEEP), chain = CHAINS[f];
      for (const j of chain) this.angles[j] = want[j] + (this.give[j] += clamp(((free ? free[j] - want[j] : 0) - this.give[j]) * (free ? quick : slow), -most, most));
      // Past it, the finger comes back slowly only where there is room for that.
      if (!free && chain.some(j => Math.abs(this.give[j]) > .5) && contact.dodge(f, m, this.angles, skin, DEEP)) for (const j of chain) this.angles[j] = want[j] + (this.give[j] *= Math.max(0, 1 - most / Math.abs(this.give[j])));
    }
    contact.solids = contact.floor = null;
  }

  _hold(dt) {
    const { body, spec } = this.item, { g } = this.grip, s = body.hold;
    this.held += dt;
    // Follow the pointer's movement, not its position, so a moving camera never drags the object along; and not in leaps.
    const now = this.pointer.clone(), to = this.#onPlane(this.aim, v3());
    this.pointer.copy(this.seen);
    this.owed.add(to.sub(this.#onPlane(this.aim, v3())));
    this.pointer.copy(now); this.seen.copy(now);
    const go = this.owed.clone().clampLength(0, this.#pace() * ease(0, .25, this.held) * dt);
    this.aim.add(go); this.owed.sub(go);
    const lift = (g.lift ?? spec.lift ?? .05) * ease(g.gather ? .3 : 0, g.gather ? 1.3 : .5, this.held);
    s.goal.copy(this.aim);
    const { loose } = this.item, ground = loose ? loose.ground(this, s.goal) : this.ground;
    s.goal.y = Math.max(s.goal.y, ground) + lift;
    this.#frame(s.goal);
    // Keeping the hand in the picture must not press things into the table, or a piece into what it was taken from.
    s.goal.y = Math.max(s.goal.y, ground + (this.part ? Math.min(lift, .02) : 0));
    s.turn.copy(this.turn0).slerp(this.turn1, ease(.05, .9, this.held) * (this.part ? ease(.002, .03, this.raised()) : 1));
    loose?.guide(this, s);
  }

  // Wherever the pointer goes, the held spot, the palm and the middle of the object stay in the picture:
  // where they are once it hangs quietly, for a hand that gave way to every swing would keep it swinging.
  // The middle only as far as the camera has stepped back to show it, or a tall tree would be snatched up from close by.
  #frame(goal) {
    const cam = this.studio.camera, { body } = this.item, { grip, hinge } = body.hold, { q, centre } = body.quiet(), palm = v3().setFromMatrixPosition(this.offset).sub(grip), to = goal.clone().project(cam), lo = [-9, -9], hi = [9, 9];
    if (hinge) palm.applyQuaternion(this.#loose(q));
    const spots = [[v3(), -.8, .8, -.75, .7], [palm.applyQuaternion(q), -.8, .86, -.75, .8], [centre, -.7, .7, -.85, .8, (this.back ?? 1) ** 2]];
    // What is small enough to be seen whole does not leave at the top either, with some room for a flame. The camera
    // goes up with it as far as it can.
    this.wish = null;
    if (this.#big() < .7) {
      let top = null, p = v3();
      for (const h of body.hull) if (!top || p.copy(h).applyQuaternion(q).y > top.y) top = p.copy(h).applyQuaternion(q).clone();
      spots.push([top.add(centre), -9, 9, -9, .84]);
      this.wish = goal.y + top.y;
    }
    for (const [off, l, r, b, t, k = 1] of spots) {
      const s = off.add(goal).project(cam), at = [s.x, s.y];
      [l, b].forEach((a, i) => { const d = a - at[i]; lo[i] = Math.max(lo[i], d > 0 ? d * k : d); });
      [r, t].forEach((a, i) => { const d = a - at[i]; hi[i] = Math.min(hi[i], d < 0 ? d * k : d); });
    }
    // It starts softly: what was just taken goes up first, and not sideways through its surroundings.
    const soft = ease(.05, .6, this.held), [x, y] = lo.map((a, i) => soft * (a > hi[i] ? (a + hi[i]) / 2 : clamp(0, a, hi[i])));
    if (!x && !y) return;
    const p = this.pointer.clone();
    // Zoomed in, the camera comes along with the hand, and pushing as far as it takes would never end: then only the held spot is kept in.
    const led = this.led ?? 0, by = (at, all, a, b) => at + all + (clamp(at, a, b) - at - all) * led;
    this.pointer.set(by(to.x, x, -.8, .8), by(to.y, y, -.75, .7));
    this.#onPlane(goal.clone(), goal);
    this.pointer.copy(p);
  }

  // The gathered fold: rises with the closing fingers, stretches under load, springs back when let go.
  #pull(dt) {
    const g = this.tug;
    if (!g) return;
    const on = this.state === 'reach' ? ease(.2, .62, this.t) : this.state === 'hold' || this.state === 'lay' ? 1 : 0;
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
    else if (this.state !== 'reach' && !g.k && g.load < .004) this.tug = null;
  }

  _open(dt) {
    const g = this.grip?.g, f = this.from, t = this.t;
    if (!g || t > .36) { this.state = 'free'; this.grip = null; return this._free(dt); }
    const u = ease(0, .2, t);
    for (let i = 0; i < 23; i++) this.angles[i] = f.angles[i] + (this.grip.start[i] - f.angles[i]) * u;
  }

  // The hand goes down with what it lets go, and turns along a little as that rights itself, until the fingers are out of its
  // way, and leaves the way it came. A piece goes the rest of its way back alone.
  #leave(dt) {
    const f = this.from, { x, w } = this.item.body, turn = Math.min(w.length(), 2.5) * dt * (1 - ease(.18, .32, this.t));
    f.back ??= this.grip.back.clone().transformDirection(f.world);
    f.pos.addScaledVector(v3().copy(x).sub(f.x), 1 - ease(.24, .36, this.t));
    if (!this.part && turn > 1e-6) {
      const q = new T.Quaternion().setFromAxisAngle(v3().copy(w).normalize(), turn);
      f.rot.premultiply(q); f.back.applyQuaternion(q); f.pos.sub(x).applyQuaternion(q).add(x);
    }
    f.x.copy(x);
    this.rot.copy(f.rot);
    this.pos.copy(f.pos).addScaledVector(f.back, .06 * (this.state === 'away' ? ease(0, .22, this.t) : ease(.08, .36, this.t)));
    this.#yield(dt);
  }

  // ------------------------------------------------------------ stroking

  #stroke(dt) {
    const { spec, bvh, contact } = this.item, cam = this.studio.camera, opt = spec.stroke ?? {};
    if (this.#rests(dt, this.laid ? 1.2 : 4)) return;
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
      // Underneath, close to the table, there is no room for a hand: there it stays in front.
      const down = clamp((this.depth.y - .02) / .1, 0, 1);
      if (this.lastN.y < -down) {
        this.lastN.y = 0; if (this.lastN.length() < .05) this.lastN.copy(cam.position).sub(this.depth).setY(0);
        this.lastN.normalize().multiplyScalar(Math.sqrt(1 - down * down)).setY(-down);
        n.copy(this.lastN).transformDirection(inv);
      }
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
    if (this.coming || !this.face) { this.face = n.clone(); this.heading = f.clone(); this.tilt = tilt; }
    // An unhurried wrist: quick to follow small changes, at most half a turn per second for big ones.
    const turn = (from, to) => Math.min(1 - Math.exp(-dt * 8), 3.1 * dt / Math.max(from.angleTo(to), 1e-3));
    // It arrives, and turns, a little above the surface and then comes down.
    const lag = Math.max(this.face.angleTo(n), this.heading.angleTo(f)), high = clamp(Math.max(1 - this.stroking, (lag - .25) / .8), 0, 1);
    this.air = this.coming ? 1 : T.MathUtils.damp(this.air ?? 1, high, high > (this.air ?? 1) ? 18 : 9, dt);
    this.tilt = T.MathUtils.damp(this.tilt ?? tilt, tilt, 8, dt);
    this.laid = lag < .03 && (!on || this.air < .03);
    n.copy(swing(this.face, n, turn(this.face, n), this.heading)).transformDirection(inv);
    // Turning nearly right round, the forearm passes on the side away from the viewer.
    const side = v3().crossVectors(this.face, this.heading).dot(v3().copy(cam.position).sub(this.pos)) > 0 ? 1 : -1;
    swing(this.heading, f, turn(this.heading, f), this.face.clone().multiplyScalar(side), 2.4).addScaledVector(this.face, -this.heading.dot(this.face)).normalize();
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
    const eye = v3().copy(cam.position).sub(this.pos).normalize(), near = pos.clone().sub(this.pos).dot(eye), was = this.pos.clone(), big = this.#big();
    // When the pointer has jumped a long way it lifts off and comes over, as from another pose.
    const long = .04 + .35 * big;
    if (!this.coming && this.pos.distanceTo(pos) > long && !(this.bound?.distanceTo(pos) < .5 * long)) { this.coming = 1e-3; this.pace = FAST + 2 * big; }
    if (this.coming) this.#comeOver(pos, rot, nW, dt);
    else {
      this.#glide(pos, rot, dt, 17);
      this.pos.addScaledVector(eye, near * (Math.exp(-dt * 17) - Math.exp(-dt * (near > 0 ? 45 : 8))));
      this.pos.sub(was).clampLength(0, this.#pace() * dt).add(was);
    }
    const now = palm.compose(this.pos, this.rot, ONE).premultiply(inv);
    if (this.pos.distanceTo(pos) < .03 && this.#backOff(now, at.setFromMatrixPosition(now), ready, n, { skin, room: 0, reach: .012, limit: .01, step: 3, most: true })) this.pos.copy(at).applyMatrix4(this.world);
    // The fingers are laid on the surface from wherever the palm is now.
    this.contacts = [];
    if (on) {
      contact.floor = this.#table(inv);
      // Begin a little before the point where each finger touched in the last frame.
      const last = this.touched ??= {}, bend = CURL.map((c, i) => REACH[i] + (c - REACH[i]) * (1 - .75 * this.air));
      for (const name of FINGERS) {
        const start = name === 'thumb' ? contact.unclench(name, now, REACH, skin) : REACH;
        this.contacts.push(...contact.close(name, now, deg, start, bend, { skin, tries: 16, grain: .0005, from: 1, skip: last[name] < 1 ? Math.max(0, last[name] - .1) : 0 }));
        last[name] = contact.first;
      }
      contact.floor = null;
    }
    // Curling in is smooth, but making way for the surface is immediate.
    const soft = 1 - Math.exp(-dt * (this.coming ? 9 : on ? 26 : 18)), fast = 1 - Math.exp(-dt * 150);
    for (let i = 0; i < 23; i++) { const d = deg[i] - this.angles[i]; this.angles[i] += d * (on && !this.coming && d * (CURL[i] - REACH[i]) < 0 ? fast : soft); }
    if (this.coming || this.air > .5) this.#outside(dt);
    this.#overPaper(!this.coming);
  }

  // From another pose to above the place it is to stroke: unhurried, and in an arc on the outside of the object.
  #comeOver(pos, rot, out, dt) {
    const far = this.pos.distanceTo(pos), turn = this.rot.angleTo(rot), was = this.pos.clone(), goal = pos.clone(), lag = 5 * goal.distanceTo(this.bound ?? goal);
    this.bound = goal;
    this.#detour(pos.addScaledVector(out, .5 * clamp(far - .05, 0, .3)), far);
    const way = pos.clone().sub(was).multiplyScalar(1 - Math.exp(-dt * 13)).clampLength(0, (this.pace + 4 * Math.max(0, this.coming - 1)) * dt);
    this.#glide(was, rot, dt, 13, 6);
    this.pos.add(way);
    this.#goRound(was, way, goal, far, dt);
    this.coming = far < .03 + Math.min(lag, .1) && turn < .2 || this.coming > 2.5 ? 0 : this.coming + dt;
  }

  // Move a palm pose (object space, position `at`) out of the object, first met first. Beyond `reach` it gives up,
  // or, if `most`, stays that far out.
  #backOff(palm, at, angles, n, { skin, room, reach, limit = .04, step = 6, most = false }) {
    const { contact } = this.item, near = memo(), from = at.clone();
    let moved = false;
    for (let i = 0; i < 10; i++) {
      const g = contact.clearance(palm, angles, { skin, limit, step, seen: near }), by = room + .0004 - g;
      if (g > room) return moved;
      at.addScaledVector(contact.away.dot(n) > -.3 ? contact.away : n, by);
      if (at.distanceTo(from) > reach) {
        if (most) at.sub(from).setLength(reach).add(from); else at.copy(from);
        palm.setPosition(at);
        return most;
      }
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
      if (n.dot(nW) < .25) continue;  // turned up so far that it would lie on the inner side
      for (const more of [0, 22, 45]) {
        const tilt = (tilt0 + more) * Math.PI / 180, old = this.way;
        dir.copy(f).multiplyScalar(Math.cos(tilt)).addScaledVector(n, -Math.sin(tilt));
        let cost = bias * .5 + Math.abs(turn) * .3 + more * .008 + Math.max(0, -dir.dot(view) - .5) * 6;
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
