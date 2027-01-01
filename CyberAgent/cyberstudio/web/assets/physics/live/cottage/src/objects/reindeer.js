// 白驯鹿: a plush reindeer, 51 cm to the tips of its antlers. +Z is the way it looks, +X its left.
//
// It is soft all over. Every mesh, its fur and its shadows run the same vertex code: parts swing
// about a few springy joints (legs, trunk, head, tail, ears, the ends of the scarf), then the cloth
// is pushed back to where the fingers really are. The skin's vertices say how the coat grows on
// them (see `coat` in tools/export/reindeer.py).
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, pose, wrapAt } from '../grips.js';
import { CAPS, DENT, Pile } from '../fur.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';

const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);
const { clamp, smoothstep } = T.MathUtils;
const DOWN = v3(0, -1, 0), G = 9.81;

// ---------------------------------------------------------------- joints

const BODY = 0, NECK = 1, HEAD = 2, BASE = 3, LEG = 4, TAIL = 8, EAR = 9, END = 11;

// Where each joint is, the lever from there to the middle of what it moves, how fast (Hz) and how freely
// it swings, and how far it may turn (radians). The fabric's own friction holds it once it is within
// `stick` radians of rest. `on` lists the joints that carry it; `when` says whether it is loose, given
// what the hand holds; one that `sags` was held up by the legs until the deer left the table.
const leg = (x, z) => ({ at: [x, .197, z], arm: [0, -.1, 0], hz: 2.0, damp: .2, stick: .006, max: .3, on: [NECK, BODY], when: by => by, sags: true });
const JOINTS = [
  { at: [0, .246, .080], arm: [0, -.075, -.095], hz: 2.7, damp: .2, stick: .003, max: .3, on: [NECK], when: by => by, sags: true },    // the trunk under the neck
  { at: [0, .350, .112], arm: [0, -.150, -.100], hz: 2.6, damp: .2, stick: .003, max: .3, when: by => by === 'antler', sags: true },   // all of it under the head
  { at: [0, .350, .112], arm: [0, .060, .015], hz: 3.4, damp: .13, stick: .002, max: .2, on: [BASE], when: by => by !== 'antler' },     // the head on the neck
  { at: [0, 0, 0], arm: [0, .22, .02], hz: 3.0, damp: .13, stick: .002, max: .06, when: by => !by },                                     // the deer on its legs
  leg(.025, .062), leg(-.025, .062), leg(.022, -.062), leg(-.022, -.062),
  { at: [0, .224, -.099], arm: [0, .016, -.018], hz: 5.2, damp: .12, stick: .006, max: .5, on: [NECK, BODY] },
  { at: [.0145, .3785, .1125], arm: [.018, .009, -.009], hz: 6.1, damp: .11, stick: .006, max: .5, on: [HEAD, BASE] },
  { at: [-.0145, .3785, .1125], arm: [-.018, .009, -.009], hz: 5.7, damp: .11, stick: .006, max: .5, on: [HEAD, BASE] },
  { at: [-.025, .267, .106], arm: [-.006, -.042, .002], hz: 1.8, damp: .2, stick: .012, max: .6, on: [BASE] },
  { at: [-.018, .267, .113], arm: [.011, -.032, .002], hz: 2.1, damp: .2, stick: .012, max: .6, on: [BASE] },
];

const t = v3(), r = v3(), acc = v3();
const turned = (v, by, k = 1) => { const a = by.length(); return a > 1e-6 ? v.applyAxisAngle(r.copy(by).divideScalar(a), a * k) : v; };
/** A rotation vector in the deer's frame, on a damped spring. */
class Joint {
  constructor(spec) {
    Object.assign(this, spec, { at: v3(...spec.at), arm: v3(...spec.arm), w: 2 * Math.PI * spec.hz });
    this.lever = .75 / this.arm.lengthSq(); this.rub = spec.stick * this.w * this.w;
    this.turn = v3(); this.spin = v3(); this.jolt = v3(); this.push = v3(); this.was = v3(); this.from = v3();
  }
  /** Aim the spring so that a point `p` it carries sits `by` further along `n`. */
  nudge(p, n, by) { r.copy(p).sub(this.at); this.push.copy(r).cross(n).multiplyScalar(by * this.w * this.w / Math.max(r.lengthSq(), .0009)); }
  /** `kick` and `twist` are how much the velocity and the spin of what carries it changed, `pull` gravity as it feels it. Standing on the table it comes to rest sooner. Returns whether it still moves. */
  step(dt, kick, twist, pull, loose, stands) {
    const { turn, spin, arm, lever, max, stop } = this, w = loose ? this.w : 34, damp = loose ? this.damp * (stands ? 2 : 1) : .6, rub = this.rub * (stands ? 2 : 1), before = this.jolt.copy(spin);
    if (loose) spin.addScaledVector(turned(t.copy(arm), turn).cross(kick), -lever).addScaledVector(twist, -.8);
    const n = Math.max(1, Math.ceil(dt * 240)), h = dt / n, fade = Math.exp(-2 * damp * w * h);
    this.from.copy(turn);
    for (let i = 0; i < n; i++) {
      acc.copy(this.push).addScaledVector(turn, -w * w);
      if (loose) {
        acc.addScaledVector(turned(t.copy(arm), turn).cross(pull), lever);
        if (!this.sags) acc.addScaledVector(t.copy(arm).cross(DOWN), -G * lever);      // how it hangs at rest is how it was sewn
      }
      const v = spin.length();
      if (v <= rub * h && acc.length() <= rub) { spin.set(0, 0, 0); break; }
      spin.multiplyScalar(Math.max(0, 1 - rub * h / Math.max(v, 1e-9))).addScaledVector(acc, h).multiplyScalar(fade);
      turn.addScaledVector(spin, h);
      const a = turn.length();
      if (a > max) { t.copy(turn).divideScalar(a); turn.addScaledVector(t, max - a); spin.addScaledVector(t, -1.3 * Math.max(0, spin.dot(t))); }
      // The scarf lies flat on the chest: it can neither swing into it nor turn one edge that way.
      if (stop) turn.y = spin.y = 0;
      const into = stop ? -.02 - turn.dot(stop) : 0;
      if (into > 0) { turn.addScaledVector(stop, into); spin.addScaledVector(stop, -1.3 * Math.min(0, spin.dot(stop))); }
    }
    // Leaning on one of those limits is rest, too.
    if (spin.lengthSq() < .01 && turn.distanceToSquared(this.from) < 1e-9) spin.set(0, 0, 0);
    before.subVectors(spin, before);
    return spin.lengthSq() > 0;
  }
}

// ---------------------------------------------------------------- cloth

/**
 * Vertex code that says where a point of the deer ends up. `layer` is the thickness of flattened
 * fur or cloth between this skin and a finger; leave it out for parts that do not give way. The
 * two sides of a `loose` cloth move together, towards the neck.
 */
const soft = (layer, loose) => `
  attribute vec2 limb;                           // the joint it hangs on, counted from 1, and how much it follows
  uniform vec4 capA[${CAPS}], capB[${CAPS}], handBall;
  uniform vec3 jointAt[${JOINTS.length}], jointTurn[${JOINTS.length}];
  uniform float squash;
  vec3 aside = vec3(0.);                         // out from beside a finger, to where the light is; in a folded cloth that would be inside the next fold
  void turn(inout vec3 p, inout vec3 n, int j, float w) {
    if (w <= 0.) return;
    vec4 q = normalize(vec4(.5 * w * jointTurn[j], 1.));
    p -= jointAt[j];
    p += 2. * cross(q.xyz, cross(q.xyz, p) + q.w * p) + jointAt[j];
    n += 2. * cross(q.xyz, cross(q.xyz, n) + q.w * n);
  }
  // Everything that swings.
  vec3 gather(vec3 p, inout vec3 n) {
    float high = p.y, neck = smoothstep(-.040, .018, dot(p - vec3(0., .250, .082), vec3(0., .94, .34)));
    float head = smoothstep(-.020, .016, dot(p - vec3(0., .350, .112), vec3(0., .87, .5)));
    if (limb.x > .5) turn(p, n, int(limb.x - .5), limb.y);
    turn(p, n, ${BODY}, 1. - neck);
    turn(p, n, ${NECK}, 1. - head);
    turn(p, n, ${HEAD}, head);
    turn(p, n, ${BASE}, smoothstep(0., .2, high));
    return p * vec3(1. + .4 * squash, 1. - squash, 1. + .4 * squash);
  }
  // Then the fingers: the cloth lies on each one's curve, eases out around it and swells a little beside it.
  vec3 settle(vec3 p, inout vec3 n) {
    p = gather(p, n);${layer === undefined ? '' : `
    if (distance(p, handBall.xyz) > handBall.w + .04) return p;
    vec3 way = ${loose ? 'p - vec3(0., .281, .0955); way = normalize(way - vec3(0., .922, .388) * dot(way, vec3(0., .922, .388)))' : 'n'};
    const float W = .0045;                       // how far the stuffing around a dent gives way
    float sum = 0., swell = 0.; vec3 tilt = vec3(0.);
    for (int i = 0; i < ${CAPS}; i++) {
      float r = capA[i].w;
      if (r <= 0.) continue;
      vec3 a = capA[i].xyz, d = capB[i].xyz - a, v = a + d * clamp(dot(p - a, d) / max(dot(d, d), 1e-8), 0., 1.) - p;
      float h = dot(v, way), sink = r + ${layer.toFixed(5)} - h;
      if (sink <= 0. || h <= 0.) continue;       // behind the finger: the wall beside it, or the far side of a thin part
      vec3 side = v - way * h; float l = length(side);
      float edge = sqrt(W * W + 2. * sink * r) - W, s = l < edge ? sink - l * l / (2. * r) : (sink - edge * edge / (2. * r)) * exp((edge - l) / W);
      float slope = l < edge ? l / r : s / W, g = (l / r - 1.55) / .55;
      swell = max(swell, .28 * min(sink, .005) * exp(-g * g));
      s *= 100. * smoothstep(0., .5, h / length(v));
      float k = s * s * s; k *= k * s;
      sum += k * s; tilt += k * slope * side / max(l, 1e-5);
    }
    p += way * swell;
    if (sum < 1e-12) return p;
    float s = pow(sum, .125);                    // a smooth maximum over the fingers
    p -= way * s * .01;
    n = normalize(n + tilt / pow(s, 7.));${loose ? '' : `
    aside = -tilt / max(length(tilt), 1e-9) * .007 * smoothstep(0., .25, s);`}`}
    return p;
  }`;
// How each mesh gives way: its layer.
const LAYER = { Skin: .0012, Stitches: .0008, Scarf: .0004, Tails: .0004, Fringe: .0004, Pompoms: .0030 };

// ---------------------------------------------------------------- the coat

const LONGEST = .012;                            // what the exporter's lengths are shares of
// The exporter counts limbs from the skin's point of view: four legs, the tail, two ears.
const JOINT_OF = [0, LEG + 1, LEG + 2, LEG + 3, LEG + 4, TAIL + 1, EAR + 1, EAR + 2];

/**
 * Blends what `data` says about the corners of a mesh, so many numbers for each, for the roots of a pile. The pile sows
 * them triangle by triangle, in the order of the index, so this only has to keep up with it. The last but one number
 * is a joint and cannot be blended.
 */
function follow({ index: { array: ix }, attributes: { position } }, data) {
  const W = data.length / position.count, out = new Float32Array(W), corners = [v3(), v3(), v3()], face = new T.Triangle(...corners), plane = new T.Plane(), at = v3(), w = v3();
  let i = -3;
  const here = () => i >= 0 && Math.abs(plane.distanceToPoint(at)) < 1e-7 && face.getBarycoord(at, w) && Math.min(w.x, w.y, w.z) > -1e-4;
  return (x, y, z) => {
    at.set(x, y, z);
    for (let n = 0; n < ix.length && !here(); n += 3) {
      i = (i + 3) % ix.length;
      corners.forEach((c, k) => c.fromBufferAttribute(position, ix[i + k]));
      face.getPlane(plane);
    }
    const a = W * ix[i], b = W * ix[i + 1], c = W * ix[i + 2];
    for (let k = 0; k < W; k++) out[k] = w.x * data[a + k] + w.y * data[b + k] + w.z * data[c + k];
    out[W - 2] = data[a + W - 2];
    return out;
  };
}

/**
 * A pile in which every ribbon has a length, a calm (see the shadows below) and a colour (3) of its own: `fill` writes
 * them into `own`, given the row of `data` at its root. `data` ends with the joint and how much the root follows it.
 */
function sow(mesh, { comb, mask, ...look }, fill, data = mesh.geometry.attributes.limb.array) {
  const read = follow(mesh.geometry, data), last = data.length / mesh.geometry.attributes.position.count - 1, own = new Float32Array(7), rows = new Float32Array(7 * look.count);
  // The pile sorts its roots once they are sown, so what they are is found again by place.
  const rowOf = new Map(), place = (x, y, z) => Math.fround(x) + 16 * Math.fround(y) + 256 * Math.fround(z);
  const pile = new Pile(mesh, {
    ...look,
    mask: mask && ((x, y, z, n) => mask(read(x, y, z), y, n)),
    comb(x, y, z, n, along) {
      const d = read(x, y, z);
      own[5] = d[last - 1]; own[6] = d[last];
      fill(own, d, x, y, z, n);
      rows.set(own, 7 * rowOf.size);
      rowOf.set(place(x, y, z), rowOf.size);
      return comb ? comb(d) : along;
    },
  });
  for (const { geometry: g } of pile.group.children) {
    const p = g.attributes.iPos, all = new T.InstancedInterleavedBuffer(new Float32Array(7 * p.count), 7);
    for (let i = 0; i < p.count; i++) for (let k = 0, row = 7 * rowOf.get(place(p.getX(i), p.getY(i), p.getZ(i))); k < 7; k++) all.array[7 * i + k] = rows[row + k];
    g.setAttribute('iCut', new T.InterleavedBufferAttribute(all, 2, 0));
    g.setAttribute('iTint', new T.InterleavedBufferAttribute(all, 3, 2));
    g.setAttribute('limb', new T.InterleavedBufferAttribute(all, 2, 5));
  }
  return pile;
}

const RED = [.44, .012, .014], GREEN = [.016, .085, .032];
const POMS = [[0, .038, GREEN], [.0242, .024, RED], [.0242, -.004, GREEN], [0, -.018, RED], [-.0242, -.004, GREEN], [-.0242, .024, RED]];

// ---------------------------------------------------------------- surfaces

/**
 * A surface hook. `set` puts what the surface depends on into the varying vAt; `look` may change diffuseColor and set
 * `gloss`, added to the roughness; `tall` is the relief in millimetres, as a function of `at`. It is worked out at
 * three places: the screen derivative of a single height is the same over two by two pixels and shows as a grid.
 */
const surface = (name, set, look, tall = 'return 0.;', more = '') => hook('reindeer-' + name, s => {
  s.vertexShader = `varying vec4 vAt;${set.includes('color') ? ' attribute vec4 color;' : ''}\n` + s.vertexShader.replace('#include <uv_vertex>', `#include <uv_vertex>\nvAt = ${set};`);
  s.fragmentShader = s.fragmentShader
    .replace('#include <common>', `#include <common>\nvarying vec4 vAt; float gloss = 0., px;${NOISE}${more}\nfloat tall(vec4 at) { ${tall} }`)
    .replace('#include <color_fragment>', `px = length(fwidth(vViewPosition)) * 707.;${look}`)      // millimetres to a pixel
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = clamp(roughnessFactor + gloss, .05, 1.);')
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      {
        float h = tall(vAt), hx = tall(vAt + dFdx(vAt)) - h, hy = tall(vAt + dFdy(vAt)) - h;
        vec3 x = dFdx(vViewPosition), y = dFdy(vViewPosition), a = cross(y, normal), b = cross(normal, x); float d = dot(x, a);
        normal = normalize(abs(d) * normal + sign(d) * .001 * (hx * a + hy * b));
      }`);
});

// Direction round the twig (x, y), distance along it, one twig far from the next, and how near a fork or the fur is.
const bark = surface('bark', 'vec4(color.xy * 2. - 1., color.z * 250. + 700. * floor(color.w * 16. + .5), uv.x)', `
  vec2 c = normalize(vAt.xy); turn = length(fwidth(c)); vec4 b = grown(vAt);
  vec3 skin = mix(vec3(.215, .118, .052), vec3(.57, .355, .165), smoothstep(.12, .88, .6 * b.x + .4 * cloud(vec3(c * .7, vAt.z * .045))));
  skin = mix(skin, vec3(.40, .325, .235), .8 * smoothstep(.45, .8, cloud(vec3(c * 1.1, vAt.z * .06 + 21.))));       // where the outer skin has weathered
  skin *= .55 + .9 * b.y;
  skin = mix(skin, vec3(.60, .47, .32), .75 * b.w);
  skin = mix(skin, vec3(.055, .028, .014), max(.85 * b.z, .75 * vAt.w * (.7 + .6 * b.y)));
  diffuseColor.rgb = skin; gloss = .1 * b.z - .12 * b.w;`, `
  vec4 b = grown(at);
  return .26 * b.x + .24 * b.y + .06 * b.w - .46 * b.z * seen(12.) + .4 * cloud(vec3(normalize(at.xy) * .7, at.z * .045)) - .3 * at.w * b.y;`, `
  float turn;                                    // how far round the twig a pixel reaches
  float seen(float cells) { return 1. - smoothstep(.3, .9, cells * turn); }         // what is finer than that fades out
  // Long wrinkles, fine grain, cracks, and lenticels: short pale dashes across the twig.
  vec4 grown(vec4 at) {
    vec2 c = normalize(at.xy); float s = at.z;
    float strip = cloud(vec3(c * 3.4, s * .13)), fine = cloud(vec3(c * 10., s * .5 + 5.)), dust = cloud(vec3(c * 27., s * 2.6));
    float split = 1. - abs(2. * cloud(vec3(c * 2.6 + .35 * strip + .08 * fine, s * .068 + 4.)) - 1.);
    vec2 cell = vec2(atan(c.y, c.x) * .95493, s * .17); cell.y += .8 * grain(vec3(mod(floor(cell.x), 6.), 1., 2.));
    vec2 k = floor(cell); k.x = mod(k.x, 6.);
    vec2 o = fract(cell) - .5 - .4 * (vec2(grain(vec3(k, 0.)), grain(vec3(k, 3.))) - .5);
    float dash = step(.45, grain(vec3(k, 7.))) * smoothstep(1., .5, length(o * vec2(3.6, 15.) / (.5 + .7 * grain(vec3(k, 11.)))) + .5 * (dust - .5));
    fine = mix(.5, fine, .6 * seen(10.)) + .4 * (dust - .5) * seen(27.);
    return vec4(mix(.5, strip, seen(3.4)), fine, seen(3.4) * smoothstep(.84, 1., split), seen(5.) * dash);
  }`);

// Polar coordinates: share of the radius, angle.
const wood = surface('wood', 'vec4(uv, 0., 0.)', `
  vec3 b = sawn(vAt); float r = vAt.x;
  diffuseColor.rgb = mix(vec3(.46, .28, .12), vec3(.74, .55, .33), .55 * b.x + .45 * b.y) * (1. - .6 * b.z);
  diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.16, .08, .03), .8 * smoothstep(.16, .06, r) + smoothstep(.86, .97, r + .06 * (b.y - .5)));`,
'vec3 b = sawn(at); return .10 * b.x + .22 * b.y - .3 * b.z;', `
  vec3 sawn(vec4 at) {                           // rings, grain and drying cracks
    float r = at.x, a = at.y * 6.28318; vec2 q = r * vec2(cos(a), sin(a));
    return vec3(.5 + .5 * sin(r * 21. + 5. * cloud(vec3(q * 2.2, 3.))), cloud(vec3(q * 11., 7.)),
      smoothstep(.93, 1., 1. - abs(2. * cloud(vec3(cos(a) * 2.2, sin(a) * 2.2, 5.)) - 1.)) * smoothstep(.1, .5, r));
  }`);

// The point on the bead, its front along z. Dark brown glass round a black pupil.
const glass = surface('eye', 'vec4(color.rgb * 2. - 1., 0.)', `
  float r = length(vAt.xy) / .86, a = atan(vAt.y, vAt.x), f = cloud(vec3(cos(a) * 7., sin(a) * 7., r * 1.6));
  vec3 iris = mix(vec3(.022, .0075, .003), vec3(.095, .036, .011), f * smoothstep(.95, .5, r));
  diffuseColor.rgb = vAt.z < 0. ? vec3(.004) : mix(vec3(.0022), iris, smoothstep(.50, .58, r) * smoothstep(1.02, .86, r));`);

const leather = surface('nose', 'vec4(position * 1000., 0.)', `
  float hole = smoothstep(2.5, 1.1, length((vAt.xyz - vec3(sign(vAt.x) * 4.1, 357.2, 181.)) * vec3(1., 1.25, .55)));
  diffuseColor.rgb *= (.7 + .6 * cloud(vAt.xyz * .5)) * (1. - .8 * hole);
  gloss = .12 * (cloud(vAt.xyz * .8) - .5) + .6 * hole;`,
'return .05 * (cloud(at.xyz * 1.9) + .5 * cloud(at.xyz * 4.1)) * (1. - smoothstep(.18, .57, px));');

// Two plies twisted round each other. The texture coordinates count turns along the thread.
const yarn = surface('yarn', 'vec4(uv, 0., 0.)', `
  diffuseColor.rgb *= mix(1., .3, groove(vAt)) * (.8 + .4 * cloud(vec3(vAt.xy * vec2(14., 5.), 1.)));`,
'return -.22 * groove(at);', `
  float groove(vec4 at) { float ply = 6.28318 * (at.x + at.y); return pow(abs(sin(ply)), 3.) * (1. - smoothstep(.8, 2.4, fwidth(ply))); }`);

const LOOK = { Antlers: bark, Cuts: wood, Eyes: glass, Nose: leather, Fringe: yarn, Stitches: yarn };

export default {
  key: 'reindeer', name: '白驯鹿', url: 'assets/objects/reindeer.glb',
  tips: {
    hold: '握住脖子把整只提起来，四条细腿和围巾跟着轻轻晃',
    pinch: '两根手指捏住一根鹿角，整只仰着头悬在半空',
    touch: '顺着毛摸，短绒会倒向手指滑过的方向，过一会儿再立起来',
  },
  mass: .35, scale: .26, snap: .04,
  rest: { euler: [0, 38, 0] },
  view: { yaw: .12, pitch: .12, dist: 1.85, target: [0, .232, 0] },
  lifted: { yaw: .12, pitch: .08, dist: 1.85, target: [0, .25, 0] },
  thumb: { yaw: .15, pitch: .15, room: .97 },
  body: { com: [0, .2, 0], bounce: .1, steady: true, upright: 9 },
  collide: m => ['Proxy', 'Twig', 'Scarf'].includes(m.material.name),
  soft: { touch: 0, press: -.004, grip: -.003 },
  grips: [
    // Round the throat from behind: the thumb under one side of the jaw, the fingers under the other. The hand comes
    // and goes along the back, or the thumb would pass through an ear, and waits where the neck hides its fingers.
    wrapAt({
      at: [-.0031, .3095, .1105], axis: [-.3, .90, .293], palm: [-.6, 0, .8], radius: .027, seat: 0, approach: [-.1, -.1, 1], hover: .08, by: 'neck', hz: 3.2, damp: .4, lift: .08,
      start: pose({ thumb: [-88, -20, -45, -8, 4], index: [-20, 4, 40, -25], middle: [-20, 0, 40, -25], ring: [-20, -3, 40, -25], little: [-20, -7, 40, -25] }),
      goal: pose({ thumb: [-88, 20, 52, -10, -60], index: [-88, 3, 106, -78], middle: [-88, 0, 106, -78], ring: [-88, -2, 106, -78], little: [-88, -5, 106, -78] }),
    }),
    // The top of the far antler, from above, so that the fingertips, both antlers and the face stay in view.
    pinchAt({
      at: [.0785, .497, .0948], axis: [.70, -.45, .55], dir: [0, -1, 0], width: .005, skin: 0, by: 'antler', hz: 1.6, damp: .3,
      present: [-17, 38, 0], hinge: { axis: [0, 0, 1], free: 1, drag: 3 }, lift: .10, lifted: { yaw: .12, pitch: .06, dist: 2.05, target: [.05, .31, 0] },
    }),
  ],
  finish(m) {
    m.vertexColors = false;                      // they are data here
    if (m.name === 'Scarf' || m.name === 'Fringe') { m.sheen = .5; m.sheenColor = new T.Color(.5, .12, .1); m.sheenRoughness = .5; }
    if (m.name === 'Felt') { m.sheen = .4; m.sheenColor = new T.Color(.4, .34, .27); m.sheenRoughness = .6; }
    if (m.name === 'Bead') { m.clearcoat = 1; m.clearcoatRoughness = .05; m.userData.mirror = .04; }
    if (m.name === 'Nose') { m.clearcoat = .7; m.clearcoatRoughness = .2; m.userData.mirror = .16; }
    for (const x of [m.map, m.normalMap]) if (x) x.anisotropy = 8;
  },

  build({ root }) {
    const part = n => root.getObjectByName(n), skin = part('Skin'), cloth = ['Scarf', 'Tails'].map(part);
    part('Proxy').visible = false;

    // ---- joints
    const joints = JOINTS.map(j => new Joint(j));
    joints[END].stop = v3(-.67, 0, -.74); joints[END + 1].stop = v3(-.99, 0, -.11);
    // The last texture coordinates of a mesh say what it hangs on: which limb and how much it follows, or which end of the scarf and how far down.
    for (const m of root.children) {
      const { position, uv1, uv2 } = m.geometry.attributes, from = uv2 ?? uv1, end = m.name === 'Tails' || m.name === 'Fringe', limb = new Float32Array(2 * position.count);
      for (let i = 0; from && i < position.count; i++) {
        const s = 1 - from.getY(i);                 // glTF turns texture coordinates upside down
        limb[2 * i] = end ? END + 1 + Math.round(from.getX(i)) : JOINT_OF[Math.round(from.getX(i) * 16)];
        limb[2 * i + 1] = end ? .8 * smoothstep(s, 0, .4) + .35 * Math.max(0, s) : s;
      }
      m.geometry.setAttribute('limb', new T.BufferAttribute(limb, 2));
    }

    // ---- fur
    let seed = 5;
    const chance = () => (seed = (seed * 16807) % 2147483647) / 2147483647, way = v3();
    // For every corner of the skin: which way the hair is combed (3), its length, how shaded it is, the dark rim of the eyes or (below 0) the hollow of the ears, and the joint.
    const { color, uv1, limb } = skin.geometry.attributes, hair = new Float32Array(8 * color.count);
    for (let i = 0; i < color.count; i++) hair.set([2 * color.getX(i) - 1, 2 * color.getY(i) - 1, 2 * color.getZ(i) - 1, color.getW(i), uv1.getX(i), 1 - uv1.getY(i), limb.getX(i), limb.getY(i)], 8 * i);
    const coat = sow(skin, {
      count: 300000, length: LONGEST, width: .0021, lean: .66, unruly: .5, root: [.62, .585, .53], tip: [.745, .72, .678], shade: .9, chunks: 24,
      comb: d => way.set(d[0], d[1], d[2]),
      // Short hair has to grow denser to cover the skin, and there is none under the soles.
      mask: (d, y, n) => (y < .003 && n.y < -.6 ? 0 : Math.min(1, .38 / Math.max(.2, d[3]))),
    }, (own, d, x, y, z) => {
      const rim = Math.max(0, d[5]), inside = Math.max(0, -d[5]), k = (1.17 - .56 * Math.min(1.2, d[4])) * (.95 + .1 * chance());
      own[0] = d[3];
      own[1] = z > .065 ? .85 * smoothstep(Math.abs(.922 * (y - .281) + .388 * (z - .0955)), .016, .023) : .85;      // not beside the scarf
      own[2] = k * (1 - .7 * rim) * (1 + .12 * inside); own[3] = k * (1 - .76 * rim) * (1 - .18 * inside); own[4] = k * (1 - .8 * rim) * (1 - .22 * inside);       // light comes through the ears
    }, hair);
    const wool = sow(part('Pompoms'), { count: 30000, length: .0088, width: .0021, lean: .2, unruly: 3, root: [.3, .3, .3], tip: [1, 1, 1], shade: .4, chunks: 6, map: 256 }, (own, d, x, y, z, n) => {
      const [f, l, dye] = POMS.reduce((a, b) => (Math.hypot(b[0] - x, b[1] - z) < Math.hypot(a[0] - x, a[1] - z) ? b : a)), k = .75 + .4 * chance();
      // Trimmed by hand: never quite round, with a few fibres the scissors missed.
      const lump = Math.sin(3.1 * n.x + 90 * f) + Math.sin(3.7 * n.y + 2 * n.x + 130 * l) + Math.sin(4.3 * n.z - 1.7 * n.y + 70 * (f + l));
      own[0] = (.84 + .075 * lump) * (.9 + .2 * chance()) * (chance() > .985 ? 1.22 : 1); own[1] = 0;
      for (let i = 0; i < 3; i++) own[2 + i] = k * dye[i];
    });
    // The nap of the brushed cloth. It is too short to be stroked, so its touch map stays empty.
    const fuzz = cloth.map((m, i) => sow(m, { count: [17000, 10000][i], length: .0015, width: .00022, lean: .7, unruly: 6, root: [.36, .010, .012], tip: [.50, .030, .030], shade: .9, chunks: 1, map: 4 }, own => {
      own[0] = .5 + .6 * chance(); own[1] = .85; own[2] = own[3] = own[4] = .8 + .4 * chance();
    }));
    for (const p of fuzz) p.scene.clear();
    const piles = [coat, wool, ...fuzz], pileOf = new Map(piles.map(p => [p.mesh, p]));
    // In stills only some of the fur throws shadows, or every gap between the fibres turns grey.
    for (const [p, share] of [[coat, .35], ...fuzz.map(p => [p, 0])]) for (const m of p.group.children) {
      const g = m.geometry, all = g.instanceCount;
      m.onBeforeShadow = () => { g.instanceCount = Math.ceil(all * share); };
      m.onAfterShadow = () => { g.instanceCount = all; };
    }

    // ---- one deformation for everything
    const { capA, capB, handBall } = coat.press, u = { jointAt: { value: joints.map(j => j.at) }, jointTurn: { value: joints.map(() => v3()) }, squash: { value: 0 } };
    const hooks = new Map(), own = { capA, capB, handBall, ...u };
    for (const m of root.children) {
      if (m.name === 'Proxy') continue;
      const code = soft(LAYER[m.name], cloth.includes(m) || m.name === 'Fringe'), kind = LAYER[m.name] ?? 'stiff';
      m.geometry.userData.coarse = { start: m.geometry.index.count, count: 0 };      // threads and folds need the real mesh for their shadows
      const bend = hook('reindeer-bend-' + kind, s => {
        Object.assign(s.uniforms, own);
        s.vertexShader = (m === skin ? 'attribute vec2 uv1; varying float vEar;\n' : '') + code + '\n' + s.vertexShader
          .replace('#include <beginnormal_vertex>', 'vec3 softN = normal, softP = settle(position, softN); vec3 objectNormal = softN;')
          .replace('#include <begin_vertex>', `vec3 transformed = softP;${m === skin ? ' vEar = clamp(uv1.y - 1., 0., 1.);' : ''}`)
          // Between the fibres one sees cloth that is as light as the fur over it, only deeper in.
          .replace('#include <shadowmap_vertex>', `worldPosition.xyz += mat3(modelMatrix) * (aside${m === skin ? ' + .004 * softN' : ''});\n#include <shadowmap_vertex>`);
        if (m === skin) s.fragmentShader = 'varying float vEar;\n' + s.fragmentShader
          .replace('#include <color_fragment>', 'diffuseColor.rgb *= .82 * mix(vec3(1.), vec3(1.25, .82, .76), vEar); totalEmissiveRadiance += .035 * diffuseColor.rgb;');
      });
      hooks.set(m, LOOK[m.name] ? [bend, LOOK[m.name]] : bend);
      const d = m.customDepthMaterial = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
      d.customProgramCacheKey = () => 'reindeer-depth-' + kind;
      d.onBeforeCompile = s => {
        Object.assign(s.uniforms, own);
        s.vertexShader = code + '\n' + s.vertexShader.replace('#include <begin_vertex>', 'vec3 softN = normal; vec3 transformed = settle(position, softN);');
      };
      // The pile stands on the same cloth: swap its own softness for this one.
      const p = pileOf.get(m);
      if (!p) continue;
      for (const mat of [p.material, p.depth]) {
        const was = mat.onBeforeCompile, key = mat.customProgramCacheKey();
        mat.onBeforeCompile = (s, gl) => {
          was.call(mat, s, gl);
          Object.assign(s.uniforms, u);
          s.vertexShader = 'attribute vec2 iCut; attribute vec3 iTint;\n' + s.vertexShader.replace(DENT, () => code)
            .replace('float len = pileLength *', 'float len = pileLength * iCut.x *')
            .replace('side * pileWidth *', 'side * pileWidth * (.24 + .76 * min(1., iCut.x * 1.6)) *')
            .replace('hasTint > .5 ? texture2D(tintMap, iUv).rgb : vec3(1.)', 'iTint');
          // Light sinks into short white plush and spreads. Ask for the shadow at the top of the coat over
          // each root, not at every point of every fibre, or the edge of the light turns into grains of sugar.
          if (p !== wool) s.vertexShader = s.vertexShader
            .replace('vec3 clothN;', 'vec3 clothN, clothP; float ruffled, combed;')
            // Fingers leave a trail, a little lighter along the nap and darker against it. Each fibre has the tone of the
            // spot it grows on, all the way to its tip, and so there are fine streaks the way the fingers went.
            .replace('clothN = N;', `clothN = N; clothP = base; ruffled = touch.a * (.5 - .5 * touch.g);
              combed = touch.a * (.045 * dot(sin(1300. * iPos + 4. * sin(370. * iPos.yzx + 2. * sin(610. * iPos.zxy))), vec3(1.)) - .04) + .15 * ruffled;`)
            // Hair that lies down shows its upper side, not its tip: legs combed downwards look up at the light. Stroked upwards they would turn grey.
            .replace('across * .55 + strandDir * .25', '(across * .45 - (strandDir - clothN * dot(strandDir, clothN)) * .15) * (1. - ruffled)')
            .replace('#include <shadowmap_vertex>', `#ifdef USE_SHADOWMAP
              worldPosition.xyz = mix(worldPosition.xyz, (modelMatrix * vec4(clothP + clothN * (.0012 + .45 * pileLength * iCut.x) + aside, 1.)).xyz, iCut.y);
            #endif
            #include <shadowmap_vertex>`)
            // Soft shadows in a live frame: neighbours that sample alike make a gradient, not salt.
            .replace('studioLight(nV, iRnd.y)', 'studioLight(nV, still > .5 ? iRnd.y : .4 + .12 * iRnd.y)')
            // White fibres light each other. The brighter they are, the more it takes to see the trail.
            .replace('mix(LIVE_GAIN, 1., still);', 'mix(LIVE_GAIN, 1., still) + .035;\nvLight *= 1. - combed * (.5 + .9 * vLight.g) * vec3(.95, 1., 1.07);');
        };
        mat.customProgramCacheKey = () => `${key}|reindeer-${kind}`;
      }
      Object.assign(p.pass.uniforms, u);
      p.pass.vertexShader = p.pass.vertexShader.replace(DENT, () => code);
    }
    // Strokes are written down relative to the way the coat is combed, not to the texture coordinates.
    const brush = coat.pass.uniforms.brush = { value: 0 };
    coat.pass.vertexShader = 'attribute vec4 color; varying vec3 C;\n' + coat.pass.vertexShader.replace('U = uv;', 'U = uv; C = color.rgb * 2. - 1.;');
    coat.pass.fragmentShader = 'varying vec3 C; uniform float brush;\n' + coat.pass.fragmentShader.replace('c = normalize(c - n * dot(c, n));', 'c = normalize(C - n * dot(C, n));')
      // It is too short to part round a finger that rests or grips. That only flattens it.
      .replace('mix(-side / max(l, 1e-4) * smoothstep(0., r, l), slide[i] / max(speed, 1e-5), smoothstep(.01, .09, speed))', 'slide[i] / max(speed, 1e-5) * brush * smoothstep(.01, .09, speed)');

    // ---- motion
    const quat = new T.Quaternion(), back = new T.Quaternion(), pull = v3(), hung = v3(), kick = v3(), spin = v3(), twist = v3(), speed = v3(), lag = v3(), p = v3(), n = v3(), fell = { v: 0, x: 0, dx: 0 };
    let felt = [], moving = false;
    // The edges of the soles, and the joints that carry them.
    const soles = [[.032, .076], [-.032, .076], [.032, -.073], [-.032, -.073]].flatMap(([x, z], i) => [[1, 1], [1, -1], [-1, 1], [-1, -1]].map(([a, b]) => ({ at: v3(x + .009 * a, 0, z + .009 * b), on: [LEG + i, BODY, NECK].map(k => joints[k]) })));
    /** Whether the soles stay above the table when everything turns by this share of its angle. */
    const free = (body, share) => soles.every(({ at, on }) => {
      p.copy(at);
      for (const j of on) turned(p.sub(j.at), j.turn, share).add(j.at);
      return p.sub(body.com).applyQuaternion(quat).add(body.x).y > 0;
    });

    function update(dt, play) {
      const { body } = play.item, by = play.state === 'hold' ? play.grip.g.by : undefined, still = body.asleep && !by;
      let busy = false;
      if (dt <= 0) return moving;
      brush.value = play.mode === 'touch' ? clamp(1 - 3 * play.air, 0, 1) : 0;      // on its way down the hand may pass through the neck
      quat.copy(still ? body.rest : body.q); back.copy(quat).conjugate();
      pull.copy(DOWN).applyQuaternion(back).multiplyScalar(G);

      // A finger that presses pushes the deer a little; let go and it springs back.
      for (const j of joints) j.push.set(0, 0, 0);
      const press = play.mode === 'touch' && play.state === 'free' ? play.push * play.stroking : 0;
      if (play.contacts.length) felt = play.contacts;
      if (press > .01 && felt.length) {
        p.set(0, 0, 0); n.set(0, 0, 0);
        for (const c of felt) { p.add(c.point); n.sub(c.normal); }
        p.divideScalar(felt.length); n.normalize();
        const ear = EAR + (p.x < 0 ? 1 : 0);
        if (p.y > .37 && p.distanceTo(joints[ear].at) < .055) joints[ear].nudge(p, n, .007 * press);
        if (p.z < -.1 && p.y > .22) joints[TAIL].nudge(p, n, .008 * press);
        if (p.y > .33) joints[HEAD].nudge(p, n, .004 * press);
        joints[BASE].nudge(p, n, .003 * press);
      }

      twist.copy(spin);
      if (still) spin.set(0, 0, 0); else spin.copy(body.w).applyQuaternion(back);
      twist.subVectors(spin, twist);
      joints.forEach((j, i) => {
        // Velocity of the joint with the rigid body, then what the joints carrying it add.
        if (still) speed.set(0, 0, 0);
        else speed.copy(j.at).sub(body.com).applyQuaternion(body.q).cross(body.w).negate().add(body.v);
        kick.subVectors(speed, j.was).applyQuaternion(back);
        j.was.copy(speed);
        hung.copy(pull);
        for (const k of j.on ?? []) {
          kick.addScaledVector(t.subVectors(j.at, joints[k].at).cross(joints[k].jolt), -1);
          turned(hung, joints[k].turn, -1);
        }
        busy = j.step(dt, kick, twist, hung, j.when ? !!j.when(by) : true, !by) || busy;
        u.jointTurn.value[i].copy(j.turn);
      });
      // Near the table it sags and swings only as far as its feet have room for.
      if (by && !free(body, 1)) {
        let share = 0;
        for (let step = .5; step > .002; step /= 2) if (free(body, share + step)) share += step;
        for (const i of [BODY, NECK, LEG, LEG + 1, LEG + 2, LEG + 3]) u.jointTurn.value[i].multiplyScalar(share);
      }

      // Landing squashes the stuffing.
      const vy = still ? 0 : body.v.y, hit = by ? 0 : vy - fell.v + (still ? 0 : G * dt);
      fell.v = vy;
      if (hit > .2) fell.dx += Math.min(1.6, hit) * 1.1;
      if (Math.abs(fell.x) > 1e-4 || Math.abs(fell.dx) > 2e-3) {
        const m = Math.ceil(dt * 240), h = dt / m;
        for (let i = 0; i < m; i++) { fell.dx = (fell.dx - fell.x * 900 * h) * Math.exp(-14 * h); fell.x += fell.dx * h; }
        busy = true;
      } else fell.x = fell.dx = 0;
      u.squash.value = clamp(fell.x, -.02, .04);

      // The fur trails behind.
      if (still) speed.set(0, 0, 0); else speed.copy(body.v).multiplyScalar(-.3).clampLength(0, .4);
      speed.addScaledVector(DOWN, .08).applyQuaternion(back);
      if (lag.distanceTo(speed) > .004) { lag.lerp(speed, 1 - Math.exp(-dt * 16)); busy = true; }
      for (const q of piles) q.uniforms.sway.value.copy(lag);
      return (moving = busy);
    }
    return { piles, hooks, update };
  },
};
