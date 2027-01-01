// 高杆绿植: three thin canes, 1.9 m tall, in a pot of raw clay that one hand can pick up.
// +Z faces the viewer; the origin is where the pot's axis meets the table.
//
// Everything above the soil moves:
//   Cane    a bending rod of 64 points, clamped in the soil. A fist draws the three together.
//   Piece   a twig on its cane or a leaf on its twig: a stiff line that swings about its foot
//   Pinched the one leaf between two fingers: its stalk runs from the twig to wherever they go
//   Tuft    the leaves of a twig as one soft body, for a hand that strokes them
// Their poses go to the graphics card in one small picture, `pose`, and the shaders bend the meshes
// of tools/export/plant.py by it. All of it is still about a second after the hand and the pot are.
import * as T from '../../vendor/three/three.module.js';
import { bvhOf } from '../bvh.js';
import { WRAP, pinchAt, wrapAt } from '../grips.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';

const { clamp, smoothstep } = T.MathUtils;
const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);

const STEPS = 64, TICK = 1 / 240;                // points per cane; seconds per step of the rods
const SETTLE = 1.8;                              // seconds from standstill until nothing moves any more
const CAPS = 20;                                 // 16 finger links, 2 for the palm, forearm and cuff
const FIST = [.374, .410, .446];                 // heights where a fist holds the canes together

// ---------------------------------------------------------------- shapes in the shader

const WIDE = 256, PIECES = STEPS * 3 * 3;        // texels per row; where the twigs and leaves begin
const BEND = `
  uniform highp sampler2D pose; uniform vec3 soil;
  uniform vec4 capA[ ${CAPS} ]; uniform vec3 capB[ ${CAPS} ];
  vec4 cell(int i) { return texelFetch(pose, ivec2(i & ${WIDE - 1}, i / ${WIDE}), 0); }
  vec3 spin(vec4 q, vec3 v) { return v + 2. * cross(q.xyz, cross(q.xyz, v) + q.w * v); }
  vec3 turn(vec3 v, vec3 r) {
    float a = length(r); if (a < 1e-5) return v;
    r /= a; return v * cos(a) + cross(r, v) * sin(a) + r * dot(r, v) * (1. - cos(a));
  }
  // What is left between the foliage and the hand after the springs have given way.
  vec3 clearOfHand(vec3 p) {
    for (int i = 0; i < ${CAPS}; i++) {
      float r = capA[ i ].w;
      vec3 d = capB[ i ] - capA[ i ].xyz, e = p - capA[ i ].xyz;
      e -= d * clamp(dot(e, d) / max(dot(d, d), 1e-8), 0., 1.);
      float l = length(e);
      if (l < r) p += e * ((r - l) / max(l, 1e-5));
    }
    return p;
  }
  // \`far\` runs from 0 at the foot of a twig or leaf to 1 at its tip.
  vec3 pieceAt(int k, float far, vec3 p, inout vec3 n) {
    k = ${PIECES} + 4 * k;
    vec4 foot = cell(k), now = cell(k + 1), q = cell(k + 2); vec3 bow = cell(k + 3).xyz * far;
    n = spin(q, turn(n, bow));
    p = now.xyz + spin(q, turn(p - foot.xyz, bow));
    return foot.w > .5 ? clearOfHand(p) : p;
  }
  vec3 caneAt(int k, float far, vec3 p, inout vec3 n) {
    float f = clamp((far - soil[ k ]) / (1. - soil[ k ]), 0., 1.) * ${STEPS - 1}.;
    int i = 3 * (k * ${STEPS} + int(min(f, ${STEPS - 2}.))); f -= min(floor(f), ${STEPS - 2}.);
    vec4 q = normalize(mix(cell(i + 2), cell(i + 5), f));
    n = spin(q, n);
    return mix(cell(i + 1).xyz, cell(i + 4).xyz, f) + spin(q, p - mix(cell(i).xyz, cell(i + 3).xyz, f));
  }`;
// Tilt a normal by the slope of a height in metres.
const DENT = `
  vec3 dent(vec3 n, vec3 at, float h) {
    vec3 a = dFdx(at), b = dFdy(at), u = cross(b, n), v = cross(n, a); float d = dot(a, u);
    return normalize(abs(d) * n - sign(d) * (dFdx(h) * u + dFdy(h) * v));
  }`;
// Three octaves, each turned against the one before, so that no grid shows.
const MIST = `
  float mist(vec3 p) {
    const mat3 m = mat3(0., .8, .6, -.8, .36, -.48, -.6, -.48, .64);
    float s = .5 * cloud(p); p = m * p * 2.03 + 7.1; s += .3 * cloud(p); p = m * p * 2.01 + 3.7;
    return s + .2 * cloud(p);
  }`;
// The four pixels of a block share what each found with its own few shadow samples: a quarter of the grain at no cost.
const EVEN = '\nfloat even(float x) { vec2 s = floor(mod(gl_FragCoord.xy, 2.)) - .5; x -= s.x * dFdx(x); return x - s.y * dFdy(x); }\n';
const swap = (s, a, b) => { if (!s.includes(a)) throw new Error(`plant: the shader has no ${a}`); return s.replace(a, b); };
const edit = (s, pairs) => pairs.reduce((text, [a, b]) => swap(text, a, b), s);

const bark = uniforms => hook('plant-bark', s => {
  Object.assign(s.uniforms, uniforms);
  s.vertexShader = `attribute vec2 uv1; varying vec4 vTone; varying vec3 vWay; varying float vUp;${BEND}\n` + edit(s.vertexShader, [
    ['#include <beginnormal_vertex>', `vec3 objectNormal = normal; int limb = int(uv1.x + .5);
      vec3 bent = limb < 3 ? caneAt(limb, uv1.y, position, objectNormal) : pieceAt(limb - 3, uv1.y, position, objectNormal);`],
    ['#include <begin_vertex>', 'vec3 transformed = bent; vTone = color; vUp = limb < 3 ? uv.y * 1000. - 26. : 999.; vWay = vec3(cos(uv.x * 6.2831853), sin(uv.x * 6.2831853), uv.y * 1000.) + vec3(0., 0., 1700. * uv1.x * step(uv1.x, 2.5));'],
  ]);
  s.fragmentShader = `varying vec4 vTone; varying vec3 vWay; varying float vUp;${NOISE}${DENT}\n` + edit(s.fragmentShader, [
    ['#include <color_fragment>', `
      // Millimetres along, and the way round as a point on a circle.
      float joint = vTone.r, bud = vTone.g, dry = vTone.b, age = 1. - vTone.a, px = fwidth(vWay.z);
      vec3 q = vWay; float near = 1. - smoothstep(.25, 1.4, px);
      float fibre = cloud(vec3(q.xy * 7., q.z * .11)), fine = cloud(vec3(q.xy * 19., q.z * .30) + 5.), patchy = cloud(vec3(q.xy * 1.5, q.z * .045) + 31.);
      float crack = smoothstep(.60, .78, fibre) * age;
      vec3 old = mix(vec3(.024, .0140, .0085), vec3(.072, .044, .027), .55 * fibre + .45 * patchy);
      old = mix(old, vec3(.128, .104, .080), .55 * smoothstep(.50, .82, patchy) * smoothstep(.35, .8, fine));   // where the skin has gone grey
      vec3 young = mix(vec3(.044, .034, .015), vec3(.038, .054, .019), smoothstep(.3, .7, patchy)) * (.75 + .5 * fibre);
      vec3 skin = mix(young, old, smoothstep(.10, .75, age + .25 * (patchy - .5)));
      skin *= 1. - .55 * crack;
      // Breathing pores, small slits across the grain, no two columns in step.
      vec2 g = vec2(atan(q.y, q.x) * 3.2, q.z / 4.6); g.y += 9. * grain(vec3(floor(g.x), 1., 7.));
      vec2 c = floor(g); float roll = grain(vec3(c, 3.));
      vec2 o = (g - c - .5 - .5 * (vec2(grain(vec3(c, 5.)), grain(vec3(c, 9.))) - .5)) * vec2(2.1 + 3. * grain(vec3(c, 12.)), 6.8);
      float pore = step(.70, roll) * smoothstep(1., .35, length(o)) * near * (.4 + .6 * grain(vec3(c, 15.)));
      skin = mix(skin, skin * 1.7 + vec3(.040, .031, .022), .75 * pore);
      skin *= 1. - .72 * clamp(joint, 0., 1.);
      skin = mix(skin, vec3(.115, .093, .068), .35 * smoothstep(.12, .4, joint) * smoothstep(.75, .4, joint));   // wax rubbed off below each joint
      skin = mix(skin, vec3(.075, .030, .017) * (.7 + .6 * fine), clamp(bud * 1.3, 0., 1.) * .8);
      vec3 straw = mix(vec3(.052, .034, .021), vec3(.190, .142, .092), cloud(vec3(q.xy * 26., q.z * .05))) * (.75 + .5 * fine) * (1. - .75 * joint);
      vec3 cut = mix(vec3(.235, .172, .110), vec3(.105, .068, .040), smoothstep(.3, .8, fine));
      diffuseColor.rgb = mix(skin, dry > .9 ? cut : straw, smoothstep(.05, .6, dry));
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.030, .0185, .0115) * (.6 + .8 * fine), .85 * smoothstep(24., 7., vUp + 16. * (fine - .5)));   // earth splashed up its foot
      float rough = mix(.50, .80, smoothstep(.1, .8, age)) + .12 * (fibre - .5) - .10 * bud;`],
    ['#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = clamp(mix(rough, .85, dry), .3, 1.);'],
    ['#include <normal_fragment_maps>', 'normal = dent(normal, -vViewPosition, near * (.00016 * fibre * (.35 + .65 * age) + .00007 * fine - .00016 * crack + .00011 * pore));'],
  ]);
});

// Leaves: lit from either side, and light that falls on one face glows through the other.
const foliage = uniforms => hook('plant-leaf', s => {
  Object.assign(s.uniforms, uniforms);
  const C = T.ShaderChunk, lights = C.lights_fragment_begin, at = lights.indexOf('NUM_DIR_LIGHTS > 0');
  const through = lights.slice(0, at) + edit(lights.slice(at), [
    ['still < .5 && dot( geometryNormal, directLight.direction ) < -.12 ? 0. : ', ''],
    ['directLight.color *= lit[ i ];', 'lit[ i ] = mix(even(lit[ i ]), lit[ i ], still); directLight.color *= lit[ i ];'],
    ['RE_Direct( directLight, geometryPosition, geometryNormal, geometryViewDir, geometryClearcoatNormal, material, reflectedLight );', `RE_Direct( directLight, geometryPosition, geometryNormal, geometryViewDir, geometryClearcoatNormal, material, reflectedLight );
      reflectedLight.directDiffuse += directLight.color * max(0., -dot(geometryNormal, directLight.direction)) * RECIPROCAL_PI * glow;`],
  ]);
  s.vertexShader = `attribute vec4 piece; attribute float sky; varying vec4 vLeaf; varying vec3 vSort;${BEND}\n` + edit(s.vertexShader, [
    ['#include <beginnormal_vertex>', 'vec3 objectNormal = normal; vec3 bent = pieceAt(int(piece.x + .5), piece.y, position, objectNormal);'],
    ['#include <begin_vertex>', `vec3 transformed = bent; vLeaf = vec4(piece.zw, sky, piece.y);
      int k = ${PIECES} + 4 * int(piece.x + .5); vSort = vec3(cell(k + 1).w, cell(k + 3).w, piece.x);`],
    // Both faces ask for the shadow from the same place, a little towards the light, or a blade this thin shades itself.
    ['#include <shadowmap_vertex>', edit(C.shadowmap_vertex, [['shadowWorldNormal * directionalLightShadows[ i ].shadowNormalBias',
      '-normalize(vec3(directionalShadowMatrix[ i ][ 0 ][ 2 ], directionalShadowMatrix[ i ][ 1 ][ 2 ], directionalShadowMatrix[ i ][ 2 ][ 2 ])) * (directionalLightShadows[ i ].shadowNormalBias + .0010)']])],
  ]);
  s.fragmentShader = `varying vec4 vLeaf; varying vec3 vSort;${NOISE}${EVEN}` + edit(s.fragmentShader, [
    ['#include <map_fragment>', `
      vec3 pic = texture2D(map, vMapUv).rgb;
      float vein = pic.r, tone = pic.g, mark = pic.b, face = vLeaf.x, seed = fract(vSort.y), dark = step(1., vSort.y), young = vSort.x;
      bool stalk = abs(face) < .25, rim = face > .25 && face < .75;
      float edge = stalk ? 0. : smoothstep(.90, 1., vLeaf.y), other = fract(seed * 7.13);
      // The upper side is waxy and comes in the scene's two greens, the lower one is pale and dull; new leaves are lighter, a few old ones turn.
      float light = clamp(tone * 1.15 + .40 * (seed - .5), 0., 1.);
      vec3 up = mix(mix(vec3(.0115, .0360, .0070), vec3(.0260, .0720, .0135), light), mix(vec3(.0060, .0205, .0055), vec3(.0140, .0410, .0100), light), dark);
      up = mix(up, vec3(.052, .110, .019), .55 * young);
      up = mix(up, mix(vec3(.055, .098, .036), vec3(.080, .142, .038), young), clamp(vein * .50, 0., 1.));
      vec3 low = mix(vec3(.040, .068, .032), vec3(.062, .100, .045), clamp(tone + .3 * (seed - .5), 0., 1.));
      low = mix(low, vec3(.100, .138, .066), vein * .55);
      vec3 base = rim ? mix(up, low, .5) : face > .25 ? up : low;
      base = mix(base, vec3(.050, .070, .030), .4 * edge);
      float sick = smoothstep(.90, 1., other);
      base = mix(base, vec3(.095, .094, .020), .40 * sick * smoothstep(.35, .8, tone) * (1. - .5 * vein));
      base = mix(base, vec3(.080, .046, .022) * (.55 + .9 * tone), clamp(mark * (.45 + .75 * other), 0., 1.));
      if (stalk) base = mix(vec3(.072, .044, .021), mix(vec3(.068, .092, .038), vec3(.088, .128, .044), young), smoothstep(0., .8, vLeaf.y)) * (.85 + .3 * seed);
      diffuseColor.rgb = base;
      vec3 glow = stalk ? vec3(0.) : vec3(.030, .062, .0095) * (.55 + .8 * tone + .6 * young) * (1. - .55 * vein) * (1. - .8 * clamp(mark, 0., 1.));`],
    ['#include <roughnessmap_fragment>', `float roughnessFactor = face > .25 ? .47 + .10 * tone + .14 * vein + .3 * clamp(mark, 0., 1.) - .05 * young : .66 + .08 * tone;
      if (stalk || rim) roughnessFactor = stalk ? .5 : .62;`],
    ['#include <lights_physical_fragment>', '#include <lights_physical_fragment>\nmaterial.clearcoat *= step(.75, face) * (1. - .8 * clamp(mark, 0., 1.));'],     // the wax is on the upper side only
    ['#include <normal_fragment_maps>', `if (!stalk) {
        vec3 mapN = texture2D(normalMap, vNormalMapUv).xyz * 2. - 1.;
        mapN.xy *= normalScale * (face > .25 ? 1. : -1.25);
        normal = normalize(tbn * mapN);
      }`],
    ['#include <lights_fragment_begin>', through],
    ['#include <lights_fragment_end>', `#include <lights_fragment_end>
      reflectedLight.indirectDiffuse += getIBLIrradiance(-geometryNormal) * RECIPROCAL_PI * glow * (1. - still);`],
    ['#include <aomap_fragment>', `{
        float air = mix(pow(clamp(vLeaf.z * 1.15, 0., 1.), 1.2), 1., .8 * still);
        reflectedLight.indirectDiffuse *= air; reflectedLight.indirectSpecular *= mix(.35, 1., air);
      }`],
  ]);
});
const shade = uniforms => {
  const make = (key, code) => {
    const m = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, side: T.DoubleSide });
    m.customProgramCacheKey = () => key;
    m.onBeforeCompile = s => { Object.assign(s.uniforms, uniforms); s.vertexShader = `${code[0]}${BEND}\n` + swap(s.vertexShader, '#include <begin_vertex>', `vec3 n = vec3(0., 1., 0.), transformed = ${code[1]};`); };
    return m;
  };
  return {
    Canes: make('plant-bark-depth', ['attribute vec2 uv1;', 'uv1.x < 2.5 ? caneAt(int(uv1.x + .5), uv1.y, position, n) : pieceAt(int(uv1.x + .5) - 3, uv1.y, position, n)']),
    Blade: make('plant-leaf-depth', ['attribute vec4 piece;', 'pieceAt(int(piece.x + .5), piece.y, position, n)']),
  };
};

const IN_MM = 'varying vec3 vMm;\n', KEEP_MM = ['#include <begin_vertex>', '#include <begin_vertex>\nvMm = position * 1000.;'];

// Raw clay that has been watered for years: pinholes, grit, a damp foot, tide marks and a bloom of lime.
const clay = hook('plant-clay', s => {
  s.vertexShader = IN_MM + edit(s.vertexShader, [KEEP_MM]);
  s.fragmentShader = `${IN_MM}${NOISE}${MIST}${DENT}
    // The stain of water that once ran down over the lip, at angle \`at\` to height \`low\`.
    float trail(vec3 q, float r, float at, float wide, float low) {
      float a = atan(q.z, q.x) - at; a -= 6.2831853 * floor(a / 6.2831853 + .5);
      float s = abs(r * a + 9. * (cloud(vec3(q.y * .028, at, 1.)) - .5)) / (wide * (.5 + cloud(vec3(q.y * .06, at, 8.))));
      return exp(-s * s) * smoothstep(low - 30., low + 70., q.y);
    }\n` + edit(s.fragmentShader, [
    ['#include <color_fragment>', `
      vec3 q = vMm; float r = length(q.xz), px = length(fwidth(q)) * .7, close = 1. - smoothstep(.25, 1.1, px);
      vec2 way = q.xz / max(r, 1e-3);
      float inside = smoothstep(.5, -.5, dot(normalize(q.xz), normalize(cross(dFdx(q), dFdy(q)).xz + 1e-6)) * (gl_FrontFacing ? 1. : -1.) ) * step(20., q.y) * step(r, 114.);
      float broad = mist(q * .016 + 3.), mid_ = mist(q * .06 + 11.), small = mist(q * .34), fine = cloud(q * 2.6 + 7.);
      vec3 tone = mix(vec3(.276, .247, .205), vec3(.392, .357, .302), smoothstep(.22, .78, .45 * broad + .27 * mid_ + .28 * small));
      tone = mix(tone, vec3(.372, .292, .222), .30 * smoothstep(.48, .75, mist(q * vec3(.013, .021, .013) + 40.)));      // a warmer flash from the kiln
      tone *= .88 + .24 * mix(.5, fine, close);
      // Grit in the clay: dark and pale grains.
      vec3 c = floor(q / 1.7); float pick = grain(c), size = .08 + .24 * grain(c + 7.);
      float bit = (1. - smoothstep(size - .5 * px, size + px, length(q - (c + .25 + .5 * vec3(grain(c + 3.), grain(c + 11.), grain(c + 19.))) * 1.7))) * step(.66, pick) * min(1., .5 / px);
      tone = mix(tone, pick > .86 ? vec3(.42, .385, .33) : vec3(.105, .080, .060), bit * .65);
      // Pinholes.
      c = floor(q / 2.9 + 50.); size = .10 + .26 * grain(c + 5.);
      float hole = (1. - smoothstep(size * .6, size + .5 * px, length(q - (c - 50. + .2 + .6 * vec3(grain(c + 1.), grain(c + 13.), grain(c + 23.))) * 2.9))) * step(.60, grain(c + 29.)) * min(1., .4 / px);
      tone *= 1. - .55 * hole;
      // Damp creeps up from the foot and leaves a rim of salts where it dries, crisp above and fading below.
      float edge0 = 44. + 46. * (mist(vec3(way * 1.1, 2.)) - .5) + 9. * (mist(vec3(way * 5., q.y * .03)) - .5), edge1 = 104. + 70. * (mist(vec3(way * .9, 8.)) - .5) + 8. * (mist(vec3(way * 6., 1.)) - .5);
      float damp = smoothstep(edge0 + 6., edge0 - 22., q.y), y0 = q.y - edge0, y1 = q.y - edge1;
      vec3 stray = vec3(way + .5 * vec2(mid_ - .5, small - .5), q.y * .006);
      float salt = .62 * exp(-pow(y0 / (y0 > 0. ? 2.6 : 11.), 2.)) * smoothstep(.36, .62, mist(stray * 3.1 + 21.)) + .34 * exp(-pow(y1 / (y1 > 0. ? 2.2 : 15.), 2.)) * smoothstep(.46, .66, mist(stray * 2.3 + 33.));
      // Lime that came through by itself, in clouds, mostly low down and under the lip.
      salt += .62 * smoothstep(.50, .70, mist(q * .026 + 90.)) * (.30 + .70 * max(smoothstep(110., 40., q.y), smoothstep(196., 236., q.y)));
      float run = min(1., trail(q, r, 1.12, 11., 96.) + trail(q, r, 2.45, 7., 130.) + trail(q, r, -.35, 9., 70.) + trail(q, r, 4.3, 12., 40.)) * (.45 + .8 * small);
      salt *= (1. - .7 * run) * smoothstep(.18, .70, .62 * small + .38 * mix(.5, fine, close)) * (1. - inside);
      tone *= (1. - .27 * damp) * (1. - .15 * run);
      tone = mix(tone, vec3(.585, .565, .525), clamp(salt, 0., .72));
      tone = mix(tone, vec3(.125, .138, .075) * (.6 + .8 * small), .34 * smoothstep(30., 3., q.y + 30. * (mid_ - .5)) * smoothstep(.42, .62, mist(q * .11 + 60.)));   // a breath of green at the foot
      tone = mix(tone, vec3(.052, .034, .022) * (.6 + .8 * fine), inside * smoothstep(240., 224., q.y + 12. * (small - .5)) * .85);                     // splashed with soil inside
      tone = mix(tone, vec3(.455, .418, .360), .35 * smoothstep(245.2, 248., q.y) * smoothstep(.40, .62, small));                                        // rubbed at the lip
      if (q.y < 5.) tone = mix(tone, vec3(.29, .26, .215) * (.7 + .5 * small), .6);
      diffuseColor.rgb = tone;
      float rings = sin(q.y * .57 + 7. * mist(vec3(way * .7, q.y * .011)));`],
    ['#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = clamp(.88 - .18 * damp + .08 * salt - .10 * (small - .5), .5, 1.);'],
    ['#include <normal_fragment_maps>', `normal = dent(normal, -vViewPosition, .000075 * rings * (.3 + .9 * mid_) + .00034 * mid_ + .00015 * small + .000045 * fine * close - .00018 * hole * close + .00005 * bit * close + .00004 * salt * fine * close);`],
  ]);
});

const earth = hook('plant-earth', s => {
  s.vertexShader = IN_MM + edit(s.vertexShader, [KEEP_MM]);
  s.fragmentShader = `${IN_MM}${NOISE}${DENT}\n` + edit(s.fragmentShader, [
    ['#include <color_fragment>', `
      vec3 q = vMm; float px = length(fwidth(q)) * .7, close = 1. - smoothstep(.3, 1.4, px);
      float a = cloud(q * .09 + 2.), b = cloud(q * .34), c = cloud(q * 1.05 + 9.), d = cloud(q * 2.9 + 4.);
      float lump = .45 * b + .35 * c + .20 * d;
      vec3 tone = mix(vec3(.013, .0075, .0045), vec3(.062, .036, .020), smoothstep(.25, .8, lump + .35 * (a - .5)));
      tone = mix(tone, vec3(.115, .082, .052), .55 * smoothstep(.62, .85, a) * smoothstep(.45, .7, c));            // dried crust
      vec3 k = floor(q / 2.2); float size = .16 + .30 * grain(k + 5.);
      float white = step(.955, grain(k)) * (1. - smoothstep(size, size + px, length((q - (k + .3 + .4 * vec3(grain(k + 3.), .5, grain(k + 9.))) * 2.2) * vec3(1., .3, 1.)))) * min(1., .6 / px);
      tone = mix(tone, vec3(.34, .32, .28), white * .8);
      float bits = step(.80, grain(floor(vec3(q.xz * mat2(.8, .6, -.6, .8), 3.) * vec3(.22, .9, 1.)))) * smoothstep(.55, .75, d);
      tone = mix(tone, vec3(.15, .088, .045), .6 * bits * close);
      diffuseColor.rgb = tone * (.55 + .75 * smoothstep(.15, .6, lump));`],
    ['#include <normal_fragment_maps>', 'normal = dent(normal, -vViewPosition, .0011 * b + .00075 * c * close + .0003 * d * close);'],
  ]);
});
const grit = hook('plant-grit', s => {
  s.vertexShader = IN_MM + edit(s.vertexShader, [KEEP_MM]);
  s.fragmentShader = `${IN_MM}${NOISE}${DENT}\n` + edit(s.fragmentShader, [
    ['#include <color_fragment>', `#include <color_fragment>
      vec3 q = vMm; float px = length(fwidth(q)) * .7, a = cloud(q * .55), b = cloud(q * 1.7 + 3.), c = cloud(q * 5. + 8.);
      diffuseColor.rgb *= (.62 + .5 * a + .28 * b) * (.86 + .28 * c) / (1. + 1.3 * diffuseColor.g);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.045, .027, .016), .55 * smoothstep(.55, .8, a) * smoothstep(.3, .6, b));`],
    ['#include <normal_fragment_maps>', 'normal = dent(normal, -vViewPosition, (1. - smoothstep(.2, .9, px)) * (.00030 * b + .00010 * c));'],
  ]);
});

// ---------------------------------------------------------------- springs

const ta = v3(), tb = v3(), tc = v3(), td = v3(), qa = new T.Quaternion();
/** Turn v about the direction of r by its length times k. */
const turned = (v, r, k = 1) => { const a = r.length() * k; return a < 1e-6 ? v : v.applyAxisAngle(td.copy(r).normalize(), a); };
/** The turn that takes direction a to direction b, as an axis times an angle. */
const between = (a, b, out) => { out.crossVectors(a, b); const s = out.length(), c = a.dot(b); return s < 1e-9 ? out.set(0, 0, 0) : out.multiplyScalar(Math.atan2(s, c) / s); };
/** Distance from p to the line between a and b; n receives the way out. */
function gapTo(p, a, b, n) {
  const dx = b.x - a.x, dy = b.y - a.y, dz = b.z - a.z, dd = dx * dx + dy * dy + dz * dz || 1e-12;
  const t = clamp(((p.x - a.x) * dx + (p.y - a.y) * dy + (p.z - a.z) * dz) / dd, 0, 1);
  n.set(p.x - a.x - dx * t, p.y - a.y - dy * t, p.z - a.z - dz * t);
  const l = n.length();
  n.multiplyScalar(1 / Math.max(l, 1e-9));
  return l;
}
function invert(a, n) {
  const m = Float64Array.from(a), out = new Float64Array(n * n);
  for (let i = 0; i < n; i++) out[i * n + i] = 1;
  for (let i = 0; i < n; i++) {
    const p = 1 / m[i * n + i];                  // positive definite: no pivoting needed
    for (let k = 0; k < n; k++) { m[i * n + k] *= p; out[i * n + k] *= p; }
    for (let j = 0; j < n; j++) {
      const f = j === i ? 0 : m[j * n + i];
      if (f) for (let k = 0; k < n; k++) { m[j * n + k] -= f * m[i * n + k]; out[j * n + k] -= f * out[i * n + k]; }
    }
  }
  return out;
}

/**
 * A cane: how far each of its points is off its place, stepped implicitly so that it never blows up.
 * Only sideways, along x and z: it does not stretch, so its points come down by themselves as it bends.
 */
class Cane {
  constructor(points, radii, hz, loads) {
    const n = this.n = STEPS - 1, h = this.h = points[1].distanceTo(points[0]);
    this.rest = points; this.r = radii;
    this.p = this.rest.map(p => p.clone()); this.q = points.map(() => new T.Quaternion());
    this.way = this.rest.map((_, i, a) => a[Math.min(i + 1, n)].clone().sub(a[Math.max(i - 1, 0)]).normalize());
    this.len = this.rest.slice(1).map((p, i) => p.distanceTo(this.rest[i]));
    // Mass of the wood and of what grows on it, stiffness from the bending of neighbouring points.
    const M = this.m = new Float64Array(n), K = new Float64Array(n * n), add = (i, w, terms) => { for (const [a, x] of terms) for (const [b, y] of terms) if (a > 0 && b > 0) K[(a - 1) * n + b - 1] += w * x * y; };
    for (let i = 1; i <= n; i++) M[i - 1] = 900 * Math.PI * this.r[i] ** 2 * h * (i === n ? .5 : 1);
    for (const { f, mass } of loads) { const i = Math.min(Math.floor(f), n - 1), u = f - i; if (i > 0) M[i - 1] += mass * (1 - u); M[i] += mass * u; }
    for (let i = 0; i < n; i++) add(i, (this.r[i] / this.r[0]) ** 3 * (i ? 1 : .5), i ? [[i - 1, 1], [i, -2], [i + 1, 1]] : [[1, 2]]);
    // Scale it so that the slowest swing has the wanted rate.
    const G = invert(K, n), x = new Float64Array(n).fill(1), y = new Float64Array(n), soft = Float64Array.from({ length: n }, (_, i) => G[i * n + i]);
    let low = 1;
    for (let k = 0; k < 30; k++) { this.#mul(G, x.map((a, i) => a * M[i]), y); low = Math.hypot(...y); for (let i = 0; i < n; i++) x[i] = y[i] / low; }
    const scale = (2 * Math.PI * hz) ** 2 * low;
    for (let i = 0; i < n * n; i++) K[i] *= scale;
    this.K = K;
    this.firm = soft.map(g => scale / g);        // newtons per metre at each point
    const A = K.map(k => k * (TICK * TICK + TICK * .004));
    for (let i = 0; i < n; i++) A[i * n + i] += M[i] * (1 + TICK * .55);
    this.G = invert(A, n);
    const pair = () => [new Float64Array(n), new Float64Array(n)];
    this.x = pair(); this.v = pair(); this.f = pair(); this.load = pair(); this.tmp = new Float64Array(n);
    this.pins = null; this.touch = [];
    this.calm = 2 * 2 * Math.PI * hz;
  }
  #mul(A, x, out) { const { n } = this; for (let i = 0, k = 0; i < n; i++) { let s = 0; for (let j = 0; j < n; j++) s += A[k++] * x[j]; out[i] = s; } }
  /** Push point i by the momentum `j` along axis c. */
  #kick(i, c, j) { const { n, G } = this, v = this.v[c]; for (let k = 0; k < n; k++) v[k] += G[k * n + i] * j; }

  /** Where a set of points must go. The three equations for them are solved together. */
  hold(list) {
    const { n, G } = this;
    this.pins = list && { list, W: invert(Float64Array.from({ length: list.length ** 2 }, (_, k) => G[(list[Math.floor(k / list.length)].i - 1) * n + list[k % list.length].i - 1]), list.length) };
  }
  /** Until the next frame something pushes point i along `way` to cover `gap` metres, but no harder than would hold it `most` metres off its place. */
  shove(i, way, gap, most) {
    const flat = Math.hypot(way.x, way.z);
    if (flat > .15) this.touch.push({ j: i - 1, x: way.x / flat, z: way.z / flat, speed: Math.min(gap / flat * 18, .8), most: most * this.firm[i - 1] * TICK, given: 0 });
  }
  /** One tick. `load` and `f` are the forces on the points, `grip` the share of the way to the pins covered, `hush` extra damping. */
  step(grip, hush) {
    const { n, m, x, v, f, load, tmp, pins, touch } = this, less = Math.exp(-TICK * hush * this.calm);
    for (let c = 0; c < 2; c++) {
      this.#mul(this.K, x[c], tmp);
      for (let i = 0; i < n; i++) tmp[i] = m[i] * v[c][i] * less + TICK * (load[c][i] + f[c][i] - tmp[i]);
      this.#mul(this.G, tmp, v[c]);
      if (pins && grip > 0) {
        const k = pins.list.length, axis = c ? 'z' : 'x', miss = pins.list.map(p => (p.to[axis] - this.rest[p.i][axis] - x[c][p.i - 1]) * grip / TICK - v[c][p.i - 1]);
        for (let a = 0; a < k; a++) { let s = 0; for (let b = 0; b < k; b++) s += pins.W[a * k + b] * miss[b]; this.#kick(pins.list[a].i - 1, c, s); }
      }
    }
    // Pushes add up over the rounds and never pull. Their limit keeps two fingers on either side from wringing the cane.
    for (const t of touch) t.given = 0;
    for (let k = 0; k < 3; k++) for (const t of touch) {
      const { j } = t, all = clamp(t.given + (t.speed - v[0][j] * t.x - v[1][j] * t.z) / this.G[j * n + j], 0, t.most), more = all - t.given;
      if (more) { this.#kick(j, 0, more * t.x); this.#kick(j, 1, more * t.z); }
      t.given = all;
    }
    for (let c = 0; c < 2; c++) for (let i = 0; i < n; i++) x[c][i] += TICK * v[c][i];
  }
  /** Back to how it grew. */
  reset() { this.hold(null); for (const s of [...this.x, ...this.v]) s.fill(0); this.shape(); }
  /** Points and frames from the offsets, every stretch as long as it was. Returns how far the farthest moved. */
  shape() {
    const { n, rest, p, q, x, way, len } = this;
    let moved = 0;
    const off = (i, out) => i ? out.set(rest[i].x + x[0][i - 1], rest[i].y, rest[i].z + x[1][i - 1]) : out.copy(rest[0]);
    off(0, ta);
    for (let i = 1; i <= n; i++) {
      off(i, tb); tc.copy(tb).sub(ta).setLength(len[i - 1]).add(p[i - 1]);
      moved = Math.max(moved, tc.distanceTo(p[i]));
      p[i].copy(tc); ta.copy(tb);
    }
    for (let i = 0; i <= n; i++) q[i].setFromUnitVectors(way[i], tc.copy(p[Math.min(i + 1, n)]).sub(p[Math.max(i - 1, 0)]).normalize());
    return moved;
  }
  /** Position and turn at point number f, and where that was at rest. */
  at(f, p, q, rest) {
    const i = clamp(Math.floor(f), 0, this.n - 1), u = f - i;
    p.copy(this.p[i]).lerp(this.p[i + 1], u);
    q.copy(this.q[i]).slerp(this.q[i + 1], u);
    rest?.copy(this.rest[i]).lerp(this.rest[i + 1], u);
  }
}

/** A twig or a leaf. `foot`, `q` is the frame it grows from; `bow` how far it is bent, in that frame. */
class Piece {
  constructor(foot, tip, hz, damp, flat = null) {
    Object.assign(this, { foot0: foot.clone(), tip0: tip.clone(), arm: tip.clone().sub(foot), w: 2 * Math.PI * hz, damp, flat });
    this.L = this.arm.length(); this.dir = this.arm.clone().divideScalar(this.L);
    this.foot = foot.clone(); this.q = new T.Quaternion(); this.tip = tip.clone(); this.v = v3(); this.bow = v3();
    this.goal = tip.clone(); this.was = tip.clone(); this.push = v3(); this.near = false;
    this.side = flat ? v3().crossVectors(flat, this.dir).normalize() : null;
  }
  /** Call once the frame is set: where the tip would be if nothing disturbed it. */
  aim() { this.was.copy(this.goal); this.goal.copy(this.arm).applyQuaternion(this.q).add(this.foot); }
  /** One of `n` steps of a frame. */
  step(pull, h, u, hush) {
    const { v, w, tip, L } = this;
    tb.lerpVectors(this.was, this.goal, u).sub(tip);
    const k = w * w * (1 + 4 * tb.lengthSq() / (L * L));      // the further it bends the stiffer it gets
    v.addScaledVector(tb, k * h).addScaledVector(pull, h);
    // Sideways a blade is stiffer than up and down.
    if (this.side) { tc.copy(this.side).applyQuaternion(this.q); v.addScaledVector(tc, 1.6 * k * h * tb.dot(tc)); }
    v.multiplyScalar(1 / (1 + 2 * h * w * (this.damp + (1 - this.damp) * hush)));
    tb.copy(tip);
    tip.addScaledVector(v, h).sub(this.foot).setLength(L).add(this.foot);
    v.copy(tip).sub(tb).divideScalar(h);
  }
  /** Bend as a turn in the frame of the foot. */
  shape() {
    tb.copy(this.tip).sub(this.foot).divideScalar(this.L).applyQuaternion(qa.copy(this.q).conjugate());
    return between(this.dir, tb, this.bow);
  }
  /** Where a point of the resting plant is now; `far` is how far along it lies. */
  place(p0, far, out) { return turned(out.copy(p0).sub(this.foot0), this.bow, far).applyQuaternion(this.q).add(this.foot); }
}

// ---------------------------------------------------------------- the hand, seen by the plant

// What the shared capsule list leaves out: the forearm in its own link's frame, the cuff in the palm's.
const ARM = { a: [-.03, 0, 0], b: [-.15, 0, 0], r: .05 }, CUFF = { a: [-.03, 0, 0], b: [.02, 0, 0], r: .036 };

class Reach {
  constructor() {
    const list = f => Array.from({ length: CAPS }, f);
    this.a = list(() => v3(0, 9, 0)); this.b = list(() => v3(0, 9, 0)); this.r = new Float32Array(CAPS); this.felt = new Float32Array(CAPS);
    this.uniforms = { capA: { value: list(() => new T.Vector4(0, 9, 0, 0)) }, capB: { value: list(() => v3(0, 9, 0)) } };
    this.mid = v3(0, 9, 0); this.size = 0;
  }
  /** Returns how far the hand moved relative to the plant. */
  update(play, inv) {
    const a = v3(), b = v3(), box = new T.Box3(), arm = play.hand.joints[0].node.parent.matrixWorld;      // the forearm turns against the palm at the wrist
    let moved = 0, i = 0;
    const put = r => {
      a.applyMatrix4(inv); b.applyMatrix4(inv);
      moved = Math.max(moved, a.distanceTo(this.a[i]), b.distanceTo(this.b[i]));
      this.a[i].copy(a); this.b[i].copy(b); this.r[i] = r;
      this.uniforms.capA.value[i].set(a.x, a.y, a.z, r); this.uniforms.capB.value[i].copy(b);
      box.expandByPoint(a); box.expandByPoint(b);
      i++;
    };
    for (const c of play.capsules) { a.copy(c.A); b.copy(c.B); put(c.r + .0006); }
    a.set(...ARM.a).applyMatrix4(arm); b.set(...ARM.b).applyMatrix4(arm); put(ARM.r);
    a.set(...CUFF.a).applyMatrix4(play.palm); b.set(...CUFF.b).applyMatrix4(play.palm); put(CUFF.r);
    box.getCenter(this.mid); this.size = box.getSize(a).length() / 2 + .05;
    return moved;
  }
  /** The parts of the hand within `room` of a ball. */
  close(p, room, out) {
    out.length = 0;
    if (p.distanceTo(this.mid) < this.size + room) for (let i = 0; i < CAPS; i++) if (gapTo(p, this.a[i], this.b[i], tb) < this.r[i] + room) out.push(i);
    return out;
  }
  /** Leaves give way instead of stopping a finger, so the fingers that brush against them are named here. */
  tell(play) {
    if (play.mode !== 'touch' || !(play.stroking > .5)) return;
    play.capsules.forEach((c, i) => {
      if (this.felt[i] < .3 || c.finger === 'palm' && play.contacts.length || play.contacts.some(o => o.link === c.link)) return;
      play.contacts.push({ finger: c.finger, link: c.link });
    });
  }
}

/**
 * The leaves of one twig as the hand meets them. They fill the box of half size `half` round `mid`; the palm
 * comes to rest on an egg inside it, so that it lies among the leaves and not on top of their tips.
 */
class Tuft {
  constructor(mid, half) {
    Object.assign(this, { mid, half, egg: v3(Math.max(half.x - .032, .018), Math.max(half.y - .012, .007), Math.max(half.z - .032, .018)) });
  }
  /** One of the solids that contact.js closes the fingers on. */
  distance(x, y, z) {
    const { mid, egg } = this, a = (x - mid.x) / egg.x, b = (y - mid.y) / egg.y, c = (z - mid.z) / egg.z, k = Math.hypot(a, b, c);
    const nx = a / egg.x, ny = b / egg.y, nz = c / egg.z, l = Math.hypot(nx, ny, nz) || 1e-9, d = k * (k - 1) / l;
    this.nx = nx / l; this.ny = ny / l; this.nz = nz / l;
    this.x = x - this.nx * d; this.y = y - this.ny * d; this.z = z - this.nz * d;
    return d;
  }
  /** How far along the line of sight from o along d the hand should go: to the egg or, past its edge, to where the line comes closest to it. */
  sight(o, d) {
    const p = ta.copy(o).sub(this.mid).divide(this.egg), w = tb.copy(d).divide(this.egg), dd = w.lengthSq(), s = -p.dot(w) / dd, k = p.addScaledVector(w, s).lengthSq();
    if (k < 1) return s - Math.sqrt((1 - k) / dd);
    return p.copy(o).addScaledVector(d, s).sub(this.mid).divide(this.half).lengthSq() < 1.35 ? s : Infinity;
  }
}

// ---------------------------------------------------------------- the pinched leaf

/** The leaf between two fingers. Its free part is a curve of fixed length from the twig to the fingers, its outer part goes with them. */
class Pinched {
  constructor(mesh, piece, [base, count], at) {
    const { position: P, normal: N, piece: A } = mesh.geometry.attributes, grid = mesh.userData.grid[1], [n, m] = grid, get = i => v3().fromBufferAttribute(P, base + i), mean = list => list.reduce((s, p) => s.add(p), v3()).divideScalar(list.length);
    Object.assign(this, { P, N, piece, base, count, grid, k: 0 });
    // Stations along stalk and midrib: how far along, middle, and which way the blade spreads.
    const list = [], tube = 2 * n * m + 4 * n, across = get(m * 5 + m - 1).sub(get(m * 5)).normalize();
    for (let i = tube; i < count && A.getY(base + i) < A.getY(base) - .01; i += TUBE) list.push({ far: A.getY(base + i), p: mean(Array.from({ length: TUBE }, (_, k) => get(i + k))), y: across.clone() });
    for (let r = 0; r < n; r++) list.push({ far: A.getY(base + r * m), p: get(r * m + (m >> 1)).add(get(n * m + r * m + (m >> 1))).multiplyScalar(.5), y: r && r < n - 1 ? get(r * m + m - 1).sub(get(r * m)).normalize() : across.clone() });
    list.forEach((a, i) => { a.l = i ? list[i - 1].l + a.p.distanceTo(list[i - 1].p) : 0; a.t = v3().subVectors(list[Math.min(i + 1, list.length - 1)].p, list[Math.max(i - 1, 0)].p).normalize(); });
    this.list = list;
    const grip = list.reduce((a, b) => (b.p.distanceTo(at) < a.p.distanceTo(at) ? b : a)).l;
    this.grip = grip;
    this.free = grip - .0085;                    // from here on the pads hold it
    // Every vertex by its place along and its offset there. Between the pads the blade is pressed flat.
    this.v = Array.from({ length: count }, (_, i) => {
      const s = this.#station(A.getY(base + i)), o = get(i).sub(s.p), nor = v3().fromBufferAttribute(N, base + i), flat = .92 * smoothstep(s.l, grip - .018, grip - .005) * (1 - .7 * smoothstep(s.l, grip + .009, grip + .024));
      const face = i < tube ? (A.getZ(base + i) > .9 || A.getZ(base + i) > 0 && !((i - 2 * n * m) & 1) ? 1 : -1) : 0, up = o.dot(s.n);
      return {
        l: s.l, far: A.getY(base + i), rest: get(i), nor0: nor,
        o: v3(o.dot(s.t), o.dot(s.y), face ? up + (face * .0002 - up) * flat : up), nor: v3(nor.dot(s.t) * (1 - flat), nor.dot(s.y) * (1 - (face ? flat : 0)), nor.dot(s.n)).normalize(),
      };
    });
    this.m = new T.Matrix4(); this.start = v3(); this.way = v3(); this.short = 0; this.line = Array.from({ length: 25 }, () => ({ p: v3(), t: v3(), l: 0 }));
    this.end = this.#at(this.free); this.mid = this.#at(grip);
    this.lean0 = this.#lean(piece.foot0);
  }
  #mix(i, u) {
    const a = this.list[i], b = this.list[i + 1], t = a.t.clone().lerp(b.t, u).normalize(), y = a.y.clone().lerp(b.y, u);
    y.addScaledVector(t, -y.dot(t)).normalize();
    return { p: a.p.clone().lerp(b.p, u), l: a.l + (b.l - a.l) * u, t, y, n: v3().crossVectors(t, y) };
  }
  #station(far) { const { list } = this; let i = 0; while (i < list.length - 2 && list[i + 1].far < far) i++; return this.#mix(i, clamp((far - list[i].far) / (list[i + 1].far - list[i].far), 0, 1)); }
  #at(l) { const { list } = this; let i = 0; while (i < list.length - 2 && list[i + 1].l < l) i++; return this.#mix(i, clamp((l - list[i].l) / (list[i + 1].l - list[i].l), 0, 1)); }

  // The angle, in the plane of the pads, between the blade there and a pull towards `foot`.
  #lean(foot) { const { p, t, n } = this.mid; tb.copy(p).sub(foot); return Math.atan2(tc.crossVectors(t, tb).dot(n), t.dot(tb)); }
  /** Where the fingers have taken their part of the leaf, as a matrix in the plant's frame. Between the pads it turns until it lies along the pull. */
  carry(m) {
    const { p, n } = this.mid, foot = ta.copy(this.piece.foot).applyMatrix4(this.m.copy(m).invert());
    qa.setFromAxisAngle(n, this.#lean(foot) - this.lean0);
    this.m.makeRotationFromQuaternion(qa).setPosition(tb.copy(p).sub(tc.copy(p).applyQuaternion(qa))).premultiply(m);
    this.start.copy(this.end.p).applyMatrix4(this.m);
  }

  /** The stretch of blade between the pads as a closed solid of its own. */
  pad() {
    const { list, v, grip, grid: [n, m] } = this, rows = list.slice(-n).flatMap((s, r) => (Math.abs(s.l - grip) < .017 ? [r] : [])), R = rows.length, g = new T.BufferGeometry(), index = [];
    const at = (low, r, c) => (low * R + r) * m + c, quad = (a, b, c, d) => index.push(a, c, b, a, d, c);
    this.carry(ONE);
    const pos = [0, 1].flatMap(low => rows.flatMap(r => Array.from({ length: m }, (_, c) => this.#pressed(v[low * n * m + r * m + c]).toArray()))).flat();
    for (let r = 0; r < R - 1; r++) {
      for (let c = 0; c < m - 1; c++) { quad(at(0, r, c), at(0, r, c + 1), at(0, r + 1, c + 1), at(0, r + 1, c)); quad(at(1, r, c), at(1, r + 1, c), at(1, r + 1, c + 1), at(1, r, c + 1)); }
      quad(at(0, r, 0), at(0, r + 1, 0), at(1, r + 1, 0), at(1, r, 0)); quad(at(0, r, m - 1), at(1, r, m - 1), at(1, r + 1, m - 1), at(0, r + 1, m - 1));
    }
    for (let c = 0; c < m - 1; c++) { quad(at(0, 0, c), at(1, 0, c), at(1, 0, c + 1), at(0, 0, c + 1)); quad(at(0, R - 1, c), at(0, R - 1, c + 1), at(1, R - 1, c + 1), at(1, R - 1, c)); }
    g.setAttribute('position', new T.Float32BufferAttribute(pos, 3)).setIndex(index);
    g.computeVertexNormals();
    return g;
  }
  // A vertex in the part that goes with the fingers.
  #pressed(a) {
    const s = this.#at(a.l), p = s.p;
    p.addScaledVector(s.t, a.o.x).addScaledVector(s.y, a.o.y).addScaledVector(s.n, a.o.z);
    return p.applyMatrix4(this.m);
  }

  // The free part leaves the twig as it grew and runs into the fingers; how far it swings out is set by its length.
  #curve() {
    const { piece, line, free, end, m, start } = this, foot = this.list[0], t0 = foot.t.clone().applyQuaternion(piece.q), t1 = end.t.clone().transformDirection(m), a = piece.foot, p = v3();
    const run = pull => {
      let l = 0;
      for (let i = 0; i < line.length; i++) {
        const u = i / (line.length - 1), w = u * u * (3 - 2 * u);
        p.copy(a).multiplyScalar(1 - w).addScaledVector(start, w).addScaledVector(t0, pull * u * (1 - u) * (1 - u)).addScaledVector(t1, -pull * u * u * (1 - u));
        if (i) l += p.distanceTo(line[i - 1].p);
        line[i].p.copy(p); line[i].l = l;
      }
      return l;
    };
    let lo = .12 * free, hi = 3 * free;
    if (run(lo) < free) for (let i = 0; i < 16; i++) { const mid = (lo + hi) / 2; if (run(mid) < free) lo = mid; else hi = mid; }
    line.forEach((s, i) => s.t.subVectors(line[Math.min(i + 1, line.length - 1)].p, line[Math.max(i - 1, 0)].p).normalize());
    this.y0 = foot.y.clone().applyQuaternion(piece.q); this.y1 = end.y.clone().transformDirection(m);
    return line[line.length - 1].l;
  }
  /** Write the leaf: `k` is the share of the fingers in its shape, the rest is how it hangs by itself. */
  write(k) {
    const { P, N, v, base, piece, line, free } = this, p = v3(), n = v3(), t = v3(), y = v3(), z = v3(), q = v3();
    if (k > 0) {
      const long = this.#curve();
      v.forEach((a, i) => {
        piece.place(a.rest, a.far, p); turned(n.copy(a.nor0), piece.bow, a.far).applyQuaternion(piece.q);
        if (a.l < free) {
          const s = a.l / free * long;
          let j = 0; while (j < line.length - 2 && line[j + 1].l < s) j++;
          const u = clamp((s - line[j].l) / Math.max(line[j + 1].l - line[j].l, 1e-9), 0, 1);
          t.copy(line[j].t).lerp(line[j + 1].t, u).normalize();
          y.copy(this.y0).lerp(this.y1, smoothstep(a.l / free, .1, .9)); y.addScaledVector(t, -y.dot(t)).normalize(); z.crossVectors(t, y);
          q.copy(line[j].p).lerp(line[j + 1].p, u);
        } else { const s = this.#at(a.l); t.copy(s.t).transformDirection(this.m); y.copy(s.y).transformDirection(this.m); z.copy(s.n).transformDirection(this.m); q.copy(s.p).applyMatrix4(this.m); }
        p.lerp(q.addScaledVector(t, a.o.x).addScaledVector(y, a.o.y).addScaledVector(z, a.o.z), k);
        n.lerp(q.copy(t).multiplyScalar(a.nor.x).addScaledVector(y, a.nor.y).addScaledVector(z, a.nor.z), k);
        P.setXYZ(base + i, p.x, p.y, p.z); N.setXYZ(base + i, n.x, n.y, n.z);
      });
    } else if (this.k > 0) v.forEach((a, i) => { P.setXYZ(base + i, a.rest.x, a.rest.y, a.rest.z); N.setXYZ(base + i, a.nor0.x, a.nor0.y, a.nor0.z); });
    else return;
    this.k = k;
    for (const a of [P, N]) { a.clearUpdateRanges(); a.addUpdateRange(3 * base, 3 * this.count); a.needsUpdate = true; }
  }
}

// ---------------------------------------------------------------- the plant

const TUBE = 8;                                  // vertices round the stalk of a finely made leaf
const tableOf = o => Object.fromEntries(Object.entries(o.geometry.attributes).map(([k, a]) => [k[1].toUpperCase(), a]));
const xyz = (a, i) => v3(a.getX(i), a.getY(i), a.getZ(i));

/** One mesh out of the tables: every leaf's own vertices, and the triangles that all of a kind share. */
function leafMesh(mesh, { P: at, T: kind }, faces) {
  const { P, N, T: uv, K } = tableOf(mesh), { reach, count } = mesh.userData, many = faces.userData.count, F = faces.geometry.attributes._p, n = P.count, g = new T.BufferGeometry();
  const tri = Array.from({ length: F.count * 3 }, (_, i) => Math.round(F.getComponent(Math.floor(i / 3), i % 3) * 65535)), first = [0, many[0] * 3];
  const pos = new Float32Array(3 * n), nor = new Float32Array(3 * n), tex = new Float32Array(2 * n), piece = new Float32Array(4 * n), sky = new Float32Array(n), index = [], span = [];
  for (let i = 0; i < n; i++) {
    const k = Math.round(K.getX(i) * 65535);
    pos[3 * i] = at.getX(k) + P.getX(i) * reach; pos[3 * i + 1] = at.getY(k) + P.getY(i) * reach; pos[3 * i + 2] = at.getZ(k) + P.getZ(i) * reach;
    nor[3 * i] = N.getX(i); nor[3 * i + 1] = N.getY(i); nor[3 * i + 2] = N.getZ(i);
    tex[2 * i] = uv.getX(i); tex[2 * i + 1] = uv.getY(i);
    piece.set([TWIGS + k, P.getW(i), N.getW(i), K.getZ(i)], 4 * i); sky[i] = K.getY(i);
  }
  for (let k = 0, base = 0; k < at.count; k++) {
    const fine = kind.getX(k) > .5 ? 1 : 0, a = first[fine];
    for (let i = 0; i < many[fine] * 3; i++) index.push(base + tri[a + i]);
    span.push([base, count[fine]]);
    base += count[fine];
  }
  for (const [name, a, w] of [['position', pos, 3], ['normal', nor, 3], ['uv', tex, 2], ['piece', piece, 4], ['sky', sky, 1]]) g.setAttribute(name, new T.BufferAttribute(a, w));
  g.setIndex(index);
  mesh.geometry = g;
  mesh.material.flatShading = false;
  return span;
}

class Plant {
  constructor({ root }) {
    const take = name => { const o = root.getObjectByName(name); o.removeFromParent(); return o; };
    const rods = take('Rods'), { P } = tableOf(rods), tw = tableOf(take('Twigs')), leaf = tableOf(take('Leaf')), mesh = root.getObjectByName('Blade'), wood = root.getObjectByName('Canes');
    Object.assign(this, { root, mesh, wood, hand: new Reach(), start: rods.userData.start });
    const span = leafMesh(mesh, leaf, take('Faces')), { held, grid } = mesh.userData;
    this.data = new Float32Array(WIDE * 8 * 4);
    this.pose = new T.DataTexture(this.data, WIDE, 8, T.RGBAFormat, T.FloatType);

    const float = (k, t) => (t - this.start[k]) / (1 - this.start[k]) * (STEPS - 1), many = new Array(TWIGS).fill(0);
    for (let i = 0; i < leaf.P.count; i++) many[Math.round(leaf.P.getW(i))]++;
    this.twigs = many.map((n, i) => {
      const cane = Math.round(tw.P.getW(i));
      return Object.assign(new Piece(xyz(tw.P, i), xyz(tw.Q, i), 4.1 - .05 * n, .10), { cane, f: float(cane, tw.Q.getW(i)), mass: .0015 + .00045 * n });
    });
    this.tufts = many.map((_, i) => new Tuft(xyz(tw.R, i), xyz(tw.S, i)));
    this.canes = CANES.map((hz, k) => { const own = Array.from({ length: STEPS }, (_, i) => k * STEPS + i); return new Cane(own.map(i => xyz(P, i)), own.map(i => P.getW(i)), hz, this.twigs.filter(t => t.cane === k)); });
    // Next to every point of a cane, the points of the other two at the same height.
    for (const c of this.canes) c.ties = c.rest.map(({ y }) => this.canes.flatMap(o => { const low = o.rest[0].y, i = Math.round((y - low) / (o.rest[o.n].y - low) * o.n) - 1; return o !== c && i >= 0 && i < o.n ? [[o, i]] : []; }));
    this.leaves = span.map(([base], i) => {
      const [n, m] = grid[leaf.T.getX(i) > .5 ? 1 : 0], c = m >> 1, v = (r, k) => base + Math.round(r * (n - 1)) * m + k, L = leaf.Q.getW(i), seed = leaf.S.getW(i);
      const p = Object.assign(new Piece(xyz(leaf.P, i), xyz(leaf.R, i), 5.8 * Math.sqrt(.066 / L) * (.85 + .3 * seed), .15, xyz(leaf.S, i)), { twig: this.twigs[Math.round(leaf.P.getW(i))], young: leaf.R.getW(i), look: seed * .98 + leaf.T.getY(i) });
      p.along = clamp(p.foot0.distanceTo(p.twig.foot0) / p.twig.L, 0, 1);
      // Points of the blade that feel the hand.
      p.feel = [[.32, c], [.55, c], [.78, c], [1, c], [.45, 0], [.45, m - 1], [.68, 0], [.68, m - 1]].map(([r, k]) => ({ p: xyz(mesh.geometry.attributes.position, v(r, k)), far: mesh.geometry.attributes.piece.getY(v(r, k)) }));
      return p;
    });
    this.pinched = new Pinched(mesh, this.leaves[held], span[held], LEAF);
    this.uniforms = { pose: { value: this.pose }, soil: { value: v3(...this.start) }, ...this.hand.uniforms };
    this.now = { v: v3(), w: v3(), lin: v3(), ang: v3(), world: new T.Matrix4(), rest: 0 };
    this.#write();
    this.#shapes();
  }

  // What a grip closes on: the canes as a fist holds them and the leaf as two fingers do.
  #shapes() {
    const { root, canes, wood } = this, one = this.pinched.pad(), bunch = this.#bunch(), group = new T.Group(), p = v3(), q = new T.Quaternion(), r = v3();
    canes.forEach((c, k) => { c.pinned = bunch[k]; c.hold(bunch[k]); for (let i = 0; i < 900; i++) c.step(.2, 1); c.shape(); });
    this.#frames();
    const { position, uv1 } = wood.geometry.attributes, at = position.clone(), a = v3();
    for (let i = 0; i < at.count; i++) {
      const k = Math.round(uv1.getX(i)), t = uv1.getY(i);
      a.fromBufferAttribute(position, i);
      if (k < 3) { canes[k].at(Math.max(0, (t - this.start[k]) / (1 - this.start[k])) * (STEPS - 1), p, q, r); a.sub(r).applyQuaternion(q).add(p); }
      else { const t = this.twigs[k - 3]; a.sub(t.foot0).applyQuaternion(t.q).add(t.foot); }
      at.setXYZ(i, a.x, a.y, a.z);
    }
    const drawn = new T.BufferGeometry().setAttribute('position', at).setIndex(wood.geometry.index);
    drawn.computeVertexNormals();
    for (const name of ['Pot', 'Soil']) group.add(new T.Mesh(root.getObjectByName(name).geometry));
    group.add(new T.Mesh(drawn), new T.Mesh(one));
    this.bent = bvhOf(group);
    drawn.dispose(); one.dispose();
    for (const c of canes) c.reset();
    this.#frames();
  }
  // Draw the canes together at a few heights until each touches the other two; the thickest goes to the palm.
  #bunch() {
    const pins = this.canes.map(() => []);
    for (const y of FIST) {
      const near = this.canes.map(c => c.rest.reduce((a, p, i) => (Math.abs(p.y - y) < Math.abs(c.rest[a].y - y) ? i : a), 0)), was = this.canes.map((c, k) => c.rest[near[k]].clone().setY(0)), to = was.map(p => p.clone()), d = v3();
      to[0].z -= .012;
      for (let n = 0; n < 200; n++) for (const [a, b] of [[0, 1], [1, 2], [0, 2]]) {
        d.copy(to[b]).sub(to[a]); const l = d.length(), want = this.canes[a].r[near[a]] + this.canes[b].r[near[b]] + .0003;
        d.multiplyScalar((l - want) / l * (l > want ? .06 : .5)); to[a].add(d); to[b].sub(d);
      }
      to.forEach((p, k) => pins[k].push({ i: near[k], to: p.sub(was[k]).add(this.canes[k].rest[near[k]]) }));
    }
    return pins;
  }

  // The pointer meets the leaves of a twig as one body: it would mostly pass between them. A ray that starts
  // close by asks for something else, whether there is room for the arm: there is, for leaves give way.
  #sight(bvh) {
    const ray = bvh.ray.bind(bvh), o = v3(), d = v3(), n = v3();
    bvh.ray = (ox, oy, oz, dx, dy, dz, max) => {
      let best = ray(ox, oy, oz, dx, dy, dz, max);
      if (Math.hypot(ox, oz) < .6) return best;
      o.set(ox, oy, oz); d.set(dx, dy, dz);
      for (const t of this.tufts) {
        const s = t.sight(o, d);
        if (s <= 0 || s >= best) continue;
        best = s; bvh.hit = -1;
        n.copy(o).addScaledVector(d, s); Object.assign(bvh, { x: n.x, y: n.y, z: n.z });
        // The palm lies on them from the front and a little from above, whatever the leaf under the pointer does.
        n.sub(t.mid).divide(t.half).multiplyScalar(.5).sub(d).normalize(); n.y += .35; n.normalize();
        bvh.nx = n.x; bvh.ny = n.y; bvh.nz = n.z;
      }
      return best;
    };
    return bvh;
  }

  /** Frames of twigs and leaves from what they grow on, without moving anything by itself. */
  #frames() {
    const p = v3(), r = v3();
    for (const t of this.twigs) { this.canes[t.cane].at(t.f, p, t.q, r); t.foot.copy(t.foot0).sub(r).applyQuaternion(t.q).add(p); t.aim(); }
    for (const l of this.leaves) this.#root(l);
  }
  #root(l) { const t = l.twig; t.place(l.foot0, l.along, l.foot); l.q.copy(t.q); const a = t.bow.length() * l.along; if (a > 1e-6) l.q.multiply(qa.setFromAxisAngle(td.copy(t.bow).normalize(), a)); l.aim(); }

  #write() {
    const { data } = this, set = (i, v, w) => { data[4 * i] = v.x; data[4 * i + 1] = v.y; data[4 * i + 2] = v.z; data[4 * i + 3] = w; };
    this.canes.forEach((c, k) => { for (let i = 0; i < STEPS; i++) { const j = 3 * (k * STEPS + i); set(j, c.rest[i], 0); set(j + 1, c.p[i], 0); set(j + 2, c.q[i], c.q[i].w); } });
    [...this.twigs, ...this.leaves].forEach((o, k) => {
      const j = PIECES + 4 * k, own = o === this.pinched?.piece && this.pinched.k > 0;      // its vertices are already where they belong
      set(j, o.foot0, o.near && !own ? 1 : 0); set(j + 1, own ? o.foot0 : o.foot, o.young ?? 0); set(j + 2, own ? ZERO : o.q, own ? 1 : o.q.w); set(j + 3, own ? ZERO : o.bow, o.look ?? 0);
    });
    this.pose.needsUpdate = true;
  }

  // The hand pushes a twig or a leaf aside: from every point that feels it, the tip gives way in proportion.
  #shove(o, points, caps, bulk) {
    const { hand } = this;
    let met = false;
    for (let n = 0; n < 2; n++) for (const { p, far } of points) for (const i of caps) {
      o.shape();
      const deep = hand.r[i] + bulk - gapTo(o.place(p, far, ta), hand.a[i], hand.b[i], tc);
      if (deep <= 0) continue;
      o.tip.addScaledVector(tc, deep * .7 / Math.max(far, .4)).sub(o.foot).setLength(o.L).add(o.foot);
      hand.felt[i] = 1; met = this.met = true;
    }
    return met;
  }

  update(dt, play) {
    const { item } = play, { body, contact } = item, { now, hand, canes, twigs, leaves, tufts, pinched } = this;
    this.rest ??= this.#sight(item.bvh);
    contact.bvh = play.mode === 'touch' ? this.rest : this.bent;
    if (play.mode === 'touch') contact.solids = tufts; else if (contact.solids === tufts) contact.solids = null;
    const moved = hand.update(play, play.world.clone().invert()), carried = play.world.elements.some((x, i) => Math.abs(x - now.world.elements[i]) > 3e-5);
    now.world.copy(play.world);
    if (!(dt > 0)) return false;
    // A hand that only passes by does not keep the plant awake, nor does the last creep of one that comes to rest on it.
    now.rest = carried || moved > 3e-4 && this.met ? 0 : now.rest + dt;
    if (now.rest > SETTLE && moved < 3e-5) return false;
    this.met = false;
    const hush = smoothstep(now.rest, .35, 1), grip = play.grip?.g, on = play.state === 'hold' || play.state === 'reach';
    for (let i = 0; i < CAPS; i++) hand.felt[i] *= Math.exp(-dt * 12);

    // Acceleration of the pot, smoothed, and the change of gravity, both in its own frame.
    const inv = body.q.clone().conjugate(), v = body.asleep ? v3() : body.v.clone(), w = body.asleep ? v3() : body.w.clone(), k = 1 - Math.exp(-dt * 45), { com } = body;
    now.lin.lerp(v3().copy(v).sub(now.v).divideScalar(dt).clampLength(0, 40), k); now.ang.lerp(v3().copy(w).sub(now.w).divideScalar(dt).clampLength(0, 80), k);
    now.v.copy(v); now.w.copy(w);
    const lin = now.lin.clone().applyQuaternion(inv), ang = now.ang.clone().applyQuaternion(inv), rate = w.applyQuaternion(inv), g = v3(0, -9.81, 0).applyQuaternion(inv), r = v3(), t = v3();
    const pull = (p, out) => {
      r.copy(p).sub(com);
      out.copy(g).sub(lin).sub(t.crossVectors(ang, r)); t.crossVectors(rate, r); out.sub(r.crossVectors(rate, t));
      out.y += 9.81;
      return out.multiplyScalar(GUST / (GUST + out.length()));     // past a point a cane only gets stiffer
    };

    // Canes. A fist draws them together; otherwise the hand pushes them aside.
    const fist = on && grip?.fist, take = play.state === 'hold' ? .2 : .05 * smoothstep(play.t, .16, .34), a = v3(), near = [];
    this.left = Math.min((this.left ?? 0) + dt, .05);
    const ticks = Math.floor(this.left / TICK);
    this.left -= ticks * TICK;
    let most = 0;
    canes.forEach((c, k) => {
      if (!!c.pins !== !!fist) c.hold(fist ? c.pinned : null);
      c.touch.length = 0;
      for (let i = 1; i <= c.n; i++) {
        pull(c.p[i], a);
        c.load[0][i - 1] = a.x * c.m[i - 1]; c.load[1][i - 1] = a.z * c.m[i - 1];
        for (const [o, j] of c.ties[i]) for (let d = 0; d < 2; d++) c.load[d][i - 1] += c.m[i - 1] * (BOND * (o.x[d][j] - c.x[d][i - 1]) + RUB * (o.v[d][j] - c.v[d][i - 1]));
        if (fist || c.p[i].distanceTo(hand.mid) > hand.size) continue;
        for (let n = 0; n < CAPS; n++) { const deep = hand.r[n] + c.r[i] - gapTo(c.p[i], hand.a[n], hand.b[n], tc); if (deep > 0) { c.shove(i, tc, deep, .06); hand.felt[n] = 1; this.met = true; } }
      }
      for (const t of c.touch) t.most /= c.touch.length;             // many fingers bend it no further than one
      if (pinched.short > 0 && pinched.piece.twig.cane === k) c.shove(Math.round(pinched.piece.twig.f), pinched.way, pinched.short, .12);
      for (let i = 0; i < ticks; i++) c.step(take, hush);
      for (const s of c.f) s.fill(0);
      most = Math.max(most, c.shape());
    });

    // Twigs, then leaves, each in the frame of what it grows on.
    const p = v3(), rest = v3(), n = Math.max(1, Math.round(dt * 120)), h = dt / n;
    for (const o of twigs) {
      this.canes[o.cane].at(o.f, p, o.q, rest);
      o.foot.copy(o.foot0).sub(rest).applyQuaternion(o.q).add(p);
      o.aim();
      tb.copy(o.tip); pull(o.foot, a).multiplyScalar(.9).add(o.push);
      hand.close(o.foot, o.L + .02, near);
      const was = o.tip.clone();
      for (let i = 1; i <= n; i++) {
        o.step(a, h, i / n, hush);
        if (near.length) { const from = o.tip.clone(); if (this.#shove(o, o.points ??= [.4, .7, 1].map(u => ({ p: o.foot0.clone().addScaledVector(o.arm, u), far: u })), near, .002)) o.v.addScaledVector(r.copy(o.tip).sub(from), .5 / h); }
      }
      // Off its place by the hand's doing, it pulls its cane along.
      o.push.set(0, 0, 0);
      if (near.length) { r.copy(o.tip).sub(o.goal); const { f } = this.canes[o.cane], i = Math.max(0, Math.round(o.f) - 1); f[0][i] += 3.2 * r.x; f[1][i] += 3.2 * r.z; }
      if (o === pinched.piece.twig) this.#tow(o);
      o.shape();
      o.near = near.some(i => gapTo(o.foot, hand.a[i], hand.b[i], tc) < hand.r[i] + .01 || gapTo(o.tip, hand.a[i], hand.b[i], tc) < hand.r[i] + .01);
      most = Math.max(most, o.tip.distanceTo(was));
    }
    for (const o of leaves) {
      this.#root(o);
      pull(o.foot, a);
      hand.close(o.foot, o.L + .02, near);
      const was = o.tip.clone(), own = o === pinched.piece && on && grip?.leaf;
      let met = false;
      for (let i = 1; i <= n; i++) {
        o.step(a, h, i / n, hush);
        if (!near.length || own) continue;
        const from = r.copy(o.tip).clone();
        if (this.#shove(o, o.feel, near, .0022)) { met = true; o.v.addScaledVector(from.negate().add(o.tip), .35 / h); if (o.v.length() > 2.5) o.v.setLength(2.5); }
      }
      o.shape();
      if (met) o.twig.push.addScaledVector(r.copy(o.tip).sub(o.goal), 75);
      o.near = near.length > 0 && !own;
      most = Math.max(most, o.tip.distanceTo(was));
    }
    this.#pinch(play, on && grip?.leaf, dt);
    this.#write();
    hand.tell(play);
    return most > 4e-5;
  }

  // The leaf in the fingers has only so much slack. Past that its twig turns towards them, and
  // what is still missing then has to come from the cane.
  #tow(twig) {
    const { pinched } = this, { piece, start, free, way } = pinched;
    pinched.short = 0;
    if (!(pinched.k > .5)) return;
    for (let i = 0; i < 16; i++) {
      twig.shape();
      const far = way.subVectors(start, twig.place(piece.foot0, piece.along, ta)).length();
      pinched.short = Math.max(0, far - .985 * free);
      way.divideScalar(far);
      if (pinched.short < 1e-5) return;
      twig.tip.addScaledVector(way, pinched.short / Math.max(piece.along, .3)).sub(twig.foot).setLength(twig.L).add(twig.foot);
      twig.v.addScaledVector(way, -Math.min(0, twig.v.dot(way)));
    }
  }
  #pinch(play, held, dt) {
    const { pinched } = this;
    if (held && play.state === 'hold') {
      // It goes wherever the palm has gone since the fingers closed.
      const m = play.world.clone().invert().multiply(play.palm);
      pinched.carry(m.multiply(play.grip.lifted.palm.clone().invert()));
    } else if (held) pinched.carry(ONE);
    const to = held ? play.state === 'hold' ? 1 : smoothstep(play.t, .30, .62) : Math.max(0, pinched.k - dt / .16);
    pinched.write(to);
    if (to > .5 && held) { const l = pinched.piece; l.tip.copy(l.tip0).applyMatrix4(pinched.m).sub(l.foot).setLength(l.L).add(l.foot); l.v.set(0, 0, 0); l.shape(); }
  }
}

const TWIGS = 19, CANES = [.82, .98, 1.2];       // swings per second of the three canes, standing
const GUST = 9;                                  // m/s2, the most a shake can come to
const BOND = 40, RUB = 2.5;                      // 1/s2 and 1/s: the foliage of one cane catches in that of the others and takes them along
const ZERO = v3(), ONE = new T.Matrix4();

const LEAF = v3(.1018, .7310, .0946);            // where two fingers take the leaf
// The canes are thin: the thumb comes down across them and lies against the fingertips instead of standing up beside them.
const THUMB = [-85, -44, -46, -6, 18], round = WRAP.goal.slice();
round.splice(2, 5, -85, -24, 45, -6, -40);

export default {
  key: 'plant', name: '高杆绿植', url: 'assets/objects/plant.glb',
  tips: {
    hold: '一把攥住三根茎，单手把近两米的盆栽提起来，上面的枝叶晃得厉害',
    pinch: '捏住陶盆的沿，整盆歪着悬在指尖；也可以只捏一片叶子',
    touch: '手指拂过叶子，叶子让开再弹回来，细茎也跟着弯一点',
  },
  mass: 3.2, scale: .8, snap: .05, hz: .9, damp: .2, pull: 8, speed: 1.8, lift: .2, liftTime: 1.3,
  view: { yaw: -.3, pitch: .2, dist: 3.1, target: [.02, .45, .02] },
  lifted: { yaw: -.22, pitch: .1, dist: 5.9, target: [.02, .9, 0] },
  thumb: { yaw: -.3, pitch: .1, room: 1.02 },
  slide: [[-.1, -.1, -.1], [.1, 1, .1]],
  body: { com: [0, .22, 0], steady: true, upright: 4, friction: .6, bounce: .12 },
  collide: m => ['Pot', 'Soil', 'Canes'].includes(m.name),
  soft: { touch: 0, press: 0, grip: 0 },
  stroke: { smooth: .09, tilt: 6, lean: [.9, -.2, -.6] },            // the forearm in from the left and a little from behind: its open end stays out of sight
  grips: [
    wrapAt({ at: [.0045, .41, .0113], axis: [.087, .985, .15], palm: [-.867, 0, .498], radius: .0145, thumb: THUMB, goal: round, hover: .09, fist: true }),
    pinchAt({ at: [-.100, .2405, .055], axis: [.87, 0, -.48], dir: [0, -1, 0], width: .011, hz: .85, damp: .22, lift: .22 }),
    // One leaf that stands up at the end of its sprig, from above: the thumb behind it, the index finger in front.
    pinchAt({
      at: LEAF.toArray(), axis: [-.610, .118, .783], dir: [.10, -.97, .20], width: .008, hz: .16, damp: .22, hover: .05, leaf: true, lift: .26,
      hinge: { axis: [-.610, .118, .783], free: 1, drag: 2.2 }, gather: { base: LEAF.toArray(), axis: [.79, 0, .61], height: 0, squeeze: 0, stretch: .02 },
      tip: '两根手指只捏住一片叶子，整盆两米高的绿植就被拎了起来',
    }),
  ],
  finish(m) {
    m.side = T.FrontSide;
    if (m.name === 'Clay') m.shadowSide = T.DoubleSide;           // or light creeps in under the round foot
    if (m.name === 'Leaf') {
      m.defines.PHYSICAL = '';                                    // lost in the loader's copy; without it `specularIntensity` does nothing
      m.specularIntensity = .34; m.clearcoat = .14; m.clearcoatRoughness = .27; m.normalScale.setScalar(.8);
      for (const t of [m.map, m.normalMap]) { t.colorSpace = T.NoColorSpace; t.anisotropy = 8; }
    }
  },
  build(ctx) {
    const { root } = ctx, plant = new Plant(ctx), { mesh, wood, uniforms } = plant, depth = shade(uniforms);
    const hooks = new Map([[mesh, foliage(uniforms)], [wood, bark(uniforms)], [root.getObjectByName('Pot'), clay], [root.getObjectByName('Soil'), earth], [root.getObjectByName('Grit'), grit]]);
    for (const o of hooks.keys()) o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };      // thin things keep their full shape in the shadows
    for (const o of [mesh, wood]) { o.customDepthMaterial = depth[o.name]; o.frustumCulled = false; }
    return { hooks, plant, update: (dt, play) => plant.update(dt, play), dispose: () => plant.pose.dispose() };
  },
};
