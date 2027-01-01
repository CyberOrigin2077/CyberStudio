// 复古电话: a push-button desk telephone. Object frame: the keypad faces +Z and up, the handset lies
// along X, and the cord joins the two on the viewer's right.
import * as T from '../../vendor/three/three.module.js';
import { bvhOf } from '../bvh.js';
import { pinchAt, pose, wrapAt } from '../grips.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';

const { smoothstep, clamp, lerp } = T.MathUtils;
const V = (...a) => new T.Vector3(...a), TAU = 2 * Math.PI;
const a1 = V(), a2 = V(), a3 = V();                // for one calculation at a time

// ------------------------------------------------------------------ the cord

const WIRE = .0021, COIL = .0064, THICK = COIL + WIRE, TURNS = 58, LAST = 43, ROUND = 32, SIDES = 10;
// Middle of the coil while the phone stands on the table, from the housing to the handset, in mm.
// It starts and ends inside the rubber sleeves (AT_* and OUT_* in tools/export/phone.py).
const HOME = [[78.9, 19, -2.7], [87.5, 18.3, 2.4], [93.2, 15.6, 14], [94.6, 12.4, 31], [94.8, 10.4, 50], [96.4, 9.2, 68], [101, 8.6, 82], [109.5, 8.5, 89.5], [119.5, 8.5, 88], [128, 8.5, 78], [133.8, 8.5, 64],
  [138, 8.5, 48], [141, 8.6, 31], [143, 9.6, 14], [144, 13.2, -3], [144.4, 19.8, -19], [144.4, 29, -33], [144, 40.5, -44], [143.4, 53, -52], [142.6, 65.5, -57], [140.6, 77.5, -59.4], [136.6, 86.6, -60], [130, 92.7, -60]];

/** Weights on springs along the middle of the coil. The wire is wound round them only for drawing. */
class Cord {
  /** `shell` is the surface of everything but the handset, in the frame of the model. */
  constructor(shell) {
    this.shell = shell;
    const curve = new T.CatmullRomCurve3(HOME.map(p => V(...p).divideScalar(1000)), false, 'centripetal');
    curve.arcLengthDivisions = 800;
    const nodes = f => Array.from({ length: LAST + 1 }, f);
    this.home = curve.getSpacedPoints(LAST);
    this.step = curve.getLength() / LAST;
    this.at = nodes(() => V()); this.was = nodes(() => V());       // world
    this.v = nodes(() => V()); this.sway = nodes(() => V());
    this.pins = [0, 1, LAST - 1, LAST].map(i => ({ i, from: V(), to: V() }));
    this.pull = new Float64Array(LAST); this.rubs = new Uint8Array(LAST + 1);
    this.base = new T.Matrix4().makeTranslation(9, 9, 9); this.piece = this.base.clone();
    this.toBase = new T.Matrix4(); this.toPiece = new T.Matrix4();
    this.awake = 0;
    this.#wind(curve.getLength() / TURNS);
  }

  /** The mesh, and per ring what does not change: where along the nodes, how far round, how wide. */
  #wind(pitch) {
    const rings = this.rings = TURNS * ROUND + 1, index = [], n = rings * SIDES * 3;
    this.pitch = pitch; this.turn = (TAU * COIL) ** 2 + pitch ** 2;        // length of wire in one turn, squared
    this.seg = new Uint8Array(rings); this.w = new Float32Array(rings * 8); this.spin = new Float32Array(rings * 3); this.wire = new Float32Array(rings * 6);
    for (let j = 0; j < rings; j++) {
      const u = j / (rings - 1), i = Math.min(LAST - 1, Math.floor(u * LAST)), t = u * LAST - i, a = u * TURNS * TAU;
      this.seg[j] = i;
      // Catmull-Rom weights of the four nodes round it, for position and slope.
      this.w.set([(2 * t * t - t - t ** 3) / 2, (2 - 5 * t * t + 3 * t ** 3) / 2, (t + 4 * t * t - 3 * t ** 3) / 2, (t ** 3 - t * t) / 2,
        (4 * t - 1 - 3 * t * t) / 2, (9 * t * t - 10 * t) / 2, (1 + 8 * t - 9 * t * t) / 2, (3 * t * t - 2 * t) / 2], j * 8);
      // Straight out of the sleeve, then into the first coil.
      this.spin.set([Math.cos(a), Math.sin(a), smoothstep(Math.min(u, 1 - u) * TURNS, .3, 2)], j * 3);
    }
    for (let j = 0; j < rings - 1; j++) for (let k = 0; k < SIDES; k++) {
      const a = j * SIDES + k, b = j * SIDES + (k + 1) % SIDES;
      index.push(a, b, a + SIDES, b, b + SIDES, a + SIDES);
    }
    this.round = Array.from({ length: SIDES }, (_, k) => [Math.cos(k / SIDES * TAU), Math.sin(k / SIDES * TAU)]);
    // Until the first frame it is a single point, so the phone does not come to stand on it.
    const g = new T.BufferGeometry(), spot = this.home[0].toArray();
    g.setAttribute('position', new T.BufferAttribute(Float32Array.from({ length: n }, (_, i) => spot[i % 3]), 3).setUsage(T.DynamicDrawUsage));
    g.setAttribute('normal', new T.BufferAttribute(new Float32Array(n), 3).setUsage(T.DynamicDrawUsage));
    g.setIndex(index);
    g.userData.coarse = { start: index.length, count: 0 };
    this.mesh = new T.Mesh(g, new T.MeshStandardMaterial({ name: 'Cord' }));
    this.mesh.frustumCulled = false;
  }

  /**
   * Hangs from the two ends while the handset is off or the phone in the air; otherwise it draws
   * back to where it always lies. Returns whether it moves.
   */
  update(dt, play) {
    const piece = play.world, base = play.part ? play.stood : piece;
    const off = (a, b) => a.elements.reduce((s, x, i) => Math.max(s, Math.abs(x - b.elements[i])), 0), moved = Math.max(off(base, this.base), off(piece, this.piece));
    if (moved < 1e-6 && this.awake <= 0) return false;
    this.toBase.copy(base).invert(); this.toPiece.copy(piece).invert();
    for (const p of this.pins) { p.from.copy(this.at[p.i]); p.to.copy(this.home[p.i]).applyMatrix4(p.i > 1 ? piece : base); }
    this.base.copy(base); this.piece.copy(piece);
    if (moved > 1) this.at.forEach((p, i) => { this.#goal(i, p); this.v[i].set(0, 0, 0); });         // just put on set
    if (play.settled || play.rising) this.#return(dt, play);
    else { const n = Math.max(1, Math.ceil(dt * 240 - .01)); for (let s = 1; s <= n; s++) this.#fall(dt / n, s / n, play); }
    let fast = 0;
    for (const v of this.v) fast = Math.max(fast, v.length());
    this.awake = moved > 1e-6 || fast > .005 ? .15 : this.awake - dt;
    this.#draw();
    return true;
  }

  // Its usual shape, drawn out evenly between wherever the two ends are.
  #goal(i, out) {
    out.copy(this.home[i]).applyMatrix4(this.base);
    return out.lerp(a1.copy(this.home[i]).applyMatrix4(this.piece), smoothstep(i, 1, LAST - 1));
  }
  // What is left of its last shape dies away, critically damped.
  #return(dt, play) {
    const w = 12, k = Math.exp(-w * dt);
    this.at.forEach((p, i) => {
      const v = this.v[i], x = this.was[i], goal = this.#goal(i, a2), held = i < 2 || i > LAST - 2;
      if (held) { x.set(0, 0, 0); v.set(0, 0, 0); }                            // these sit in the sleeves
      else if (!this.homing) x.subVectors(p, goal);
      a3.copy(v).addScaledVector(x, w);
      x.addScaledVector(a3, dt).multiplyScalar(k);
      v.addScaledVector(a3, -w * dt).multiplyScalar(k);
      p.addVectors(goal, x);
      if (!held) this.#keepOut(i, play);
    });
    this.homing = true;
  }

  #fall(h, along, play) {
    this.homing = false;
    const { at, was, v, sway, pull, step } = this, held = i => i < 2 || i > LAST - 2, d = a1, inv = (LAST + 1) / .055;         // 55 g in all
    for (let i = 1; i < LAST; i++) sway[i].copy(v[i - 1]).add(v[i + 1]).multiplyScalar(.5).sub(v[i]);
    at.forEach((p, i) => {
      was[i].copy(p);
      if (held(i)) return;
      // Neighbours drag each other along: ripples die out while the swing as a whole goes on.
      v[i].addScaledVector(sway[i], .35).multiplyScalar(1 - 1.5 * h).y -= 9.81 * h;
      p.addScaledVector(v[i], h);
    });
    for (const p of this.pins) at[p.i].lerpVectors(p.from, p.to, along);
    pull.fill(0);
    for (let round = 0; round < 6; round++) {
      for (let k = 0; k < LAST; k++) {
        const i = round % 2 ? LAST - 1 - k : k, a = held(i) ? 0 : inv, b = held(i + 1) ? 0 : inv;
        if (!a && !b) continue;
        d.subVectors(at[i + 1], at[i]);
        // 1.1 N pulls it out to twice its length. Pushed together, the turns soon meet.
        const l = d.length() || 1e-9, shut = l < .72 * step, soft = shut ? 0 : step / 1.1 / (h * h);
        const f = ((shut ? .72 : 1) * step - l - soft * pull[i]) / (a + b + soft);
        pull[i] += f; d.multiplyScalar(f / l);
        at[i].addScaledVector(d, -a); at[i + 1].addScaledVector(d, b);
      }
      // It would rather lie straight, and does not bend more sharply than the coil is wide.
      for (let i = 0; i < LAST - 1; i++) {
        d.subVectors(at[i + 2], at[i]);
        const l = d.length() || 1e-9;
        d.multiplyScalar((.25 * Math.max(0, 1.75 * step - l) + .06 * (2 * step - l)) / l);
        if (!held(i)) at[i].sub(d);
        if (!held(i + 2)) at[i + 2].add(d);
      }
      if (round % 3 < 2) continue;
      // Where it comes back over itself it lies beside or on top.
      for (let i = 2; i < LAST - 6; i++) for (let k = i + 5; k < LAST - 1; k++) {
        const l = d.subVectors(at[k], at[i]).length() || 1e-9, deep = 1.9 * THICK - l;
        if (deep <= 0) continue;
        d.multiplyScalar(.5 * deep / l);
        at[i].sub(d); at[k].add(d);
      }
      for (let i = 2; i < LAST - 1; i++) this.rubs[i] = this.#keepOut(i, play);
    }
    for (let i = 0; i <= LAST; i++) {
      v[i].subVectors(at[i], was[i]).divideScalar(h);
      if (!this.rubs[i]) continue;
      // What it lies on slows it down, and holds it once it only creeps.
      if (v[i].length() > .02) v[i].multiplyScalar(.8);
      else { v[i].set(0, 0, 0); at[i].copy(was[i]); }
    }
  }

  // Out of the table, the phone and the fingers. Returns whether it touches any of them.
  #keepOut(i, play) {
    const p = this.at[i], { part } = play;
    let on = this.#leave(p, part ? this.shell : play.item.bvh, this.base, this.toBase);
    if (part) on = this.#leave(p, part.contact.bvh, this.piece, this.toPiece) || on;
    for (const c of play.capsules) {
      const ab = a1.subVectors(c.B, c.A), d = a2.subVectors(p, c.A);
      d.addScaledVector(ab, -clamp(d.dot(ab) / (ab.lengthSq() || 1), 0, 1));
      const l = d.length(), deep = c.r + THICK - l;
      if (deep > 0 && l > 1e-6) { p.addScaledVector(d, deep / l); on = true; }
    }
    if (p.y < THICK + 1e-5) { p.y = Math.max(p.y, THICK); on = true; }
    return on;
  }
  // Out of one solid, given its surface and the way from its frame into the world and back.
  #leave(p, surface, world, back) {
    const q = a1.copy(p).applyMatrix4(back), d = surface.distance(q.x, q.y, q.z, 3 * THICK);
    if (d >= THICK) return false;
    q.sub(surface).multiplyScalar(Math.sign(d));
    if (q.lengthSq() < 1e-12) q.set(surface.nx, surface.ny, surface.nz);
    p.addScaledVector(q.transformDirection(world), THICK - d);
    return true;
  }

  // The wire, in the frame of the housing.
  #draw() {
    const { rings, seg, w, spin, wire, round, toBase } = this, g = this.mesh.geometry, P = g.attributes.position.array, N = g.attributes.normal.array;
    const at = this.sway.map((q, i) => q.copy(this.at[i]).applyMatrix4(toBase)), c = V(), t = V(), e = V(0, 1, 0), f = V();
    // Both ends run on straight.
    const before = V().copy(at[0]).multiplyScalar(2).sub(at[1]), after = V().copy(at[LAST]).multiplyScalar(2).sub(at[LAST - 1]);
    for (let j = 0; j < rings; j++) {
      const i = seg[j], q = j * 8, a = i ? at[i - 1] : before, b = at[i], d = at[i + 1], z = i < LAST - 1 ? at[i + 2] : after;
      c.set(0, 0, 0).addScaledVector(a, w[q]).addScaledVector(b, w[q + 1]).addScaledVector(d, w[q + 2]).addScaledVector(z, w[q + 3]);
      t.set(0, 0, 0).addScaledVector(a, w[q + 4]).addScaledVector(b, w[q + 5]).addScaledVector(d, w[q + 6]).addScaledVector(z, w[q + 7]);
      const long = t.length() || 1e-9, pitch = this.pitch * long / this.step;
      t.divideScalar(long);
      // Carry the frame along without letting it twist.
      e.addScaledVector(t, -e.dot(t)).normalize(); f.crossVectors(t, e);
      // The wire does not get longer: drawn out, the coil gets thinner.
      const wide = Math.sqrt(Math.max(this.turn - pitch * pitch, .1 * this.turn)) / TAU * spin[3 * j + 2], x = spin[3 * j], y = spin[3 * j + 1];
      const nx = e.x * x + f.x * y, ny = e.y * x + f.y * y, nz = e.z * x + f.z * y;
      wire[6 * j] = c.x + wide * nx; wire[6 * j + 1] = c.y + wide * ny; wire[6 * j + 2] = c.z + wide * nz;
      wire[6 * j + 3] = nx; wire[6 * j + 4] = ny; wire[6 * j + 5] = nz;
    }
    for (let j = 0, o = 0; j < rings; j++) {
      const q = 6 * j, a = 6 * Math.max(0, j - 1), b = 6 * Math.min(rings - 1, j + 1);
      t.set(wire[b] - wire[a], wire[b + 1] - wire[a + 1], wire[b + 2] - wire[a + 2]).normalize();
      e.set(wire[q + 3], wire[q + 4], wire[q + 5]); e.addScaledVector(t, -e.dot(t)).normalize(); f.crossVectors(t, e);
      for (let k = 0; k < SIDES; k++, o += 3) {
        const [x, y] = round[k], nx = e.x * x + f.x * y, ny = e.y * x + f.y * y, nz = e.z * x + f.z * y;
        N[o] = nx; N[o + 1] = ny; N[o + 2] = nz;
        P[o] = wire[q] + WIRE * nx; P[o + 1] = wire[q + 1] + WIRE * ny; P[o + 2] = wire[q + 2] + WIRE * nz;
      }
    }
    g.attributes.position.needsUpdate = g.attributes.normal.needsUpdate = true;
  }
}

// ------------------------------------------------------------------ surfaces

// Both kinds of plastic know where on the part they are, in mm, and how much a pixel covers there.
// Vertex colour, where there is any, is how open the spot lies: down in the holes nothing shines.
const plastic = (key, edit) => hook(key, s => {
  s.vertexShader = 'varying vec3 vCast;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvCast = position * 1000.;');
  s.fragmentShader = edit(`varying vec3 vCast; uniform mat3 normalMatrix;${NOISE}
    vec3 lean(vec3 n, vec3 by) { by = normalMatrix * by; return normalize(n - by + n * dot(by, n)); }
    ` + s.fragmentShader.replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      vec3 q = vCast, foot = fwidth(q); float px = max(foot.x, max(foot.y, foot.z));`)
    .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
      #ifdef USE_COLOR
        material.specularColor *= vColor.r;
        #ifdef USE_CLEARCOAT
          material.clearcoat *= vColor.r;
        #endif
      #endif`));
});

/** Polished phenolic. A moulding is never quite even; wiping leaves hair scratches, which show only
    close up and beside a highlight, and handling a faint haze. */
export const gloss = plastic('phone-gloss', f => f.replace('void main() {', `
    // Thin sheets across \`side\`, about 1/k mm thick: where one meets the surface it leaves a line.
    vec4 hair(vec3 q, vec3 side, float k) {
      float a = smoothstep(.45, .6, cloud(q * .11));
      q += .02 * sin(q.yzx * .13);
      a *= smoothstep(.74, .84, cloud(mix(side * dot(q, side), q, .012) * k));
      return vec4(side * a, a);
    }
    void main() {`)
  .replace('#include <clearcoat_normal_fragment_begin>', `#include <clearcoat_normal_fragment_begin>
      vec4 marks = vec4(0.);
      float near = 1. - smoothstep(.06, .22, px);
      if (near > 0.) marks = near * (hair(q, vec3(.8, -.53, .28), 6.) + hair(q + 31., vec3(.25, .81, -.53), 7.) + hair(q + 77., vec3(.35, .5, .79), 5.));
      clearcoatNormal = lean(clearcoatNormal, .0032 * swell(q, .16) + .0016 * swell(q + 40., .6) * (1. - smoothstep(1., 4., px)) + .014 * marks.xyz);`)
  .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
      material.clearcoatRoughness = clamp(material.clearcoatRoughness + .05 * smoothstep(.35, .8, cloud(q * .07)) * cloud(q * .4) + .06 * marks.w, .02, 1.);`));

/** Matt mouldings, paint and rubber: a fine grain, a little shinier in places. */
export const matt = plastic('phone-matt', f => f
  .replace('#include <clearcoat_normal_fragment_begin>', `#include <clearcoat_normal_fragment_begin>
      normal = lean(normal, .005 * swell(q, .21) + .11 * (vec3(cloud(q * 4.), cloud(q * 4. + 9.), cloud(q * 4. + 17.)) - .5) * (1. - smoothstep(.08, .3, px)));`)
  .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
      material.roughness = clamp(material.roughness + .14 * (cloud(q * .08) - .5) + .1 * (cloud(q * .9) - .5), .05, 1.);`));

/** Sheet steel, brushed along Z. */
const brushed = plastic('phone-steel', f => f
  .replace('#include <clearcoat_normal_fragment_begin>', `#include <clearcoat_normal_fragment_begin>
      float line = cloud(q * vec3(5., 5., .12)), broad = cloud(q * vec3(.9, .9, .05) + 5.);
      normal = lean(normal, vec3(.12, .12, 0.) * (line - .5) * (1. - smoothstep(.1, .5, px)));`)
  .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
      material.roughness = clamp(material.roughness + .2 * (line - .5) + .16 * (broad - .5), .05, 1.);`));

/** While the hand is still above the picture the play lowers what it holds, and so presses it into
    whatever it stands on. Here it goes up by `rise` metres at once. That has to be set right after the
    play has chosen the goal and before the body moves; `more` can correct the rest of the hold then. */
export function guide(body, play, rise, more) {
  const step = body.step;
  body.step = dt => {
    const { hold } = body;
    if (hold) {
      hold.goal.y = Math.max(hold.goal.y, play.ground + rise * smoothstep(play.held, 0, .4));
      if (more) more(hold, play, dt);
    }
    step.call(body, dt);
  };
}

export default {
  key: 'phone', name: '复古电话', url: 'assets/objects/phone.glb',
  tips: {
    hold: '握住听筒拿起来，卷线会被拉开；松手它自己落回叉簧上',
    pinch: '捏住听筒这一头，另一头带着卷线荡下去',
    touch: '指腹顺着听筒滑下来，再一格一格摸过按键',
  },
  mass: 1.3, scale: .17, snap: .035, liftTime: .8,
  view: { yaw: .3, pitch: .42, dist: .84, target: [.012, .05, 0] },
  collide: m => m.material.name !== 'Cord',
  body: { com: [0, .055, -.012], bounce: .1, upright: 7 },
  grips: [
    // Palm over the back of the handset. What follows the pointer is the end the cord hangs from,
    // so the handset turns upright beside the phone and the cord stays in view.
    {
      ...wrapAt({ at: [-.012, .1353, -.06], axis: [-.97, 0, .25], palm: [0, -.88, -.47], radius: .013 }),
      part: 'Handset', mass: .3, hz: 4.5, damp: .75, pivot: [.105, .105, -.06], lift: .1, present: [12, 66, -66],
      lifted: { yaw: .25, pitch: .24, dist: 1.32, target: [.045, .155, 0] },
      // The fingers come down hooked: straight ones would land on the keypad.
      start: pose({ thumb: [-70, 0, -30, -8, 4], index: [-8, 4, 62, -40], middle: [-8, 0, 62, -40], ring: [-8, -3, 62, -40], little: [-8, -7, 62, -40] }),
    },
    // The way such a phone is carried: three fingers hooked into the recess under the cradle from
    // behind, the thumb over the handset so that it cannot slide off.
    {
      mode: 'hold', tip: '手指从背后扣进叉簧下面的提手，拇指压住听筒，整台一起提走',
      at: [0, .062, -.09], pivot: [0, .084, -.092], approach: [0, .1, 1], hover: .06, hz: 2.2, damp: .5, lift: .1, present: [10, -22, 0],
      lifted: { yaw: .42, pitch: .28, dist: 1.15, target: [0, .135, 0] },
      palm: { pos: [.0085, .196, -.118], fingers: [0, -1, 0], palm: [0, 0, 1] },
      start: pose({ thumb: [-60, -20, -30, -8, 4], index: [10, -4, 98, -6], middle: [8, -1, 98, -6], ring: [10, 2, 96, -6], little: [6, 0, 24, -6] }),
      goal: pose({ thumb: [-60, 10, 52, -10, -60], index: [-16, -4, 112, -62], middle: [-16, -1, 112, -62], ring: [-16, 2, 112, -62], little: [-30, 0, 60, -50] }),
    },
    // By the sides of the ear cap, which is round, so that it can swing down between the fingertips.
    // The hand carries it over to where the cord comes from: it would have to cross the phone else.
    pinchAt({
      at: [-.0985, .103, -.06], axis: [0, 0, 1], dir: [.35, -1, .15], width: .0554, tripod: true,
      part: 'Handset', mass: .3, hz: 1.8, damp: .35, lift: .2, aside: .3, present: [0, 50, 0], hinge: { axis: [0, 0, 1], free: 1, drag: 4 },
      lifted: { yaw: .2, pitch: .2, dist: 1.36, target: [.06, .165, 0] },
    }),
  ],
  stroke: { smooth: .012, tilt: 22 },
  build({ root }) {
    const own = new Set(), hooks = new Map(), buttons = [-1, 1].map(s => root.getObjectByName(`Plunger_${s}`)), low = buttons[0].position.y;
    root.getObjectByName('Handset').traverse(o => own.add(o));
    const cord = new Cord(bvhOf(root, m => !own.has(m)));
    root.traverse(o => {
      if (!o.isMesh) return;
      hooks.set(o, { Gloss: gloss, Steel: brushed }[o.material.name] ?? matt);
      // Shadows need the real mesh: a simplified one pokes out of the grooves and the keypad.
      o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };
    });
    root.add(cord.mesh);
    const rest = V(), guided = new Set();
    // Between the posts of the cradle the handset goes nowhere but up, and stays level.
    const leave = (hold, play, dt) => {
      const { goal, hinge } = hold, { held } = play, { aside = 0 } = play.grip.g, clear = smoothstep(play.raised(), .012, .05), over = t => aside * smoothstep(t, .1, .9);
      play.aim.x += over(held) - over(held - dt);
      rest.copy(hold.grip).applyMatrix4(play.stood);
      goal.x = lerp(rest.x, goal.x, clear); goal.z = lerp(rest.z, goal.z, clear);
      hold.turn.slerp(play.turn0, 1 - clear);
      let loose = clear;
      if (hinge) {
        // Pinched by one end it swings down where the other end finds room for it, and over the phone it hangs higher.
        hinge.free = loose = smoothstep(goal.y - rest.y, .06, .16) * smoothstep(held, .15, .9);
        const q = goal.clone().applyMatrix4(play.stood.clone().invert());
        goal.y = Math.max(goal.y, rest.y + .29 * loose * (1 - smoothstep(Math.max(Math.abs(q.x) - .075, Math.abs(q.z) - .105), .03, .12)));
      }
      hold.hz = lerp(22, play.grip.g.hz, loose);
    };
    // On its way back it waits until the fingers have let go. If its place is behind the palm, it first
    // leaves by the open side of the hand, and then goes round it.
    const homeward = (rising, { x0 }, play) => {
      if (play.state === 'open') rising.t = Math.min(rising.t, play.t - .18);
      if (!rising.from) {
        const out = V().setFromMatrixColumn(play.palm, 2);
        rising.from = rising.x.clone();
        rising.out = out.multiplyScalar(clamp(2.5 * a1.subVectors(rising.x, x0).dot(out), 0, .24));
        rising.time += out.length();
      }
      rising.x.copy(rising.from).addScaledVector(rising.out, smoothstep(rising.t / rising.time, 0, .5));
    };
    return {
      hooks,
      update(dt, play) {
        const { body } = play.item;
        if (!guided.has(body)) { guided.add(body); guide(body, play, .055, play.part && leave); }
        if (play.part && play.rising) homeward(play.rising, body, play);
        // The two buttons in the cradle come up under the handset until they are all the way out.
        const up = play.part ? clamp(play.raised(), 0, .0045) : 0;
        for (const b of buttons) b.position.y = low + up;
        return cord.update(dt, play);
      },
    };
  },
  finish(m) {
    if (m.name === 'Gloss') { m.color.setRGB(.006, .006, .0065); m.roughness = .22; m.clearcoat = 1; m.clearcoatRoughness = .03; m.userData.mirror = true; }
    if (m.name === 'Card') { m.clearcoat = 1; m.clearcoatRoughness = .05; }
    if (m.name === 'Key') { m.clearcoat = .35; m.clearcoatRoughness = .3; }
    if (m.name === 'Panel') m.specularIntensity = .35;         // the dark ground that the keys stand out from
    if (m.map) m.map.anisotropy = 16;            // the keys are seen almost edge-on
    if (m.name === 'Cord') { m.color.setRGB(.008, .008, .0085); m.roughness = .4; m.clearcoat = .7; m.clearcoatRoughness = .14; }
  },
};
