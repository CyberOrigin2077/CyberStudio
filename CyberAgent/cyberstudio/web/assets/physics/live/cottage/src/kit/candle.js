// Wax candles: the wax, the wick, the flame, and the light a burning one throws on what stands near.
// tools/export/kit_candle.py makes the mesh, one node per candle with the slots Wax, Pool and Wick; its custom
// properties say where the pool and the wick are and how bright the wax gets.
//
//   const wax = new Candles([root.getObjectByName('Candle')], { studio });
//   return {
//     hooks: new Map([...wax.hooks, [tray, [paint(), wax.light]], [drops, wax.spilt]]),
//     loose: wax.flames,
//     update: (dt, play) => wax.update(dt, play),
//   };
//
// `wax.light` goes on anything near the flame, `wax.spilt` on wax that ran down and set there (slot Wax of the tray).
// With `lit: false` they have been put out: the same wax, no light and nothing to update. Several candles share one
// practical light, placed in their middle, and one brightness.
import * as T from '../../vendor/three/three.module.js';
import { Flame } from '../flame.js';
import { hook } from '../studio.js';
import { NOISE } from './noise.js';

const BANDS = 6;                                  // slices of the candle that count as separate lamps
const FIRE = new T.Color(1, .6, .25);             // of the flame on other things
const v3 = (...a) => new T.Vector3(...a);
const WORLD = new T.Matrix4(), TIP = v3(), MIDDLE = v3(), UP = v3(), P = v3(), WANT = v3();     // used again every frame

/** `collide` for a candlestick: wick and spike are too thin for a finger to rest on. */
export const solid = m => !['Wick', 'Steel'].includes(m.material.name);

export class Candles {
  /**
   * nodes   one per candle
   * glow    brightness of the wax, 1 for as shown     tint    colour of the light in it     peak   no part of the wax gets brighter than this
   * cast    how strongly the glowing wax lights what is near          flame   { height, width } in metres
   * power   of the practical light, for all of them together
   * top, foot   colour of the wax at either end       cold    the same two once its flame is out, if they should differ
   * tray    [radius, height] of the brim of the tray it stands in, seen from the foot of the wax: it shades what is below
   * bed     colour of that tray, which shows through wax spilt on it     spill   colour of the spilt wax
   */
  constructor(nodes, {
    lit = true, studio, glow = 1, tint = [1, .9, .62], peak = .9, cast = 1, power = .045, flame = {},
    top = lit ? [.54, .43, .26] : [.685, .47, .19], foot = lit ? [.48, .225, .065] : [.505, .22, .040], cold = [top, foot],
    tray = [0, 0], bed = [.6, .55, .48], spill = lit ? top : foot.map((x, i) => x + (top[i] - x) * .55),
  } = {}) {
    Object.assign(this, { lit, studio, power, hooks: new Map(), flames: [] });
    this.flick = { value: 1 }; this.burn = { value: lit ? 1 : 0 };
    this.tones = [top, foot, ...cold].map(c => new T.Color(...c));             // burning, then cold
    const shine = new T.Color(...tint).multiplyScalar(lit ? 14 * glow : 0);
    this.each = nodes.map(node => {
      node.updateWorldMatrix(true, false);
      const { userData: at } = node, own = {
        waxTop: { value: new T.Color(...top) }, waxFoot: { value: new T.Color(...foot) }, waxSpan: { value: new T.Vector2(at.foot, at.level).multiplyScalar(1000) },
        waxGlow: { value: shine }, waxPeak: { value: peak }, waxFlick: this.flick, waxBurn: this.burn, flameAt: { value: v3(0, -9, 0) }, waxBed: { value: new T.Vector4(...bed, 0) },
      };
      const c = { rest: node.matrixWorld.clone(), at, own, flame: lit ? new CandleFlame(flame) : null, dark: 0 };
      node.traverse(o => {
        if (!o.isMesh) return;
        // The thickness of the wax is read from the shadow maps, which take the full mesh.
        o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };
        this.hooks.set(o, { Wax: () => wax(own, false), Pool: () => wax(own, true), Wick: () => wick(own) }[o.material.name]());
        if (o.material.name === 'Wax') c.mesh = o;
      });
      if (c.flame) this.flames.push(c.flame.mesh);
      return c;
    });
    const { at, mesh } = this.each[0], n = nodes.length;
    this.near = {
      candleAt: { value: nodes.map(() => v3()) }, candleUp: { value: nodes.map(() => new T.Vector4()) },
      candleWall: { value: wall(mesh, at, shine, peak, foot, top).map(c => c.multiplyScalar(cast)) }, candleTray: { value: new T.Vector2(...tray) },
      candleSize: { value: v3(at.radius, at.brim - at.foot, at.wick[1] - at.foot + (flame.height ?? .034) * .45) }, candleFire: { value: FIRE.clone().multiplyScalar(power / n) },
      candleFlick: this.flick,
    };
    this.light = near(n, this.near);
    const { own } = this.each[0];
    this.spilt = [wax({ ...own, waxGlow: { value: new T.Color(0, 0, 0) }, waxFoot: { value: new T.Color(...spill) }, waxBed: { value: new T.Vector4(...bed, .9) } }, false), this.light];
  }

  /** Call every frame. True while a flame lights up or dies, 'glow' while they just burn. */
  update(dt, play) {
    if (!this.lit) return false;
    const { practical } = this.studio, middle = MIDDLE.set(0, 0, 0), n = this.each.length;
    let state = false, all = 0;
    this.time = (this.time ?? 0) + dt;
    this.each.forEach((c, i) => {
      const world = WORLD.multiplyMatrices(play.worldOf(c.mesh), c.rest), { at, flame } = c, tip = TIP.fromArray(at.flame).applyMatrix4(world);
      // Only a finger that strokes puts it out; a hand on its way from one grip to the next just brushes it aside.
      const covered = flame.dodge(dt, tip, play.capsules, c.dark > 0) && play.mode === 'touch';
      c.dark = covered ? .9 : Math.max(0, c.dark - dt);
      const s = flame.update(dt, tip, !c.dark, this.studio);
      if (s === true || (c.dark && !covered)) state = true; else state ||= s;
      flame.lean();
      this.near.candleAt.value[i].set(0, at.foot, 0).applyMatrix4(world);
      UP.set(0, 1, 0).transformDirection(world);
      this.near.candleUp.value[i].set(UP.x, UP.y, UP.z, flame.lit);
      c.own.flameAt.value.copy(tip);
      c.own.waxTop.value.lerpColors(this.tones[2], this.tones[0], flame.lit);
      c.own.waxFoot.value.lerpColors(this.tones[3], this.tones[1], flame.lit);
      middle.addScaledVector(tip, flame.lit); all += flame.lit;
    });
    // Calm air: the light breathes more than it flickers.
    const t = this.time;
    this.burn.value = all / n;
    this.flick.value = 1 + .035 * Math.sin(t * 7.3) * Math.sin(t * 3.1) + .025 * Math.sin(t * 17.9 + 1.3) * Math.sin(t * 5.3);
    if (all > .01) practical.position.copy(middle.divideScalar(all)).y += .012;
    practical.distance = 0;
    practical.color.copy(FIRE);
    practical.userData.steady = this.power * all / n;
    practical.intensity = practical.userData.steady * this.flick.value;
    return state;
  }
}

/** Mean radiance of the outside of the wax in equal slices, foot to brim: its glow, and what it reflects of the room. */
function wall({ geometry: g }, { radius, foot, brim }, shine, peak, low, high) {
  const sum = Array.from({ length: BANDS }, () => v3()), many = new Float32Array(BANDS), { position: p, normal, color } = g.attributes;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), z = p.getZ(i), k = Math.floor((p.getY(i) - foot) / (brim - foot) * BANDS);
    if (k < 0 || k >= BANDS || Math.hypot(x, z) < radius * .9 || normal.getX(i) * x + normal.getZ(i) * z < .5 * radius) continue;
    sum[k].x += color.getX(i); sum[k].y += color.getY(i); sum[k].z += color.getZ(i); many[k]++;
  }
  return sum.map((s, k) => {
    s.multiply(v3(...shine.toArray())).divideScalar(Math.max(1, many[k]));
    s.divideScalar(1 + s.x / peak);
    return s.addScaledVector(v3(...low).lerp(v3(...high), (k + .5) / BANDS), .4);
  });
}

// ------------------------------------------------------------------ the wax

/**
 * Wax lets light in and out again a few millimetres further on, red the furthest. So light from the softboxes wraps
 * round the form and comes through thin edges; how much wax it had to cross is read from the shadow maps.
 * Vertex colour: the flame's own light on its way out, and how open to the sky; uv: how thin or, below 0, how deep beside
 * a run of wax, and soot.
 */
const wax = (own, wet) => hook(wet ? 'candle-pool' : 'candle-wax', s => {
  Object.assign(s.uniforms, own);
  s.vertexShader = 'varying vec3 vWax, vPlace; varying vec2 vThin;\n' + s.vertexShader.replace('#include <begin_vertex>', `#include <begin_vertex>
    vWax = position * 1000.; vPlace = (modelMatrix * vec4(position, 1.)).xyz; vThin = uv;`);
  s.fragmentShader = `varying vec3 vWax, vPlace; varying vec2 vThin;
    uniform vec3 waxTop, waxFoot, waxGlow, flameAt; uniform vec4 waxBed; uniform vec2 waxSpan; uniform float waxPeak, waxFlick, waxBurn;
    uniform mat3 normalMatrix;
    ${NOISE}
    ` + s.fragmentShader
    .replace('#include <shadowmap_pars_fragment>', `#include <shadowmap_pars_fragment>
    vec3 through(float mm) { return exp(-mm * vec3(.055, .12, .27)) / (1. + .6 * mm); }
    #if defined( USE_SHADOWMAP ) && NUM_DIR_LIGHT_SHADOWS > 0
    vec3 seep(sampler2D map, DirectionalLightShadow s, vec4 at, float facing, float seen, vec2 spin) {
      vec3 p = at.xyz / at.w, sum = vec3(0.);
      float mm = .0016 / (s.shadowNormalBias * s.shadowMapSize.x), deep = 562.5 * s.shadowNormalBias / -s.shadowBias;
      for (int i = 0; i < 6; i++) sum += through(max(0., (p.z - shadowDepth(map, p.xy + vogel(i, 6, spin) * 2.6 * mm)) * deep - .7));
      sum /= 6.;
      vec3 wrap = vec3(.24, .14, .07), front = max((facing + wrap) / ((1. + wrap) * (1. + wrap)), 0.);
      return front * mix(vec3(seen), sum, .35 + .65 * smoothstep(.3, -.05, facing)) + .42 * sum * smoothstep(.35, -.5, facing);
    }
    #endif`)
    .replace('#include <color_fragment>', `
      float thin = max(vThin.x, 0.), soot = vThin.y * (.55 + .9 * cloud(vWax * .33 + 70.)), px = length(fwidth(vWax));
      float patchy = cloud(vWax * .085) - .5, fine = cloud(vWax * vec3(.5, .34, .5) + 9.) - .5;
      vec3 tone = mix(waxFoot, waxTop, smoothstep(0., 1., (vWax.y - waxSpan.x) / (waxSpan.y - waxSpan.x) + .2 * patchy));
      tone *= 1. + .12 * patchy + .07 * fine;
      // Fat crystallised as it cooled: pale clouds under the skin.
      tone *= 1. + .16 * (cloud(vWax * .9 + 30.) * .6 + cloud(vWax * 2.3 + 60.) * .4 - .5) * (1. - smoothstep(.4, 1.6, px));
      tone = mix(tone, waxBed.rgb, waxBed.a * thin);
      tone *= mix(vec3(1.), vec3(.95, .80, .56), smoothstep(.04, .5, soot)) * mix(vec3(1.), vec3(.5, .27, .14), smoothstep(.5, .78, soot));
      tone = mix(tone, vec3(.02, .014, .01), smoothstep(.62, .98, soot));
      ${wet ? 'tone *= vec3(.8, .58, .34);                 // clear melt over darker wax' : ''}
      diffuseColor.rgb = tone;`)
    .replace('#include <roughnessmap_fragment>', wet ? 'float roughnessFactor = .045;' : `float roughnessFactor = roughness + .16 * patchy + .1 * fine;`)
    .replace('#include <normal_fragment_maps>', `
      {
        vec3 lean = ${wet ? '.006 * swell(vWax, .5)' : '.022 * swell(vWax, .32) + .016 * swell(vWax + 9., 1.1) * (1. - smoothstep(.5, 2., px)) + .012 * swell(vWax + 40., 4.3) * (1. - smoothstep(.12, .5, px))'};
        lean = normalMatrix * lean;
        normal = normalize(normal - lean + normal * dot(lean, normal));
      }`)
    .replace('#include <emissivemap_fragment>', `
      {
        vec3 light = vColor.rgb * waxGlow * ${wet ? 'vec3(.62, .44, .18)' : '(1. + .16 * patchy + .09 * fine)'};
        totalEmissiveRadiance += light / (1. + light.r / waxPeak) * waxBurn * mix(waxFlick, 1., still);  // the brightest parts give way, as on film
      }`)
    .replace('#include <lights_fragment_begin>', `#include <lights_fragment_begin>
      // Beside a run of wax it is a little darker: the live picture gets that from its screen-space occlusion, a still would
      // lose it. In the hollow, light goes from wall to wall and comes out warmer.
      vec3 waxNook = smoothstep(0., .45, vColor.a) * (1. - max(-vThin.x, 0.) * mix(.3, 1., still) * vec3(.38, .56, .74));
      vec3 waxBounce = max(vec3(1.), (vColor.a * (2.0404 * material.diffuseColor - .3324) - 4.7951 * material.diffuseColor + .6417) * vColor.a + 2.7552 * material.diffuseColor + .6903);
      #if defined( USE_SHADOWMAP ) && NUM_DIR_LIGHT_SHADOWS > 0
      {
        float turn = 6.2831853 * ign(gl_FragCoord.xy + 5.588238 * noiseSeed + 31.7);
        vec2 spin = vec2(cos(turn), sin(turn)); vec3 sum = vec3(0.);
        #pragma unroll_loop_start
        for ( int i = 0; i < NUM_DIR_LIGHTS; i ++ ) {
          #if UNROLLED_LOOP_INDEX < NUM_DIR_LIGHT_SHADOWS
          if (directionalLights[ i ].color.g > 0.) sum += directionalLights[ i ].color * seep(directionalShadowMap[ i ], directionalLightShadows[ i ], vDirectionalShadowCoord[ i ], dot(geometryNormal, directionalLights[ i ].direction), lit[ i ], spin);
          #endif
        }
        #pragma unroll_loop_end
        #ifdef CANDLE_NEAR
          sum += candleLight(vNear, inverseTransformDirection(geometryNormal, viewMatrix));
        #endif
        reflectedLight.directDiffuse = sum * waxNook * waxBounce * RECIPROCAL_PI * material.diffuseColor;
      }
      #endif`)
    .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
      iblIrradiance = mix(iblIrradiance, getIBLIrradiance(-geometryNormal) * (1. - still), .45 * thin) * waxNook * waxBounce;
      ${wet ? `{                                              // the flame, upside down in the melt
        vec3 d = inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix), q = flameAt - vPlace;
        float t = max(dot(q.xz, d.xz) / max(dot(d.xz, d.xz), 1e-5), 0.), y = t * d.y - q.y, off = length(d.xz * t - q.xz);
        radiance += vec3(42., 33., 13.) * waxBurn * smoothstep(.0045, .0015, off) * smoothstep(.001, .01, y) * smoothstep(.032, .018, y);
      }` : ''}`);
});

/** Charred cotton. Vertex colour: how burnt, still glowing, ash. */
const wick = own => hook('candle-wick', s => {
  Object.assign(s.uniforms, own);
  s.vertexShader = 'varying vec3 vWax;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvWax = position * 1000.;');
  s.fragmentShader = `varying vec3 vWax; uniform float waxBurn; ${NOISE}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      float fibre = cloud(vWax * vec3(5., 2.2, 5.));
      diffuseColor.rgb = mix(vec3(.30, .19, .09), vec3(.006, .005, .005), vColor.r) * (.6 + .8 * fibre) + .05 * vColor.b * smoothstep(.45, .8, fibre);`)
    .replace('#include <emissivemap_fragment>', `
      totalEmissiveRadiance += vec3(1.7, .62, .06) * vColor.g * waxBurn * smoothstep(.3, .75, fibre);`);
});

// ------------------------------------------------------------------ the light on other things

/**
 * What burning candles do to a surface near them. The practical light has no shadow, so this replaces it: the wax
 * glows as a column cut into slices, each a wide strip seen from the surface, and the flame shows over the brim.
 */
const near = (n, shared) => hook(`candle-light-${n}`, s => {
  Object.assign(s.uniforms, shared);
  s.vertexShader = 'varying vec3 vNear;\n' + s.vertexShader.replace('#include <project_vertex>', '#include <project_vertex>\nvNear = (modelMatrix * vec4(transformed, 1.)).xyz;');
  s.fragmentShader = `#define CANDLE_NEAR
    varying vec3 vNear;
    uniform vec4 candleUp[ ${n} ]; uniform vec3 candleAt[ ${n} ], candleWall[ ${BANDS} ], candleSize, candleFire; uniform vec2 candleTray; uniform float candleFlick;
    ` + s.fragmentShader
    .replace('#include <shadowmap_pars_fragment>', `#include <shadowmap_pars_fragment>
    // Irradiance. A strip of wall between two directions gives half the difference of their sines.
    vec3 candleLight(vec3 p, vec3 n) {
      vec3 sum = vec3(0.);
      float r = candleSize.x, slice = candleSize.y / ${BANDS}.;
      for (int i = 0; i < ${n}; i++) {
        vec3 up = candleUp[ i ].xyz, q = p - candleAt[ i ];
        float y = dot(q, up), far = length(q - y * up), gap = max(far - r, .0004), low = -9.;
        vec3 out1 = (q - y * up) / max(far, 1e-5);
        if (candleTray.x > 0. && y < candleTray.y) {
          if (far > candleTray.x) low = y + (candleTray.y - y) * gap / (far - candleTray.x);
          else if (y < -.0005) continue;
        }
        vec2 m = vec2(-dot(n, out1), dot(n, up)); float flat1 = max(length(m), 1e-4); m /= flat1;
        float before = 0., faced = 0.;
        for (int k = 0; k <= ${BANDS}; k++) {
          vec2 e = normalize(vec2(gap, max(float(k) * slice, low) - y));
          float faces = dot(m, e), side = m.x * e.y - m.y * e.x, sine = faces < 0. ? sign(side) : side;
          if (k > 0 && max(faces, faced) > 0.) sum += candleWall[ k - 1 ] * abs(sine - before) * 1.5708 * flat1 * r / max(far, r) * candleUp[ i ].w;
          before = sine; faced = faces;
        }
        vec3 d = up * (candleSize.z - y) - out1 * far; float dd = max(dot(d, d), 1e-5);
        float over = y + (candleSize.z - y) * gap / max(far, r);         // height at which the line to the flame passes the wall
        sum += candleFire * candleUp[ i ].w * smoothstep(-.004, .004, over - candleSize.y) * max(dot(n, d), 0.) / (dd * sqrt(dd));
      }
      return sum * mix(candleFlick, 1., still);
    }
    // Radiance of the candles seen from o along d.
    vec3 candleIn(vec3 o, vec3 d, float blur) {
      vec3 sum = vec3(0.);
      for (int i = 0; i < ${n}; i++) {
        vec3 up = candleUp[ i ].xyz, q = o - candleAt[ i ];
        float a = dot(d, up), b = dot(q, up), t = max((a * b - dot(q, d)) / max(1. - a * a, 1e-4), 0.), y = b + a * t;
        if (candleTray.x > 0. && b < -.0005) continue;
        float w = t * blur + .0006, off = length(q + d * t - up * y), k = clamp(y / candleSize.y * ${BANDS}. - .5, 0., ${BANDS - 1}.);
        vec3 seen = mix(candleWall[ int(k) ], candleWall[ min(int(k) + 1, ${BANDS - 1}) ], fract(k)) * smoothstep(candleSize.x + w, candleSize.x - w, off) * smoothstep(-w, w, y) * smoothstep(candleSize.y + w, candleSize.y - w, y);
        seen += vec3(5., 3., 1.1) * .004 / (.004 + w) * smoothstep(.004 + w, .0, off) * smoothstep(.016 + w, .008, abs(y - candleSize.z));
        sum += seen * candleUp[ i ].w;
      }
      return sum * mix(candleFlick, 1., still);
    }`)
    .replace('#include <lights_fragment_begin>', T.ShaderChunk.lights_fragment_begin.replace('getPointLightInfo( pointLight, geometryPosition, directLight );', '$& directLight.color = vec3( 0. );') + `
      reflectedLight.directDiffuse += candleLight(vNear, inverseTransformDirection(geometryNormal, viewMatrix)) * RECIPROCAL_PI * material.diffuseColor;`)
    .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
      {
        vec3 d = inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix);
        radiance += candleIn(vNear, d, material.roughness);
        #ifdef USE_CLEARCOAT
          clearcoatRadiance += candleIn(vNear, d, material.clearcoatRoughness);
        #endif
      }`);
});

// ------------------------------------------------------------------ the flame

/** Calm and full, dark round the wick. It leans away from a finger, and goes out under one. */
class CandleFlame extends Flame {
  constructor({ height = .034, width = .0135 } = {}) {
    super({ height, width, gas: false, lamp: false });
    this.half = width / 2; this.push = v3();
    this.mesh.material.fragmentShader = `uniform float time, lit; varying vec2 q;
      float wave(float a, float b) { return .6 * sin(time * a) + .4 * sin(time * b + 1.7); }
      void main() {
        float v = q.y * 1.25 / (1. + .04 * wave(5.3, 8.1)), x = q.x * 2.4 - v * v * .16 * wave(2.9, 4.7);
        if (v >= 1.) discard;
        // Round at the foot, widest at a third of its height and drawn out to a point.
        float t = v < .3 ? (.3 - v) / .335 : (v - .3) / .7, w = v < .3 ? sqrt(1. - t * t) : pow(1. - t * t, 1.18);
        float r = abs(x) / max(w, 1e-3), deep = sqrt(max(1. - r * r, 0.));
        // Soot shines yellow where there is much of it to look through, orange along the edge and towards the tip.
        float hot = deep * smoothstep(.0, .36, v) * mix(1., .4, smoothstep(.6, 1., v));
        vec3 c = mix(vec3(1.9, .74, .05), vec3(6.6, 5.7, 2.5), hot) * smoothstep(1., .58, r) * smoothstep(-.02, .22, v) * smoothstep(1., .93, v);
        // Vapour that does not burn yet hangs round the wick; under it the flame is thin and blue.
        c *= mix(vec3(1.), vec3(.075, .032, .008), smoothstep(1., .3, length(vec2(x / .46, (v - .09) / .2))));
        c += vec3(.0, .03, .11) * smoothstep(.22, .02, v) * smoothstep(1.15, .85, r) * smoothstep(.1, .85, r);
        gl_FragColor = vec4(c * lit * smoothstep(.0, .07, v), 1.);
      }`;
  }

  /** Works out how far fingers push it aside; true if one covers the wick. Once it is out, being near is enough to keep it so. */
  dodge(dt, foot, fingers, out = false) {
    const h = this.height, keep = this.half + (out ? .012 : .003), low = (out ? .7 : .3) * h, want = WANT.set(0, 0, 0);
    let covered = false;
    for (const f of fingers) {
      // Highest and lowest the finger gets within the flame's reach, tried at a few points along it.
      for (let k = 0; k <= 4; k++) {
        const p = P.copy(f.A).lerp(f.B, k / 4).sub(foot), y = p.y;
        p.y = 0;
        const off = p.length(), at = T.MathUtils.clamp(y, 0, h), room = Math.hypot(off, y - at) - f.r;
        if (room > keep) continue;
        if (at < low && off < f.r + (out ? keep : this.half)) covered = true;
        want.addScaledVector(p.divideScalar(-Math.max(off, 1e-4)), (keep - room) / Math.max((at / h) ** 2, .12) / 3);
      }
    }
    if (want.length() > h) want.setLength(h);
    this.push.lerp(want, 1 - Math.exp(-dt * 14));
    return covered;
  }
  lean() { this.uniforms.bend.value.add(this.push); }
}
