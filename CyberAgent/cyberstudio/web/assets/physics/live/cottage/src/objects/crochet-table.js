// 钩花圆桌: a pedestal table under a crocheted cloth, 87 x 97 x 73 cm. +Z is the side with the open folds.
//
// The cloth starts from 77 x 77 points on the scene's drape. The picture is drawn on a finer grid that
// lays a smooth surface through them; threads, holes and thickness come from maps of real twisted yarn
// (tools/export/crochet-table.py), so that one looks through the lace at whatever is behind it.
import * as T from '../../vendor/three/three.module.js';
import { bvhOf } from '../bvh.js';
import { pinchAt, wrapAt } from '../grips.js';
import { NOISE } from '../kit/noise.js';
import { hook, shared } from '../studio.js';

const N = 77, FLAT = 2112;                       // points along an edge of the cloth; that edge laid flat, millimetres
const STEP = FLAT / (N - 1) / 1000;              // from one point to the next, metres
const FINE = 3;                                  // quads of the picture between two points
const CAPS = 18;                                 // rounded rods that stand for the hand
const BEAD = .4038, CORE = .71425, OFF = .0169;  // the edge of the table top: middle of its rounding, and how far from there the cloth lies
const { clamp, lerp, smoothstep } = T.MathUtils, v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);
const ease = (a, b, x) => smoothstep(x, a, b);

// ---------------------------------------------------------------- shaders

// The smooth surface through the points, for the vertex shader. `lay` counts points along u and v. On top of
// that come what is too fine for the points: pleats that run away from a fistful of cloth, and dents under the hand.
const SURFACE = `
  uniform highp sampler2D drape;                 // place, and how freely the cloth hangs there
  uniform vec4 bunch;                            // middle of the fistful on the cloth (points), its radius (points), depth of the pleats
  uniform float stray;                           // the cloth has left its drape, 0 to 1
  uniform vec4 capA[${CAPS}], capB[${CAPS}], handBall;                             // rods: end and radius, other end
  attribute vec2 lay;
  vec4 ramp(float f) { return vec4(f * (-.5 + f * (1. - .5 * f)), 1. + f * f * (-2.5 + 1.5 * f), f * (.5 + f * (2. - 1.5 * f)), f * f * (-.5 + .5 * f)); }
  vec4 rate(float f) { return vec4(-.5 + f * (2. - 1.5 * f), f * (-5. + 4.5 * f), .5 + f * (4. - 4.5 * f), f * (-1. + 1.5 * f)); }
  float pleat(vec2 at) {
    vec2 d = at - bunch.xy; float q = length(d) / bunch.z, a = atan(d.y, d.x);
    float wave = .5 + .5 * cos(a * 13. + 1.7 * sin(a * 2. + 1.) + .8 * sin(a * 5.) + q);
    // What sticks out over a whole fist is a crumpled puff.
    float puff = max(0., bunch.w - .006) * smoothstep(.03, .2, q) * (1. - smoothstep(.36, .52, q)) * (.5 + .5 * cos(a * 5. + 1.9 * sin(a + .7) + 5. * q));
    return bunch.w * smoothstep(.15, .5, q) * mix(.3, 1., smoothstep(.8, 1.4, q)) * (1. - smoothstep(1.3, 3.4, q)) * wave * (.7 + .3 * sin(a * 3. + 2.)) + puff;
  }
  void surface(out vec3 p, out vec3 u, out vec3 v) {
    vec2 i = min(floor(lay), ${N - 2}.), f = lay - i;
    vec4 a = ramp(f.x), b = ramp(f.y), da = rate(f.x), db = rate(f.y), at = vec4(0.);
    u = v = vec3(0.);
    for (int y = 0; y < 4; y++) for (int x = 0; x < 4; x++) {
      vec4 c = texelFetch(drape, ivec2(i) + ivec2(x, y), 0);
      at += c * a[x] * b[y]; u += c.xyz * da[x] * b[y]; v += c.xyz * a[x] * db[y];
    }
    p = at.xyz;
    if (bunch.w > 0.) {
      vec3 n = normalize(cross(u, v)); float h = pleat(lay);
      p += n * h; u += n * (pleat(lay + vec2(.1, 0.)) - h) * 10.; v += n * (pleat(lay + vec2(0., .1)) - h) * 10.;
    }
    if (distance(p, handBall.xyz) < handBall.w && at.w > .01) {
      vec3 n = normalize(cross(u, v)); float sink = 0.;
      for (int k = 0; k < ${CAPS}; k++) {
        vec3 o = capA[k].xyz, d = capB[k].xyz - o;
        float gap = max(0., distance(p, o + d * clamp(dot(p - o, d) / max(dot(d, d), 1e-8), 0., 1.)) - capA[k].w) / .026;
        sink = max(sink, exp(-gap * gap));
      }
      p -= n * sink * at.w * capB[0].w;
    }
    // Between two points the cloth may cut the corner at the edge of the table. Seen from a spot well inside the
    // wood it is moved out to where it would lie: on the flat top, or round the edge. Drawn taut it stands off a
    // little more, by what a longer triangle takes off the rounding.
    float r = length(p.xz), high = p.y - ${CORE}, off = ${OFF} + clamp(max(dot(u, u), dot(v, v)) * ${(1.6 / FINE ** 2 / 8 / OFF).toFixed(3)} - .0012, 0., .006);
    if (r > .3 && (r < ${BEAD} ? abs(high) : length(vec2(r - ${BEAD}, high))) < off) {
      vec2 deep = vec2(-.035), to = vec2(r - ${BEAD}, high), d = normalize(to - deep);
      float top_ = (off - deep.y) / max(d.y, .01), b_ = -dot(deep, d);
      to = to.x < -.032 ? vec2(to.x, off) : deep.x + top_ * d.x < 0. ? vec2(deep.x + top_ * d.x, off) : deep + d * (b_ + sqrt(max(0., b_ * b_ - dot(deep, deep) + off * off)));
      p = vec3(p.xz / r * (${BEAD} + to.x), ${CORE} + to.y).xzy;
    } else if (high < 0. && high > -.06 && r > .3) p.xz *= mix(1., max(1., (${(BEAD + OFF).toFixed(4)} + .25 * high - 1.2 * max(0., -.04 - high)) / r), stray);
  }`;

// Where a point of the flat cloth lies on the maps. The net stands on its point and repeats; the border is
// one strip and one corner, put round the cloth. `way` turns directions along with the place.
const MAPS = `
  uniform sampler2D netFace, netBody, hemFace, hemBody;
  const float SIDE = ${FLAT}., HEM = 148., STRIP = (SIDE - 2. * HEM) / 9., PX = 368. / 1792.;
  vec2 onNet(vec2 p, out mat2 way) { way = mat2(.70710678, -.70710678, .70710678, .70710678); return way * (p - SIDE * .5) + 184.; }
  bool onHem(vec2 p, out vec2 at, out mat2 way) {
    way = mat2(1.);
    for (int k = 0; k < 4; k++) {
      if (p.y < HEM && p.x < SIDE - HEM) {
        at = vec2(p.x < HEM ? p.x + 1063. * PX : mod(p.x - HEM, STRIP) + 40. * PX, p.y);
        return true;
      }
      p = vec2(p.y, SIDE - p.x); way = mat2(0., -1., 1., 0.) * way;
    }
    return false;
  }
  const vec2 NET = vec2(1., -1.) / 368., EDGE = vec2(1. / 368., -1. / 184.);      // millimetres to texture coordinates
  float unpackGap(float x) { return (x - .5) * .9; }                              // to the outline of the nearest thread
  // Share of a pixel that is thread, for shadows and from afar.
  float cover(vec2 p, vec2 dx, vec2 dy) {
    mat2 way; vec2 at;
    float c = 0.;
    bool hem = onHem(p, at, way);
    if (hem) c = textureGrad(hemFace, vec2(0., 1.) + at * EDGE, way * dx * EDGE, way * dy * EDGE).b;
    if (!hem || at.y > 118.) { at = onNet(p, way); c = max(c, textureGrad(netFace, vec2(0., 1.) + at * NET, way * dx * NET, way * dy * NET).b); }
    return c;
  }`;

const LACE = `
  varying vec2 vLay;                             // place on the flat cloth, millimetres
  varying vec3 vAlong, vAcross;                  // which way u and v run there, view space
  varying float vBare;                           // how far it has been pulled out of its folds
  ${MAPS}
  // How deep inside a thread, height over the middle of the cloth, how far up its flank, slope, light that gets there.
  struct Thread { float gap, high, rel; vec2 lean; float open; };
  // The first thread on the line of sight through the cloth, a slab of 6 mm. \`go\` is the way it moves sideways per millimetre of height.
  Thread meet(sampler2D body, sampler2D face, vec2 uv, vec2 go, vec2 gx, vec2 gy, float side, int steps) {
    float z = side * 2.9, dz = -side * 5.8 / float(steps), was = -1.;
    Thread t = Thread(-9., 0., 1., vec2(0.), 1.);
    vec3 b;
    for (int i = 0; i <= steps; i++) {
      b = textureGrad(body, uv + go * z, gx, gy).rgb;
      float half_ = b.g * 3.5 - .5, off = z - (b.r * 8. - 4.), deep = half_ - abs(off);
      if (deep > t.gap) { t.gap = deep; t.high = z; t.rel = clamp(side * off / max(half_, .05), 0., 1.); }
      if (deep > 0.) { t.high -= dz * clamp(deep / (deep - was), 0., 1.); break; }
      was = min(deep, -.001); z += dz;
    }
    vec3 f = textureGrad(face, uv + go * t.high, gx, gy).rgb;
    t.gap = max(t.gap, -.45); t.lean = f.rg * 2. - 1.; t.open = b.b;
    return t;
  }
  float laceOpen, laceIn;                        // light that gets in between the threads, and to this side of the cloth
  const vec3 THROUGH = vec3(.34, .31, .25);      // what a thread lets through to its far side
  vec3 laceUp;                                   // the way the thread faces, view space`;

// Both faces of the cloth ask for the shadow from the lamp's side of it, or its inside would lie in a shadow of its own,
// and light that falls on one face glows through the other.
const chunk = (name, ...changes) => changes.reduce((text, [part, by]) => {
  if (!text.includes(part)) throw new Error('The studio changed: ' + part);
  return text.replaceAll(part, by);
}, T.ShaderChunk[name]);
const TOWARDS = 'vec3(directionalShadowMatrix[ i ][ 0 ][ 2 ], directionalShadowMatrix[ i ][ 1 ][ 2 ], directionalShadowMatrix[ i ][ 2 ][ 2 ])';
const FALL = 'RE_Direct( directLight, geometryPosition, geometryNormal, geometryViewDir, geometryClearcoatNormal, material, reflectedLight );';
const thin = shader => {
  shader.vertexShader = shader.vertexShader.replace('#include <shadowmap_vertex>', chunk('shadowmap_vertex', ['shadowWorldNormal * directionalLightShadows[ i ].shadowNormalBias', `shadowWorldNormal * directionalLightShadows[ i ].shadowNormalBias * (dot(shadowWorldNormal, ${TOWARDS}) > 0. ? -1. : 1.)`]));
  shader.fragmentShader = shader.fragmentShader.replace('#include <lights_fragment_begin>', chunk('lights_fragment_begin', ['still < .5 && dot( geometryNormal, directLight.direction ) < -.12 ? 0. : ', ''],
    [FALL, `${FALL}\n\t\treflectedLight.directDiffuse += directLight.color * THROUGH * material.diffuseColor * max( 0., - dot( geometryNormal, directLight.direction ) ) * RECIPROCAL_PI;`]));
};

const lace = own => hook('lace', s => {
  Object.assign(s.uniforms, own);
  thin(s);
  s.vertexShader = `varying vec2 vLay; varying vec3 vAlong, vAcross; varying float vBare;${SURFACE}\n` + s.vertexShader
    .replace('#include <beginnormal_vertex>', 'vec3 spot, along, across; surface(spot, along, across); vec3 objectNormal = normalize(cross(along, across));')
    .replace('#include <begin_vertex>', `vec3 transformed = spot;
      vLay = lay * ${(STEP * 1000).toFixed(6)}; vBare = smoothstep(.06, .3, distance(spot, position));
      vAlong = mat3(modelViewMatrix) * along / ${STEP.toFixed(8)}; vAcross = mat3(modelViewMatrix) * across / ${STEP.toFixed(8)};`);
  s.fragmentShader = s.fragmentShader
    .replace('#include <clipping_planes_pars_fragment>', '#include <clipping_planes_pars_fragment>\n' + LACE)
    .replace('#include <map_fragment>', `
      {
        vec3 up = normalize(cross(vAlong, vAcross)), eye = normalize(vViewPosition), a = cross(vAcross, up), b = cross(up, vAlong);
        a /= dot(vAlong, a); b /= dot(vAcross, b);
        float side = dot(eye, up) < 0. ? -1. : 1., steep = side * max(abs(dot(eye, up)), .22);
        vec2 go = vec2(dot(eye, a), dot(eye, b)) / steep, gx = dFdx(vLay), gy = dFdy(vLay);
        // Stills gather many samples to a pixel, so each of them may look closer.
        float keen = still > .5 ? .4 : 1., px = max(length(gx), length(gy)) * keen, wide = sqrt(length(gx) * length(gy)) * keen;
        float far = smoothstep(.75, 1.5, wide);
        gx *= keen; gy *= keen;
        int steps = wide < .5 ? 9 : 6;
        mat2 way; vec2 at;
        Thread t = Thread(-9., 0., 1., vec2(0.), 1.);
        bool hem = onHem(vLay, at, way);
        if (hem) { t = meet(hemBody, hemFace, vec2(0., 1.) + at * EDGE, way * go * EDGE, way * gx * EDGE, way * gy * EDGE, side, steps); t.lean = t.lean * way; }
        if ((!hem || at.y > 116.) && t.gap < 0.) {
          at = onNet(vLay, way);
          Thread n = meet(netBody, netFace, vec2(0., 1.) + at * NET, way * go * NET, way * gx * NET, way * gy * NET, side, steps);
          if (n.gap > t.gap) { t = n; t.lean = n.lean * way; }
        }
        float share = clamp(cover(vLay, gx, gy), 0., 1.), near = clamp(.5 + t.gap / max(px * .7, .12), 0., 1.);
        share = 1. - pow(1. - share, .5 + .5 / max(abs(steep), .3));
        diffuseColor.a = mix(near, share, far);
        if (diffuseColor.a < (still > .5 ? ign(gl_FragCoord.xy + 5.588238 * noiseSeed + 17.) : .06)) discard;
        vec3 lean = vec3(t.lean, sqrt(max(.04, 1. - dot(t.lean, t.lean))) * mix(t.rel, 1., far));
        laceUp = normalize(normalize(vAlong) * lean.x + normalize(vAcross) * lean.y + up * side * max(lean.z, .08));
        laceOpen = t.open * mix(.55 + .45 * t.rel, 1., far);
        laceIn = side < 0. ? mix(.4, 1., vBare) : 1.;
      }`)
    .replace('#include <normal_fragment_maps>', 'normal = laceUp;')
    .replace('#include <aomap_fragment>', `
      reflectedLight.indirectDiffuse *= laceOpen * laceIn; reflectedLight.directDiffuse *= .35 + .65 * laceOpen;
      sheenSpecularDirect *= laceOpen; sheenSpecularIndirect *= laceOpen * laceIn;`);
});

/** Shadow-pass material of a mesh whose holes let the light through. */
function sieve(own) {
  const m = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
  m.customProgramCacheKey = () => 'lace-depth';
  m.onBeforeCompile = s => {
    Object.assign(s.uniforms, own, shared);
    s.vertexShader = `varying vec2 vLay;${SURFACE}\n` + s.vertexShader.replace('#include <begin_vertex>', `vec3 transformed, along, across; surface(transformed, along, across); vLay = lay * ${(STEP * 1000).toFixed(6)};`);
    s.fragmentShader = `varying vec2 vLay; uniform float still, noiseSeed;${MAPS}
      float ign(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(.06711056, .00583715)))); }\n` + s.fragmentShader.replace('#include <map_fragment>', `
        vec2 gx = dFdx(vLay), gy = dFdy(vLay);
        if (cover(vLay, gx, gy) < (still > .5 ? .08 + .84 * ign(gl_FragCoord.xy + 5.588238 * noiseSeed) : .42)) discard;`);
  };
  return m;
}

// Tassels: 88 of the same kind in one mesh. Every one hangs from a point of the hem in a direction of its own.
// From the hem to the weight of a tassel, and to the middle of its ball; how high it is when it lies on the floor; where its skirt begins and ends.
const WEIGHT = .0215, DROP = .0088, LIE = .0085, NECK = -.0148, CUT = -.0282;
const HANG = `
  uniform highp sampler2D strings;
  uniform vec4 ground;                           // the way up from the floor, and how high the foot of the table is over it
  attribute vec4 tuft;                           // place in the tassel, and which one it is
  vec3 swung(vec3 q, vec4 way) {                 // turned about its own length, then from straight down to the way it hangs
    float s = sin(way.w), c = cos(way.w);
    q = vec3(c * q.x + s * q.z, q.y, c * q.z - s * q.x);
    vec3 v = vec3(-way.z, 0., way.x), w = cross(v, q);
    return q + w + cross(v, w) * (way.y > 0. ? (1. + way.y) / max(dot(way.xz, way.xz), 1e-7) : 1. / (1. - way.y));
  }
  // Where the point ends up. On the floor the yarns of the skirt sink down and fan out.
  vec3 hang(inout vec3 n, vec4 hung, vec4 way) {
    vec3 up = ground.xyz, q = swung(tuft.xyz * hung.w, way), p = hung.xyz + q;
    n = swung(n, way);
    float flat_ = smoothstep(.3, .9, 1. - abs(dot(way.xyz, up))) * (1. - smoothstep(.012, .02, dot(up, hung.xyz + way.xyz * ${WEIGHT}) + ground.w));
    float lies = flat_ * clamp((${NECK} - tuft.y) / ${(NECK - CUT).toFixed(4)}, 0., 1.);
    if (lies > 0.) {
      vec3 side = normalize(cross(up, way.xyz));
      float high = dot(up, p) + ground.w, low = 1. - .7 * lies, wide = 1. + .55 * lies;
      p += up * (max(high, .0004) * low - high) + side * dot(side, q) * (wide - 1.);
      n += up * dot(up, n) * (1. / low - 1.) + side * dot(side, n) * (1. / wide - 1.);
    }
    return p;
  }`;
const tassel = own => hook('tassel', s => {
  Object.assign(s.uniforms, own);
  s.vertexShader = `varying vec2 vMap; varying vec3 vRound;${HANG}\n` + s.vertexShader
    .replace('#include <beginnormal_vertex>', `
      vec4 hung = texelFetch(strings, ivec2(0, int(tuft.w)), 0), way = texelFetch(strings, ivec2(1, int(tuft.w)), 0);
      vec3 objectNormal = normal, laid = hang(objectNormal, hung, way);
      vMap = uv; vRound = mat3(modelViewMatrix) * swung(vec3(tuft.z, 0., -tuft.x), way);`)
    .replace('#include <begin_vertex>', 'vec3 transformed = laid;');
  s.fragmentShader = `varying vec2 vMap; varying vec3 vRound; uniform sampler2D hemFace, hemBody;
    float chance(vec2 q) { return fract(sin(dot(q, vec2(12.9898, 78.233))) * 43758.5453); }
    // The cut ends, seen from below: which way they face, and the light between them. \`p\` is in millimetres.
    vec3 ends(vec2 p) {
      vec2 to; float near = 99., far = 99., tone = 1.;
      for (int y = -1; y < 2; y++) for (int x = -1; x < 2; x++) {
        vec2 q = floor(p / 1.9) + vec2(x, y), o = (q + .5 + .55 * (vec2(chance(q), chance(q + 7.)) - .5)) * 1.9 - p;
        float d = length(o);
        if (d < near) { far = near; near = d; to = o; tone = chance(q + 3.); } else far = min(far, d);
      }
      // Three strands to a yarn.
      float turn = 6.2832 * tone, a = atan(-to.y, -to.x) - turn, part = floor(a / 2.0944 + .5), seam = abs(a / 2.0944 - part) * 2.;
      a = part * 2.0944 + turn;
      return vec3((-to - .48 * vec2(cos(a), sin(a))) * .95, smoothstep(-.1, .6, far - near) * (.7 + .3 * tone) * (1. - .55 * smoothstep(.55, 1., seam) * smoothstep(.1, .5, near)));
    }\n` + s.fragmentShader
    .replace('#include <map_fragment>', `
      bool cut = vMap.x > 50.;
      // From afar the ends run together.
      vec3 yarn = cut ? mix(ends(vMap - 100.), vec3(0., 0., .6), smoothstep(.4, 1.1, length(fwidth(vMap)) * (still > .5 ? .4 : 1.))) : texture2D(hemFace, vMap).rgb;
      if (!cut && yarn.b < (still > .5 ? ign(gl_FragCoord.xy + 5.588238 * noiseSeed + 17.) : .35)) discard;`)
    .replace('#include <normal_fragment_maps>', `
      vec3 round_ = normalize(vRound - normal * dot(vRound, normal));
      vec2 lean = yarn.rg * 2. - 1.;
      if (cut) { vec2 out_ = normalize(vMap - 100. + 1e-4); lean = vec2(yarn.r * out_.y - yarn.g * out_.x, dot(yarn.rg, out_)); }
      normal = normalize(round_ * lean.x + cross(normal, round_) * lean.y + normal * sqrt(max(.05, 1. - dot(lean, lean))));`)
    .replace('#include <aomap_fragment>', `
      float open_ = cut ? .25 + .75 * yarn.b : texture2D(hemBody, vMap).b;
      reflectedLight.indirectDiffuse *= open_; reflectedLight.directDiffuse *= .35 + .65 * open_;`);
});
function tasselDepth(own) {
  const m = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
  m.customProgramCacheKey = () => 'tassel-depth';
  m.onBeforeCompile = s => {
    Object.assign(s.uniforms, own);
    s.vertexShader = HANG + '\n' + s.vertexShader.replace('#include <begin_vertex>', 'vec4 hung = texelFetch(strings, ivec2(0, int(tuft.w)), 0), way = texelFetch(strings, ivec2(1, int(tuft.w)), 0);\nvec3 out_ = vec3(0.), transformed = hang(out_, hung, way);');
  };
  return m;
}

// Mahogany under many coats of polish: boards in the top and the foot, one block for the column.
const mahogany = way => hook('mahogany', s => {
  s.uniforms.fibres = { value: way };
  s.vertexShader = 'varying vec3 vWood;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvWood = position * 1000.;');
  s.fragmentShader = `varying vec3 vWood; uniform vec3 fibres;${NOISE}
    float dull;
    float chance(float x) { return grain(vec3(x, 3., 7.)); }
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      {
        // x along the fibres, y and z across them; the foot is glued up from boards that lie flat.
        vec3 g = fibres.y > .5 && vWood.y < 99.7 ? vec3(1., 0., 0.) : fibres;
        vec3 q = g.x > .5 ? vWood : g.y > .5 ? vWood.yzx : vWood.zyx;
        float board = g.y > .5 ? 0. : floor(q.z / 92. + .37), px = max(length(fwidth(q)), .001);
        vec2 pith = g.y > .5 ? vec2(23., 41.) : vec2(-34. - 30. * chance(board), (board + .13 + .6 * chance(board + 5.)) * 92. - 34.);
        float r = length(q.yz - pith) + 5. * cloud(vec3(q.x * .006, q.yz * .02) + board * 7.) + 1.2 * cloud(vec3(q.x * .02, q.yz * .11));
        float year = r / 3.4, f = fract(year), line = smoothstep(.35, 1., f) * (1. - smoothstep(.97, 1., f)) * (1. - smoothstep(.25, .8, fwidth(year)));
        float streak = cloud(vec3(q.x * .004, q.yz * .09) + board * 3.) * .6 + cloud(vec3(q.x * .012, q.yz * .5)) * .4;
        float pore = smoothstep(.72, .86, cloud(vec3(q.x * .11, q.yz * 2.1))) * (1. - smoothstep(.2, .7, px));
        float worn = cloud(vWood * .021) * .6 + cloud(vWood * .09) * .4;
        diffuseColor.rgb *= (.62 + .95 * streak) * (1. - .38 * line) * (1. - .5 * pore) * (.9 + .2 * chance(board + 11.));
        dull = .5 * (worn - .5) + .5 * pore;
      }`)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = clamp(roughness + .22 * dull, .05, 1.);')
    // The cloth lies on the top. What the polish mirrors there comes in through the lace, the flatter the less.
    .replace('#include <aomap_fragment>', `
      if (vWood.y > 700.5) {
        float veil = pow(.5, 1. / max(dot(normal, normalize(vViewPosition)), .05));
        reflectedLight.indirectSpecular *= veil; clearcoatSpecularIndirect *= veil;
      }`);
});

// ---------------------------------------------------------------- the cloth in motion

const G = 9.81, BEAT = 1 / 120, HOME = 9.5;      // gravity; the usual step, seconds; how fast the cloth settles once the table stands, 1/s
const STRAIGHT = .3;                             // how much of a bend the stiffness of the yarn takes out in one step
const RIM = .418;                                // how far the table top reaches
const MID = (N - 1) / 2;                         // the middle of the cloth lies on the middle of the table
// The pedestal, height and radius, 5 mm outside the wood: what the cloth may swing against.
const FOOT = [[0, .251], [.02, .251], [.03, .245], [.043, .23], [.054, .205], [.071, .157], [.087, .128], [.098, .121], [.112, .121], [.118, .117], [.128, .097], [.147, .079], [.19, .073], [.6, .07], [.65, .068], [.662, .08], [.67, .107], [.68, .32], [.7, .32]];
const between = (line, x) => {                   // interpolates the columns of a table by its first one
  let i = 1;
  while (i < line.length - 1 && line[i][0] < x) i++;
  const a = line[i - 1], b = line[i], t = clamp((x - a[0]) / (b[0] - a[0]), 0, 1);
  return a.slice(1).map((y, k) => y + (b[k + 1] - y) * t);
};

const len = (x, y, z) => Math.sqrt(x * x + y * y + z * z);        // Math.hypot takes many times as long
const bend = f => [f * (-.5 + f * (1 - .5 * f)), 1 + f * f * (-2.5 + 1.5 * f), f * (.5 + f * (2 - 1.5 * f)), f * f * (-.5 + .5 * f)];
const slope = f => [-.5 + f * (2 - 1.5 * f), f * (-5 + 4.5 * f), .5 + f * (4 - 4.5 * f), f * (-1 + 1.5 * f)];

// How far out cloth has to hang below the edge of the table: straight down at first, then it may swing in under the
// top as far as the pedestal.
const SKIRT = Float32Array.from({ length: 2860 }, (_, i) => Math.max(BEAD + OFF + .005 - i / 16000 - 1.2 * Math.max(0, i / 4000 - .05), between(FOOT, CORE - i / 4000)[0]));
const skirt = y => y > CORE ? SKIRT[0] : y < 0 ? 0 : SKIRT[(CORE - y) * 4000 | 0];

/**
 * The points of the cloth, in the object's frame. On the table they lie still. Below its edge each hangs on a spring
 * of its own from where the scene has it, as soft as a pendulum of that length, so it always comes to rest in the
 * same drape. The threads between them give way to everything but pulling.
 */
class Cloth {
  constructor(mesh) {
    const { position: p, uv } = mesh.geometry.attributes, n = N * N, rest = this.rest = new Float32Array(3 * n);
    for (let i = 0; i < n; i++) rest.set([p.getX(i), p.getY(i), p.getZ(i)], 3 * (Math.round((1 - uv.getY(i)) * (N - 1)) * N + Math.round(uv.getX(i) * (N - 1))));
    this.x = Float64Array.from(rest); this.was = this.x.slice();
    this.free = new Float32Array(n);             // 0 on the table, 1 where it hangs
    this.stiff = new Float32Array(n);            // its spring, 1/s2
    this.low = new Float32Array(n);              // 1 where the cloth lies on the floor
    this.astray = new Float32Array(n);           // how far it has left its drape, 0 to 1
    this.give = new Float32Array(n);             // how readily it moves; 0 while it is held
    for (let i = 0; i < n; i++) {
      const out = Math.hypot(i % N - MID, Math.floor(i / N) - MID) * STEP - RIM, f = this.free[i] = ease(-.015, .06, out);
      this.stiff[i] = 420 + (1.3 * G / Math.max(.07, out) - 420) * f;
      this.low[i] = 1 - ease(.02, .08, rest[3 * i + 1]);
    }
    const ties = [], long = [], folds = [], short = [], broad = [], far = (a, b) => Math.hypot(rest[3 * a] - rest[3 * b], rest[3 * a + 1] - rest[3 * b + 1], rest[3 * a + 2] - rest[3 * b + 2]);
    for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) for (const [di, dj] of [[1, 0], [0, 1]]) {
      const a = j * N + i, b = a + di + dj * N, c = b + di + dj * N;
      if (i + di >= N || j + dj >= N) continue;
      ties.push(a, b); long.push(Math.max(far(a, b), STEP) * (this.free[a] + this.free[b] ? 1.015 : 1.06));
      if (i + 2 * di >= N || j + 2 * dj >= N) continue;
      folds.push(a, c); short.push(Math.min(far(a, c) * .98, STEP * 1.2));
      if (i + 4 * di < N && j + 4 * dj < N) broad.push(a, a + 4 * (b - a));
    }
    this.ties = Int32Array.from(ties); this.long = Float32Array.from(long);
    const leash = [], slack = [];
    for (let i = 0; i < n; i++) {
      const u = i % N - MID, v = Math.floor(i / N) - MID, d = Math.hypot(u, v), k = (RIM - .025) / STEP / d;
      if (d * STEP < RIM + .02) continue;
      const a = Math.round(MID + v * k) * N + Math.round(MID + u * k);
      leash.push(a, i); slack.push(Math.max(far(a, i), 1.015 * STEP * Math.hypot(i % N - a % N, Math.floor(i / N) - Math.floor(a / N))));
    }
    this.leash = Int32Array.from(leash); this.slack = Float32Array.from(slack);
    this.folds = Int32Array.from(folds); this.short = Float32Array.from(short);
    this.broad = [0, 1].map(k => Int32Array.from(broad.filter((_, q) => (broad[q & ~1] % N + Math.floor(broad[q & ~1] / N)) % 2 === k)));
    this.bulk = new Float32Array(n).fill(1);     // how stiff it is: next to the hand it gathers more tightly
    this.line = new Float32Array(n);             // how much cloth there is between the hand and this point
    // A few folds of the drape reach further in than that; they may, below the wood.
    this.room = Float32Array.from({ length: n }, (_, i) => Math.max(0, skirt(rest[3 * i + 1]) - Math.hypot(rest[3 * i], rest[3 * i + 2])));
    this.all = this.order(MID, MID);
    this.tight = new Int32Array(this.all.length); this.rim = new Int32Array(this.all.length); this.near = new Int32Array(n); this.brim = new Int32Array(this.all.length);
    this.hanging = this.all.filter((_, q) => { const k = q - q % 3; return this.free[this.all[k]] || this.free[this.all[k + 1]]; });
    this.map = new T.DataTexture(new Float32Array((N + 2) ** 2 * 4), N + 2, N + 2, T.RGBAFormat, T.FloatType);
    for (let k = 0; k < n; k++) this.map.image.data[4 * ((Math.floor(k / N) + 1) * (N + 2) + k % N + 1) + 3] = ease(0, .07, Math.hypot(k % N - MID, Math.floor(k / N) - MID) * STEP - RIM);
    this.hold(null);
    this.send();
  }
  /** The hand takes these points, or lets go. */
  hold(held) {
    for (let i = 0; i < N * N; i++) {
      const d = held ? Math.hypot(i % N - held.centre[0], Math.floor(i / N) - held.centre[1]) - held.reach : 9;
      this.give[i] = d < .01 ? 0 : this.free[i] > 0 ? 1 : .3;
      this.bulk[i] = ease(0, 7, d);
      this.line[i] = d * STEP * 1.02 + .012;
    }
  }
  /** The threads as near end, far end, number, sorted by how far they are from a point of the cloth: worked off in this order a pull gets all the way in one go. */
  order(u, v) {
    const { ties } = this, d = Float32Array.from({ length: N * N }, (_, k) => Math.hypot(k % N - u, Math.floor(k / N) - v)), out = [];
    for (let m = 0; m < ties.length / 2; m++) { const a = ties[2 * m], b = ties[2 * m + 1]; out.push(d[a] <= d[b] ? [a, b, m] : [b, a, m]); }
    return Int32Array.from(out.sort((p, q) => d[p[0]] - d[q[0]]).flat());
  }
  reset() { this.x.set(this.rest); this.was.set(this.rest); this.send(); }

  /**
   * Go on by `dt`; returns the greatest speed. `shift` takes the object's last frame to the present one, `world` that
   * to the room. `loose` (0 to 1): displaced cloth is just cloth and falls, it is not drawn back into its drape.
   * `air`: how far the table is off the floor (0 to 1). `rub`: friction, 1/s. `home`: draws everything back into
   * its folds without swinging (0 to 1). `held`: what the hand holds.
   */
  move(dt, { shift, world, loose, air, rub, home, held, rods }) {
    const { x, was, rest, free, stiff, low, astray, give } = this, n = N * N, e = shift.elements, w = world.elements;
    const many = clamp(Math.round(dt / BEAT), 1, 2), h = dt / many, hh = h * h, keep = h / (this.beat ?? h), most = 60 - 55 * loose, stray = 3.6 * h;
    const gx = -G * w[1] * hh, gy = -G * w[5] * hh, gz = -G * w[9] * hh, up = G * hh, slow = 1 - Math.exp(-(rub + (2 * HOME - rub) * home) * h), stick = 1 - Math.exp(-40 * h);
    this.beat = h;
    // What hangs keeps its place in the room while the table moves on.
    for (let i = 0, a = 0; i < n; i++, a += 3) {
      const f = free[i];
      if (!f) continue;
      for (const p of [x, was]) {
        const X = p[a], Y = p[a + 1], Z = p[a + 2];
        p[a] += (e[0] * X + e[4] * Y + e[8] * Z + e[12] - X) * f; p[a + 1] += (e[1] * X + e[5] * Y + e[9] * Z + e[13] - Y) * f; p[a + 2] += (e[2] * X + e[6] * Y + e[10] * Z + e[14] - Z) * f;
      }
    }
    const order = held?.order ?? (loose > 0 || this.slid ? this.all : this.hanging), still = !held && !loose && !this.slid;
    let fastest = 0, slid = 0;
    for (let s = 0; s < many; s++) {
      for (let i = 0, a = 0; i < n; i++, a += 3) {
        const f = free[i];
        if (!give[i] || (still && !f)) continue;
        const X = x[a], Y = x[a + 1], Z = x[a + 2], dx = rest[a] - X, dy = rest[a + 1] - Y, dz = rest[a + 2] - Z, far = Math.sqrt(dx * dx + dy * dy + dz * dz);
        let gone = Math.min(1, Math.max(0, (far - .05) / .22)) * loose;
        if (low[i] * air > gone) gone = low[i] * air;
        astray[i] = gone;
        const tight = Math.max(stiff[i], HOME * HOME * home), pull = (1 - gone) * tight / (1 + tight * far / most) * hh, c = stick + (slow - stick) * f;
        // The way it went in the last step; friction draws it towards the way the table went.
        let vx = (X - was[a]) * keep, vy = (Y - was[a + 1]) * keep, vz = (Z - was[a + 2]) * keep;
        vx += (f * (X - e[0] * X - e[4] * Y - e[8] * Z - e[12]) / many - vx) * c;
        vy += (f * (Y - e[1] * X - e[5] * Y - e[9] * Z - e[13]) / many - vy) * c;
        vz += (f * (Z - e[2] * X - e[6] * Y - e[10] * Z - e[14]) / many - vz) * c;
        const v = Math.sqrt(vx * vx + vy * vy + vz * vz);
        if (v > stray) { const k = stray / v; vx *= k; vy *= k; vz *= k; }
        was[a] = X; was[a + 1] = Y; was[a + 2] = Z;
        x[a] = X + vx + pull * dx + f * gx;
        x[a + 1] = Y + vy + pull * dy + f * (gy + (1 - gone) * up) - (Y > rest[a + 1] + .001 ? (1 - f) * up : 0);
        x[a + 2] = Z + vz + pull * dz + f * gz;
      }
      if (held) held.pins.forEach((i, q) => {
        const a = 3 * i, k = 1 / (many - s);
        for (let c = 0; c < 3; c++) { was[a + c] = x[a + c]; x[a + c] += (held.goal[3 * q + c] - x[a + c]) * k; }
      });
      // Out along the threads from the hand, then back and out again over those that are all but tight.
      const tight = this.#drag(order, order.length, still, this.tight), solid = held ? rods : null;
      if (!still) { this.#unfold(); this.#spread(s & 1); this.#tether(held); }
      const near = this.#clear(w, solid, still, n, this.near);
      for (let t = 0, tries = held ? 4 : 2; t < tries; t++) { this.#drag(this.tight, t & 1 ? tight : -tight, still); this.#clear(w, solid, still, near); }
      // Those that run over the edge of the table slip the slowest.
      if (loose) this.#slip(tight, w);
    }
    for (let i = 0, a = 0; i < n; i++, a += 3) {
      if (!give[i]) continue;
      const v = len(x[a] - was[a], x[a + 1] - was[a + 1], x[a + 2] - was[a + 2]) / h;
      if (free[i]) fastest = Math.max(fastest, v);
      else slid = Math.max(slid, len(x[a] - rest[a], x[a + 1] - rest[a + 1], x[a + 2] - rest[a + 2]));
    }
    this.slid = slid > 2e-4;
    if (!this.slid && still) for (let i = 0; i < n; i++) if (!free[i]) x.set(rest.subarray(3 * i, 3 * i + 3), 3 * i);
    return fastest;
  }

  // The threads give way to everything but pulling. Goes through the first `size` numbers of a list, backwards if that
  // is negative; `tight` takes the threads that are all but tight, and their number is returned.
  #drag(list, size, still, tight = null) {
    const { x, free, give, long } = this;
    let found = 0;
    for (let n = Math.abs(size) / 3, o = size < 0 ? -size - 3 : 0, by = size < 0 ? -3 : 3; n > 0; n--, o += by) {
      const i = list[o], j = list[o + 1], m = list[o + 2], a = 3 * i, b = 3 * j, dx = x[b] - x[a], dy = x[b + 1] - x[a + 1], dz = x[b + 2] - x[a + 2], dd = dx * dx + dy * dy + dz * dz, L = long[m];
      if (tight) {
        if (dd <= L * L * .92) continue;
        tight[found] = i; tight[found + 1] = j; tight[found + 2] = m; found += 3;
      }
      if (dd <= L * L) continue;
      const p = still && !free[i] ? 0 : give[i], q = still && !free[j] ? 0 : give[j];
      if (!(p + q)) continue;
      const d = Math.sqrt(dd), k = (d - L) / (d * (p + q));
      x[a] += dx * k * p; x[a + 1] += dy * k * p; x[a + 2] += dz * k * p;
      x[b] -= dx * k * q; x[b + 1] -= dy * k * q; x[b + 2] -= dz * k * q;
    }
    return found;
  }
  #slip(size, w) {
    const { x, tight, rim, brim } = this, there = i => { const X = x[3 * i], Y = x[3 * i + 1], Z = x[3 * i + 2]; return Y > CORE - .06 && Y < CORE + .03 && X * X + Z * Z > .13; };
    let threads = 0, points = 0;
    for (let o = 0; o < size; o += 3) {
      const i = tight[o], j = tight[o + 1];
      if (!there(i) || !there(j)) continue;
      rim[threads] = i; rim[threads + 1] = j; rim[threads + 2] = tight[o + 2]; threads += 3;
      brim[points++] = i; brim[points++] = j;
    }
    for (let t = 0; t < 8; t++) { this.#drag(rim, t & 1 ? -threads : threads, false); this.#clear(w, null, false, points, null, brim); }
  }

  // No point gets further from the edge of the table, or from the hand, than the cloth between them is long.
  #tether(held) {
    const { x, give, leash, slack, line } = this;
    if (held) for (let i = 0, a = 0, { from } = held, yet = held.reach * (1 - held.shut) * STEP; i < N * N; i++, a += 3) {
      if (!give[i]) continue;
      const dx = x[a] - from.x, dy = x[a + 1] - from.y, dz = x[a + 2] - from.z, dd = dx * dx + dy * dy + dz * dz, L = line[i] + yet;
      if (dd <= L * L) continue;
      const k = 1 - L / Math.sqrt(dd);
      x[a] -= dx * k; x[a + 1] -= dy * k; x[a + 2] -= dz * k;
    }
    for (let m = 0; m < slack.length; m++) {
      const i = leash[2 * m + 1], a = 3 * leash[2 * m], b = 3 * i, dx = x[b] - x[a], dy = x[b + 1] - x[a + 1], dz = x[b + 2] - x[a + 2], dd = dx * dx + dy * dy + dz * dz, L = slack[m];
      if (dd <= L * L || !give[i]) continue;
      const k = 1 - L / Math.sqrt(dd);
      x[b] -= dx * k; x[b + 1] -= dy * k; x[b + 2] -= dz * k;
    }
  }

  // Yarn does not fold sharply: two points with one between them keep a distance. And it would rather be straight,
  // which takes the crinkles out of a corner that hangs free.
  #unfold() {
    const { x, give, folds, short, astray, bulk } = this;
    for (let m = 0; m < short.length; m++) {
      const i = folds[2 * m], j = folds[2 * m + 1], o = (i + j) / 2, a = 3 * i, b = 3 * j, c = 3 * o, stiff = astray[o] * bulk[o] * STRAIGHT;
      if (stiff > .001 && give[o]) {
        const ex = ((x[a] + x[b]) / 2 - x[c]) * stiff, ey = ((x[a + 1] + x[b + 1]) / 2 - x[c + 1]) * stiff, ez = ((x[a + 2] + x[b + 2]) / 2 - x[c + 2]) * stiff, p = give[i] / 2, q = give[j] / 2;
        x[c] += ex; x[c + 1] += ey; x[c + 2] += ez;
        x[a] -= ex * p; x[a + 1] -= ey * p; x[a + 2] -= ez * p;
        x[b] -= ex * q; x[b + 1] -= ey * q; x[b + 2] -= ez * q;
      }
      const dx = x[b] - x[a], dy = x[b + 1] - x[a + 1], dz = x[b + 2] - x[a + 2], dd = dx * dx + dy * dy + dz * dz;
      const L = short[m] + (1.75 * STEP - short[m]) * astray[i] * bulk[i];
      if (dd >= L * L || dd < 1e-10 || !(give[i] + give[j])) continue;
      const d = Math.sqrt(dd), k = .5 * (d - L) / (d * (give[i] + give[j])), p = k * give[i], q = k * give[j];
      x[a] += dx * p; x[a + 1] += dy * p; x[a + 2] += dz * p;
      x[b] -= dx * q; x[b + 1] -= dy * q; x[b + 2] -= dz * q;
    }
  }

  // Nor does a heavy crochet cloth hang in folds much narrower than a hand, once it has left its drape.
  #spread(k) {
    const { x, give, astray, bulk } = this, pairs = this.broad[k];
    for (let m = 0; m < pairs.length; m += 2) {
      const i = pairs[m], j = pairs[m + 1], a = 3 * i, b = 3 * j, dx = x[b] - x[a], dy = x[b + 1] - x[a + 1], dz = x[b + 2] - x[a + 2], dd = dx * dx + dy * dy + dz * dz;
      const L = 2.4 * STEP * Math.min(astray[i], astray[j]) * Math.min(bulk[i], bulk[j]);
      if (dd >= L * L || dd < 1e-10 || !(give[i] + give[j])) continue;
      const d = Math.sqrt(dd), g = .22 * (d - L) / (d * (give[i] + give[j])), p = g * give[i], q = g * give[j];
      x[a] += dx * p; x[a + 1] += dy * p; x[a + 2] += dz * p;
      x[b] -= dx * q; x[b + 1] -= dy * q; x[b + 2] -= dz * q;
    }
  }

  // Out of the table, the floor and the hand. Below its edge the table top counts as a cone that narrows
  // downwards: however the cloth gets tossed about, it comes out on the side it started from. Goes through the first
  // `size` points, or through a list of them; `near` takes those that are close to anything, and their number is returned.
  #clear(w, rods, still, size, near = null, list = this.near) {
    const { x, was, free, give, room } = this, ball = rods?.ball;
    let found = 0;
    for (let q = 0; q < size; q++) {
      const i = near ? q : list[q], a = 3 * i;
      if (still && !free[i]) continue;
      const X = x[a], Y = x[a + 1], Z = x[a + 2], r = Math.sqrt(X * X + Z * Z) || 1e-6, over = CORE + OFF - Y;
      let close = false;
      if (over > -.012 && r < BEAD + OFF + .02) {
        let side = r, high = Y;
        if (Y > CORE && r > BEAD) {
          // A little wider than the wood, since the cloth goes straight from one point to the next.
          const d = len(r - BEAD, Y - CORE, 0), k = (r - BEAD) / d, off = OFF + .005 * k * k;
          close = d < off + .015;
          if (d < off) { side = BEAD + k * off; high = CORE + (Y - CORE) / d * off; }
        } else {
          const wide = skirt(Y) - Math.min(room[i], 2 * Math.max(0, CORE - OFF - Y));
          close = r < wide + .015;
          if (over > 0 && r < wide) { if (over < wide - r) high = CORE + OFF; else side = wide; }
        }
        const far = len(side - r, high - Y, 0);
        if (far > 0) {
          // A long way out must not throw it: all but a little of the push leaves the speed alone.
          const k = side / r - 1, calm = Math.max(0, 1 - .001 / far);
          x[a] += X * k; x[a + 1] = high; x[a + 2] += Z * k;
          was[a] += X * k * calm; was[a + 1] += (high - Y) * calm; was[a + 2] += Z * k * calm;
        }
      }
      if (!give[i]) continue;                    // what the hand holds only has to come round the edge of the table
      const high = w[1] * x[a] + w[5] * x[a + 1] + w[9] * x[a + 2] + w[13] - .0045;
      if (high < .01) close = true;
      if (high < 0) {
        x[a] -= w[1] * high; x[a + 1] -= w[5] * high; x[a + 2] -= w[9] * high;
        was[a] += (x[a] - was[a]) * .5; was[a + 1] += (x[a + 1] - was[a + 1]) * .5; was[a + 2] += (x[a + 2] - was[a + 2]) * .5;
      }
      if (rods && (x[a] - ball[0]) ** 2 + (x[a + 1] - ball[1]) ** 2 + (x[a + 2] - ball[2]) ** 2 < ball[3] * ball[3]) {
        close = true;
        for (const c of rods.list) {
          const dx = c[3] - c[0], dy = c[4] - c[1], dz = c[5] - c[2], t = clamp(((x[a] - c[0]) * dx + (x[a + 1] - c[1]) * dy + (x[a + 2] - c[2]) * dz) / (dx * dx + dy * dy + dz * dz), 0, 1);
          const ox = x[a] - c[0] - dx * t, oy = x[a + 1] - c[1] - dy * t, oz = x[a + 2] - c[2] - dz * t, d = len(ox, oy, oz) || 1e-6, k = (c[6] + .003 - d) / d;
          if (k > 0) { x[a] += ox * k; x[a + 1] += oy * k; x[a + 2] += oz * k; }
        }
      }
      if (near && close) near[found++] = i;
    }
    return found;
  }

  /** Nothing is out of its place by more than a hair. */
  home() { const { x, rest } = this; for (let a = 0; a < x.length; a++) if (Math.abs(x[a] - rest[a]) > 8e-4) return false; return true; }

  /** To the shaders, with one more ring of points round the edge. */
  send() {
    const { x, map } = this, d = map.image.data, W = N + 2;
    for (let j = 0; j < N; j++) for (let i = 0, a = 3 * j * N, b = 4 * ((j + 1) * W + 1); i < N; i++, a += 3, b += 4) { d[b] = x[a]; d[b + 1] = x[a + 1]; d[b + 2] = x[a + 2]; }
    const beyond = (to, near, far) => { for (let k = 0; k < 3; k++) d[4 * to + k] = 2 * d[4 * near + k] - d[4 * far + k]; d[4 * to + 3] = d[4 * near + 3]; };
    for (let i = 1; i <= N; i++) { beyond(i, i + W, i + 2 * W); beyond((W - 1) * W + i, (W - 2) * W + i, (W - 3) * W + i); }
    for (let j = 0; j < W; j++) { beyond(j * W, j * W + 1, j * W + 2); beyond(j * W + W - 1, j * W + W - 2, j * W + W - 3); }
    map.needsUpdate = true;
  }

  /** The smooth surface at (u, v), counted in points, and on request its two directions. */
  at(u, v, out, du, dv) {
    const d = this.map.image.data, W = N + 2, i = Math.min(N - 2, Math.floor(u)), j = Math.min(N - 2, Math.floor(v)), a = bend(u - i), b = bend(v - j), da = du && slope(u - i), db = du && slope(v - j);
    out.set(0, 0, 0); du?.set(0, 0, 0); dv?.set(0, 0, 0);
    for (let y = 0; y < 4; y++) for (let x = 0; x < 4; x++) {
      const k = 4 * ((j + y) * W + i + x), w = a[x] * b[y];
      out.x += d[k] * w; out.y += d[k + 1] * w; out.z += d[k + 2] * w;
      if (!du) continue;
      const p = da[x] * b[y], q = a[x] * db[y];
      du.x += d[k] * p; du.y += d[k + 1] * p; du.z += d[k + 2] * p;
      dv.x += d[k] * q; dv.y += d[k + 1] * q; dv.z += d[k + 2] * q;
    }
    return out;
  }
}

/**
 * A fistful of cloth: the points the hand holds and where they are once it has closed. They stand round `axis` like a
 * stalk; `line` lists, by distance from the middle on the flat cloth, how far along the axis and how far from it.
 */
class Fistful {
  constructor(cloth, { spot: [u, v], base, axis, line, flat = null, rumple = 0 }) {
    const up = v3(...axis).normalize(), du = v3(), dv = v3(), d = v3(), p = v3(), side = flat && v3(...flat).normalize();
    cloth.at(MID, MID, p, du, dv); du.normalize(); dv.normalize();       // the ways the threads run, where the cloth lies flat
    this.pins = []; this.to = []; this.goal = [];
    this.centre = [u, v]; this.reach = line.at(-1)[0] / STEP; this.base = v3(...base); this.foot = this.base.clone().addScaledVector(up, line.at(-1)[1]); this.from = v3();
    for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) {
      const r = Math.hypot(i - u, j - v);
      if (r > this.reach + .1) continue;
      const [along, wide] = between(line, r * STEP);
      d.copy(du).multiplyScalar(i - u).addScaledVector(dv, j - v);
      d.addScaledVector(up, -d.dot(up));
      if (r > 0) d.normalize();
      if (side) d.addScaledVector(side, d.dot(side) * (rumple ? .5 * Math.max(0, 1 - r * STEP / .07) : 1.2));
      const odd = rumple * Math.max(0, 1 - r * STEP / .075), k = 12.9898 * i + 78.233 * j, any = Math.sin(k) * 43758.5453 % 1, other = Math.sin(k + 1.7) * 24634.6345 % 1;
      p.set(...base).addScaledVector(up, along + odd * any).addScaledVector(d, wide * (1 + 40 * odd * other));
      this.pins.push(j * N + i); this.to.push(p.x, p.y, p.z);
    }
    this.order = cloth.order(u, v);
  }
  /** `k`: how far the fingers have closed; `away`: where the hand has gone since. */
  aim(rest, k, away) {
    this.from.copy(this.base).lerp(this.foot, k).addScaledVector(away, k);
    this.pins.forEach((i, q) => [away.x, away.y, away.z].forEach((d, c) => { this.goal[3 * q + c] = rest[3 * i + c] + (this.to[3 * q + c] + d - rest[3 * i + c]) * k; }));
  }
}

/** A grid of `n` x `n` points over the cloth. */
function sheet(cloth, n) {
  const g = new T.BufferGeometry(), pos = new Float32Array(n * n * 3), nor = new Float32Array(n * n * 3), lay = new Float32Array(n * n * 2), idx = new Uint32Array((n - 1) ** 2 * 6), p = v3(), u = v3(), v = v3(), k = (N - 1) / (n - 1);
  for (let j = 0, a = 0; j < n; j++) for (let i = 0; i < n; i++, a++) {
    cloth.at(i * k, j * k, p, u, v);
    u.cross(v).normalize();
    pos.set([p.x, p.y, p.z], 3 * a); nor.set([u.x, u.y, u.z], 3 * a); lay.set([i * k, j * k], 2 * a);
  }
  for (let j = 0, a = 0; j < n - 1; j++) for (let i = 0; i < n - 1; i++, a += 6) { const q = j * n + i; idx.set((i + j) % 2 ? [q, q + 1, q + n, q + 1, q + n + 1, q + n] : [q, q + 1, q + n + 1, q, q + n + 1, q + n], a); }
  g.setAttribute('position', new T.BufferAttribute(pos, 3));
  g.setAttribute('normal', new T.BufferAttribute(nor, 3));
  g.setAttribute('lay', new T.BufferAttribute(lay, 2));
  g.setIndex(new T.BufferAttribute(idx, 1));
  return g;
}

const SINK = .006, VALLEY = .01;
/**
 * What the hand feels, unseen: the cloth without its holes, closed by a lining on the inside. Where it hangs it gives
 * way by SINK before the finger is stopped. `thin` is a place where two fingers have to fit round the edge. With
 * `outline`, for stroking fingers, no valley between the folds is deeper than VALLEY.
 */
function feel(cloth, thin, ball, outline = null) {
  const n = 2 * N - 1, g = sheet(cloth, n), pos = g.attributes.position.array, nor = g.attributes.normal.array, idx = g.index.array, m = n * n, sphere = new T.IcosahedronGeometry(ball.r, 4), s = sphere.attributes.position;
  const all = new Float32Array((2 * m + s.count) * 3), normals = new Float32Array(all.length), faces = [];
  for (let i = 0, a = 0; i < m; i++, a += 3) {
    const u = i % n / 2 - MID, v = Math.floor(i / n) / 2 - MID, out = Math.hypot(u, v) * STEP - RIM, give = ease(0, .07, out), r = Math.hypot(pos[a], pos[a + 2]) || 1;
    const near = ease(.06, .2, Math.hypot(u + MID - thin[0], v + MID - thin[1]) * STEP), deep = .004 + .05 * near;
    if (outline && pos[a + 1] < CORE) { const k = Math.max(1, (outline.at(pos[a], pos[a + 1], pos[a + 2]) - VALLEY) / r); pos[a] *= k; pos[a + 2] *= k; }
    for (let c = 0; c < 3; c++) { all[a + c] = pos[a + c] - nor[a + c] * SINK * give; normals[a + c] = nor[a + c]; normals[3 * m + a + c] = -nor[a + c]; }
    all[a + 1] = Math.max(.003, all[a + 1]);
    all[3 * m + a] = all[a] * (1 - give * deep / r); all[3 * m + a + 1] = all[a + 1] - .02 * (1 - give); all[3 * m + a + 2] = all[a + 2] * (1 - give * deep / r);
  }
  for (let i = 0; i < idx.length; i += 3) faces.push(idx[i], idx[i + 1], idx[i + 2], m + idx[i], m + idx[i + 2], m + idx[i + 1]);
  const edge = [];
  for (let i = 0; i < n - 1; i++) edge.push(i);
  for (let i = 0; i < n - 1; i++) edge.push(i * n + n - 1);
  for (let i = n - 1; i > 0; i--) edge.push((n - 1) * n + i);
  for (let i = n - 1; i > 0; i--) edge.push(i * n);
  edge.forEach((a, i) => { const b = edge[(i + 1) % edge.length]; faces.push(a, m + b, b, a, m + a, m + b); });
  for (let i = 0; i < s.count; i++) {
    all.set([ball.at[0] + s.getX(i), ball.at[1] + s.getY(i), ball.at[2] + s.getZ(i)], 3 * (2 * m + i));
    normals.set([s.getX(i) / ball.r, s.getY(i) / ball.r, s.getZ(i) / ball.r], 3 * (2 * m + i));
    faces.push(2 * m + i);
  }
  const mesh = new T.Mesh(new T.BufferGeometry(), new T.MeshStandardMaterial({ name: 'Feel' }));
  mesh.name = 'Feel';
  mesh.geometry.setAttribute('position', new T.BufferAttribute(all, 3));
  mesh.geometry.setAttribute('normal', new T.BufferAttribute(normals, 3));
  mesh.geometry.setIndex(faces);
  return mesh;
}

/**
 * What a stroking hand goes by: the drape without the deep valleys between its folds. Holds how far out the folds
 * reach, by the angle round the table and the height, or -1 where no cloth hangs.
 */
class Outline {
  constructor(cloth) {
    const A = this.spokes = 180, ROW = this.row = .02, rows = this.rows = Math.floor(CORE / ROW), out = new Float32Array(A * rows).fill(-1), p = v3(), n = 2 * N - 1, WAY = 5;
    const at = this.spot = (a, k) => ((a % A) + A) % A + A * k;
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
      cloth.at(i / 2, j / 2, p);
      const k = Math.floor((CORE - p.y) / ROW), q = at(Math.round(Math.atan2(p.z, p.x) / (2 * Math.PI) * A), k);
      if (k >= 0 && k < rows) out[q] = Math.max(out[q], Math.hypot(p.x, p.z));
    }
    // As far out as the next fold on either side, then evened out over as much again.
    const wide = out.map((r, i) => {
      const a = i % A, k = Math.floor(i / A);
      if (r < 0 && out[at(a - 1, k)] < 0 && out[at(a + 1, k)] < 0) return -1;
      for (let d = -WAY; d <= WAY; d++) r = Math.max(r, out[at(a + d, k)] * (1 - .0012 * d * d));
      return r;
    });
    this.far = wide.map((r, i) => {
      if (r < 0) return -1;
      let sum = 0, all = 0;
      for (let d = -WAY; d <= WAY; d++) for (let e = -1; e < 2; e++) {
        const k = Math.floor(i / A) + e, near = k < 0 ? BEAD + OFF : k < rows ? wide[at(i % A + d, k)] : -1, w = (WAY + 1 - Math.abs(d)) * (2 - Math.abs(e));
        if (near > 0) { sum += near * w; all += w; }
      }
      return sum / all;
    });
  }
  at(x, y, z) {
    const { spokes, far, spot } = this, a = Math.atan2(z, x) / (2 * Math.PI) * spokes, k = clamp((CORE - y) / this.row - .5, 0, this.rows - 1.001), i = Math.floor(a), j = Math.floor(k), s = a - i, t = k - j;
    const [p, q, r, u] = [far[spot(i, j)], far[spot(i + 1, j)], far[spot(i, j + 1)], far[spot(i + 1, j + 1)]];
    return Math.min(p, q, r, u) < 0 ? -1 : (p * (1 - s) + q * s) * (1 - t) + (r * (1 - s) + u * s) * t;
  }
  /** Does the table or its drape reach this spot, give or take `gap`? */
  holds(x, y, z, gap) { return y < CORE + OFF + gap && Math.sqrt(x * x + z * z) < gap + (y > CORE ? BEAD + OFF : Math.max(skirt(y), this.at(x, y, z))); }
  /** For the palm: over the top, round its edge and down from fold to fold. */
  mesh() {
    const { spokes, spot, far, row } = this, pos = [], idx = [], top = [[.02, OFF], [.15, OFF], [.3, OFF], ...[90, 60, 30, 0].map(q => [BEAD + OFF * Math.cos(q * Math.PI / 180), OFF * Math.sin(q * Math.PI / 180)])], over = top.length * spokes;
    for (let i = 0; i < over + far.length; i++) {
      const w = i % spokes / spokes * 2 * Math.PI, k = Math.floor(i / spokes), [r, y] = top[k] ?? [far[i - over], (top.length - k - .5) * row];
      pos.push(r * Math.cos(w), CORE + y, r * Math.sin(w));
    }
    for (let i = 0; i < over + far.length - spokes; i++) {
      const a = i % spokes, k = Math.floor(i / spokes), q = [i, spot(a + 1, k), i + spokes, spot(a + 1, k + 1)];
      if (!q.some(j => far[j - over] < 0)) idx.push(q[0], q[1], q[2], q[1], q[3], q[2]);
    }
    for (let a = 2; a < spokes; a++) idx.push(0, a, a - 1);
    const mesh = new T.Mesh(new T.BufferGeometry());
    mesh.geometry.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
    mesh.geometry.setIndex(idx);
    mesh.geometry.computeVertexNormals();
    return mesh;
  }
}

/** The fringe: where along the hem every tassel is tied, and the way it hangs. */
class Fringe {
  constructor(cloth, mesh) {
    this.cloth = cloth;
    // Evenly along the hem as in the scene, 22 on each side.
    this.ties = [];
    for (let k = 0; k < 4; k++) for (let i = 0; i < 22; i++) {
      const s = (i + .5) / 22 * (N - 1), t = .055;
      this.ties.push([[s, t], [N - 1 - t, s], [N - 1 - s, N - 1 - t], [t, N - 1 - s]][k]);
    }
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647, p = v3(), u = v3(), v = v3();
    this.map = new T.DataTexture(new Float32Array(this.ties.length * 8), 2, this.ties.length, T.RGBAFormat, T.FloatType);
    this.each = this.ties.map(([a, b]) => {
      cloth.at(a, b, p, u, v);
      const out = u.multiplyScalar(a < 1 ? -1 : a > N - 2 ? 1 : 0).addScaledVector(v, b < 1 ? -1 : b > N - 2 ? 1 : 0).setY(0).normalize();
      // Where the cloth reaches the floor the tassels lie on it.
      const down = Math.min(1, (p.y - LIE) / WEIGHT), flat = Math.sqrt(1 - down * down), way = v3(out.x * flat + (rnd() - .5) * .16 * down, -down, out.z * flat + (rnd() - .5) * .16 * down).normalize();
      const at = v3();
      for (let k = 0; k < 6 && this.#clear(at.copy(p).addScaledVector(way, WEIGHT), .0035); k++) way.copy(at).sub(p).normalize();
      return { size: .94 + .14 * rnd(), turn: 6.283 * rnd(), twist: 0, tie: p.clone(), way, at, was: v3(), hung: p.clone() };
    });
    this.reset();
    this.geometry = this.#copies(mesh.geometry);
  }
  reset() {
    for (const t of this.each) { t.hung.copy(t.tie); t.at.copy(t.tie).addScaledVector(t.way, WEIGHT); t.was.copy(t.at); t.twist = 0; }
    this.send();
  }
  send() {
    const d = this.map.image.data, w = v3();
    this.each.forEach((t, i) => {
      w.copy(t.at).sub(t.hung).normalize();
      d.set([t.hung.x, t.hung.y, t.hung.z, t.size, w.x, w.y, w.z, t.turn + t.twist], 8 * i);
    });
    this.map.needsUpdate = true;
  }
  // A tassel between the fingers: its ball stays there, and its thread leads to the hem.
  #grasp(t, hem, { ball, shut, over }) {
    const w = t.at.clone().sub(t.hung).normalize(), drop = DROP * t.size;
    t.at.copy(hem).addScaledVector(w, drop).lerp(ball, shut);
    w.copy(t.at).sub(hem);
    if (w.x * w.x + w.z * w.z < 1e-8) w.x += 1e-4;
    w.normalize();
    t.hung.copy(t.at).addScaledVector(w, -drop); t.at.copy(t.hung).addScaledVector(w, WEIGHT); t.was.copy(t.at);
    // The shader goes the shortest way round from hanging straight down. That spins a tassel which points up, so it is
    // twisted back, as if it had gone over about the line `over`.
    const v = v3(-w.z, 0, w.x), k = w.y > 0 ? (1 + w.y) / (w.x * w.x + w.z * w.z) : 1 / (1 - w.y), a = over.clone().addScaledVector(w, -over.dot(w)).normalize(), b = v.clone().cross(a);
    a.addScaledVector(v.cross(b), k).sub(b);
    const q = Math.atan2(a.x, a.z) - Math.atan2(over.x, over.z);
    t.twist = Math.atan2(Math.sin(q), Math.cos(q));
  }
  /** Pendulums on the moving hem; returns the greatest speed. Settled, each hangs the way it was given. `held` has one of them. */
  move(dt, { shift, world, air, rub, held = null }) {
    const many = Math.max(1, Math.round(dt / BEAT)), h = dt / many, keep = h / (this.beat ?? h), w = world.elements, down = v3(-G * w[1], -G * w[5], -G * w[9]), a = v3(), to = v3(), from = v3(), old = v3(), slow = Math.exp(-rub * h), back = Math.exp(-5 * dt);
    this.beat = h;
    let fastest = 0;
    this.each.forEach((t, i) => {
      this.cloth.at(...this.ties[i], to);
      from.copy(t.hung).applyMatrix4(shift); t.at.applyMatrix4(shift); t.was.applyMatrix4(shift);
      if (i === held?.which) { t.hung.copy(from); this.#grasp(t, to, held); return; }
      const calm = 1 - ease(.003, .04, to.distanceTo(t.tie) + air * .05);
      t.twist *= back;
      a.copy(down).addScaledVector(t.way, G * calm); a.y += G * calm;
      for (let s = 1; s <= many; s++) {
        t.hung.lerpVectors(from, to, s / many);
        old.copy(t.at);
        t.at.addScaledVector(t.at.clone().sub(t.was).multiplyScalar(keep), slow).addScaledVector(a, h * h);
        t.was.copy(old);
        t.at.sub(t.hung).setLength(WEIGHT).add(t.hung);
        const high = w[1] * t.at.x + w[5] * t.at.y + w[9] * t.at.z + w[13] - LIE;
        if (high < 0) { t.at.x -= w[1] * high; t.at.y -= w[5] * high; t.at.z -= w[9] * high; t.was.lerp(t.at, .4); }
        if (this.#clear(t.at, .003)) t.was.lerp(t.at, .4);
      }
      fastest = Math.max(fastest, t.at.distanceTo(t.was) / h);
    });
    return fastest;
  }
  // Out of the foot of the table, square to its surface.
  #clear(p, gap) {
    const r = Math.hypot(p.x, p.z), wide = p.y < .16 ? skirt(p.y) + gap : 0;
    if (r >= wide) return false;
    const lean = clamp((skirt(p.y - .003) - skirt(p.y + .003)) / .006, 0, 3), d = (wide - r) / (1 + lean * lean);
    p.x += p.x / r * d; p.y += d * lean; p.z += p.z / r * d;
    return true;
  }
  #copies(one) {
    // The skirt is filled with yarn: a slightly domed bundle of cut ends closes it. Its places on the map are millimetres, plus 100.
    const { position, normal, uv: map } = one.attributes, at = [...position.array], face = [...normal.array], lay = [...map.array], tri = [...one.index.array], first = position.count, round = 16;
    let low = 0;
    for (let j = 1; j < first; j++) if (at[3 * j + 1] < at[3 * low + 1]) low = j;
    const end = at[3 * low + 1], wide = Math.hypot(at[3 * low], at[3 * low + 2]);
    for (const [r, rise, lean] of [[.03, .0002, 0], [.55, .0004, .1], [.985, .0009, .35]]) for (let j = 0; j < round; j++) {
      const c = Math.cos(j / round * 2 * Math.PI), s = Math.sin(j / round * 2 * Math.PI), h = Math.hypot(1, lean);
      at.push(c * r * wide, end + rise, s * r * wide); face.push(c * lean / h, -1 / h, s * lean / h); lay.push(100 + c * r * wide * 1000, 100 + s * r * wide * 1000);
    }
    for (let q = 0; q < 2; q++) for (let j = 0; j < round; j++) {
      const a = first + q * round + j, b = first + q * round + (j + 1) % round;
      tri.push(a, a + round, b, b, a + round, b + round);
    }
    for (let j = 2; j < round; j++) tri.push(first, first + j - 1, first + j);

    const n = this.ties.length, m = at.length / 3, k = tri.length, g = new T.BufferGeometry();
    const pos = new Float32Array(n * m * 3), nor = new Float32Array(n * m * 3), uv = new Float32Array(n * m * 2), tuft = new Float32Array(n * m * 4), idx = new Uint32Array(n * k);
    this.each.forEach(({ tie }, i) => {
      nor.set(face, 3 * i * m); uv.set(lay, 2 * i * m);
      // No two skirts are alike: the yarns fall as they please and are not cut to one length.
      const some = (a, k) => .6 * Math.sin(2 * a + 2.4 * i + k) + .4 * Math.sin(5 * a + 4.1 * i + 2 * k);
      for (let j = 0; j < m; j++) {
        const x = at[3 * j], y = at[3 * j + 1], z = at[3 * j + 2], t = clamp((NECK - y) / (NECK - CUT), 0, 1), a = Math.atan2(z, x), wide = 1 + .14 * t * some(a, 0);
        tuft.set([x * wide, y - .0016 * t * t * some(a, 2), z * wide, i], 4 * (i * m + j));
        pos.set([tie.x + x, Math.max(.002, tie.y + y), tie.z + z], 3 * (i * m + j));
      }
      for (let j = 0; j < k; j++) idx[i * k + j] = i * m + tri[j];
    });
    for (const [name, data, size] of [['position', pos, 3], ['normal', nor, 3], ['uv', uv, 2], ['tuft', tuft, 4]]) g.setAttribute(name, new T.BufferAttribute(data, size));
    g.setIndex(new T.BufferAttribute(idx, 1));
    return g;
  }
}

// ---------------------------------------------------------------- the hand

// Where the fist closes over the table, and the stitch that ends up on top: it comes from a little way down the side,
// where the cloth gives more readily than on the wood.
const EDGE = { spot: [25, 48], base: [-.2895, .732, .2421], axis: [.0885, .995, .048] };
const HEART = [0, .732, 0];                      // the middle of the table
const SLIDE = .17;                               // the cloth is drawn this far over the edge before the table follows: that opens it into a cone
const LIFT = 1.86;                               // how high the hand goes with it: over the table, and then as far as the cloth is long
const BOB = { which: 54, tie: [38 + 1.727, N - 1 - .055], at: [-.304, .0935, -.0264], r: .0066 };       // the tassel on the far left

const up = (p, a, h) => p.map((x, i) => x + a[i] * h);

export default {
  key: 'crochet-table', name: '钩花圆桌', url: 'assets/objects/crochet-table.glb',
  tips: {
    hold: '从桌边抓起一把桌布，一只手把整张圆桌提起来',
    pinch: '捏起桌面中间的一撮布，桌子就吊在下面晃',
    touch: '隔着一针一线摸过去，指腹能感到花样的起伏',
  },
  mass: 5, scale: .62, snap: .06, hz: .95, damp: .3, pull: 7, speed: 1.7, liftTime: 1.4,
  view: { yaw: 0, pitch: .3, dist: 3.05, target: [.02, .28, 0] },
  lifted: { yaw: 0, pitch: .1, dist: 4.7, target: [0, .62, 0] },
  body: { com: [0, .36, 0], upright: 8, bounce: .05, friction: .25 },
  collide: m => m.name === 'Feel' || m.name === 'Stem',
  soft: { touch: 0, press: -.003, grip: -.001 },
  grips: [
    wrapAt({
      at: up(EDGE.base, EDGE.axis, .084), axis: EDGE.axis, palm: [-.475, 0, .88], radius: .016, lift: .5, bunch: 'fist',
      gather: { base: EDGE.base, up: EDGE.axis, axis: [1, 0, 0], height: .084, stretch: .05 },
      bars: [[up(EDGE.base, EDGE.axis, .03), up(EDGE.base, EDGE.axis, .14), .016]],
    }),
    pinchAt({
      at: up(HEART, [0, 1, 0], .045), axis: [.82, -.1, .5], dir: [-.1, -1, -.04], width: .012, tripod: true, lift: .5, hover: .04, wrist: [0, -12], hz: .8, bunch: 'tuft',
      gather: { base: HEART, axis: [.82, 0, .5], height: .045, stretch: .06 },
      bars: [[[-.0075, .777, .0125], [.0075, .777, -.0125], .0055]],
    }),
    pinchAt({
      at: BOB.at, axis: [.84, -.5, .2], dir: [-.1, .2, .97], width: 2 * BOB.r, lift: LIFT, hover: .05, hz: .55, damp: .42, bunch: 'bob', catch: 110,
      tip: '捏住一颗流苏球往上提，布绷直了，桌子才离地',
      lifted: { yaw: 0, pitch: .1, dist: 6.7, target: [-.05, .91, 0] },
      gather: { base: BOB.at, axis: [1, 0, 0], height: 0, stretch: 0 },
    }),
  ],
  stroke: { smooth: .03, tilt: 12, lean: [.8, -.5, -.2] },              // the forearm stays in profile
  finish(m) {
    if (m.name === 'Lace' || m.name === 'Yarn') {
      m.color.setRGB(.79, .75, .65);
      m.roughness = .95; m.side = T.DoubleSide; m.envMapIntensity = .7;
      m.sheen = .3; m.sheenRoughness = .6; m.sheenColor = new T.Color(1, .97, .9);
      if (m.name === 'Lace') m.alphaToCoverage = true;
    } else if (m.name === 'Feel') m.visible = false;
    else {
      m.side = T.FrontSide; m.roughness = .45; m.clearcoat = .35; m.clearcoatRoughness = .26;
      m.shadowSide = T.DoubleSide;               // its far side alone stands on the floor, and light would get in under the edge of the foot
    }
  },
  build({ root }) {
    const lacework = root.getObjectByName('Cloth'), fringe = root.getObjectByName('Tassel'), hooks = new Map(), u = v => ({ value: v });
    const { map: netFace, normalMap: netBody } = lacework.material, { map: hemFace, normalMap: hemBody } = fringe.material;
    for (const t of [netFace, netBody, hemFace, hemBody]) { t.colorSpace = T.NoColorSpace; t.anisotropy = 8; }
    for (const t of [hemFace, hemBody]) t.wrapS = t.wrapT = T.ClampToEdgeWrapping;
    for (const m of [lacework.material, fringe.material]) m.map = m.normalMap = null;

    const cloth = new Cloth(lacework), rows = () => Array.from({ length: CAPS }, () => new T.Vector4(9, 9, 9, 0));
    const own = { drape: u(cloth.map), bunch: u(new T.Vector4(0, 0, 1, 0)), stray: u(0), capA: u(rows()), capB: u(rows()), handBall: u(new T.Vector4()), netFace: u(netFace), netBody: u(netBody), hemFace: u(hemFace), hemBody: u(hemBody) };
    lacework.geometry.dispose();
    lacework.geometry = sheet(cloth, (N - 1) * FINE + 1);
    lacework.customDepthMaterial = sieve(own);
    hooks.set(lacework, lace(own));

    const tassels = new Fringe(cloth, fringe), strings = { strings: u(tassels.map), ground: u(new T.Vector4(0, 1, 0, 0)), hemFace: own.hemFace, hemBody: own.hemBody };
    fringe.geometry.dispose();
    fringe.geometry = tassels.geometry;
    fringe.customDepthMaterial = tasselDepth(strings);
    hooks.set(fringe, tassel(strings));

    const skin = feel(cloth, BOB.tie, BOB);
    root.add(skin);
    // What a stroking hand meets instead: the palm glides from fold to fold, the fingertips dip in between a little.
    const outline = new Outline(cloth), stem = root.getObjectByName('Stem').geometry, solid = mesh => bvhOf(new T.Group().add(mesh, new T.Mesh(stem))), stroked = { palm: solid(outline.mesh()), tips: solid(feel(cloth, BOB.tie, BOB, outline)) };
    for (const m of [lacework, fringe, skin]) { m.frustumCulled = false; m.geometry.userData.coarse = { start: m.geometry.index.count, count: 0 }; }
    for (const [name, way] of [['Stem', [0, 1, 0]], ['Top', [1, 0, 0]], ['Bearer1', [1, 0, 0]], ['Bearer2', [0, 0, 1]]]) hooks.set(root.getObjectByName(name), mahogany(v3(...way)));

    const holds = {
      fist: new Fistful(cloth, { ...EDGE, rumple: .009, flat: [.88, 0, .47], line: [[0, .172, 0], [.014, .168, .013], [.032, .152, .023], [.05, .134, .019], [.066, .118, .0135], [.165, .022, .0135]] }),
      tuft: new Fistful(cloth, { spot: [MID, MID], base: HEART, axis: [0, 1, 0], flat: [.5, 0, -.82], line: [[0, .06, 0], [.012, .057, .006], [.028, .045, .005], [.045, .028, .008], [.062, .012, .016]] }),
      bob: { which: BOB.which, ball: v3(), pins: [Math.floor(BOB.tie[0]), Math.ceil(BOB.tie[0])].map(i => (N - 1) * N + i), goal: [], order: cloth.order(...BOB.tie), centre: BOB.tie, reach: .75, from: v3() },
    };
    // The cloth between the tassel and the table: where it leaves the top when it is drawn upwards, and how long it is from there.
    const tie = v3(...BOB.tie, 0).sub(v3(MID, MID, 0)), span = tie.length() * STEP, start = cloth.at(MID + tie.x * .39 / span, MID + tie.y * .39 / span, v3()), reach = span - .39 + SLIDE;
    const ball = v3(...BOB.at), knot = cloth.at(...BOB.tie, v3());
    holds.bob.over = v3(-start.z, 0, start.x).normalize();

    const last = new T.Matrix4(), shift = new T.Matrix4(), inv = new T.Matrix4(), away = v3(), line = v3(), hand = v3(), goal = v3(), sky = v3(), was = v3(), rods = { list: [], ball: [0, 0, 0, 0] };
    let whole = null, fresh = true, loose = 0, calm = 9, landed = 0, tight = false, held = null, shut = 0;

    // Pull at a tassel: the table stays where it is until the cloth between the two is drawn tight, then hangs from it.
    function haul(dt, play) {
      const { tug, held: t, item: { body }, grip: { g } } = play, next = t + dt, w = world => v3(world.elements[1], world.elements[5], world.elements[9]);
      g.lift = LIFT * ease(.3, 2.1, next) / Math.max(1e-6, ease(.3, 1.3, next));
      // Round the edge of the table, then over it.
      const out = t => .19 * ease(.3, 1, t) - .08 * ease(1.1, 1.8, t);
      play.aim.addScaledVector(line.set(start.x, 0, start.z).normalize().transformDirection(play.world), out(next) - out(t));
      sky.copy(w(play.world));
      // This is for the next frame, by when the hand has gone on.
      hand.copy(body.hold.goal); if (t > dt) hand.multiplyScalar(2).sub(goal); goal.copy(body.hold.goal);
      hand.applyMatrix4(inv);
      if (!tight && hand.distanceTo(start) > reach) { tight = true; tug.line = hand.clone().sub(start).normalize(); }
      if (tight) { tug.line.lerp(sky, 1 - Math.exp(-3 * dt)).normalize(); hand.copy(start).addScaledVector(tug.line, reach); }
      hand.sub(ball);
      // What Play makes of these next: the fold points along \`up\`, drawn towards the sky by the load.
      const load = ease(0, .7, next), far = hand.length();
      if (load < .02 || far < 1e-5) { tug.stretch = 0; return; }
      tug.up = hand.clone().divideScalar(far).addScaledVector(sky, -.7 * load).divideScalar(1 - .7 * load);
      tug.stretch = far / load;
    }

    // Play moves a free hand on a plane through the grip, and most of that lies inside a thing this big. So the hand comes
    // towards the viewer until it is in front of the drape, as it does to stroke, and goes to the grip round the outside.
    let went = 0;
    function dodge(dt, { mode, state, t, pos, palm, hand, capsules, last, place, studio: { camera } }) {
      const was = went; went = 0;
      if (mode === 'touch' || state !== 'free' && state !== 'reach' || !last) return;
      // Next to the tassel the fingers may reach in between the folds, as they do to pinch it.
      const gap = lerp(last.bunch === 'bob' ? -.012 : .01, .02, ease(.06, .16, v3().setFromMatrixPosition(last.palmM).applyMatrix4(place).distanceTo(pos)));
      const arm = [-.03, -.09, -.15].map(x => [v3(x).applyMatrix4(palm), .045]);
      const spots = [...capsules.flatMap(c => [[c.A, c.r], [c.B, c.r]]), ...arm].map(([p, r]) => [p.clone().applyMatrix4(inv), r + gap]);
      // Beside and behind the table straight out is nearer than all the way to the front.
      const [s, to] = [camera.position.clone().sub(pos).normalize(), v3(pos.x, 0, pos.z).sub(v3().setFromMatrixPosition(place).setY(0)).normalize()].map(to => {
        const way = to.clone().transformDirection(inv), inside = s => spots.some(([p, r]) => outline.holds(p.x + way.x * s, p.y + way.y * s, p.z + way.z * s, r));
        let s = 0;
        while (s < 1.2 && inside(s)) s += .03;
        if (s) for (let k = .015; k > 1e-7; k /= 2) if (!inside(s - k)) s -= k;
        return [s, to];
      }).reduce((a, b) => (b[0] < .7 * a[0] ? b : a));
      if (!s) return;
      went = state === 'reach' ? Math.min(s * (1 - ease(.2, .34, t)), was + 6 * dt) : Math.min(s, 6 * dt);
      to.multiplyScalar(went);
      hand.place(palm.setPosition(pos.add(to)));
      for (const c of capsules) { c.A.add(to); c.B.add(to); }
    }

    return {
      hooks,
      update(dt, play) {
        const { world, state, tug, grip, item } = play, g = grip?.g, e = shift.elements, w = world.elements;
        whole ??= item.bvh;
        item.bvh = play.mode === 'touch' ? stroked.palm : whole;
        item.contact.bvh = play.mode === 'touch' ? stroked.tips : whole;
        inv.copy(world).invert();
        shift.multiplyMatrices(inv, last);
        if (fresh || Math.hypot(e[12], e[13], e[14]) > .4) { fresh = false; loose = 0; shift.identity(); cloth.hold(null); cloth.reset(); tassels.reset(); }
        last.copy(world);
        strings.ground.value.set(w[1], w[5], w[9], w[13]);
        const moved = Math.abs(e[12]) + Math.abs(e[13]) + Math.abs(e[14]) + Math.abs(e[1]) + Math.abs(e[2]) + Math.abs(e[6]) > 1e-4;

        const now = tug && (state === 'reach' || state === 'hold') ? holds[g.bunch] : null;
        if (now !== held) { held = now; cloth.hold(held); tight = false; if (held) own.bunch.value.set(...held.centre, held.reach, 0); }
        own.stray.value = loose = held ? 1 : Math.max(0, loose - dt / .5);
        if (state === 'hold' && held === holds.bob) haul(dt, play);

        dodge(dt, play);
        // The hand, as rods in the object's frame.
        const box = new T.Box3();
        play.capsules.forEach((c, i) => {
          const a = own.capA.value[i], b = own.capB.value[i];
          line.copy(c.A).applyMatrix4(inv); a.set(line.x, line.y, line.z, c.r); box.expandByPoint(line);
          line.copy(c.B).applyMatrix4(inv); b.set(line.x, line.y, line.z, 0); box.expandByPoint(line);
          rods.list[i] = [a.x, a.y, a.z, b.x, b.y, b.z, c.r];
        });
        const size = box.getSize(line).length() / 2;
        box.getCenter(line); rods.ball = [line.x, line.y, line.z, size + .03];
        own.handBall.value.set(line.x, line.y, line.z, size + .09);
        own.capB.value[0].w = SINK + .003 * (play.push ?? 0);

        if (held) {
          const k = held.shut = clamp(tug.k, 0, 1);
          if (held === holds.bob) {
            // The ball turns between the fingers as the thread to the cloth swings round.
            held.ball.copy(ball).add(tug.extra);
            line.copy(start).sub(held.ball).normalize();
            const thread = v3(0, 1, 0).lerp(line, ease(.04, .4, tug.extra.length())).normalize();
            away.copy(held.ball).addScaledVector(thread, knot.distanceTo(ball)).sub(knot);
            held.pins.forEach((i, q) => [away.x, away.y, away.z].forEach((d, c) => { held.goal[3 * q + c] = cloth.rest[3 * i + c] + d; }));
            held.from.copy(knot).add(away);
          } else { held.aim(cloth.rest, k, away.copy(tug.extra).addScaledVector(tug.up, tug.height * (1 - tug.k))); own.bunch.value.w = (held === holds.fist ? .014 : .006) * k; }
        } else own.bunch.value.w *= Math.exp(-dt * 9);

        const k = tug?.k ?? 0, gone = tug ? was.distanceTo(tug.extra) + Math.abs(k - shut) : 0;
        if (tug) was.copy(tug.extra);
        shut = k;
        if (moved || gone > 1e-4) calm = 0; else calm += dt;
        const air = ease(.01, .08, play.raised());
        landed = held || air > 0 || w[5] < .97 ? 0 : landed + dt;
        if (calm > 60) return false;
        // While the fingers gather it the cloth comes along slowly, or its hem would be flung up.
        const rub = state === 'reach' ? 18 : 2.6 + 16 * ease(.3, 1.6, calm), home = ease(0, .3, landed);
        let fast = cloth.move(dt, { shift, world, loose, air, rub, home, held, rods });
        cloth.send();                            // the tassels hang from where it is now
        fast = Math.max(fast, .4 * tassels.move(dt, { shift, world, air, rub: rub * .8 + 12 * home, held }));
        if (home === 1 && calm > .2 && cloth.home()) { cloth.reset(); tassels.reset(); calm = 99; return true; }
        if (held ? calm > 1.9 || calm > .25 && fast < .006 : calm > 5) calm = 99;
        tassels.send();
        return true;
      },
      dispose() { cloth.map.dispose(); tassels.map.dispose(); },
    };
  },
};
