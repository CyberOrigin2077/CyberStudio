// 礼盒塔: three gift boxes stacked 31 cm high, snowflakes, fir trees and red damask from the floor up.
// The bow on top is that of every gift. The flat box under it comes off and opens; the two cartons
// below follow it a moment late when the whole tower is picked up.
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, pose } from '../grips.js';
import { gift, loopAt, sweepAt } from '../kit/gift.js';

const { clamp, damp, smoothstep } = T.MathUtils;
const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);
const COVER = ['Paper', 'Bands', 'LidLining', 'Knot', 'Loop_R', 'Loop_L', 'Tail_R', 'Tail_L'], TOP_BOX = [...COVER, 'Tray', 'TrayBands', 'TrayLining', 'Tissue'];
// Heights of the top of the lid, of the rim under it, and of the two joints between the boxes.
const LID = .2816, RIM = .2626, UPPER = .2173, LOWER = .1415;
// The bow lies askew on its box: the way through its loops, about which everything swings.
const SHORT = [.485, 0, .875];

// ---------------------------------------------------------------- the cartons under the top box

/**
 * One carton hanging from what is above it. It starts late, slides, tips and turns a little, and
 * lies exactly under it again once everything stands. Followed in the world, as a spring.
 *   joint   where it touches the box above, in the object's own frame
 *   half    half its width, which with the gap above it limits how far it can tip
 *   twist   how far it turns out of line while the tower hangs, radians
 */
class Carton {
  constructor(root, names, { joint, half, twist }) {
    Object.assign(this, { joint, half, twist });
    this.nodes = names.map(n => root.getObjectByName(n));
    for (const n of this.nodes) n.matrixAutoUpdate = false;
    this.world = new T.Matrix4();
    this.at = v3(); this.v = v3(); this.q = new T.Quaternion(); this.w = v3();
    this.goal = v3(); this.turn = new T.Quaternion();              // where the box above would have it
    this.load = 0; this.began = false;
  }

  /** `above`: matrix of the box above; `held`: whether the tower hangs from the hand. Returns whether it still moves. */
  follow(dt, above, held) {
    const { at, v, q, w, joint } = this, goal = joint.clone().applyMatrix4(above), up = v3(0, 1, 0).transformDirection(above);
    const load = this.load;
    this.load = Math.abs(load - held) < .002 ? held : damp(load, held, 7, dt);
    const turn = new T.Quaternion().setFromRotationMatrix(above).multiply(new T.Quaternion().setFromAxisAngle(v3(0, 1, 0), this.twist * this.load));
    if (!this.began || goal.distanceTo(this.goal) > .15) {         // just come, or moved by the page at one go
      at.copy(goal); q.copy(turn); v.set(0, 0, 0); w.set(0, 0, 0);
      this.goal.copy(goal); this.turn.copy(turn); this.began = true;
    }
    const gv = goal.clone().sub(this.goal).divideScalar(dt), gw = spun(this.turn, turn).divideScalar(dt);
    this.goal.copy(goal); this.turn.copy(turn);
    // Loose while it hangs; pressed home by its own weight and the others' once it stands.
    const f = 2 * Math.PI * (held ? 2.1 : 5), rub = 2 * (held ? .34 : .75) * f, n = Math.max(1, Math.round(dt * 240)), h = dt / n;
    const rest = goal.clone().addScaledVector(up, -.0022 * this.load), e = v3();
    for (let i = 0; i < n; i++) {
      v.addScaledVector(e.copy(rest).sub(at), f * f * h).addScaledVector(e.copy(gv).sub(v), Math.min(1, rub * h)); at.addScaledVector(v, h);
      // What lags sideways swings out underneath, too.
      e.copy(at).sub(goal).cross(up).multiplyScalar(-4 * this.load);
      w.addScaledVector(e.add(spun(q, turn)), .7 * f * f * h).addScaledVector(e.copy(gw).sub(w), Math.min(1, .6 * rub * h)); swing(q, w, h);
    }
    // It cannot go into the box above, nor far from it.
    const back = this.turn.clone().conjugate();
    e.copy(at).sub(goal).applyQuaternion(back);
    const s = Math.hypot(e.x, e.z), far = Math.min(1, .007 / Math.max(s, 1e-9)), y = clamp(e.y, -.009, 0);
    if (far < 1 || y !== e.y) { e.set(e.x * far, y, e.z * far); v.lerp(gv, .5); }
    at.copy(e.clone().applyQuaternion(turn)).add(goal);
    const r = spun(new T.Quaternion(), back.multiply(q)), tip = Math.min(1, (.0011 * Math.min(1, -y / .001) - y) / this.half / Math.max(Math.hypot(r.x, r.z), 1e-9));
    if (tip < 1) { r.x *= tip; r.z *= tip; w.lerp(gw, .4); }
    q.copy(turn); swing(q, r.applyQuaternion(turn), 1);
    const still = e.length() + r.length() * .05;
    if (!held && !this.load && still < 2e-5 && v.length() < 1e-3) { at.copy(goal); q.copy(turn); v.set(0, 0, 0); w.set(0, 0, 0); }
    this.#put();
    return v.distanceTo(gv) > 4e-4 || w.distanceTo(gw) > .004 || this.load !== held;
  }
  #put() { this.world.compose(this.at, this.q, v3(1, 1, 1)).multiply(new T.Matrix4().makeTranslation(-this.joint.x, -this.joint.y, -this.joint.z)); }
  /** How deep its foot is in the floor: lower than it stood at first. The page puts the tower on the outer
      rim of its foot, so that is a hair below 0, and nothing may push it up from there or it never rests. */
  sunk() {
    let low = Infinity;
    for (const x of [-1, 1]) for (const z of [-1, 1]) low = Math.min(low, v3(x * this.half, 0, z * this.half).applyMatrix4(this.world).y);
    this.floor ??= low;
    return this.floor - low;
  }
  raise(by) { this.at.y += by; this.v.y = Math.max(0, this.v.y); this.#put(); }
  /** How far it has been pushed into the box above. */
  pressed(above) { return this.at.y - this.joint.clone().applyMatrix4(above).y; }
  show(inv) { for (const n of this.nodes) { n.matrix.multiplyMatrices(inv, this.world); n.updateMatrixWorld(true); } }
}
/** The rotation that takes a to b, as a vector in the frame both are given in. */
function spun(a, b) {
  const d = b.clone().multiply(a.clone().conjugate()), s = Math.hypot(d.x, d.y, d.z), k = s < 1e-9 ? 2 : 2 * Math.atan2(s, Math.abs(d.w)) / s * Math.sign(d.w || 1);
  return v3(d.x, d.y, d.z).multiplyScalar(k);
}
function swing(q, w, h) {
  const a = w.length() * h;
  if (a > 1e-10) q.premultiply(new T.Quaternion().setFromAxisAngle(w.clone().normalize(), a)).normalize();
}

// ---------------------------------------------------------------- the object

const kit = gift({
  key: 'gift-tower', name: '礼盒塔', ribbon: 'white',
  tips: {
    hold: '抓住蝴蝶结把整座塔提起来，下面两盒慢半拍才跟上',
    pinch: '食指穿过右边的带圈，拇指压住，整座塔就吊在一根手指上',
    touch: '从丝带摸到包装纸，再按按蝴蝶结，带圈会弹回来',
  },
  scale: .31, mass: .9,
  rest: { euler: [0, -25, 0] },
  view: { yaw: 0, pitch: .3, dist: 1.3, target: [0, .148, 0] },
  lifted: { yaw: 0, pitch: .2, dist: 1.5, target: [0, .247, 0] },
  body: { steady: true, com: [-.018, .118, -.014] },
  grips: [
    // The bow gathered in the hand, its two loops upright between thumb and fingers; everything hangs from it.
    sweepAt({ at: [-.032, LID + .022, -.029], from: -29, up: 18, fold: [88, 88], thick: .0045, lift: .1, hz: 1.1, damp: .4, hinge: { axis: SHORT, free: 1, drag: 4 } }),
    // The hand spread over the free half of the lid: fingers over the front, thumb behind.
    {
      mode: 'hold', at: [.07, LID - .02, .045], pivot: [0, LID - .02, 0], part: TOP_BOX, mass: .25, hover: .06, lift: .1, hz: 2.4, damp: .5, approach: [0, -1, 0],
      tip: '张开手扣住最上面的扁盒，只拿走这一个', lifted: { yaw: 0, pitch: .21, dist: 1.55, target: [.02, .19, 0] },
      palm: { pos: [.0804, LID + .0722, -.0264], fingers: [-.4855, -.3456, .803], palm: [.0318, -.9249, -.3788] },
      start: pose({ thumb: [-80, -40, -71, -15, -5], index: [20, 12, 0, -6], middle: [20, 7, 8, -30], ring: [20, 2, 8, -34], little: [20, -4, 4, -12] }),
      goal: pose({ thumb: [-80, -28, -20, 2, -70], index: [-2, 12, 24, -76], middle: [-30, 7, 48, -69], ring: [-44, 2, 88, -58], little: [-13, -4, 104, -72] }),
    },
    // The forefinger through the loop on the right, thumb on top. Its two sides are as long as each
    // other there, so the weight draws the loop tight round the finger.
    loopAt({
      strip: 'Loop_R', row: 13, at: [.004, LID + .027, -.040], axis: [-.42, -.87, .23], dir: [.48, .1, .87],
      hang: .042, lift: .106, hz: .6, damp: .3, hinge: { axis: SHORT, free: 1, drag: 1.3 },
    }),
    // The lid's edge between the thumb on top and two fingers under the rim, the wrist bent so that the arm leans back.
    pinchAt({
      at: [-.081, LID - .017, .014], pivot: [0, LID - .011, 0], axis: [0, -1, 0], dir: [1, 0, 0], width: .032, tripod: true, wrist: [40, 24], part: COVER,
      others: { ring: [2, 0, 16, -8], little: [6, -4, 14, -8] }, mass: .1, lift: .095, hz: 3, damp: .5, hover: .04,
      tip: '捏住盖子的边把它掀开，里面垫着衬纸', present: [-12, -42, -8], lifted: { yaw: 0, pitch: .4, dist: 1.62, target: [0, .197, 0] },
    }),
  ],
});

// How each print takes the light. The kit gives them the gloss and the weave they share; here so many
// sides face the lamp behind the set that the paper would turn pale, so it mirrors little of it.
const PAPER = { clearcoat: .06, specularIntensity: .1 };
const LOOK = {
  'Paper Snowflakes': PAPER,
  'Paper Firs': { ...PAPER, roughness: .6, clearcoatRoughness: .4 },
  'Paper Damask': { ...PAPER, color: new T.Color(.86, .86, .86), roughness: 1 },
  'Ribbon Circles': { roughness: 1, metalness: 1, ior: 1.5, sheen: .35, sheenColor: new T.Color(.22, .5, .3) },
  'Ribbon Wishes': { metalness: 0, sheen: .35, sheenColor: new T.Color(.8, .72, .56), specularIntensity: .5 },
};

export default {
  ...kit,
  collide: m => kit.collide(m) && m.name !== 'Tissue',
  finish(m, o) {
    const { print } = m.userData;
    kit.finish(m, o);
    Object.assign(m, LOOK[print]);
    m.defines.PHYSICAL = '';                   // lost in the loader's copy; without it `specularIntensity` does nothing
    if (print === 'Paper Damask') { m.normalScale.set(1, 1); m.clearcoatNormalScale.set(1, 1); }
    if (print === 'Ribbon Wishes') { m.emissive.set(.045, .022, .017); m.emissiveMap = m.map; }      // what the red paper throws back up at it once it is off the lid
    if (print === 'Tissue') { m.normalScale.set(2.4, 2.4); m.emissive.set(.05, .046, .039); }      // so thin that some light comes through
  },
  build(set) {
    const { root } = set;
    // The kit tells paper from ribbon by the name of the material; Blender numbers those it had to copy.
    root.traverse(o => {
      const m = o.material;
      if (!m || m.userData.print) return;
      m.userData.print = m.name.replace(/\.\d+$/, '');
      m.name = m.userData.print.replace(/^(Paper|Ribbon) .*/, '$1');
    });
    const made = kit.build(set), { hooks } = made;
    // The other papers and ribbons have a box behind them and give under a finger, just as those of the lid.
    for (const box of ['Tray', 'Middle', 'Bottom']) {
      hooks.set(root.getObjectByName(box), hooks.get(root.getObjectByName('Paper')));
      hooks.set(root.getObjectByName(box + 'Bands'), hooks.get(root.getObjectByName('Bands')));
    }
    const middle = new Carton(root, ['Middle', 'MiddleBands'], { joint: v3(0, UPPER, 0), half: .1, twist: -.045 });
    const bottom = new Carton(root, ['Bottom', 'BottomBands'], { joint: v3(0, LOWER, 0), half: .1125, twist: .06 });
    const fill = root.getObjectByName('Tissue'), lid = root.getObjectByName('Paper'), tray = root.getObjectByName('Tray');
    let puff = 0, rush = 0;                    // how far the tissue has risen now that the lid is off it
    const rise = k => { fill.scale.y = .6 + .4 * k; fill.position.y = RIM * (1 - fill.scale.y); fill.updateMatrixWorld(true); };
    rise(0);                                   // before the page notes how each part of a grip lies
    return {
      ...made,
      update(dt, play) {
        const busy = made.update(dt, play);
        if (dt <= 0) return busy;
        const { part } = play, home = part ? play.stood : play.world, held = +(play.state === 'hold' && !part && play.raised() > 6e-4);
        const m1 = middle.follow(dt, home, held), m2 = bottom.follow(dt, middle.world, held);
        // The bottom one is the first to stand, and the others come down on it.
        const deep = bottom.sunk();
        if (deep > 0) { bottom.raise(deep); middle.raise(clamp(bottom.pressed(middle.world), 0, -middle.pressed(home))); }
        const inv = home.clone().invert();
        middle.show(inv); bottom.show(inv);
        const open = part?.has(lid) && !part.has(tray) ? smoothstep(play.raised(), .012, .04) : 0;
        for (let i = 0; i < 4; i++) { rush += ((open - puff) * 700 - rush * 26) * dt / 4; puff += rush * dt / 4; }
        const settling = Math.abs(open - puff) > 1e-3 || Math.abs(rush) > .01;
        if (!settling) { puff = open; rush = 0; }
        if (!part?.has(fill)) rise(puff);
        return busy || m1 || m2 || settling;
      },
    };
  },
};
