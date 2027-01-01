// Long pile grown on a mesh: instanced ribbons, each carrying a small bundle of fibres.
// A touch map in the mesh's own UV space remembers where fingers pressed and which way they
// stroked, so the nap lies down under the hand and slowly stands back up.
import * as T from '../vendor/three/three.module.js';
import { VERTEX_LIGHT, adopt, hook } from './studio.js';

export const CAPS = 18;                      // 16 finger links and two for the palm

// ---- shared contact shapes, in the object's frame ----
export function pressUniforms() {
  return {
    capA: { value: Array.from({ length: CAPS }, () => new T.Vector4(9, 9, 9, 0)) },   // xyz, radius
    capB: { value: Array.from({ length: CAPS }, () => new T.Vector4(9, 9, 9, 0)) },   // xyz, press weight
    dentDepth: { value: 0 }, dentWidth: { value: .03 }, handBall: { value: new T.Vector4(9, 9, 9, 0) },    // around all the capsules
    // A handful of cloth pulled out of the surface: where, how far, squeezed along which axis, width and amount.
    pullAt: { value: new T.Vector3() }, pullTo: { value: new T.Vector3() }, pullAxis: { value: new T.Vector3(1, 0, 0) }, pullShape: { value: new T.Vector2(.09, .6) },
  };
}
// How far the soft body under the pile gives way at p.
export const DENT = `
  uniform vec4 capA[${CAPS}], capB[${CAPS}];
  uniform float dentDepth, dentWidth; uniform vec4 handBall;
  float dent(vec3 p) {
    if (dentDepth <= 0. || distance(p, handBall.xyz) > handBall.w + 3. * dentWidth) return 0.;
    float s = 0.;
    for (int i = 0; i < ${CAPS}; i++) {
      vec3 a = capA[i].xyz, d = capB[i].xyz - a;
      float t = clamp(dot(p - a, d) / max(dot(d, d), 1e-8), 0., 1.);
      float gap = max(0., length(p - a - d * t) - capA[i].w) / dentWidth;
      s = max(s, exp(-gap * gap) * capB[i].w);
    }
    return s * dentDepth;
  }
  uniform vec3 pullAt, pullTo, pullAxis; uniform vec2 pullShape;
  // Tent the cloth towards the hand, narrow it along the squeezed axis and let tension folds run outwards.
  vec3 gather(vec3 p, inout vec3 n) {
    float h = length(pullTo);
    if (h < 1e-5) return p;
    vec3 r = p - pullAt, up = pullTo / h;
    r -= up * dot(r, up) * .7;
    float l = length(r), d = l / pullShape.x;
    if (d > 4.5) return p;
    float w = exp(-pow(d, 1.35));
    float a = atan(dot(r, pullAxis), dot(r, cross(up, pullAxis))), fold = sin(a * 7. + 1.1) * w * (1. - w);
    vec3 tuck = -pullAxis * dot(r, pullAxis) * pullShape.y * w;
    tuck -= n * min(0., dot(tuck, n));             // slide along the body, never into it
    n = normalize(n + r / max(l, 1e-5) * w * 1.35 * pow(max(d, 1e-4), .35) / pullShape.x * dot(pullTo, n));
    return p + pullTo * w + up * fold * h * .32 + tuck;
  }
  // Everything at once: where a point of the cloth ends up.
  vec3 settle(vec3 p, inout vec3 n) { vec3 q = gather(p, n); return q - n * dent(q); }`;

/** Shadow-pass material for a mesh that uses softHook, so its shadow moves with it. */
export function softDepth(press) {
  const m = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
  m.customProgramCacheKey = () => 'soft-depth';
  m.onBeforeCompile = s => {
    Object.assign(s.uniforms, press);
    s.vertexShader = DENT + '\n' + s.vertexShader.replace('#include <begin_vertex>', 'vec3 softN = normal; vec3 transformed = settle(position, softN);');
  };
  return m;
}

/** Let a mesh's own surface sink under the hand (cushions, the backing of the pile). */
export function softHook(press) {
  const h = s => {
    Object.assign(s.uniforms, press);
    s.vertexShader = DENT + '\n' + s.vertexShader
      .replace('#include <beginnormal_vertex>', 'vec3 softN = normal, softP = settle(position, softN); vec3 objectNormal = softN;')
      .replace('#include <begin_vertex>', 'vec3 transformed = softP;');
  };
  return hook('soft', h);
}

let strands;
function strandMap() {
  if (strands) return strands;
  const W = 128, H = 256, N = 4, c = document.createElement('canvas');
  c.width = W * N; c.height = H;
  const g = c.getContext('2d');
  let seed = 11;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let k = 0; k < N; k++) for (let i = 0; i < 12; i++) {
    const x0 = W * (k + .5 + (rnd() - .5) * .62), x1 = W * (k + .5 + (rnd() - .5) * .9), bow = (rnd() - .5) * 26;
    const top = H * (.02 + .42 * rnd() ** 1.3), tone = 165 + 90 * rnd(), w0 = 6 + 4 * rnd();
    for (let s = 0; s < 70; s++) {
      const t = s / 69, y = H - (H - top) * t, x = x0 + (x1 - x0) * t * t + bow * Math.sin(t * 3.1);
      const w = w0 * (1 - .8 * t ** 1.3);
      g.fillStyle = `rgb(${tone},${tone},${tone})`;
      g.beginPath(); g.ellipse(Math.min(W * (k + 1) - 5, Math.max(W * k + 5, x)), y, w / 2, 3.2, 0, 0, 7); g.fill();
    }
  }
  strands = new T.CanvasTexture(c);
  strands.colorSpace = T.NoColorSpace;
  strands.anisotropy = 4;
  strands.generateMipmaps = true;
  return strands;
}

/** Evenly scatter roots over a mesh. Comb direction follows dP/dV unless `comb` returns another one. */
function scatter(mesh, count, comb, mask) {
  const g = mesh.geometry, p = g.attributes.position, n = g.attributes.normal, t = g.attributes.uv, ix = g.index;
  const tris = (ix ? ix.count : p.count) / 3, area = new Float32Array(tris), id = k => ix ? ix.getX(k) : k;
  const a = new T.Vector3(), b = new T.Vector3(), c = new T.Vector3(), e1 = new T.Vector3(), e2 = new T.Vector3(), nn = new T.Vector3(), dir = new T.Vector3();
  let total = 0;
  for (let i = 0; i < tris; i++) {
    a.fromBufferAttribute(p, id(3 * i)); b.fromBufferAttribute(p, id(3 * i + 1)); c.fromBufferAttribute(p, id(3 * i + 2));
    total += area[i] = e1.subVectors(b, a).cross(e2.subVectors(c, a)).length() / 2;
  }
  const out = { pos: [], nor: [], comb: [], uv: [], rnd: [], area: total };
  let seed = 20261222, carry = 0;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < tris; i++) {
    carry += area[i] / total * count;
    const k = Math.floor(carry); carry -= k;
    if (!k) continue;
    const i0 = id(3 * i), i1 = id(3 * i + 1), i2 = id(3 * i + 2);
    a.fromBufferAttribute(p, i0); b.fromBufferAttribute(p, i1); c.fromBufferAttribute(p, i2);
    e1.subVectors(b, a); e2.subVectors(c, a);
    let u0 = 0, v0 = 0, du1 = 1, dv1 = 0, du2 = 0, dv2 = 1;
    if (t) { u0 = t.getX(i0); v0 = t.getY(i0); du1 = t.getX(i1) - u0; dv1 = t.getY(i1) - v0; du2 = t.getX(i2) - u0; dv2 = t.getY(i2) - v0; }
    const det = du1 * dv2 - du2 * dv1 || 1e-12;
    dir.copy(e2).multiplyScalar(du1 / det).addScaledVector(e1, -du2 / det).normalize();
    for (let q = 0; q < k; q++) {
      let r1 = rnd(), r2 = rnd();
      if (r1 + r2 > 1) { r1 = 1 - r1; r2 = 1 - r2; }
      const w = 1 - r1 - r2;
      const x = a.x + e1.x * r1 + e2.x * r2, y = a.y + e1.y * r1 + e2.y * r2, z = a.z + e1.z * r1 + e2.z * r2;
      nn.set(n.getX(i0) * w + n.getX(i1) * r1 + n.getX(i2) * r2, n.getY(i0) * w + n.getY(i1) * r1 + n.getY(i2) * r2, n.getZ(i0) * w + n.getZ(i1) * r1 + n.getZ(i2) * r2).normalize();
      if (mask && rnd() > mask(x, y, z, nn)) continue;
      const d = comb ? comb(x, y, z, nn, dir) : dir;
      out.pos.push(x, y, z); out.nor.push(nn.x, nn.y, nn.z); out.comb.push(d.x, d.y, d.z);
      out.uv.push(u0 + du1 * r1 + du2 * r2, v0 + dv1 * r1 + dv2 * r2);
      out.rnd.push(rnd(), rnd(), rnd(), rnd());
    }
  }
  return out;
}

const VERT = `
  attribute vec3 iPos, iNor, iComb; attribute vec2 iUv; attribute vec4 iRnd;
  uniform sampler2D touchMap, tintMap;
  uniform vec3 eye, sway;
  uniform float pileLength, pileWidth, lean, unruly, hasTint;
  varying float vT, vPress; varying vec2 vCell; varying vec3 vTint; vec3 clothN;
  ${DENT}
  vec3 strandAt(float t, float side, out vec3 dir) {
    vec4 touch = texture2D(touchMap, iUv);
    vPress = touch.r;
    vec3 N = normalize(iNor), base = settle(iPos, N), C = normalize(iComb - N * dot(iComb, N)), B = cross(N, C);
    clothN = N;
    // Slow waves across the cloth keep the nap from looking machine-made.
    float wave = sin(iPos.x * 23. + iPos.z * 17.) + sin(iPos.y * 31. - iPos.z * 13. + iPos.x * 7.);
    float a = wave * .22 + (iRnd.x - .5) * unruly;
    vec2 way = vec2(cos(a), sin(a));
    way = normalize(mix(way, touch.gb + way * .18, clamp(touch.a, 0., 1.)) + 1e-4);
    vec3 L = C * way.x + B * way.y;
    float len = pileLength * (.68 + .5 * iRnd.y) * (1. + .1 * wave);
    float up = mix(1. - lean * (.75 + .5 * iRnd.z), .07, vPress);
    float flat_ = sqrt(max(0., 1. - up * up));
    vec3 pos = base;
    pos += N * len * up * (t - .3 * t * t) / .85 + L * len * flat_ * (.55 * t + .45 * t * t);
    pos += sway * len * t * t;
    pos += (B * sin(t * 5. + iRnd.w * 6.28) * .05 + L * cos(t * 6. + iRnd.x * 6.28) * .03) * len * (1. - vPress);
    dir = normalize(N * up * (1. - .6 * t) + L * flat_ * (.55 + .9 * t));
    vec3 view = normalize(eye - pos);
    vec3 wide = normalize(cross(dir, view) + (B * (iRnd.w - .5) + N * (iRnd.z - .5)) * .7);
    return pos + wide * side * pileWidth * (.75 + .5 * iRnd.w) * (1. - .25 * t) * clamp(.55 + .45 * distance(eye, iPos), 1., 2.6);
  }`;

/**
 * Grow a pile on `mesh`.
 *   count, length, width   ribbons, metres
 *   lean 0..1, unruly      how far the nap lies over, how much directions scatter (radians)
 *   root, tip              colour at the base and the ends (linear RGB, multiplied by the mesh's map)
 *   comb, mask             optional per-root functions: direction, and probability of growing
 */
export class Pile {
  constructor(mesh, { count = 60000, length = .02, width = .007, lean = .45, unruly = .9, root = [.5, .48, .44], tip = [1, .985, .95], shade = .5, comb = null, mask = null, tint = mesh.material.map, chunks = 24, map = 1024, recover = 1.1, remember = 16 } = {}) {
    this.mesh = mesh;
    this.recover = recover; this.remember = remember; this.length = length; this.width = width;
    this.quality = 1; this.away = 1;
    this.press = pressUniforms();
    const data = scatter(mesh, count, comb, mask), n = data.pos.length / 3;
    this.count = n;
    this.uniforms = {
      ...this.press, touchMap: { value: null }, tintMap: { value: tint }, hasTint: { value: tint ? 1 : 0 }, strandMap: { value: strandMap() },
      eye: { value: new T.Vector3() }, sway: { value: new T.Vector3() }, pileLength: { value: length }, pileWidth: { value: width },
      lean: { value: lean }, unruly: { value: unruly }, rootTone: { value: new T.Vector3(...root) }, tipTone: { value: new T.Vector3(...tip) }, rootShade: { value: shade },
    };
    const mat = this.material = new T.MeshStandardMaterial({ roughness: 1, side: T.DoubleSide });
    mat.alphaToCoverage = true;
    mat.defines.LIVE_GAIN = '1.3';
    adopt(mat, hook('pile', s => {
      Object.assign(s.uniforms, this.uniforms);
      s.vertexShader = VERT + '\n' + s.vertexShader
        .replace('#include <shadowmap_pars_vertex>', '#include <shadowmap_pars_vertex>\nvarying vec3 vLight;' + VERTEX_LIGHT)
        // Fibres are too rough for reflections: diffuse light plus a soft glow at grazing angles.
        .replace('#include <fog_vertex>', `
          vec3 nV = normalize(transformedNormal);
          float graze = 1. - abs(dot(nV, normalize(-mvPosition.xyz)));
          // The live occlusion pass reads the ruffled surface as shade; make up for what it takes.
          vLight = studioLight(nV, iRnd.y) * (1. + .35 * graze * graze * graze) * mix(LIVE_GAIN, 1., still);`)
        .replace('#include <beginnormal_vertex>', `
          vec3 strandDir, strandPos = strandAt(position.y, position.x, strandDir);
          vT = position.y; vCell = vec2((floor(iRnd.z * 4.) + uv.x) * .25, uv.y);
          vTint = hasTint > .5 ? texture2D(tintMap, iUv).rgb : vec3(1.);
          // Fibres scatter light, so shade them mostly with the cloth's own normal.
          vec3 toEye = normalize(eye - strandPos), across = normalize(toEye - strandDir * dot(toEye, strandDir));
          vec3 objectNormal = normalize(clothN * 1.15 + across * .55 + strandDir * .25);`)
        .replace('#include <begin_vertex>', 'vec3 transformed = strandPos;');
      s.fragmentShader = `uniform sampler2D strandMap; uniform vec3 rootTone, tipTone; uniform float rootShade; varying vec3 vLight; varying float vT, vPress; varying vec2 vCell; varying vec3 vTint;\n` + s.fragmentShader
        .replace('#include <color_fragment>', `
          vec4 fibre = texture2D(strandMap, vCell);
          float lod = max(0., log2(max(length(dFdx(vCell) * vec2(512., 256.)), length(dFdy(vCell) * vec2(512., 256.)))));
          float depth = mix(vT, .55 + .35 * vT, vPress);
          diffuseColor.rgb = vTint * mix(rootTone, tipTone, smoothstep(0., .8, depth)) * mix(.72, 1.06, fibre.r / max(fibre.a, .05));
          diffuseColor.a = fibre.a * (1. + .3 * lod) * (1. - .7 * smoothstep(.55, 1., vT));
          diffuseColor.a = clamp((diffuseColor.a - .5) / max(1.4 * fwidth(diffuseColor.a), .3) + .5, 0., 1.);
          // Live frames resolve coverage with multisampling, stills by averaging random cut-outs.
          if (diffuseColor.a < (still > .5 ? ign(gl_FragCoord.xy + 5.588238 * noiseSeed + 31. * vT) : .06)) discard;`)
        .replace('#include <lights_fragment_begin>', '').replace('#include <lights_fragment_maps>', '').replace('#include <lights_fragment_end>', '')
        .replace('#include <normal_fragment_begin>', 'vec3 normal = normalize(vNormal); vec3 nonPerturbedNormal = normal;')
        // Light deep in the pile is mostly what survived many fibres.
        .replace('#include <opaque_fragment>', `outgoingLight = diffuseColor.rgb * vLight * mix(rootShade, 1., smoothstep(-.05, .7, depth));
          #include <opaque_fragment>`);
    }));
    const depth = this.depth = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
    depth.customProgramCacheKey = () => 'pile-depth';
    depth.onBeforeCompile = s => {
      Object.assign(s.uniforms, this.uniforms);
      s.vertexShader = VERT + '\n' + s.vertexShader.replace('#include <begin_vertex>', 'vec3 sd; vec3 transformed = strandAt(position.y, position.x, sd); vT = position.y; vCell = vec2((floor(iRnd.z * 4.) + uv.x) * .25, uv.y);');
      s.fragmentShader = 'uniform sampler2D strandMap; varying vec2 vCell;\n' + s.fragmentShader.replace('#include <map_fragment>', 'if (texture2D(strandMap, vCell).a < .5) discard;');
    };
    this.#build(data, n, chunks);
    this.#touch(map);
  }

  #build(d, n, chunks) {
    const seg = 3, pos = [], uv = [], idx = [];
    for (let i = 0; i <= seg; i++) for (const s of [-.5, .5]) { pos.push(s, i / seg, 0); uv.push(s + .5, i / seg); }
    for (let i = 0; i < seg; i++) { const k = 2 * i; idx.push(k, k + 1, k + 2, k + 2, k + 1, k + 3); }
    // Group roots into compact clusters so off-screen parts of a big object cost nothing.
    const box = new T.Box3();
    for (let i = 0; i < n; i++) box.expandByPoint({ x: d.pos[3 * i], y: d.pos[3 * i + 1], z: d.pos[3 * i + 2] });
    this.ball = box.getBoundingSphere(new T.Sphere());
    const size = box.getSize(new T.Vector3()), cell = Math.cbrt(size.x * size.y * size.z / chunks) || 1, bins = new Map();
    for (let i = 0; i < n; i++) {
      const k = [0, 1, 2].map(a => Math.floor((d.pos[3 * i + a] - box.min.getComponent(a)) / cell)).join();
      (bins.get(k) ?? bins.set(k, []).get(k)).push(i);
    }
    // In random order, so that drawing fewer of them thins the pile evenly.
    let seed = 7;
    for (const list of bins.values()) for (let i = list.length - 1; i > 0; i--) {
      seed = (seed * 16807) % 2147483647;
      const j = seed % (i + 1); [list[i], list[j]] = [list[j], list[i]];
    }
    this.group = new T.Group();
    const basePos = new T.Float32BufferAttribute(pos, 3), baseUv = new T.Float32BufferAttribute(uv, 2);
    for (const list of bins.values()) {
      const g = new T.InstancedBufferGeometry();
      g.setAttribute('position', basePos); g.setAttribute('uv', baseUv); g.setIndex(idx);
      g.setAttribute('normal', basePos);
      const pick = (src, w, Arr, norm) => {
        const out = new Arr(list.length * w);
        list.forEach((i, k) => { for (let c = 0; c < w; c++) out[w * k + c] = norm ? Math.round(src[w * i + c] * norm) : src[w * i + c]; });
        return new T.InstancedBufferAttribute(out, w, !!norm);
      };
      g.setAttribute('iPos', pick(d.pos, 3, Float32Array)); g.setAttribute('iUv', pick(d.uv, 2, Float32Array));
      g.setAttribute('iNor', pick(d.nor, 3, Int16Array, 32767)); g.setAttribute('iComb', pick(d.comb, 3, Int16Array, 32767));
      g.setAttribute('iRnd', pick(d.rnd, 4, Uint8Array, 255));
      g.instanceCount = list.length;
      const s = g.boundingBox = new T.Box3();             // a strand on its own is a metre long
      for (const i of list) s.expandByPoint({ x: d.pos[3 * i], y: d.pos[3 * i + 1], z: d.pos[3 * i + 2] });
      g.boundingSphere = s.getBoundingSphere(new T.Sphere());
      g.boundingSphere.radius += this.length;
      const m = new T.Mesh(g, this.material);
      m.customDepthMaterial = this.depth;
      m.receiveShadow = true;
      m.castShadow = false;
      m.userData.pile = true;
      m.renderOrder = -1;                        // before the cloth it hides
      this.group.add(m);
    }
    this.mesh.add(this.group);
  }

  #touch(size) {
    const make = () => new T.WebGLRenderTarget(size, size, { type: T.HalfFloatType, depthBuffer: false, minFilter: T.LinearFilter, magFilter: T.LinearFilter });
    this.maps = [make(), make()];
    this.uniforms.touchMap.value = this.maps[0].texture;
    this.move = Array.from({ length: CAPS }, () => new T.Vector3());
    const g = this.mesh.geometry;
    this.pass = new T.ShaderMaterial({
      side: T.DoubleSide, depthTest: false, depthWrite: false,
      uniforms: { ...this.press, prev: { value: null }, dt: { value: 0 }, pile: { value: this.length }, recover: { value: this.recover }, remember: { value: this.remember }, slide: { value: this.move } },
      vertexShader: `varying vec3 P, N; varying vec2 U;
        ${DENT}
        void main() { N = normal; P = gather(position, N); U = uv; gl_Position = vec4(uv * 2. - 1., 0., 1.); }`,
      fragmentShader: `varying vec3 P, N; varying vec2 U;
        uniform sampler2D prev; uniform float dt, pile, recover, remember; uniform vec3 slide[${CAPS}];
        uniform vec4 capA[${CAPS}], capB[${CAPS}];
        void main() {
          vec3 n = normalize(N);
          vec3 dx = dFdx(P), dy = dFdy(P); vec2 ux = dFdx(U), uy = dFdy(U);
          float det = ux.x * uy.y - uy.x * ux.y;
          vec3 c = (dy * ux.x - dx * uy.x) / (abs(det) < 1e-14 ? 1e-14 : det);
          c = normalize(c - n * dot(c, n)); vec3 b = cross(n, c);
          float press = 0.; vec3 lay = vec3(0.);
          for (int i = 0; i < ${CAPS}; i++) {
            vec3 a = capA[i].xyz, d = capB[i].xyz - a;
            float r = capA[i].w; if (r <= 0.) continue;
            float t = clamp(dot(P - a, d) / max(dot(d, d), 1e-8), 0., 1.);
            vec3 v = a + d * t - P;
            float h = dot(v, n); vec3 side = v - n * h; float l = length(side), R = r + .0025;
            if (h < -.03 || h > pile + R || l > R + .007) continue;
            float under = l < R ? h - sqrt(R * R - l * l) : h;
            float p = 1. - clamp(under / pile, 0., 1.);
            p *= 1. - smoothstep(R - .001, R + .007, l);
            // Fibres part sideways round a resting finger and lie along a sliding one.
            float speed = length(slide[i]);
            vec3 go = mix(-side / max(l, 1e-4) * smoothstep(0., r, l), slide[i] / max(speed, 1e-5), smoothstep(.01, .09, speed));
            lay += go * p; press = max(press, p);
          }
          vec4 old = texture2D(prev, U);
          vec2 dir = vec2(dot(lay, c), dot(lay, b));
          float k = clamp(press * 1.3, 0., 1.) * smoothstep(.02, .2, length(dir));
          vec2 way = mix(old.gb, normalize(dir + 1e-5), k);
          float keep = max(old.a * exp(-dt / remember), k);
          float held = old.r * exp(-dt / recover);
          gl_FragColor = vec4(max(press, held), way, keep);
        }`,
    });
    const m = new T.Mesh(g, this.pass);
    m.frustumCulled = false;
    this.scene = new T.Scene().add(m);
    this.cam = new T.OrthographicCamera();
  }

  /** Update contact and the nap. `caps` are world-space capsules { A, B, r }; `world` is not used. */
  update(renderer, caps, world, camera, dt, { dent = 0, width = .03, weight = null } = {}) {
    // Contact shapes live in the mesh's own frame, which may carry a transform below the object.
    const inv = this.mesh.matrixWorld.clone().invert(), v = new T.Vector3();
    let near = false;
    for (let i = 0; i < CAPS; i++) {
      const c = caps[i], A = this.press.capA.value[i], B = this.press.capB.value[i];
      if (!c) { A.set(9, 9, 9, 0); B.set(9, 9, 9, 0); continue; }
      v.copy(c.A).applyMatrix4(inv);
      const old = this.had ? new T.Vector3(A.x, A.y, A.z) : v.clone();
      A.set(v.x, v.y, v.z, c.r);
      this.move[i].copy(v).sub(old).divideScalar(Math.max(dt, 1e-3));
      v.copy(c.B).applyMatrix4(inv);
      B.set(v.x, v.y, v.z, weight ? weight(c, i) : 1);
    }
    this.had = true;
    const ball = this.press.handBall.value, box = new T.Box3();
    for (let i = 0; i < CAPS; i++) if (caps[i]) { const A = this.press.capA.value[i], B = this.press.capB.value[i]; box.expandByPoint(A); box.expandByPoint(B); }
    box.getCenter(v); ball.set(v.x, v.y, v.z, box.isEmpty() ? 0 : box.getSize(v).length() / 2 + .02);
    this.press.dentDepth.value = dent; this.press.dentWidth.value = width;
    const eye = this.uniforms.eye.value.setFromMatrixPosition(camera.matrixWorld).applyMatrix4(inv);
    this.away = Math.max(.05, eye.distanceTo(this.ball.center) - this.ball.radius * .6) * this.mesh.matrixWorld.getMaxScaleOnAxis();
    if (dt > 0) {
      const u = this.pass.uniforms, was = renderer.getRenderTarget(), auto = renderer.autoClear;
      u.prev.value = this.maps[0].texture; u.dt.value = dt;
      renderer.setRenderTarget(this.maps[1]);
      renderer.autoClear = true;
      renderer.setClearColor(0, 0);
      renderer.render(this.scene, this.cam);
      renderer.setRenderTarget(was);
      renderer.autoClear = auto;
      this.maps.reverse();
      this.uniforms.touchMap.value = this.maps[0].texture;
    }
    return near;
  }

  /**
   * Still frames show every tuft and let them cast shadows. Live frames may draw only a share
   * of them, each a little wider, when the pile is far away or frames run late (`quality`).
   */
  phase(still) {
    const k = still ? 1 : Math.min(1, this.quality * Math.max(.4, Math.min(1, 1.5 / this.away)));
    for (const m of this.group.children) {
      const g = m.geometry;
      m.castShadow = still;
      g.instanceCount = Math.ceil((g.userData.all ??= g.instanceCount) * k);
    }
    this.uniforms.pileWidth.value = this.width / Math.sqrt(k);
  }

  dispose() { for (const x of [...this.maps, this.pass, this.material, this.depth, ...this.group.children.map(m => m.geometry)]) x.dispose(); }
}
