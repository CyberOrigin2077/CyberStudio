// The photo studio every close-up shares: softbox reflections, area-light shadows, live
// ambient occlusion, and a still render that accumulates once nothing moves.
//
// Lighting is split three ways so that both render paths agree:
//   ambient  scrim, flats and floor bounce. Live: image-based light + screen-space AO.
//            Still: one shadowed dome sample per frame.
//   key, rim softboxes. Diffuse comes from a directional light, the reflection from a
//            prefiltered card map, and both are multiplied by the same shadow.
import * as T from '/assets/salon/three.js';

const rad = T.MathUtils.degToRad;

export const KEY = { dir: new T.Vector3(-.62, 1.0, .66).normalize(), half: [.36, .27], angle: rad(14), tint: [1, .955, .9], power: 3.0, card: 13 };
export const RIM = { dir: new T.Vector3(.78, .62, -.86).normalize(), half: [.15, .5], angle: rad(9), tint: [.8, .9, 1], power: 2.5, card: 15 };

// Ambient cards: unit centre, up axis, tangent half extents, edge softness, radiance.
const CARDS = [
  { c: [.05, 1, .1], u: [0, 0, 1], h: [.95, .55], s: .4, e: [.95, .97, 1] },
  { c: [.97, .22, .28], u: [0, 1, 0], h: [.3, .9], s: .26, e: [1.05, 1.1, 1.12] },
  { c: [-.96, .15, -.24], u: [0, 1, 0], h: [.22, 1.], s: .16, e: [2.1, 2.2, 2.15] },
  { c: [.02, -.3, 1], u: [0, 1, 0], h: [1.1, .16], s: .2, e: [.42, .42, .4] },
].map(k => ({ ...k, c: new T.Vector3(...k.c).normalize(), u: new T.Vector3(...k.u) }));
const FLOOR = [.082, .086, .08], WALL = [.045, .052, .05], CEIL = [.07, .075, .078];

const step = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
function card(d, k) {
  const z = d.dot(k.c);
  if (z <= .02) return 0;
  const r = new T.Vector3().crossVectors(k.u, k.c).normalize(), v = new T.Vector3().crossVectors(k.c, r);
  const x = Math.abs(d.dot(r) / z) - k.h[0], y = Math.abs(d.dot(v) / z) - k.h[1];
  return (1 - step(-k.s, k.s, x)) * (1 - step(-k.s, k.s, y));
}
function ambient(d) {
  const a = step(-.25, .12, d.y), b = step(.2, 1, d.y);
  const c = [0, 1, 2].map(i => { const w = FLOOR[i] + (WALL[i] - FLOOR[i]) * a; return w + (CEIL[i] - w) * b; });
  for (const k of CARDS) { const w = card(d, k); for (let i = 0; i < 3; i++) c[i] += w * k.e[i]; }
  return c;
}

// Dome samples with probability proportional to radiance, so every still frame carries equal energy.
const DOME = (() => {
  const n = 4096, dirs = [], cdf = new Float32Array(n);
  let sum = 0;
  for (let i = 0; i < n; i++) {
    const y = 1 - 2 * (i + .5) / n, r = Math.sqrt(1 - y * y), a = i * 2.399963229728653;
    const d = new T.Vector3(r * Math.cos(a), y, r * Math.sin(a)), c = ambient(d);
    const l = .2126 * c[0] + .7152 * c[1] + .0722 * c[2];
    sum += l;
    cdf[i] = sum;
    dirs.push({ d, c: c.map(x => x / l) });
  }
  return { dirs, cdf, sum, power: sum * 4 * Math.PI / n };
})();
function domeSample(u, out) {
  const { cdf, sum, dirs } = DOME;
  let lo = 0, hi = cdf.length - 1;
  const x = u * sum;
  while (lo < hi) { const m = (lo + hi) >> 1; if (cdf[m] < x) lo = m + 1; else hi = m; }
  out.copy(dirs[lo].d);
  return dirs[lo].c;
}
// The same ambient light as nine spherical-harmonic terms, for surfaces lit per vertex.
const SH = (() => {
  const c = Array.from({ length: 9 }, () => [0, 0, 0]), n = DOME.dirs.length, k = [1, 2 / 3, 2 / 3, 2 / 3, .25, .25, .25, .25, .25];
  for (const { d } of DOME.dirs) {
    const { x, y, z } = d, e = ambient(d);
    const b = [.282095, .488603 * y, .488603 * z, .488603 * x, 1.092548 * x * y, 1.092548 * y * z, .315392 * (3 * z * z - 1), 1.092548 * x * z, .546274 * (x * x - y * y)];
    b.forEach((v, i) => { for (let q = 0; q < 3; q++) c[i][q] += v * e[q] * 4 * Math.PI / n * k[i]; });
  }
  return c;
})();
const halton = (i, b) => { let f = 1, r = 0; while (i > 0) { f /= b; r += f * (i % b); i = Math.floor(i / b); } return r; };

// ---------------------------------------------------------------- shader patches

export const shared = {
  cardMap: { value: null },
  keyTint: { value: new T.Color(...KEY.tint) }, rimTint: { value: new T.Color(...RIM.tint) },
  still: { value: 0 }, noiseSeed: { value: 0 },
};
const C = T.ShaderChunk;
const swap = (chunk, a, b) => {
  if (!C[chunk].includes(a)) throw new Error(`three.js changed: ${chunk}`);
  C[chunk] = C[chunk].replace(a, b);
};

// Percentage-closer soft shadows; shadowRadius carries tan(light radius) in map units per depth unit.
{
  const s = C.shadowmap_pars_fragment, a = s.indexOf('float getShadow('), b = s.indexOf('vec2 cubeToUV(');
  C.shadowmap_pars_fragment = s.slice(0, a) + `
  uniform float still, noiseSeed;
  #ifndef SHADOW_TAPS
    #define SHADOW_TAPS 12
  #endif
  float ign(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(.06711056, .00583715)))); }
  // Points on a sunflower spiral; spin holds the cosine and sine of this pixel's rotation.
  const vec2 SPIRAL[ 16 ] = vec2[ 16 ](vec2(1.00000, 0.00000), vec2(-0.73737, 0.67549), vec2(0.08743, -0.99617), vec2(0.60844, 0.79360), vec2(-0.98471, -0.17418), vec2(0.84376, -0.53673), vec2(-0.25960, 0.96572), vec2(-0.46091, -0.88745), vec2(0.93932, 0.34304), vec2(-0.92435, 0.38156), vec2(0.42385, -0.90573), vec2(0.29928, 0.95416), vec2(-0.86521, -0.50141), vec2(0.97668, -0.21472), vec2(-0.57513, 0.81806), vec2(-0.12851, -0.99171));
  vec2 vogel(int i, int n, vec2 spin) {
    vec2 d = SPIRAL[ i ] * sqrt((float(i) + .5) / float(n));
    return vec2(d.x * spin.x - d.y * spin.y, d.x * spin.y + d.y * spin.x);
  }
  float shadowDepth(sampler2D m, vec2 uv) { return unpackRGBAToDepth(texture2D(m, uv)); }
  float getShadow(sampler2D shadowMap, vec2 shadowMapSize, float shadowIntensity, float shadowBias, float shadowRadius, vec4 shadowCoord) {
    vec3 p = shadowCoord.xyz / shadowCoord.w;
    p.z += shadowBias;
    if (p.x < 0. || p.x > 1. || p.y < 0. || p.y > 1. || p.z > 1.) return 1.;
    // Fade only the receiving paper at the boundary of our finite light frustum.
    // A hand high above a small part casts beyond the cropped shadow map.
    #ifdef STUDIO_PAPER
      vec2 edge = min(p.xy, 1. - p.xy);
      shadowIntensity *= smoothstep(.004, .155, min(edge.x, edge.y));
    #endif
    float texel = 1. / shadowMapSize.x;
    float phi = 6.2831853 * ign(gl_FragCoord.xy + 5.588238 * noiseSeed);
    vec2 spin = vec2(cos(phi), sin(phi));
    float lit = 0.;
    if (still > .5) {
      for (int i = 0; i < 4; i++) lit += step(p.z, shadowDepth(shadowMap, p.xy + vogel(i, 4, spin) * texel * 1.1));
      return mix(1., lit * .25, shadowIntensity);
    }
    float reach = min(shadowRadius * p.z, .045), depth = 0., found = 0.;
    // A sample blocks light only if it lies inside the cone from here to the softbox. Without
    // this, a rounded surface finds its own flank and shades itself.
    for (int i = 0; i < SHADOW_TAPS; i++) {
      float far = (float(i) + .4) / float(SHADOW_TAPS) * max(reach, 2. * texel);
      vec2 o = SPIRAL[ i ] * far;
      float d = shadowDepth(shadowMap, p.xy + vec2(o.x * spin.x - o.y * spin.y, o.x * spin.y + o.y * spin.x));
      if ((p.z - d) * shadowRadius > max(far - 1.5 * texel, 0.)) { depth += d; found += 1.; }
    }
    if (found < .5) return 1.;
    float size = clamp((p.z - depth / found) * shadowRadius, 1.4 * texel, reach + texel), slope = .5 / shadowRadius;
    for (int i = 0; i < SHADOW_TAPS; i++) {
      vec2 o = vogel(i, SHADOW_TAPS, vec2(-spin.y, spin.x)) * size;
      lit += step(p.z - max(length(o) - 1.5 * texel, 0.) * slope, shadowDepth(shadowMap, p.xy + o));
    }
    return mix(1., lit / float(SHADOW_TAPS), shadowIntensity);
  }
  ` + s.slice(b);
}
{
  const call = /directLight\.color \*= (\( directLight\.visible && receiveShadow \) \? getShadow\( directionalShadowMap[^;]+);/;
  if (!call.test(C.lights_fragment_begin)) throw new Error('three.js changed: directional shadows');
  C.lights_fragment_begin = 'float lit[ 4 ]; lit[ 0 ] = lit[ 1 ] = lit[ 2 ] = lit[ 3 ] = 1.;\n'
    // The dome is dark in live frames: do not sample its shadow then.
    + C.lights_fragment_begin.replace(call, 'lit[ i ] = $1;\n\t\tdirectLight.color *= lit[ i ];').replace('( directLight.visible && receiveShadow )', '( receiveShadow && directLight.color.g > 0. )')
      // In a live frame, a face well turned away from a softbox gets nothing from it: no need to look.
      .replace('? getShadow( directionalShadowMap', '? still < .5 && dot( geometryNormal, directLight.direction ) < -.12 ? 0. : getShadow( directionalShadowMap')
    // Highlights of the softboxes come from the card map, so drop the point-light ones.
    + '\nreflectedLight.directSpecular = vec3(0.);\n#ifdef USE_CLEARCOAT\n clearcoatSpecularDirect = vec3(0.);\n#endif\n';
}
swap('lights_fragment_maps', 'iblIrradiance += getIBLIrradiance( geometryNormal );', 'iblIrradiance += getIBLIrradiance( geometryNormal ) * (1. - still);');
swap('lights_fragment_maps', 'radiance += getIBLRadiance( geometryViewDir, geometryNormal, material.roughness );',
  `float open = mix(1., lit[ 2 ], .85 * still);
   radiance += open * getIBLRadiance( geometryViewDir, geometryNormal, material.roughness )
     + softboxes( geometryViewDir, geometryNormal, material.roughness, lit[ 0 ], lit[ 1 ] );`);
swap('lights_fragment_maps', 'clearcoatRadiance += getIBLRadiance( geometryViewDir, geometryClearcoatNormal, material.clearcoatRoughness );',
  `clearcoatRadiance += open * getIBLRadiance( geometryViewDir, geometryClearcoatNormal, material.clearcoatRoughness )
     + softboxes( geometryViewDir, geometryClearcoatNormal, material.clearcoatRoughness, lit[ 0 ], lit[ 1 ] );`);
C.envmap_physical_pars_fragment += `
#if defined( USE_ENVMAP ) && defined( ENVMAP_TYPE_CUBE_UV )
  uniform sampler2D cardMap;
  uniform vec3 keyTint, rimTint;
  vec3 softboxes(vec3 viewDir, vec3 n, float roughness, float key, float rim) {
    vec3 r = reflect(-viewDir, n);
    r = inverseTransformDirection(normalize(mix(r, n, roughness * roughness)), viewMatrix);
    vec4 c = textureCubeUV(cardMap, r, roughness);
    return (keyTint * c.r * key + rimTint * c.g * rim) * envMapIntensity;
  }
#endif`;

/**
 * Diffuse light evaluated per vertex, for hair and needles: thousands of thin overlapping
 * pieces where lighting every fragment would cost far more and show no difference.
 * Vertex shader: call `studioLight(viewNormal, random01)` after `#include <shadowmap_vertex>`.
 */
export const VERTEX_LIGHT = `
  #include <packing>
  uniform float still, noiseSeed;
  struct DirectionalLight { vec3 direction; vec3 color; };
  uniform DirectionalLight directionalLights[ NUM_DIR_LIGHTS ];
  #ifdef USE_SHADOWMAP
    uniform sampler2D directionalShadowMap[ NUM_DIR_LIGHT_SHADOWS ];
  #endif
  vec2 spiral(int i, float phi) { float t = float(i) * 2.39996323 + phi; return sqrt((float(i) + .5) / 6.) * vec2(cos(t), sin(t)); }
  float vertexShadow(sampler2D m, float texel, float bias, float radius, vec4 c, float phi) {
    vec3 p = c.xyz / c.w;
    p.z += bias;
    if (p.x < 0. || p.x > 1. || p.y < 0. || p.y > 1. || p.z > 1.) return 1.;
    float lit = 0.;
    if (still > .5) {
      for (int i = 0; i < 2; i++) lit += step(p.z, unpackRGBAToDepth(texture2D(m, p.xy + spiral(i, phi) * texel * 1.6)));
      return lit * .5;
    }
    float reach = min(radius * p.z, .045), depth = 0., found = 0.;
    for (int i = 0; i < 6; i++) {
      float d = unpackRGBAToDepth(texture2D(m, p.xy + spiral(i, phi) * max(reach, 2. * texel)));
      if (d < p.z) { depth += d; found += 1.; }
    }
    if (found < .5) return 1.;
    float size = clamp((p.z - depth / found) * radius, 1.4 * texel, reach + texel);
    for (int i = 0; i < 6; i++) lit += step(p.z, unpackRGBAToDepth(texture2D(m, p.xy + spiral(i, phi + 1.7) * size)));
    return lit / 6.;
  }
  vec3 ambientLight(vec3 n) {
    return ${SH.map((c, i) => `vec3(${c.map(x => x.toFixed(5)).join(',')})` + ['*.282095', '*.488603*n.y', '*.488603*n.z', '*.488603*n.x', '*1.092548*n.x*n.y', '*1.092548*n.y*n.z', '*.315392*(3.*n.z*n.z-1.)', '*1.092548*n.x*n.z', '*.546274*(n.x*n.x-n.y*n.y)'][i]).join('\n      + ')};
  }
  vec3 studioLight(vec3 n, float seed) {
    vec3 sum = (1. - still) * max(ambientLight(inverseTransformDirection(n, viewMatrix)), 0.);
    float phi = 6.2831853 * fract(seed + .61803 * noiseSeed), s;
    #pragma unroll_loop_start
    for (int i = 0; i < NUM_DIR_LIGHTS; i ++) {
      s = max(0., dot(n, directionalLights[ i ].direction));
      #if defined( USE_SHADOWMAP ) && ( UNROLLED_LOOP_INDEX < NUM_DIR_LIGHT_SHADOWS )
      if (s > 0. && directionalLights[ i ].color.g > 0.) s *= vertexShadow(directionalShadowMap[ i ], 1. / directionalLightShadows[ i ].shadowMapSize.x, directionalLightShadows[ i ].shadowBias, directionalLightShadows[ i ].shadowRadius, vDirectionalShadowCoord[ i ], phi);
      #endif
      sum += directionalLights[ i ].color * s * .3183099;
    }
    #pragma unroll_loop_end
    return sum;
  }`;

/** Give a material the studio's lighting. Hooks edit the shader; each needs a stable `key`. */
export function adopt(material, ...hooks) {
  // On a light sweep the contrast of glass comes from its longer optical path
  // near the silhouette. Retain the reflections of the studio's strip lights.
  if (material.transparent && /^(Flint|Umber) ·/.test(material.name)) {
    hooks.push(hook('glass-edge', shader => {
      shader.fragmentShader = shader.fragmentShader.replace('#include <opaque_fragment>', `
        float grazing = 1. - saturate(abs(dot(normal, geometryViewDir)));
        float thickness = smoothstep(.18, .94, grazing);
        diffuseColor.a = mix(diffuseColor.a, .95, thickness);
        outgoingLight = totalDiffuse * mix(vec3(.68), vec3(.084, .10, .124), thickness)
          + totalSpecular * (1.25 + thickness);
        #include <opaque_fragment>`);
    }));
  }
  material.onBeforeCompile = shader => {
    Object.assign(shader.uniforms, shared);
    for (const h of hooks) h(shader);
  };
  material.customProgramCacheKey = () => 'studio|' + hooks.map(h => h.key ?? h.toString()).join('|');
  return material;
}
export const hook = (key, fn) => Object.assign(fn, { key });

// ---------------------------------------------------------------- full-screen passes

const tri = new T.BufferGeometry();
tri.setAttribute('position', new T.BufferAttribute(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0]), 3));
const quadScene = new T.Scene(), quad = new T.Mesh(tri), quadCam = new T.OrthographicCamera();
quad.frustumCulled = false;
quadScene.add(quad);
const pass = (fragmentShader, uniforms, defines = {}) => new T.ShaderMaterial({
  uniforms, defines, fragmentShader, depthTest: false, depthWrite: false, toneMapped: false,
  vertexShader: 'varying vec2 vUv; void main(){ vUv = position.xy*.5+.5; gl_Position = vec4(position.xy,0.,1.); }',
});

const AO = `
  varying vec2 vUv;
  uniform sampler2D depthMap;
  uniform mat4 projInv;
  uniform vec2 px, scale;
  uniform float radius, seed, far;
  // Snap to full-resolution texel centres: half-resolution pixels fall between them.
  vec3 at(vec2 uv) {
    uv = (floor(uv / px + .25) + .5) * px;
    vec4 p = projInv * vec4(vec3(uv, texture2D(depthMap, uv).r) * 2. - 1., 1.);
    return p.xyz / p.w;
  }
  float ign(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(.06711056, .00583715)))); }
  void main() {
    if (texture2D(depthMap, vUv).r >= 1.) { gl_FragColor = vec4(1.); return; }
    vec3 p = at(vUv);
    // Only around the subject: the backdrop is too far away for this radius to resolve.
    float near = 1. - smoothstep(1.5, 2.3, -p.z / far);
    if (near <= 0.) { gl_FragColor = vec4(1., -p.z, 0., 1.); return; }
    vec3 l = p - at(vUv - vec2(px.x, 0.)), r = at(vUv + vec2(px.x, 0.)) - p;
    vec3 d = p - at(vUv - vec2(0., px.y)), u = at(vUv + vec2(0., px.y)) - p;
    vec3 n = normalize(cross(abs(l.z) < abs(r.z) ? l : r, abs(d.z) < abs(u.z) ? d : u));
    float spin = ign(gl_FragCoord.xy + seed), jump = fract(spin * 7.31 + .37);
    vec2 reach = scale * radius / -p.z;
    float occ = 0.;
    for (int s = 0; s < 3; s++) {
      float a = (float(s) + spin) * 1.0471976;
      vec2 dir = vec2(cos(a), sin(a)) * reach;
      for (int side = 0; side < 2; side++) {
        float horizon = 0.;
        for (int i = 0; i < 5; i++) {
          float t = (float(i) + jump) / 5.;
          vec3 v = at(vUv + dir * max(t * t, .02)) - p;
          float len = length(v);
          horizon = max(horizon, (dot(v, n) / max(len, 1e-5) - .06) * (1. - smoothstep(.55, 1.15, len / radius)));
        }
        occ += horizon;
        dir = -dir;
      }
    }
    gl_FragColor = vec4(clamp(1. - occ / 6. * 1.35 * near, 0., 1.), -p.z, 0., 1.);
  }`;
const BLUR = `
  varying vec2 vUv;
  uniform sampler2D map;
  uniform vec2 dir;
  void main() {
    vec4 c = texture2D(map, vUv);
    float sum = c.r, w = 1.;
    for (int i = -4; i <= 4; i++) {
      if (i == 0) continue;
      vec4 s = texture2D(map, vUv + dir * float(i));
      float k = exp(-float(i*i) * .09) * exp(-abs(s.g - c.g) / (c.g * .004 + 1e-4));
      sum += s.r * k; w += k;
    }
    gl_FragColor = vec4(sum / w, c.g, 0., 1.);
  }`;
const DOWN = `
  varying vec2 vUv;
  uniform sampler2D map, glow; uniform vec2 px; uniform float first;
  vec3 s(vec2 o) { vec3 c = texture2D(map, vUv + o * px).rgb; if (first > .5) c += texture2D(glow, vUv + o * px).rgb; c = min(c, vec3(60.)); return first > .5 ? c * smoothstep(1.4, 5., max(c.r, max(c.g, c.b))) : c; }
  void main() {
    vec3 c = s(vec2(0.)) * .25 + (s(vec2(-1,-1)) + s(vec2(1,-1)) + s(vec2(-1,1)) + s(vec2(1,1))) * .125
      + (s(vec2(-2,0)) + s(vec2(2,0)) + s(vec2(0,-2)) + s(vec2(0,2))) * .0625;
    gl_FragColor = vec4(c, 1.);
  }`;
const UP = `
  varying vec2 vUv;
  uniform sampler2D map, base; uniform vec2 px; uniform float gain;
  void main() {
    vec3 c = texture2D(map, vUv).rgb * .25;
    c += (texture2D(map, vUv+px*vec2(1,0)).rgb + texture2D(map, vUv-px*vec2(1,0)).rgb + texture2D(map, vUv+px*vec2(0,1)).rgb + texture2D(map, vUv-px*vec2(0,1)).rgb) * .125;
    c += (texture2D(map, vUv+px).rgb + texture2D(map, vUv-px).rgb + texture2D(map, vUv+px*vec2(1,-1)).rgb + texture2D(map, vUv+px*vec2(-1,1)).rgb) * .0625;
    gl_FragColor = vec4(c + gain * texture2D(base, vUv).rgb, 1.);
  }`;
const MEAN = `
  varying vec2 vUv; uniform sampler2D prev, map; uniform float weight;
  void main() { gl_FragColor = mix(texture2D(prev, vUv), min(texture2D(map, vUv), vec4(80.)), weight); }`;
const FINISH = `
  varying vec2 vUv;
  uniform sampler2D live, mean, ao, bloom, glow;
  uniform float blend, aoPower, exposure, bloomPower, time, aspect, vignette;
  uniform vec2 size;
  vec3 compress(vec3 c) {
    float peak = max(c.r, max(c.g, c.b));
    const float start = .74;
    if (peak < start) return c;
    float d = 1. - start, top = 1. - d * d / (peak + d - start);
    c *= top / peak;
    return mix(c, vec3(top), 1. - 1. / (.16 * (peak - top) + 1.));
  }
  float hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
  // Catmull-Rom in five taps: live frames are often drawn smaller than they are shown.
  vec3 enlarge(sampler2D map, vec2 uv) {
    vec2 p = uv * size, c = floor(p - .5) + .5, f = p - c;
    vec2 w0 = f * (-.5 + f * (1. - .5 * f)), w1 = 1. + f * f * (-2.5 + 1.5 * f), w2 = f * (.5 + f * (2. - 1.5 * f)), w3 = f * f * (-.5 + .5 * f);
    vec2 w = w1 + w2, a = (c - 1.) / size, b = (c + w2 / w) / size, d = (c + 2.) / size;
    vec4 s = vec4(texture2D(map, b).rgb, 1.) * w.x * w.y
      + vec4(texture2D(map, vec2(b.x, a.y)).rgb, 1.) * w.x * w0.y + vec4(texture2D(map, vec2(b.x, d.y)).rgb, 1.) * w.x * w3.y
      + vec4(texture2D(map, vec2(a.x, b.y)).rgb, 1.) * w0.x * w.y + vec4(texture2D(map, vec2(d.x, b.y)).rgb, 1.) * w3.x * w.y;
    return max(s.rgb / s.a, .8 * texture2D(map, uv).rgb);   // without a dark rim around bright things
  }
  void main() {
    float a = mix(1., texture2D(ao, vUv).r, aoPower);
    vec3 c = blend < 1. ? enlarge(live, vUv) * mix(vec3(a), vec3(1.), .12 * (1. - a)) : vec3(0.);
    if (blend > 0.) c = mix(c, texture2D(mean, vUv).rgb, blend);
    c += texture2D(glow, vUv).rgb + texture2D(bloom, vUv).rgb * bloomPower;
    vec2 q = (vUv - .5) * vec2(min(aspect, 1.7), 1.);
    c *= exposure * (1. - vignette * smoothstep(.35, 1.05, length(q)));
    c = compress(max(c, 0.));
    c = mix(c, c * c * (3. - 2. * c), .16);
    c = mix(c * 12.92, 1.055 * pow(c, vec3(1. / 2.4)) - .055, step(.0031308, c));
    c += (hash(gl_FragCoord.xy + 61. * fract(time)) - .5) * .011;
    gl_FragColor = vec4(c, 1.);
  }`;

// ---------------------------------------------------------------- the studio

export const STILL_FRAMES = 160;

export class Studio {
  constructor(canvas) {
    const r = this.renderer = new T.WebGLRenderer({ canvas, antialias: false, depth: false, stencil: false, powerPreference: 'high-performance' });
    r.shadowMap.enabled = true;
    r.shadowMap.type = T.BasicShadowMap;
    r.info.autoReset = false;
    this.scene = new T.Scene();
    this.camera = new T.PerspectiveCamera(26, 1, .02, 60);
    this.focus = new T.Vector3();      // what the shadows and depth of field are centred on
    this.reach = .4;                   // radius of the lit region, metres
    this.aperture = 0;                 // lens radius for the still render, metres
    this.exposure = 1;
    this.liveScale = 1;
    this.sharp = null;                 // point in focus for the still render; defaults to `focus`
    this.patient = false;              // take still samples no faster than the card finishes them
    this.stillCasters = new Set();     // meshes that only cast shadows in the still render
    this.piles = new Set();            // fur and needles: anything with phase(still)
    this.glow = new Set();             // flames: additive, and allowed to move in a finished still
    this.black = new T.DataTexture(new Uint8Array(4), 1, 1);
    this.black.needsUpdate = true;
    this.still = 2;                    // samples taken at a time
    this.frames = 0;
    this.blend = 0;
    this.time = 0;
    this.#environment();
    this.#lights();
    this.#backdrop();
    const u = v => ({ value: v });
    this.passes = {
      ao: pass(AO, { depthMap: u(null), projInv: u(new T.Matrix4()), px: u(new T.Vector2()), scale: u(new T.Vector2()), radius: u(.03), seed: u(0), far: u(1) }),
      blur: pass(BLUR, { map: u(null), dir: u(new T.Vector2()) }),
      down: pass(DOWN, { map: u(null), glow: u(null), px: u(new T.Vector2()), first: u(0) }),
      up: pass(UP, { map: u(null), base: u(null), px: u(new T.Vector2()), gain: u(1) }),
      mean: pass(MEAN, { prev: u(null), map: u(null), weight: u(1) }),
      finish: pass(FINISH, { live: u(null), mean: u(null), ao: u(null), bloom: u(null), glow: u(null), blend: u(0), aoPower: u(.9), exposure: u(1), vignette: u(.3), bloomPower: u(.03), time: u(0), aspect: u(1), size: u(new T.Vector2()) }),
    };
  }

  #environment() {
    const glsl = v => `vec3(${v.map(x => Number(x).toFixed(5)).join(',')})`;
    const cardCall = k => `card(d, ${glsl(k.c.toArray())}, ${glsl(k.u.toArray())}, vec2(${k.h.map(x => x.toFixed(4)).join(',')}), ${k.s.toFixed(4)})`;
    const shell = body => {
      const scene = new T.Scene();
      scene.add(new T.Mesh(new T.SphereGeometry(10, 64, 32), new T.ShaderMaterial({
        side: T.BackSide, depthWrite: false, toneMapped: false,
        vertexShader: 'varying vec3 dir; void main(){ dir = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }',
        fragmentShader: `varying vec3 dir;
          float card(vec3 d, vec3 c, vec3 u, vec2 h, float s) {
            float z = dot(d, c); if (z <= .02) return 0.;
            vec3 r = normalize(cross(u, c)), v = cross(c, r);
            vec2 q = abs(vec2(dot(d, r), dot(d, v)) / z) - h;
            return (1. - smoothstep(-s, s, q.x)) * (1. - smoothstep(-s, s, q.y));
          }
          void main() { vec3 d = normalize(dir); ${body} }`,
      })));
      return scene;
    };
    const pm = new T.PMREMGenerator(this.renderer);
    this.scene.environment = pm.fromScene(shell(`
      vec3 c = mix(${glsl(FLOOR)}, ${glsl(WALL)}, smoothstep(-.25, .12, d.y));
      c = mix(c, ${glsl(CEIL)}, smoothstep(.2, 1., d.y));
      ${CARDS.map(k => `c += ${cardCall(k)} * ${glsl(k.e)};`).join('\n')}
      gl_FragColor = vec4(c, 1.);`)).texture;
    // A softbox is a little hotter in the middle, which is what makes glossy highlights look photographed.
    const box = (l, up) => {
      const k = { c: l.dir, u: up, h: l.half, s: .035 }, z = `dot(d, ${glsl(l.dir.toArray())})`;
      return `${l.card.toFixed(2)} * ${cardCall(k)} * mix(.62, 1., smoothstep(.86, 1., ${z}))`;
    };
    shared.cardMap.value = pm.fromScene(shell(`gl_FragColor = vec4(${box(KEY, new T.Vector3(0, 1, 0))}, ${box(RIM, new T.Vector3(0, 1, 0))}, 0., 1.);`)).texture;
    pm.dispose();
  }

  #lights() {
    const make = size => {
      const l = new T.DirectionalLight(0xffffff, 1);
      l.castShadow = true;
      l.shadow.mapSize.set(size, size);
      this.scene.add(l, l.target);
      return l;
    };
    this.key = make(2048);
    this.rim = make(1024);
    this.dome = make(1024);
    // One small lamp for flames and fairy lights; always present so that nothing recompiles.
    this.practical = new T.PointLight(0xffffff, 0, 0, 2);
    this.scene.add(this.practical);
    this.key.color.setRGB(...KEY.tint);
    this.rim.color.setRGB(...RIM.tint);
    this.key.intensity = KEY.power;
    this.rim.intensity = RIM.power;
    this.dome.intensity = 0;
  }

  #backdrop() {
    // Seamless paper: floor, a quarter-round sweep and a wall, in units of the subject.
    const pts = [];
    for (let i = 0; i <= 10; i++) pts.push([-9 + i * 1.25, 0]);
    for (let i = 1; i <= 16; i++) { const a = i / 16 * Math.PI / 2; pts.push([3.5 + 3 * Math.sin(a), 3 - 3 * Math.cos(a)]); }
    pts.push([6.5, 14]);
    const pos = [], idx = [], n = pts.length;
    for (const x of [-16, 16]) for (const [z, y] of pts) pos.push(x, y, -z);
    for (let i = 0; i < n - 1; i++) idx.push(i, n + i, i + 1, i + 1, n + i, n + i + 1);
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
    g.setIndex(idx);
    g.computeVertexNormals();
    this.paper = { tone: { value: new T.Color(.17, .185, .176) }, centre: { value: new T.Vector3() }, spread: { value: 1 }, halo: { value: new T.Vector4(0, 0, -1, 0) }, haloSize: { value: 1 } };
    this.paper.product = { value: 0 };
    this.paper.heel = { value: new T.Vector4() };
    const m = new T.MeshStandardMaterial({ color: 0xffffff, roughness: .82, metalness: 0, envMapIntensity: .8 });
    m.defines.STUDIO_PAPER = 1;
    adopt(m, hook('paper', s => {
      Object.assign(s.uniforms, this.paper);
      s.vertexShader = 'varying vec3 vPaper, vPaperClip;\n' + s.vertexShader
        .replace('#include <begin_vertex>', '#include <begin_vertex>\nvPaper = (modelMatrix * vec4(position, 1.)).xyz;')
        .replace('#include <project_vertex>', '#include <project_vertex>\nvPaperClip = gl_Position.xyw;');
      s.fragmentShader = 'varying vec3 vPaper, vPaperClip; uniform vec3 tone, centre; uniform vec4 halo, heel; uniform float spread, haloSize, product;\n' + s.fragmentShader
        .replace('#include <color_fragment>', `#include <color_fragment>
          float fall = length((vPaper - centre) * vec3(1., .8, 1.)) / spread;
          diffuseColor.rgb = tone;`)
        .replace('#include <opaque_fragment>', `// Besides the pool of light under the object, a soft lamp on the paper behind the black hand.
          float lamp = distance(normalize(vPaper - cameraPosition), halo.xyz) / haloSize;
          if (product > .5) {
            // A charcoal cyclorama. Meter the background independently from the
            // object while retaining the key, rim and dome shadow samples.
            vec2 uv = vPaperClip.xy / vPaperClip.z;
            float gradient = smoothstep(-1.2, 1.35, .66 * uv.x - .78 * uv.y);
            vec3 paper = mix(vec3(.013, .024, .019), vec3(.114, .145, .132), gradient);
            vec2 pool = (uv - vec2(.34, -.30)) * vec2(1.55, 1.64);
            paper += .10 * exp(-dot(pool, pool)) + .089 * exp(-lamp * lamp);
            float floorMix = 1. - smoothstep(.28, 1.23, fall);
            float shade = .33 * (1. - lit[0]) + .115 * (1. - lit[1]) + .25 * still * (1. - lit[2]);
            // Alpha-blended glass does not cast opaque shadows. Ground its
            // circular heel at the real base position, fading with elevation.
            if (heel.w > 0.) {
              float h = max(0., heel.y) / heel.w;
              float radius = length(vPaper.xz - heel.xz) / heel.w;
              shade += .47 * exp(-5. * h) * (1. - smoothstep(.86, 1.19, radius))
                + .20 * exp(-1.24 * h - .51 * radius * radius / (1. + h));
            }
            outgoingLight = paper * (1. - floorMix * min(.86, shade) * vec3(1.055, 1., .93));
          } else {
            outgoingLight *= mix(.05, 1., 1. - (1. - exp(-fall * fall * .5)) * (1. - halo.w * exp(-lamp * lamp)));
          }
          #include <opaque_fragment>`);
    }));
    this.floor = new T.Mesh(g, m);
    this.floor.receiveShadow = true;
    this.floor.frustumCulled = false;
    this.floor.renderOrder = 9;                  // last, so nothing hidden behind the subject is shaded
    this.scene.add(this.floor);
  }

  /** The captured objects use the studio sweep. Reset on entering the salon. */
  setProduct(item) {
    this.paper.product.value = item ? 1 : 0;
    this.passes.finish.uniforms.vignette.value = item ? .065 : .3;
    this.key.color.setRGB(...(item ? [1, .976, .946] : KEY.tint));
    this.key.intensity = item ? 2.85 : KEY.power;
    this.rim.intensity = item ? 3.2 : RIM.power;
    this.glass = item && ['plum', 'cooking'].includes(item.spec.key) ? item : null;
    this.paper.heel.value.set(0, 0, 0, 0);
  }

  /** Size the set: `scale` is roughly the subject's radius in metres. */
  dress(scale, centre = new T.Vector3()) {
    this.floor.scale.setScalar(scale * 1.6);
    this.floor.position.set(centre.x, 0, centre.z);
    this.paper.centre.value.copy(centre);
    this.paper.spread.value = scale * 2.6;
  }

  /** Slide the paper so its light pool stays under the object. */
  place(at, dt) {
    const k = 1 - Math.exp(-dt * 3), p = this.floor.position;
    p.x += (at.x - p.x) * k; p.z += (at.z - p.z) * k;
    this.paper.centre.value.set(p.x, this.paper.centre.value.y, p.z);
  }

  /** `ratio` is the full resolution of the still render; live frames use `liveScale` of it. */
  resize(w, h, ratio) {
    const r = this.renderer;
    r.setPixelRatio(ratio);
    r.setSize(w, h, false);
    const W = Math.max(2, Math.round(w * ratio)), H = Math.max(2, Math.round(h * ratio));
    if (this.W === W && this.H === H) return;
    Object.assign(this, { W, H });
    for (const t of this.targets ?? []) t.dispose();
    const make = this.#make;
    this.shot = make(W, H, { depthBuffer: true });
    this.sum = [0, 1].map(() => make(W, H, { type: T.FloatType, minFilter: T.NearestFilter, magFilter: T.NearestFilter }));
    this.mips = [];
    for (let i = 0, a = Math.ceil(W / 2), b = Math.ceil(H / 2); i < 6 && a > 8 && b > 8; i++, a = Math.ceil(a / 2), b = Math.ceil(b / 2)) this.mips.push([make(a, b), make(a, b)]);
    this.targets = [this.shot, ...this.sum, ...this.mips.flat()];
    this.camera.aspect = W / H;
    this.camera.updateProjectionMatrix();
    this.setLiveScale(this.liveScale);
  }
  #make(w, h, o = {}) { return new T.WebGLRenderTarget(w, h, { type: T.HalfFloatType, depthBuffer: false, minFilter: T.LinearFilter, magFilter: T.LinearFilter, ...o }); }

  setLiveScale(k) {
    this.liveScale = k;
    const w = Math.max(2, Math.round(this.W * k)), h = Math.max(2, Math.round(this.H * k)), make = this.#make;
    for (const t of [this.main, this.over, ...(this.ao ?? [])]) t?.dispose();
    this.main = make(w, h, { samples: 4, depthBuffer: true, depthTexture: new T.DepthTexture(w, h, T.UnsignedIntType) });
    this.over = make(w, h, { depthBuffer: true, depthTexture: this.main.depthTexture });
    this.ao = [0, 1].map(() => make(Math.ceil(w / 2), Math.ceil(h / 2)));
    this.frames = 0;
    this.blend = 0;
    this.hasLive = false;
  }

  #run(name, target, set) {
    const m = this.passes[name];
    for (const k in set) { const v = m.uniforms[k].value; if (v?.copy && set[k]?.isVector2) v.copy(set[k]); else m.uniforms[k].value = set[k]; }
    quad.material = m;
    this.renderer.setRenderTarget(target);
    this.renderer.render(quadScene, quadCam);
  }

  /** Aim one light's shadow camera at the lit region. */
  #aim(light, dir, angle) {
    const R = this.reach, back = Math.max(3 * R, this.tall ?? 0) + R, s = light.shadow, c = s.camera;
    light.target.position.copy(this.focus);
    light.position.copy(this.focus).addScaledVector(dir, back);
    light.target.updateMatrixWorld();
    light.updateMatrixWorld();
    c.left = c.bottom = -R; c.right = c.top = R;
    c.near = .01; c.far = back + 2.2 * R;
    c.updateProjectionMatrix();
    s.radius = Math.tan(angle) * (c.far - c.near) / (2 * R);
    const texel = 2 * R / s.mapSize.x;
    s.normalBias = texel * 1.6;
    s.bias = -texel * .9 / (c.far - c.near);
  }

  #draw(target) {
    this.renderer.setRenderTarget(target);
    this.renderer.setClearColor(0x000000, 1);
    this.renderer.clear();
    this.renderer.render(this.scene, this.camera);
  }

  /** Compile and draw everything once, live and still, so the first visible frames do not stutter. */
  async warm() {
    await this.renderer.compileAsync(this.scene, this.camera);
    this.render(.016, false);
    this.render(.016, true);
    this.hasLive = false;
  }

  /** Milliseconds one live frame takes here, measured by waiting for it to finish. */
  cost(n = 4) {
    const gl = this.renderer.getContext(), px = new Uint8Array(4), took = [];
    for (let i = 0; i < n; i++) {
      const t = performance.now();
      this.render(.016, false);
      this.renderer.setRenderTarget(null);
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
      took.push(performance.now() - t);
    }
    this.hasLive = false;
    return Math.min(...took.slice(1));
  }

  /** Render one display frame. `quiet` is true when nothing on set has moved. */
  render(dt, quiet) {
    const r = this.renderer, look = this.camera.matrixWorld.elements;
    this.floor.rotation.y = Math.atan2(look[8], look[10]);
    if (this.glass) {
      const { spec, root, body } = this.glass;
      const point = this.paper.heel.value;
      point.set(spec.key === 'cooking' ? -.01119 : 0, 0, 0, 1).applyMatrix4(root.matrix);
      point.w = .48 * body.size.z;
    }
    // Tight clip planes keep the depth buffer fine enough for occlusion on the paper.
    const d = this.camera.position.distanceTo(this.focus);
    if (Math.abs(this.camera.near / (d * .12) - 1) > .15) {
      this.camera.near = d * .12; this.camera.far = d * 40;
      this.camera.updateProjectionMatrix();
    }
    r.info.reset();
    this.time += dt;
    const glow = quiet ? [...this.glow].filter(o => o.visible) : [], sampling = quiet && this.hasLive && this.frames < STILL_FRAMES, busy = sampling && this.#busy();
    if (busy && !glow.length) return;            // the last picture stays up
    if (!quiet || !this.hasLive) this.#live();
    else if (sampling && !busy) {
      // Flames burn on over the still, so it is taken without them and in their steady light.
      for (const o of glow) o.visible = false;
      if (glow.length) {
        this.practical.intensity = this.practical.userData.steady ?? this.practical.intensity;
        if (!this.frames) this.#live();
      }
      const n = this.still;
      for (let i = 0; i < n && this.frames < STILL_FRAMES; i++) this.#accumulate();
      for (const o of glow) o.visible = true;
    }
    if (glow.length) {
      r.setRenderTarget(this.over);
      r.setClearColor(0x000000, 0);
      r.clear(true, false, false);
      r.autoClear = false;
      for (const o of glow) r.render(o, this.camera);
      r.autoClear = true;
    }
    const over = glow.length ? this.over.texture : this.black;
    const goal = quiet ? T.MathUtils.smoothstep(this.frames, 14, 70) : 0;
    this.blend = Math.max(this.blend, goal);
    if (!quiet || this.frames < STILL_FRAMES || !this.settled) {
      if (this.frames > 40) this.#bloom(this.sum[0].texture, this.W, this.H, over);
      else this.#bloom(this.main.texture, this.main.width, this.main.height, over);
      this.settled = quiet && this.frames >= STILL_FRAMES && !glow.length;
    }
    this.#run('finish', null, {
      live: this.main.texture, mean: this.sum[0].texture, ao: this.ao[0].texture, bloom: this.halation, glow: over,
      blend: this.blend, exposure: this.exposure, time: quiet ? 0 : this.time, aspect: this.W / this.H, size: new T.Vector2(this.main.width, this.main.height),
    });
    if (this.patient && sampling && !busy) { const gl = r.getContext(); this.fence = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0); this.waits = 0; }
  }

  // Is the card still drawing the last still samples? Piling up more would delay the first frame
  // when something moves again. The number taken at a time settles at one to two frames of work.
  #busy() {
    if (!this.fence) return false;
    const gl = this.renderer.getContext();
    if (gl.getSyncParameter(this.fence, gl.SYNC_STATUS) !== gl.SIGNALED && this.waits++ < 60) return true;
    gl.deleteSync(this.fence);
    this.fence = null;
    this.still = this.waits > 1 ? Math.max(1, this.still * .7) : this.waits ? this.still : Math.min(6, this.still + .25);
    return false;
  }

  // One frame with everything on set where it is now.
  #live() {
    this.frames = 0;
    this.blend = 0;
    this.hasLive = true;
    shared.still.value = 0;
    shared.noiseSeed.value = 0;
    this.dome.intensity = 0;
    this.dome.shadow.autoUpdate = false;
    for (const m of this.stillCasters) m.castShadow = false;
    for (const p of this.piles) p.phase(false);
    this.#aim(this.key, KEY.dir, KEY.angle);
    this.#aim(this.rim, RIM.dir, RIM.angle);
    this.#draw(this.main);
    this.#occlusion();
  }

  #occlusion() {
    const c = this.camera, h = Math.tan(rad(c.fov / 2));
    const radius = this.aoRadius ?? .05, px = new T.Vector2(1 / this.main.width, 1 / this.main.height);
    this.#run('ao', this.ao[0], {
      depthMap: this.main.depthTexture, projInv: c.projectionMatrixInverse, px,
      scale: new T.Vector2(.5 / (h * c.aspect), .5 / h), radius, seed: 0, far: c.position.distanceTo(this.focus),
    });
    const s = new T.Vector2(1.3 / this.ao[0].width, 0);
    this.#run('blur', this.ao[1], { map: this.ao[0].texture, dir: s });
    s.set(0, 1.3 / this.ao[0].height);
    this.#run('blur', this.ao[0], { map: this.ao[1].texture, dir: s });
  }

  #accumulate() {
    const i = this.frames, c = this.camera;
    if (i === 0) {
      for (const m of this.stillCasters) m.castShadow = true;
      for (const p of this.piles) p.phase(true);
    }
    const h = (b, k = 0) => halton(i + 1 + k, b);
    const disc = (a, b) => { const q = Math.sqrt(a), t = 6.283185307 * b; return [q * Math.cos(t), q * Math.sin(t)]; };
    const aimFrom = (light, L, a, b) => {
      const [x, y] = disc(a, b), t = Math.tan(L.angle);
      const right = new T.Vector3(0, 1, 0).cross(L.dir).normalize(), up = new T.Vector3().crossVectors(L.dir, right);
      this.#aim(light, new T.Vector3().copy(L.dir).addScaledVector(right, x * t).addScaledVector(up, y * t).normalize(), 0);
    };
    aimFrom(this.key, KEY, h(2), h(3));
    aimFrom(this.rim, RIM, h(3, 7), h(5, 7));
    const d = new T.Vector3(), tint = domeSample(h(7), d);
    // The dome also lights from below (paper bounce); the paper itself casts no shadow.
    this.dome.color.setRGB(...tint);
    this.dome.intensity = DOME.power;
    this.dome.shadow.autoUpdate = true;
    this.#aim(this.dome, d, 0);
    shared.still.value = 1;
    shared.noiseSeed.value = i % 61;

    // Sub-pixel jitter and a thin lens focused on the subject.
    const e = c.projectionMatrix.elements, saved = e.slice(), pos = c.position.clone(), quat = c.quaternion.clone();
    const dist = Math.max(.02, new T.Vector3().subVectors(this.sharp ?? this.focus, c.position).dot(c.getWorldDirection(new T.Vector3())));
    if (this.aperture > 0) {
      const [lx, ly] = disc(h(11), h(13));
      const x = lx * this.aperture, y = ly * this.aperture;
      c.translateX(x); c.translateY(y);
      e[8] -= x / dist * e[0];
      e[9] -= y / dist * e[5];
    }
    e[8] += (h(2, 3) - .5) * 1.4 * 2 / this.W;
    e[9] += (h(3, 3) - .5) * 1.4 * 2 / this.H;
    c.projectionMatrixInverse.copy(c.projectionMatrix).invert();
    c.updateMatrixWorld();
    this.#draw(this.shot);
    c.projectionMatrix.elements.splice(0, 16, ...saved);
    c.projectionMatrixInverse.copy(c.projectionMatrix).invert();
    c.position.copy(pos); c.quaternion.copy(quat); c.updateMatrixWorld();

    this.#run('mean', this.sum[1], { prev: this.sum[0].texture, map: this.shot.texture, weight: 1 / (i + 1) });
    this.sum.reverse();
    this.frames++;
  }

  #bloom(source, w, h, over = this.black) {
    // A live picture has nothing to show at the finest level: leave that out and count the next one twice.
    const small = w < this.W * .55 && this.mips.length > 2, mips = small ? this.mips.slice(1) : this.mips;
    let src = source;
    mips.forEach(([a], i) => {
      this.#run('down', a, { map: src, glow: i ? this.black : over, px: new T.Vector2(1 / w, 1 / h), first: i ? 0 : 1 });
      src = a.texture; w = a.width; h = a.height;
    });
    const n = mips.length;
    let up = mips[n - 1][0];
    for (let i = n - 2; i >= 0; i--) {
      this.#run('up', mips[i][1], { map: up.texture, base: mips[i][0].texture, px: new T.Vector2(1 / up.width, 1 / up.height), gain: small && !i ? 2 : 1 });
      up = mips[i][1];
    }
    this.halation = up.texture;
  }
}
