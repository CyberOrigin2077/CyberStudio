// 雪人布偶: a sitting plush doll, 33 cm with its pompom. +Z is its face.
//
// It is soft all over. Every mesh, its pile and its shadows run the same vertex code: parts swing
// about a few springy joints (arms, scarf ends, pompom, neck, and whatever hangs below the
// fingers), then the cloth is pushed back to where the fingers really are.
import * as T from '../../vendor/three/three.module.js';
import { clawAt, pinchAt } from '../grips.js';
import { CAPS, DENT, Pile } from '../fur.js';
import { hook } from '../studio.js';

const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);
const { clamp, smoothstep } = T.MathUtils;
const DOWN = v3(0, -1, 0), G = 9.81;

// ---------------------------------------------------------------- joints

const DOLL = 0, BODY = 1, BASE = 2, HEAD = 3, ARM = 4, TAIL = 6, POM = 8;

// Where each joint is, the lever from there to the middle of what it moves, how fast (Hz) and how
// freely it swings, and how far it may turn (radians). The fabric's own friction holds it once it is
// within `stick` radians of rest. `on` lists the joints that carry it; `when` says whether it is
// loose, given what the hand holds: the 'hat', the 'pom', the 'nose' or nothing.
const JOINTS = [
  { at: [0, 0, 0], arm: [0, -1, 0], hz: 1.2, damp: .05, stick: .012, max: .55, when: by => by && by !== 'hat' },   // the doll under the fingers, see HANG
  { at: [0, .190, 0], arm: [0, -.09, 0], hz: 2.2, damp: .10, stick: .005, max: .34, on: [DOLL], when: by => by },       // the body under the head
  { at: [0, 0, 0], arm: [0, .15, 0], hz: 2.4, damp: .14, stick: .002, max: .12, when: by => !by },                   // the doll on the table
  { at: [0, .185, 0], arm: [0, .06, 0], hz: 3.1, damp: .13, stick: .002, max: .2, on: [BASE], when: by => !by },        // the head on the body
  { at: [.056, .160, 0], arm: [.045, -.058, .008], hz: 2.3, damp: .14, stick: .007, max: .38, on: [DOLL, BODY, BASE] },
  { at: [-.056, .160, 0], arm: [-.045, -.058, .008], hz: 2.5, damp: .14, stick: .007, max: .38, on: [DOLL, BODY, BASE] },
  { at: [.020, .166, .064], arm: [.014, -.045, .010], hz: 2.7, damp: .13, stick: .010, max: .6, on: [DOLL, BODY, BASE] },
  { at: [-.020, .166, .064], arm: [-.016, -.045, .010], hz: 3.0, damp: .13, stick: .010, max: .6, on: [DOLL, BODY, BASE] },
  { at: [0, .297, -.003], arm: [0, .013, 0], hz: 4.2, damp: .12, stick: .006, max: .5, on: [BASE, HEAD], when: by => by !== 'pom' },
];

/** Which joint moves a point of an arm, scarf end or pompom, and by how much of its angle. */
function limb(name, x, y) {
  const left = x < 0 ? 1 : 0, u = Math.abs(x);
  if (name === 'Arms' || name === 'Mittens' || (name === 'Trim' && y < .15)) return [ARM + left, smoothstep((u - .056) * .61 + (.160 - y) * .79, -.004, .048)];
  if (name === 'Tails' || name === 'Fringe') return [TAIL + left, Math.min(1.5, Math.max(0, (.172 - y) / .07) ** 1.4)];
  return name === 'Pompom' ? [POM, 1] : [0, 0];
}

// What is pinched stays in the fingers and the doll hangs from its root: a pendulum with its middle
// at MIDDLE, whose cloth stretches by `give` within about `wide` of the root.
const MIDDLE = v3(0, .108, 0), HANG = {
  hat: { at: [0, .285, 0], give: .0025, wide: .05 },
  pom: { at: [0, .296, -.003], give: .011, wide: .016, loose: [0, 1] },
  nose: { at: [0, .209, .041], give: .009, wide: .020, loose: [1, 0] },
};

const t = v3(), r = v3(), acc = v3(), turned = (v, by, k = 1) => { const a = by.length(); return a > 1e-6 ? v.applyAxisAngle(r.copy(by).divideScalar(a), a * k) : v; };
/** A rotation vector in the doll's frame, on a damped spring. */
class Joint {
  constructor(spec) {
    Object.assign(this, spec, { at: v3(...spec.at), arm: v3(...spec.arm), w: 2 * Math.PI * spec.hz });
    this.lever = 1 / this.arm.lengthSq(); this.rub = spec.stick * this.w * this.w;
    this.turn = v3(); this.spin = v3(); this.jolt = v3(); this.push = v3(); this.was = v3(); this.from = v3();
  }
  /** Hang the doll from `at`. At rest its middle is below that point, whichever way it has to lean for it. */
  hang(at) {
    this.at.copy(at); this.arm.copy(MIDDLE).sub(at);
    this.lever = 1 / (this.arm.lengthSq() + .0056);
    t.copy(this.arm).normalize();
    this.home.copy(t).cross(DOWN).normalize().multiplyScalar(Math.acos(clamp(t.dot(DOWN), -1, 1)));
  }
  /** Aim the spring so that a point `p` it carries sits `by` further along `n`. */
  nudge(p, n, by) { r.copy(p).sub(this.at); this.push.copy(r).cross(n).multiplyScalar(by * this.w * this.w / Math.max(r.lengthSq(), .0025)); }
  /** `kick` is how much the joint's own velocity changed, `pull` gravity as it feels it. Returns whether it still moves. */
  step(dt, kick, pull, loose) {
    const { turn, spin, arm, lever, rub, max, home, stop } = this, w = loose ? this.w : 30, s0 = this.jolt.copy(spin), hangs = loose && home;
    if (loose) spin.addScaledVector(turned(t.copy(arm), turn).cross(kick), -lever);
    const n = Math.max(1, Math.ceil(dt * 240)), h = dt / n, fade = Math.exp(-2 * (loose ? this.damp : .6) * w * h);
    this.from.copy(turn);
    for (let i = 0; i < n; i++) {
      acc.copy(this.push);
      if (hangs) acc.addScaledVector(turned(t.copy(arm), turn).cross(pull), lever);
      else {
        acc.addScaledVector(turn, -w * w);
        if (loose) acc.addScaledVector(t.copy(arm).cross(r.copy(pull).addScaledVector(DOWN, -G)), lever);
      }
      const v = spin.length();
      if (v <= rub * h && acc.length() <= rub) { spin.set(0, 0, 0); break; }
      spin.multiplyScalar(Math.max(0, 1 - rub * h / Math.max(v, 1e-9))).addScaledVector(acc, h).multiplyScalar(fade);
      turn.addScaledVector(spin, h);
      t.copy(turn); if (hangs) t.sub(home);
      const a = t.length();
      if (a > max) { t.divideScalar(a); turn.addScaledVector(t, max - a); spin.addScaledVector(t, -1.3 * Math.max(0, spin.dot(t))); }
      // The belly is in the way: arms do not swing into it, nor do the scarf ends.
      const into = stop ? -.04 - turn.dot(stop) : 0;
      if (into > 0) { turn.addScaledVector(stop, into); spin.addScaledVector(stop, -1.35 * Math.min(0, spin.dot(stop))); }
    }
    // Leaning on one of those limits is rest, too.
    if (spin.lengthSq() < .01 && turn.distanceToSquared(this.from) < 1e-9) spin.set(0, 0, 0);
    s0.subVectors(spin, s0);
    return spin.lengthSq() > 0;
  }
}

// ---------------------------------------------------------------- cloth

/**
 * Vertex code that says where a point of the doll ends up.
 *   layer        thickness of flattened pile between this skin and a finger
 *   deep         a finger further inside than this belongs to the other side of the part
 *   seat, face   where and along which way the point sinks, if not at itself along its normal
 *   nose         the part bends sideways as a whole
 */
const soft = ({ layer = .0004, deep = .024, seat = 'p', face = 'n', nose = false } = {}) => `
  attribute vec2 limb;
  uniform vec4 capA[${CAPS}], capB[${CAPS}], handBall, give;
  uniform vec3 jointAt[${JOINTS.length}], jointTurn[${JOINTS.length}];
  uniform vec2 loose; uniform float squash;
  const float W = .0105;                         // how far the stuffing around a dent gives way
  void turn(inout vec3 p, inout vec3 n, int j, float w) {
    vec3 r = jointTurn[j] * w, o = jointAt[j]; float a = length(r);
    if (a < 1e-5) return;
    r /= a; p -= o;
    float c = cos(a), s = sin(a);
    p = o + p * c + cross(r, p) * s + r * dot(r, p) * (1. - c);
    n = n * c + cross(r, n) * s + r * dot(r, n) * (1. - c);
  }
  vec3 toFinger(int i, vec3 p) {
    vec3 a = capA[i].xyz, d = capB[i].xyz - a;
    return a + d * clamp(dot(p - a, d) / max(dot(d, d), 1e-8), 0., 1.) - p;
  }
  // Swinging parts, and the stretch near the root of whatever the doll hangs by.
  vec3 gather(vec3 p, inout vec3 n) {
    float y = p.y, neck = smoothstep(.150, .205, y), far = distance(p, jointAt[${DOLL}]), own = ${nose ? 'loose.y' : `limb.x > ${POM - .5} ? loose.x : 1.`};
    ${nose ? `
    // The nose is a soft stick.
    float z = clamp((p.z - .041) / .038, 0., 1.);
    // Where a finger lies deepest decides how far the whole stick bends; no part is pushed along it, or it would tear.
    vec2 push = vec2(0.); float most = 0.;
    if (distance(vec3(0., .209, .06), handBall.xyz) < handBall.w + .05) for (int k = 0; k < 6; k++) {
      float s = .1 + .18 * float(k); vec3 core = vec3(0., .2092 - .002 * s, .041 + .038 * s); vec2 sum = vec2(0.);
      for (int i = 0; i < ${CAPS}; i++) {
        if (capA[i].w <= 0.) continue;
        vec3 v = toFinger(i, core); float over = capA[i].w + mix(.0068, .002, s) - length(v);
        if (over > 0.) sum -= normalize(v.xy + vec2(0., 1e-5)) * over;
      }
      float need = length(sum) / smoothstep(-.15, .45, s);
      if (need > most) { most = need; push = normalize(sum) * min(need, .016); }
    }
    p.xy += push * smoothstep(-.15, .45, z);` : `
    if (limb.y > 0.) turn(p, n, int(limb.x + .5), limb.y);`}
    turn(p, n, ${BODY}, 1. - neck);
    p += give.xyz * own * (1. - exp(-pow(far * give.w, 1.4)));
    turn(p, n, ${DOLL}, own * smoothstep(.003, .034, far));
    turn(p, n, ${HEAD}, neck);
    turn(p, n, ${BASE}, smoothstep(0., .2, y));
    p *= vec3(1. + .5 * squash, 1. - squash, 1. + .5 * squash);
    return p;
  }
  // Then the fingers: the cloth lies on each one's curve and eases out around it.
  vec3 settle(vec3 p, inout vec3 n) {
    vec3 seat = ${seat}, face = ${face};
    p = gather(p, n);
    ${seat === 'p' && face === 'n' ? 'seat = p; face = n;' : 'seat = gather(seat, face);'}
    if (distance(seat, handBall.xyz) > handBall.w + .05) return p;
    float sum = 0.; vec3 tilt = vec3(0.);
    for (int i = 0; i < ${CAPS}; i++) {
      float r = capA[i].w;
      if (r <= 0.) continue;
      vec3 v = toFinger(i, seat); float h = dot(v, face), sink = r + ${layer.toFixed(5)} - h;
      if (sink <= 0. || sink > ${deep.toFixed(4)}) continue;
      vec3 side = v - face * h; float l = length(side);
      float edge = sqrt(W * W + 2. * sink * r) - W, s = l < edge ? sink - l * l / (2. * r) : (sink - edge * edge / (2. * r)) * exp((edge - l) / W);
      float slope = l < edge ? l / r : s / W;
      s *= 100. * (1. - smoothstep(${(deep * .7).toFixed(4)}, ${deep.toFixed(4)}, sink));
      float k = s * s * s; k *= k * s;
      sum += k * s; tilt += k * slope * side / max(l, 1e-5);
    }
    if (sum < 1e-12) return p;
    float s = pow(sum, .125);                    // a smooth maximum over the fingers
    n = normalize(n + tilt / pow(s, 7.));
    return p - face * s * .01;
  }`;

const HEAD_AT = 'vec3(0., .21, -.002)', HEAD_IN = 'vec3(370., 625., 434.)';       // centre and 1/half-size^2 of the head
const KIND = {
  cloth: {},
  cap: { face: 'normalize(mix(n, normalize(p - vec3(0., .245, -.003)), smoothstep(.276, .290, p.y)))' },      // up where the ribs are gathered they all sink one way, or the folds would cross
  fur: { layer: .0014 },
  nose: { layer: .0005, deep: .006, nose: true },
  bead: { layer: .0030, seat: 'vec3(sign(p.x) * .0115, .218, .0425)', face: `normalize((seat - ${HEAD_AT}) * ${HEAD_IN})` },
  cord: { layer: .0010, face: `normalize((p - ${HEAD_AT}) * ${HEAD_IN})` },
  scarf: { face: 'normalize(vec3(p.x, 0., p.z * 1.2))' },            // sinks towards the belly it lies on
};

// ---------------------------------------------------------------- knitting

/** Red and green stripes three rows wide, their boundaries following the V of the stitches. Colours are linear; those of the fringe are in the model. */
const stripes = hook('snowman-stripes', s => {
  s.fragmentShader = s.fragmentShader.replace('#include <map_fragment>', `#include <map_fragment>
    float row = (vMapUv.y * 12. + .24 - .40 * pow(abs(2. * fract(vMapUv.x * 12.) - 1.), .8)) / 3.;
    float band = fract(row * .5) * 2., edge = band < 1. ? -min(band, 1. - band) : min(band - 1., 2. - band);
    float red = clamp(edge / max(fwidth(vMapUv.y) * 4., .03) + .5, 0., 1.);
    diffuseColor.rgb *= mix(vec3(.018, .160, .026), vec3(.500, .010, .011), red);`);
});

/** Two plies twisted round each other, with loose fibres. The UVs count turns along the thread. */
const yarn = hook('snowman-yarn', s => {
  s.vertexShader = 'varying vec2 vYarn;\n' + s.vertexShader.replace('#include <uv_vertex>', '#include <uv_vertex>\n vYarn = uv;');
  s.fragmentShader = 'varying vec2 vYarn;\n' + s.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
    float ply = 6.2832 * (vYarn.x + vYarn.y), groove = pow(abs(sin(ply)), 3.), far = fwidth(ply);
    float hair = .5 + .5 * sin(9. * ply + 14. * vYarn.y + 2. * sin(5. * vYarn.y + 2. * ply));
    diffuseColor.rgb *= mix(1.0, .14, groove * (1. - smoothstep(.8, 2.4, far))) * mix(1., .60 + .62 * hair, 1. - smoothstep(.08, .3, far));`);
});

// The three fingers a pinch does not need, held out of the way.
const AWAY = { middle: [-14, -2, 28, -15], ring: [-6, -5, 20, -10], little: [2, -9, 14, -8] };

export default {
  key: 'snowman', name: '雪人', thumb: { yaw: -.35, pitch: .12, room: 1.06 }, url: 'assets/objects/snowman.glb',
  tips: {
    hold: '整只手罩住帽子，指尖陷进毛线里，提起来身体会跟着轻轻晃',
    pinch: '捏毛球，帽顶会被拽尖，整只荡起来；捏胡萝卜鼻子，它就仰着挂在指尖上',
    touch: '顺着白绒毛摸，毛会倒向一边；用力按会陷下去，松开再弹回来',
  },
  mass: .3, scale: .17,
  view: { yaw: -.3, pitch: .14, dist: 1.27, target: [-.01, .184, 0] },
  lifted: { yaw: -.3, pitch: .1, dist: 1.3, target: [-.03, .222, 0] },
  body: { com: [0, .11, 0], bounce: .12, upright: 9 },
  collide: m => ['Sweater', 'Hat', 'Scarf', 'Felt', 'Proxy'].includes(m.material.name),
  soft: { touch: 0, press: -.006, grip: -.008 },
  stroke: { smooth: .022, tilt: 14, lean: [.95, -.15, -.25] },           // reaching in from the left keeps the face in sight
  grips: [
    clawAt({ at: [0, .27, -.003], palm: [-.49, -.87, .09], fingers: [.58, -.25, .78], radius: .052, by: 'hat' }),
    pinchAt({ at: [0, .309, -.003], axis: [.9, -.38, .25], dir: [.3, -1, .05], width: .022, others: AWAY, skin: -.004, lift: .06, by: 'pom', lifted: { yaw: -.3, pitch: .1, dist: 1.42, target: [-.03, .25, 0] } }),
    pinchAt({
      at: [0, .2083, .063], axis: [.704, -.704, -.087], dir: [-.643, -.582, -.498], width: .010, skin: -.0012, lift: .09, by: 'nose',
      others: { middle: [4, -2, 16, -9], ring: [12, -5, 12, -7], little: [20, -9, 10, -6] },
      lifted: { yaw: -.6, pitch: .1, dist: 1.28, target: [-.01, .244, .02] },
    }),
  ],
  finish(m) {
    const cloth = (sheen, tint, rough) => { m.sheen = sheen; m.sheenColor = new T.Color(...tint); m.sheenRoughness = rough; };
    if (m.name === 'Sweater') cloth(.45, [.5, .46, .4], .6);
    if (m.name === 'Hat') cloth(.5, [.45, .1, .1], .5);
    if (m.name === 'Scarf') cloth(.45, [.3, .25, .2], .5);
    if (m.name === 'Fringe') cloth(.4, [.3, .22, .18], .6);
    if (m.name === 'Felt') cloth(.6, [.7, .28, .1], .5);
    if (m.name === 'Bead') { m.clearcoat = 1; m.clearcoatRoughness = .08; }
    for (const t of [m.map, m.normalMap]) if (t) t.anisotropy = 8;
  },

  build({ root }) {
    const at = n => root.getObjectByName(n), face = at('Face'), trim = at('Trim'), pom = at('Pompom'), nose = at('Nose');
    at('Proxy').visible = false;

    // ---- pile
    const s = face.userData.smile, smile = [];
    for (let i = 0; i < s.length; i += 3) smile.push([s[i], s[i + 1]]);
    // How far a point of the face is from whatever is sewn on it.
    const clear = (x, y, z) => {
      if (z < 0) return .02;
      let d = Math.min(Math.hypot(Math.abs(x) - .0115, y - .218) - .0041, Math.hypot(x, y - .209) - .0074);
      for (let i = 1; i < smile.length; i++) {
        const [ax, ay] = smile[i - 1], dx = smile[i][0] - ax, dy = smile[i][1] - ay, t = clamp(((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy), 0, 1);
        d = Math.min(d, Math.hypot(x - ax - dx * t, y - ay - dy * t) - .0015);
      }
      return d;
    };
    // Combed down and outwards, flowing round the features rather than over or away from them.
    const dir = v3(), nap = (x, y, z) => {
      const e = .0005, gx = (clear(x + e, y, z) - clear(x - e, y, z)) / (2 * e), gy = (clear(x, y + e, z) - clear(x, y - e, z)) / (2 * e);
      const near = Math.exp(-Math.max(0, clear(x, y, z) - .001) / .004), into = Math.min(0, x * 9 * gx - .75 * gy) - .12;
      return dir.set(x * 9 - gx * into * near, -.75 - gy * into * near, z * 5);
    };
    const piles = [
      new Pile(face, { count: 54000, length: .0050, width: .0010, lean: .5, unruly: .8, root: [1.04, 1.02, .99], tip: [1.12, 1.105, 1.075], shade: .93, comb: nap, mask: (x, y, z) => y < .184 || y > .238 ? 0 : clamp(clear(x, y, z) / .0006 + 1, 0, 1), chunks: 6, map: 512 }),
      new Pile(trim, { count: 40000, length: .0080, width: .0016, lean: .34, unruly: 2, root: [.66, .59, .50], tip: [.95, .88, .78], shade: .62, chunks: 12, map: 512 }),
      new Pile(pom, { count: 9000, length: .0125, width: .0024, lean: .16, unruly: 3, root: [.11, .003, .004], tip: [.35, .020, .022], shade: .4, chunks: 4, map: 256 }),
      new Pile(nose, { count: 5000, length: .0012, width: .00055, lean: .6, unruly: 1.6, root: [.60, .075, .004], tip: [.80, .125, .008], shade: .7, chunks: 2, map: 128 }),
    ];

    // ---- one deformation for everything
    const { capA, capB, handBall } = piles[0].press, joints = JOINTS.map(j => new Joint(j)), doll = joints[DOLL];
    doll.home = v3();
    joints[ARM].stop = v3(0, 0, 1); joints[ARM + 1].stop = v3(0, 0, -1);
    joints[TAIL].stop = joints[TAIL + 1].stop = v3(-1, 0, 0);
    const u = {
      jointAt: { value: joints.map(j => j.at) }, jointTurn: { value: joints.map(() => v3()) },
      give: { value: new T.Vector4(0, 0, 0, 1) }, loose: { value: new T.Vector2(1, 1) }, squash: { value: 0 },
    };
    const hooks = new Map(), pileOf = new Map(piles.map(p => [p.mesh, p]));
    const kind = { Hat: 'cap', Face: 'fur', Trim: 'fur', Pompom: 'fur', Nose: 'nose', Eyes: 'bead', Mouth: 'cord', Tails: 'scarf', Fringe: 'scarf' };
    const limbs = (p, name, Kind) => {
      const out = new Float32Array(p.count * 2);
      for (let i = 0; i < p.count; i++) out.set(limb(name, p.getX(i), p.getY(i)), 2 * i);
      return new Kind(out, 2);
    };
    for (const m of root.children.slice()) {
      if (!m.isMesh || m.name === 'Proxy') continue;
      const k = kind[m.name] ?? 'cloth', code = soft(KIND[k]), g = m.geometry, own = { capA, capB, handBall, ...u };
      g.setAttribute('limb', limbs(g.attributes.position, m.name, T.BufferAttribute));
      const bend = hook('snowman-' + k, s => {
        Object.assign(s.uniforms, own);
        s.vertexShader = code + '\n' + s.vertexShader
          .replace('#include <beginnormal_vertex>', 'vec3 softN = normal, softP = settle(position, softN); vec3 objectNormal = softN;')
          .replace('#include <begin_vertex>', 'vec3 transformed = softP;');
      });
      hooks.set(m, m.material.name === 'Scarf' ? [bend, stripes] : m.name === 'Fringe' ? [bend, yarn] : bend);
      const d = m.customDepthMaterial = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
      d.customProgramCacheKey = () => 'snowman-depth-' + k;
      d.onBeforeCompile = s => {
        Object.assign(s.uniforms, own);
        s.vertexShader = code + '\n' + s.vertexShader.replace('#include <begin_vertex>', 'vec3 softN = normal; vec3 transformed = settle(position, softN);');
      };
      // The pile stands on the same cloth: swap its own softness for this one.
      const p = pileOf.get(m);
      if (!p) continue;
      for (const { geometry: g } of p.group.children) {
        g.setAttribute('limb', limbs(g.attributes.iPos, m.name, T.InstancedBufferAttribute));
        g.boundingBox = new T.Box3().setFromBufferAttribute(g.attributes.iPos);       // a strand itself is a metre long before it is placed
      }
      for (const mat of [p.material, p.depth]) {
        const was = mat.onBeforeCompile, key = mat.customProgramCacheKey();
        mat.onBeforeCompile = (s, r) => { was.call(mat, s, r); Object.assign(s.uniforms, u); s.vertexShader = s.vertexShader.replace(DENT, () => code); };
        mat.customProgramCacheKey = () => key + '|snowman-' + k;
      }
      Object.assign(p.pass.uniforms, u);
      p.pass.vertexShader = p.pass.vertexShader.replace(DENT, () => code);
    }
    // The face stays clean: its pile is clipped short round the features, and in stills only some of
    // it throws shadows, or every gap between the fibres turns grey.
    const plush = piles[0];
    for (const m of plush.group.children) {
      const g = m.geometry, q = g.attributes.iPos, cut = new Float32Array(q.count), all = g.instanceCount;
      for (let i = 0; i < q.count; i++) cut[i] = .5 + .5 * smoothstep(clear(q.getX(i), q.getY(i), q.getZ(i)), 0, .007);
      g.setAttribute('iCut', new T.InstancedBufferAttribute(cut, 1));
      m.onBeforeShadow = () => { g.instanceCount = Math.ceil(all * .15); };
      m.onAfterShadow = () => { g.instanceCount = all; };
    }
    for (const mat of [plush.material, plush.depth]) {
      const was = mat.onBeforeCompile, key = mat.customProgramCacheKey();
      mat.onBeforeCompile = (s, r) => { was.call(mat, s, r); s.vertexShader = 'attribute float iCut;\n' + s.vertexShader.replace('float len = pileLength *', 'float len = pileLength * iCut *'); };
      mat.customProgramCacheKey = () => key + '|snowman-cut';
    }
    // Where the comb is not simply along the UVs, strokes have to be written down in the comb's frame.
    const g = face.geometry, q = g.attributes.position, way = new Float32Array(q.count * 3);
    for (let i = 0; i < q.count; i++) nap(q.getX(i), q.getY(i), q.getZ(i)).toArray(way, 3 * i);
    g.setAttribute('nap', new T.BufferAttribute(way, 3));
    const pass = piles[0].pass;
    pass.vertexShader = 'attribute vec3 nap; varying vec3 C;\n' + pass.vertexShader.replace('U = uv;', 'U = uv; C = nap;');
    pass.fragmentShader = 'varying vec3 C;\n' + pass.fragmentShader.replace('c = normalize(c - n * dot(c, n));', 'c = normalize(C - n * dot(C, n));');

    // ---- motion
    const back = new T.Quaternion(), quat = new T.Quaternion(), pull = v3(), hung = v3(), kick = v3(), speed = v3(), lag = v3(), p = v3(), n = v3(), fell = { v: 0, x: 0, dx: 0 }, sag = { x: 0, dx: 0 };
    let held, felt = [], moving = false;
    const spring = (o, dt, w, damp, to) => {
      const n = Math.max(1, Math.ceil(dt * 240)), h = dt / n;
      if (Math.abs(o.x - to) < 1e-4 && Math.abs(o.dx) < 2e-3) { o.x = to; o.dx = 0; return false; }
      for (let i = 0; i < n; i++) { o.dx = (o.dx + (to - o.x) * w * w * h) * Math.exp(-2 * damp * w * h); o.x += o.dx * h; }
      return true;
    };
    // How far below the table the base would be if the doll turned by this share of its angles.
    const FEET = Array.from({ length: 8 }, (_, i) => v3(.066 * Math.sin(i * Math.PI / 4), 0, .062 * Math.cos(i * Math.PI / 4)));
    const drop = k => Math.max(...FEET.map(f => {
      turned(p.copy(f).sub(joints[BODY].at), joints[BODY].turn, k).add(joints[BODY].at);
      return -turned(p.sub(doll.at), doll.turn, k).add(doll.at).applyQuaternion(quat).y;
    }));

    function update(dt, play) {
      const { body } = play.item, by = play.state === 'hold' ? play.grip.g.by : undefined, still = body.asleep && !by;
      let busy = false;
      if (dt <= 0) return moving;
      quat.copy(still ? body.rest : body.q); back.copy(quat).conjugate();
      pull.copy(DOWN).applyQuaternion(back).multiplyScalar(G);
      if (by && by !== held) { doll.hang(t.set(...HANG[by].at)); u.loose.value.set(...(HANG[by].loose ?? [1, 1])); }
      held = by;

      // A finger that presses pushes the doll away a little; let go and it springs back.
      for (const j of joints) j.push.set(0, 0, 0);
      const press = play.mode === 'touch' && play.state === 'free' ? play.push * play.stroking : 0;
      if (play.contacts.length) felt = play.contacts;
      if (press > .01 && felt.length) {
        p.set(0, 0, 0); n.set(0, 0, 0);
        for (const c of felt) { p.add(c.point); n.sub(c.normal); }
        p.divideScalar(felt.length); n.normalize();
        const x = Math.abs(p.x), k = clamp(((x - .054) * .052 - (p.y - .158) * .098) / .0123, 0, 1), left = p.x < 0 ? 1 : 0;
        if (Math.hypot(x - .054 - .052 * k, p.y - .158 + .098 * k, p.z - .008 * k) < .027 + .008 * k) joints[ARM + left].nudge(p, n, .006 * press);
        else {
          if (p.y > .298) joints[POM].nudge(p, n, .004 * press);
          if (p.y > .17) joints[HEAD].nudge(p, n, .003 * press);
          joints[BASE].nudge(p, n, .003 * press);
        }
      }

      joints.forEach((j, i) => {
        // Velocity of the joint with the rigid body, then what the joints carrying it add.
        if (still) speed.set(0, 0, 0);
        else speed.copy(j.at).sub(body.com).applyQuaternion(body.q).cross(body.w).negate().add(body.v);
        kick.subVectors(speed, j.was).applyQuaternion(back);
        j.was.copy(speed);
        for (const k of j.on ?? []) kick.addScaledVector(t.subVectors(j.at, joints[k].at).cross(joints[k].jolt), -1);
        // Whatever the doll carries feels gravity in the doll's own, tilted frame.
        if (i !== DOLL) turned(hung.copy(pull), doll.turn, -1);
        busy = j.step(dt, kick, i === DOLL ? pull : hung, j.when ? !!j.when(by) : true) || busy;
        u.jointTurn.value[i].copy(j.turn);
      });

      // Hanging cloth stretches, and the feet leave the table only once it is taut.
      const room = Math.max(0, body.lowest()), hang = by && HANG[by];
      busy = spring(sag, dt, by ? 27 : 45, by ? .16 : .5, hang ? hang.give : 0) || busy;
      const taut = Math.min(Math.max(0, sag.x), by ? room : 1);
      if (hang) u.give.value.w = 1 / hang.wide;
      t.copy(doll.arm).normalize().multiplyScalar(taut);
      Object.assign(u.give.value, { x: t.x, y: t.y, z: t.z });
      // Near the table it tilts and swings only as far as its base has room for.
      let fit = 1;
      if (doll.turn.lengthSq() + joints[BODY].turn.lengthSq() > 1e-7) {
        const top = drop(0) + room - taut;
        if (drop(1) > top) { let lo = 0; for (let i = 0; i < 9; i++) { const k = (lo + fit) / 2; if (drop(k) > top) fit = k; else lo = k; } fit = lo; }
      }
      u.jointTurn.value[DOLL].multiplyScalar(fit); u.jointTurn.value[BODY].multiplyScalar(fit);

      // Landing squashes the stuffing.
      const vy = still ? 0 : body.v.y, hit = by ? 0 : vy - fell.v + (still ? 0 : G * dt);
      fell.v = vy;
      if (hit > .2) fell.dx += Math.min(1.6, hit) * 2.4;
      busy = spring(fell, dt, 30, .2, 0) || busy;
      u.squash.value = clamp(fell.x, -.05, .1);

      // Pile trails behind and droops.
      speed.copy(still ? DOWN : body.v).multiplyScalar(still ? 0 : -.3).clampLength(0, .4).addScaledVector(DOWN, .12).applyQuaternion(back);
      if (lag.distanceTo(speed) > .004) { lag.lerp(speed, 1 - Math.exp(-dt * 16)); busy = true; }
      for (const q of piles) q.uniforms.sway.value.copy(lag);
      return (moving = busy);
    }
    return { piles, hooks, update };
  },
};
