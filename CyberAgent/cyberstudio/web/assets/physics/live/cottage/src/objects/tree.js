// 主圣诞树: full size, 2.6 m to the tip of the star, and light enough to pick up with one hand.
//
// The GLB (tools/export/tree.py) brings the trunk, the collar, the star, the plaque, one of
// each ornament, and tables that say where everything grows. This file does the rest:
//   Limbs    879 branches as springs: they sway with the tree and give way to the hand
//   Foliage  46,000 shoots with up to 26 needles each, grown in the vertex shader
//   Hung     balls, bells, snowflakes and the plaque as pendulums
//   Lamps    the string of lights and its wire, carried by the branches; they burn steadily
// Everything comes to rest within a second of the hand and the tree standing still, so the
// picture can refine. +Z faces the viewer, the trunk stands on the Y axis.
import * as T from '../../vendor/three/three.module.js';
import { bvhOf } from '../bvh.js';
import { pinchAt, wrapAt } from '../grips.js';
import { VERTEX_LIGHT, adopt, hook } from '../studio.js';

const { clamp, smoothstep } = T.MathUtils;
const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);

const GRIP = [0, 1.972, 0];                      // the bare piece of trunk between two whorls
const PINCH = { twig: 838, place: .99, at: [.0772, 1.9610, .1731] };   // near the end of a branch on the viewer's right, here and in the living room, where one stands further to the left
const CAPS = 21;                                 // 16 finger links, 2 for the palm, forearm, cuff, and the closed fist
const NEEDLES = 26, WIDTH = .0019;               // needles per shoot, metres across
const NEAR_PX = 3.2, FAR_PX = 1.05;              // pixels across a needle where its shape changes
const SETTLE = .9;                               // seconds from standstill until nothing moves any more

// ---------------------------------------------------------------- shader pieces

// Where a branch is now. `bend` holds per branch: rows 0-2 the curve c0 + c1 t + c2 t^2,
// row 3 its resting axis, rows 4-6 the resting curve.
const LIMB = `
  uniform highp sampler2D bend;
  vec3 spin(vec4 q, vec3 v) { return v + 2. * cross(q.xyz, cross(q.xyz, v) + q.w * v); }
  vec4 limbRow(float k, int row) { return texelFetch(bend, ivec2(int(k + .5), row), 0); }
  vec3 limbAt(float k, float t, out vec4 turn, out float shake) {
    vec4 a = limbRow(k, 0); vec3 b = limbRow(k, 1).xyz, c = limbRow(k, 2).xyz, rest = limbRow(k, 3).xyz;
    vec3 way = normalize(b + 2. * t * c);
    turn = normalize(vec4(cross(rest, way), 1. + dot(rest, way)));
    shake = a.w;
    return a.xyz + t * (b + t * c);
  }
  vec3 limbShift(float k, float t) {
    return limbRow(k, 0).xyz - limbRow(k, 4).xyz + t * (limbRow(k, 1).xyz - limbRow(k, 5).xyz + t * (limbRow(k, 2).xyz - limbRow(k, 6).xyz));
  }`;

const NOISE = `
  float grain(vec3 i) { i = fract(i * .1031); i += dot(i, i.zyx + 31.32); return fract((i.x + i.y) * i.z); }
  float cloud(vec3 p) {
    vec3 i = floor(p), f = p - i; f = f * f * (3. - 2. * f);
    vec4 a = vec4(grain(i), grain(i + vec3(1, 0, 0)), grain(i + vec3(0, 1, 0)), grain(i + vec3(1, 1, 0)));
    i.z += 1.;
    vec4 b = vec4(grain(i), grain(i + vec3(1, 0, 0)), grain(i + vec3(0, 1, 0)), grain(i + vec3(1, 1, 0)));
    a = mix(a, b, f.z); a.xy = mix(a.xz, a.yw, f.x);
    return mix(a.x, a.y, f.y);
  }
`;

// One vertex of a shoot. position = (side -1..1, along 0..1, which needle); needle 0 is the stem.
const GROW = `
  attribute vec4 iShoot, iWay, iSky, iLamp, iPush;
  uniform float clock, pixel, detail;
  uniform vec4 capA[ ${CAPS} ]; uniform vec3 capB[ ${CAPS} ];
  ${LIMB}
  vec3 leafAt, leafWay, leafFace; float leafU, leafV, leafSeed, leafPale;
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
    float size = iShoot.z * ${(.2 / 65535).toExponential(6)}, seed = iShoot.w / 65535., shake; vec4 turn;
    vec3 root = limbAt(iShoot.x, iShoot.y / 65535., turn, shake), up = vec3(0., 1., 0.);
    vec3 one = spin(turn, normalize(iWay.xyz)) * size;
    vec3 tremble = vec3(sin(clock * (33. + 19. * seed) + seed * 40.), sin(clock * (27. + 23. * seed) + seed * 91.), sin(clock * (36. + 14. * seed) + seed * 67.));
    vec3 two = one + iPush.xyz + (tremble * shake + up * .07) * size;
    two *= size / max(length(two), 1e-5);
    // Needles thin out and widen together as they shrink on screen, so the mass stays the same.
    float away = far ? 0. : distance(eye, root), px = far ? 1. : ${WIDTH.toFixed(5)} / max(pixel * away, 1e-6);
    float many = far ? detail : clamp(px * detail, .22, 1.) * ${NEEDLES}.;
    float show = clamp(many - code.z + 1., 0., 1.), wide = far ? ${NEEDLES}. / detail * .62 : pow(${NEEDLES}. / many, .8);
    vec3 E = far ? eye : normalize(eye - root);
    float v = code.y, i = code.z; vec3 p;
    leafV = v; leafSeed = dice(i * 12.98 + seed * 78.23);
    if (i < .5) {
      leafU = v; leafPale = 0.;
      p = root + one * v + (two - one) * v * v;
      leafWay = normalize(one + 2. * v * (two - one));
      vec3 S = normalize(cross(leafWay, E));
      leafFace = cross(S, leafWay); if (dot(leafFace, E) < 0.) leafFace = -leafFace;
      p += S * code.x * mix(.00105, .00065, v) * (iLamp.w > .5 ? .2 : 1.) * min(wide, 2.);
    } else {
      float a = leafSeed, b = dice(i * 39.35 + seed * 11.14), c = dice(i * 73.16 + seed * 52.24);
      bool last = i < 4.5;
      float u = last ? .96 + .04 * a : .03 + .94 * fract(i * .61803399 + seed);
      leafU = u;
      p = root + one * u + (two - one) * u * u;
      vec3 G = normalize(one + 2. * u * (two - one)), X = normalize(cross(G, up) + vec3(1e-4, 0., 0.)), Y = cross(X, G);
      // Fir needles are combed to both sides and up; few grow from below.
      float phi = last ? i * 1.7 + seed * 6.28 : -.45 + 4.04 * fract(i * .38196601 + seed * 7.);
      float beta = last ? .16 + .34 * b : mix(1.16, .66, u) + (b - .5) * .4;
      vec3 N = normalize(G * cos(beta) + (X * cos(phi) + Y * sin(phi)) * sin(beta));
      float len = .0212 * (.74 + .4 * c) * (last ? .82 : .74 + .9 * u * (1. - u) + .06 * u) * clamp(size * 22., .62, 1.) * sqrt(show);
      vec3 F = normalize(Y + .25 * G - N * dot(N, Y + .25 * G)), S = cross(N, F), Q = normalize(cross(N, E));
      if (dot(Q, S) < 0.) Q = -Q;
      S = normalize(mix(S, Q, far ? .85 : .58)); F = cross(S, N);
      leafPale = step(dot(F, E), 0.);
      p += N * len * v + (Y * .13 + G * .10) * len * v * v;
      leafWay = N; leafFace = leafPale > .5 ? -F : F;
      leafFace = normalize(leafFace + S * code.x * .55);
      p += S * code.x * ${(WIDTH / 2).toFixed(6)} * (.8 + .4 * a) * wide * show * (v < .1 ? (far || px < ${FAR_PX.toFixed(2)} ? 1. : .5) : px < ${NEAR_PX.toFixed(2)} ? 1.12 : .86);
      if (show <= 0.) p = root;
    }
    leafAt = iPush.w > .5 ? clearOfHand(p) : p;
  }`;

// Light on a needle: waxy, slightly see-through, dark where little sky reaches it, warm near a lamp.
const NEEDLE_LIGHT = `
  vec3 needleShade(vec3 n, vec3 v, vec3 along) {
    float open = mix(iSky.x, iSky.y, leafU), tone = iWay.w, r = leafSeed;
    open = pow(clamp(open * 1.35, 0., 1.), .62) * (position.z < .5 ? .8 : mix(.62, 1., smoothstep(0., .5, leafV)));
    vec3 green = mix(vec3(.0085, .034, .0135), vec3(.024, .080, .021), clamp(.5 + .45 * tone + .5 * (r - .5), 0., 1.));
    green = mix(green, vec3(.050, .118, .026), .45 * smoothstep(.72, 1., leafU) * smoothstep(-.2, .7, tone + r - .5));
    vec3 skin = mix(green, vec3(.052, .098, .064), .7 * leafPale);
    if (position.z < .5) skin = mix(vec3(.034, .021, .011), vec3(.040, .044, .015), leafU);
    vec3 sum = (1. - still) * max(ambientLight(inverseTransformDirection(n, viewMatrix)), 0.) * open, gloss = vec3(0.), h, c;
    float phi = 6.2831853 * fract(iShoot.w / 65535. * 7. + .61803 * noiseSeed), d, seen = mix(mix(.35, 1., open), 1., .7 * still);
    #pragma unroll_loop_start
    for (int i = 0; i < NUM_DIR_LIGHTS; i ++) {
      c = directionalLights[ i ].color * seen;
      if (c.g > 0.) {
        #if defined( USE_SHADOWMAP ) && ( UNROLLED_LOOP_INDEX < NUM_DIR_LIGHT_SHADOWS )
        c *= vertexShadow(directionalShadowMap[ i ], 1. / directionalLightShadows[ i ].shadowMapSize.x, directionalLightShadows[ i ].shadowBias, directionalLightShadows[ i ].shadowRadius, vDirectionalShadowCoord[ i ], phi);
        #endif
        d = dot(n, directionalLights[ i ].direction);
        sum += c * .3183099 * (max(0., d) + .28 * max(0., -d));
        h = normalize(directionalLights[ i ].direction + v);
        gloss += c * .075 * pow(max(0., dot(n, h)), 20.) * (1. + 5. * pow(1. - max(0., dot(v, h)), 5.));
      }
    }
    #pragma unroll_loop_end
    float lamp = mix(iSky.z, iSky.w, leafU); lamp *= lamp;
    vec3 way = normalize(normalMatrix * iLamp.xyz + 1e-4);
    sum += vec3(1., .52, .17) * lamp * (position.z < .5 ? 9. : 22.) * (.4 + .6 * max(0., dot(n, way)));
    return skin * sum * mix(1.25, 1., still) + gloss * (position.z < .5 ? .3 : 1.) * (1. - .6 * leafPale);
  }`;

// ---------------------------------------------------------------- branches

const HINGE = .4;                                // share of a deflection that turns the branch at its root
const bendOf = t => HINGE * t + (1 - HINGE) * t * t;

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

const va = v3(), vb = v3(), vc = v3(), qa = new T.Quaternion();

/** Branches as damped springs. D is how far a tip is from where the tree carries it. */
class Limbs {
  constructor({ p, q, r, s }) {
    const n = this.n = p.count, A = () => new Float32Array(3 * n);
    this.c = [A(), A(), A()]; this.rest = [A(), A(), A()];
    this.axis = A(); this.D = A(); this.V = A();
    this.B = A();                                // the deflections the curves were last built from
    this.len = new Float32Array(n); this.rate = new Float32Array(n); this.shake = new Float32Array(n);
    this.parent = new Int16Array(n); this.place = new Float32Array(n);
    this.thick = [new Float32Array(n), new Float32Array(n)];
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
      for (let i = 0; i < 3; i++) this.axis[3 * k + i] /= l;
      this.parent[k] = r.getW(k); this.place[k] = s.getX(k);
      this.thick[0][k] = p.getW(k); this.thick[1][k] = q.getW(k);
      this.rate[k] = 2 * Math.PI * Math.min(7, 1.15 * l ** -.68);      // long branches are slow
    }
    for (let i = 0; i < 3; i++) this.c[i].set(this.rest[i]);
    for (let row = 0; row < 7; row++) for (let k = 0; k < n; k++) for (let i = 0; i < 3; i++) {
      this.data[4 * (row * n + k) + i] = row === 3 ? this.axis[3 * k + i] : this.rest[row % 4][3 * k + i];
    }
    this.map = new T.DataTexture(this.data, n, 7, T.RGBAFormat, T.FloatType);
    this.map.needsUpdate = true;
  }

  /** Point at `t` on branch k; `w` (optional) receives the rotation from its resting axis. */
  point(k, t, out, w) {
    const [a, b, c] = this.c, j = 3 * k;
    out.x = a[j] + t * (b[j] + t * c[j]); out.y = a[j + 1] + t * (b[j + 1] + t * c[j + 1]); out.z = a[j + 2] + t * (b[j + 2] + t * c[j + 2]);
    if (w) turnBetween(this.axis[j], this.axis[j + 1], this.axis[j + 2], b[j] + 2 * t * c[j], b[j + 1] + 2 * t * c[j + 1], b[j + 2] + 2 * t * c[j + 2], w);
    return out;
  }

  /** Rebuild every curve from the deflections; returns the largest movement of a tip. */
  shape() {
    let most = 0;
    for (let k = 0; k < this.n; k++) most = Math.max(most, this.curve(k));
    this.map.needsUpdate = true;
    return most;
  }

  /** The curve of branch k, carried by its parent's. */
  curve(k) {
    const { c: [c0, c1, c2], rest: [r0, r1, r2], D, axis, len, parent, place, data, n, shake } = this, j = 3 * k, m = parent[k], a = va, b = vb;
    let x = r0[j], y = r0[j + 1], z = r0[j + 2];
    a.set(r1[j], r1[j + 1], r1[j + 2]); b.set(r2[j], r2[j + 1], r2[j + 2]);
    if (m >= 0) {
      const t = place[k], i = 3 * m;
      x = c0[i] + t * (c1[i] + t * c2[i]); y = c0[i + 1] + t * (c1[i + 1] + t * c2[i + 1]); z = c0[i + 2] + t * (c1[i + 2] + t * c2[i + 2]);
      turnBetween(r1[i] + 2 * t * r2[i], r1[i + 1] + 2 * t * r2[i + 1], r1[i + 2] + 2 * t * r2[i + 2], c1[i] + 2 * t * c2[i], c1[i + 1] + 2 * t * c2[i + 1], c1[i + 2] + 2 * t * c2[i + 2], qa);
      a.applyQuaternion(qa); b.applyQuaternion(qa);
    }
    // Part hinge at the root, part even curvature; pull back along the axis to keep the length.
    const dx = D[j], dy = D[j + 1], dz = D[j + 2], short = (dx * dx + dy * dy + dz * dz) / (2 * len[k]), s1 = .34 * short, s2 = .8 * short;
    const n1x = a.x + HINGE * dx - s1 * axis[j], n1y = a.y + HINGE * dy - s1 * axis[j + 1], n1z = a.z + HINGE * dz - s1 * axis[j + 2];
    const n2x = b.x + (1 - HINGE) * dx - s2 * axis[j], n2y = b.y + (1 - HINGE) * dy - s2 * axis[j + 1], n2z = b.z + (1 - HINGE) * dz - s2 * axis[j + 2];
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
    const { D, V } = this, j = 3 * k, ox = D[j], oy = D[j + 1], oz = D[j + 2];
    for (let i = 0; i < 4; i++) {
      this.curve(k); this.point(k, t, vc);
      const f = 1 / bendOf(t);
      D[j] += (to.x - vc.x) * f; D[j + 1] += (to.y - vc.y) * f; D[j + 2] += (to.z - vc.z) * f;
    }
    V[j] = (D[j] - ox) / dt; V[j + 1] = (D[j + 1] - oy) / dt; V[j + 2] = (D[j + 2] - oz) / dt;
  }

  /**
   * Springs under inertia and the change of gravity. `force(x, y, z, out)` is the pull felt at
   * a point of the tree, in its own frame; `hush` is extra damping (1/s) once all is still.
   */
  swing(dt, force, hush) {
    const { D, V, rate, axis, len, c: [c0, c1, c2], n, shake } = this, f = v3(), steps = Math.max(1, Math.ceil(dt * 150)), h = dt / steps, calm = Math.exp(-dt * (2.4 + .5 * hush)), lull = Math.exp(-h * hush);
    for (let k = 0; k < n; k++) {
      const j = 3 * k, w = rate[k], w2 = w * w, z = 2 * .1 * w;
      force(c0[j] + .7 * (c1[j] + c2[j]), c0[j + 1] + .7 * (c1[j + 1] + c2[j + 1]), c0[j + 2] + .7 * (c1[j + 2] + c2[j + 2]), f);
      const along = f.x * axis[j] + f.y * axis[j + 1] + f.z * axis[j + 2];
      f.x -= along * axis[j]; f.y -= along * axis[j + 1]; f.z -= along * axis[j + 2];
      let dx = D[j], dy = D[j + 1], dz = D[j + 2], x = V[j], y = V[j + 1], q = V[j + 2];
      for (let s = 0; s < steps; s++) {
        x = (x + (f.x - w2 * dx - z * x) * h) * lull; y = (y + (f.y - w2 * dy - z * y) * h) * lull; q = (q + (f.z - w2 * dz - z * q) * h) * lull;
        dx += x * h; dy += y * h; dz += q * h;
      }
      const l = Math.hypot(dx, dy, dz), top = .42 * len[k];
      if (l > top) { const g = top / l; dx *= g; dy *= g; dz *= g; x *= g; y *= g; q *= g; }
      D[j] = dx; D[j + 1] = dy; D[j + 2] = dz; V[j] = x; V[j + 1] = y; V[j + 2] = q;
      shake[k] = Math.min(.2, shake[k] * calm + Math.min(1.2, Math.hypot(x, y, q)) * dt * .8);
      if (shake[k] < 2e-4) shake[k] = 0;
    }
  }
}

// ---------------------------------------------------------------- the hand, seen by the tree

// What the shared capsule list leaves out: the forearm in its own link's frame, the cuff in the palm's.
const ARM = { a: [-.03, 0, 0], b: [-.15, 0, 0], r: .05 }, CUFF = { a: [-.03, 0, 0], b: [.02, 0, 0], r: .036 };
const FIST = { half: .028, r: .041 };

/** Capsules of the hand in the tree's frame. */
class Reach {
  constructor() {
    const list = f => Array.from({ length: CAPS }, f);
    this.a = list(() => v3(0, 9, 0)); this.b = list(() => v3(0, 9, 0)); this.r = new Float32Array(CAPS);
    this.uniforms = { capA: { value: list(() => new T.Vector4(0, 9, 0, 0)) }, capB: { value: list(() => v3(0, 9, 0)) } };
    this.mid = v3(0, 9, 0); this.size = 0; this.used = 0; this.fist = 0;
    this.near = v3(); this.span = 0; this.fingers = 0;
    this.felt = new Float32Array(CAPS);          // 1 where a part of the hand presses on something, fading after
    this.path = 0;                               // how far it has moved in all
  }
  /** Returns how far the hand moved relative to the tree. */
  update(play, inv, dt) {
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
    // A fist round the trunk is thicker than the gap it closes in: it wedges the branches apart.
    const shut = play.grip?.g.mode === 'hold' && (play.state === 'hold' || play.state === 'reach' && play.t > .1);
    this.fist += ((shut ? 1 : 0) - this.fist) * (1 - Math.exp(-dt * 8));
    if (Math.abs(this.fist - (shut ? 1 : 0)) < 2e-3) this.fist = shut ? 1 : 0;
    a.set(GRIP[0], GRIP[1] - FIST.half, GRIP[2]).applyMatrix4(play.world); b.set(GRIP[0], GRIP[1] + FIST.half, GRIP[2]).applyMatrix4(play.world);
    if (this.fist > 0) put(FIST.r * this.fist); else this.uniforms.capA.value[i].w = this.r[i] = 0;
    this.used = i;
    box.getCenter(this.mid); this.size = box.getSize(a).length() / 2 + .06;
    this.path += moved;
    return moved;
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
// touched, because its shoots already push.
function shove(limbs, hand, dt, pinched) {
  const { D, V, B: was, axis, len, c: [c0, c1, c2], shake } = limbs, p = v3(), n = v3();
  for (let k = 0; k < limbs.n; k++) {
    if (k === pinched) continue;
    const j = 3 * k, L = len[k];
    limbs.point(k, .5, p);
    if (p.distanceTo(hand.mid) > L * .55 + hand.size + .03) continue;
    const ox = D[j], oy = D[j + 1], oz = D[j + 2], mx = p.x, my = p.y, mz = p.z;
    let deep = 0;
    for (let pass = 0; pass < 2; pass++) for (let i = 0; i < hand.used; i++) {
      const A = hand.a[i], B = hand.b[i], R = hand.r[i];
      p.set(mx, my, mz);
      if (gapTo(p, A, B, n) > L * .55 + R + .03) continue;
      let best = 0, bx = 0, by = 0, bz = 0, bs = 1;
      const ex = D[j] - was[j], ey = D[j + 1] - was[j + 1], ez = D[j + 2] - was[j + 2];
      for (const t of SAMPLES) {
        const s = bendOf(t);
        p.set(c0[j] + t * (c1[j] + t * c2[j]) + ex * s, c0[j + 1] + t * (c1[j + 1] + t * c2[j + 1]) + ey * s, c0[j + 2] + t * (c1[j + 2] + t * c2[j + 2]) + ez * s);
        const g = gapTo(p, A, B, n) - R, hard = g < .006 ? .006 - g : 0, early = g < .032 ? (.032 - g) ** 2 * 5 : 0, need = Math.max(hard, Math.min(early, .012));
        if (hard > 0) hand.felt[i] = 1;
        if (need > best) { best = need; bs = s; bx = n.x; by = n.y; bz = n.z; }
      }
      if (best <= 0) continue;
      // Only sideways motion is possible; when pushed head-on it slips off downwards.
      const along = bx * axis[j] + by * axis[j + 1] + bz * axis[j + 2];
      bx -= along * axis[j]; by -= along * axis[j + 1]; bz -= along * axis[j + 2];
      let l = Math.hypot(bx, by, bz);
      if (l < .25) { by -= .25; l = Math.hypot(bx, by, bz) || 1; }
      const f = Math.min(best / Math.max(bs, .12), .25 * L) / l;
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

const SHADE_NEEDLES = [5, 3];                    // per shoot in the shadow maps, near and far

class Foliage {
  constructor(limbs, hand, { Shoots: s, Chunks: k }, studio) {
    Object.assign(this, { limbs, hand, studio, count: s.a.count, quality: 1 });
    this.shade = { value: SHADE_NEEDLES[0] };
    this.uniforms = { ...hand.uniforms, bend: { value: limbs.map }, clock: { value: 0 }, pixel: { value: .001 }, detail: { value: .7 } };
    // What the shared touch code writes to; the tree has no cloth to gather.
    this.press = { pullAt: { value: v3() }, pullTo: { value: v3() }, pullAxis: { value: v3() }, pullShape: { value: new T.Vector2() } };
    this.#materials();
    this.#build(s, k);
  }

  #materials() {
    const m = this.material = new T.MeshStandardMaterial({ roughness: 1, side: T.DoubleSide });
    adopt(m, hook('tree-needles', s => {
      Object.assign(s.uniforms, this.uniforms);
      s.vertexShader = GROW + '\nvarying vec3 vShade; varying float vRib;\n' + s.vertexShader
        .replace('#include <shadowmap_pars_vertex>', '#include <shadowmap_pars_vertex>\n' + VERTEX_LIGHT + NEEDLE_LIGHT)
        .replace('#include <beginnormal_vertex>', `
          grow(position, transpose(mat3(modelMatrix)) * (cameraPosition - modelMatrix[ 3 ].xyz), false);
          vec3 objectNormal = leafFace;`)
        .replace('#include <begin_vertex>', 'vec3 transformed = leafAt;')
        .replace('#include <fog_vertex>', `
          vRib = position.z < .5 ? 0. : position.x;
          vShade = needleShade(normalize(transformedNormal), normalize(-mvPosition.xyz), normalize(normalMatrix * leafWay));`);
      s.fragmentShader = 'varying vec3 vShade; varying float vRib;\n' + s.fragmentShader
        .replace('#include <lights_fragment_begin>', '').replace('#include <lights_fragment_maps>', '').replace('#include <lights_fragment_end>', '')
        .replace('#include <normal_fragment_begin>', 'vec3 normal = normalize(vNormal); vec3 nonPerturbedNormal = normal;')
        .replace('#include <opaque_fragment>', `
          float rib = 1. - smoothstep(0., .3 + fwidth(vRib), abs(vRib));
          outgoingLight = vShade * (.94 + .16 * rib);
          #include <opaque_fragment>`);
    }));
    const d = this.depth = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
    d.customProgramCacheKey = () => 'tree-needles-depth';
    d.onBeforeCompile = s => {
      Object.assign(s.uniforms, this.uniforms, { detail: this.shade });
      s.vertexShader = GROW + '\n' + s.vertexShader.replace('#include <begin_vertex>', `
        grow(position, transpose(mat3(modelMatrix)) * vec3(viewMatrix[ 0 ][ 2 ], viewMatrix[ 1 ][ 2 ], viewMatrix[ 2 ][ 2 ]), true);
        vec3 transformed = leafAt;`);
    };
  }

  #build(s, k) {
    // Stem: three pieces, or one. Needle: parallel sides and a blunt tip near by (5 triangles),
    // a diamond further off (2), a single triangle from afar.
    const pos = [], near = [], mid = [0, 1, 6, 6, 1, 7], far = mid.slice();
    for (let i = 0; i < 4; i++) pos.push(-1, i / 3, 0, 1, i / 3, 0);
    for (let i = 0; i < 3; i++) near.push(2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 2, 2 * i + 1, 2 * i + 3);
    for (let i = 1; i <= NEEDLES; i++) {
      const o = pos.length / 3;
      pos.push(-1, 0, i, 1, 0, i, -1, .16, i, 1, .16, i, -.92, .86, i, .92, .86, i, 0, 1, i, 0, 0, i, -1, .5, i, 1, .5, i);
      near.push(o, o + 1, o + 2, o + 2, o + 1, o + 3, o + 2, o + 3, o + 4, o + 4, o + 3, o + 5, o + 4, o + 5, o + 6);
      mid.push(o + 7, o + 9, o + 8, o + 8, o + 9, o + 6);
      far.push(o, o + 1, o + 6);
    }
    // Draw range for `n` needles in each shape.
    this.shape = [n => [0, 18 + 15 * n], n => [near.length, 6 + 6 * n], n => [near.length + mid.length, 6 + 3 * n]];
    const base = new T.Float32BufferAttribute(pos, 3), index = new T.Uint16BufferAttribute([...near, ...mid, ...far], 1);
    this.push = new Float32Array(4 * this.count); this.speed = new Float32Array(3 * this.count);
    this.shoots = s;
    this.chunks = [];
    this.group = new T.Group();
    this.of = new Uint8Array(this.count);
    for (let c = 0; c < k.a.count; c++) {
      const from = k.a.getX(c), n = k.a.getY(c), g = new T.InstancedBufferGeometry();
      const cut = a => new T.InstancedBufferAttribute(a.array.subarray(4 * from, 4 * (from + n)), 4, a.normalized);
      g.setAttribute('position', base); g.setAttribute('normal', base); g.setIndex(index);
      g.setAttribute('iShoot', cut(s.a)); g.setAttribute('iWay', cut(s.b)); g.setAttribute('iSky', cut(s.c)); g.setAttribute('iLamp', cut(s.d));
      const push = new T.InstancedBufferAttribute(this.push.subarray(4 * from, 4 * (from + n)), 4);
      push.setUsage(T.DynamicDrawUsage);
      g.setAttribute('iPush', push);
      g.instanceCount = n;
      g.boundingSphere = new T.Sphere(v3(k.b.getX(c), k.b.getY(c), k.b.getZ(c)), k.b.getW(c) + .05);
      const m = new T.Mesh(g, this.material);
      m.customDepthMaterial = this.depth;
      m.castShadow = m.receiveShadow = true;
      m.userData.pile = true;
      m.userData.range = [0, Infinity];
      m.onBeforeShadow = () => g.setDrawRange(...this.shape[2](this.shade.value));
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
    for (let i = 0; i < this.count; i++) list[at[a[4 * i]]++] = i;
    this.live = new Set();
    // Nothing near a shoot can happen before the hand and its branch have moved this far.
    this.due = new Float64Array(this.count); this.dueLimb = new Float64Array(n);
  }

  /** Move the shoots near the hand out of its way and let the others spring back. */
  part(dt, hush) {
    const { limbs, hand, shoots, push, speed, live, start, list, due, dueLimb } = this, a = shoots.a.array, b = shoots.b.array;
    const p = v3(), q = new T.Quaternion(), d = v3(), e = v3(), away = v3(), near = [], touched = new Set(), beside = new Set(), dirty = new Set();
    let moving = 0;
    const w = 2 * Math.PI * 4.2, damp = 2 * .16 * w + hush;
    for (let k = 0; k < limbs.n; k++) {
      const path = limbs.path[k] + hand.path;
      if (start[k] === start[k + 1] || path < dueLimb[k]) continue;
      // Skip branches whose foliage cannot reach the hand.
      limbs.point(k, .5, p);
      const reach = limbs.len[k] * .5 + .1;
      let next = Infinity;
      near.length = 0;
      for (let i = 0; i < hand.used; i++) { const g = gapTo(p, hand.a[i], hand.b[i], e) - reach - hand.r[i]; if (g < 0) near.push(i); else next = Math.min(next, g); }
      dueLimb[k] = path + next;
      if (!near.length) continue;
      for (let s = start[k]; s < start[k + 1]; s++) {
        const i = list[s];
        if (path < due[i]) { dueLimb[k] = Math.min(dueLimb[k], due[i]); continue; }
        const L = a[4 * i + 2] / 65535 * .2, t = a[4 * i + 1] / 65535;
        limbs.point(k, t, p);
        let far = next;
        const apart = p.distanceTo(hand.near) - hand.span - L - .035;
        for (const c of near) far = Math.min(far, c < hand.fingers && apart > 0 ? apart : gapTo(p, hand.a[c], hand.b[c], e) - hand.r[c] - L - .035);
        due[i] = path + Math.max(0, far);
        dueLimb[k] = Math.min(dueLimb[k], due[i]);
        if (far > 0) continue;
        limbs.point(k, t, p, q);
        d.set(b[4 * i], b[4 * i + 1], b[4 * i + 2]).divideScalar(32767).applyQuaternion(q);
        const o = 4 * i;
        let x = push[o], y = push[o + 1], z = push[o + 2], hit = false;
        for (const c of near) {
          const A = hand.a[c], B = hand.b[c], r = hand.r[c] + .0045;
          for (const u of [1, .55]) {
            const s2 = u * u;
            // Where this part of the shoot is now, kept at its own length.
            let tx = d.x * L + x, ty = d.y * L + y, tz = d.z * L + z;
            const l = L / (Math.hypot(tx, ty, tz) || 1);
            tx *= l; ty *= l; tz *= l;
            e.set(p.x + d.x * L * (u - s2) + tx * s2, p.y + d.y * L * (u - s2) + ty * s2, p.z + d.z * L * (u - s2) + tz * s2);
            const g = r - gapTo(e, A, B, away);
            if (g < -.03) continue;
            hit = true;
            if (g <= 0) continue;
            hand.felt[c] = 1;
            const f = Math.min(g, .02) / s2;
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

  /** Called before live frames and before stills: how many needles each part of the tree gets. */
  phase(still) {
    const { studio } = this, cam = studio.camera, u = this.uniforms, eye = v3().setFromMatrixPosition(cam.matrixWorld);
    u.pixel.value = 2 * Math.tan(cam.fov * Math.PI / 360) / (still ? studio.H : studio.main.height);
    u.detail.value = still ? .6 : .36 * this.quality;
    eye.applyMatrix4(this.group.matrixWorld.clone().invert());
    this.shade.value = SHADE_NEEDLES[u.pixel.value * eye.distanceTo(va.set(0, 1.4, 0)) > .0016 ? 1 : 0];
    this.triangles = 0;
    for (const { mesh, n } of this.chunks) {
      const b = mesh.geometry.boundingSphere, d = Math.max(.15, eye.distanceTo(b.center) - b.radius);
      const px = WIDTH / (u.pixel.value * d), many = Math.ceil(clamp(px * u.detail.value, .22, 1) * NEEDLES);
      const r = mesh.userData.range = this.shape[px > NEAR_PX ? 0 : px > FAR_PX ? 1 : 2](many);
      mesh.geometry.setDrawRange(...r);
      this.triangles += n * r[1] / 3;
    }
    const view = new T.Matrix4().multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse).multiply(this.group.matrixWorld), frustum = new T.Frustum().setFromProjectionMatrix(view);
    this.onPhase?.(frustum, ({ center, radius = 0 }) => u.pixel.value * Math.max(.15, eye.distanceTo(center) - radius));
  }
  dispose() { for (const { mesh } of this.chunks) mesh.geometry.dispose(); this.limbs.map.dispose(); }
}

// ---------------------------------------------------------------- shapes in several levels of detail

/** Several shapes in one geometry, finest first; `userData.range[i]` is the draw range of shape i. */
function stack(shapes) {
  const g = new T.BufferGeometry(), own = [...new Set(shapes.map(s => s.attributes.position))], idx = [], range = g.userData.range = [], from = new Map();
  let n = 0;
  for (const a of own) { from.set(a, n); n += a.count; }
  for (const k of ['position', 'normal']) {
    const out = new Float32Array(3 * n);
    for (const s of shapes) out.set(s.attributes[k].array, 3 * from.get(s.attributes.position));
    g.setAttribute(k, new T.BufferAttribute(out, 3));
  }
  for (const s of shapes) { range.push([idx.length, s.index.array.length]); for (const v of s.index.array) idx.push(v + from.get(s.attributes.position)); }
  g.setIndex(idx);
  return g;
}
/** The same vertices with fewer triangles: those that share a cell are merged. */
function coarser(g, cell) {
  const p = g.attributes.position, seen = new Map(), array = [], ix = g.index.array;
  const id = i => { const k = [p.getX(i), p.getY(i), p.getZ(i)].map(x => Math.round(x / cell)).join(); if (!seen.has(k)) seen.set(k, i); return seen.get(k); };
  for (let i = 0; i < ix.length; i += 3) { const a = id(ix[i]), b = id(ix[i + 1]), c = id(ix[i + 2]); if (a !== b && b !== c && a !== c) array.push(a, b, c); }
  return { attributes: g.attributes, index: { array } };
}
/** A ball, or a melon with ten lobes, of unit size; the same shapes as in the GLB. */
function globe(seg, rows, lobes) {
  const pos = [], nor = [], idx = [], at = (u, v) => {
    const a = u * 2 * Math.PI, b = (v - .5) * Math.PI;
    let r = Math.max(Math.cos(b), 0);
    if (lobes) { r **= .86; r *= 1 - .062 * (.5 - .5 * Math.cos(10 * a)) ** .7 * Math.min(1, r * 1.3); }
    return v3(r * Math.cos(a), Math.sin(b), r * Math.sin(a));
  };
  for (let j = 0; j <= rows; j++) for (let i = 0; i <= seg; i++) {
    const u = i / seg, v = clamp(j / rows, .02, .98);
    pos.push(...at(u, j / rows)); nor.push(...at(u, v + .01).sub(at(u, v - .01)).cross(at(u + .004, v).sub(at(u - .004, v))).normalize());
    if (i < seg && j < rows) { const a = j * (seg + 1) + i, c = a + seg + 1; idx.push(a, c, a + 1, a + 1, c, c + 1); }
  }
  return { attributes: { position: new T.Float32BufferAttribute(pos, 3), normal: new T.Float32BufferAttribute(nor, 3) }, index: { array: idx } };
}
/** Turned shape from (radius, height) pairs, bottom to top. */
const lathe = (seg, ...line) => new T.LatheGeometry(line.map(p => new T.Vector2(...p)), seg);
/** Pick a level: `foot` is the size of a pixel on the thing, `until` the largest foot for each level but the last. */
const levelOf = (foot, until) => { let i = 0; while (i < until.length && foot > until[i]) i++; return i; };

/** Copies of one shape in bands from bottom to top, so that what is out of the picture is skipped. */
function banded(count, bands, make, shape, sphere, until, { shadow = true } = {}) {
  return Array.from({ length: bands }, (_, b) => {
    const from = Math.round(count * b / bands), to = Math.round(count * (b + 1) / bands), g = new T.InstancedBufferGeometry(), { range } = shape.userData;
    for (const k of ['position', 'normal']) g.setAttribute(k, shape.attributes[k]);
    g.setIndex(shape.index);
    g.instanceCount = to - from;
    const box = new T.Box3();
    for (let i = from; i < to; i++) sphere(i, p => box.expandByPoint(p));
    g.boundingSphere = box.getBoundingSphere(new T.Sphere()); g.boundingSphere.radius += .1;
    const m = make(g, from, to), last = range.length - 1;
    m.castShadow = shadow;
    m.userData.pile = true;
    m.userData.level = 0;
    m.onBeforeShadow = () => g.setDrawRange(...range[last]);
    m.onAfterShadow = () => g.setDrawRange(...range[m.userData.level]);
    m.userData.look = foot => { m.userData.level = levelOf(foot(g.boundingSphere), until); g.setDrawRange(...range[m.userData.level]); };
    return m;
  });
}

// ---------------------------------------------------------------- ornaments

const KIND = { ball: 0, melon: 1, flake: 2, bell: 3, plaque: 4 };
const FINISH = [                                  // colour, metalness, roughness, clear coat
  [[.711, .434, .107], .92, .15, 0], [[.296, .233, .047], .72, .30, .25], [[.711, .674, .587], .9, .10, 0],
  [[.538, .155, .047], .9, .17, 0], [[.42, .006, .005], .25, .16, .85],
];

/** Everything that hangs: a weight on a short thread, held a little by the needles around it. */
class Hung {
  constructor(limbs, hand, { p, q, r }, lamps) {
    Object.assign(this, { limbs, hand });
    this.items = Array.from({ length: p.count }, (_, i) => {
      const rest = v3(p.getX(i), p.getY(i), p.getZ(i)), pivot = v3(r.getX(i), r.getY(i), r.getZ(i)), twig = q.getZ(i), place = q.getW(i);
      return {
        kind: q.getX(i), tone: q.getY(i), twig, place, r: p.getW(i), h: r.getW(i), rest, pivot, off: pivot.clone().sub(limbs.point(twig, place, v3())),
        l: pivot.distanceTo(rest), x: rest.clone(), v: v3(), top: pivot.clone(), m: new T.Matrix4(), q: new T.Quaternion(), spin: (i * 2.399) % 6.283,
        face: Math.atan2(rest.x, rest.z),
      };
    });
    for (const o of this.items) {
      o.round = o.kind === KIND.ball || o.kind === KIND.melon;
      o.near = this.items.filter(e => e !== o && e.rest.distanceTo(o.rest) < e.r + o.r + .07);
      o.lamps = lamps.map(l => [l, l.distanceTo(o.rest)]).sort((a, b) => a[1] - b[1]).slice(0, 3).map(l => l[0]);
    }
  }

  /** `pull(x, y, z, out)` is gravity plus inertia in the tree's frame. */
  update(dt, pull, hush) {
    const { limbs, hand } = this, f = v3(), e = v3(), was = v3(), steps = Math.max(1, Math.ceil(dt * 120)), h = dt / steps, slow = Math.exp(-h * (1.5 + hush));
    let moving = 0;
    for (const o of this.items) {
      was.copy(o.x);
      limbs.point(o.twig, o.place, o.top).add(o.off);
      pull(o.x.x, o.x.y, o.x.z, f);
      const near = [], bulk = o.round ? Math.min(o.r, o.h) : .012;
      for (let i = 0; i < hand.used; i++) if (gapTo(o.x, hand.a[i], hand.b[i], e) < hand.r[i] + o.r + .03) near.push(i);
      for (let s = 0; s < steps; s++) {
        // The needles hold it back a little.
        o.v.addScaledVector(f, h).addScaledVector(e.copy(o.x).sub(o.rest).sub(o.top).add(o.pivot), -30 * h).multiplyScalar(slow);
        const px = o.x.x, py = o.x.y, pz = o.x.z;
        o.x.addScaledVector(o.v, h);
        for (let it = 0; it < 3; it++) {
          for (const i of near) { const g = hand.r[i] + bulk + .001 - gapTo(o.x, hand.a[i], hand.b[i], e); if (g > 0) { o.x.addScaledVector(e, g); hand.felt[i] = 1; } }
          for (const b of o.near) {
            const need = b.round && o.round ? b.r + o.r : 0, g = need - e.copy(o.x).sub(b.x).length();
            if (g > 0) { e.normalize(); o.x.addScaledVector(e, g / 2); b.x.addScaledVector(e, -g / 2); }
          }
          const w = Math.hypot(o.x.x, o.x.z), core = .022 + (o.round ? o.r : .01);
          if (w < core) { o.x.x *= core / w; o.x.z *= core / w; }
          const l = e.copy(o.x).sub(o.top).length();
          if (l > o.l || l < o.l * .6) o.x.copy(o.top).addScaledVector(e, clamp(l, o.l * .6, o.l) / l);
        }
        o.v.set(o.x.x - px, o.x.y - py, o.x.z - pz).divideScalar(h).clampLength(0, 3);
      }
      moving = Math.max(moving, was.distanceTo(o.x));
      e.copy(o.top).sub(o.x);
      turnBetween(0, 1, 0, e.x, e.y, e.z, o.q);                    // it turns with the thread
      this.#matrix(o);
    }
    this.place();
    return moving;
  }

  #matrix(o) {
    const s = o.round ? [o.r, o.h, o.r] : o.kind === KIND.flake ? [o.r, o.r, o.r] : [1, 1, 1];
    const q = o.q.clone().multiply(new T.Quaternion().setFromAxisAngle(v3(0, 1, 0), o.kind === KIND.flake || o.kind === KIND.plaque ? o.face : o.spin));
    o.m.compose(o.x, q, v3(...s));
  }

  meshes(root, uniforms) {
    const out = [], take = name => { const m = root.getObjectByName(name); m.removeFromParent(); return m; };
    this.sets = [];
    const add = (shapes, until, list, mat, { local = null, shadow = true } = {}) => {
      const g = stack(shapes), m = new T.InstancedMesh(g, mat, list.length), { range } = g.userData, set = { m, list: list.slice(), local, until, level: 0, key: null };
      m.castShadow = shadow; m.receiveShadow = true;
      m.userData.pile = true;
      m.frustumCulled = false;                   // look() sorts out which ones are in the picture
      m.onBeforeShadow = () => { m.count = list.length; g.setDrawRange(...range[range.length - 1]); };
      m.onAfterShadow = () => { m.count = set.show; g.setDrawRange(...range[set.level]); };
      this.sets.push(set);
      out.push(m);
      return set;
    };
    const kinds = k => this.items.filter(o => o.kind === k), balls = kinds(KIND.ball), melons = kinds(KIND.melon);
    const shiny = adopt(new T.MeshPhysicalMaterial({ clearcoat: 1, clearcoatRoughness: .03, metalness: 1, roughness: .15 }), hook('tree-bauble', s => baubleShader(s, uniforms)));
    for (const [shapes, list] of [
      [[take('Ball').geometry, globe(32, 16), globe(16, 9)], balls], [[take('Melon').geometry, globe(60, 12, true), globe(30, 7, true)], melons],
    ]) {
      const set = add(shapes, [.0006, .0022], list, shiny), g = set.m.geometry, n = list.length;
      const lay = (name, k) => { const a = new T.InstancedBufferAttribute(new Float32Array(k * n), k); g.setAttribute(name, a); return a; };
      const tone = lay('iTone', 4), fin = lay('iFinish', 4), lamp = [0, 1, 2].map(i => lay('iLamp' + i, 3));
      set.fill = () => {
        set.list.forEach((o, i) => { const [c, metal, rough, coat] = FINISH[o.tone]; tone.setXYZW(i, ...c, o.spin); fin.setXYZW(i, metal, rough, coat, o.kind); lamp.forEach((a, k) => a.setXYZ(i, ...o.lamps[k])); });
        for (const a of [tone, fin, ...lamp]) a.needsUpdate = true;
      };
    }
    const metal = (m, glow) => adopt(m.clone(), hook('tree-metal-' + (glow ? 'glow' : 'plain'), s => goldShader(s, uniforms, glow)));
    const cap = take('Cap'), flake = take('Flake'), bell = take('Bell'), tongue = take('Clapper');
    // The cap sits where the ball is as wide as the cap.
    const loop = new T.TorusGeometry(.0038, .0006, 5, 10).translate(0, .0118, 0), lid = lathe(18, [.0092, .0004], [.0086, .0014], [.0086, .0056], [.0070, .0070], [.0022, .0074], [.0004, .0086]);
    add([cap.geometry, merge(lid, loop), lathe(8, [.0092, .0004], [.0086, .0056], [.0004, .0080])], [.0005, .0016], [...balls, ...melons], metal(cap.material, false), { shadow: false, local: o => {
      const c = o.kind === KIND.ball ? .0084 / o.r : (.0084 / o.r) ** (1 / .86);
      return new T.Matrix4().makeScale(1 / o.r, 1 / o.h, 1 / o.r).setPosition(0, Math.sqrt(1 - c * c) - .0008 / o.h, 0);
    } });
    add([flake.geometry, coarser(flake.geometry, .034), coarser(flake.geometry, .07)], [.0007, .002], kinds(KIND.flake), metal(flake.material, true));
    add([bell.geometry, coarser(bell.geometry, .003), coarser(bell.geometry, .007)], [.0007, .002], kinds(KIND.bell), metal(bell.material, true));
    add([tongue.geometry, coarser(tongue.geometry, .0036)], [.0007], kinds(KIND.bell), metal(tongue.material, false), { shadow: false });
    // The plaque keeps its own meshes.
    this.sign = new T.Group();
    this.sign.matrixAutoUpdate = false;
    this.board = this.items.find(o => o.kind === KIND.plaque);
    const face = take('PlaqueFace'), rim = take('PlaqueRim');
    face.material = adopt(T.MeshStandardMaterial.prototype.copy.call(new T.MeshPhysicalMaterial({ clearcoat: .25, clearcoatRoughness: .2 }), face.material));
    rim.material = metal(rim.material, true);
    for (const m of [face, rim]) { m.castShadow = m.receiveShadow = true; m.userData.pile = true; this.sign.add(m); }
    out.push(this.sign);
    for (const o of this.items) this.#matrix(o);
    for (const set of this.sets) { set.show = set.list.length; set.fill?.(); }
    this.place();
    return out;
  }

  place() {
    const m4 = new T.Matrix4();
    for (const { m, list, local } of this.sets) {
      list.forEach((o, i) => m.setMatrixAt(i, local ? m4.copy(o.m).multiply(local(o)) : o.m));
      m.instanceMatrix.needsUpdate = true;
    }
    this.sign.matrix.copy(this.board.m);
    this.sign.matrixWorldNeedsUpdate = true;
  }

  /** Before a frame: draw only what is in the picture, as finely as it can be seen. */
  look(frustum, footAt) {
    const ball = new T.Sphere();
    let sorted = false;
    for (const set of this.sets) {
      const { m, until } = set, seen = set.list.filter(o => frustum.intersectsSphere(ball.set(o.x, Math.max(o.r, o.h) + .04))), key = seen.map(o => this.items.indexOf(o)).sort((a, b) => a - b).join();
      if (key !== set.key) {
        set.key = key; set.show = seen.length;
        set.list = [...seen, ...set.list.filter(o => !seen.includes(o))];
        set.fill?.();
        sorted = true;
      }
      m.count = set.show;
      set.level = levelOf(Math.min(...seen.map(o => footAt(o.x)), 1), until);
      m.geometry.setDrawRange(...m.geometry.userData.range[set.level]);
    }
    if (sorted) this.place();
  }
}

/** Two shapes as one. */
function merge(a, b) {
  const join = k => new T.Float32BufferAttribute([...a.attributes[k].array, ...b.attributes[k].array], 3), n = a.attributes.position.count;
  return { attributes: { position: join('position'), normal: join('normal') }, index: { array: [...a.index.array, ...[...b.index.array].map(i => i + n)] } };
}

// A reflection in the tree sees dark needles inwards and the room outwards.
const MIRROR = `
  uniform vec3 stemAt, stemUp;
  ${NOISE}
  float roomIn(vec3 at, vec3 r, float seed, out vec3 leaves) {
    vec3 e = at - stemAt; e -= stemUp * dot(e, stemUp); e = normalize(e + 1e-5);
    float high = dot(r, stemUp), twig = cloud(r * vec3(5., 9., 5.) + seed * 7.), fine = cloud(r * vec3(38., 17., 38.) + seed * 3.);
    float open = smoothstep(-.42, .38, dot(r, e) - .38 * high * high + .06 + (twig - .5) * .55);
    open = clamp(open + (fine - .5) * 2.2 * open * (1. - open), 0., 1.);
    leaves = mix(vec3(.0015, .005, .002), vec3(.018, .046, .015), smoothstep(.3, .8, fine) * smoothstep(.15, .8, twig)) * (.5 + .8 * max(0., high + .3));
    return open;
  }`;

function baubleShader(s, uniforms) {
  Object.assign(s.uniforms, uniforms);
  s.vertexShader = 'attribute vec4 iTone, iFinish; attribute vec3 iLamp0, iLamp1, iLamp2; varying vec4 vTone, vFinish; varying vec3 vWorld, vOwn, vL0, vL1, vL2;\n' + s.vertexShader
    .replace('#include <begin_vertex>', `#include <begin_vertex>
      vTone = iTone; vFinish = iFinish; vOwn = position;
      vWorld = (modelMatrix * instanceMatrix * vec4(position, 1.)).xyz;
      vL0 = (modelMatrix * vec4(iLamp0, 1.)).xyz; vL1 = (modelMatrix * vec4(iLamp1, 1.)).xyz; vL2 = (modelMatrix * vec4(iLamp2, 1.)).xyz;`);
  s.fragmentShader = `varying vec4 vTone, vFinish; varying vec3 vWorld, vOwn, vL0, vL1, vL2;
    uniform float lampPower;
    ${MIRROR}
    // A small bright lamp seen in the mirror of the ball.
    float sparkle(vec3 at, vec3 r, vec3 lamp, float wide) {
      vec3 l = lamp - at; float t = dot(l, r); if (t < 0.) return 0.;
      float d2 = dot(l, l) - t * t, s2 = (.0045 + t * wide) * (.0045 + t * wide);
      return exp(-d2 / s2) * .0045 * .0045 / s2;
    }
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      float blotch = cloud(vOwn * 3.1 + vTone.w * 5.), speck = cloud(vOwn * 37. + vTone.w);
      diffuseColor.rgb = vTone.rgb * (.90 + .16 * blotch);`)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = clamp(vFinish.y + (blotch - .5) * .07 + .05 * smoothstep(.62, .9, speck), .05, 1.);')
    .replace('#include <metalnessmap_fragment>', 'float metalnessFactor = vFinish.x;')
    .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
      material.clearcoat = vFinish.z; material.clearcoatRoughness = .035 + .03 * blotch;`)
    .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
      {
        vec3 leaves, r = inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix), n = inverseTransformDirection(normal, viewMatrix), other;
        float open = roomIn(vWorld, r, vTone.w, leaves), rough = material.roughness, wide = rough * rough * .5;
        vec3 warm = vec3(1., .56, .2) * lampPower * 7.;
        radiance = mix(leaves, radiance, mix(open, smoothstep(-.4, .6, open), rough)) + warm * (sparkle(vWorld, r, vL0, wide) + sparkle(vWorld, r, vL1, wide) + sparkle(vWorld, r, vL2, wide));
        iblIrradiance *= .35 + .65 * roomIn(vWorld, n, vTone.w, other);
        #ifdef USE_CLEARCOAT
          clearcoatRadiance = mix(leaves, clearcoatRadiance, open) + warm * (sparkle(vWorld, r, vL0, .004) + sparkle(vWorld, r, vL1, .004) + sparkle(vWorld, r, vL2, .004));
        #endif
      }`);
}

function goldShader(s, uniforms, glow) {
  Object.assign(s.uniforms, uniforms);
  s.vertexShader = 'varying vec3 vWorld;\n' + s.vertexShader.replace('#include <begin_vertex>', `#include <begin_vertex>
    #ifdef USE_INSTANCING
      vWorld = (modelMatrix * instanceMatrix * vec4(position, 1.)).xyz;
    #else
      vWorld = (modelMatrix * vec4(position, 1.)).xyz;
    #endif`);
  s.fragmentShader = `varying vec3 vWorld;\n${MIRROR}\n` + s.fragmentShader
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nfloat worn = cloud(vWorld * 260.); roughnessFactor = clamp(roughnessFactor + (worn - .5) * .16, .08, 1.);')
    .replace('#include <emissivemap_fragment>', '#include <emissivemap_fragment>' + (glow ? '\ntotalEmissiveRadiance += vec3(1., .60, .20) * .16 * (.75 + .5 * worn);' : ''))
    .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
      {
        vec3 leaves, r = inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix);
        float open = roomIn(vWorld, r, 1., leaves);
        radiance = mix(leaves, radiance, mix(open, 1., .3));
      }`);
}

// ---------------------------------------------------------------- wood, wire and lamps

/** The branches themselves: one tube, drawn once per branch. `sky` is the open share at root and tip. */
function wood(limbs, sky) {
  const tube = (rings, sides) => {
    const pos = [], idx = [], w = sides + 1;
    for (let i = 0; i <= rings; i++) for (let k = 0; k <= sides; k++) { pos.push(k / sides, i / rings, 0); if (i < rings && k < sides) { const a = i * w + k; idx.push(a, a + w, a + 1, a + 1, a + w, a + w + 1); } }
    const position = new T.Float32BufferAttribute(pos, 3);
    return { attributes: { position, normal: position }, index: { array: idx } };
  };
  const own = new Float32Array(4 * limbs.n);
  for (let k = 0; k < limbs.n; k++) own.set([k, limbs.thick[0][k], limbs.thick[1][k], limbs.len[k]], 4 * k);
  const code = `
    attribute vec4 iLimb; attribute vec2 iOpen;
    ${LIMB}
    vec3 barkAt(vec3 code, out vec3 n) {
      float t = code.y, a = code.x * 6.2831853, shake; vec4 turn;
      vec3 c = limbAt(iLimb.x, t, turn, shake), A = limbRow(iLimb.x, 3).xyz, X = normalize(cross(A, vec3(.03, 1., .02))), Y = cross(X, A);
      n = spin(turn, X * cos(a) + Y * sin(a));
      return c + n * (mix(iLimb.y, iLimb.z, pow(t, .8)) + .0022 * exp(-t * iLimb.w / .012));
    }`;
  const bend = { bend: { value: limbs.map } };
  const m = adopt(new T.MeshStandardMaterial({ color: 0xffffff, roughness: .88 }), hook('tree-wood', s => {
    Object.assign(s.uniforms, bend);
    s.vertexShader = code + '\nvarying vec3 vWood; varying vec2 vPlace;\n' + s.vertexShader
      .replace('#include <beginnormal_vertex>', 'vec3 objectNormal, woodP = barkAt(position, objectNormal);')
      .replace('#include <begin_vertex>', 'vec3 transformed = woodP; vWood = vec3(position.x * 6., position.y * iLimb.w * 160., iLimb.x); vPlace = vec2(position.y, mix(iOpen.x, iOpen.y, position.y));');
    s.fragmentShader = 'varying vec3 vWood; varying vec2 vPlace;\n' + NOISE + s.fragmentShader
      .replace('#include <color_fragment>', `
        float ring = cloud(vWood * vec3(1., 1., 3.1)), scar = cloud(vWood * vec3(2.3, 3., 3.1) + 9.);
        diffuseColor.rgb = mix(vec3(.060, .036, .022), vec3(.082, .066, .028), smoothstep(.45, 1., vPlace.x)) * (.55 + .8 * ring) * (.8 + .4 * scar);`)
      .replace('#include <aomap_fragment>', `
        float air = pow(clamp(vPlace.y * 1.4, 0., 1.), .7);
        reflectedLight.indirectDiffuse *= air; reflectedLight.indirectSpecular *= air; reflectedLight.directDiffuse *= mix(.4 + .6 * air, 1., .6 * still);`);
  }));
  const d = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking }), p = v3();
  d.customProgramCacheKey = () => 'tree-wood-depth';
  d.onBeforeCompile = s => { Object.assign(s.uniforms, bend); s.vertexShader = code + '\n' + s.vertexShader.replace('#include <begin_vertex>', 'vec3 woodN, transformed = barkAt(position, woodN);'); };
  return banded(limbs.n, 8, (g, from, to) => {
    g.setAttribute('iLimb', new T.InstancedBufferAttribute(own.subarray(4 * from, 4 * to), 4));
    g.setAttribute('iOpen', new T.InstancedBufferAttribute(sky.subarray(2 * from, 2 * to), 2));
    const mesh = new T.Mesh(g, m);
    mesh.customDepthMaterial = d;
    mesh.receiveShadow = true;
    return mesh;
  }, stack([tube(8, 7), tube(5, 5), tube(3, 3)]), (k, add) => { for (const t of [0, .5, 1]) add(limbs.point(k, t, p)); }, [.0007, .0022]);
}

function wire(limbs, { p, q }, steps = 10) {
  const sides = 4, n = p.count / steps, pos = [], nor = [], a = [], b = [], idx = [];
  const at = i => v3(p.getX(i), p.getY(i), p.getZ(i));
  for (let k = 0; k < n; k++) {
    const from = pos.length / 3, u = v3(.3, .5, .8), w = v3(), t = v3();
    for (let j = 0; j < steps; j++) {
      const i = k * steps + j, c = at(i);
      t.copy(at(Math.min(i + 1, k * steps + steps - 1))).sub(at(Math.max(i - 1, k * steps))).normalize();
      u.addScaledVector(t, -u.dot(t)).normalize(); w.crossVectors(t, u);
      for (let s = 0; s < sides; s++) {
        const g = s / sides * Math.PI * 2, m = u.clone().multiplyScalar(Math.cos(g)).addScaledVector(w, Math.sin(g));
        nor.push(m.x, m.y, m.z); pos.push(c.x + m.x * .0011, c.y + m.y * .0011, c.z + m.z * .0011);
        a.push(q.getX(i), q.getY(i), q.getZ(i), q.getW(i)); b.push(p.getW(i));
      }
    }
    for (let j = 0; j < steps - 1; j++) for (let s = 0; s < sides; s++) {
      const e = from + j * sides, s1 = (s + 1) % sides;
      idx.push(e + s, e + s1, e + sides + s, e + sides + s, e + s1, e + sides + s1);
    }
  }
  const g = new T.BufferGeometry();
  g.setAttribute('position', new T.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new T.Float32BufferAttribute(nor, 3));
  g.setAttribute('aEnds', new T.Float32BufferAttribute(a, 4)); g.setAttribute('aBlend', new T.Float32BufferAttribute(b, 1));
  g.setIndex(idx);
  const m = new T.Mesh(g, adopt(new T.MeshStandardMaterial({ color: new T.Color(.006, .017, .009), roughness: .5 }), hook('tree-wire', s => {
    s.uniforms.bend = { value: limbs.map };
    s.vertexShader = `attribute vec4 aEnds; attribute float aBlend; ${LIMB}\n` + s.vertexShader.replace('#include <begin_vertex>', 'vec3 transformed = position + mix(limbShift(aEnds.x, aEnds.y), limbShift(aEnds.z, aEnds.w), aBlend);');
  })));
  m.receiveShadow = true;
  m.frustumCulled = false;
  m.userData.pile = true;
  m.userData.look = foot => { m.visible = foot({ center: v3(0, 1.3, 0), radius: .5 }) < .0022; };     // thinner than half a pixel
  return m;
}

function lampMeshes(limbs, bulb, socket, { p, q }, uniforms) {
  // From bottom to top, for the bands.
  const order = Array.from({ length: p.count }, (_, i) => i).sort((a, b) => p.getY(a) - p.getY(b)), sorted = a => new Float32Array(order.flatMap(i => [a.getX(i), a.getY(i), a.getZ(i), a.getW(i)])), at = sorted(p), point = sorted(q);
  const own = (g, from, to) => { g.setAttribute('iAt', new T.InstancedBufferAttribute(at.subarray(4 * from, 4 * to), 4)); g.setAttribute('iPoint', new T.InstancedBufferAttribute(point.subarray(4 * from, 4 * to), 4)); return g; };
  const sphere = (i, add) => add(v3(at[4 * i], at[4 * i + 1], at[4 * i + 2])), BANDS = 7;
  const head = `attribute vec4 iAt, iPoint; ${LIMB}
    mat3 lampTurn;
    vec3 lampAt(vec3 v, inout vec3 n) {
      vec4 turn; float shake; limbAt(iAt.w, iPoint.w, turn, shake);
      vec3 y = normalize(iPoint.xyz), x = normalize(cross(y, vec3(.31, .2, .93))), z = cross(x, y); mat3 m = mat3(x, y, z);
      n = spin(turn, m * n);
      lampTurn = mat3(spin(turn, x), spin(turn, y), spin(turn, z));
      vec3 c = limbRow(iAt.w, 4).xyz + iPoint.w * (limbRow(iAt.w, 5).xyz + iPoint.w * limbRow(iAt.w, 6).xyz);
      return c + limbShift(iAt.w, iPoint.w) + spin(turn, iAt.xyz - c + m * v);
    }`;
  // The veil of light round a small bright source, and a wide faint one round the star.
  const square = new T.BufferGeometry(), corner = new T.Float32BufferAttribute([-1, -1, 0, 1, -1, 0, -1, 1, 0, 1, 1, 0], 3);
  square.setAttribute('position', corner); square.setAttribute('normal', corner); square.setIndex([0, 1, 2, 2, 1, 3]); square.userData.range = [[0, 6]];
  const light = new T.ShaderMaterial({
    transparent: true, depthWrite: false, blending: T.AdditiveBlending, uniforms: { bend: { value: limbs.map }, ...uniforms },
    vertexShader: `varying vec2 vAt; ${head}
      void main() { vAt = position.xy; vec3 n = vec3(0., 1., 0.); vec4 c = viewMatrix * modelMatrix * vec4(lampAt(vec3(0., .008, 0.), n), 1.);
        c.xy += position.xy * .034; c.z += .006; gl_Position = projectionMatrix * c; }`,
    fragmentShader: `uniform float lampPower; varying vec2 vAt;
      void main() { float r = dot(vAt, vAt); if (r > 1.) discard; float f = 1. - r; gl_FragColor = vec4(vec3(1., .50, .15) * lampPower * (.34 * exp(-r * 22.) + .075 * f * f * f), 1.); }`,
  });
  const veil = banded(p.count, BANDS, (g, from, to) => new T.Mesh(own(g, from, to), light), square, sphere, [], { shadow: false });
  const shapes = [
    [bulb.geometry, lathe(10, [.0030, 0], [.0043, .0038], [.0046, .0066], [.0036, .0118], [.0016, .0154], [.0001, .0165]), lathe(6, [.0032, 0], [.0046, .0066], [.0001, .0165])],
    [socket.geometry, lathe(8, [.0001, -.0112], [.0030, -.0074], [.0034, -.0026], [.0037, -.0010], [.0030, .0012]), lathe(4, [.0001, -.0112], [.0034, -.0060], [.0032, .0012])],
  ];
  const solid = [bulb, socket].flatMap((_, i) => {
    const mat = i ? new T.MeshStandardMaterial({ color: new T.Color(.006, .022, .010), roughness: .42 }) : new T.MeshStandardMaterial({ color: new T.Color(.5, .4, .25), roughness: .12 });
    adopt(mat, hook(i ? 'tree-socket' : 'tree-bulb', s => {
      Object.assign(s.uniforms, { bend: { value: limbs.map } }, uniforms);
      s.vertexShader = head + '\nvarying vec3 vIn, vRay;\n' + s.vertexShader
        .replace('#include <beginnormal_vertex>', 'vec3 objectNormal = normal, lampP = lampAt(position, objectNormal);')
        .replace('#include <begin_vertex>', `vec3 transformed = lampP;
          vIn = position; vRay = transpose(lampTurn) * (lampP - transpose(mat3(modelMatrix)) * (cameraPosition - modelMatrix[ 3 ].xyz));`);
      // Tinted glass with a filament inside: brightest where the line of sight passes close to it.
      if (!i) s.fragmentShader = 'uniform float lampPower; varying vec3 vIn, vRay;\n' + s.fragmentShader.replace('#include <emissivemap_fragment>', `
        vec3 ray = normalize(vRay), hot = vec3(0., clamp(vIn.y - ray.y * dot(vIn.xz, ray.xz) / max(dot(ray.xz, ray.xz), .02), .0035, .0105), 0.) - vIn;
        float off = dot(hot, hot) - pow(dot(hot, ray), 2.);
        totalEmissiveRadiance = lampPower * (vec3(.85, .26, .035) + vec3(2.4, 1.15, .28) * exp(-off / 1.1e-5) + vec3(12., 7.6, 3.2) * exp(-off / 2.2e-6));`);
    }));
    return banded(p.count, BANDS, (g, from, to) => { const m = new T.Mesh(own(g, from, to), mat); m.receiveShadow = !!i; return m; }, stack(shapes[i]), sphere, [.0004, .0016], { shadow: false });
  });
  const star = new T.Mesh(square, new T.ShaderMaterial({
    transparent: true, depthWrite: false, blending: T.AdditiveBlending, uniforms,
    vertexShader: `varying vec2 vAt; void main() { vAt = position.xy; vec4 c = viewMatrix * modelMatrix * vec4(0., 2.44, 0., 1.); c.xy += position.xy * .3; c.z += .06; gl_Position = projectionMatrix * c; }`,
    fragmentShader: `uniform float lampPower; varying vec2 vAt; void main() { float f = max(0., 1. - dot(vAt, vAt)); gl_FragColor = vec4(vec3(1., .58, .2) * lampPower * .055 * f * f * f, 1.); }`,
  }));
  star.userData.pile = true;
  star.geometry.boundingSphere = new T.Sphere(v3(0, 2.44, 0), .4);
  return [...solid, ...veil, star];
}

// Bark of a young fir: smooth grey-brown skin over a redder ground, resin blisters, cross lines.
const bark = hook('tree-bark', s => {
  s.vertexShader = 'varying vec3 vBark;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvBark = position;');
  s.fragmentShader = `varying vec3 vBark;
    ${NOISE}
    float barkHigh(vec3 p) {
      float old = smoothstep(.022, .045, length(p.xz));
      vec3 q = vec3(p.x, p.y * .42, p.z);
      float skin = cloud(q * 520.) * .5 + cloud(q * 1300.) * .22, line = cloud(vec3(p.x * 160., p.y * 1500., p.z * 160.));
      float blister = smoothstep(.70, .86, cloud(vec3(p.x, p.y * .8, p.z) * 210. + 7.));
      float crack = smoothstep(.12, .0, abs(cloud(vec3(p.x, p.y * .22, p.z) * 240.) - .5)) * old;
      return skin * .5 + .35 * smoothstep(.55, .75, line) + blister * .9 - crack * 1.1;
    }
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      float high = barkHigh(vBark), patchy = cloud(vBark * vec3(60., 26., 60.));
      diffuseColor.rgb = mix(vec3(.046, .021, .011), vec3(.128, .088, .058), clamp(.18 + .62 * high + .5 * (patchy - .5), 0., 1.));`)
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = clamp(.78 + .16 * patchy - .12 * high, .4, 1.);')
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      {
        vec3 dx = -dFdx(vViewPosition), dy = -dFdy(vViewPosition), px = dFdx(vBark), py = dFdy(vBark);
        float fade = 1. - smoothstep(.0006, .0022, max(length(px), length(py)));
        float hx = (barkHigh(vBark + px) - high) * .00042 * fade, hy = (barkHigh(vBark + py) - high) * .00042 * fade;
        vec3 r1 = cross(dy, normal), r2 = cross(normal, dx); float det = dot(dx, r1);
        normal = normalize(abs(det) * normal - sign(det) * (hx * r1 + hy * r2));
      }`)
    .replace('#include <aomap_fragment>', `
      float shadeIn = mix(.42, .75, smoothstep(1.75, 2.2, vBark.y));
      reflectedLight.indirectDiffuse *= shadeIn; reflectedLight.indirectSpecular *= shadeIn * .7;`);
});

// ---------------------------------------------------------------- putting it together

function plant({ root, studio }) {
  const tab = {}, take = name => { const m = root.getObjectByName(name); m.removeFromParent(); return m; };
  for (const name of ['Twigs', 'Shoots', 'Chunks', 'Lamps', 'Wire', 'Hung']) tab[name] = Object.fromEntries(Object.entries(take(name).geometry.attributes).map(([k, a]) => [k.slice(1), a]));
  const limbs = new Limbs(tab.Twigs), hand = new Reach(), leaves = new Foliage(limbs, hand, tab, studio);
  const own = { stemAt: { value: v3() }, stemUp: { value: v3(0, 1, 0) }, lampPower: { value: 1 } };
  const { p, q } = tab.Lamps, bright = Array.from({ length: p.count }, (_, i) => v3(p.getX(i) + q.getX(i) * .008, p.getY(i) + q.getY(i) * .008, p.getZ(i) + q.getZ(i) * .008));
  const hung = new Hung(limbs, hand, tab.Hung, bright);

  // How much sky the wood sees: the mean of the shoots growing on it.
  const sky = new Float32Array(2 * limbs.n), n = new Float32Array(2 * limbs.n), a = tab.Shoots.a.array, c = tab.Shoots.c.array;
  for (let i = 0; i < leaves.count; i++) { const k = 2 * a[4 * i] + (a[4 * i + 1] > 32767 ? 1 : 0); sky[k] += c[4 * i] / 255; n[k]++; }
  for (let i = 0; i < sky.length; i++) sky[i] = n[i] ? sky[i] / n[i] : .03;

  const loose = new T.Group();
  loose.matrixAutoUpdate = false;
  loose.add(leaves.group, ...wood(limbs, sky), wire(limbs, tab.Wire), ...lampMeshes(limbs, take('Bulb'), take('Socket'), tab.Lamps, own), ...hung.meshes(root, own));
  leaves.onPhase = (frustum, foot) => { hung.look(frustum, at => foot({ center: at })); for (const m of loose.children) m.userData.look?.(foot); };

  // Contact shapes. The outline of the crown is only for stroking; for a grip the needles do
  // not count, so the outline opens round the branch the fingers pinch.
  const crown = root.getObjectByName('Crown'), open = crown.clone();
  crown.visible = open.visible = false;
  open.name = 'CrownOpen';
  open.geometry = pierce(crown.geometry, v3(...PINCH.at), .17);
  crown.parent.add(open);

  const hooks = new Map([[root.getObjectByName('Trunk'), bark]]);
  // The foot stands in the tree's shade but mirrors the floor in front of it, live and in the still alike.
  hooks.set(root.getObjectByName('Collar'), hook('tree-foot', s => {
    const maps = T.ShaderChunk.lights_fragment_maps.replace(/float open = [^;]*;/, 'float open = .45;');
    s.fragmentShader = s.fragmentShader.replace('#include <lights_fragment_maps>', maps);
  }));
  for (const name of ['Star', 'StarInner']) hooks.set(root.getObjectByName(name), hook('tree-metal-glow', s => goldShader(s, own, true)));
  loose.addEventListener('removed', () => { studio.sharp = null; });
  return {
    loose: [loose], piles: [leaves], hooks, limbs, hung, leaves, hand, bright,
    update(dt, play) { const busy = stir(this, dt, play, root, loose, own); hand.tell(play); frame(this, play, studio, loose); return busy; },
  };
}

/** Copy of a geometry without the triangles within `r` of a point. */
function pierce(g, at, r) {
  const out = g.clone(), p = g.attributes.position, ix = g.index.array, keep = [], a = v3();
  for (let i = 0; i < ix.length; i += 3) if ([0, 1, 2].every(k => a.fromBufferAttribute(p, ix[i + k]).distanceTo(at) > r)) keep.push(ix[i], ix[i + 1], ix[i + 2]);
  out.setIndex(keep);
  return out;
}

// The shared solver keeps a tall light thing on a wide foot trembling for ever. Here the
// foliage takes the swing out of it, and the last bit of rocking ends as a damped spring.
function steady(x, dt, play, root) {
  const { body } = play.item, up = v3(0, 1, 0);
  if (!x.feet) {
    // Twelve points of the foot will do; the solver looks at fourteen at most.
    const low = Math.min(...body.hull.map(p => p.y)), foot = body.hull.filter(p => p.y < low + 1e-4), at = i => i * Math.PI / 6;
    x.feet = Array.from({ length: 12 }, (_, i) => foot.reduce((a, b) => (b.x - a.x) * Math.cos(at(i)) + (b.z - a.z) * Math.sin(at(i)) > 0 ? b : a));
    body.hull = [...new Set(x.feet), ...body.hull.filter(p => p.y > low + .004)];
  }
  if (body.hold || play.rising || x.stand && !body.x.equals(x.stand.x)) { x.stand = null; return; }
  if (!x.stand) {
    if (body.asleep || !body.landed) return;
    const k = Math.exp(-dt * 2.5);
    body.v.multiplyScalar(k); body.w.multiplyScalar(k);
    const lean = up.clone().applyQuaternion(body.q);
    if (lean.y < .9993 || body.v.length() > .35 || body.w.length() > .35) return;
    const q = new T.Quaternion().setFromUnitVectors(lean, up).multiply(body.q), base = body.com.clone().applyQuaternion(body.q).negate().add(body.x);
    x.stand = { q, base, a: v3().crossVectors(up, lean), w: body.w.clone().setY(0), v: body.v.clone().sub(v3().crossVectors(body.w, body.com)).setY(0), x: null };
    body.asleep = true; body.v.set(0, 0, 0); body.w.set(0, 0, 0);
  }
  const s = x.stand, f = 13, n = 4, h = dt / n;
  for (let i = 0; i < n; i++) { s.w.addScaledVector(s.a, -f * f * h).multiplyScalar(1 / (1 + 2 * f * h)); s.a.addScaledVector(s.w, h); }
  s.v.multiplyScalar(Math.exp(-dt * 14)); s.base.addScaledVector(s.v, dt);
  const rest = s.a.length() < 2e-5 && s.w.length() < 1e-3, a = rest ? 0 : s.a.length();
  body.q.setFromAxisAngle(a > 1e-9 ? s.a.clone().normalize() : up, a).multiply(s.q);
  body.x.copy(body.com).applyQuaternion(body.q).add(s.base);
  body.x.y -= body.lowest();
  body.matrix(play.world); root.matrix.copy(play.world); root.updateMatrixWorld(true);
  s.x = body.x.clone();
  if (rest) x.stand = null;
}

// The lens is sharp on the hand or on the foliage, not on the trunk behind it. Where the floor
// round the tree is in the picture, the shadow maps take in the whole tree.
function frame(x, play, studio, loose) {
  const { focus, camera: cam } = studio, own = x.view ??= { at: v3(), set: v3(NaN), reach: 0, wide: NaN }, eye = cam.position, way = cam.getWorldDirection(v3());
  if (!focus.equals(own.set)) own.at.copy(focus);
  if (studio.reach !== own.wide) own.reach = studio.reach;
  const inv = play.world.clone().invert(), o = eye.clone().applyMatrix4(inv), d = way.clone().transformDirection(inv), dist = eye.distanceTo(own.at), hit = x.bvh.full.ray(o.x, o.y, o.z, d.x, d.y, d.z);
  const depth = play.mode === 'touch' || play.state !== 'free' ? play.pos.clone().sub(eye).dot(way) : hit < dist ? hit + .3 * (dist - hit) : dist;
  studio.sharp = eye.clone().addScaledVector(way, clamp(depth, .5 * dist, 1.3 * dist));
  const down = Math.asin(clamp(-way.y, -1, 1)) + cam.fov * Math.PI / 360, floor = down > .02 ? eye.y / Math.tan(down) : 99, low = smoothstep(dist + 2.6 - floor, 0, 1.2);
  const base = v3(0, 1.1, 0).applyMatrix4(play.world);
  focus.copy(own.at).lerp(base, low); own.set.copy(focus);
  studio.reach = own.wide = Math.max(own.reach, own.reach + (1.75 - own.reach) * low);

  // One warm lamp stands for the few nearest the hand.
  const { practical } = studio, p = x.hand.mid, at = v3(), q = v3();
  let sum = 0, near = 0;
  for (const l of x.bright) { const r = l.distanceToSquared(p), w = 1 / (r + .002) ** 2; at.addScaledVector(l, w); sum += w; near += 1 / (r + .006); }
  practical.color.setRGB(1, .55, .2);
  practical.distance = .7;
  practical.position.copy(at.divideScalar(sum)).addScaledVector(q.copy(at).setY(0).normalize(), .02).applyMatrix4(loose.matrixWorld);
  practical.intensity = Math.min(.05, near * 6e-5);
}

const SOLID = ['Trunk', 'Collar'], FULL = ['Trunk', 'Collar', 'Star', 'StarInner', 'Crown'];

// One step of everything that moves. Returns true while anything visible still does, and
// always false once hand and tree have stood still for SETTLE seconds.
function stir(x, dt, play, root, loose, own) {
  const { item } = play, { body } = item, { limbs, hand, leaves, hung } = x;
  const now = x.now ??= { v: v3(), w: v3(), lin: v3(), ang: v3(), world: new T.Matrix4(), rest: 0 };
  if (dt > 0) steady(x, dt, play, root);
  // The hand meets wood when it grips and foliage when it strokes.
  x.bvh ??= { solid: bvhOf(root, m => SOLID.includes(m.name)), full: bvhOf(root, m => FULL.includes(m.name)) };
  item.contact.bvh = play.mode === 'touch' ? x.bvh.full : x.bvh.solid;
  item.bvh = x.bvh.full;

  let moved = hand.update(play, play.world.clone().invert(), dt);
  for (let i = 0; i < 16; i++) moved = Math.max(moved, Math.abs(play.world.elements[i] - now.world.elements[i]));
  now.world.copy(play.world);
  loose.matrix.copy(play.world); loose.updateMatrixWorld(true);
  own.stemAt.value.setFromMatrixPosition(play.world); own.stemUp.value.set(0, 1, 0).transformDirection(play.world);
  if (!(dt > 0)) return false;
  now.rest = moved > 3e-5 ? 0 : now.rest + dt;
  if (now.rest > SETTLE) return false;
  const hush = 18 * smoothstep(now.rest, .08, .6);
  for (let i = 0; i < CAPS; i++) hand.felt[i] *= Math.exp(-dt * 12);

  // Acceleration of the tree, smoothed, and gravity, both in its own frame.
  const inv = body.q.clone().conjugate(), v = body.asleep ? v3() : body.v.clone(), w = body.asleep ? v3() : body.w.clone(), k = 1 - Math.exp(-dt * 45);
  now.lin.lerp(v3().copy(v).sub(now.v).divideScalar(dt).clampLength(0, 45), k); now.ang.lerp(v3().copy(w).sub(now.w).divideScalar(dt).clampLength(0, 90), k);
  now.v.copy(v); now.w.copy(w);
  const lin = now.lin.clone().applyQuaternion(inv), ang = now.ang.clone().applyQuaternion(inv), rate = w.applyQuaternion(inv), g = v3(0, -9.81, 0).applyQuaternion(inv), { com } = body, r = v3(), t = v3();
  const pull = (px, py, pz, out) => {
    r.set(px - com.x, py - com.y, pz - com.z);
    out.copy(g).sub(lin).sub(t.crossVectors(ang, r));
    t.crossVectors(rate, r);
    return out.sub(r.crossVectors(rate, t));
  };
  // The branch between two fingers goes where they go, and bends under the weight of the tree.
  const held = play.grip?.g.mode === 'pinch' && (play.state === 'hold' || play.state === 'reach' && play.t > .5), pinched = play.grip?.g.mode === 'pinch' ? PINCH.twig : -1;
  // Steps of one length: how far a branch gives way must not depend on how long the frame took.
  const steps = Math.max(1, Math.round(dt * 120)), h = dt / steps;
  for (let i = 0; i < steps; i++) { limbs.swing(h, (px, py, pz, out) => { pull(px, py, pz, out); out.y += 9.81; }, hush); shove(limbs, hand, h, pinched); }
  if (held) limbs.pin(PINCH.twig, PINCH.place, v3(...PINCH.at).add(play.tug?.to ?? v3()), dt);
  const most = Math.max(limbs.shape(), leaves.part(dt, hush), hung.update(dt, pull, hush));
  leaves.uniforms.clock.value = (leaves.uniforms.clock.value + dt) % 1000;
  let shaking = 0;
  for (let i = 0; i < limbs.n; i++) shaking = Math.max(shaking, limbs.shake[i]);
  return most > 5e-5 || shaking > .003;
}

// ---------------------------------------------------------------- how to take hold of it

export default {
  key: 'tree', name: '主圣诞树', url: 'assets/objects/tree.glb',
  tips: {
    hold: '手伸进枝叶握住树干，一只手把整棵两米六的树提离地面，滚轮拉近能看清手',
    pinch: '两根手指捏住一根枝梢，整棵树被拎起来，会歪、会晃',
    touch: '拂过枝叶，针叶和小枝顺着手弯下去，松开就弹回来，彩球跟着抖',
  },
  mass: 5, scale: 1.1, snap: .07, hz: .85, damp: .2, pull: 7, speed: 1.7, liftTime: 1.35, lift: .32,
  view: { yaw: -.02, pitch: .15, dist: 1.42, target: [0, 1.96, 0] },
  // Far enough back that the foot of the tree and its shadow stay clear of the words at the bottom.
  lifted: { yaw: -.14, pitch: .075, dist: 8.7, target: [0, 1.24, 0] },
  thumb: { yaw: -.25, pitch: .06, room: 1.05 },
  slide: [[-.16, -1.35, -.16], [.16, .4, .16]],
  body: { com: [0, .85, 0], upright: 4, friction: .6, bounce: .12 },
  collide: m => SOLID.includes(m.name),
  soft: { touch: -.02, press: -.05, grip: 0 },
  stroke: { smooth: .07, tilt: 12 },
  grips: [
    wrapAt({ at: GRIP, axis: [0, 1, 0], palm: [0, 0, 1], radius: .018, thumb: [-63, 0, -30, -8, 4], approach: [1, 0, .12], hover: .15 }),
    // Thumb on top, index finger below, the hand coming in from outside with the forearm up.
    pinchAt({
      at: PINCH.at, axis: [0, -1, 0], dir: [-.385, -.331, -.861], width: .008, hz: .16, damp: .1,
      bars: [[[.0596, 1.9525, .1405], [.0879, 1.9661, .1928], .0032]],
      gather: { base: PINCH.at, axis: [0, 0, 1], height: 0, squeeze: 0, stretch: .065 },
    }),
  ],
  finish(m) {
    if (m.name === 'Copper') { m.roughness = .26; m.envMapIntensity = .9; }
    if (m.name === 'StarGold' || m.name === 'Champagne') { m.roughness = .24; m.metalness = .9; }
  },
  build: plant,
};
