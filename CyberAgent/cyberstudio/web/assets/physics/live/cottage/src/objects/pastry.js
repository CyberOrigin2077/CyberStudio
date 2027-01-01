// 甜品架: three gilt-edged porcelain tiers of macarons, cup cakes and layer cakes on a black rod. +Z faces the viewer.
// What the meshes carry for the shaders is listed in tools/export/pastry.py.
import * as T from '../../vendor/three/three.module.js';
import { mergeGeometries } from '../../vendor/three/addons/utils/BufferGeometryUtils.js';
import { bvhOf } from '../bvh.js';
import { pinchAt, pose } from '../grips.js';
import { NOISE } from '../kit/noise.js';
import { WHITE, glazed, ownShadows, porcelain } from '../kit/porcelain.js';
import { hook } from '../studio.js';

const { clamp, smoothstep } = T.MathUtils;
const rgbs = list => ({ value: list.map(c => new T.Color(...c)) }), UP = new T.Vector3(0, 1, 0);

// ------------------------------------------------------------------ what all of it has in common

// Object space in millimetres, how much of that a pixel covers, a bump from a height in millimetres, and bubbles.
const SURFACE = `
  varying vec3 vCast, vFace; varying vec2 vMark;
  float seed = 0., away = 0.;                    // away: 1 once it has been taken from its place
  ${NOISE}
  float pixel() { vec3 f = fwidth(vCast); return max(f.x, max(f.y, f.z)); }
  vec3 raised(vec3 n, float mm) {
    vec3 x = dFdx(vViewPosition), y = dFdy(vViewPosition), a = cross(y, n), b = cross(n, x);
    float d = dot(x, a);
    return normalize(abs(d) * n + sign(d) * .001 * (dFdx(mm) * a + dFdy(mm) * b));
  }
  // Turns a grid out of the way: a straight cut through an upright one would show its rows.
  const mat3 ASKEW = mat3(.36, .48, -.8, -.8, .6, 0., .48, .64, .6);
  // Round holes, one in \`many\` cells of the unit grid: 0 outside, up to 1 in the middle of one.
  float holes(vec3 p, float many) {
    p = ASKEW * p;
    vec3 i = floor(p - .5); float deep = 0.;
    for (int k = 0; k < 8; k++) {
      vec3 c = i + vec3(k & 1, (k >> 1) & 1, k >> 2);
      float r = grain(c + 7.3);
      if (r > many) continue;
      vec3 at = p - c - .5 - .5 * (vec3(grain(c + 1.7), grain(c + 23.1), grain(c + 41.9)) - .5);
      at += .25 * dot(at, ASKEW[1]) * ASKEW[1];          // a little wider than high
      deep = max(deep, 1. - length(at) / (.2 + .42 * grain(c + 61.)));
    }
    return deep;
  }`;
const place = s => {
  s.vertexShader = 'varying vec3 vCast, vFace; varying vec2 vMark;\n' + s.vertexShader
    .replace('#include <begin_vertex>', '#include <begin_vertex>\nvCast = position * 1000.; vFace = normal; vMark = uv;');
};
// The pastries that stay where they are make one mesh of each kind, see `build`; so a vertex says which piece it belongs
// to. `home` leads back into the frame that piece was modelled in, and `own` is what sets it apart: seed, away, and two
// numbers that each kind has its own use for.
const each = (s, pieces) => {
  Object.assign(s.uniforms, { home: { value: pieces.map(p => p.home) }, own: { value: pieces.map(p => p.own) } });
  s.vertexShader = `attribute float piece; uniform mat4 home[${pieces.length}]; uniform vec4 own[${pieces.length}]; flat varying vec4 vOwn;\n` + s.vertexShader
    .replace('vCast = position * 1000.; vFace = normal;', 'int i = int(piece); vOwn = own[i]; vCast = (home[i] * vec4(position, 1.)).xyz * 1000.; vFace = mat3(home[i]) * normal;');
  s.fragmentShader = 'flat varying vec4 vOwn;\n' + s.fragmentShader.replace('#include <color_fragment>', 'seed = vOwn.x; away = vOwn.y;\n#include <color_fragment>');
};

// Light enters cream, crumb and sugar and comes out again a little further on, red the furthest. So it wraps round
// the form and shines through thin edges; how much there was to cross is read from the shadow maps. `soft` says how
// deep it goes: 1 for cream, next to nothing for chocolate.
const SEEP = `#include <shadowmap_pars_fragment>
  #if defined( USE_SHADOWMAP ) && NUM_DIR_LIGHT_SHADOWS > 0
  vec3 seep(sampler2D map, DirectionalLightShadow s, vec4 at, float facing, float seen, vec2 spin, vec3 wrap, vec3 dim) {
    vec3 p = at.xyz / at.w, sum = vec3(0.);
    float mm = .0016 / (s.shadowNormalBias * s.shadowMapSize.x), deep = 562.5 * s.shadowNormalBias / -s.shadowBias;
    for (int i = 0; i < 6; i++) {
      float far = max(0., (p.z - shadowDepth(map, p.xy + vogel(i, 6, spin) * 1.8 * mm)) * deep - .6);
      sum += exp(-far * dim) / (1. + .3 * far);
    }
    sum /= 6.;
    vec3 front = max((facing + wrap) / pow(1. + wrap, vec3(1.25)), 0.);
    return front * mix(vec3(seen), sum, .3 + .7 * smoothstep(.3, -.05, facing)) + .5 * wrap / .45 * sum * smoothstep(.3, -.5, facing);
  }
  #endif`;
const LIT = `#include <lights_fragment_begin>
  vec3 hue = diffuseColor.rgb / max(.001, max(diffuseColor.r, max(diffuseColor.g, diffuseColor.b)));
  vec3 wrap = .45 * soft * mix(hue * hue, vec3(1.), .3);
  {
    float turn = 6.2831853 * ign(gl_FragCoord.xy + 5.588238 * noiseSeed + 31.7) * still;      // turned from pixel to pixel it would be grain in a live frame
    vec2 spin = vec2(cos(turn), sin(turn));
    vec3 dim = .27 / max(soft, .02) / (hue + .15), sum = vec3(0.);
    #pragma unroll_loop_start
    for ( int i = 0; i < NUM_DIR_LIGHTS; i ++ ) {
      #if UNROLLED_LOOP_INDEX < NUM_DIR_LIGHT_SHADOWS
      if (directionalLights[ i ].color.g > 0.) sum += directionalLights[ i ].color * seep(directionalShadowMap[ i ], directionalLightShadows[ i ], vDirectionalShadowCoord[ i ], dot(geometryNormal, directionalLights[ i ].direction), lit[ i ], spin, wrap, dim);
      #endif
    }
    #pragma unroll_loop_end
    reflectedLight.directDiffuse = sum * RECIPROCAL_PI * diffuseColor.rgb;
  }`;
// The power is what the wrapping above adds up to over a whole sky.
const GLOW = `#include <lights_fragment_maps>
  iblIrradiance = mix(iblIrradiance, getIBLIrradiance(-geometryNormal) * (1. - still), .28 * soft) * pow(1. + wrap, vec3(.75));`;
// What its neighbours leave of the light from around, and what of it they throw back: pale walls light each other, so
// their creases stay bright. A still picture finds the first out by itself, but not the second; a live one gets part of
// the first from the studio's own occlusion.
const AIR = `#include <aomap_fragment>
  {
    float open = mix(clamp(mix(vColor.b, vColor.g, away), 0., 1.), 1., .45 * (1. - still));
    vec3 shut = vec3(open) / (1. - .88 * diffuseColor.rgb * (1. - open));
    reflectedLight.indirectDiffuse = reflectedLight.indirectDiffuse * shut + still * (shut - open) * getIBLIrradiance(geometryNormal) * BRDF_Lambert(diffuseColor.rgb);
    reflectedLight.indirectSpecular *= mix(smoothstep(.1, .8, open), 1., .5 * still);
  }`;

/** An edible surface. `paint` sets diffuseColor.rgb and the four numbers above `head`. */
const edible = (key, pieces, uniforms, head, paint) => hook('pastry-' + key, s => {
  Object.assign(s.uniforms, uniforms);
  place(s); each(s, pieces);
  s.fragmentShader = s.fragmentShader
    .replace('#include <color_pars_fragment>', `#include <color_pars_fragment>\n${SURFACE}
      float rough = .5, relief = 0., soft = .5, coat = 0.;           // relief in millimetres
      ${head}`)
    .replace('#include <color_fragment>', paint)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = rough;')
    .replace('#include <normal_fragment_maps>', '#include <normal_fragment_maps>\nnormal = raised(normal, relief);')
    .replace('#include <clearcoat_normal_fragment_begin>', 'vec3 clearcoatNormal = normal;')
    .replace('#include <lights_physical_fragment>', '#include <lights_physical_fragment>\n#ifdef USE_CLEARCOAT\nmaterial.clearcoat *= coat;\n#endif')
    .replace('#include <shadowmap_pars_fragment>', SEEP)
    .replace('#include <lights_fragment_begin>', LIT)
    .replace('#include <lights_fragment_maps>', GLOW)
    .replace('#include <aomap_fragment>', AIR);
});

// ------------------------------------------------------------------ cakes: crumb, cream and chocolate

const SPONGE = 0, DARK = 1, CREAM = 2, GLAZE = 3;
const cake = pieces => edible('cake', pieces, { layers: { value: [DARK, CREAM, SPONGE, GLAZE, SPONGE, CREAM, DARK, CREAM] } }, `
  uniform float layers[8];                       // from below, of the one sort of cake and then of the other
  struct Stuff { vec3 tone; float rough, relief, soft, coat; };
  // kind: 0 sponge, 1 chocolate sponge, 2 cream, 3 chocolate. cut: 1 where a knife went through.
  Stuff stuff(float kind, vec3 q, float px, float cut) {
    Stuff s;
    float near = 1. - smoothstep(.10, .34, px), broad = cloud(q * .15 + 3.), mid = cloud(q * .62 + 9.), small = cloud(q * 2.1);
    if (kind < 1.5) {
      // Crumb is all bubbles: a few burst ones as large as peppercorns, and froth between them.
      float big = holes(q / 1.75, .42), some = holes(q / .8 + 31., .62), froth = near > 0. ? holes(q / .42 + 77., .8) : .3;
      float pit = max(smoothstep(0., .55, big), max(.72 * smoothstep(0., .6, some), .5 * near * smoothstep(0., .7, froth)));
      vec3 pale = kind < .5 ? vec3(.74, .485, .185) : vec3(.105, .046, .022), deep = kind < .5 ? vec3(.40, .185, .045) : vec3(.022, .0075, .0038);
      s.tone = mix(pale, deep, clamp(pit * .85 + .35 * (broad - .4) + .3 * (mid - .5), 0., 1.));
      s.relief = -.62 * smoothstep(0., .6, big) - .30 * smoothstep(0., .6, some) - .12 * near * smoothstep(0., .7, froth) + .12 * mid;
      s.rough = .82; s.soft = kind < .5 ? .5 : .16; s.coat = 0.;
    } else if (kind < 2.5) {
      // The knife leaves drag marks in cream; elsewhere it shows the nozzle's.
      float drag = cloud(vec3(q.xz * .12, q.y * 1.5)) * .7 + .3 * cloud(vec3(q.xz * .3, q.y * 4.6)), line = mix(cloud(vec3(vColor.a * 13., vMark.y * 40., 5.)), drag, cut), air = holes(q / 1.5 + 5., .10);
      s.tone = mix(vec3(.82, .75, .60), vec3(.82, .785, .69), clamp(.5 + 1.2 * (broad - .5) + .4 * (mid - .5), 0., 1.)) * (1. - .16 * smoothstep(.1, .7, air));
      s.relief = .07 * (mid - .5) + .07 * (line - .5) + .010 * near * small - .16 * smoothstep(0., .5, air);
      s.rough = .38 + .12 * (small - .5) + .08 * cut; s.soft = 1.; s.coat = 0.;
    } else {
      // The hot knife smears it: here a little matt, there polished.
      float drag = cloud(vec3(q.xz * .13, q.y * .95 + 2. * broad)), smear = smoothstep(.35, .75, cloud(vec3(q.xz * .2 + 40., q.y * .5)));
      s.tone = mix(vec3(.026, .0088, .0042), vec3(.046, .0175, .0088), clamp(.35 + .6 * (broad - .5) + .4 * cut * smear, 0., 1.));
      s.relief = mix(.05 * mid + .008 * near * small, .06 * drag + .04 * mid + .010 * near * small, cut);
      s.rough = mix(.34, .42 + .16 * smear, cut); s.soft = .10; s.coat = mix(1., .30 * (1. - smear), cut);
    }
    return s;
  }`, `
    float px = pixel(), kind = vColor.r * 4., cut = 0.;
    vec3 q = vCast + seed;
    Stuff s;
    if (kind > 3.5) {
      // One cake, four layers. They were pressed together, so the borders wander and a little of each clings to the other.
      cut = smoothstep(.75, .45, vFace.y);
      float at = vMark.y + .055 * (cloud(q * .42) - .5) + .045 * (cloud(q * 1.25 + 7.) - .5) * cut, l = clamp(floor(at), 0., 3.), f = at - l, first = vOwn.z * 4.;
      kind = layers[int(first + l)];
      s = stuff(kind, q, px, cut);
      float up = step(.5, f), other = layers[int(first + clamp(l + up * 2. - 1., 0., 3.))], gap = (up > .5 ? 1. - f : f) * 9.;
      if (l + up > .5 && l + up < 3.5) {
        if (gap < px) {
          Stuff o = stuff(other, q, px, cut); float w = .5 - .5 * gap / px;
          s.tone = mix(s.tone, o.tone, w); s.relief = mix(s.relief, o.relief, w); s.rough = mix(s.rough, o.rough, w); s.soft = mix(s.soft, o.soft, w); s.coat = mix(s.coat, o.coat, w);
        }
        if (kind < 1.5) s.tone *= mix(vec3(1.), vec3(.86, .80, .70), smoothstep(1.6, 0., gap) * step(1.5, other));     // damp from the cream
        else {               // crumbs the knife took along
          vec3 crumb = other < .5 ? vec3(.50, .27, .08) : vec3(.045, .017, .008);
          float speck = smoothstep(.77 + .045 * gap, .80 + .045 * gap, cloud(ASKEW * q * 1.7 + 50.)) * cut * step(other, 1.5);
          s.tone = mix(s.tone, crumb, .8 * speck); s.relief += .16 * speck; s.rough = mix(s.rough, .8, speck);
        }
      }
    } else s = stuff(kind, q, px, 0.);
    // Creases are a little deeper in colour, ridges paler.
    s.tone *= mix(vec3(.93, .87, .78), vec3(1.), smoothstep(.05, .45, vColor.a));
    diffuseColor.rgb = min(s.tone, vec3(.84)); rough = s.rough; relief = s.relief; soft = s.soft; coat = s.coat;`);

// ------------------------------------------------------------------ macarons

const PINK = [.64, .135, .185], GREEN = [.255, .44, .085], GOLD = [.64, .335, .05], IVORY = [.78, .73, .65], BUTTER = [.80, .71, .53], HONEY = [.60, .335, .07];
// Shell and filling of each stack, in the order of the exporter.
const MACARONS = [[PINK, BUTTER], [IVORY, HONEY], [GREEN, BUTTER], [IVORY, HONEY], [GOLD, BUTTER], [GOLD, BUTTER]];
const macaron = pieces => edible('macaron', pieces, { shells: rgbs(MACARONS.map(m => m[0])), creams: rgbs(MACARONS.map(m => m[1])) }, `uniform vec3 shells[${MACARONS.length}], creams[${MACARONS.length}];`, `
  vec3 shell = shells[int(vOwn.z)], cream = creams[int(vOwn.z)];
  float px = pixel(), near = 1. - smoothstep(.12, .4, px), z = vMark.y - (vMark.y > 9. ? 10. : 0.);
  vec3 q = vCast + seed;
  float broad = cloud(q * .13), mid = cloud(q * .42 + 5.), small = cloud(q * 1.7), fine = cloud(q * 4.1);
  if (vColor.r > .5) {
    diffuseColor.rgb = cream * (.95 + .1 * mid) * mix(vec3(.9, .82, .72), vec3(1.), smoothstep(.1, .5, vColor.a));
    relief = .14 * mid + .03 * near * small; rough = .36 + .14 * small; soft = .95;
  } else {
    // The foot is froth that set as it rose; the shell above it a thin crust, dotted with ground almond.
    float foot = smoothstep(3.3, 2.5, z + .5 * (mid - .5)), froth = holes(q / 1.05, .6), bubbles = holes(q / .55 + 40., .7);
    float crust = 1. - foot, pit = foot * max(smoothstep(0., .6, froth), .6 * near * smoothstep(0., .6, bubbles));
    float grit = smoothstep(.60, .80, cloud(q * 1.15 + 20.)), fleck = smoothstep(.74, .82, cloud(q * 2.3 + 60.));
    vec3 c = shell * mix(.90, 1.06, broad) * (1. + .10 * (small - .5));
    c = mix(c, c * vec3(.82, .68, .50), .55 * fleck * crust * (.4 + .6 * near));
    c = mix(c, c * vec3(.93, .82, .66), crust * smoothstep(5.2, 3.2, z) * smoothstep(.35, .75, mid));       // caught by the oven
    vec3 inside = mix(shell, vec3(.80, .74, .62), .30);
    c = mix(c, inside * mix(1.05, .60, pit), foot);
    // Here and there the crust has lifted and shows the crumb below.
    float lift = cloud(q * .34 + 14.) + .16 * (small - .5) + .10 * (mid - .5) - .10 * smoothstep(5.5, 7., z), gone = smoothstep(.79, .82, lift) * crust;
    c = mix(c, mix(c, inside, .4) * mix(1.04, .8, smoothstep(0., .6, froth)), gone);
    diffuseColor.rgb = min(c, vec3(.80));
    relief = crust * (.075 * grit + .05 * small + .020 * near * fine + .16 * mid) - .45 * pit - gone * (.12 + .10 * smoothstep(0., .6, froth)) + .05 * smoothstep(.74, .79, lift) * crust;
    rough = mix(.47 + .16 * (small - .5) + .10 * (broad - .5), .84, max(foot, gone)); soft = .6;
  }`);

// ------------------------------------------------------------------ the paper cup

const paper = pieces => edible('paper', pieces, { insides: rgbs([[.42, .24, .15], [.86, .62, .30]]) }, 'uniform vec3 insides[2];', `
  float px = pixel(), high = vMark.y / 22.;
  vec3 q = vCast + seed;
  float turn = atan(vCast.z, vCast.x), mid = cloud(q * .5), small = cloud(q * 1.9);
  // Fat from the cake makes it clear in places, and what is behind shows.
  float fat = smoothstep(.42, .72, cloud(q * vec3(.17, .11, .17) + 8.) + .22 * (.75 - high) + .12 * (small - .5));
  vec3 c = vec3(.80, .78, .73) * (.95 + .08 * mid);
  diffuseColor.rgb = mix(c, c * mix(vec3(1.), insides[int(vOwn.z)], .28), fat * (.5 + .5 * smoothstep(.7, .2, vColor.a)) * step(high, .96));
  relief = .05 * mid + .05 * cloud(vec3(turn * 40., q.y * .35, 3.)) + .015 * small;
  rough = mix(.66, .42, fat); soft = .55;`);

// ------------------------------------------------------------------ berries

// Light is followed into the berry: bent at the skin, drawn together towards the far side as by any drop, coloured
// on its way and scattered to the eye. The seeds hang in it as darker shapes.
const berry = pieces => hook('pastry-berry', s => {
  place(s); each(s, pieces);
  s.vertexShader = 'varying vec3 vEye;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvEye = (home[int(piece)] * inverse(modelViewMatrix)[ 3 ]).xyz * 1000.;');
  s.fragmentShader = s.fragmentShader
    .replace('#include <color_pars_fragment>', `#include <color_pars_fragment>\n${SURFACE}
      varying vec3 vEye; float size, blue, dust, dry, rough;`)
    .replace('#include <shadowmap_pars_fragment>', `#include <shadowmap_pars_fragment>
      vec3 inside(vec3 n, vec3 d, vec3 L, float chord, vec3 dim, float cloudy, vec4 clear) {
        vec3 sum = vec3(0.); float g = .35, phase = (1. - g * g) / pow(1. + g * g - 2. * g * dot(L, d), 1.5);
        for (int k = 0; k < 4; k++) {
          float u = (float(k) + .5) * .25 * chord; vec3 p = n + d * u;
          float z = -dot(p, L), rho = sqrt(max(dot(p, p) - z * z, 0.)), beam = z < 0. ? 1. : 1. - .68 * z;
          float full = 1. - smoothstep(.62, 1.15, rho / beam), way = sqrt(max(1. - rho * rho, 0.)) + z;
          sum += exp(-(dim + cloudy) * size * (u + .9 * max(way, 0.))) * (full / (beam * beam) + .2) * clear[ k ];
        }
        return sum * .25 * chord * size * cloudy * phase;
      }
      #if defined( USE_SHADOWMAP ) && NUM_DIR_LIGHT_SHADOWS > 0
      // Does the light reach the berry at all? Looked up beyond its own far side.
      float reaches(sampler2D map, DirectionalLightShadow s, vec4 at, float facing, vec2 spin) {
        vec3 p = at.xyz / at.w; float on = 0.;
        float mm = .0016 / (s.shadowNormalBias * s.shadowMapSize.x), deep = 562.5 * s.shadowNormalBias / -s.shadowBias;
        p.z -= size * (1. - facing + .25) / deep;
        for (int i = 0; i < 4; i++) on += step(p.z, shadowDepth(map, p.xy + vogel(i, 4, spin) * size * .8 * mm));
        return evenly(on * .25);
      }
      #endif`)
    .replace('#include <color_fragment>', `
      size = vOwn.z; blue = vOwn.w;
      float px = pixel(); vec3 q = vCast + seed, pod = vCast / size;
      float broad = cloud(q * .3), mid = cloud(q * .8), small = cloud(q * 2.6);
      dry = vColor.r;
      if (blue > .5) {
        // The bloom on the skin: whole where nobody touched it, gone where the berries rubbed together.
        float kept = smoothstep(.30, .62, broad * .6 + mid * .4 + .10 * (small - .5));
        dust = (1. - dry) * mix(.10, .85, kept);
        diffuseColor.rgb = mix(mix(vec3(.0085, .0095, .031), vec3(.085, .125, .235) * (.8 + .4 * small), dust), vec3(.030, .020, .026) * (.6 + .8 * small), dry);
        rough = mix(.26, .62, max(dust, dry));
      } else {
        // Under the skin run pale veins from the stalk to the dry end.
        float turn = atan(pod.z, pod.x) / 6.2831853 * 11., vein = 1. - smoothstep(.0, .13, abs(fract(turn + .12 * mid) - .5) / max(.25, length(pod.xz)) - .02);
        vein *= smoothstep(1.02, .4, abs(pod.y)) * (.5 + .5 * mid);
        dust = 0.;
        diffuseColor.rgb = mix(mix(vec3(.17, .0035, .0035), vec3(.34, .035, .022), .75 * vein), vec3(.085, .043, .020) * (.5 + small), dry);
        rough = mix(.14 + .10 * small, .8, dry);
      }`)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = rough;')
    .replace('#include <normal_fragment_maps>', '#include <normal_fragment_maps>\nnormal = raised(normal, .05 * broad + .03 * mid + (.008 + .05 * dry) * small);')
    .replace('#include <clearcoat_normal_fragment_begin>', 'vec3 clearcoatNormal = normal;')
    .replace('#include <lights_physical_fragment>', '#include <lights_physical_fragment>\nmaterial.clearcoat *= (1. - dry) * (1. - .92 * dust);')
    .replace('#include <lights_fragment_end>', `#include <lights_fragment_end>
      if (blue < .5 && dry < .5) {
        vec3 d = refract(-geometryViewDir, normal, 1. / 1.38), light = vec3(0.), dim = vec3(.085, 1.05, 1.15);
        float chord = max(0., -2. * dot(d, normal)), cloudy = .078, turn = 6.2831853 * ign(gl_FragCoord.xy + 5.588238 * noiseSeed + 11.3), see = 1.;
        vec2 spin = vec2(cos(turn), sin(turn));
        vec3 line = refract(normalize(vCast - vEye), normalize(vFace), 1. / 1.38); vec4 clear;      // d in the berry's own frame, where the seeds are
        for (int k = 0; k < 4; k++) {
          float pip = smoothstep(.54, .66, cloud((pod + line * (float(k) + .5) * .25 * chord) * 1.9 + seed));
          clear[ k ] = see * (1. - .7 * pip); see *= 1. - .45 * pip;
        }
        #pragma unroll_loop_start
        for ( int i = 0; i < NUM_DIR_LIGHTS; i ++ ) {
          #if defined( USE_SHADOWMAP ) && UNROLLED_LOOP_INDEX < NUM_DIR_LIGHT_SHADOWS
          if (directionalLights[ i ].color.g > 0.) light += directionalLights[ i ].color * inside(normal, d, directionalLights[ i ].direction, chord, dim, cloudy, clear) * reaches(directionalShadowMap[ i ], directionalLightShadows[ i ], vDirectionalShadowCoord[ i ], dot(geometryNormal, directionalLights[ i ].direction), spin);
          #endif
        }
        #pragma unroll_loop_end
        if (still < .5) light += (getIBLIrradiance(normal) + getIBLIrradiance(d)) * .6 * exp(-dim * size * (.5 * chord + .4)) * (1. - exp(-cloudy * size * chord * 2.)) * vColor.b * dot(clear, vec4(.25));
        reflectedLight.directDiffuse += light * RECIPROCAL_PI;
      }`)
    .replace('#include <aomap_fragment>', AIR);
});

const LOOKS = { Macaron: macaron, Cake: cake, Paper: paper, Berry: berry };

// ------------------------------------------------------------------ iron, gilding, crumbs, plates

/** Anything that is not eaten: its colour, its roughness, a height in millimetres, and what reaches it of the light around. */
const plain = (key, paint, rough, relief, air = AIR) => hook('pastry-' + key, s => {
  place(s);
  s.fragmentShader = s.fragmentShader
    .replace('#include <color_pars_fragment>', `#include <color_pars_fragment>\n${SURFACE}`)
    .replace('#include <color_fragment>', paint)
    .replace('#include <roughnessmap_fragment>', `float roughnessFactor = ${rough};`)
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>\nnormal = raised(normal, ${relief});`)
    .replace('#include <aomap_fragment>', air);
});
const iron = plain('iron', `
    float px = pixel(), broad = cloud(vCast * .09), small = cloud(vCast * 1.6), fine = cloud(vCast * 4.3);
    float worn = smoothstep(.74, .95, vColor.a + .35 * (broad - .5) + .2 * (small - .5));
    diffuseColor.rgb = mix(diffuseColor.rgb * (.8 + .4 * small), vec3(.030, .029, .028), .7 * worn);`,
  '.36 + .12 * (broad - .5) + .10 * (small - .5) - .06 * worn', '(.016 * small + .007 * fine) * (1. - smoothstep(.12, .5, px))');
const gilt = plain('gilt', `
    float px = pixel(), broad = cloud(vCast * .22), small = cloud(vCast * 1.1), turn = cloud(vec3(length(vCast.xz) * 3., vCast.y * 7., 1.));
    diffuseColor.rgb *= mix(vec3(.62, .50, .36), vec3(1.), smoothstep(.12, .46, vColor.a)) * (.94 + .1 * broad);`,
  '.15 + .14 * smoothstep(.35, .8, broad * .6 + small * .4) + .2 * smoothstep(.45, .15, vColor.a)', '(.05 * broad + .004 * turn) * (1. - smoothstep(.12, .5, px))');
// Crumbs lie in the shade of what they fell from, on a white plate that throws light at them. A still picture does not find that by itself.
const crumb = plain('crumb', 'diffuseColor.rgb = vColor.rgb * (.6 + .7 * cloud(vCast * 4.));', '.8', '.2 * cloud(vCast * 4.)', `#include <aomap_fragment>
  reflectedLight.indirectDiffuse += .4 * still * getIBLIrradiance(geometryNormal) * BRDF_Lambert(diffuseColor.rgb);`);

// The rolled rim is gilded, by hand: its edge wanders by a hair.
const RIM = { metal: true, head: 'uniform float rim;', glsl: `
  vec2 at = vec2(length(q.xz) - rim, q.y - 11.4);
  float edge = length(at) + .30 * (cloud(q * .13 + 5.) - .5) + .14 * (cloud(q * 1.1 + 9.) - .5), soft = .05 + px * .6;
  cover = 1. - smoothstep(2.35 - soft, 2.35 + soft, edge);
  ink = vec3(.80, .52, .17) * (.95 + .1 * broad);` };
// On the rolled rim one pixel takes in a wide arc of the room. The hand is mirrored there that much softer: sharp, it
// would be a hair-line that breaks up into dashes.
const softly = hook('pastry-rim', s => {
  s.fragmentShader = s.fragmentShader.replace(/handIn\(vPlace, away, ([\d.]+)\)/, 'handIn(vPlace, away, $1 + length(fwidth(away)))');
});
// What stands on a plate: upright drums, each with its radius, height and colour. They darken the glaze at their foot,
// tint it further out, and are mirrored in it. Lifted off, they do so no more; and the underside sees nothing of them.
const FOOD = many => `
  float hit = 1e9, clear = 1., top = max(0., dot(out3, stem)); int which = -1;
  for (int i = 0; i < ${many}; i++) {
    vec3 o = vPlace - food[i].xyz; vec2 s = drum[i];
    float up = dot(o, stem); vec3 a = o - stem * up, d = away - stem * dot(away, stem);
    float r = length(a), gap = max(r - s.x, 0.), dd = dot(d, d);
    float near = min(1., 4. * top) * exp(min(up + .001, 0.) / .012);
    clear *= 1. - near * (.62 * exp(-gap / .0042) + .20 * exp(-gap / .016) * step(gap, .08));
    glow += tint[i] * .55 * near * top * s.x / (s.x + gap + .004) * exp(-gap / .014);
    float t = -dot(a, d) / max(dd, 1e-6), miss = length(a + d * t), soft = .0012 + .10 * gap;
    if (t < 0. || miss > s.x + soft) continue;
    float in_ = max(0., t - sqrt(max(s.x * s.x - miss * miss, 0.) / max(dd, 1e-6))), h = up + dot(away, stem) * in_;
    float on = smoothstep(s.x + soft, s.x - soft, miss) * smoothstep(s.y + soft, s.y - soft, h) * step(-.002, h);
    if (on > .02 && in_ < hit) { hit = in_; which = i; seen.x = on; }
  }
  if (which >= 0) {
    vec3 n = vPlace + away * hit - food[which].xyz; n = normalize(n - stem * dot(n, stem) + stem * .2 * length(n));
    seen.yzw = tint[which] * .3183 * lightAt(vPlace + away * hit + n * .002, n);
  }
  sky *= mix(clear, 1., .6 * still); iblIrradiance *= mix(clear, 1., still);
  glow *= .25 * getIBLIrradiance(geometryNormal) + .35;`;

// ------------------------------------------------------------------ taking hold

const LIFT = .024;                               // how high a pastry is held over its place, clear of those beside it
// Fingers a pinch has no use for, tucked away.
const TUCKED = { ring: [-84, 0, 104, -62], little: [-84, -4, 104, -62] };
/**
 * Take one pastry. It is held by its middle, `pivot`: held anywhere else, something this small swings round at once.
 * `out` is how far it is drawn out from under the plate above while it goes up: past those beside it.
 */
const take = (part, pivot, grip) => pinchAt({ part, pivot, out: .045, others: TUCKED, lift: LIFT, ...grip });
// A closer look at the one that was taken. Above the lowest tier only as close as the whole stand allows: closer, the
// words at the foot of the picture would lie across the cakes.
const near = (x, y, z = .01, dist = .66) => ({ yaw: -.26, pitch: .24, dist, target: [x, y, z] }), MIDDLE = near(0, .122, 0, 1), TOP = near(0, .157, 0, 1.2);
// Two fingers go straight through the ring, then hook round one side of it; the thumb comes down on its tip.
const RING = {
  mode: 'hold', at: [0, .318, 0], hover: .055, seat: 0,
  palm: { pos: [-.0681, .3490, -.0981], fingers: [.824, -.343, .450], palm: [-.499, -.066, .864] }, approach: [-.531, 0, .847],
  start: pose({ thumb: [-71, -6, -36, -12, 0], index: [-38, 11.5, 49, -6.6], middle: [-38.7, 4.1, 55.4, -3.3], ring: [-52, 4, 58, -30], little: [-54, -4, 62, -34] }),
  goal: pose({ thumb: [-71, 20.7, 16, -12, -14.2], index: [-23, 11.5, 112, -82.7], middle: [-33.8, 4.1, 112, -75], ring: [-84, 4, 104, -60], little: [-84, -4, 104, -60] }),
};

// ------------------------------------------------------------------ the set

const TIERS = [114, 92, 70];
// What a stroking hand follows: the laden tiers as one rounded outline, millimetres from the rod and above the table.
// Each pastry by itself is too small to lay a palm on, and under the plates there is no room for a hand. The
// fingertips still close on the real thing.
const OUTLINE = [
  [0, 0], [36, 0], [62, 11], [112, 19], [116, 23], [113, 27], [102, 39], [96, 52], [91, 64], [83, 75], [77, 86], [77, 98], [83, 108],
  [90, 114], [94, 122], [92, 128], [84, 136], [79, 148], [76, 160], [70, 173], [63, 184], [60, 195], [63, 206],
  [69, 213], [72, 221], [70, 227], [65, 231], [60, 237], [52, 243], [38, 248], [20, 252], [9, 258], [0, 262],
];
/**
 * Beside a thing play.js leaves the stroking hand on the side it touched last. Here it is to be where the pointer is,
 * and below the foot in the picture means in front of it. It is led there round the stand and not through it: never to
 * a side more than 1.1 radians on from its own, and rather past the front than behind.
 */
const round = ({ world, pos, pointer, studio: { camera } }) => {
  const at = y => new T.Vector3(0, y, 0).applyMatrix4(world), foot = at(.023), top = at(.34), low = foot.clone().project(camera), high = top.clone().project(camera);
  const front = camera.position.clone().sub(foot).normalize(), flat = Math.max(.1, front.y);         // how flat the round plate looks
  const lastN = new T.Vector3().setFromMatrixColumn(camera.matrixWorld, 0).multiplyScalar(flat * (pointer.x - low.x) * camera.aspect)
    .addScaledVector(front.setY(0).normalize(), Math.max(0, low.y - pointer.y)).addScaledVector(UP, flat * Math.max(0, pointer.y - high.y)).normalize();
  const now = pos.clone().sub(foot).setY(0).normalize(), left = now.clone().cross(lastN).addScaledVector(now.clone().cross(front), .2).y > 0;
  if (pointer.y < high.y && now.angleTo(lastN) > 1.1) lastN.copy(now).applyAxisAngle(UP, left ? 1.1 : -1.1);
  return { lastN, depth: foot.lerp(top, clamp((pointer.y - low.y) / (high.y - low.y), 0, 1)).addScaledVector(front, .116 * front.dot(lastN)) };
};

export default {
  key: 'pastry', name: '甜品架', url: 'assets/objects/pastry.glb',
  tips: { hold: '两指穿过顶上的菱形提环，三层点心一起提起来', pinch: '捏住一颗马卡龙，从碟子里轻轻拿走', touch: '指尖划过奶油的纹路，留神别碰倒了' },
  mass: .9, scale: .19, snap: .02,
  view: { yaw: -.26, pitch: .27, dist: 1.16, target: [0, .145, 0] },
  thumb: { yaw: -.26, pitch: .27, room: 1 },
  lifted: { yaw: -.26, pitch: .2, dist: 1.4, target: [0, .24, 0] },
  body: { com: [0, .1, 0], steady: true },
  stroke: { smooth: .05, tilt: 22 },
  collide: m => m.material.name !== 'Crumb',
  grips: [
    RING,
    take('Macaron3b', [-.0403, .2459, -.0103], { at: [-.0432, .2499, -.0192], axis: [.99, -.13, .01], dir: [.09, -.99, .08], width: .0311, tripod: true, approach: [.92, -.34, -.18], out: .02, lift: .035, mass: .015, lifted: TOP }),
    take('Macaron1b', [.0293, .2468, -.0274], { at: [.0327, .2497, -.026], axis: [.91, -.29, .29], dir: [-.31, -.91, .28], width: .024, tripod: true, approach: [-.31, -.91, .28], out: .05, lift: .035, mass: .015, lifted: TOP }),
    take('Cup3Red', [-.0597, .1692, -.0046], { at: [-.0584, .1696, -.0136], axis: [.94, -.31, -.11], dir: [-.23, -.34, .91], width: .0093, others: { middle: [-60, 0, 92, -50], ...TUCKED }, approach: [-.23, -.34, .91], mass: .002, tip: '两个指尖捏起那颗红莓', lifted: MIDDLE }),
    take('Cup5', [.0269, .1484, .0491], { at: [.0279, .1499, .0523], axis: [-.95, -.25, .19], dir: [.21, -.97, -.12], width: .0368, approach: [-.48, 0, -.88], out: .08, mass: .05, tip: '捏住纸杯的沿口，别碰到奶油花', lifted: MIDDLE }),
    take('Cake4', [-.0684, .0430, .0198], { at: [-.0792, .0465, .0144], axis: [.97, -.22, -.03], dir: [-.47, -.83, .32], width: .0455, tripod: true, approach: [.36, -.34, -.87], out: .065, mass: .05, tip: '轻轻夹住两侧拿走一块，奶油层很软', lifted: near(-.066, .072) }),
    take('Cake6', [.0343, .0434, .0625], { at: [.0317, .0452, .0642], axis: [-.98, .09, .17], dir: [-.11, -.99, -.04], width: .0377, approach: [-.45, -.34, -.82], mass: .05, tip: '轻轻夹住两侧拿走一块，奶油层很软', lifted: near(.045, .072) }),
  ],
  finish(m) {
    const { name } = m;
    m.side = T.FrontSide; m.shadowSide = T.DoubleSide;             // everything is closed, see `solid` in the exporter
    if (name === 'Porcelain') glazed(m);
    if (name === 'Cake') { m.clearcoat = 1; m.clearcoatRoughness = .10; }
    if (name === 'Berry') { m.ior = 1.38; m.clearcoat = 1; m.clearcoatRoughness = .07; m.userData.mirror = .12; }
    if (name === 'Gold') m.userData.mirror = .12;
  },
  build({ root, spec }) {
    const hooks = new Map(), foods = [], pieces = [], stem = { value: UP.clone() };
    root.updateWorldMatrix(true, true);
    const at = name => root.getObjectByName(name);
    // Every pastry, with all that lies on it, knows whether it has been taken away.
    for (const node of root.children) {
      const kind = /^(Macaron|Cup|Cake)(\d)/.exec(node.name);
      if (!kind) continue;
      const [, what, n] = kind, k = n - 1, box = new T.Box3().setFromObject(node), mid = box.getCenter(new T.Vector3());
      const tier = ['Cake', 'Cup', 'Macaron'].indexOf(what), hue = what === 'Macaron' ? MACARONS[k][0] : what === 'Cup' ? [.7, .68, .62] : k % 2 ? [.6, .5, .38] : [.22, .15, .09];
      const food = { own: [], tier, foot: new T.Vector3(mid.x, box.min.y, mid.z), drum: new T.Vector2(what === 'Macaron' ? .0165 : what === 'Cup' ? .0165 : .0195, box.max.y - box.min.y), hue };
      foods.push(food);
      node.traverse(o => {
        if (!o.isMesh) return;
        food.mesh ??= o;
        const { name } = o.material, red = o.name.endsWith('Red'), blue = o.name.endsWith('Blue'), own = new T.Vector4(17.3 * foods.length + (red ? 3 : blue ? 6 : 0));
        // Of a macaron its colours, of a cake or a cup its sort, of a berry its radius and whether it is a blue one.
        own.setZ(name === 'Macaron' ? k : name === 'Berry' ? (red ? 4.4 : 3.8) : k % 2).setW(+blue);
        food.own.push(own);
        pieces.push({ mesh: o, own, home: new T.Matrix4() });
      });
    }
    // To go from one mesh to the next takes longer than to draw it. So what nobody can take becomes one mesh of each kind.
    const loose = new Set();
    for (const { part } of spec.grips) if (part) { root.attach(at(part)); at(part).traverse(o => loose.add(o)); }
    for (const [name, look] of Object.entries(LOOKS)) {
      const mine = pieces.filter(p => p.mesh.material.name === name), hooked = look(mine), still = [];
      mine.forEach(({ mesh, home }, i) => {
        const { geometry, matrixWorld } = mesh;
        geometry.setAttribute('piece', new T.BufferAttribute(new Uint8Array(geometry.attributes.position.count).fill(i), 1));
        if (loose.has(mesh)) return hooks.set(mesh, hooked);
        still.push(geometry.applyMatrix4(matrixWorld));
        home.copy(matrixWorld).invert();
        mesh.removeFromParent();
      });
      const all = new T.Mesh(mergeGeometries(still), mine[0].mesh.material);
      root.add(all);
      hooks.set(all, hooked);
    }
    hooks.set(at('Stand'), iron); hooks.set(at('Knobs'), gilt);
    TIERS.forEach((rim, i) => {
      const here = foods.filter(f => f.tier === i), n = here.length;
      const food = { value: here.map(f => f.at = new T.Vector3()) }, drum = { value: here.map(f => f.drum) }, tint = rgbs(here.map(f => f.hue));
      hooks.set(at(`Plate${i + 1}`), [porcelain({
        ...WHITE, paint: { ...RIM, uniforms: { rim: { value: rim } } },
        beside: { glsl: FOOD(n), head: `uniform vec3 food[${n}], tint[${n}], stem; uniform vec2 drum[${n}];`, uniforms: { food, drum, tint, stem } },
      }), softly]);
      hooks.set(at(`Crumbs${i + 1}`), crumb);
    });
    ownShadows(root);
    const lathe = new T.LatheGeometry(OUTLINE.map(([r, y]) => new T.Vector2(r / 1000, y / 1000)), 40);
    const outline = bvhOf(new T.Group().add(new T.Mesh(lathe), new T.Mesh(at('Stand').geometry)));
    let whole = null;
    return {
      hooks,
      update(dt, play) {
        whole ??= play.item.bvh;
        play.item.bvh = play.mode === 'touch' ? outline : whole;
        if (play.mode === 'touch') Object.assign(play, round(play));
        const { out, pivot } = play.state === 'hold' ? play.grip.g : {};
        if (out) {               // straight away from the rod; and wherever it is led after that, it does not go back in
          const at = new T.Vector3(...pivot), way = new T.Vector3(at.x, 0, at.z).transformDirection(play.stood);
          const far = way.dot(play.aim.clone().sub(at.applyMatrix4(play.stood)));
          play.aim.addScaledVector(way, Math.max(0, out * smoothstep(play.held, 0, .8) - far));
        }
        stem.value.copy(UP).transformDirection(play.part ? play.stood : play.world);
        for (const f of foods) {
          const away = play.part?.has(f.mesh) ? smoothstep(play.raised(), .002, .03) : 0;
          for (const o of f.own) o.y = away;
          f.at.copy(f.foot).applyMatrix4(play.worldOf(f.mesh));
        }
        // Let go high up, a piece would go straight home through the plate above it. So it first comes down outside.
        const { part, rising } = play, high = part && rising ? rising.x.y - part.body.x0.y - LIFT : 0;
        if (high > .001 && rising.t > 0) { rising.t = 0; rising.x.y -= high * (1 - Math.exp(-11 * dt)); }
      },
    };
  },
};
