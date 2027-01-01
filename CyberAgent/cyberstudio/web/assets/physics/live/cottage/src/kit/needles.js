// Foliage with real needles, for anything that branches: small trees, garlands, sprigs in a vase.
//
// tools/export/kit_needles.py puts the skeleton into the GLB as tables: branches, the shoots on
// them, and the groups they are drawn in. This file grows the needles in the vertex shader, lets
// branches and shoots sway with the object and give way to the hand, and brings everything to
// rest within a second of the hand and the object, so that the picture can refine.
//
//   build(ctx) {
//     const pine = new Pine(ctx, { snow: .8 });
//     return { ...pine.extras, hooks: pine.hooks({ Bow: [pine.nestle, satin] }), update: (dt, play) => pine.update(dt, play) };
//   }
//
// What it can look like; every option has a default:
//   dark, light    a needle's colour lies between these two; linear RGB, like all colours here
//   tip, under     young tips, and the pale side of a needle seen from below
//   stem, wood     [at the base, at the tip] of a shoot and of a branch
//   comb           how needles stand round their stem: [first angle, range, lean at the base, lean at
//                  the tip], radians. FIR is combed to both sides and up, ROUND grows all round
//   shine          wax on the needles; less of it keeps dark foliage a deep green
//   rise           shoots curve up (+) or hang (-)
//   snow           0 to 1: a pillow on the upper side of every shoot that sees the sky, needles white
//                  up to their green tips. `pine.snow` can also be changed later
// The size and number of the needles belong to the skeleton and come with the GLB.
//
// Meshes whose vertices name a branch (limb=... in the exporter) ride on it: bows, berries, the
// bent top of a trunk. `hooks({ meshName: hook or [hooks] })` gives them that and their own hooks.
// `pine.nestle` lets a shiny thing among the branches mirror dark needles on its inner side,
// `satin` is for the ribbons of the exporter's bows, `bark(...)` for trunks and stumps in the model.
//
//   solid         names of the meshes the hand can touch, by default all. Two are never drawn: Crown, the
//                 outline of the foliage, which only counts for stroking, and Blocks, plain shapes
//                 that stand in for bows and berries, so that the hand need not search every fold
//   focus         true keeps the lens sharp on the foliage, not on the stem behind it
//
// Besides the usual fields a grip may have
//   wedge: r        a fist closed round a stem holds the branches this many metres away from it
//   pins: { top: .5, tip: 1 }   branches that go where the fingers go, by the names the exporter gave
//                   them, and how much of the way; one that carries another comes first
import * as T from '../../vendor/three/three.module.js';
import { bvhOf } from '../bvh.js';
import { VERTEX_LIGHT, adopt, hook } from '../studio.js';
import { NOISE } from './noise.js';

const { clamp, smoothstep } = T.MathUtils;
const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);

export const FIR = [-.45, 4.04, 1.16, .66], ROUND = [0, 6.2832, 1.0, .5];
const LOOK = {
  dark: [.0068, .0290, .0125], light: [.0200, .0700, .0215], tip: [.044, .106, .027], under: [.046, .088, .060],
  stem: [[.034, .021, .011], [.040, .044, .015]], wood: [[.060, .036, .022], [.082, .066, .028]],
  comb: FIR, shine: 1, rise: .07, snow: 0, focus: false, solid: null,
};

const BALLS = 4;                                 // hanging ornaments that push branches aside, at most
const CAPS = 21 + BALLS;                         // 16 finger links, 2 for the palm, forearm, cuff, the closed fist, and those
const LONGEST = .2;                              // the exporter stores lengths of shoots as shares of this
const NEAR_PX = 3.2, FAR_PX = 1.05;              // pixels across a needle where its shape changes
const SETTLE = .9;                               // seconds from standstill until nothing moves any more

// ---------------------------------------------------------------- shader pieces

// Where a branch is now. `bend` holds per branch: rows 0-2 the curve c0 + c1 t + c2 t^2,
// row 3 its resting axis, rows 4-6 the resting curve.
const LIMB = `
  uniform highp sampler2D bend;
  vec3 spin(vec4 q, vec3 v) { return v + 2. * cross(q.xyz, cross(q.xyz, v) + q.w * v); }
  vec4 between(vec3 a, vec3 b) { return normalize(vec4(cross(a, b), 1. + dot(a, b))); }
  vec4 limbRow(float k, int row) { return texelFetch(bend, ivec2(int(k + .5), row), 0); }
  vec3 limbAt(float k, float t, out vec4 turn, out float shake) {
    vec4 a = limbRow(k, 0); vec3 b = limbRow(k, 1).xyz, c = limbRow(k, 2).xyz;
    turn = between(limbRow(k, 3).xyz, normalize(b + 2. * t * c));
    shake = a.w;
    return a.xyz + t * (b + t * c);
  }`;

// A point that belongs to branch limb.x at limb.y, moved and turned as the branch is there.
const RIDE = `
  attribute vec2 limb;
  ${LIMB}
  vec3 ride(vec3 p, inout vec3 n) {
    if (limb.x < -.5) return p;
    float t = limb.y;
    vec3 a = limbRow(limb.x, 4).xyz, b = limbRow(limb.x, 5).xyz, c = limbRow(limb.x, 6).xyz, B = limbRow(limb.x, 1).xyz, C = limbRow(limb.x, 2).xyz;
    vec4 q = between(normalize(b + 2. * t * c), normalize(B + 2. * t * C));
    n = spin(q, n);
    return limbRow(limb.x, 0).xyz + t * (B + t * C) + spin(q, p - a - t * (b + t * c));
  }`;

// One vertex of a shoot. position = (side -1..1, along 0..1, which needle); needle 0 is the stem and
// -1 the snow, where the side runs over the top from rim to rim.
const GROW = `
  attribute vec4 iShoot, iWay, iSky, iPush;
  uniform float clock, pixel, detail, many, full, rise, snow;
  uniform vec4 leaf, comb;
  uniform vec4 capA[ ${CAPS} ]; uniform vec3 capB[ ${CAPS} ];
  ${LIMB}
  vec3 leafAt, leafWay, leafFace, leafOut; float leafU, leafV, leafSeed, leafPale, leafSnow;
  float dice(float n) { return fract(sin(n) * 43758.5453); }
  vec3 clearOfHand(vec3 p) {
    for (int i = 0; i < ${CAPS}; i++) {
      float r = capA[ i ].w; if (r <= 0.) continue;
      vec3 d = capB[ i ] - capA[ i ].xyz, e = p - capA[ i ].xyz;
      e -= d * clamp(dot(e, d) / max(dot(d, d), 1e-8), 0., 1.);
      float l = length(e);
      if (l < r) p += e * ((r - l) / max(l, 1e-5));
    }
    return p;
  }
  void grow(vec3 code, vec3 eye, bool far) {
    float size = iShoot.z * ${(LONGEST / 65535).toExponential(6)}, seed = iShoot.w / 65535., shake; vec4 turn;
    vec3 root = limbAt(iShoot.x, iShoot.y / 65535., turn, shake), up = vec3(0., 1., 0.);
    vec3 one = spin(turn, normalize(iWay.xyz)) * size;
    vec3 tremble = vec3(sin(clock * (33. + 19. * seed) + seed * 40.), sin(clock * (27. + 23. * seed) + seed * 91.), sin(clock * (36. + 14. * seed) + seed * 67.));
    vec3 two = one + iPush.xyz + (tremble * shake + up * rise) * size;
    two *= size / max(length(two), 1e-5);
    float own = many * clamp(size / full, .3, 1.), load = snow * sqrt(iSky.z) * 1.15;
    // Needles thin out and widen together as they shrink on screen, so the mass stays the same.
    float away = far ? 0. : distance(eye, root), px = far ? 1. : leaf.y / max(pixel * away, 1e-6);
    float some = far ? min(detail, own) : clamp(px * detail, .22, 1.) * own;
    float show = clamp(some - code.z + 1., 0., 1.), wide = far ? own / some * .62 : pow(own / some, .8);
    vec3 E = far ? eye : normalize(eye - root);
    float v = code.y, i = code.z; vec3 p;
    leafV = v; leafSeed = dice(i * 12.98 + seed * 78.23); leafSnow = 0.; leafPale = 0.;
    if (i < .5) {
      float lying = 0.;
      if (i < -.5) {
        // Snow covers a stretch of the shoot, where lying runs from -1 to 1, in finer steps towards the ends.
        lying = sin((v - .5) * 3.1416);
        v = mix(.18 * dice(seed * 17.3), .82 + .20 * dice(seed * 29.1), .5 + .5 * lying);
      }
      leafU = v;
      p = root + one * v + (two - one) * v * v;
      leafWay = normalize(one + 2. * v * (two - one));
      if (i < -.5) {
        // It lies in a lumpy roll with round ends and slides off what stands upright.
        vec3 X = normalize(cross(leafWay, up) + vec3(1e-4, 0., 0.)), Y = cross(X, leafWay);
        float a = code.x * 1.8, blunt = sqrt(max(0., 1. - pow(abs(lying), 2.6)));
        float lump = .80 + .16 * sin(v * (9. + 6. * seed) + seed * 40.) + .09 * sin(v * 27. + seed * 90. + a * 1.5);
        float fat = leaf.x * blunt * lump * smoothstep(.12, .62, load + .22 * (seed - .5)) * smoothstep(.2, .7, length(leafWay.xz));
        float w = fat * (.58 + .10 * sin(v * 33. + seed * 60.) * code.x), h = fat * .50;
        p += X * (w * sin(a) + .12 * fat * sin(v * 11. + seed * 20.)) + Y * (h * cos(a) + leaf.z * .5);
        leafFace = normalize((X * sin(a) * .86 + Y * cos(a)) * (.25 + blunt) + leafWay * lying * abs(lying) * 1.1);
        leafSnow = 1.;
      } else {
        vec3 S = normalize(cross(leafWay, E));
        leafFace = cross(S, leafWay); if (dot(leafFace, E) < 0.) leafFace = -leafFace;
        p += S * code.x * mix(leaf.z, leaf.w, v) * (iSky.w > .5 ? .2 : 1.) * min(wide, 2.);
      }
    } else {
      float a = leafSeed, b = dice(i * 39.35 + seed * 11.14), c = dice(i * 73.16 + seed * 52.24);
      bool last = i < 4.5;
      float u = last ? .96 + .04 * a : .03 + .94 * fract(i * .61803399 + seed);
      leafU = u;
      p = root + one * u + (two - one) * u * u;
      vec3 G = normalize(one + 2. * u * (two - one)), X = normalize(cross(G, up) + vec3(1e-4, 0., 0.)), Y = cross(X, G);
      float phi = last ? i * 1.7 + seed * 6.28 : comb.x + comb.y * fract(i * .38196601 + seed * 7.);
      float beta = last ? .16 + .34 * b : mix(comb.z, comb.w, u) + (b - .5) * .4;
      // Snow presses the upper needles flat.
      float high = sin(phi); high = mix(high, min(high, .12), min(1., 1.3 * load));
      vec3 N = normalize(G * cos(beta) + (X * cos(phi) + Y * high) * sin(beta));
      float len = leaf.x * (.74 + .4 * c) * (last ? .82 : .74 + .9 * u * (1. - u) + .06 * u) * clamp(size / leaf.x * .46, .62, 1.) * sqrt(show);
      vec3 F = normalize(Y + .25 * G - N * dot(N, Y + .25 * G)), S = cross(N, F), Q = normalize(cross(N, E));
      if (dot(Q, S) < 0.) Q = -Q;
      S = normalize(mix(S, Q, far ? .85 : .58)); F = cross(S, N);
      leafPale = step(dot(F, E), 0.);
      leafSnow = (1. - leafPale) * smoothstep(.15, .7, load + .3 * (a - .5)) * smoothstep(-.1, .4, F.y) * (1. - smoothstep(.35, .85, v + .5 * (b - .5)));
      p += N * len * v + (Y * .13 + G * .10) * len * v * v;
      leafWay = N; leafFace = leafPale > .5 ? -F : F;
      leafFace = normalize(leafFace + S * code.x * .55);
      p += S * code.x * leaf.y * .5 * (.8 + .4 * a) * (1. + .6 * leafSnow) * wide * show * (v < .1 ? (far || px < ${FAR_PX.toFixed(2)} ? 1. : .5) : px < ${NEAR_PX.toFixed(2)} ? 1.12 : .86);
      if (show <= 0.) p = root;
    }
    leafAt = iPush.w > .5 ? clearOfHand(p) : p;
    leafOut = leafAt - root;
  }`;

// Light on a needle: waxy, slightly see-through, dark where little sky reaches it.
const NEEDLE_LIGHT = `
  uniform vec3 hue[ 6 ];
  uniform float shine;
  vec3 needleShade(vec3 n, vec3 v) {
    float open = mix(iSky.x, iSky.y, leafU), tone = iWay.w, r = leafSeed;
    bool stem = position.z < .5, white = position.z < -.5;
    open = pow(clamp(open * 1.35, 0., 1.), .40) * (white ? 1. : stem ? .8 : mix(.62, 1., smoothstep(0., .5, leafV)));
    vec3 green = mix(hue[ 0 ], hue[ 1 ], clamp(.5 + .45 * tone + .5 * (r - .5), 0., 1.));
    green = mix(green, hue[ 2 ], .45 * smoothstep(.72, 1., leafU) * smoothstep(-.2, .7, tone + r - .5));
    vec3 skin = stem ? mix(hue[ 4 ], hue[ 5 ], leafU) : mix(green, hue[ 3 ], .7 * leafPale);
    skin = mix(skin, vec3(.70, .73, .77), leafSnow);
    vec3 sum = (1. - still) * max(ambientLight(inverseTransformDirection(n, viewMatrix)), 0.) * open, gloss = vec3(0.), h, c;
    float phi = 6.2831853 * fract(iShoot.w / 65535. * 7. + .61803 * noiseSeed), d, seen = mix(mix(.35, 1., open), 1., .7 * still);
    // Light goes on a little way into snow, and through a needle to its other side.
    float soft = .22 * leafSnow, through = .28 * (1. - leafSnow);
    #pragma unroll_loop_start
    for (int i = 0; i < NUM_DIR_LIGHTS; i ++) {
      c = directionalLights[ i ].color * seen;
      if (c.g > 0.) {
        #if defined( USE_SHADOWMAP ) && ( UNROLLED_LOOP_INDEX < NUM_DIR_LIGHT_SHADOWS )
        c *= vertexShadow(directionalShadowMap[ i ], 1. / directionalLightShadows[ i ].shadowMapSize.x, directionalLightShadows[ i ].shadowBias, directionalLightShadows[ i ].shadowRadius, vDirectionalShadowCoord[ i ], phi);
        #endif
        d = dot(n, directionalLights[ i ].direction);
        sum += c * .3183099 * (max(0., (d + soft) / (1. + soft)) + through * max(0., -d));
        h = normalize(directionalLights[ i ].direction + v);
        gloss += c * .075 * shine * pow(max(0., dot(n, h)), 20.) * (1. + 5. * pow(1. - max(0., dot(v, h)), 5.));
      }
    }
    #pragma unroll_loop_end
    return skin * sum * mix(1.42 - .42 * leafSnow, 1., still) + gloss * (stem ? .3 : 1.) * (1. - .6 * leafPale) * (1. - leafSnow);
  }`;

// ---------------------------------------------------------------- branches

/** Shortest rotation between two directions, into quaternion `q`. */
function turnBetween(ax, ay, az, bx, by, bz, q) {
  const l = Math.sqrt((ax * ax + ay * ay + az * az) * (bx * bx + by * by + bz * bz)) || 1e-12;
  q.set(ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx, l + ax * bx + ay * by + az * bz);
  return q.normalize();
}

/** Distance from a point to a segment; `n` receives the unit way from the segment to the point. */
function gapTo(p, a, b, n) {
  const dx = b.x - a.x, dy = b.y - a.y, dz = b.z - a.z, ex = p.x - a.x, ey = p.y - a.y, ez = p.z - a.z;
  const t = Math.min(1, Math.max(0, (ex * dx + ey * dy + ez * dz) / (dx * dx + dy * dy + dz * dz || 1e-12)));
  n.x = ex - dx * t; n.y = ey - dy * t; n.z = ez - dz * t;
  const l = Math.sqrt(n.x * n.x + n.y * n.y + n.z * n.z) || 1e-9;
  n.x /= l; n.y /= l; n.z /= l;
  return l;
}

const va = v3(), vb = v3(), vc = v3(), vo = v3(), qa = new T.Quaternion();

/** Branches as damped springs. D is how far a tip is from where its parent carries it. */
class Limbs {
  constructor({ p, q, r, s }) {
    const n = this.n = p.count, A = () => new Float32Array(3 * n), one = f => Float32Array.from({ length: n }, (_, k) => f(k));
    this.c = [A(), A(), A()]; this.rest = [A(), A(), A()];
    this.axis = A(); this.D = A(); this.V = A();
    this.B = A();                                // the deflections the curves were last built from
    this.off = A();                              // from the point on its parent to where a branch starts
    this.len = new Float32Array(n); this.shake = new Float32Array(n);
    this.taut = new Uint8Array(n);               // threads whose far end is held somewhere
    this.parent = Int16Array.from({ length: n }, (_, k) => r.getW(k));
    this.place = one(k => s.getX(k)); this.rate = one(k => 2 * Math.PI * s.getY(k)); this.hinge = one(k => s.getZ(k)); this.bulk = one(k => s.getW(k));
    this.thick = [one(k => p.getW(k)), one(k => q.getW(k))];
    this.hung = [...this.bulk.keys()].filter(k => this.bulk[k] > 0).sort((a, b) => this.bulk[b] - this.bulk[a]).slice(0, BALLS);
    this.data = new Float32Array(n * 7 * 4);
    this.path = new Float64Array(n);             // how far each branch has moved in all
    const [r0, r1, r2] = this.rest;
    for (let k = 0; k < n; k++) {
      let l = 0;
      for (let i = 0; i < 3; i++) {
        const a = p.getComponent(k, i), b = q.getComponent(k, i), bow = 4 * r.getComponent(k, i);
        r0[3 * k + i] = a; r1[3 * k + i] = b - a + bow; r2[3 * k + i] = -bow;
        this.axis[3 * k + i] = b - a; l += (b - a) ** 2;
      }
      l = this.len[k] = Math.sqrt(l);
      const m = 3 * this.parent[k], t = this.place[k];
      for (let i = 0; i < 3; i++) {
        this.axis[3 * k + i] /= l;
        if (m >= 0) this.off[3 * k + i] = r0[3 * k + i] - r0[m + i] - t * (r1[m + i] + t * r2[m + i]);
      }
    }
    // How close the branches come to each of them at rest. It pushes none any farther away than that,
    // and never the ones it hangs from or what is tied to it.
    this.apart = this.hung.map(h => {
      const kin = new Set([h]), mid = this.still(h, 1, v3());
      for (let k = h + 1; k < n; k++) if (kin.has(this.parent[k])) kin.add(k);
      for (let k = h; k >= 0; k = this.parent[k]) kin.add(k);
      return Float32Array.from({ length: n }, (_, k) => kin.has(k) ? 0 : Math.max(0, Math.min(...SAMPLES.map(t => this.still(k, t, vc).distanceTo(mid))) - this.bulk[h]));
    });
    for (let i = 0; i < 3; i++) this.c[i].set(this.rest[i]);
    for (let row = 0; row < 7; row++) for (let k = 0; k < n; k++) for (let i = 0; i < 3; i++) {
      this.data[4 * (row * n + k) + i] = row === 3 ? this.axis[3 * k + i] : this.rest[row % 4][3 * k + i];
    }
    this.map = new T.DataTexture(this.data, n, 7, T.RGBAFormat, T.FloatType);
    this.map.needsUpdate = true;
  }

  /** Share of a tip's deflection that the point at `t` on branch k makes. */
  give(k, t) { const h = this.hinge[k]; return h * t + (1 - h) * t * t; }

  /** Point at `t` on branch k; `w` (optional) receives the rotation from its resting axis. */
  point(k, t, out, w) {
    const [a, b, c] = this.c, j = 3 * k;
    out.x = a[j] + t * (b[j] + t * c[j]); out.y = a[j + 1] + t * (b[j + 1] + t * c[j + 1]); out.z = a[j + 2] + t * (b[j + 2] + t * c[j + 2]);
    if (w) turnBetween(this.axis[j], this.axis[j + 1], this.axis[j + 2], b[j] + 2 * t * c[j], b[j + 1] + 2 * t * c[j + 1], b[j + 2] + 2 * t * c[j + 2], w);
    return out;
  }
  /** The same point when nothing pulls. */
  still(k, t, out) { const [a, b, c] = this.rest; return out.set(...[0, 1, 2].map(i => a[3 * k + i] + t * (b[3 * k + i] + t * c[3 * k + i]))); }

  /** Rebuild every curve from the deflections; returns the largest movement of a tip. */
  shape() {
    let most = 0;
    for (let k = 0; k < this.n; k++) most = Math.max(most, this.curve(k));
    this.map.needsUpdate = true;
    return most;
  }

  /** The curve of branch k, carried by its parent's. */
  curve(k) {
    const { c: [c0, c1, c2], rest: [r0, r1, r2], D, axis, off, len, parent, place, data, n, shake } = this, j = 3 * k, m = parent[k], hinge = this.hinge[k], thread = hinge === 1, a = va, b = vb;
    let x = r0[j], y = r0[j + 1], z = r0[j + 2];
    a.set(r1[j], r1[j + 1], r1[j + 2]); b.set(r2[j], r2[j + 1], r2[j + 2]);
    if (m >= 0) {
      const t = place[k], i = 3 * m;
      turnBetween(r1[i] + 2 * t * r2[i], r1[i + 1] + 2 * t * r2[i + 1], r1[i + 2] + 2 * t * r2[i + 2], c1[i] + 2 * t * c2[i], c1[i + 1] + 2 * t * c2[i + 1], c1[i + 2] + 2 * t * c2[i + 2], qa);
      const o = vo.set(off[j], off[j + 1], off[j + 2]).applyQuaternion(qa);
      x = c0[i] + t * (c1[i] + t * c2[i]) + o.x; y = c0[i + 1] + t * (c1[i + 1] + t * c2[i + 1]) + o.y; z = c0[i + 2] + t * (c1[i + 2] + t * c2[i + 2]) + o.z;
      // A thread hangs the same way whatever its branch does.
      if (!thread) { a.applyQuaternion(qa); b.applyQuaternion(qa); }
    }
    const dx = D[j], dy = D[j + 1], dz = D[j + 2];
    let n1x = a.x + hinge * dx, n1y = a.y + hinge * dy, n1z = a.z + hinge * dz, n2x = b.x + (1 - hinge) * dx, n2y = b.y + (1 - hinge) * dy, n2z = b.z + (1 - hinge) * dz;
    if (thread) { const f = this.taut[k] ? 1 : len[k] / Math.hypot(n1x, n1y, n1z); n1x *= f; n1y *= f; n1z *= f; }
    else {
      // Part hinge at the root, part even curvature; pull back along the axis to keep the length.
      const short = (dx * dx + dy * dy + dz * dz) / (2 * len[k]), s1 = .34 * short, s2 = .8 * short;
      n1x -= s1 * axis[j]; n1y -= s1 * axis[j + 1]; n1z -= s1 * axis[j + 2]; n2x -= s2 * axis[j]; n2y -= s2 * axis[j + 1]; n2z -= s2 * axis[j + 2];
    }
    const base = Math.max(Math.abs(x - c0[j]), Math.abs(y - c0[j + 1]), Math.abs(z - c0[j + 2])), most = Math.max(Math.abs(x + n1x + n2x - c0[j] - c1[j] - c2[j]), Math.abs(y + n1y + n2y - c0[j + 1] - c1[j + 1] - c2[j + 1]), Math.abs(z + n1z + n2z - c0[j + 2] - c1[j + 2] - c2[j + 2]));
    this.B[j] = dx; this.B[j + 1] = dy; this.B[j + 2] = dz;
    c0[j] = x; c0[j + 1] = y; c0[j + 2] = z; c1[j] = n1x; c1[j + 1] = n1y; c1[j + 2] = n1z; c2[j] = n2x; c2[j + 1] = n2y; c2[j + 2] = n2z;
    const u = 4 * k, w = 4 * (n + k), f = 4 * (2 * n + k);
    data[u] = x; data[u + 1] = y; data[u + 2] = z; data[u + 3] = shake[k];
    data[w] = n1x; data[w + 1] = n1y; data[w + 2] = n1z; data[f] = n2x; data[f + 1] = n2y; data[f + 2] = n2z;
    this.path[k] += 1.75 * Math.max(most, base);
    return most;
  }

  /** Bend branch k so that its point at `t` comes to `to`. */
  pin(k, t, to, dt) {
    const { D, V } = this, j = 3 * k, ox = D[j], oy = D[j + 1], oz = D[j + 2], f = 1 / this.give(k, t);
    this.taut[k] = 1;
    for (let i = 0; i < 4; i++) {
      this.curve(k); this.point(k, t, vc);
      D[j] += (to.x - vc.x) * f; D[j + 1] += (to.y - vc.y) * f; D[j + 2] += (to.z - vc.z) * f;
    }
    this.curve(k);                               // those it carries start from here
    V[j] = (D[j] - ox) / dt; V[j + 1] = (D[j + 1] - oy) / dt; V[j + 2] = (D[j + 2] - oz) / dt;
  }

  /**
   * Springs under inertia and the change of gravity. `force(x, y, z, out)` is the pull felt at
   * a point of the object, in its own frame; `hush` is extra damping (1/s) once all is still.
   */
  swing(dt, force, hush) {
    const { D, V, rate, axis, len, c: [c0, c1, c2], n, shake } = this, f = v3(), steps = Math.max(1, Math.ceil(dt * 150)), h = dt / steps, calm = Math.exp(-dt * (2.4 + .5 * hush)), lull = Math.exp(-h * hush);
    for (let k = 0; k < n; k++) {
      const j = 3 * k, w = rate[k], z = 2 * .1 * w;
      let w2 = w * w;
      this.taut[k] = 0;
      if (!w) continue;
      force(c0[j] + .7 * (c1[j] + c2[j]), c0[j + 1] + .7 * (c1[j + 1] + c2[j + 1]), c0[j + 2] + .7 * (c1[j + 2] + c2[j + 2]), f);
      const along = f.x * axis[j] + f.y * axis[j + 1] + f.z * axis[j + 2], thread = this.hinge[k] === 1;
      f.x -= along * axis[j]; f.y -= along * axis[j + 1]; f.z -= along * axis[j + 2];
      // What holds a thread straight is the pull along it, not a stiffness of its own.
      if (thread) w2 *= Math.min(3, Math.max(.25, along / 9.81 - axis[j + 1]));
      let dx = D[j], dy = D[j + 1], dz = D[j + 2], x = V[j], y = V[j + 1], q = V[j + 2];
      for (let s = 0; s < steps; s++) {
        x = (x + (f.x - w2 * dx - z * x) * h) * lull; y = (y + (f.y - w2 * dy - z * y) * h) * lull; q = (q + (f.z - w2 * dz - z * q) * h) * lull;
        dx += x * h; dy += y * h; dz += q * h;
      }
      const l = Math.hypot(dx, dy, dz), top = (thread ? 2.5 : .42) * len[k];
      if (l > top) { const g = top / l; dx *= g; dy *= g; dz *= g; x *= g; y *= g; q *= g; }
      D[j] = dx; D[j + 1] = dy; D[j + 2] = dz; V[j] = x; V[j + 1] = y; V[j + 2] = q;
      shake[k] = Math.min(.2, shake[k] * calm + Math.min(1.2, Math.hypot(x, y, q)) * dt * .8);
      if (shake[k] < 2e-4) shake[k] = 0;
    }
  }
}

// ---------------------------------------------------------------- the hand, seen by the foliage

// What the shared capsule list leaves out: the forearm in its own link's frame, the cuff in the palm's.
const ARM = { a: [-.03, 0, 0], b: [-.15, 0, 0], r: .05 }, CUFF = { a: [-.03, 0, 0], b: [.02, 0, 0], r: .036 };
const FIST = .028;                               // half the height of a fist round a stem

/** Capsules of the hand in the object's frame. */
class Reach {
  constructor() {
    const list = f => Array.from({ length: CAPS }, f);
    this.a = list(() => v3(0, 9, 0)); this.b = list(() => v3(0, 9, 0)); this.r = new Float32Array(CAPS);
    this.uniforms = { capA: { value: list(() => new T.Vector4(0, 9, 0, 0)) }, capB: { value: list(() => v3(0, 9, 0)) } };
    this.mid = v3(0, 9, 0); this.size = 0;
    this.fist = 0; this.ring = -1;               // how far a fist round a stem is closed, and which capsule it is
    this.used = this.solid = 0;                  // how many capsules there are in all, and without the ornaments
    this.near = v3(); this.span = 0; this.fingers = 0;
    this.felt = new Float32Array(CAPS);          // 1 where a part of the hand presses on something, fading after
    this.path = 0;                               // how far it has moved in all
  }
  /** Returns how far the hand moved relative to the object. */
  update(play, inv, dt, limbs) {
    const a = v3(), b = v3(), box = new T.Box3();
    let moved = 0, i = 0;
    const put = r => {
      a.applyMatrix4(inv); b.applyMatrix4(inv);
      moved = Math.max(moved, a.distanceTo(this.a[i]) + Math.abs(r - this.r[i]), b.distanceTo(this.b[i]) + Math.abs(r - this.r[i]));
      this.a[i].copy(a); this.b[i].copy(b); this.r[i] = r;
      this.uniforms.capA.value[i].set(a.x, a.y, a.z, r); this.uniforms.capB.value[i].copy(b);
      box.expandByPoint(a); box.expandByPoint(b);
      i++;
    };
    this.fingers = 0;
    for (const c of play.capsules) { a.copy(c.A); b.copy(c.B); put(c.r + .0008); if (c.link > 1) this.fingers = i; }
    // One ball round all fingers rules most of the foliage out at once.
    box.getCenter(this.near); this.span = 0;
    for (let k = 0; k < this.fingers; k++) this.span = Math.max(this.span, this.near.distanceTo(this.a[k]) + this.r[k], this.near.distanceTo(this.b[k]) + this.r[k]);
    const arm = play.hand.joints[0].node.parent.matrixWorld;      // it turns against the palm at the wrist
    a.set(...ARM.a).applyMatrix4(arm); b.set(...ARM.b).applyMatrix4(arm); put(ARM.r);
    a.set(...CUFF.a).applyMatrix4(play.palm); b.set(...CUFF.b).applyMatrix4(play.palm); put(CUFF.r);
    // A fist round a stem is thicker than the gap it closes in: it wedges the branches apart.
    const g = play.grip?.g, shut = !!g?.wedge && (play.state === 'hold' || play.state === 'reach' && play.t > .32);
    if (shut) this.wedge = g;
    this.fist += ((shut ? 1 : 0) - this.fist) * (1 - Math.exp(-dt * 8));
    if (Math.abs(this.fist - (shut ? 1 : 0)) < 2e-3) this.fist = shut ? 1 : 0;
    this.ring = this.fist > 0 ? i : -1;
    if (this.fist > 0) {
      const { at, palmM, wedge } = this.wedge, along = v3().setFromMatrixColumn(palmM, 1);
      a.copy(at).addScaledVector(along, -FIST).applyMatrix4(play.world); b.copy(at).addScaledVector(along, FIST).applyMatrix4(play.world);
      put(wedge * this.fist);
    }
    const own = moved;
    this.solid = i;
    for (const k of limbs.hung) { limbs.point(k, 1, a).applyMatrix4(play.world); b.copy(a); put(limbs.bulk[k] + .0008); }
    this.used = i;
    while (i < CAPS) this.uniforms.capA.value[i++].w = 0;
    box.getCenter(this.mid); this.size = box.getSize(a).length() / 2 + .06;
    this.path += moved;
    return own;
  }
  /** Foliage is no part of the contact shape, so the fingers that press on it are named here. */
  tell(play) {
    if (play.mode !== 'touch' || !(play.stroking > .5)) return;
    play.capsules.forEach((c, i) => {
      // The palm comes last and is only worth a word when no finger touches.
      if (this.felt[i] < .3 || c.finger === 'palm' && play.contacts.length || play.contacts.some(o => o.link === c.link)) return;
      play.contacts.push({ finger: c.finger, link: c.link });
    });
  }
}

const SAMPLES = [.16, .3, .45, .6, .75, .9, 1];

// Branches in the way of the hand bend aside. A branch gives way a little before the wood is
// touched, because its shoots, about as deep as a needle is long, already push.
function shove(limbs, hand, dt, needle, held) {
  const { D, V, B: was, axis, len, bulk, rate, c: [c0, c1, c2], shake } = limbs, p = v3(), n = v3(), firm = .28 * needle, early = 1.5 * needle, brush = Math.exp(-dt * 8);
  for (let k = 0; k < limbs.n; k++) {
    if (!rate[k] || held.has(k)) continue;
    const j = 3 * k, L = len[k], round = bulk[k];
    limbs.point(k, .5, p);
    const wide = L * .55 + early + round;
    if (p.distanceTo(hand.mid) > wide + hand.size) continue;
    const from = p.distanceTo(hand.near) > wide + hand.span ? hand.fingers : 0;
    const ox = D[j], oy = D[j + 1], oz = D[j + 2], mx = p.x, my = p.y, mz = p.z;
    let deep = 0;
    for (let pass = 0; pass < 2; pass++) for (let i = from; i < hand.used; i++) {
      const rest = i < hand.solid ? early : round ? 0 : Math.min(early, limbs.apart[i - hand.solid][k]);
      if (!rest) continue;
      const A = hand.a[i], B = hand.b[i], R = hand.r[i];
      p.set(mx, my, mz);
      if (gapTo(p, A, B, n) > wide + R) continue;
      let best = 0, bx = 0, by = 0, bz = 0;
      const ex = D[j] - was[j], ey = D[j + 1] - was[j + 1], ez = D[j + 2] - was[j + 2];
      for (const t of SAMPLES) {
        // What hangs at the tip has a size of its own but no needles.
        const ball = round && t === 1, s = limbs.give(k, t);
        p.set(c0[j] + t * (c1[j] + t * c2[j]) + ex * s, c0[j + 1] + t * (c1[j + 1] + t * c2[j + 1]) + ey * s, c0[j + 2] + t * (c1[j + 2] + t * c2[j + 2]) + ez * s);
        const g = gapTo(p, A, B, n) - R - (ball ? round : 0);
        const hard = Math.max(0, (ball ? .001 : Math.min(firm, rest)) - g);
        // Wood stays out of the hand wherever it is touched. Needles only press, and that bends a branch the less the
        // nearer to its root it is; but a fist wedges whole branches apart.
        const press = round || g > rest ? 0 : .24 * needle * (1 - g / rest) ** 2, lever = Math.max(s, .12);
        const push = Math.max(hard / lever, i === hand.ring ? press / lever : press * s);
        if (hard > 0) hand.felt[i] = 1;
        if (push > best) { best = push; bx = n.x; by = n.y; bz = n.z; }
      }
      if (best <= 0) continue;
      // Brushing through the twigs takes the swing out of an ornament.
      if (i >= hand.solid) { const h = 3 * limbs.hung[i - hand.solid]; V[h] *= brush; V[h + 1] *= brush; V[h + 2] *= brush; }
      // Only sideways motion is possible; when pushed head-on it slips off downwards, or outwards if it hangs.
      const along = bx * axis[j] + by * axis[j + 1] + bz * axis[j + 2];
      bx -= along * axis[j]; by -= along * axis[j + 1]; bz -= along * axis[j + 2];
      let l = Math.hypot(bx, by, bz);
      if (l < .25) {
        const a = axis[j + 1], q = (a < -.5 ? .25 : -.25) / Math.max(.05, Math.sqrt(1 - a * a));
        bx -= q * a * axis[j]; by += q * (1 - a * a); bz -= q * a * axis[j + 2];
        l = Math.hypot(bx, by, bz) || 1;
      }
      const f = Math.min(best, .25 * L) / l;
      D[j] += bx * f; D[j + 1] += by * f; D[j + 2] += bz * f;
      deep = Math.max(deep, best);
    }
    if (!deep) continue;
    const m = Math.hypot(D[j], D[j + 1], D[j + 2]), top = .85 * L;
    if (m > top) { D[j] *= top / m; D[j + 1] *= top / m; D[j + 2] *= top / m; }
    // Keep only the speed that agrees with where it was pushed.
    const vx = (D[j] - ox) / dt, vy = (D[j + 1] - oy) / dt, vz = (D[j + 2] - oz) / dt, go = Math.hypot(vx, vy, vz);
    if (go > 1e-4) {
      const ux = vx / go, uy = vy / go, uz = vz / go, along = V[j] * ux + V[j + 1] * uy + V[j + 2] * uz, add = Math.max(along, Math.min(go * .35, .5)) - along;
      V[j] += ux * add; V[j + 1] += uy * add; V[j + 2] += uz * add;
      if (go > .02) shake[k] = Math.min(.1, shake[k] + Math.min(go, 1) * dt * .5);
    }
  }
}

// ---------------------------------------------------------------- needles

class Foliage {
  constructor(limbs, hand, shoots, chunks, { needle, many, full }, look, studio) {
    Object.assign(this, { limbs, hand, studio, many, needle: needle[0], width: needle[1], count: shoots.a.count, quality: 1 });
    this.shade = { value: 5 };                   // needles per shoot in the shadow maps
    const colour = c => new T.Vector3(...c), [length, width] = needle;
    this.uniforms = {
      ...hand.uniforms, bend: { value: limbs.map }, clock: { value: 0 }, pixel: { value: .001 }, detail: { value: .7 },
      many: { value: many }, full: { value: full }, rise: { value: look.rise }, shine: { value: look.shine }, snow: { value: look.snow },
      leaf: { value: new T.Vector4(length, width, .05 * length, .031 * length) }, comb: { value: new T.Vector4(...look.comb) },
      hue: { value: [look.dark, look.light, look.tip, look.under, ...look.stem].map(colour) },
    };
    // What the shared touch code writes to; there is no cloth here to gather.
    this.press = { pullAt: { value: v3() }, pullTo: { value: v3() }, pullAxis: { value: v3() }, pullShape: { value: new T.Vector2() } };
    this.#materials();
    this.#build(shoots, chunks);
  }

  #materials() {
    const m = this.material = new T.MeshStandardMaterial({ roughness: 1, side: T.DoubleSide });
    adopt(m, hook('needles', s => {
      Object.assign(s.uniforms, this.uniforms);
      s.vertexShader = GROW + '\nvarying vec3 vShade; varying float vRib; varying vec4 vFrost;\n' + s.vertexShader
        .replace('#include <shadowmap_pars_vertex>', '#include <shadowmap_pars_vertex>\n' + VERTEX_LIGHT + NEEDLE_LIGHT)
        .replace('#include <beginnormal_vertex>', `
          grow(position, transpose(mat3(modelMatrix)) * (cameraPosition - modelMatrix[ 3 ].xyz), false);
          vec3 objectNormal = leafFace;`)
        .replace('#include <begin_vertex>', 'vec3 transformed = leafAt;')
        .replace('#include <fog_vertex>', `
          vRib = position.z < .5 ? 0. : position.x;
          vFrost = vec4(leafOut + iShoot.w * 3e-5, leafSnow);
          vShade = needleShade(normalize(transformedNormal), normalize(-mvPosition.xyz));`);
      s.fragmentShader = 'varying vec3 vShade; varying float vRib; varying vec4 vFrost; uniform float snow;\n' + NOISE + '\n' + s.fragmentShader
        .replace('#include <lights_fragment_begin>', '').replace('#include <lights_fragment_maps>', '').replace('#include <lights_fragment_end>', '')
        .replace('#include <normal_fragment_begin>', 'vec3 normal = normalize(vNormal); vec3 nonPerturbedNormal = normal;')
        .replace('#include <opaque_fragment>', `
          float rib = 1. - smoothstep(0., .3 + fwidth(vRib), abs(vRib));
          outgoingLight = vShade * (.94 + .16 * rib);
          if (snow > 0. && vFrost.w > .02) {
            // Crumbs of snow, and here and there a crystal that catches the light.
            float fine = 1. - smoothstep(.0003, .0012, length(fwidth(vFrost.xyz)));
            float crumb = cloud(vFrost.xyz * 1500.) * .6 + cloud(vFrost.xyz * 4200.) * .4, spark = smoothstep(.985, 1., grain(floor(vFrost.xyz * 2600.)));
            outgoingLight *= 1. + vFrost.w * fine * ((crumb - .5) * .5 + spark * .9);
          }
          #include <opaque_fragment>`);
    }));
    const d = this.depth = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
    d.customProgramCacheKey = () => 'needles-depth';
    d.onBeforeCompile = s => {
      Object.assign(s.uniforms, this.uniforms, { detail: this.shade });
      s.vertexShader = GROW + '\n' + s.vertexShader.replace('#include <begin_vertex>', `
        grow(position, transpose(mat3(modelMatrix)) * vec3(viewMatrix[ 0 ][ 2 ], viewMatrix[ 1 ][ 2 ], viewMatrix[ 2 ][ 2 ]), true);
        vec3 transformed = leafAt;`);
    };
  }

  #build(s, k) {
    // Three shapes from near to far, each in its own stretch of the index: snow first, so that it
    // can be left out, then the stem, then the needles in order, so that any number can be drawn.
    const pos = [], pillow = [], stem = [], blade = [[], [], []], ACROSS = 8, ALONG = 12;
    for (let j = 0; j <= ALONG; j++) for (let i = 0; i <= ACROSS; i++) pos.push(i / ACROSS * 2 - 1, j / ALONG, -1);
    for (const [du, dv] of [[1, 1], [2, 3], [4, 6]]) {
      const at = [];
      for (let j = 0; j < ALONG; j += dv) for (let i = 0; i < ACROSS; i += du) { const a = j * (ACROSS + 1) + i, b = a + dv * (ACROSS + 1); at.push(a, a + du, b, b, a + du, b + du); }
      pillow.push(at);
    }
    const o0 = pos.length / 3;
    for (let i = 0; i < 4; i++) pos.push(-1, i / 3, 0, 1, i / 3, 0);
    stem.push([0, 1, 2].flatMap(i => [2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 2, 2 * i + 1, 2 * i + 3]), [0, 1, 6, 6, 1, 7], [0, 1, 6, 6, 1, 7]);
    for (let i = 1; i <= this.many; i++) {
      // A blade: parallel sides and a blunt tip near by (5 triangles), a diamond further off (2), one triangle from afar.
      const o = pos.length / 3;
      pos.push(-1, 0, i, 1, 0, i, -1, .16, i, 1, .16, i, -.92, .86, i, .92, .86, i, 0, 1, i, 0, 0, i, -1, .5, i, 1, .5, i);
      blade[0].push(o, o + 1, o + 2, o + 2, o + 1, o + 3, o + 2, o + 3, o + 4, o + 4, o + 3, o + 5, o + 4, o + 5, o + 6);
      blade[1].push(o + 7, o + 9, o + 8, o + 8, o + 9, o + 6);
      blade[2].push(o, o + 1, o + 6);
    }
    const all = [], range = [0, 1, 2].map(i => {
      const from = all.length;
      all.push(...pillow[i], ...stem[i].map(x => x + o0), ...blade[i]);
      return [from, pillow[i].length, stem[i].length, blade[i].length / this.many];
    });
    // Draw range for `n` needles in shape i.
    this.shape = (i, n) => { const [from, white, wood, per] = range[i], bare = this.uniforms.snow.value > 0 ? 0 : white; return [from + bare, white - bare + wood + per * n]; };
    const base = new T.Float32BufferAttribute(pos, 3), index = new T.BufferAttribute(new (pos.length / 3 > 65535 ? Uint32Array : Uint16Array)(all), 1);
    this.push = new Float32Array(4 * this.count); this.speed = new Float32Array(3 * this.count);
    this.shoots = s;
    this.chunks = [];
    this.group = new T.Group();
    this.of = new Uint16Array(this.count);
    for (let c = 0; c < k.a.count; c++) {
      const from = k.a.getX(c), n = k.a.getY(c), g = new T.InstancedBufferGeometry();
      const cut = a => new T.InstancedBufferAttribute(a.array.subarray(4 * from, 4 * (from + n)), 4, a.normalized);
      g.setAttribute('position', base); g.setAttribute('normal', base); g.setIndex(index);
      g.setAttribute('iShoot', cut(s.a)); g.setAttribute('iWay', cut(s.b)); g.setAttribute('iSky', cut(s.c));
      const push = new T.InstancedBufferAttribute(this.push.subarray(4 * from, 4 * (from + n)), 4);
      push.setUsage(T.DynamicDrawUsage);
      g.setAttribute('iPush', push);
      g.instanceCount = n;
      g.boundingSphere = new T.Sphere(v3(k.b.getX(c), k.b.getY(c), k.b.getZ(c)), k.b.getW(c) + .03);
      const m = new T.Mesh(g, this.material);
      m.customDepthMaterial = this.depth;
      m.castShadow = m.receiveShadow = true;
      m.userData.pile = true;
      m.userData.range = [0, Infinity];
      m.onBeforeShadow = () => g.setDrawRange(...this.shape(2, this.shade.value));
      m.onAfterShadow = () => g.setDrawRange(...m.userData.range);
      this.of.fill(c, from, from + n);
      this.group.add(m);
      this.chunks.push({ mesh: m, push, from, n });
    }
    // Which shoots grow on which branch, for the contact with the hand.
    const n = this.limbs.n, a = s.a.array, start = this.start = new Uint32Array(n + 1), list = this.list = new Uint32Array(this.count);
    for (let i = 0; i < this.count; i++) start[a[4 * i] + 1]++;
    for (let i = 0; i < n; i++) start[i + 1] += start[i];
    const at = start.slice();
    this.reach = new Float32Array(n);            // of the longest shoot on each
    for (let i = 0; i < this.count; i++) { const k = a[4 * i]; list[at[k]++] = i; this.reach[k] = Math.max(this.reach[k], a[4 * i + 2] / 65535 * LONGEST); }
    this.live = new Set();
    // Nothing near a shoot can happen before the hand and its branch have moved this far.
    this.due = new Float64Array(this.count); this.dueLimb = new Float64Array(n);
  }

  /** Move the shoots near the hand out of its way and let the others spring back. */
  part(dt, hush) {
    const { limbs, hand, shoots, push, speed, live, start, list, due, dueLimb } = this, a = shoots.a.array, b = shoots.b.array, room = 1.65 * this.needle, skin = .21 * this.needle;
    const p = v3(), q = new T.Quaternion(), d = v3(), e = v3(), away = v3(), near = [], touched = new Set(), beside = new Set(), dirty = new Set();
    let moving = 0;
    const w = 2 * Math.PI * 4.2, damp = 2 * .16 * w + hush;
    for (let k = 0; k < limbs.n; k++) {
      const path = limbs.path[k] + hand.path;
      if (start[k] === start[k + 1] || path < dueLimb[k]) continue;
      // Skip branches whose foliage cannot reach the hand.
      limbs.point(k, .5, p);
      const reach = limbs.len[k] * .55 + this.reach[k] + room, off = p.distanceTo(hand.near) - hand.span - reach;
      let next = off > 0 ? off : Infinity;
      near.length = 0;
      for (let i = off > 0 ? hand.fingers : 0; i < hand.used; i++) { const g = gapTo(p, hand.a[i], hand.b[i], e) - reach - hand.r[i]; if (g < 0) near.push(i); else next = Math.min(next, g); }
      dueLimb[k] = path + next;
      if (!near.length) continue;
      for (let s = start[k]; s < start[k + 1]; s++) {
        const i = list[s];
        if (path < due[i]) { dueLimb[k] = Math.min(dueLimb[k], due[i]); continue; }
        const L = a[4 * i + 2] / 65535 * LONGEST, t = a[4 * i + 1] / 65535;
        limbs.point(k, t, p);
        let far = next;
        const apart = p.distanceTo(hand.near) - hand.span - L - room;
        for (const c of near) far = Math.min(far, c < hand.fingers && apart > 0 ? apart : gapTo(p, hand.a[c], hand.b[c], e) - hand.r[c] - L - room);
        due[i] = path + Math.max(0, far);
        dueLimb[k] = Math.min(dueLimb[k], due[i]);
        if (far > 0) continue;
        limbs.point(k, t, p, q);
        d.set(b[4 * i], b[4 * i + 1], b[4 * i + 2]).divideScalar(32767).applyQuaternion(q);
        const o = 4 * i;
        let x = push[o], y = push[o + 1], z = push[o + 2], hit = false;
        for (const c of near) {
          const A = hand.a[c], B = hand.b[c], r = hand.r[c] + skin;
          for (const u of [1, .55]) {
            const s2 = u * u;
            // Where this part of the shoot is now, kept at its own length.
            let tx = d.x * L + x, ty = d.y * L + y, tz = d.z * L + z;
            const l = L / (Math.hypot(tx, ty, tz) || 1);
            tx *= l; ty *= l; tz *= l;
            e.set(p.x + d.x * L * (u - s2) + tx * s2, p.y + d.y * L * (u - s2) + ty * s2, p.z + d.z * L * (u - s2) + tz * s2);
            const g = r - gapTo(e, A, B, away);
            if (g < -1.4 * this.needle) continue;
            hit = true;
            if (g <= 0) continue;
            hand.felt[c] = 1;
            const f = Math.min(g, .4 * L) / s2;
            x += away.x * f; y += away.y * f; z += away.z * f;
          }
        }
        if (!hit) continue;
        beside.add(i);
        const m = Math.hypot(x, y, z), top = 1.7 * L;
        if (m > top) { x *= top / m; y *= top / m; z *= top / m; }
        const ax = x - push[o], ay = y - push[o + 1], az = z - push[o + 2], go = Math.hypot(ax, ay, az);
        push[o] = x; push[o + 1] = y; push[o + 2] = z; push[o + 3] = 1;
        if (go > 1e-6) { const j = 3 * i, g = Math.min(1, .8 / (go / dt)) / dt; speed[j] = ax * g; speed[j + 1] = ay * g; speed[j + 2] = az * g; touched.add(i); }
        live.add(i); dirty.add(this.of[i]);
      }
    }
    for (const i of live) {
      const o = 4 * i, j = 3 * i;
      let x = push[o], y = push[o + 1], z = push[o + 2], vx = speed[j], vy = speed[j + 1], vz = speed[j + 2];
      if (touched.has(i)) { moving = Math.max(moving, Math.hypot(vx, vy, vz) * dt * .3); continue; }
      for (let s = 0; s < 2; s++) {
        const h = dt / 2;
        vx += (-w * w * x - damp * vx) * h; vy += (-w * w * y - damp * vy) * h; vz += (-w * w * z - damp * vz) * h;
        x += vx * h; y += vy * h; z += vz * h;
      }
      moving = Math.max(moving, Math.hypot(x - push[o], y - push[o + 1], z - push[o + 2]));
      if (Math.abs(x) + Math.abs(y) + Math.abs(z) < 1e-4 && Math.abs(vx) + Math.abs(vy) + Math.abs(vz) < 2e-3) { x = y = z = vx = vy = vz = 0; if (!beside.has(i)) { push[o + 3] = 0; live.delete(i); } }
      push[o] = x; push[o + 1] = y; push[o + 2] = z; speed[j] = vx; speed[j + 1] = vy; speed[j + 2] = vz;
      dirty.add(this.of[i]);
    }
    for (const c of dirty) this.chunks[c].push.needsUpdate = true;
    return moving;
  }

  update() {}

  /** Called before live frames and before stills: how many needles each part of the foliage gets. */
  phase(still) {
    const { studio, width, many } = this, cam = studio.camera, u = this.uniforms, eye = v3().setFromMatrixPosition(cam.matrixWorld);
    u.pixel.value = 2 * Math.tan(cam.fov * Math.PI / 360) / (still ? studio.H : studio.main.height);
    u.detail.value = still ? .6 : .36 * this.quality;
    eye.applyMatrix4(this.group.matrixWorld.clone().invert());
    // As fine as the shadow map can show them, but never so few that the shade turns patchy. A small
    // plant can afford them all, which keeps their shadows on a ball or a bow next to them smooth.
    this.shade.value = Math.round(clamp(many * width / (2 * studio.reach / 1024), 3, Math.max(8, Math.min(many, 40000 / this.count))));
    for (const { mesh } of this.chunks) {
      const b = mesh.geometry.boundingSphere, d = Math.max(.08, eye.distanceTo(b.center) - b.radius), px = width / (u.pixel.value * d);
      const r = mesh.userData.range = this.shape(px > NEAR_PX ? 0 : px > FAR_PX ? 1 : 2, Math.ceil(clamp(px * u.detail.value, .22, 1) * many));
      mesh.geometry.setDrawRange(...r);
    }
    this.onPhase?.(u.pixel.value * eye.length());
  }
  dispose() { for (const { mesh } of this.chunks) mesh.geometry.dispose(); this.limbs.map.dispose(); }
}

// ---------------------------------------------------------------- the wood

/** The branches themselves: one tube, drawn once per branch. `sky` is the open share at root and tip. */
function wood(limbs, sky, tones, snow) {
  // Finest first; each shape has its own vertices.
  const pos = [], idx = [], range = [[8, 7], [5, 5], [3, 3]].map(([rings, sides]) => {
    const o = pos.length / 3, from = idx.length, w = sides + 1;
    for (let i = 0; i <= rings; i++) for (let k = 0; k <= sides; k++) { pos.push(k / sides, i / rings, 0); if (i < rings && k < sides) { const a = o + i * w + k; idx.push(a, a + w, a + 1, a + 1, a + w, a + w + 1); } }
    return [from, idx.length - from];
  });
  const list = Array.from({ length: limbs.n }, (_, k) => k).filter(k => limbs.thick[0][k] > 0), g = new T.InstancedBufferGeometry(), position = new T.Float32BufferAttribute(pos, 3);
  g.setAttribute('position', position); g.setAttribute('normal', position); g.setIndex(idx);
  g.setAttribute('iLimb', new T.InstancedBufferAttribute(new Float32Array(list.flatMap(k => [k, limbs.thick[0][k], limbs.thick[1][k], limbs.len[k]])), 4));
  g.setAttribute('iOpen', new T.InstancedBufferAttribute(new Float32Array(list.flatMap(k => [sky[2 * k], sky[2 * k + 1]])), 2));
  g.instanceCount = list.length;
  const box = new T.Box3(), p = v3();
  for (const k of list) for (const t of [0, .5, 1]) box.expandByPoint(limbs.point(k, t, p));
  g.boundingSphere = box.getBoundingSphere(new T.Sphere()); g.boundingSphere.radius *= 1.3;
  const code = `
    attribute vec4 iLimb; attribute vec2 iOpen;
    ${LIMB}
    vec3 barkAt(vec3 code, out vec3 n) {
      float t = code.y, a = code.x * 6.2831853, shake; vec4 turn;
      vec3 c = limbAt(iLimb.x, t, turn, shake), A = limbRow(iLimb.x, 3).xyz, X = normalize(cross(A, vec3(.03, 1., .02))), Y = cross(X, A);
      n = spin(turn, X * cos(a) + Y * sin(a));
      // A little collar where it leaves the wood it grows from.
      return c + n * (mix(iLimb.y, iLimb.z, pow(t, .8)) + .4 * iLimb.y * exp(-t * iLimb.w / (2.5 * iLimb.y)));
    }`;
  const own = { bend: { value: limbs.map }, tones: { value: tones.map(c => new T.Vector3(...c)) }, snow };
  const m = adopt(new T.MeshStandardMaterial({ color: 0xffffff, roughness: .88 }), hook('needles-wood', s => {
    Object.assign(s.uniforms, own);
    s.vertexShader = code + '\nvarying vec3 vWood, vPlace;\n' + s.vertexShader
      .replace('#include <beginnormal_vertex>', 'vec3 objectNormal, woodP = barkAt(position, objectNormal);')
      .replace('#include <begin_vertex>', 'vec3 transformed = woodP; vWood = vec3(position.x * 6., position.y * iLimb.w * 160., iLimb.x); vPlace = vec3(position.y, mix(iOpen.x, iOpen.y, position.y), objectNormal.y);');
    s.fragmentShader = 'varying vec3 vWood, vPlace; uniform vec3 tones[ 2 ]; uniform float snow;\n' + NOISE + '\n' + s.fragmentShader
      .replace('#include <color_fragment>', `
        float ring = cloud(vWood * vec3(1., 1., 3.1)), scar = cloud(vWood * vec3(2.3, 3., 3.1) + 9.);
        diffuseColor.rgb = mix(tones[ 0 ], tones[ 1 ], smoothstep(.45, 1., vPlace.x)) * (.55 + .8 * ring) * (.8 + .4 * scar);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.70, .73, .77), smoothstep(.15, .6, vPlace.z + .5 * (scar - .5)) * smoothstep(.1, .6, snow) * smoothstep(.1, .5, vPlace.y));`)
      .replace('#include <aomap_fragment>', `
        float air = pow(clamp(vPlace.y * 1.4, 0., 1.), .7);
        reflectedLight.indirectDiffuse *= air; reflectedLight.indirectSpecular *= air; reflectedLight.directDiffuse *= mix(.4 + .6 * air, 1., .6 * still);`);
  }));
  const mesh = new T.Mesh(g, m), d = mesh.customDepthMaterial = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking });
  d.customProgramCacheKey = () => 'needles-wood-depth';
  d.onBeforeCompile = s => { Object.assign(s.uniforms, own); s.vertexShader = code + '\n' + s.vertexShader.replace('#include <begin_vertex>', 'vec3 woodN, transformed = barkAt(position, woodN);'); };
  mesh.castShadow = mesh.receiveShadow = true;
  mesh.userData.pile = true;
  let level = 0;
  mesh.onBeforeShadow = () => g.setDrawRange(...range[2]);
  mesh.onAfterShadow = () => g.setDrawRange(...range[level]);
  /** `foot` is the size of a pixel on it. */
  mesh.userData.look = foot => { level = foot < .0004 ? 0 : foot < .0014 ? 1 : 2; g.setDrawRange(...range[level]); };
  return mesh;
}

// Next to single needles a still shows the shadow of each, from every one of its lights, and their sum
// looks like dents in what they fall on. Looking a little farther round for each light smooths it.
const softShade = () => T.ShaderChunk.shadowmap_pars_fragment.replace('* texel * 1.1', '* texel * 3.6');

// A reflection among the branches sees dark needles inwards and the room outwards. The noise goes
// under names of its own, because the thing that mirrors may well use the kit's too.
const MIRROR = NOISE.replace(/\b(grain|cloud|swell)\b/g, 'among_$1') + `
  uniform vec3 stemAt, stemUp;
  vec3 outAt(vec3 at) { vec3 e = at - stemAt; return normalize(e - stemUp * dot(e, stemUp) + 1e-5); }
  float roomIn(vec3 at, vec3 r, float rough, out vec3 leaves) {
    float high = dot(r, stemUp), twig = mix(among_cloud(r * vec3(5., 9., 5.)), .5, smoothstep(.10, .50, rough)), fine = mix(among_cloud(r * vec3(38., 17., 38.)), .5, smoothstep(.04, .22, rough));
    float open = smoothstep(-.42, .38, dot(r, outAt(at)) - .38 * high * high + .06 + (twig - .5) * .55);
    open = clamp(open + (fine - .5) * 2.2 * open * (1. - open), 0., 1.);
    leaves = mix(vec3(.0015, .005, .002), vec3(.018, .046, .015), smoothstep(.3, .8, fine) * smoothstep(.15, .8, twig)) * (.5 + .8 * max(0., high + .3));
    return open;
  }`;

/** Satin ribbon: its threads run lengthwise, so a highlight stretches across it. UVs are in metres. */
export const satin = hook('needles-satin', s => {
  s.vertexShader = 'varying vec2 vWeave;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvWeave = uv;');
  s.fragmentShader = 'varying vec2 vWeave;\n' + s.fragmentShader
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      vec3 across = normalize(cross(normal, dFdy(vViewPosition) * dFdx(vWeave.y) - dFdx(vViewPosition) * dFdy(vWeave.y)) + 1e-9);
      float thread = vWeave.y * 24000. + .7 * sin(vWeave.x * 900.);
      normal = normalize(normal + across * .10 * cos(thread) * (1. - smoothstep(.6, 2.6, fwidth(thread))));`)
    .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
      {
        vec3 sum = vec3(0.); float all = 0.;
        for (int i = -2; i <= 2; i++) {
          float lean = float(i) * .24, w = exp(-lean * lean * 6.);
          vec3 n = normalize(geometryNormal + across * lean);
          sum += w * (open * getIBLRadiance(geometryViewDir, n, material.roughness * .75) + softboxes(geometryViewDir, n, material.roughness * .75, lit[ 0 ], lit[ 1 ]));
          all += w;
        }
        radiance = sum / all;
      }`);
});

/**
 * Bark for wood modelled in the object: flakes, cracks and lines finer than its mesh.
 * `size` is the scale of the pattern (1 suits a trunk of 5 cm), `rough` how deep it goes, `open`
 * how much of the room reaches it through the branches.
 */
export const bark = ({ dark = [.046, .021, .011], light = [.128, .088, .058], size = 1, rough = 1, open = .6 } = {}) => {
  const own = { barkTone: { value: [dark, light].map(c => new T.Vector3(...c)) }, barkSize: { value: size }, barkRough: { value: rough }, barkOpen: { value: open } };
  return hook('needles-bark', s => {
    Object.assign(s.uniforms, own);
    s.vertexShader = 'varying vec3 vBark; uniform float barkSize;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvBark = position / barkSize + vec3(.7131, .2917, .4573);');  // off the origin, where the cells of all noises line up
    s.fragmentShader = `varying vec3 vBark; uniform vec3 barkTone[ 2 ]; uniform float barkSize, barkRough, barkOpen;
      ${NOISE}
      // Fine cracks, askew so that they do not follow the cells of the noise, and lost in rough bark.
      float barkSplit(vec3 p) { return smoothstep(.10, .0, abs(cloud(mat3(.80, .36, -.48, -.60, .48, -.64, 0., .80, .60) * p) - .5)); }
      float barkHigh(vec3 p) {
        vec3 q = vec3(p.x, p.y * .3, p.z);
        float skin = cloud(q * 520.) * .42 + cloud(q * 1500.) * .36 + cloud(p * 3900.) * .24, blister = smoothstep(.70, .86, cloud(vec3(p.x, p.y * .8, p.z) * 210.));
        return skin * .85 + blister * .6 - .9 / (barkRough * barkRough) * max(barkSplit(vec3(p.x, p.y * .22, p.z) * 240.), .8 * smoothstep(.35, .7, cloud(p * 170.)) * barkSplit(p * vec3(330., 520., 330.)));
      }
      ` + s.fragmentShader
      .replace('#include <color_fragment>', `
        float high = barkHigh(vBark), patchy = cloud(vBark * vec3(60., 26., 60.));
        diffuseColor.rgb = mix(barkTone[ 0 ], barkTone[ 1 ], clamp(.18 + .62 * high + .5 * (patchy - .5), 0., 1.));
        diffuseColor.rgb *= mix(vec3(1.14, .96, .85), vec3(.93, 1., 1.06), smoothstep(.25, .75, cloud(vBark * vec3(95., 50., 95.))));     // red and grey
        #include <color_fragment>`)
      .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = clamp(.78 + .16 * patchy - .12 * high, .4, 1.);')
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
        {
          vec3 dx = -dFdx(vViewPosition), dy = -dFdy(vViewPosition), px = dFdx(vBark), py = dFdy(vBark);
          float deep = .00046 * barkRough * barkSize * (1. - smoothstep(.0006, .0022, max(length(px), length(py))));
          float hx = (barkHigh(vBark + px) - high) * deep, hy = (barkHigh(vBark + py) - high) * deep;
          vec3 r1 = cross(dy, normal), r2 = cross(normal, dx); float det = dot(dx, r1);
          normal = normalize(abs(det) * normal - sign(det) * (hx * r1 + hy * r2));
        }`)
      .replace('#include <aomap_fragment>', 'reflectedLight.indirectDiffuse *= barkOpen; reflectedLight.indirectSpecular *= .7 * barkOpen;');
  });
};

// ---------------------------------------------------------------- putting it together

export class Pine {
  constructor({ root, studio }, options = {}) {
    const look = this.look = { ...LOOK, ...options };
    const table = name => {
      const m = root.getObjectByName(name);
      m.removeFromParent();
      return { ...Object.fromEntries(Object.entries(m.geometry.attributes).map(([k, a]) => [k.slice(1), a])), note: m.userData };
    };
    const twigs = table('Twigs'), shoots = table('Shoots'), chunks = table('Chunks');
    Object.assign(this, { root, studio, names: twigs.note.names ?? {} });
    this.limbs = new Limbs(twigs);
    this.hand = new Reach();
    this.leaves = new Foliage(this.limbs, this.hand, shoots, chunks, shoots.note, look, studio);

    // How much sky the wood sees: the mean of the shoots growing on it.
    const { n } = this.limbs, sky = new Float32Array(2 * n), sum = new Float32Array(2 * n), a = shoots.a.array, c = shoots.c.array;
    for (let i = 0; i < this.leaves.count; i++) { const k = 2 * a[4 * i] + (a[4 * i + 1] > 32767 ? 1 : 0); sky[k] += c[4 * i] / 255; sum[k]++; }
    for (let i = 0; i < 2 * n; i++) sky[i] = sum[i] ? sky[i] / sum[i] : .05;
    const stems = wood(this.limbs, sky, look.wood, this.leaves.uniforms.snow);
    this.leaves.onPhase = foot => stems.userData.look(foot);

    this.loose = new T.Group();
    this.loose.matrixAutoUpdate = false;
    this.loose.add(this.leaves.group, stems);
    this.loose.addEventListener('removed', () => { studio.sharp = null; });
    /** For the object's own extras: what lives outside its transform, and what looks different in a still. */
    this.extras = { loose: [this.loose], piles: [this.leaves] };

    for (const name of ['Crown', 'Blocks']) { const m = root.getObjectByName(name); if (m) m.visible = false; }
    // Their shadows need the real meshes: simplified ones poke out of anything this small or thin.
    root.traverse(o => { if (o.isMesh && o.visible) o.geometry.userData.coarse ??= { start: o.geometry.index.count, count: 0 }; });
    this.#riders();
    const own = this.mirror = { stemAt: { value: v3() }, stemUp: { value: v3(0, 1, 0) } };
    this.nestle = hook('needles-nestle', s => {
      Object.assign(s.uniforms, own);
      s.vertexShader = 'varying vec3 vAmong;\n' + s.vertexShader.replace('#include <project_vertex>', '#include <project_vertex>\nvAmong = (modelMatrix * vec4(transformed, 1.)).xyz;');
      s.fragmentShader = `varying vec3 vAmong;\n${MIRROR}\n` + s.fragmentShader.replace('#include <shadowmap_pars_fragment>', softShade).replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
        {
          vec3 leaves, way = inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix);
          float among = roomIn(vAmong, way, material.roughness, leaves);
          radiance = mix(leaves, radiance, mix(among, 1., .3 * material.roughness));
          iblIrradiance *= .45 + .55 * smoothstep(-1., .8, dot(inverseTransformDirection(normal, viewMatrix), outAt(vAmong)));
          #ifdef USE_CLEARCOAT
            among = roomIn(vAmong, way, material.clearcoatRoughness, leaves);
            clearcoatRadiance = mix(leaves, clearcoatRadiance, among);
          #endif
        }`);
    });
    this.now = { v: v3(), w: v3(), lin: v3(), ang: v3(), world: new T.Matrix4(), rest: 0 };
  }

  /** 0 to 1, see the top of this file. */
  set snow(x) { this.leaves.uniforms.snow.value = x; }
  get snow() { return this.leaves.uniforms.snow.value; }

  // Meshes that name a branch per vertex follow it, in the picture and in the shadow maps.
  #riders() {
    const bend = { bend: { value: this.limbs.map } }, code = s => { Object.assign(s.uniforms, bend); s.vertexShader = RIDE + '\n' + s.vertexShader; };
    this.ride = hook('needles-ride', s => {
      code(s);
      s.vertexShader = s.vertexShader.replace('#include <beginnormal_vertex>', '#include <beginnormal_vertex>\nvec3 rideP = ride(position, objectNormal);').replace('#include <begin_vertex>', '#include <begin_vertex>\ntransformed = rideP;');
    });
    this.riders = new Set();
    this.root.traverse(o => {
      const a = o.geometry?.attributes;
      if (!a?.uv1) return;
      o.geometry.setAttribute('limb', a.uv1); o.geometry.deleteAttribute('uv1');
      o.frustumCulled = false;
      const d = o.customDepthMaterial = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking });
      d.customProgramCacheKey = () => 'needles-ride-depth';
      d.onBeforeCompile = s => { code(s); s.vertexShader = s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvec3 rideN = vec3(0., 1., 0.); transformed = ride(position, rideN);'); };
      this.riders.add(o);
    });
  }

  /** The `hooks` of the object: its own per mesh name, and those that let a mesh ride on a branch. */
  hooks(own = {}) {
    const out = new Map();
    this.root.traverse(o => { const list = [this.riders.has(o) ? this.ride : [], own[o.name] ?? []].flat(); if (list.length) out.set(o, list); });
    return out;
  }

  /** Every frame. Returns true while anything visible moves, and always false once all has stood still for a while. */
  update(dt, play) {
    const busy = this.#stir(dt, play);
    this.hand.tell(play);
    if (this.look.focus) this.#focus(play);
    return busy;
  }

  // The hand meets wood when it grips and foliage when it strokes; the pointer always finds the outline.
  #shapes({ mode, item }) {
    const { solid } = this.look, may = m => !solid || solid.includes(m.name);
    this.shape ??= { grip: bvhOf(this.root, m => may(m) && m.name !== 'Crown'), touch: bvhOf(this.root, m => may(m) || m.name === 'Crown') };
    item.contact.bvh = mode === 'touch' ? this.shape.touch : this.shape.grip;
    item.bvh = this.shape.touch;
  }

  #stir(dt, play) {
    const { limbs, hand, leaves, now, loose, mirror } = this, { body } = play.item;
    this.#shapes(play);
    let moved = hand.update(play, play.world.clone().invert(), dt, limbs);
    for (let i = 0; i < 16; i++) moved = Math.max(moved, Math.abs(play.world.elements[i] - now.world.elements[i]));
    now.world.copy(play.world);
    loose.matrix.copy(play.world); loose.updateMatrixWorld(true);
    mirror.stemAt.value.setFromMatrixPosition(play.world); mirror.stemUp.value.set(0, 1, 0).transformDirection(play.world);
    if (!(dt > 0)) return false;
    now.rest = moved > 3e-5 ? 0 : now.rest + dt;
    if (now.rest > SETTLE) return false;
    const hush = 18 * smoothstep(now.rest, .08, .6);
    for (let i = 0; i < CAPS; i++) hand.felt[i] *= Math.exp(-dt * 12);

    // Acceleration of the object, smoothed, and gravity, both in its own frame.
    const inv = body.q.clone().conjugate(), v = body.asleep ? v3() : body.v.clone(), w = body.asleep ? v3() : body.w.clone(), k = 1 - Math.exp(-dt * 45);
    now.lin.lerp(v3().copy(v).sub(now.v).divideScalar(dt).clampLength(0, 45), k); now.ang.lerp(v3().copy(w).sub(now.w).divideScalar(dt).clampLength(0, 90), k);
    now.v.copy(v); now.w.copy(w);
    const lin = now.lin.clone().applyQuaternion(inv), ang = now.ang.clone().applyQuaternion(inv), rate = w.applyQuaternion(inv), g = v3(0, -9.81, 0).applyQuaternion(inv), { com } = body, r = v3(), t = v3();
    const pull = (px, py, pz, out) => {
      r.set(px - com.x, py - com.y, pz - com.z);
      out.copy(g).sub(lin).sub(t.crossVectors(ang, r));
      t.crossVectors(rate, r);
      out.sub(r.crossVectors(rate, t));
      out.y += 9.81;
    };
    // Branches between two fingers go where they go, and bend under the weight of the object.
    const pins = Object.entries(play.grip?.g.pins ?? {}).map(([name, share]) => [...this.names[name], share]);
    // Steps of one length: how far a branch gives way must not depend on how long the frame took.
    const held = new Set(pins.map(p => p[0])), steps = Math.max(1, Math.round(dt * 120));
    for (let i = 0; i < steps; i++) { limbs.swing(dt / steps, pull, hush); shove(limbs, hand, dt / steps, leaves.needle, held); }
    if (play.state === 'hold' || play.state === 'reach' && play.t > .5) for (const [k, at, share] of pins) limbs.pin(k, at, limbs.still(k, at, r).addScaledVector(play.tug?.to ?? t.set(0, 0, 0), share).clone(), dt);
    const most = Math.max(limbs.shape(), leaves.part(dt, hush));
    leaves.uniforms.clock.value = (leaves.uniforms.clock.value + dt) % 1000;
    return most > 5e-5 || limbs.shake.some(x => x > .003);
  }

  // The lens is sharp on the hand or on the foliage in front, not on the stem behind it.
  #focus(play) {
    const { studio } = this, { focus, camera: cam } = studio, eye = cam.position, way = cam.getWorldDirection(v3()), dist = eye.distanceTo(focus);
    const inv = play.world.clone().invert(), o = eye.clone().applyMatrix4(inv), d = way.clone().transformDirection(inv), hit = this.shape.touch.ray(o.x, o.y, o.z, d.x, d.y, d.z);
    const depth = play.mode === 'touch' || play.state !== 'free' ? play.pos.clone().sub(eye).dot(way) : hit < dist ? hit + .3 * (dist - hit) : dist;
    studio.sharp = eye.clone().addScaledVector(way, clamp(depth, .5 * dist, 1.3 * dist));
  }
}
