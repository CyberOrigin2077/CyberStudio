// 雏菊花瓶: a white vase with a loose bunch of white flowers. The upper of the two large ones can be
// drawn out by its stem. tools/export/daisy.py says what the meshes carry for the shaders.
//
// Everything that grows rides on `limbs`, curves that swing as springs: stems, stalks, leaves, the neck
// of a flower, each large petal. The vertex shader bends the meshes along them and lets petals and
// blades give way to the fingers.
import * as T from '../../vendor/three/three.module.js';
import { bvhOf } from '../bvh.js';
import { pinchAt, wrapAt } from '../grips.js';
import { NOISE } from '../kit/noise.js';
import { WHITE, glazed, porcelain } from '../kit/porcelain.js';
import { hook } from '../studio.js';

const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);
const { smoothstep } = T.MathUtils;

const RIM = .168, MOUTH = .0318, OUTSIDE = .0415;  // height of the lip, how far from the axis a stem may stand in it, and beside it
const CAPS = 20;                                 // 16 finger links, 2 for the palm, forearm and cuff
const SETTLE = .9;                               // seconds from standstill until nothing moves any more

// ---------------------------------------------------------------- shaders

// `bend` holds a column per limb: rows 0-2 the curve c0 + c1 t + c2 t^2 as it is now, 3-5 at rest.
const SWAY = `
  attribute vec2 limb; attribute vec4 tone;
  uniform highp sampler2D bend;
  uniform vec4 capA[ ${CAPS} ]; uniform vec3 capB[ ${CAPS} ]; uniform vec4 handAt;
  vec3 row(int r) { return texelFetch(bend, ivec2(int(limb.x + .5), r), 0).xyz; }
  vec3 spin(vec4 q, vec3 v) { return v + 2. * cross(q.xyz, cross(q.xyz, v) + q.w * v); }
  vec3 sway(vec3 p, inout vec3 n) {
    if (limb.x > -.5) {
      float t = limb.y;
      vec3 b = row(1), c = row(2), b0 = row(4), c0 = row(5), way = normalize(b + 2. * t * c), was = normalize(b0 + 2. * t * c0);
      vec4 q = normalize(vec4(cross(was, way), 1. + dot(was, way)));
      p = row(0) + t * (b + t * c) + spin(q, p - row(3) - t * (b0 + t * c0));
      n = spin(q, n);
    }
    if (tone.b > 0.) {
      // Out of the way of the fingers, and a little before they touch.
      vec3 w = (modelMatrix * vec4(p, 1.)).xyz, from = w;
      if (distance(w, handAt.xyz) < handAt.w) {
        for (int i = 0; i < ${CAPS}; i++) {
          vec3 d = capB[ i ] - capA[ i ].xyz, e = w - capA[ i ].xyz;
          e -= d * clamp(dot(e, d) / max(dot(d, d), 1e-8), 0., 1.);
          float l = length(e), gap = (l - capA[ i ].w) / .0014;
          if (gap < 4.) w += e / max(l, 1e-5) * (log(1. + exp(gap)) - gap) * .0014;
        }
        p += tone.b * (w - from) * mat3(modelMatrix);
      }
    }
    return p;
  }`;

// What every growing thing shares: it sways, and it is thin. Light comes through it from behind, and the
// place its shadow is looked up at moves towards the lamp, whichever side that is on.
const THIN = `
  #if defined( USE_SHADOWMAP ) && NUM_DIR_LIGHT_SHADOWS > 0
    vec3 shadowN = inverseTransformDirection(transformedNormal, viewMatrix);
    #pragma unroll_loop_start
    for ( int i = 0; i < NUM_DIR_LIGHT_SHADOWS; i ++ ) {
      vDirectionalShadowCoord[ i ] = directionalShadowMatrix[ i ] * (worldPosition + vec4(shadowN * directionalLightShadows[ i ].shadowNormalBias * (dot(shadowN, vec3(directionalShadowMatrix[ i ][ 0 ][ 2 ], directionalShadowMatrix[ i ][ 1 ][ 2 ], directionalShadowMatrix[ i ][ 2 ][ 2 ])) > 0. ? -1. : 1.), 0.));
    }
    #pragma unroll_loop_end
  #endif`;
const patched = (chunk, ...changes) => changes.reduce((text, [part, by]) => {
  if (!text.includes(part)) throw new Error('The studio changed: ' + part);
  return text.replaceAll(part, by);
}, T.ShaderChunk[chunk]);
const CAST = 'directLight.color *= lit[ i ];', FALL = 'RE_Direct( directLight, geometryPosition, geometryNormal, geometryViewDir, geometryClearcoatNormal, material, reflectedLight );';
const LIGHT = patched('lights_fragment_begin', ['still < .5 && dot( geometryNormal, directLight.direction ) < -.12 ? 0. : ', ''], [CAST, `lit[ i ] = mix( leak, 1., lit[ i ] );\n\t\t${CAST}`],
  [FALL, `${FALL}\n\t\treflectedLight.directDiffuse += directLight.color * glow * max( 0., - dot( geometryNormal, directLight.direction ) ) * RECIPROCAL_PI;`]);

// In moving pictures a shadow is made of twelve samples, and its grain shows on white. More of them than
// the studio has points for: worked out on the spot.
const calm = (s, taps) => {
  s.fragmentShader = `#define SHADOW_TAPS ${taps}\n` + s.fragmentShader.replace('#include <shadowmap_pars_fragment>',
    patched('shadowmap_pars_fragment', ['SPIRAL[ i ]', 'golden( i )'], ['const vec2 SPIRAL', 'vec2 golden( int i ) { float a = 2.39996323 * float( i ); return vec2( cos( a ), sin( a ) ); }\n  const vec2 SPIRAL']));
};
// The petals over the lip let light through on to the glaze: their shadow is a tint there and not soot.
const below = hook('daisy-vase', s => {
  s.vertexShader = 'varying float vHigh;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvHigh = position.y;');
  s.fragmentShader = 'varying float vHigh;\n' + s.fragmentShader.replace('#include <lights_fragment_begin>', patched('lights_fragment_begin', [CAST, `if ( UNROLLED_LOOP_INDEX < 2 ) lit[ i ] = mix( .34 * smoothstep( .07, .15, vHigh ), 1., lit[ i ] );\n\t\t${CAST}`]));
  calm(s, 40);
});

const SURFACE = `
  varying vec3 vRest; varying vec2 vLeaf; varying vec4 vTone;
  vec3 glow = vec3(0.); float leak = 0., near_ = 0.;
  ${NOISE}
  // The normal of a surface that stands \`mm\` above the mesh.
  vec3 raised(vec3 n, float mm) {
    vec3 x = dFdx(vViewPosition), y = dFdy(vViewPosition), a = cross(y, n), b = cross(n, x);
    float d = dot(x, a);
    return normalize(abs(d) * n + sign(d) * .001 * (dFdx(mm) * a + dFdy(mm) * b));
  }`;

/** `colour` sets diffuseColor, glow (light let through), leak (light its neighbours let through) and near_ (light they throw back); `relief` a height in mm, `rough` the roughness. */
const growing = (key, { head = '', colour, relief = '0.', rough = 'roughnessFactor' }) => own => hook('daisy-' + key, s => {
  Object.assign(s.uniforms, own);
  s.vertexShader = SWAY + '\nvarying vec3 vRest; varying vec2 vLeaf; varying vec4 vTone;\n' + s.vertexShader
    .replace('#include <beginnormal_vertex>', '#include <beginnormal_vertex>\nvec3 swayed = sway(position, objectNormal);')
    .replace('#include <begin_vertex>', 'vec3 transformed = swayed; vRest = position * 1000.; vLeaf = uv; vTone = tone;')
    .replace('#include <shadowmap_vertex>', THIN);
  s.fragmentShader = s.fragmentShader
    .replace('#include <common>', `#include <common>\n${SURFACE}\n${head}`)
    .replace('#include <color_fragment>', `
      vec3 q = vRest; float px = max(length(dFdx(q)), length(dFdy(q))), seed = vTone.a, across = vLeaf.x * 2. - 1., along = vLeaf.y, skin = 0.;
      bool top = gl_FrontFacing;
      ${colour}`)
    .replace('#include <roughnessmap_fragment>', `float roughnessFactor = roughness;\nroughnessFactor = clamp(${rough}, .05, 1.);`)
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>\nnormal = raised(normal, ${relief});`)
    .replace('#include <lights_fragment_begin>', LIGHT)
    .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
      {
        // How open it is before and behind. Beyond the edge of a thin triangle this would drop below nothing.
        vec2 sky = clamp(top ? vTone.rg : vTone.gr, 0., 1.);
        // Moving pictures darken hollows once more, on the screen: the root keeps them as light as in the still one.
        vec2 dome = sqrt(mix(vec2(leak), vec2(1.), sky));
        iblIrradiance = iblIrradiance * dome.x + (1. - still) * dome.y * getIBLIrradiance(-geometryNormal) * glow / max(diffuseColor.rgb, vec3(.02));
        iblIrradiance += (1. - sky.x) * near_ * getIBLIrradiance(geometryNormal);
        radiance *= mix(.25, 1., sky.x);
      }`);
  calm(s, 24);
});

// White petals: a green throat, soft furrows, and faint veins that leave the claw together and fork twice on their way out.
const PETAL = big => ({
  head: `
    float veins(float across, float along, out float deep) {
      float wander = cloud(vec3(across * 2.5, along * 2.2, vTone.a * 77.)) - .5;
      float x = across * ${big ? '2.6' : '1.5'} + ${big ? '.20' : '.1'} * sin(along * 7. + across * 4. + vTone.a * 40.) + ${big ? '.5' : '.25'} * wander, c = abs(fract(x + .5) - .5);
      float fork = .25 * smoothstep(.10, .72, along), twig = .125 * smoothstep(.45, 1., along), d = abs(abs(c - fork) - twig);
      float foot = length(vec2(dFdx(x), dFdy(x))), w = mix(.075, .040, along);
      deep = 1. - smoothstep(0., w * 1.8 + foot, d);
      return (1. - smoothstep(w * .3, w + foot, d)) * min(1., w / max(foot, 1e-4) + .15) * (1. - smoothstep(.18, .5, foot)) * clamp(.55 + 1.6 * wander + .5 * (1. - along), 0., 1.);
    }`,
  colour: `
    float deep, vein = veins(across, along, deep), side = abs(across), soft = cloud(q * .16 + seed * 50.), fibre = cloud(vec3(across * ${big ? '46.' : '18.'}, along * 5., seed * 90.));
    float furrow = cloud(vec3(across * ${big ? '6.5' : '3.'}, along * 1.7, seed * 61.)), fine = 1. - smoothstep(.10, .45, px);
    skin = ${big ? '.34' : '.12'} * (furrow - .5) * smoothstep(.0, .25, along) * (top ? 1. : -1.) + fine * (.014 * (fibre - .5) - .018 * deep * (top ? 1. : -1.)) + .012 * (cloud(q * 7.) - .5) * (1. - smoothstep(.04, .14, px));
    vec3 white = vec3(.745, .735, .680) * (.955 + .09 * soft) * (.965 + .05 * fract(seed * 7.31));
    white = mix(white, vec3(.70, .66, .54), .35 * smoothstep(.55, .95, cloud(vec3(across * 2., along * 2., seed * 31.))) * smoothstep(.5, 1., max(side, along)));
    white *= mix(vec3(1.), vec3(.93, .945, .87), vein * (top ? .55 : .9));
    float throat = smoothstep(${big ? '.26, .03' : '.34, .05'}, along + .05 * (fibre - .5));
    diffuseColor.rgb = mix(white, ${big ? 'vec3(.60, .58, .17)' : 'vec3(.62, .57, .15)'}, .72 * throat);
    // Underneath, a green breath along the middle.
    if (!top) diffuseColor.rgb = mix(diffuseColor.rgb * vec3(.965, .97, .93), vec3(.50, .56, .27), .5 * smoothstep(.30, .0, side) * smoothstep(.85, .15, along));
    glow = vec3(.34, .315, .225) * (.80 + .35 * smoothstep(.3, 1., max(side, along))) * (1. - .30 * vein) * (.92 + .16 * fibre) * mix(vec3(1.), vec3(.75, .9, .4), throat);
    // Among the stamens white petals light each other up.
    float bowl = ${big ? 'smoothstep(.55, .15, along)' : '0.'};
    leak = .13 + .32 * bowl; near_ = .42 + .30 * bowl;`,
  relief: 'skin', rough: '.52 + .14 * (fibre - .5) - .06 * deep',
});
const petals = growing('petal', PETAL(true)), florets = growing('floret', PETAL(false));

// Leaves: dark and waxy above, dull and paler below, pillowed between sunken veins that arch towards the tip.
const leafage = growing('leaf', {
  colour: `
    float side = abs(across), run = along * 8. - 1.9 * pow(side, .82) * (1. - .35 * along) + .05 * sin(across * 6. + seed * 60.) + .22 * sin(along * 7. + seed * 40. + (across > 0. ? 2. : 0.)) + (across > 0. ? .43 : 0.);
    float d = abs(fract(run) - .5) * 2., foot = fwidth(run) * 2., reach = 1. - smoothstep(.72, .98, side);
    float rib = 1. - smoothstep(.02, .05 + .06 * (1. - along) + fwidth(across), side), vein = smoothstep(1. - .11 - foot, 1. - .02, d) * reach * (1. - smoothstep(.4, 1.1, foot));
    float web = cloud(vec3(across * 24., run * 9., seed * 20.)), patchy = cloud(q * .13 + seed * 70.), fine = cloud(q * 1.7);
    float pillow = (1. - pow(d, 2.2)) * reach * smoothstep(.0, .18, side);
    skin = (top ? 1. : -1.) * (.085 * pillow - .035 * vein - .10 * rib) * mix(1., .4, smoothstep(.2, .7, px)) * (1. - .85 * smoothstep(.04, .13, fwidth(across))) + .020 * (web - .5) * (1. - smoothstep(.12, .5, px)) * (top ? 1. : 2.);
    vec3 green = mix(vec3(.0115, .037, .0125), vec3(.022, .058, .013), clamp(patchy * .75 + .5 * (fract(seed * 5.7) - .35), 0., 1.));
    green *= .86 + .28 * web;
    green = mix(green, vec3(.075, .125, .034), .55 * vein + .75 * rib);
    green = mix(green, vec3(.070, .098, .024), .55 * smoothstep(.93, 1., side + .03 * (fine - .5)));
    if (!top) green = mix(vec3(.048, .083, .036), vec3(.085, .125, .058), max(.8 * rib, .6 * vein) + .25 * (web - .5));
    // A blade that has stood for a few days: a dry tip here, a few freckles there.
    float blot = cloud(q * .31 + seed * 55.) + .34 * (cloud(q * .97 + 9.) - .5) + .24 * (cloud(q * 3.1) - .5);
    float dry = smoothstep(.90, .99, along + .05 * (fine - .5)) * step(.62, fract(seed * 13.3)) + .7 * smoothstep(.80, .95, blot) * step(.5, fract(seed * 3.1));
    diffuseColor.rgb = mix(green, vec3(.105, .062, .022), .75 * min(1., dry));
    glow = mix(vec3(.046, .096, .014), vec3(.070, .108, .028), .7 * vein) * (1. - .45 * rib) * (.8 + .4 * web);
    leak = .05; near_ = .10;`,
  relief: 'skin', rough: '(top ? .40 : .62) + .16 * (web - .5) + .16 * vein + .10 * smoothstep(.2, .7, px)',
});

// Stems: faint ribs, a duller bloom, a breath of red here and there. The stalks of the small flowers are a
// fresher green, and what holds the petals pales towards them.
const stalks = growing('stem', {
  colour: `
    float sort = floor(vLeaf.x * .5 + .01), young = sort == 1. || sort == 2. ? 1. : 0., pale = step(1.5, sort) * smoothstep(.008, .045, along);
    float ribs = cos(vLeaf.x * 25.13) * (1. - young), streak = cloud(vec3(vLeaf.x * 7., along * 9., seed * 30.)), spot = cloud(q * vec3(.9, .5, .9) + 5.);
    skin = .05 * ribs * (1. - smoothstep(.15, .5, px)) + .03 * (streak - .5);
    diffuseColor.rgb = mix(vec3(.040, .088, .018), vec3(.078, .135, .034), streak) * (.85 + .25 * ribs * .5 + .2 * (spot - .5));
    diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.095, .055, .030), .5 * smoothstep(.62, .85, cloud(vec3(along * 4., seed * 40., 1.))) * step(sort, 1.5));
    diffuseColor.rgb = mix(diffuseColor.rgb * (1. + .55 * young), vec3(.30, .36, .15), .75 * pale);
    glow = vec3(.02, .045, .004) * (1. + 2. * young); leak = .05 + .08 * young; near_ = .12 + .20 * young;`,
  relief: 'skin', rough: '.50 + .15 * (streak - .5)',
});

// Hearts: pale threads, a green dome, and grains of pollen all over the anthers.
const hearts = growing('heart', {
  colour: `
    float dust = cloud(q * 9.) * .6 + cloud(q * 21.) * .4, near = 1. - smoothstep(.05, .2, px);
    vec3 thread = mix(vec3(.62, .64, .30), vec3(.74, .70, .46), along), dome = mix(vec3(.36, .32, .035), vec3(.76, .61, .11), smoothstep(.2, .9, along)), anther = mix(vec3(.60, .32, .030), vec3(.84, .58, .115), clamp(.25 + .55 * fract(seed * 9.7) + .7 * (dust - .5), 0., 1.));
    float is = vLeaf.x;
    diffuseColor.rgb = is < .3 ? thread : is < .7 ? dome : anther * (.75 + .5 * dust);
    skin = (is > .7 ? .10 : .02) * (dust - .5) * near;
    glow = diffuseColor.rgb * .22; leak = .12; near_ = .38;`,
  relief: 'skin', rough: '.78',
});

// ---------------------------------------------------------------- limbs

const va = v3(), vb = v3(), vc = v3(), qa = new T.Quaternion();
const DAMP = .10, AIR = .55, LINKS = 8;          // share of critical damping, how much the air adds per radian of swing; how many limbs carry each other at most

/** Shortest rotation between two directions, into quaternion `q`. */
function turnBetween(ax, ay, az, bx, by, bz, q) {
  const l = Math.sqrt((ax * ax + ay * ay + az * az) * (bx * bx + by * by + bz * bz)) || 1e-12;
  return q.set(ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx, l + ax * bx + ay * by + az * bz).normalize();
}

/**
 * Damped springs that carry each other. `bend` is how far the end of a limb has turned against its root,
 * axis times angle, and `speed` how fast that changes.
 */
class Limbs {
  constructor(rows) {
    const n = this.n = rows.length / 14, A = () => new Float32Array(3 * n), one = f => Float32Array.from({ length: n }, (_, k) => f(k)), at = (k, i) => rows[14 * k + i];
    this.c = [A(), A(), A()]; this.rest = [A(), A(), A()];
    this.axis = A(); this.bend = A(); this.speed = A(); this.before = A(); this.tip = A(); this.beside = A(); this.len = one(() => 0);
    this.parent = Int16Array.from({ length: n }, (_, k) => at(k, 9));
    this.place = one(k => at(k, 10)); this.rate = one(k => 2 * Math.PI * at(k, 11)); this.hinge = one(k => at(k, 12)); this.bulk = one(k => at(k, 13) / 1000);
    this.data = new Float32Array(n * 6 * 4);
    for (let k = 0; k < n; k++) {
      for (let i = 0; i < 3; i++) {
        const a = at(k, i), q = at(k, 3 + i), b = at(k, 6 + i), j = 3 * k + i;
        [a, 2 * (q - a), a - 2 * q + b].forEach((x, r) => { this.rest[r][j] = this.data[4 * ((r + 3) * n + k) + i] = x; });
        this.len[k] += (b - a) ** 2;
      }
      this.len[k] = Math.sqrt(this.len[k]);
      // A petal starts a little beside the end of the stem that carries it.
      const m = this.parent[k], t = this.place[k];
      if (m >= 0) for (let i = 0; i < 3; i++) this.beside[3 * k + i] = this.rest[0][3 * k + i] - this.rest[0][3 * m + i] - t * (this.rest[1][3 * m + i] + t * this.rest[2][3 * m + i]);
      this.curve(k);
    }
    // A limb that carries much is as much thicker: pushed at its end, a stalk gives way and not the stem.
    const load = new Float32Array(n).fill(1);
    for (let k = n - 1; k > 0; k--) if (this.parent[k] >= 0) load[this.parent[k]] += load[k];
    this.ease = one(k => 1 / (load[k] * (this.len[k] * this.rate[k]) ** 2));
    this.map = new T.DataTexture(this.data, n, 6, T.RGBAFormat, T.FloatType);
    this.map.needsUpdate = true;
  }

  point(k, t, out) {
    const [a, b, c] = this.c, j = 3 * k;
    return out.set(a[j] + t * (b[j] + t * c[j]), a[j + 1] + t * (b[j + 1] + t * c[j + 1]), a[j + 2] + t * (b[j + 2] + t * c[j + 2]));
  }

  /** Put limb k where its parent carries it, bent as it is now. */
  curve(k) {
    const { c: [c0, c1, c2], rest: [r0, r1, r2], bend, axis, beside, parent, place, data, n } = this, j = 3 * k, m = parent[k];
    let x = r0[j], y = r0[j + 1], z = r0[j + 2];
    va.set(r1[j], r1[j + 1], r1[j + 2]);         // the way it leaves its root, and the way its tip looks
    vb.set(r1[j] + 2 * r2[j], r1[j + 1] + 2 * r2[j + 1], r1[j + 2] + 2 * r2[j + 2]);
    if (m >= 0) {
      const t = place[k], i = 3 * m;
      x = c0[i] + t * (c1[i] + t * c2[i]); y = c0[i + 1] + t * (c1[i + 1] + t * c2[i + 1]); z = c0[i + 2] + t * (c1[i + 2] + t * c2[i + 2]);
      turnBetween(r1[i] + 2 * t * r2[i], r1[i + 1] + 2 * t * r2[i + 1], r1[i + 2] + 2 * t * r2[i + 2], c1[i] + 2 * t * c2[i], c1[i + 1] + 2 * t * c2[i + 1], c1[i + 2] + 2 * t * c2[i + 2], qa);
      va.applyQuaternion(qa); vb.applyQuaternion(qa);
      vc.set(beside[j], beside[j + 1], beside[j + 2]).applyQuaternion(qa);
      x += vc.x; y += vc.y; z += vc.z;
    }
    vc.copy(va).add(vb).normalize();
    axis[j] = vc.x; axis[j + 1] = vc.y; axis[j + 2] = vc.z;
    const angle = Math.hypot(bend[j], bend[j + 1], bend[j + 2]), h = this.hinge[k];
    if (angle > 1e-6) {
      vc.set(bend[j], bend[j + 1], bend[j + 2]).divideScalar(angle);
      const longer = 1 + (angle * (1 - h)) ** 2 / 12;            // a bow between these two is shorter than the limb
      va.applyAxisAngle(vc, angle * h).multiplyScalar(longer); vb.applyAxisAngle(vc, angle).multiplyScalar(longer);
    }
    const a = 4 * k, b = 4 * (n + k), c = 4 * (2 * n + k);
    data[a] = c0[j] = x; data[a + 1] = c0[j + 1] = y; data[a + 2] = c0[j + 2] = z;
    data[b] = c1[j] = va.x; data[b + 1] = c1[j + 1] = va.y; data[b + 2] = c1[j + 2] = va.z;
    data[c] = c2[j] = (vb.x - va.x) / 2; data[c + 1] = c2[j + 1] = (vb.y - va.y) / 2; data[c + 2] = c2[j + 2] = (vb.z - va.z) / 2;
  }

  /** All curves in order. Returns how far the farthest tip has moved since the last time. */
  settle() {
    const { c: [c0, c1, c2], tip, n } = this;
    let most = 0;
    for (let k = 0, j = 0; k < n; k++, j += 3) {
      this.curve(k);
      const x = c0[j] + c1[j] + c2[j], y = c0[j + 1] + c1[j + 1] + c2[j + 1], z = c0[j + 2] + c1[j + 2] + c2[j + 2];
      most = Math.max(most, Math.abs(x - tip[j]) + Math.abs(y - tip[j + 1]) + Math.abs(z - tip[j + 2]));
      tip[j] = x; tip[j + 1] = y; tip[j + 2] = z;
    }
    this.map.needsUpdate = true;
    return most;
  }

  // Stems turn less than the stalks and leaves on them.
  #limit(k) {
    const { bend } = this, j = 3 * k, l = Math.hypot(bend[j], bend[j + 1], bend[j + 2]), top = .3 + 2.2 * this.hinge[k];
    if (l > top) { bend[j] *= top / l; bend[j + 1] *= top / l; bend[j + 2] *= top / l; }
  }

  /** Swing for `dt` seconds. `force(p, out, k)` is the pull felt at a point; `hush` is extra damping (1/s) once all is still. */
  swing(from, to, dt, force, hush) {
    const { bend, speed, rate, axis, len, hinge } = this, p = v3(), f = v3(), lull = Math.exp(-dt * hush);
    for (let k = from; k < to; k++) {
      // The exact course of a damped spring towards where this pull would hold it.
      const j = 3 * k, w = rate[k], z = Math.min(.7 * w, DAMP * w + AIR * Math.hypot(speed[j], speed[j + 1], speed[j + 2])), d = Math.sqrt(w * w - z * z), e = Math.exp(-z * dt), sn = e * Math.sin(d * dt) / d, cs = e * Math.cos(d * dt);
      force(this.point(k, .7, p), f, k);
      const g = 1 / (w * w * len[k] * (.5 + .5 * hinge[k])), x = axis[j], y = axis[j + 1], q = axis[j + 2];
      vc.set(y * f.z - q * f.y, q * f.x - x * f.z, x * f.y - y * f.x).multiplyScalar(g);
      vc.divideScalar(1 + vc.length() / (.16 + .9 * hinge[k]));
      for (let i = 0; i < 3; i++) {
        const goal = vc.getComponent(i), u = bend[j + i] - goal, v = speed[j + i];
        bend[j + i] = goal + u * (cs + z * sn) + v * sn;
        speed[j + i] = (v * (cs - z * sn) - u * w * w * sn) * lull;
      }
      this.#limit(k);
      this.curve(k);
    }
  }

  /** Move the point at `t` of limb k by (x, y, z). All that carries it gives way, the thin parts more than the thick ones. */
  push(k, t, x, y, z) {
    const { bend, ease, hinge, parent, place, c: [c0, c1, c2], chain } = this, much = x * x + y * y + z * z, p = this.point(k, t, vc);
    let n = 0, need = 0, all = 0;
    for (let m = k, s = t; m >= 0 && n < LINKS; s = place[m], m = parent[m], n++) {
      // What lies beyond place `s` turns with it, the limb up to there bends.
      const i = 3 * m, h = hinge[m], end = h + (1 - h) * s, mid = h + (1 - h) * s / 2;
      const ax = s * (c1[i] + s * c2[i]), ay = s * (c1[i + 1] + s * c2[i + 1]), az = s * (c1[i + 2] + s * c2[i + 2]);
      const rx = (p.x - c0[i] - ax) * end + ax * mid, ry = (p.y - c0[i + 1] - ay) * end + ay * mid, rz = (p.z - c0[i + 2] - az) * end + az * mid;
      const tx = ry * z - rz * y, ty = rz * x - rx * z, tz = rx * y - ry * x;
      need += ease[m] * (tx * tx + ty * ty + tz * tz); all += ease[m] * (rx * rx + ry * ry + rz * rz);
      chain[4 * n] = m; chain[4 * n + 1] = tx; chain[4 * n + 2] = ty; chain[4 * n + 3] = tz;
    }
    const f = much / Math.max(need, .1 * all * much, 1e-30);
    while (n-- > 0) {
      const m = chain[4 * n], g = f * ease[m];
      for (let i = 0; i < 3; i++) bend[3 * m + i] += g * chain[4 * n + 1 + i];
      this.#limit(m);
      this.curve(m);
    }
  }
  chain = new Float64Array(4 * LINKS);

  /** After pushing: a limb does not swing on into what pushed it, and takes over some of its speed. */
  follow(from, to, dt) {
    const { bend, before, speed } = this;
    for (let j = 3 * from; j < 3 * to; j += 3) {
      const x = bend[j] - before[j], y = bend[j + 1] - before[j + 1], z = bend[j + 2] - before[j + 2], l = Math.hypot(x, y, z);
      if (l < 1e-6) continue;
      const along = (speed[j] * x + speed[j + 1] * y + speed[j + 2] * z) / l, add = Math.max(0, Math.min(.35 * l / dt, 5) - along) / l;
      speed[j] += x * add; speed[j + 1] += y * add; speed[j + 2] += z * add;
    }
  }
}

// ---------------------------------------------------------------- the hand, seen by the flowers

// What the shared capsule list leaves out: the forearm in its own link's frame, the cuff in the palm's.
const ARM = { a: [-.03, 0, 0], b: [-.15, 0, 0], r: .05 }, CUFF = { a: [-.03, 0, 0], b: [.02, 0, 0], r: .036 };

class Reach {
  constructor() {
    const list = f => Array.from({ length: CAPS }, f);
    this.a = list(() => v3(0, 9, 0)); this.b = list(() => v3(0, 9, 0)); this.r = new Float32Array(CAPS);
    this.uniforms = { capA: { value: list(() => new T.Vector4(0, 9, 0, 0)) }, capB: { value: list(() => v3(0, 9, 0)) }, handAt: { value: new T.Vector4(0, 9, 0, 0) } };
  }
  /** In world space; returns how far the hand has moved. */
  update(play) {
    const a = v3(), b = v3(), box = new T.Box3(), { capA, capB, handAt } = this.uniforms;
    let moved = 0, i = 0;
    const put = r => {
      moved = Math.max(moved, a.distanceTo(this.a[i]), b.distanceTo(this.b[i]));
      this.a[i].copy(a); this.b[i].copy(b); this.r[i] = r;
      capA.value[i].set(a.x, a.y, a.z, r); capB.value[i++].copy(b);
      box.expandByPoint(a); box.expandByPoint(b);
    };
    for (const c of play.capsules) { a.copy(c.A); b.copy(c.B); put(c.r + .0006); }
    const arm = play.hand.joints[0].node.parent.matrixWorld;      // it turns against the palm at the wrist
    a.set(...ARM.a).applyMatrix4(arm); b.set(...ARM.b).applyMatrix4(arm); put(ARM.r);
    a.set(...CUFF.a).applyMatrix4(play.palm); b.set(...CUFF.b).applyMatrix4(play.palm); put(CUFF.r);
    box.getCenter(a);
    handAt.value.set(a.x, a.y, a.z, box.getSize(b).length() / 2 + .06);
    return moved;
  }
}

// ---------------------------------------------------------------- the bunch

let foot = 0;                                    // where on its segment `away` last found the nearest point, 0 to 1
/** The shortest way from the segment a-b to p, into `out`. Returns its length. */
function away(p, a, b, out) {
  const x = b.x - a.x, y = b.y - a.y, z = b.z - a.z;
  out.subVectors(p, a);
  foot = Math.min(1, Math.max(0, (out.x * x + out.y * y + out.z * z) / (x * x + y * y + z * z || 1)));
  out.x -= foot * x; out.y -= foot * y; out.z -= foot * z;
  return out.length();
}

const SAMPLES = [.35, .6, .8, 1], HARD = new Set(['Vase', 'BloomStem']), HOLDING = new Set(['thumb', 'index']);

class Bunch {
  constructor(root) {
    this.root = root;
    const crown = root.getObjectByName('Crown'), note = crown.userData;
    crown.visible = root.getObjectByName('Core').visible = false;
    this.limbs = new Limbs(note.limbs);
    this.hand = new Reach();
    this.own = { ...this.hand.uniforms, bend: { value: this.limbs.map } };
    // The bunch and the flower that can be taken: which limbs, where the hand was, and how they move.
    const list = () => Array.from({ length: CAPS }, () => v3(0, 9, 0));
    this.now = { a: list(), b: list(), da: list(), db: list(), near: [] };
    this.sets = [['Vase', note.bloom, this.limbs.n], ['BloomStem', 0, note.bloom]].map(([name, from, to]) => ({ from, to, mesh: root.getObjectByName(name), world: new T.Matrix4(), a: list(), b: list(), v: v3(), w: v3(), lin: v3(), ang: v3() }));
    this.tail = note.tail;
    this.inside = true;                          // the taken flower still stands in the vase
    this.quiet = 0; this.clock = 0;
    this.dress();
  }

  // Meshes that ride on limbs do so in the shadow maps too.
  dress() {
    const skins = { Stems: stalks, Leaves: leafage, Petals: petals, Florets: florets, Hearts: hearts, BloomStem: stalks, BloomLeaves: leafage, BloomPetals: petals, BloomHeart: hearts };
    this.hooks = new Map([[this.root.getObjectByName('Vase'), [porcelain({ ...WHITE }), below]]]);
    const cast = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking });
    cast.customProgramCacheKey = () => 'daisy-depth';
    cast.onBeforeCompile = s => { Object.assign(s.uniforms, this.own); s.vertexShader = SWAY + '\n' + s.vertexShader.replace('#include <begin_vertex>', 'vec3 side = vec3(0., 1., 0.), transformed = sway(position, side);'); };
    for (const [name, skin] of Object.entries(skins)) {
      const o = this.root.getObjectByName(name), g = o.geometry;
      for (const [to, from] of [['limb', 'uv1'], ['tone', 'color']]) { g.setAttribute(to, g.attributes[from]); g.deleteAttribute(from); }
      g.userData.coarse = { start: g.index.count, count: 0 };    // too thin to be simplified
      o.frustumCulled = false;
      o.customDepthMaterial = cast;
      this.hooks.set(o, skin(this.own));
    }
  }

  /** Every frame. True while anything visible moves, and always false once all has stood still for a while. */
  update(dt, play) {
    const { limbs, hand, sets } = this, { item } = play;
    const [hard, all, deep] = this.shape ??= [null, 'Crown', 'Core'].map(soft => bvhOf(this.root, m => HARD.has(m.name) || m.name === soft)), touching = play.mode === 'touch';
    item.bvh = touching && play.pressed && this.#under(play, deep) ? deep : all;
    item.contact.bvh = touching ? item.bvh : hard;

    const moved = Math.max(hand.update(play), ...sets.map(s => this.#carry(s, play.worldOf(s.mesh), dt)));
    if (!(dt > 0)) return false;
    this.quiet = moved > 3e-5 ? 0 : this.quiet + dt;
    if (this.quiet > SETTLE) return false;
    const [bunch, own] = sets, hush = 18 * smoothstep(this.quiet, .08, .6);
    this.clock = (this.clock + dt) % 1000;
    this.taken = !!play.part?.has(own.mesh);
    // The stem that is drawn out brushes past the others.
    this.#swing(bunch, dt, hush, this.taken ? own.v.length() * (1 - smoothstep(play.raised(), .10, .19)) : 0);
    this.#swing(own, dt, hush, 0);
    limbs.before.set(limbs.bend);
    for (const s of sets) this.#yield(s, play);
    this.#lip(bunch);
    this.#mouth(!this.taken || !!play.rising);
    limbs.follow(0, limbs.n, dt);
    return limbs.settle() > 4e-5;
  }

  // A hand that presses gets as far as where the flowers have given way, unless the pointer is past them by then.
  #under(play, shape) {
    const inv = play.world.clone().invert(), { origin, direction } = play.ray.ray, o = origin.clone().applyMatrix4(inv), d = direction.clone().transformDirection(inv);
    return shape.ray(o.x, o.y, o.z, d.x, d.y, d.z) < Infinity;
  }

  // Follow the frame a set lives in: its speed and how that changes. Returns how far it has gone.
  #carry(s, world, dt) {
    const at = m => v3().setFromMatrixPosition(m), turned = m => new T.Quaternion().setFromRotationMatrix(m);
    const v = at(world).sub(at(s.world)), q = turned(world).multiply(turned(s.world).conjugate()), w = v3(q.x, q.y, q.z).multiplyScalar(q.w < 0 ? -2 : 2), far = v.length() + .3 * w.length();
    s.world.copy(world);
    // Farther than a hand moves in one frame: it was set down anew.
    const rate = dt > 0 && far < .3 ? 1 / dt : 0, k = 1 - Math.exp(-dt * 45);
    v.multiplyScalar(rate); w.multiplyScalar(rate);
    s.lin.lerp(s.v.negate().add(v).multiplyScalar(rate).clampLength(0, 45), k); s.ang.lerp(s.w.negate().add(w).multiplyScalar(rate).clampLength(0, 90), k);
    s.v.copy(v); s.w.copy(w);
    return far;
  }

  // Inertia and gravity, felt in the frame the limbs live in.
  #swing(s, dt, hush, rub) {
    const { clock } = this, inv = new T.Quaternion().setFromRotationMatrix(s.world).conjugate(), [g, lin, ang, w] = [v3(0, -9.81, 0), s.lin.clone(), s.ang.clone(), s.w.clone()].map(v => v.applyQuaternion(inv)), t = v3(), r = v3();
    this.limbs.swing(s.from, s.to, dt, (p, out, i) => {
      out.copy(g).sub(lin).sub(t.crossVectors(ang, p));
      out.sub(r.crossVectors(w, t.crossVectors(w, p)));
      out.y += 9.81;
      if (rub > .01) { out.x += rub * 9 * Math.sin(clock * 31 + i * 1.7); out.z += rub * 9 * Math.sin(clock * 27 + i * 2.9); }
    }, hush);
  }

  // Whatever is in the way of the hand bends aside and is dragged along a little.
  #yield(s, play) {
    const { limbs, hand, now: { a, b, da, db, near } } = this, { len, bulk, parent } = limbs, { capsules } = play;
    const inv = s.world.clone().invert(), reach = hand.uniforms.handAt.value, mid = v3(reach.x, reach.y, reach.z).applyMatrix4(inv), p = v3(), e = v3(), sum = v3(), drag = v3();
    let far = 0;
    for (let i = 0; i < CAPS; i++) {
      a[i].copy(s.a[i]); b[i].copy(s.b[i]);
      da[i].subVectors(s.a[i].copy(hand.a[i]).applyMatrix4(inv), a[i]); db[i].subVectors(s.b[i].copy(hand.b[i]).applyMatrix4(inv), b[i]);
      far = Math.max(far, da[i].length(), db[i].length());
    }
    // In steps, so that a quick finger does not jump over a stem.
    const jump = far > .2, steps = jump ? 1 : Math.min(4, Math.ceil(far / .005) || 1);
    for (let i = 0; i < CAPS; i++) {
      if (jump) { a[i].copy(s.a[i]); b[i].copy(s.b[i]); }
      da[i].multiplyScalar(jump ? 0 : 1 / steps); db[i].multiplyScalar(jump ? 0 : 1 / steps);
    }
    for (let step = 0; step < steps; step++) {
      for (let i = 0; i < CAPS; i++) { a[i].add(da[i]); b[i].add(db[i]); }
      for (let k = s.from; k < s.to; k++) {
        const round = bulk[k], wide = len[k] * .7 + round;
        limbs.curve(k);
        if (limbs.point(k, .6, p).distanceTo(mid) > reach.w + wide) continue;
        near.length = 0;
        for (let i = 0; i < CAPS; i++) {
          // The two fingers that hold the stem do not push it.
          if (this.taken && parent[k] < 0 && k < this.sets[1].to && HOLDING.has(capsules[i]?.finger)) continue;
          if (away(p, a[i], b[i], e) < hand.r[i] + wide) near.push(i);
        }
        if (!near.length) continue;
        for (const at of SAMPLES) {
          // What sits at the tip reaches a little beyond it.
          const tip = at === 1 && round > 0, t = tip ? 1 + .8 * round / len[k] : at, size = tip ? round : .0022;
          let most = 0, weight = 0;
          sum.set(0, 0, 0); drag.set(0, 0, 0);
          limbs.point(k, t, p);
          for (const i of near) {
            const l = away(p, a[i], b[i], e) || 1e-9, deep = hand.r[i] + size - l;
            if (deep <= 0) continue;
            sum.addScaledVector(e, deep / l);
            drag.addScaledVector(da[i], deep * (1 - foot)).addScaledVector(db[i], deep * foot);
            most = Math.max(most, deep); weight += deep;
          }
          if (!weight) continue;
          sum.multiplyScalar(.8 * most / weight).addScaledVector(drag, .4 / weight);
          limbs.push(k, t, sum.x, sum.y, sum.z);
        }
      }
    }
  }

  // Leaves that are pressed down come to lie on the lip of the vase and do not cut through its wall.
  #lip({ from, to }) {
    const { limbs } = this, { parent, c: [root] } = limbs, p = v3();
    for (let k = from; k < to; k++) {
      if (parent[k] < 0 || root[3 * k + 1] > RIM + .05) continue;
      for (let i = 2; i <= 10; i++) {
        const r = Math.hypot(limbs.point(k, i / 10, p).x, p.z), deep = RIM + .005 - p.y;
        if (deep > 0 && r > MOUTH && r < OUTSIDE) limbs.push(k, i / 10, 0, deep, 0);
      }
    }
  }

  // The stem of the flower that can be taken: below the lip it stays inside the vase until it is out, then outside.
  // On its way back, and standing in it, it is led as by a funnel.
  #mouth(back) {
    const { limbs, sets: [vase, own] } = this, to = vase.world.clone().invert().multiply(own.world), turn = new T.Quaternion().setFromRotationMatrix(to).conjugate(), p = v3();
    let low = Infinity;
    for (const k of this.tail) for (const t of [.25, .5, .75, 1]) {
      limbs.point(k, t, p).applyMatrix4(to);
      low = Math.min(low, p.y);
      if (p.y > RIM + .10 || p.y < -.05) continue;
      const r = Math.hypot(p.x, p.z) || 1e-6, above = Math.max(0, p.y - RIM);
      const by = back || this.inside ? (back || !above ? Math.min(0, MOUTH + .6 * above - r) : 0) : above ? 0 : Math.max(0, OUTSIDE - r);
      if (!by) continue;
      p.set(p.x / r * by, 0, p.z / r * by).applyQuaternion(turn);
      limbs.push(k, t, p.x, p.y, p.z);
    }
    this.inside = back || this.inside && low < RIM;
  }
}

const BLOOM = ['BloomStem', 'BloomLeaves', 'BloomPetals', 'BloomHeart'];
// The fingers a pinch does not need are closed, so that they do not comb through the flowers.
const others = { middle: [-62, 0, 82, -48], ring: [-68, 0, 88, -52], little: [-70, -3, 90, -54] };

export default {
  key: 'daisy', name: '雏菊花瓶', url: 'assets/objects/daisy.glb',
  tips: {
    hold: '整只手握住瓶身提起来，花枝跟着轻轻颤',
    pinch: '捏住大白花的茎把它抽出来，或者捏着瓶口提起整瓶',
    touch: '指尖拂过花丛，花瓣让开手指再弹回来',
  },
  mass: .6, scale: .2, hz: 2.4, damp: .5, lift: .1,
  view: { yaw: .05, pitch: .16, dist: 1.25, target: [0, .150, 0] },
  lifted: { yaw: .05, pitch: .12, dist: 1.5, target: [0, .24, 0] },
  body: { com: [0, .09, 0], steady: true },
  collide: m => HARD.has(m.name),
  grips: [
    // Set back a little along the fingers, so that the thumb has room to go round the other side.
    wrapAt({ at: [-.008, .082, -.001], axis: [-.1, .99, 0], palm: [-.16, 0, .98], radius: .0395, hover: .06, thumb: [-88, -40, -10, -8, 4] }),
    pinchAt({ at: [-.0273, .240, .042], axis: [.87, -.45, 0], dir: [0, 0, 1], approach: [1, 0, 0], width: .0032, hover: .09, others, part: BLOOM, mass: .03, lift: .2,
      lifted: { yaw: .05, pitch: .12, dist: 1.6, target: [0, .225, 0] }, tip: '捏住花茎往上抽，花头跟着一点一点' }),
    pinchAt({ at: [-.0364, .166, -.004], axis: [1, .3, .1], dir: [.35, -.93, 0], approach: [.75, -.66, 0], hover: .05, width: .0056, others,
      lifted: { yaw: -.4, pitch: .14, dist: 1.5, target: [0, .24, 0] }, tip: '捏住瓶口的边，整瓶花提起来' }),
  ],
  finish(m) {
    if (m.name === 'Porcelain') return glazed(m);
    Object.assign(m, { vertexColors: false, side: T.DoubleSide, specularIntensity: m.name.includes('Leaves') ? 1 : .55 });
  },
  build({ root }) {
    const bunch = new Bunch(root);
    return { hooks: bunch.hooks, update: (dt, play) => bunch.update(dt, play), dispose: () => bunch.limbs.map.dispose() };
  },
};
