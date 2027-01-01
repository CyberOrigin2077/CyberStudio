// 皮扶手椅: a chestnut leather club chair with a fur throw over its back and a woven runner on the
// seat, picked up whole. +Z is its front.
//
// The leather is one mesh on one flat sheet: its texture holds the folds the model is too coarse
// for, and where it is worn, creased or hidden from the light. The grain is added on top here.
// The runner is cloth: it swings, can be pulled up by a corner, and falls back into its folds.
import * as T from '../../vendor/three/three.module.js';
import { Bvh } from '../bvh.js';
import { CAPS, Pile, softDepth, softHook } from '../fur.js';
import { clawAt, pinchAt, wrapAt } from '../grips.js';
import { NOISE } from '../kit/noise.js';
import { hook, shared } from '../studio.js';

const { clamp, damp, lerp, smoothstep } = T.MathUtils;
const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z), ONE = v3(1, 1, 1);

// ---------------------------------------------------------------- leather

const GRAIN = .096;                              // metres one tile of the grain covers, see tools/export/leather-chair.py
const SINKS = 'sunken(position, normal)', SHOVED = 'shoved(position)';

// Padding gives way under the fingers: it lies on each of them as far as that sits in it, and eases out around.
const HOLLOW = `
  uniform vec4 linkA[${CAPS}], linkB[${CAPS}], around; uniform float yielding;
  vec3 nearest(int i, vec3 p) { vec3 a = linkA[i].xyz, d = linkB[i].xyz - a; return a + d * clamp(dot(p - a, d) / max(dot(d, d), 1e-8), 0., 1.); }
  /** How far the surface at p gives way against its normal; \`tilt\` is the slope that makes. */
  float hollow(vec3 p, vec3 n, out vec3 tilt) {
    tilt = vec3(0.);
    if (yielding <= 0. || distance(p, around.xyz) > around.w + .05) return 0.;
    const float W = .015;
    float sum = 0.;
    for (int i = 0; i < ${CAPS}; i++) {
      vec3 v = nearest(i, p) - p;
      float r = linkA[i].w, h = dot(v, n), sink = r + .0008 - h;
      if (r <= 0. || sink <= 0. || sink > .022) continue;                // deeper than that it is on the far side
      vec3 side = v - n * h;
      float l = length(side), edge = sqrt(W * W + 2. * sink * r) - W;
      vec2 s = 100. * (l < edge ? vec2(sink - l * l / (2. * r), l / r) : (sink - edge * edge / (2. * r)) * exp((edge - l) / W) * vec2(1., 1. / W));
      float k = pow(s.x, 5.);
      sum += k * s.x; tilt += k * s.y * side / max(l, 1e-5);
    }
    if (sum < 1e-10) { tilt = vec3(0.); return 0.; }
    float s = pow(sum, 1. / 6.);                                         // a smooth maximum over the fingers
    tilt *= .01 * yielding / pow(s, 5.);
    return s * .01 * yielding;
  }
  vec3 sunken(vec3 p, vec3 n) { vec3 tilt; return p - n * hollow(p, n, tilt); }
  // Cord is too stiff for that and only makes room.
  vec3 shoved(vec3 p) {
    if (distance(p, around.xyz) < around.w) for (int i = 0; i < ${CAPS}; i++) {
      vec3 v = p - nearest(i, p); float l = length(v);
      if (linkA[i].w > 0.) p += v / max(l, 1e-5) * max(0., linkA[i].w + .0025 - l);
    }
    return p;
  }`;
const pressed = ({ capA, capB, handBall }) => ({ linkA: capA, linkB: capB, around: handBall, yielding: { value: 1 } });

/** Shadow-pass material for what sinks in, so that it does not lie in its own shadow. `to`: where a vertex goes. */
function hollowDepth(press, to, declare = '') {
  const m = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking });
  m.customProgramCacheKey = () => 'chair-depth' + to;
  m.onBeforeCompile = s => {
    Object.assign(s.uniforms, press);
    s.vertexShader = `${declare} ${HOLLOW}\n` + s.vertexShader.replace('#include <begin_vertex>', `vec3 transformed = ${to};`);
  };
  return m;
}

/** `folds` and `marks` are the sheet's own textures, `grain` wraps, `sheet` is the width of the sheet in metres. `to`: where a vertex goes. */
const leather = ({ folds, marks, grain, sheet, press }, to) => hook('chair-leather' + to, s => {
  Object.assign(s.uniforms, press, { foldMap: { value: folds }, markMap: { value: marks }, grainMap: { value: grain }, sheet: { value: sheet } });
  s.vertexShader = `varying vec3 vSpot, vOut;
    ${HOLLOW}\n` + s.vertexShader.replace('#include <begin_vertex>', `vec3 transformed = ${to}; vSpot = position; vOut = normal;`);
  s.fragmentShader = `varying vec3 vSpot, vOut; uniform sampler2D foldMap, markMap, grainMap; uniform float sheet; uniform mat3 normalMatrix;
    vec2 fold, pebble; vec3 mark, tilt; float pit, fine, crease;
    ${HOLLOW}
    ${NOISE}\n` + s.fragmentShader
    .replace('#include <map_fragment>', '')
    .replace('#include <color_fragment>', `
      vec2 at = vNormalMapUv * sheet;
      vec3 f = texture2D(foldMap, vNormalMapUv).xyz;
      mark = texture2D(markMap, vNormalMapUv).rgb;                       // open to the light, worn, creased
      fold = (f.xy * 2. - 1.) * .9; crease = f.z;
      // Two tilings of the grain take turns, so that neither is seen to repeat.
      float turn = smoothstep(.42, .58, cloud(vSpot * 21.));
      vec3 g = mix(texture2D(grainMap, at / ${GRAIN.toFixed(4)}).xyz, texture2D(grainMap, at.yx / ${(GRAIN * 1.23).toFixed(4)} + .37).yxz, turn);
      float foot = length(fwidth(at));
      fine = 1. - smoothstep(.0003, .0016, foot);
      // Pressed in, it is squeezed together: the grain stands out and fine creases come up.
      tilt = vec3(0.);
      float squeeze = ${to === SINKS ? 'smoothstep(0., .006, hollow(vSpot, normalize(vOut), tilt))' : '0.'};
      pebble = (g.xy * 2. - 1.) * mix(1.15, .62, mark.g) * (1. + .5 * crease + .6 * squeeze) + (texture2D(grainMap, at.yx / ${(GRAIN * 3.1).toFixed(4)}).yx * 2. - 1.) * .9 * squeeze;
      pit = 1. - g.z;
      float broad = smoothstep(.12, .88, cloud(vSpot * 6.) * .55 + cloud(vSpot * 17.) * .30 + cloud(vSpot * 45.) * .15), spots = cloud(vSpot * 70.);
      float rub = clamp(mark.g * (.75 + .6 * (broad - .5)) + .10 * (spots - .5), 0., 1.);
      vec3 tone = mix(vec3(.062, .0140, .0066), vec3(.126, .0325, .0146), broad);        // dyed by hand: cloudy
      tone = mix(tone, vec3(.190, .062, .028), rub * .75);
      tone *= mix(1., .55, crease * .8) * mix(.34, 1., smoothstep(.15, .85, mark.r));
      tone *= 1. - .34 * pit * mix(.6, 1., fine);                        // wax and dirt stay in the grain
      diffuseColor.rgb = tone;`)
    .replace('#include <roughnessmap_fragment>', `
      float roughnessFactor = mix(.50, .37, rub) + .16 * crease + .14 * (1. - mark.r) + .10 * (broad - .5) + .10 * pit;
      roughnessFactor = sqrt(roughnessFactor * roughnessFactor + .035 * (1. - fine) * mix(1., .4, rub));`)
    .replace('#include <normal_fragment_maps>', `
      vec3 lean = normalMatrix * tilt, smoothSkin = normalize(normalize(tbn * vec3(fold * normalScale, 1.)) + lean);
      normal = normalize(normalize(tbn * vec3((fold + pebble) * normalScale, 1.)) + lean);`)
    // Down in a seam or a fold the skin sees more leather, not the lights.
    .replace('#include <aomap_fragment>', `
      vec3 sees = vec3(1., .93, .85) * (smoothstep(.10, .80, mark.r) * (1. - .55 * crease) * (1. - .35 * pit * fine));     // through a coat of amber wax
      reflectedLight.indirectSpecular *= sees;
      #ifdef USE_CLEARCOAT
        clearcoatSpecularIndirect *= sees;
      #endif`)
    .replace('#include <clearcoat_normal_fragment_begin>', `
      #ifdef USE_CLEARCOAT
        vec3 clearcoatNormal = normalize(mix(smoothSkin, normal, .7));
      #endif`);
});

/** Oiled walnut: long pores and darker years, running up each foot. */
const walnut = hook('chair-walnut', s => {
  s.vertexShader = 'varying vec3 vSpot;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvSpot = position;');
  s.fragmentShader = `varying vec3 vSpot; float vein;
    ${NOISE}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      vec3 w = vSpot + .010 * vec3(cloud(vSpot * vec3(22., 9., 22.)), 0., cloud(vSpot * vec3(22., 9., 22.) + 7.));
      float ring = length(w.xz + vec2(.05, .02)) * 170., years = fract(ring); years = smoothstep(0., .75, years) * (1. - smoothstep(.86, 1., years));
      float streak = cloud(w * vec3(420., 14., 420.)), pores = cloud(w * vec3(1300., 60., 1300.));
      vein = smoothstep(.66, .84, pores) * (.45 + .55 * years);
      diffuseColor.rgb = mix(vec3(.080, .0275, .0118), vec3(.031, .0094, .0042), years * .55 + .45 * streak) * (1. - .35 * vein) * (.7 + .45 * smoothstep(.002, .010, vSpot.y));`)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = .36 + .22 * vein;');
});

/** The dust cover underneath: felted black cloth with a faint quilted print. */
const cambric = hook('chair-cambric', s => {
  s.vertexShader = 'varying vec3 vSpot;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvSpot = position;');
  s.fragmentShader = `varying vec3 vSpot;
    ${NOISE}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      vec2 q = abs(fract(vSpot.xz / .0024) - .5); float far = smoothstep(.0008, .0024, length(fwidth(vSpot.xz)));
      diffuseColor.rgb *= mix(.55 + 1.3 * smoothstep(.25, .1, max(q.x, q.y)), .9, far) * (.75 + .5 * cloud(vSpot * vec3(60., 1., 240.)));`);
});

// ---------------------------------------------------------------- the back of the throw

// Soft cloth gives way against its own normal. This side faces the chair: it has to go where the face goes, or it comes out through it.
const inside = source => source.replace('softN = normal', 'softN = -normal').replace('objectNormal = softN', 'objectNormal = -softN');
const lined = press => hook('chair-lined', s => { softHook(press)(s); s.vertexShader = inside(s.vertexShader); });
function linedDepth(press) {
  const m = softDepth(press), { onBeforeCompile } = m;
  m.customProgramCacheKey = () => 'chair-lined-depth';
  m.onBeforeCompile = s => { onBeforeCompile(s); s.vertexShader = inside(s.vertexShader); };
  return m;
}

// ---------------------------------------------------------------- the hair

const RIDGE = [.898, -.2393];                    // height and depth of the line where the throw goes over the head roll
const LOCK = .015, SLIM = .42;                   // how wide a lock of hair is, in metres, and its width as a share of its length

/**
 * Long hair hangs together in locks. Gives every strand the way to the middle of its own (`iLock.xyz`, in
 * units of 3 LOCK) and a number they all share. Middles are strands themselves, picked so that no two are close.
 */
function intoLocks(strands) {
  const cell = LOCK / 1.8, R = 3, { min, max } = strands.reduce((b, g) => b.union(g.boundingBox), new T.Box3());
  const [nx, ny, nz] = ['x', 'y', 'z'].map(k => Math.ceil((max[k] - min[k]) / cell) + 2 * R + 1);
  const mid = [0, 0, 0], near = new Array(nx * ny * nz);           // the middles, and for every cell of a grid which of them are near
  const home = (p, i) => Math.floor((p[i] - min.x) / cell) + R + nx * (Math.floor((p[i + 1] - min.y) / cell) + R + ny * (Math.floor((p[i + 2] - min.z) / cell) + R));
  // The middle closest to strand i of a cluster, if within `most`; along the way the hair lies, distances count for less.
  const find = (p, c, i, most) => {
    const cx = c[i] / 32767, cy = c[i + 1] / 32767, cz = c[i + 2] / 32767;
    let best = 0;
    for (const m of near[home(p, i)] ?? []) {
      const a = mid[m] - p[i], b = mid[m + 1] - p[i + 1], d = mid[m + 2] - p[i + 2], l = a * cx + b * cy + d * cz, q = a * a + b * b + d * d - (1 - SLIM * SLIM) * l * l;
      if (q < most) { most = q; best = m; }
    }
    return best;
  };
  for (const { attributes: { iPos: { array: p }, iComb: { array: c } } } of strands) for (let i = 0; i < p.length; i += 15) {
    if (find(p, c, i, LOCK * LOCK)) continue;
    const at = home(p, i), m = mid.push(p[i], p[i + 1], p[i + 2]) - 3;
    for (let x = -R; x <= R; x++) for (let y = -R; y <= R; y++) for (let z = -R; z <= R; z++) (near[at + x + nx * (y + ny * z)] ??= []).push(m);
  }
  for (const g of strands) {
    const { iPos: { array: p }, iComb: { array: c } } = g.attributes, out = new Int16Array(p.length / 3 * 4);
    for (let i = 0, o = 0; i < p.length; i += 3, o += 4) {
      const m = find(p, c, i, 1);
      for (let k = 0; k < 3; k++) out[o + k] = m ? clamp((mid[m + k] - p[i + k]) / (3 * LOCK), -1, 1) * 32767 : 0;
      out[o + 3] = (m * 2654435 % 1000 / 500 - 1) * 32767;
    }
    g.setAttribute('iLock', new T.InstancedBufferAttribute(out, 4, true));
  }
}

/** Vertex shader of a plain pile, turned into long hair that has been lain on. */
const groomed = source => 'attribute vec4 iLock; vec3 lock;\n' + source
  // The tips of a lock come together, and each lock lies a little its own way.
  .replace('pos += sway * len * t * t;', `
    lock = iLock.xyz * 3.; lock -= N * dot(lock, N); lock -= C * dot(lock, C) * .7;
    pos += sway * len * t * t + lock * (${LOCK} * .7 * t * t * (1. - vPress));`)
  .replace('clothN * 1.15', '(clothN - lock * .5 * (1. - vPress)) * 1.15')
  // However it is stroked, it keeps hanging over the front hem: nothing else covers the edge there.
  .replace('clamp(touch.a, 0., 1.)', 'clamp(touch.a, 0., 1.) * (1. - .7 * smoothstep(.240, .285, iPos.z))')
  // It falls to both sides of the ridge, but does not part there as if along a ruler: tufts lie across, and stand up a little.
  .replace('vec2 way = vec2(cos(a), sin(a));', `
    float off = iPos.z - ${RIDGE[1]}, crest = iPos.y > .85 ? exp(-off * off / .0005) : 0.;
    float line = .012 * sin(iPos.x * 47. + 1.) + .008 * sin(iPos.x * 113.) + .036 * (iRnd.w - .5);
    a += iLock.w * .35;
    if (crest > 0.) a += (iRnd.x > .5 ? 3.14 : -3.14) * smoothstep(-.009, .009, off > 0. ? line - off : off - line);
    vec2 way = vec2(cos(a), sin(a));`)
  .replace('mix(1. - lean * (.75 + .5 * iRnd.z), .07, vPress)', 'mix(1. - lean * (.75 + .5 * iRnd.z) * (1. - .45 * crest), .07, vPress)')
  // Hair lying across the light is brighter than hair pointing at it, which is what shows where a hand has been.
  .replace('mix(LIVE_GAIN, 1., still);', `mix(LIVE_GAIN, 1., still);
    float into = dot(normalize((modelViewMatrix * vec4(strandDir, 0.)).xyz), directionalLights[0].direction);
    vLight *= .58 + .55 * sqrt(max(0., 1. - into * into));
    // White hair hands light on from strand to strand: the bright side is less bright for it, and the dark one less dark and not so blue.
    float lum = dot(vLight, vec3(.3, .6, .1));
    vLight = mix(vec3(lum) * vec3(1.02, 1., .97), vLight, clamp(lum, .25, 1.)) * (mix(2.4, 2.1, still) / (1. + 1.35 * lum)) * (1. + .08 * iLock.w);`);

// ---------------------------------------------------------------- the weave

// One texel is one stitch. In the tapestry every flower is drawn out along the cloth.
const STITCH = [.00090, .00066], WIDE = .206, LONG = .4950, NU = Math.round(WIDE / STITCH[0]), NV = Math.round(LONG / STITCH[1]);
const YARN = { ground: [198, 181, 151], dark: [60, 41, 30], brown: [116, 90, 66], cream: [232, 223, 203] };
const REVERSE = { ground: [112, 89, 67], dark: [198, 181, 151], brown: [166, 146, 117], cream: [78, 57, 42] };

/** Which yarn lies on top, `x` metres from the middle of the cloth and `y` from its hem. */
const motif = (() => {
  const X = .0002012, Y = .000440;               // metres per pixel of the scene's 1024-pixel tapestry; there Y is .000537, but long fur hides more of the cloth and would cover the second flower
  // One quarter of a flower: strokes from a to b and half their width.
  const strokes = [
    [0, 0, 137, 0, 1.25], [0, 0, 0, 137, 1.25], [0, 0, 98, 98, 1.05],
    ...[67, 100].flatMap(a => [[a, 0, a + 25, 25, .9], [0, a, 25, a + 25, .9]]),
    ...[49, 74].flatMap(a => [[a, a, a + 35, a, .8], [a, a, a, a + 35, .8]]),
  ].map(([ax, ay, bx, by, r]) => { const dx = (bx - ax) * X, dy = (by - ay) * Y; return [ax * X, ay * Y, dx, dy, 1 / (dx * dx + dy * dy), (r / 1000) ** 2]; });
  return (x, y) => {
    const edge = WIDE / 2 - Math.abs(x);
    if (edge > .0056 && edge < .0109) return 'dark';
    if (edge > .0129 && edge < .0157) return 'brown';
    if (edge < .0157) return 'ground';
    const dx = Math.abs(Math.abs(x) - 195 * X);
    for (const row of [185, 491, 789]) {
      const away = y - row * Y, dy = Math.abs(away), r = Math.hypot(dx / X, dy / Y * 1.25);
      if (r < 23) return 'cream';
      if (r < 30) return 'dark';
      if (dx / X + Math.abs(away / Y + 144) < 25) return 'brown';
      if (dy > 140 * Y) continue;
      for (const [ax, ay, ex, ey, k, w] of strokes) {
        const t = clamp(((dx - ax) * ex + (dy - ay) * ey) * k, 0, 1);
        if ((dx - ax - ex * t) ** 2 + (dy - ay - ey * t) ** 2 < w) return 'dark';
      }
    }
    return 'ground';
  };
})();

function weave() {
  const face = new Uint8Array(NU * NV * 4), back = new Uint8Array(NU * NV * 4);
  let seed = 77;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647, warp = Array.from({ length: NU }, () => rnd() - .5);
  for (let r = 0; r < NV; r++) {
    const weft = rnd() - .5;
    for (let c = 0; c < NU; c++) {
      const y = (r + .5) * STITCH[1], x = (c + (r % 2 ? 0 : .5)) * STITCH[0] - WIDE / 2, yarn = motif(x, y), i = 4 * (r * NU + c);
      const age = Math.sin(x * 61 + 2.3 * Math.sin(y * 37)) * Math.sin(y * 43 + 1.7 * Math.sin(x * 52));
      const tone = 1 + .05 * weft + .03 * warp[c] + .15 * (rnd() - .5) + .035 * age;
      // The other side shows the yarn that is not needed on this one, with a stitch of the ground here and there.
      const under = yarn === 'ground' && rnd() < .2 ? 'dark' : yarn;
      for (let k = 0; k < 3; k++) { face[i + k] = clamp(YARN[yarn][k] * tone, 0, 255); back[i + k] = clamp(REVERSE[under][k] * tone, 0, 255); }
      face[i + 3] = back[i + 3] = 255;
    }
  }
  return [face, back].map(data => {
    const t = new T.DataTexture(data, NU, NV);
    t.colorSpace = T.SRGBColorSpace; t.magFilter = T.LinearFilter; t.minFilter = T.LinearMipmapLinearFilter; t.generateMipmaps = true; t.anisotropy = 8; t.needsUpdate = true;
    return t;
  });
}

const FRAME = `mat3 clothFrame(vec3 eye, vec3 n, vec2 st) {
    vec3 a = cross(dFdy(eye), n), b = cross(n, dFdx(eye)); vec2 sx = dFdx(st), sy = dFdy(st);
    vec3 t = a * sx.x + b * sy.x, u = a * sx.y + b * sy.y; float d = max(dot(t, t), dot(u, u));
    return mat3(t, u, n * sqrt(d)) * (d > 0. ? inversesqrt(d) : 0.);
  }`;

const CLOTH = 'sunken(position, normal * (weave.z * 2. - 1.))';
/** Oval stitches laid like bricks. `vWeave`: metres across, metres from the hem, and 1 on the face, 0 on the reverse. */
const woven = (face, back, press) => hook('chair-weave', s => {
  Object.assign(s.uniforms, press, { faceMap: { value: face }, backMap: { value: back } });
  s.vertexShader = `attribute vec3 weave; varying vec3 vWeave;
    ${HOLLOW}\n` + s.vertexShader.replace('#include <begin_vertex>', `vec3 transformed = ${CLOTH}; vWeave = weave;`);
  s.fragmentShader = `varying vec3 vWeave; uniform sampler2D faceMap, backMap; vec2 bump; float hump, near;
    ${FRAME}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      vec2 cell = vWeave.xy / vec2(${STITCH.map(x => x.toFixed(6)).join()}), foot = fwidth(cell);
      near = 1. - smoothstep(.30, .85, max(foot.x, foot.y));
      float odd = .5 * mod(floor(cell.y), 2.);
      vec2 id = floor(vec2(cell.x + odd, cell.y)), f = (vec2(cell.x + odd, cell.y) - id - .5) * 2.;
      vec2 spot = (id + .5) / vec2(${NU}., ${NV}.), wide = cell / vec2(${NU}., ${NV}.);
      vec3 yarn = vWeave.z > .5 ? mix(texture2D(faceMap, wide).rgb, textureLod(faceMap, spot, 0.).rgb, near) : mix(texture2D(backMap, wide).rgb, textureLod(backMap, spot, 0.).rgb, near);
      hump = (1. - f.x * f.x * f.x * f.x) * (1. - f.y * f.y);
      bump = near * .00016 * vec2(-4. * f.x * f.x * f.x * (1. - f.y * f.y) * 2. / ${STITCH[0]}, -2. * f.y * (1. - f.x * f.x * f.x * f.x) * 2. / ${STITCH[1]});
      // Plies of the yarn, seen only from very near.
      float ply = sin((f.x * 2.2 + f.y * 3.) * 3.1416), close = 1. - smoothstep(.05, .16, max(foot.x, foot.y));
      diffuseColor.rgb = yarn * mix(1., .50 + .72 * sqrt(max(hump, 0.)), near) * (1. + .10 * ply * close);`)
    .replace('#include <normal_fragment_maps>', 'normal = normalize(clothFrame(-vViewPosition, normal, vWeave.xy) * vec3(-bump, 1.));');
});

/** Knotted cotton: strands running down each tassel. `weave`: angle round it, share of its length, tone. */
const knotted = hook('chair-fringe', s => {
  s.vertexShader = 'attribute vec3 weave; varying vec3 vWeave;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvWeave = weave;');
  s.fragmentShader = `varying vec3 vWeave; float furrow;
    ${FRAME}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      float knot = 1. - smoothstep(.17, .21, vWeave.y), a = vWeave.x * 6.2832;
      float turn = mix(a * 5. + vWeave.y * 9. + 1.3 * sin(vWeave.y * 11. + vWeave.z * 40.), a * 2. + vWeave.y * 62., knot);
      furrow = sin(turn);
      diffuseColor.rgb = mix(vec3(.56, .455, .285), vec3(.655, .555, .375), fract(vWeave.z * 7.3)) * (.74 + .30 * furrow) * mix(1., .62, smoothstep(.16, .20, vWeave.y) * (1. - smoothstep(.20, .30, vWeave.y)));`)
    .replace('#include <normal_fragment_maps>', 'normal = normalize(clothFrame(-vViewPosition, normal, vWeave.xy) * vec3(.42 * cos(turn), 0., 1.));');
});

// ---------------------------------------------------------------- the runner

/** Distance to part of a solid, sampled on a grid where somebody asks for it. */
class Field {
  constructor(meshes, lo, hi, cell = .01) {
    this.lo = lo; this.cell = cell;
    this.size = hi.map((h, k) => Math.ceil((h - lo[k]) / cell) + 1);
    this.d = new Float32Array(this.size[0] * this.size[1] * this.size[2]).fill(NaN);
    const pos = [], idx = [];
    for (const { geometry: { attributes: { position: P }, index } } of meshes) {
      const p = v3(), seen = new Map(), at = i => {
        if (!seen.has(i)) { seen.set(i, pos.length / 3); p.fromBufferAttribute(P, i); pos.push(p.x, p.y, p.z); }
        return seen.get(i);
      };
      for (let i = 0; i < index.count; i += 3) {
        const t = [0, 1, 2].map(k => index.getX(i + k));
        if (t.some(j => { p.fromBufferAttribute(P, j); return [p.x, p.y, p.z].every((x, k) => x > lo[k] - .04 && x < hi[k] + .04); })) idx.push(...t.map(at));
      }
    }
    this.bvh = new Bvh(new Float32Array(pos), new Uint32Array(idx));
  }
  #at(i, j, k) {
    const { size, lo, cell, d } = this, id = i + size[0] * (j + size[1] * k);
    if (d[id] !== d[id]) d[id] = this.bvh.distance(lo[0] + i * cell, lo[1] + j * cell, lo[2] + k * cell, .06);
    return d[id];
  }
  /** Signed distance; the way out is left in nx, ny, nz. */
  distance(x, y, z) {
    const { size, lo, cell } = this, u = (x - lo[0]) / cell, v = (y - lo[1]) / cell, w = (z - lo[2]) / cell, i = Math.floor(u), j = Math.floor(v), k = Math.floor(w);
    if (i < 0 || j < 0 || k < 0 || i > size[0] - 2 || j > size[1] - 2 || k > size[2] - 2) return .06;
    const a = u - i, b = v - j, c = w - k, q0 = this.#at(i, j, k), q2 = this.#at(i, j + 1, k), q4 = this.#at(i, j, k + 1), q6 = this.#at(i, j + 1, k + 1);
    const d0 = this.#at(i + 1, j, k) - q0, d2 = this.#at(i + 1, j + 1, k) - q2, d4 = this.#at(i + 1, j, k + 1) - q4, d6 = this.#at(i + 1, j + 1, k + 1) - q6;
    const x00 = q0 + d0 * a, x10 = q2 + d2 * a, x01 = q4 + d4 * a, x11 = q6 + d6 * a, y0 = x00 + (x10 - x00) * b, y1 = x01 + (x11 - x01) * b;
    const nx = lerp(lerp(d0, d2, b), lerp(d4, d6, b), c), ny = lerp(x10 - x00, x11 - x01, c), nz = y1 - y0, l = Math.sqrt(nx * nx + ny * ny + nz * nz) || 1;
    this.nx = nx / l; this.ny = ny / l; this.nz = nz / l;
    return y0 + (y1 - y0) * c;
  }
}

const STEP = 1 / 120, G = 9.81, HALF = .0011, TASSEL = 3, DROP = .0095;       // half the cloth's thickness; points per tassel and the metres between them
// A tassel from its knot to the cut end: share of the length, radius.
const TUFT = [[0, .0009], [.05, .0018], [.10, .0021], [.15, .0017], [.19, .0010], [.30, .0014], [.48, .0018], [.72, .0020], [.96, .0019]];

class Runner {
  /** `lattice`: its points as it lies on the chair, `rows` along it and the hem last. `field`: the chair it must stay out of. */
  constructor(lattice, rows, field) {
    const cols = this.cols = lattice.length / 3 / rows, n = this.n = (rows + TASSEL) * cols;
    this.rows = rows; this.field = field;
    this.rest = new Float32Array(3 * n);
    this.rest.set(lattice);
    // Under the throw and on the seat it lies fast; over the front edge it is free.
    this.tied = 0;
    while (lattice[3 * this.tied * cols + 2] < .332) this.tied++;
    this.#hang();
    this.p = this.rest.slice(); this.q = this.rest.slice(); this.v = new Float32Array(3 * n);
    this.free = new Float32Array(n).fill(1).fill(0, 0, (this.tied + 1) * cols);
    this.gap = new Float32Array(n);
    for (let i = this.tied * cols; i < n; i++) this.gap[i] = Math.min(i < rows * cols ? .0046 : .0028, field.distance(...this.rest.subarray(3 * i, 3 * i + 3)));
    this.#thread();
    this.#cloth(); this.#fringe();
    this.show();
    this.held = []; this.nip = 0; this.loose = 0; this.room = 0; this.calm = 0; this.asleep = true; this.quiet = 0;
    this.pull = v3(); this.felt = v3(); this.was = v3(); this.speed = v3();
  }
  at(i, out = v3()) { return out.fromArray(this.p, 3 * i); }

  // Tassels hang from the hem, each a little its own way.
  #hang() {
    const { rest, rows, cols, field } = this, p = v3(), d = v3(), up = v3();
    for (let c = 0; c < cols; c++) {
      const i = (rows - 1) * cols + c, s = Math.sin(c * 12.99) * 43758.5, r = s - Math.floor(s), q = Math.sin(c * 78.23) * 12543.1, r2 = q - Math.floor(q);
      p.fromArray(rest, 3 * i); d.copy(p).sub(up.fromArray(rest, 3 * (i - cols))).normalize().lerp(v3((r - .5) * .34, -1, .10 + .24 * r2), .6).normalize();
      for (let k = 1; k <= TASSEL; k++) {
        p.addScaledVector(d, DROP * (.94 + .12 * r2));
        d.lerp(v3(0, -1, 0), .25).normalize();
        const far = field.distance(p.x, p.y, p.z);
        if (far < .0032) p.add(v3(field.nx, field.ny, field.nz).multiplyScalar(.0032 - far));
        p.toArray(rest, 3 * (i + k * cols));
      }
    }
  }

  // Threads: along, across, on the bias, and longer ones that resist bending.
  #thread() {
    const { rest, rows, cols } = this, link = [], end = rows + TASSEL;
    const add = (a, b, pull, push) => link.push([a, b, Math.hypot(rest[3 * a] - rest[3 * b], rest[3 * a + 1] - rest[3 * b + 1], rest[3 * a + 2] - rest[3 * b + 2]), pull, push]);
    for (let r = this.tied; r < end; r++) for (let c = 0; c < cols; c++) {
      const i = r * cols + c, cloth = r < rows;
      if (r + 1 < end) add(i, i + cols, 1, .9);
      if (r + 2 < end) add(i, i + 2 * cols, 0, cloth ? .10 : .3);
      if (!cloth) { if (c + 1 < cols) link.push([i, i + 1, .0062, 0, .5]); continue; }
      if (c + 1 < cols) add(i, i + 1, 1, .7);
      if (c + 2 < cols) add(i, i + 2, 0, .10);
      if (r + 1 < rows && c + 1 < cols) { add(i, i + cols + 1, .35, .2); add(i + 1, i + cols, .35, .2); }
    }
    // Plain lists of numbers: this is gone through twenty times a frame.
    this.links = [Uint16Array, Uint16Array, Float32Array, Float32Array, Float32Array].map((List, k) => List.from(link, l => l[k]));
    // How far along its thread each point is from the throw, and how far on the cloth from the pinched spot.
    this.long = new Float32Array(this.n); this.near = new Float32Array(this.n);
    for (let i = (this.tied + 1) * cols; i < this.n; i++) this.long[i] = this.long[i - cols] + Math.hypot(...[0, 1, 2].map(k => rest[3 * i + k] - rest[3 * (i - cols) + k]));
  }

  /** The way along the cloth between two of its points: no spot can be farther from another. */
  way(a, b) { return Math.hypot((a % this.cols - b % this.cols) * WIDE / (this.cols - 1), this.long[a] - this.long[b]); }

  /**
   * Take a pleat between two finger pads. `at` is the middle between them, `axis` runs from one to
   * the other, `row` and `col` name the spot of the cloth that ends up there.
   */
  take({ at, axis, row, col }) {
    const { cols, rest } = this, a = v3(...axis).normalize(), i = row * cols + col, long = v3().fromArray(rest, 3 * (i + cols)).sub(v3().fromArray(rest, 3 * (i - cols)));
    long.addScaledVector(a, -long.dot(a)).normalize();
    const out = v3().crossVectors(a, long);
    if (out.z < 0) out.negate();
    this.spot = i; this.held = [];
    for (let k = 0; k < this.n; k++) this.near[k] = this.way(k, i) * 1.004 + .002;
    for (let r = -1; r <= 1; r++) for (let c = -1; c <= 1; c++) {
      this.held.push({ i: i + r * cols + c, to: v3(...at).addScaledVector(long, r * LONG / (this.rows - 1)).addScaledVector(a, c * .0019).addScaledVector(out, c ? -.0034 : .0040) });
    }
  }

  /** How far along `dir` the pinched spot can go from `from` before the cloth is taut. */
  slack(from, dir) {
    const { cols, tied, spot } = this, a = v3();
    let far = Infinity;
    for (let c = 0; c < cols; c++) {
      const i = tied * cols + c, l = this.way(i, spot) * .99;
      a.fromArray(this.rest, 3 * i).sub(from);
      const b = a.dot(dir);
      far = Math.min(far, b + Math.sqrt(Math.max(0, b * b + l * l - a.lengthSq())));
    }
    return far;
  }

  #step(h, keep, drag, caps, ball, hand) {
    const { p, q, v, rest, free, n, cols, tied, pull, held, nip, gap, room, field, long, near, links: [from, to, length, pulls, pushes] } = this, first = (tied + 1) * cols, welt = first + 4 * cols, fade = Math.exp(-drag * h), a = v3();
    const g = [pull.x, pull.y, pull.z];
    for (let j = 3 * first; j < 3 * n; j++) {
      q[j] = p[j];
      v[j] = clamp((v[j] + h * (keep * (rest[j] - p[j]) + g[j % 3])) * fade, -4, 4);
      p[j] += h * v[j];
    }
    for (const { i, to } of held) {
      a.copy(to); if (hand) a.applyMatrix4(hand);
      for (let k = 0; k < 3; k++) p[3 * i + k] += (a.getComponent(k) - p[3 * i + k]) * nip;
      free[i] = 1 - nip;
    }
    const spot = nip > .9 ? this.spot : -1, passes = 10;
    for (let pass = 0; pass < passes; pass++) {
      for (let k = 0; k < from.length; k++) {
        const wa = free[from[k]], wb = free[to[k]], w = wa + wb;
        if (w < 1e-3) continue;
        const i = 3 * from[k], j = 3 * to[k], l = length[k], x = p[j] - p[i], y = p[j + 1] - p[i + 1], z = p[j + 2] - p[i + 2], d = Math.sqrt(x * x + y * y + z * z) || 1e-9;
        const f = (d - l) / d / w * (d > l ? pulls[k] : pushes[k]);
        if (!f) continue;
        p[i] += x * f * wa; p[i + 1] += y * f * wa; p[i + 2] += z * f * wa;
        p[j] -= x * f * wb; p[j + 1] -= y * f * wb; p[j + 2] -= z * f * wb;
      }
      for (let i = first; i < n; i++) {
        if (!free[i]) continue;
        // Never farther than the threads reach, from the throw and from the fingers.
        this.#leash(i, tied * cols + i % cols, long[i] * 1.002);
        if (spot >= 0) this.#leash(i, spot, near[i]);
      }
      if (pass % 3 !== 0 && pass !== passes - 1) continue;
      for (let i = first; i < n; i++) {
        if (!free[i]) continue;
        const j = 3 * i, d = field.distance(p[j], p[j + 1], p[j + 2]), deep = Math.max(gap[i], i < welt ? 1.6 * room : room) - d;
        if (deep > 0) {
          p[j] += field.nx * deep; p[j + 1] += field.ny * deep; p[j + 2] += field.nz * deep;
          // It does not slide on leather as if on ice.
          for (let k = 0; k < 3; k++) p[j + k] += (q[j + k] - p[j + k]) * .06;
        }
        if (!caps.length || (p[j] - ball.x) ** 2 + (p[j + 1] - ball.y) ** 2 + (p[j + 2] - ball.z) ** 2 > ball.r2) continue;
        for (const c of caps) {
          const x = p[j] - c.a.x, y = p[j + 1] - c.a.y, z = p[j + 2] - c.a.z, t = clamp((x * c.d.x + y * c.d.y + z * c.d.z) * c.k, 0, 1);
          const ex = x - c.d.x * t, ey = y - c.d.y * t, ez = z - c.d.z * t, l = Math.sqrt(ex * ex + ey * ey + ez * ez) || 1e-9, out = c.r - l;
          if (out > 0) { p[j] += ex / l * out; p[j + 1] += ey / l * out; p[j + 2] += ez / l * out; }
        }
      }
      if (this.loose > .02 && pass & 1) this.#apart(first);
    }
    let most = 0;
    for (let j = 3 * first; j < 3 * n; j++) { v[j] = (p[j] - q[j]) / h; most = Math.max(most, Math.abs(v[j])); }
    return most;
  }
  #leash(i, k, l) {
    const { p, free } = this, a = 3 * i, b = 3 * k, x = p[a] - p[b], y = p[a + 1] - p[b + 1], z = p[a + 2] - p[b + 2], d2 = x * x + y * y + z * z;
    if (d2 <= l * l) return;
    const f = (1 - l / Math.sqrt(d2)) * free[i];
    p[a] -= x * f; p[a + 1] -= y * f; p[a + 2] -= z * f;
  }
  // Two layers of the cloth cannot pass through each other. Points are found by the cell they are in: `head` is the last one put there, `next` the one before.
  #apart(first) {
    const { p, n, cols, free } = this, R = .0066, cell = .0070, head = this.head ??= new Int16Array(4096), next = this.next ??= new Int16Array(n);
    head.fill(-1);
    for (let i = first; i < n; i++) {
      const j = 3 * i, x = Math.floor(p[j] / cell), y = Math.floor(p[j + 1] / cell), z = Math.floor(p[j + 2] / cell), row = Math.floor(i / cols), col = i % cols;
      for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) for (let c = -1; c <= 1; c++) {
        for (let k = head[(x + a) * 73 + (y + b) * 1181 + (z + c) * 419 & 4095]; k >= 0; k = next[k]) {
          const m = 3 * k, dx = p[j] - p[m], dy = p[j + 1] - p[m + 1], dz = p[j + 2] - p[m + 2], d2 = dx * dx + dy * dy + dz * dz;
          if (d2 >= R * R || Math.abs(col - k % cols) < 2 && Math.abs(row - Math.floor(k / cols)) < 2) continue;
          const wi = free[i], wk = free[k];
          if (wi + wk < 1e-3) continue;
          const d = Math.sqrt(d2) || 1e-6, f = (R - d) / d / (wi + wk) * .7;
          p[j] += dx * f * wi; p[j + 1] += dy * f * wi; p[j + 2] += dz * f * wi;
          p[m] -= dx * f * wk; p[m + 1] -= dy * f * wk; p[m + 2] -= dz * f * wk;
        }
      }
      const id = x * 73 + y * 1181 + z * 419 & 4095;
      next[i] = head[id]; head[id] = i;
    }
  }

  /** Advance with the chair and the hand. Returns whether it still moves. */
  update(dt, play) {
    const { state, item: { body } } = play, g = play.grip?.g, inv = play.world.clone().invert();
    const mine = g?.cloth && (state === 'reach' || state === 'hold') ? g : null, held = mine && state === 'hold';
    if (mine && mine !== this.mine) this.take({ ...mine.cloth, at: mine.at.toArray() });
    this.mine = mine;
    const was = this.nip;
    this.nip = mine ? held ? 1 : smoothstep(play.t, .32, .70) : this.nip * Math.exp(-dt * 40);
    if (this.nip < .02) { this.nip = 0; if (was) for (const { i } of this.held) this.free[i] = 1; }
    if (mine) this.loose = damp(this.loose, held ? 1 : 0, 12, dt); else this.loose = Math.max(0, this.loose - dt / .75);
    const hand = held ? inv.clone().multiply(play.palm).multiply(play.grip.lifted.palm.clone().invert()) : null;

    // The cloth comes up with the hand; only once it is taut does the chair follow.
    if (held) {
      const { tug } = play, up = v3(0, 1, 0).transformDirection(inv), dir = tug.up.clone().lerp(up, .7 * tug.load).normalize();
      const gone = body.hold.goal.clone().applyMatrix4(inv).sub(tug.base).dot(dir);
      tug.stretch = Math.max(0, Math.min(this.slack(tug.base, dir), gone) - tug.height) / Math.max(tug.load, .02);
    }

    // Weight and inertia as felt at the front edge of the seat, in the chair's own frame.
    const at = v3(.1, .44, .34).applyMatrix4(play.world), v = at.clone().sub(this.was).divideScalar(dt), a = v.clone().sub(this.speed).divideScalar(dt).clampLength(0, 16);
    if (!this.began) { v.set(0, 0, 0); a.set(0, 0, 0); this.began = true; }
    this.was.copy(at); this.speed.copy(v);
    // It was laid out under its own weight, so that is left out as far as there is any: falling with the chair it only floats a little on the air.
    a.set(-a.x, -G - a.y, -a.z);
    const weight = clamp(-a.y / G, 0, 1), f = a.addScaledVector(v, -.9).length();
    a.transformDirection(inv).multiplyScalar(f); a.y += G * (1 - this.loose) * weight;
    this.pull.lerp(a, 1 - Math.exp(-dt * 30));
    const stir = this.pull.distanceTo(this.felt) > .1 || this.nip !== was || (hand && play.pos.distanceTo(this.hand ?? v3(9)) > 4e-5);
    if (hand) (this.hand ??= v3()).copy(play.pos);
    if (this.asleep && !stir) return false;
    if (this.asleep) { this.asleep = false; this.quiet = 0; }
    if (stir) { this.felt.copy(this.pull); this.quiet = 0; }

    // Once the chair stands again it settles into the folds it was laid in. A bit of it may have caught behind a welt: the last of the way nothing stops it.
    const stands = body.asleep && !mine;
    this.calm = stands && this.loose < .5 ? this.calm + dt : 0;
    const home = smoothstep(this.calm, 0, .5);
    // Laid out it is tight round the welt of the cushion. When it moves it keeps off a little, most of all there: the ridge would show through between two rows of points.
    this.room = Math.min(.0036 * (1 - home), this.room + .03 * dt);
    const keep = lerp(40 * (1 - this.loose), 520, home), slow = this.quiet / 60;
    const caps = [], ball = new T.Vector3();
    if (this.nip || this.loose) for (const c of play.capsules) { const p = c.A.clone().applyMatrix4(inv), d = c.B.clone().applyMatrix4(inv).sub(p); caps.push({ a: p, d, k: 1 / Math.max(d.lengthSq(), 1e-9), r: c.r + .0016 }); ball.add(p); }
    ball.divideScalar(Math.max(1, caps.length));
    ball.r2 = Math.max(0, ...caps.map(c => c.r + ball.distanceTo(c.a) + c.d.length())) ** 2;
    const n = Math.max(1, Math.round(dt / STEP));
    let most = 0;
    if (home < 1) for (let i = 0; i < n; i++) most = this.#step(dt / n, keep, lerp(3.2 + 14 * slow, 38, home), caps, ball, hand);
    else this.p.forEach((x, j) => { most = Math.max(most, Math.abs(this.rest[j] - x)); this.p[j] = damp(x, this.rest[j], 14, dt); });
    this.quiet++;
    // At home, or hanging still in the air: stop, so that the picture can refine.
    if (home === 1 && most < .0004) { this.p.set(this.rest); this.asleep = true; }
    else if (!stands && (most < .012 && this.quiet > 20 || this.quiet > 110)) this.asleep = true;
    if (this.asleep) this.v.fill(0);
    this.show();
    return !this.asleep;
  }

  // ---- what is seen of it

  // A closed sheet: the face, a rounded edge, the reverse and the other edge, for every line across.
  #cloth() {
    const { rows, cols } = this, nu = this.nu = 2 * cols - 1, nv = this.nv = 2 * rows - 1, r = HALF * 1.15;
    // Around the sheet: which line along it, how far off the middle, how far out over the edge.
    const ring = this.ring = [];
    for (let j = 0; j < nu; j++) ring.push([j, j < 1 || j > nu - 2 ? r : HALF, 0]);
    ring.push([nu - 1, r * .7, r * .7], [nu - 1, 0, r], [nu - 1, -r * .7, r * .7]);
    for (let j = nu - 1; j >= 0; j--) ring.push([j, j < 1 || j > nu - 2 ? -r : -HALF, 0]);
    ring.push([0, -r * .7, -r * .7], [0, 0, -r], [0, r * .7, -r * .7]);
    // Lines across: along the sheet, then two more that close each end.
    this.lines = [[0, 0, -r], [0, .7, -r * .7], ...Array.from({ length: nv }, (_, i) => [i, 1, 0]), [nv - 1, .7, r * .7], [nv - 1, 0, r]];
    const m = ring.length, count = m * this.lines.length, st = new Float32Array(3 * count), idx = [];
    this.lines.forEach(([i], a) => ring.forEach(([j, h, e], b) => {
      st.set([j / (nu - 1) * WIDE + e, (1 - i / (nv - 1)) * LONG, h > 0 || (h === 0 && e > 0) ? 1 : 0], 3 * (a * m + b));
      if (a) { const p = a * m + b, q = a * m + (b + 1) % m; idx.push(p - m, p, q - m, q - m, p, q); }
    }));
    this.mesh = this.#mesh('Runner', count, st, idx);
    this.S = new Float32Array(3 * nu * nv); this.U = new Float32Array(3 * nu * nv); this.V = new Float32Array(3 * nu * nv); this.N = new Float32Array(3 * nu * nv);
    this.T = new Float32Array(3 * cols * nv); this.D = new Float32Array(3 * cols * nv);
  }
  // Twice as many tassels as there are strings of points: every other one hangs between two of them.
  #fringe() {
    const { nu } = this, k = 7, m = TUFT.length * k + 1, st = new Float32Array(3 * m * nu), idx = [];
    for (let c = 0; c < nu; c++) {
      const own = (c * 37 % 51 + .5) / 51;
      TUFT.forEach(([s], a) => { for (let b = 0; b < k; b++) st.set([b / (k - 1), s, own], 3 * (c * m + a * k + b)); });
      st.set([.5, 1, own], 3 * (c * m + m - 1));
      for (let a = 0; a < TUFT.length; a++) for (let b = 0; b < k - 1; b++) {
        const p = c * m + a * k + b;
        if (a + 1 < TUFT.length) idx.push(p, p + k, p + 1, p + 1, p + k, p + k + 1); else idx.push(p, c * m + m - 1, p + 1);
      }
    }
    this.tufts = this.#mesh('Fringe', m * nu, st, idx);
  }
  #mesh(name, count, weave, idx) {
    const g = new T.BufferGeometry(), m = new T.Mesh(g, new T.MeshStandardMaterial({ name, roughness: 1 }));
    for (const k of ['position', 'normal']) g.setAttribute(k, new T.BufferAttribute(new Float32Array(3 * count), 3).setUsage(T.DynamicDrawUsage));
    g.setAttribute('weave', new T.BufferAttribute(weave, 3)); g.setIndex(idx);
    g.userData.coarse = { start: idx.length, count: 0 };                  // too thin to be merged
    m.name = name; m.frustumCulled = false;
    return m;
  }

  /** Write the present shape into the meshes. */
  show() {
    const { p, cols, rows, nu, nv, S, U, V, N, T: line, D } = this;
    // A cubic spline through the lattice, twice as fine: along it first, then across.
    const spline = (src, dst, der, many, step, at, to) => {
      for (let i = 0; i < 2 * many - 1; i++) {
        const k = i >> 1, b = at + k * step, a = k ? b - step : -1, c = k + 1 < many ? b + step : -1, d = k + 2 < many ? b + 2 * step : -1, o = to(i);
        for (let x = 0; x < 3; x++) {
          const B = src[b + x], C = c < 0 ? 2 * B - src[a + x] : src[c + x], A = a < 0 ? 2 * B - C : src[a + x];
          if (i & 1) {
            const E = d < 0 ? 2 * C - B : src[d + x];
            dst[o + x] = (A + E) / 48 + (B + C) * 23 / 48;
            if (der) der[o + x] = (E - A) * .125 + (C - B) * .625;
          } else { dst[o + x] = (A + 4 * B + C) / 6; if (der) der[o + x] = (C - A) / 2; }
        }
      }
    };
    for (let c = 0; c < cols; c++) spline(p, line, D, rows, 3 * cols, 3 * c, i => 3 * (i * cols + c));
    for (let i = 0; i < nv; i++) {
      spline(line, S, U, cols, 3, 3 * i * cols, j => 3 * (i * nu + j));
      spline(D, V, null, cols, 3, 3 * i * cols, j => 3 * (i * nu + j));
    }
    for (let j = 0; j < S.length; j += 3) {
      const a = U[j], b = U[j + 1], c = U[j + 2], d = V[j], e = V[j + 1], f = V[j + 2];
      let x = e * c - f * b, y = f * a - d * c, z = d * b - e * a, l = 1 / (Math.sqrt(x * x + y * y + z * z) || 1);
      N[j] = x * l; N[j + 1] = y * l; N[j + 2] = z * l;
      l = 1 / (Math.sqrt(a * a + b * b + c * c) || 1); U[j] *= l; U[j + 1] *= l; U[j + 2] *= l;
      l = 1 / (Math.sqrt(d * d + e * e + f * f) || 1); V[j] *= l; V[j + 1] *= l; V[j + 2] *= l;
    }
    const { position: P, normal: M } = this.mesh.geometry.attributes, out = P.array, nor = M.array, { ring, lines } = this;
    let o = 0;
    for (const [i, thick, on] of lines) for (const [j, h, e] of ring) {
      const k = 3 * (i * nu + j), t = h * thick, a = Math.sign(h) * (e ? .7 : 1) * (on ? thick * .8 : 1), b = e / (HALF * 1.15), c = on / (HALF * 1.15);
      const l = 1 / Math.sqrt(a * a + b * b + c * c);
      for (let x = 0; x < 3; x++, o++) {
        out[o] = S[k + x] + N[k + x] * t + U[k + x] * e * thick + V[k + x] * on;
        nor[o] = (N[k + x] * a + U[k + x] * b + V[k + x] * c) * l;
      }
    }
    P.needsUpdate = M.needsUpdate = true;
    this.#tassels();
  }
  #tassels() {
    const { cols, rows, nu, nv, p, S, N } = this, { position: P, normal: M } = this.tufts.geometry.attributes, k = 7, m = TUFT.length * k + 1;
    const pts = Array.from({ length: TASSEL + 1 }, () => v3()), c0 = v3(), c1 = v3(), t = v3(), a = v3(), b = v3(), n = v3(), x = v3();
    const along = (s, out) => {
      const u = Math.min(s, 1) * TASSEL, i = Math.min(TASSEL - 1, Math.floor(u)), f = u - i, A = pts[Math.max(0, i - 1)], B = pts[i], C = pts[i + 1], D = pts[Math.min(TASSEL, i + 2)];
      const a = .5 * f * (-1 + f * (2 - f)), c = .5 * f * (1 + f * (4 - 3 * f)), d = .5 * f * f * (f - 1), b = 1 - a - c - d;
      return out.set(A.x * a + B.x * b + C.x * c + D.x * d, A.y * a + B.y * b + C.y * c + D.y * d, A.z * a + B.z * b + C.z * c + D.z * d);
    };
    for (let c = 0; c < nu; c++) {
      const h = 3 * ((nv - 1) * nu + c), size = .88 + .24 * (c * 29 % 51) / 50;
      pts[0].fromArray(S, h); b.fromArray(N, h);
      for (let i = 1; i <= TASSEL; i++) {
        const o = 3 * ((rows - 1 + i) * cols + (c >> 1));
        pts[i].fromArray(p, o); if (c & 1) pts[i].lerp(x.fromArray(p, o + 3), .5);
        pts[i].lerp(pts[0], 1 - size);
      }
      TUFT.forEach(([s, r], i) => {
        along(s, c0); t.copy(along(s + .02, c1)).sub(along(Math.max(0, s - .02), x)).normalize();
        a.crossVectors(t, b).normalize(); n.crossVectors(a, t);
        const [r0, r1] = [TUFT[Math.max(0, i - 1)], TUFT[Math.min(TUFT.length - 1, i + 1)]], slope = -(r1[1] - r0[1]) / ((r1[0] - r0[0]) * DROP * TASSEL);
        for (let j = 0; j < k; j++) {
          const w = j / (k - 1) * Math.PI * 2, id = c * m + i * k + j;
          x.copy(a).multiplyScalar(Math.cos(w)).addScaledVector(n, Math.sin(w) * .85);
          P.setXYZ(id, c0.x + x.x * r, c0.y + x.y * r, c0.z + x.z * r);
          x.addScaledVector(t, clamp(slope, -1, 1)).normalize();
          M.setXYZ(id, x.x, x.y, x.z);
        }
      });
      along(1, c0); P.setXYZ(c * m + m - 1, c0.x, c0.y, c0.z); M.setXYZ(c * m + m - 1, t.x, t.y, t.z);
    }
    P.needsUpdate = M.needsUpdate = true;
  }
}

// ---------------------------------------------------------------- the chair

const FEEL = { fur: { touch: .006, press: -.012 }, leather: { touch: 0, press: -.006 } };
const CORNER = [.0205, .196, .372];              // where the runner's lower corner is taken

export default {
  key: 'leather-chair', name: '皮扶手椅', url: 'assets/objects/leather-chair.glb',
  tips: {
    hold: '抓起一把长毛披毯，一只手把整张椅子提离地面',
    pinch: '捏住织锦的一角往上拎，整张椅子跟着翻起来',
    touch: '皮面压下去会起细褶，长毛顺着手指倒向一边',
  },
  mass: 5, scale: .62, snap: .2,
  view: { yaw: -.36, pitch: .16, dist: 3.4, target: [0, .34, 0] },
  lifted: { yaw: -.36, pitch: .08, dist: 3.9, target: [0, .80, 0] },
  hz: .9, damp: .22, pull: 7, speed: 1.7, liftTime: 1.7,
  collide: m => !m.userData.pile && m.name !== 'Staples',
  soft: { ...FEEL.fur, grip: -.008 }, body: { upright: 7, friction: .35 }, stroke: { lean: [.3, -.9, -.2] },
  grips: [
    // A fistful of the throw, from behind: the fingers come over the top towards the viewer.
    wrapAt({
      at: [-.09, RIDGE[0] + .057, -.238], axis: [-1, 0, .1], palm: [0, -.89, -.45], radius: .013, wrist: [0, -14], lift: .42,
      gather: { base: [-.09, RIDGE[0], -.238], axis: [0, 0, 1], height: .088, width: .085, squeeze: .8, stretch: .03 },
      bars: [[[-.15, RIDGE[0] + .057, -.238], [-.03, RIDGE[0] + .057, -.238], .013]],
    }),
    // The padded corner of the back, fingers on its front and the thumb behind.
    clawAt({
      at: [-.292, .700, -.243], palm: [1, 0, 0], fingers: [0, -.35, .94], radius: .055, lift: .5, hover: .075, skin: -.010,
      tip: '扣住椅背的翼角，皮面陷下去，整张椅子歪着被拎起来',
    }),
    // The lower corner of the runner.
    pinchAt({
      at: CORNER, axis: [1, -.45, 0], dir: [0, -.42, -.9], width: .008, lift: .95, hover: .05,
      gather: { base: [CORNER[0], CORNER[1] - .01, CORNER[2]], axis: [1, 0, 0], height: .01, width: .0005, squeeze: 0, stretch: 0 },
      others: { ring: [-58, 0, 96, -52], little: [-60, -4, 98, -52] }, skin: 0,
      cloth: { axis: [1, 0, 0], row: 60, col: 2 },
      bars: [[[CORNER[0], CORNER[1] - .012, CORNER[2]], [CORNER[0], CORNER[1] + .012, CORNER[2]], .004]],
      lifted: { yaw: -.36, pitch: .1, dist: 3.8, target: [0, .84, 0] },
    }),
    // A tuft of the throw between three fingertips.
    pinchAt({
      at: [.12, RIDGE[0] + .046, -.240], axis: [-.35, -.3, .9], dir: [0, -.92, -.4], width: .012, lift: .42, hover: .04, tripod: true, wrist: [0, -12],
      gather: { base: [.12, RIDGE[0] - .001, -.240], axis: [-.36, 0, .93], height: .056, width: .07, squeeze: .76, stretch: .05 },
      bars: [[[.108, RIDGE[0] + .046, -.2447], [.132, RIDGE[0] + .046, -.2353], .0055]],
      tip: '三根手指捏住一撮长毛，整张椅子也跟着走',
    }),
  ],
  finish(m) {
    if (m.name === 'ChestnutLeather' || m.name === 'Piping') { m.color.set(1, 1, 1); m.map = null; m.clearcoat = .40; m.clearcoatRoughness = .30; m.specularIntensity = .55; m.specularColor.setRGB(1, .80, .66); m.userData.mirror = .34; }
    // What shows between the hairs is more hair: it is never quite dark there.
    if (m.name === 'SnowFur') { m.color.setRGB(.34, .33, .31); m.emissive.setRGB(.13, .126, .118); m.envMapIntensity = .4; }
    if (m.name === 'Fleece') m.emissive.setRGB(.15, .146, .138);
    if (m.name === 'DarkWalnut') { m.color.set(1, 1, 1); m.clearcoat = .4; m.clearcoatRoughness = .25; }
    if (m.name === 'AntiqueBrass') m.envMapIntensity = 1.15;
    if (m.name === 'Runner' || m.name === 'Fringe') { m.roughness = .92; m.sheen = .35; m.sheenRoughness = .5; m.sheenColor = new T.Color(.5, .42, .3); m.envMapIntensity = .7; }
  },
  build({ root }) {
    const get = n => root.getObjectByName(n), hide = get('Leather'), cord = get('Piping'), { map: marks, normalMap: folds } = hide.material, grain = cord.material.normalMap;
    const throwOver = get('Throw'), under = get('ThrowLining');
    const pile = new Pile(throwOver, { count: 300000, length: .036, width: .0042, lean: .6, unruly: .85, root: [.48, .47, .45], tip: [.74, .733, .712], shade: .46, chunks: 60, recover: 1.2, remember: 18 });
    intoLocks(pile.group.children.map(m => m.geometry));
    // White hair lets most of the light through: it shades the hair behind it in two still samples out of five.
    for (const m of pile.group.children) Object.defineProperty(m, 'castShadow', { get: () => shared.still.value > 0 && shared.noiseSeed.value % 5 < 2, set() {} });
    // A hand on its way somewhere else ruffles the fur but does not comb it: a graze would stay there as a grey spot.
    const { pass } = pile, combs = pass.uniforms.combs = { value: 0 };
    pass.fragmentShader = pass.fragmentShader.replace('uniform float dt,', 'uniform float combs, dt,').replace('float k = clamp(', 'float k = combs * clamp(');
    for (const m of [pile.material, pile.depth]) {
      const { onBeforeCompile } = m, key = m.customProgramCacheKey();
      m.customProgramCacheKey = () => key + '|chair-throw';
      m.onBeforeCompile = s => {
        onBeforeCompile(s);
        s.vertexShader = groomed(s.vertexShader);
        s.fragmentShader = s.fragmentShader.replace('mix(rootShade, 1.,', 'mix(mix(.72, rootShade, still), 1.,');    // live frames have fewer, coarser hairs and get dark between them sooner
      };
    }
    throwOver.customDepthMaterial = softDepth(pile.press); under.customDepthMaterial = linedDepth(pile.press);

    marks.colorSpace = T.NoColorSpace;
    for (const t of [folds, marks, grain]) t.anisotropy = 8;
    cord.material.normalMap = folds;
    const press = pressed(pile.press), drape = pressed(pile.press), stock = { folds, marks, grain, sheet: hide.userData.sheet, press };
    hide.customDepthMaterial = hollowDepth(press, SINKS); cord.customDepthMaterial = hollowDepth(press, SHOVED);

    const { runner: lattice, rows } = hide.userData, runner = new Runner(lattice, rows, new Field([hide, cord], [-.08, .04, .18], [.32, .60, .46]));
    root.add(runner.mesh, runner.tufts);
    runner.mesh.customDepthMaterial = hollowDepth(drape, CLOTH, 'attribute vec3 weave;');
    const [face, back] = weave();

    // Where the hand is on fur it goes into it; on leather and cloth it only presses a little.
    const cells = new Set(), cell = p => p.toArray().map(x => Math.round(x / .02)).join(), at = v3(), down = v3(), lag = v3(), turn = new T.Quaternion();
    for (let i = 0, P = throwOver.geometry.attributes.position; i < P.count; i++) cells.add(cell(at.fromBufferAttribute(P, i)));
    const feel = (dt, play) => {
      if (play.mode !== 'touch' || !play.depth) return;
      const { soft } = play.item.spec, to = cells.has(cell(at.copy(play.depth).applyMatrix4(play.world.clone().invert()))) ? FEEL.fur : FEEL.leather;
      for (const k of ['touch', 'press']) soft[k] = damp(soft[k], to[k], 14, dt);
    };
    // Long hair trails behind the movement and hangs with gravity.
    const sway = (dt, { item: { body } }) => {
      down.set(0, -.12, 0);
      if (!body.asleep) down.addScaledVector(body.v, -.3).clampLength(0, .45);
      down.applyQuaternion(turn.copy(body.asleep ? body.rest : body.q).conjugate());
      if (lag.distanceTo(down) < .003) return false;
      pile.uniforms.sway.value.copy(lag.lerp(down, 1 - Math.exp(-dt * 14)));
      return true;
    };

    return {
      piles: [pile], dent: { depth: .012, width: .04 },
      hooks: new Map([[hide, leather(stock, SINKS)], [cord, leather(stock, SHOVED)], [throwOver, softHook(pile.press)], [under, lined(pile.press)], [runner.mesh, woven(face, back, drape)], [runner.tufts, knotted], [get('Feet'), walnut], [get('Lining'), cambric]]),
      update(dt, play) {
        drape.yielding.value = play.mode === 'touch' ? 1 : 0;              // cloth in the hand has a shape of its own
        if (dt <= 0) return false;
        combs.value = play.mode === 'touch' || play.state !== 'free' ? 1 : 0;
        feel(dt, play);
        const swings = sway(dt, play);
        return runner.update(dt, play) || swings;
      },
      dispose() { for (const t of [folds, marks, grain, face, back]) t.dispose(); },
    };
  },
};
