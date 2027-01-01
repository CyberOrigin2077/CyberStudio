// 铁架雪树: a 91 cm flocked tree on a black iron stand, with red and gold balls.
//
// The snow and the powder it sheds, `Snow` and `Flurry`, also serve the slim tree next door.
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, wrapAt } from '../grips.js';
import { NOISE as SAWS } from '../kit/noise.js';
import { Pine } from '../kit/needles.js';
import { VERTEX_LIGHT, adopt, hook } from '../studio.js';

// ---------------------------------------------------------------- snow on the branches

const PER = 3;                                   // crumbs beside each patch, at most

// The noise of the kit takes the fraction of a big number. Neighbouring cells round it differently,
// and where it is close to 0 or 1 the surface tears. A wave there and back has no such jump.
const NOISE = SAWS.replace(/return fract\((.+)\);/, 'return abs(2. * fract($1) - 1.);');

// A patch lies over a short piece of branch and is lit like any solid thing. position = (side
// -1..1, along 0..1, 0): the side runs over the top from rim to rim. Its outline swells and
// breaks with noise that belongs to the branch, so neighbouring patches meet without a seam.
// Crumbs are small lumps along its rims: position = (a point of the unit sphere).
const LIE = caps => `
  attribute vec4 iPiece, iLoad;
  uniform highp sampler2D bend;
  uniform float needle; uniform vec4 fist; uniform int parts;
  uniform vec4 capA[ ${caps} ]; uniform vec3 capB[ ${caps} ];
  ${NOISE}
  vec3 row(int i) { return texelFetch(bend, ivec2(int(iPiece.x + .5), i), 0).xyz; }
  vec3 branch(float t, out vec3 X, out vec3 Y, out vec3 G) {
    vec3 b = row(1), c = row(2);
    G = normalize(b + 2. * t * c); X = normalize(cross(G, vec3(0., 1., 0.)) + vec3(1e-4, 0., 0.)); Y = cross(X, G);
    return row(0) + t * (b + t * c);
  }
  // A number that sets branches apart. It stays small, or fine grain would drown in rounding.
  float own() { return fract(iPiece.x * .618034) * 3.; }
  // At s metres along the branch: how much lies there, 0 to 1, and how far that reaches to a side and up.
  float much(float s, float on) {
    float load = mix(iLoad.x, iLoad.y, on);
    return smoothstep(.10, .80, load * 1.15 + (cloud(vec3(s * 70., own() * 60., 1.5)) - .5) * .6) * smoothstep(0., .2, load) * sqrt(clamp(s / .008, 0., 1.) * clamp((iPiece.w + .005 - s) / .010, 0., 1.));
  }
  float brim(float s, float side) { float o = side > 0. ? 5.5 : 9.5; return needle * (.34 + .40 * cloud(vec3(s * 90., own() * 60., o)) + .42 * cloud(vec3(s * 260., own() * 60., o + 7.))); }
  float high(float s) { return needle * (.29 + .34 * cloud(vec3(s * 62., own() * 60., 13.5))); }
  // Fingers press it aside.
  vec3 yield(vec3 p) {
    if (distance(p, fist.xyz) > fist.w) return p;
    for (int i = 0; i < parts; i++) {
      float r = capA[ i ].w;
      vec3 d = capB[ i ] - capA[ i ].xyz, e = p - capA[ i ].xyz;
      e -= d * clamp(dot(e, d) / max(dot(d, d), 1e-8), 0., 1.);
      float l = length(e);
      if (l < r) p += e * ((r - l) / max(l, 1e-5));
    }
    return p;
  }`;
const PATCH = `
  // The point, and its place in the snow for the grain: along the branch, across, and high.
  vec3 lie(vec3 code, out vec3 place) {
    float t = mix(iPiece.y, iPiece.z, code.y), s = t * iPiece.w, a = code.x * 2.1, fat = much(s, code.y);
    vec3 X, Y, G, at = branch(t, X, Y, G);
    vec2 size = fat * vec2(brim(s, code.x), high(s)), q = size * vec2(sin(a), cos(a) + .22);
    place = vec3(s + own(), q);
    float bump = ((cloud(place * 105.) - .5) * .0040 + (cloud(place * 230.) - .5) * .0016) * fat;
    q += normalize(vec2(sin(a) * size.y, cos(a) * size.x) + 1e-6) * bump;
    return at + X * q.x + Y * q.y;
  }`;
const CRUMB = `
  attribute vec4 iSpot;
  vec3 lie(vec3 code, out vec3 place) {
    float t = mix(iPiece.y, iPiece.z, iSpot.x), s = t * iPiece.w, fat = much(s, iSpot.x);
    vec3 X, Y, G, at = branch(t, X, Y, G);
    place = iSpot.xyz * vec3(7., 3., 5.) + code * iSpot.w;
    vec3 p = code * vec3(1.2, .7, 1.05) * iSpot.w * smoothstep(.1, .5, fat) * (.40 + 1.15 * cloud(code * 1.6 + iSpot.xyz * 37.) + .55 * (cloud(code * 3.9 + iSpot.xyz * 37.) - .5));
    return at + X * (iSpot.y * fat * brim(s, iSpot.y) + p.x) + Y * (iSpot.z * fat * high(s) + p.y) + G * p.z;
  }`;

// What snow looks like: lumps, crumbs and grains, a ragged hem, and light that goes on a little way
// inside, so that small dents never turn black. Live frames get a little more of it, or the tree would
// brighten as the still builds up. vRim = (0 in the middle to 1 at the hem, share of sky).
const powder = s => {
  s.fragmentShader = `varying vec3 vPlace; varying vec2 vRim;
    ${NOISE}
    // Three sizes of noise, those too fine to see left out; askew so that they do not follow its cells.
    vec3 snowBits(vec3 p, vec3 deep) {
      p = mat3(.80, .36, -.48, -.60, .48, -.64, 0., .80, .60) * p + .37;
      return vec3(cloud(p * 410.), deep.y > 0. ? cloud(p * 1250.) : .5, deep.z > 0. ? cloud(p * 3900.) : .5);
    }
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      vec3 stepX = dFdx(vPlace), stepY = dFdy(vPlace);
      float foot = length(stepX) + length(stepY);
      vec3 deep = vec3(.00100, .00034, .00009) * (1. - smoothstep(vec3(.0009, .0003, .0001), vec3(.0030, .0010, .00034), vec3(foot))), bits = snowBits(vPlace, deep);
      if (vRim.x + (bits.x - .5) * .24 * (1. - smoothstep(.0016, .0036, foot)) + (bits.y - .5) * .18 > .90) discard;
      diffuseColor.rgb = mix(vec3(.76, .775, .795), vec3(.50, .55, .58), smoothstep(.5, 1.05, vRim.x)) * (.84 + .14 * bits.x + .12 * bits.y);`)
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      if (deep.x > 0.) {
        vec3 dx = -dFdx(vViewPosition), dy = -dFdy(vViewPosition), r1 = cross(dy, normal), r2 = cross(normal, dx);
        float det = dot(dx, r1);
        normal = normalize(abs(det) * normal - sign(det) * (dot(snowBits(vPlace + stepX, deep) - bits, deep) * r1 + dot(snowBits(vPlace + stepY, deep) - bits, deep) * r2));
      }`)
    .replace('#include <lights_fragment_end>', `#include <lights_fragment_end>
      #pragma unroll_loop_start
      for (int i = 0; i < NUM_DIR_LIGHTS; i ++) {
        reflectedLight.directDiffuse += BRDF_Lambert(material.diffuseColor) * directionalLights[ i ].color * lit[ i ] * (.92 * max(0., (dot(normal, directionalLights[ i ].direction) + .3) / 1.3) - max(0., dot(normal, directionalLights[ i ].direction)));
      }
      #pragma unroll_loop_end`)
    .replace('#include <aomap_fragment>', `
      float air = sqrt(clamp(vRim.y * 2.2, 0., 1.));
      reflectedLight.indirectDiffuse *= mix(.5 + .9 * air, air, still); reflectedLight.directDiffuse *= mix(1.05 + .3 * air, .92 + .08 * air, still);`);
};

/** Snow as a mesh of its own, such as a mound. */
export const heap = hook('snow-heap', s => {
  s.vertexShader = 'varying vec3 vPlace; varying vec2 vRim;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvPlace = position; vRim = vec2(0., 1.);');
  powder(s);
  // A wide white floor would outshine the tree.
  s.fragmentShader = s.fragmentShader.replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\ndiffuseColor.rgb *= .74 + .16 * cloud(vPlace * 60.);');
});

/** A dusting on whatever faces up. */
export const dusted = hook('snow-dusted', s => {
  s.vertexShader = 'varying vec4 vDust;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvDust = vec4(position, objectNormal.y);');
  s.fragmentShader = 'varying vec4 vDust;\n' + NOISE + '\n' + s.fragmentShader
    .replace('#include <color_fragment>', `#include <color_fragment>
      float white = smoothstep(.45, .62, vDust.w * .62 + .5 * (cloud(vDust.xyz * 330.) - .5) + .4 * (cloud(vDust.xyz * 1300.) - .5));
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.74, .755, .775) * (.85 + .25 * cloud(vDust.xyz * 1700.)), white);`)
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = mix(roughnessFactor, 1., white);')
    .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
      #ifdef USE_CLEARCOAT
        material.clearcoat *= 1. - white;
      #endif`);
});

// Every shape comes in three finenesses, near, far and for shadows, each a stretch of one index.
const merge = shapes => {
  const pos = [], idx = [], range = shapes.map(([p, i]) => { const o = pos.length / 3, from = idx.length; pos.push(...p); idx.push(...i.map(x => x + o)); return [from, i.length]; });
  return { pos, idx, range };
};
const blob = detail => {
  const g = new T.OctahedronGeometry(1, detail), at = new Map(), pos = [], idx = [], p = g.attributes.position;
  for (let i = 0; i < p.count; i++) {
    const v = [p.getX(i), p.getY(i), p.getZ(i)], key = v.map(x => x.toFixed(4)).join();
    if (!at.has(key)) { at.set(key, pos.length / 3); pos.push(...v); }
    idx.push(at.get(key));
  }
  return [pos, idx.reverse()];                   // the frame of a branch is left-handed
};
const sheet = (across, along) => {
  const pos = [], idx = [];
  for (let j = 0; j <= along; j++) for (let i = 0; i <= across; i++) {
    pos.push(i / across * 2 - 1, j / along, 0);
    if (i < across && j < along) { const o = j * (across + 1) + i, u = o + across + 1; idx.push(o, o + 1, u, u, o + 1, u + 1); }
  }
  return [pos, idx];
};

export class Snow {
  /** `size`: how wide and high it lies, compared with what suits needles of this length. */
  constructor({ root }, pine, size = 1) {
    const table = root.getObjectByName('Snow'), { _a: { array: a, count }, _b: { array: b } } = table.geometry.attributes;
    table.removeFromParent();
    this.pine = pine; this.table = { a, b };
    const { hand, limbs, leaves } = pine;
    this.uniforms = { ...hand.uniforms, bend: { value: limbs.map }, needle: { value: leaves.needle * size }, fist: { value: new T.Vector4(0, 9, 0, 0) }, parts: { value: 0 } };
    // The kit's own pillows would lie in the same place.
    const { shape } = leaves, { snow } = leaves.uniforms;
    leaves.shape = (i, n) => { const s = snow.value; snow.value = 0; const range = shape(i, n); snow.value = s; return range; };

    this.press = leaves.press;
    this.shapes = [];
    this.#lay('patch', PATCH, merge([sheet(10, 12), sheet(6, 7), sheet(4, 3)]), { iPiece: a, iLoad: b }, ['vec3(position.x + .12, position.yz)', 'vec3(position.x - .12, position.yz)', 'position + vec3(0., .06, 0.)', 'position - vec3(0., .06, 0.)'], 'abs(position.x)');
    // Crumbs: some to every patch, more where more lies.
    const dice = n => { const x = Math.sin(n * 12.9898) * 43758.5453; return x - Math.floor(x); }, of = [], spot = [];
    for (let i = 0; i < count; i++) for (let j = 0; j < PER; j++) {
      const q = 7 * (i * PER + j), load = (b[4 * i] + b[4 * i + 1]) / 510;
      if (dice(q) > load * 1.5) continue;
      of.push(i);
      spot.push(dice(q + 1), (dice(q + 2) < .5 ? -1 : 1) * (.72 + .34 * dice(q + 3)), .1 + .5 * dice(q + 4), .0014 + .0030 * dice(q + 5) ** 2);
    }
    const pick = (x, T_) => T_.from(of.flatMap(i => [...x.subarray(4 * i, 4 * i + 4)]));
    this.#lay('crumb', CRUMB, merge([blob(2), blob(1), blob(0)]), { iPiece: pick(a, Float32Array), iLoad: pick(b, Uint8Array), iSpot: new Float32Array(spot) }, null, '0.');
  }

  /** Instances of one shape; `beside` are the codes of four neighbours for the slope of the surface, right, left, on and back. */
  #lay(name, own, { pos, idx, range }, each, beside, rim) {
    const g = new T.InstancedBufferGeometry(), position = new T.Float32BufferAttribute(pos, 3), code = LIE(this.uniforms.capA.value.length) + own;
    g.setAttribute('position', position); g.setAttribute('normal', position); g.setIndex(idx);
    for (const [k, x] of Object.entries(each)) g.setAttribute(k, new T.InstancedBufferAttribute(x, 4, x instanceof Uint8Array));
    g.instanceCount = each.iPiece.length / 4;
    const m = adopt(new T.MeshStandardMaterial({ color: 0xffffff, roughness: 1, side: beside ? T.DoubleSide : T.FrontSide }), hook('snow-' + name, s => {
      Object.assign(s.uniforms, this.uniforms);
      // Sampled inside the triangle: the folds are so steep that a value from just outside would show as a dark seam.
      const lit = 'centroid varying vec4 vLit;\n';
      s.vertexShader = lit + code + '\nvarying vec3 vPlace; varying vec2 vRim;\n' + s.vertexShader
        .replace('#include <beginnormal_vertex>', `
          vec3 beside, at = lie(position, vPlace), objectNormal;
          ${beside ? `objectNormal = normalize(cross(lie(${beside[0]}, beside) - lie(${beside[1]}, beside), lie(${beside[2]}, beside) - lie(${beside[3]}, beside)) + vec3(0., 1e-9, 0.));`
            : 'vec3 X, Y, G; branch(iPiece.y, X, Y, G); objectNormal = normalize(X * position.x + Y * position.y * 1.4 + G * position.z);'}
          vRim = vec2(${rim}, mix(iLoad.z, iLoad.w, .5));`)
        .replace('#include <begin_vertex>', 'vec3 transformed = yield(at);')
        .replace('#include <shadowmap_pars_vertex>', '#include <shadowmap_pars_vertex>\n' + VERTEX_LIGHT)
        // Its own bumps are for the shading: as shadows on itself they would only be noise. Live frames
        // look up the shadows here, not per pixel, where so few samples lie on the snow like gauze.
        .replace('#include <shadowmap_vertex>', `
          worldPosition.xyz += (still < .5 ? .009 : .0035) * inverseTransformDirection(transformedNormal, viewMatrix);
          #include <shadowmap_vertex>
          if (still < .5) {
            #pragma unroll_loop_start
            for (int i = 0; i < NUM_DIR_LIGHT_SHADOWS; i ++) {
              vLit[ i ] = directionalLights[ i ].color.g > 0. ? vertexShadow(directionalShadowMap[ i ], 1. / directionalLightShadows[ i ].shadowMapSize.x, directionalLightShadows[ i ].shadowBias, directionalLightShadows[ i ].shadowRadius, vDirectionalShadowCoord[ i ], own() * 9.) : 1.;
            }
            #pragma unroll_loop_end
          }`);
      powder(s);
      s.fragmentShader = lit + s.fragmentShader.replace('#include <lights_fragment_begin>', T.ShaderChunk.lights_fragment_begin.replace(/still < \.5 && [^?]+\? 0\. : getShadow/, 'still < .5 ? vLit[ i ] : getShadow'));
    }));
    const mesh = new T.Mesh(g, m), d = mesh.customDepthMaterial = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
    d.customProgramCacheKey = () => 'snow-depth-' + name;
    d.onBeforeCompile = s => { Object.assign(s.uniforms, this.uniforms); s.vertexShader = code + '\n' + s.vertexShader.replace('#include <begin_vertex>', `
      vec3 place, X, Y, G, transformed = lie(position, place);
      ${beside ? '// A little smaller, so that its coarse faces stay under the surface they darken.\n      transformed = mix(transformed, branch(mix(iPiece.y, iPiece.z, position.y), X, Y, G), .16);' : ''}`); };
    mesh.castShadow = mesh.receiveShadow = true;
    mesh.frustumCulled = false;
    // Crumbs are less than two pixels wide at a millimetre each.
    const shape = { level: 0, far: beside ? Infinity : .0011, show: level => g.setDrawRange(...range[level]) };
    mesh.onBeforeShadow = () => shape.show(this.still ? shape.level : 2);
    mesh.onAfterShadow = () => shape.show(shape.level);
    this.shapes.push(shape);
    this.pine.loose.add(mesh);
  }

  /** Before live frames and before stills: how fine the snow has to be for this view. */
  phase(still) {
    const { studio } = this.pine, cam = studio.camera, foot = 2 * Math.tan(cam.fov * Math.PI / 360) * cam.position.distanceTo(studio.focus) / (still ? studio.H : studio.main.height);
    this.still = still;
    for (const o of this.shapes) o.show(o.level = foot < (still ? .0009 : .0005) ? 0 : foot < o.far ? 1 : 2);
  }
  /** Where the hand is. It gives way to the hand like the needles. */
  meet(play) {
    const { near, span } = this.pine.hand;
    this.uniforms.fist.value.set(near.x, near.y, near.z, span + .03);
    this.uniforms.parts.value = play.capsules.length;
  }
  update() {}
}

// ---------------------------------------------------------------- powder

const MOST = 420;                                // grains in the air at once
const FADE = .32;                                // seconds a grain takes to melt away on the floor
const p0 = new T.Vector3(), p1 = new T.Vector3(), p2 = new T.Vector3();

/**
 * Powder off the branches that shake. It falls in the room, not with the tree, tumbling down over the
 * wider branches below, and is gone soon after.
 */
export class Flurry {
  constructor({ studio }, pine, { a, b }) {
    Object.assign(this, { studio, pine, alive: 0, next: 0, seed: 1, hand: new T.Vector3(), wait: 0 });
    // The patches of each branch, and how much snow it has to shed.
    this.of = Array.from({ length: pine.limbs.n }, () => []);
    this.holds = new Float32Array(pine.limbs.n);
    for (let i = 0; i < a.length; i += 4) { this.of[a[i]].push(i); this.holds[a[i]] += (a[i + 2] - a[i + 1]) * a[i + 3] * (b[i] + b[i + 1]) / 510; }
    this.patches = a;
    this.v = new Float32Array(3 * MOST); this.age = new Float32Array(MOST).fill(9); this.down = new Float32Array(MOST); this.drag = new Float32Array(MOST); this.out = new Float32Array(2 * MOST);
    const g = new T.BufferGeometry();
    this.at = g.setAttribute('position', new T.BufferAttribute(new Float32Array(3 * MOST), 3).setUsage(T.DynamicDrawUsage)).attributes.position;
    this.look = g.setAttribute('grain', new T.BufferAttribute(new Float32Array(2 * MOST), 2).setUsage(T.DynamicDrawUsage)).attributes.grain;
    this.high = { value: 1 };
    this.mesh = new T.Points(g, new T.ShaderMaterial({
      uniforms: { high: this.high }, transparent: true, depthWrite: false, toneMapped: false,
      vertexShader: `attribute vec2 grain; uniform float high; varying float there, own;
        void main() {
          own = float(gl_VertexID);
          gl_Position = projectionMatrix * viewMatrix * vec4(position, 1.);
          // A grain never gets smaller than a pixel and a half; it fades instead.
          float px = grain.x * projectionMatrix[ 1 ][ 1 ] * high / gl_Position.w, size = max(px, 1.5);
          there = grain.y * min(1., px * px / (size * size) * 1.6);
          gl_PointSize = size;
        }`,
      fragmentShader: `varying float there, own;
        void main() {
          vec2 q = gl_PointCoord * 2. - 1.;
          float a = atan(q.y, q.x), r = dot(q, q) * (1.25 + .45 * sin(2. * a + own) + .3 * sin(3. * a + own * 2.3));
          if (r > 1.) discard;
          gl_FragColor = vec4(vec3(.66, .68, .71) * (1. - .45 * smoothstep(-.6, 1., q.x * .5 + q.y)), there * smoothstep(1., .45, r));
        }`,
    }));
    this.mesh.frustumCulled = false;
    this.mesh.visible = false;
  }
  #dice() { this.seed = (this.seed * 16807) % 2147483647; return this.seed / 2147483647; }

  /** `busy`: the branches move. Returns true while they do and while any grain is still about. */
  update(dt, play, busy) {
    if (dt > 0) {
      // When the object comes on set, the hand jumps to its place and brushes the tree: nothing falls for that.
      this.wait = this.hand.distanceTo(play.pos) > .3 ? 1.5 : this.wait - dt;
      this.hand.copy(play.pos);
      // Branches at rest keep the last shake they had, so ask whether they move at all.
      if (busy && this.wait <= 0) this.#shed(dt, play);
      this.#fall(dt, busy ? 1.5 : 0);
    }
    this.high.value = this.studio.main.height;
    this.mesh.visible = this.alive > 0;
    return busy || this.mesh.visible;
  }

  #shed(dt, { mode, world, item: { body } }) {
    // A stroke shakes few branches and those only a little, but they are what one looks at.
    const { limbs } = this.pine, { shake, n } = limbs, [calm, rate] = mode === 'touch' ? [.010, 9000] : [.035, 700];
    const loose = k => Math.max(0, shake[k] - calm) * this.holds[k], jolt = x => x + (this.#dice() - .5) * .22;
    let sum = 0;
    for (let k = 0; k < n; k++) sum += loose(k);
    for (let left = Math.min(sum * rate * dt, 7) + this.#dice(); left >= 1; left--) {
      // Which branch: the harder it shakes and the more it carries, the likelier.
      let r = this.#dice() * sum, k = 0;
      while (k < n - 1 && (r -= loose(k)) > 0) k++;
      const own = this.of[k];
      if (!own.length) continue;
      const i = own[Math.floor(this.#dice() * own.length)], j = this.next, a = this.patches;
      this.next = (j + 1) % MOST;
      limbs.point(k, Math.min(1, a[i + 1] + (a[i + 2] - a[i + 1]) * this.#dice()), p0);
      p0.x += (this.#dice() - .5) * .016; p0.y += .002; p0.z += (this.#dice() - .5) * .016;
      p2.set(p0.x, 0, p0.z).normalize().transformDirection(world);
      p0.applyMatrix4(world);
      p1.crossVectors(body.w, p1.copy(p0).sub(body.x)).add(body.v).multiplyScalar(body.asleep ? 0 : .5);
      this.at.setXYZ(j, p0.x, p0.y, p0.z);
      this.v[3 * j] = jolt(p1.x); this.v[3 * j + 1] = jolt(p1.y); this.v[3 * j + 2] = jolt(p1.z);
      const big = this.#dice() ** 2.2, far = .22 + .30 * big;
      this.look.setXY(j, .0011 + .0032 * big, 0);
      this.drag[j] = 9.81 / (.55 + .85 * big);    // the finer, the slower it sinks
      this.out[2 * j] = p2.x * far; this.out[2 * j + 1] = p2.z * far;
      this.age[j] = 0; this.down[j] = 0;
    }
  }

  /** Grains that have been in the air for `long` seconds disperse. */
  #fall(dt, long) {
    const { at, v, age, down, drag, look, out } = this;
    this.alive = 0;
    for (let j = 0; j < MOST; j++) {
      if (age[j] >= 9) continue;
      age[j] += dt;
      const i = 3 * j, slow = Math.exp(-drag[j] * dt), sink = -9.81 / drag[j], x = out[2 * j], z = out[2 * j + 1];
      if (!down[j]) {
        v[i] = x + (v[i] - x) * slow; v[i + 1] = sink + (v[i + 1] - sink) * slow; v[i + 2] = z + (v[i + 2] - z) * slow;
        const y = at.getY(j) + v[i + 1] * dt;
        at.setXYZ(j, at.getX(j) + (v[i] + .035 * Math.sin(age[j] * 5 + j)) * dt, Math.max(.0008, y), at.getZ(j) + (v[i + 2] + .035 * Math.cos(age[j] * 4 + 2 * j)) * dt);
        if (y <= .0008 || age[j] > long) down[j] = age[j];
      }
      const left = down[j] ? 1 - (age[j] - down[j]) / FADE : Math.min(1, age[j] / .04);
      look.setY(j, Math.max(0, left));
      if (left <= 0) age[j] = 9; else this.alive++;
    }
    at.needsUpdate = look.needsUpdate = true;
  }
}

// Its highest red ball, which hangs from the bough called "tip" on a wire hook.
const BALL = [-.0930, .5518, .0236];
// What the hand feels. The glass balls have plainer shapes for it in Blocks: their own fine mesh
// would take a quarter of the time of every frame.
const SOLID = ['Stand', 'Feet', 'Blocks'];

export default {
  key: 'snow-tree-mini', name: '铁架雪树', url: 'assets/objects/snow-tree-mini.glb',
  tips: {
    hold: '手伸进枝叶握住铁杆，把整棵雪树提起来，枝条从手边弹开',
    pinch: '两根手指捏住一颗红球，整棵树就吊在这颗球下面晃',
    touch: '顺着枝条往下抚，针叶弯下去又弹回来，抖落一点雪粉',
  },
  mass: 1.3, scale: .5, hz: 1.1, damp: .28, lift: .17, liftTime: .6,
  view: { yaw: .1, pitch: .13, dist: 1.8, target: [0, .61, 0] },
  lifted: { yaw: .1, pitch: .10, dist: 3.1, target: [0, .55, 0] },
  thumb: { yaw: .1, pitch: .1, room: 1 },
  body: { com: [0, .30, 0], steady: true, upright: 9, friction: .6, bounce: .12 },
  collide: m => m.name === 'Crown' || SOLID.includes(m.name),
  soft: { touch: -.02, press: -.035, grip: 0 },
  stroke: { smooth: .05, tilt: 14, lean: [.60, -.45, -.65] },           // the forearm comes from the side and never points at the viewer
  grips: [
    // The thumb is held wide: on its usual way it would brush through the pole.
    wrapAt({ at: [0, .713, 0], axis: [0, 1, 0], palm: [0, 0, 1], radius: .0062, hover: .12, wedge: .026, thumb: [-70, -30] }),
    // It comes in and leaves from above, clear of the balls below that swing past when the tree drops.
    pinchAt({
      at: BALL, axis: [.86, -.50, .10], dir: [-.28, 0, .96], approach: [-.28, -.34, .90], width: .0406, hz: .55, damp: .2, hover: .06, hinge: { axis: [0, 0, 1], free: 1, drag: 1.4 },
      pins: { tip: 1, ball: 1 }, gather: { base: BALL, axis: [0, 0, 1], height: 0, squeeze: 0, stretch: .022 },
    }),
  ],
  finish(m) {
    if (m.name === 'Red') Object.assign(m, { clearcoat: .85, clearcoatRoughness: .03 });
    if (['Red', 'Gold', 'Cap'].includes(m.name)) m.userData.mirror = true;
  },
  build(ctx) {
    const pine = new Pine(ctx, { snow: .8, solid: SOLID }), snow = new Snow(ctx, pine), flurry = new Flurry(ctx, pine, snow.table), { limbs, extras: { loose, piles } } = pine, { hung } = limbs;
    return {
      loose: [...loose, flurry.mesh], piles: [...piles, snow], pine, flurry,
      hooks: pine.hooks({ RedBalls: pine.nestle, GoldBalls: pine.nestle, Caps: pine.nestle }),
      update(dt, play) {
        // The balls push needles aside when the tree swings. Under a stroking hand they hardly move, but
        // all branches around them would have to be searched again in every frame.
        limbs.hung = play.mode === 'touch' ? [] : hung;
        const busy = pine.update(dt, play);
        snow.meet(play);
        return flurry.update(dt, play, busy);
      },
    };
  },
};
