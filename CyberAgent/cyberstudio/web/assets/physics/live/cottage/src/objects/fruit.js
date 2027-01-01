// 果篮: a woven basket with five apples and a bunch of green grapes. +Z faces the viewer.
// What the meshes carry for the shaders is listed in tools/export/fruit.py.
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, pose } from '../grips.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';

const { smoothstep, damp, clamp, DEG2RAD } = T.MathUtils;

// Object space in millimetres, how much of that a pixel covers, and a bump from a height in millimetres. The slope is known
// for blocks of four pixels only, which shows where the surface turns away: there the bump fades.
const PLACE = s => s.replace('#include <begin_vertex>', '#include <begin_vertex>\nvCast = position * 1000.;');
const SURFACE = `varying vec3 vCast;
  ${NOISE}
  vec3 raised(vec3 n, float mm) {
    vec3 x = dFdx(vViewPosition), y = dFdy(vViewPosition), a = cross(y, n), b = cross(n, x);
    float d = dot(x, a);
    return normalize(abs(d) * n + sign(d) * .001 * smoothstep(.08, .55, abs(dot(n, normalize(vViewPosition)))) * (dFdx(mm) * a + dFdy(mm) * b));
  }
  float pixel() { vec3 f = fwidth(vCast); return max(f.x, max(f.y, f.z)); }`;
// Light that finds its way into a crevice. A still picture works that out by itself, a moving one cannot.
const AIR = k => `#include <aomap_fragment>
  { float air = mix(${k}, mix(1., ${k}, .3), still); reflectedLight.indirectDiffuse *= air; reflectedLight.indirectSpecular *= air; reflectedLight.directDiffuse *= mix(.45 + .55 * air, 1., .7 * still); }`;

// What a lamp sees at a point of its shadow map, softly; for light that arrives inside or behind a surface.
const GATE = `#include <shadowmap_pars_fragment>
  float gate(sampler2D m, vec3 p) {
    float phi = 6.2831853 * ign(gl_FragCoord.xy + 5.588238 * noiseSeed), sum = 0.; vec2 spin = vec2(cos(phi), sin(phi));
    for (int i = 0; i < 8; i++) sum += step(p.z, shadowDepth(m, p.xy + vogel(i, 8, spin) * mix(.013, .001, still)));
    return sum * .125;
  }`;
/** GLSL that runs `body` for each lamp, with its number in place of `#`. The dome only shines in still pictures. */
const lamps = body => [0, 1, 2].map(i => (i === 2 ? 'if (still > .5) ' : '') + `{ ${body.replaceAll('#', i)} }`).join('\n');

// Willow and stalks: fibres run along the rod, which has its own coordinates: round it, and along it.
const rods = kind => hook(`fruit-${kind}`, s => {
  s.vertexShader = PLACE(`varying vec3 vCast; varying vec2 vRod;\n` + s.vertexShader).replace('#include <begin_vertex>', '#include <begin_vertex>\nvRod = uv;');
  s.fragmentShader = `varying vec2 vRod; float grain_, open_, bark_;\n` + s.fragmentShader
    .replace('#include <common>', `#include <common>\n${SURFACE}`)
    .replace('#include <color_fragment>', `
      float px = pixel(), long_ = vRod.y * 1000., thick = vColor.a * 5., end_ = vColor.b, tone = vColor.r;
      vec2 round_ = vec2(cos(vRod.x * 6.2831853), sin(vRod.x * 6.2831853)) * thick;
      open_ = vColor.g;
      float broad = cloud(vec3(round_ * .3, long_ * .016)), streak = cloud(vec3(round_ * 1.5, long_ * .05 + 5.));
      float fibre = mix(.5, cloud(vec3(round_ * 4.2, long_ * .11 + 7.)), 1. - smoothstep(.16, .5, px));
      float hair = mix(.5, cloud(vec3(round_ * 9.5, long_ * .3 + 3.)), 1. - smoothstep(.07, .2, px));
      grain_ = (fibre - .5) * .055 + (hair - .5) * .022;
      bark_ = streak;
      float sawn = smoothstep(.6, .9, end_), knot = smoothstep(.15, .45, end_) * (1. - sawn);
      // On a sawn end the tone tells how far out a point lies: pith, wood, bark.
      vec3 end = mix(vec3(.24, .155, .075), vec3(.42, .31, .16), smoothstep(.15, .42, tone + .2 * (cloud(vCast * 2.3) - .5))) * (.72 + .56 * cloud(vCast * 5.5)) * mix(1., .32, smoothstep(.84, .98, tone));
      ${kind === 'willow' ? `
      float t = clamp(tone + (broad - .5) * .5 + (streak - .5) * .45, 0., 1.);
      vec3 c = mix(mix(vec3(.105, .044, .016), vec3(.285, .135, .045), smoothstep(0., .35, t)), mix(vec3(.45, .25, .09), vec3(.58, .385, .185), smoothstep(.65, 1., t)), smoothstep(.25, .75, t));
      c = mix(c, vec3(.34, .285, .215), .3 * smoothstep(.45, .8, broad) * smoothstep(.5, .9, open_));     // greyed by the years
      c *= 1. - .42 * smoothstep(.62, .9, fibre) - .22 * (hair - .5);
      float grime = 1. - smoothstep(.12, .62, open_ + .3 * (streak - .5));
      c *= mix(vec3(1.), vec3(.40, .30, .22), grime);
      c = mix(c, c * vec3(.42, .36, .32), knot);` : `
      // Fine ridges run along a stalk. It turns to wood from the cut end down, some streaks before others.
      float ridge = cloud(vec3(round_ * 2.4, long_ * .045 + 9.)), way_ = clamp(.5 + 1.2 * (streak - .5) + 1.1 * (ridge - .5), 0., 1.), green = smoothstep(.28, .72, tone + (broad - .5) * .45 + (ridge - .5) * .55);
      vec3 c = mix(mix(vec3(.080, .043, .022), vec3(.285, .180, .095), way_), mix(vec3(.125, .190, .030), vec3(.265, .345, .085), way_), green);
      c *= 1. - .45 * smoothstep(.5, .85, fibre) * (1. - .55 * green) - .3 * (hair - .5);
      c = mix(c, vec3(.20, .125, .06), .6 * smoothstep(.76, .84, cloud(vCast * vec3(1.7, .9, 1.7) + 13.)) * (1. - smoothstep(.2, .5, px)));      // corky pores
      grain_ += (ridge - .5) * .13;`}
      c = mix(c, end, sawn);
      diffuseColor.rgb = c;`)
    .replace('#include <roughnessmap_fragment>', kind === 'willow'
      ? 'float roughnessFactor = clamp(.50 + .22 * bark_ + 1.8 * grain_ + .3 * (1. - smoothstep(.2, .7, open_)), .3, 1.);'
      : 'float roughnessFactor = clamp(.62 + .2 * bark_, .3, 1.);')
    .replace('#include <normal_fragment_maps>', '#include <normal_fragment_maps>\nnormal = raised(normal, grain_);')
    .replace('#include <aomap_fragment>', AIR('mix(.12, 1., smoothstep(.04, .72, open_))'));
});

// Skin over flesh. The mesh stands stalk up in its own frame, about 36 mm in radius.
const apple = ({ red, seed, sun }, lone) => {
  const own = { lone, seed: { value: seed }, red: { value: red ? 1 : 0 }, sun: { value: new T.Vector2(Math.cos(sun), Math.sin(sun)) } };
  return hook('fruit-apple', s => {
    Object.assign(s.uniforms, own);
    s.vertexShader = PLACE('varying vec3 vCast;\n' + s.vertexShader);
    s.fragmentShader = `uniform float seed, red, lone; uniform vec2 sun; uniform mat3 normalMatrix; float cork, cave, waxy, dot_;\n` + s.fragmentShader
      .replace('#include <common>', `#include <common>\n${SURFACE}`)
      .replace('#include <color_fragment>', `
        vec3 q = vCast; float px = pixel(), ring = length(q.xz), rho = ring / 36., y = q.y / 36., down = atan(ring, q.y);
        vec2 way = q.xz / max(ring, .01);
        float fineness = px / max(ring, .5);
        float broad = cloud(q * .055 + seed), mid = cloud(q * .17 + seed), small = cloud(q * .6 + seed);
        // Streaks follow the meridians from the stalk to the eye: broad ones, threads, and the finest only from near by.
        float s1 = cloud(vec3(way * 7., down * 1.5) + seed), s2 = mix(.5, cloud(vec3(way * 23., down * 2.4) + seed * 1.7), 1. - smoothstep(.018, .05, fineness));
        float s3 = mix(.5, cloud(vec3(way * 66., down * 5.) + seed * .3), 1. - smoothstep(.006, .018, fineness));
        float streak = (s1 - .5) * .7 + (s2 - .5) * .8 + (s3 - .5) * .7;
        float bowl = y > 0. ? smoothstep(.40, .06, rho) : 0., eye = y < 0. ? smoothstep(.52, .12, rho) : 0., sunny = .5 + .5 * dot(way, sun) * smoothstep(.1, .5, rho);
        vec3 c;
        if (red > .5) {
          // The red comes in streaks. In the sun they run together, on the other side they stand apart on the green.
          float cover = .30 + .62 * sunny + .85 * (broad - .5) - .55 * bowl - .55 * eye;
          vec3 ground = mix(vec3(.47, .33, .045), vec3(.30, .33, .04), smoothstep(.3, .7, mid + .5 * bowl));
          vec3 blush = mix(vec3(.43, .021, .012), vec3(.27, .006, .008), smoothstep(-.14, .16, streak + .5 * (mid - .5)));
          blush = mix(blush, vec3(.120, .002, .005), .75 * smoothstep(.07, .30, streak + .25 * (small - .5)));
          c = mix(ground, blush, smoothstep(-.10, .20, cover - .06 + 1.1 * streak));
        } else {
          c = mix(vec3(.170, .340, .016), vec3(.330, .480, .046), clamp(.5 + 1.1 * (broad - .5) + .6 * streak + .25 * (mid - .5), 0., 1.));
          c = mix(c, vec3(.44, .52, .085), .35 * bowl + .3 * eye);
          float warm = smoothstep(.70, 1.10, sunny * .92 + .5 * (broad - .5) + .35 * streak) * (1. - .8 * bowl) * smoothstep(-.75, -.1, y);
          c = mix(mix(c, vec3(.56, .43, .08), .75 * smoothstep(0., .45, warm)), vec3(.52, .115, .060), .7 * smoothstep(.25, .95, warm));
        }
        // Breathing pores: pale specks, larger and fewer towards the stalk.
        vec3 cell = floor(q / 2.1), at = (cell + .24 + .52 * vec3(grain(cell + 3.), grain(cell + 11.), grain(cell + 23.))) * 2.1;
        float size = mix(.17, .40, smoothstep(-.6, .8, y)) * (.45 + .75 * grain(cell + 31.)), far = length(q - at) * (.8 + .5 * small);
        dot_ = (1. - smoothstep(size * .55 - px * .5, size + px * .7, far)) * step(.30, grain(cell + 41.)) * min(1., size * 1.4 / px) * (1. - bowl);
        c = mix(c, red > .5 ? vec3(.50, .27, .11) : vec3(.56, .66, .27), (.35 + .45 * grain(cell + 51.)) * dot_);
        // Cork round the stalk, running out in rays.
        cork = y > 0. ? smoothstep(.33, .10, rho - .22 * (s2 - .5) - .16 * (small - .5)) : .7 * smoothstep(.22, .10, rho);
        c = mix(c, mix(vec3(.155, .105, .035), vec3(.31, .215, .085), small), .72 * cork);
        c *= .90 + .20 * small;
        cave = min(y > 0. ? mix(.22, 1., smoothstep(.02, .44, rho)) : 1., y < -.5 ? mix(.3, 1., smoothstep(.05, .5, rho)) : 1.);
        c *= mix(vec3(.55, .42, .36), vec3(1.), cave);
        waxy = broad;
        diffuseColor.rgb = c;`)
      .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = mix(.46 + .12 * (small - .5), .86, cork);')
      .replace('#include <clearcoat_normal_fragment_begin>', `#include <clearcoat_normal_fragment_begin>
        {
          vec3 lean = .020 * swell(q + seed, .19) + .010 * swell(q + 40. + seed, .62) * (1. - smoothstep(.6, 2.4, px));
          if (px < .5) lean += .012 * swell(q + 90., 2.6) * (1. - smoothstep(.12, .5, px));
          lean = normalMatrix * lean;
          normal = normalize(normal - lean + normal * dot(lean, normal));
          normal = raised(normal, .16 * small * smoothstep(.33, .10, rho - .16 * (small - .5)) * step(0., y));
          clearcoatNormal = normal;
        }`)
      .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
        material.clearcoat *= (1. - .9 * cork) * (1. - .5 * dot_);
        material.clearcoatRoughness = clamp(material.clearcoatRoughness + .16 * (waxy - .45) + .10 * (small - .5), .08, 1.);`)
      .replace('#include <aomap_fragment>', `${AIR('cave')}
        { // It mirrors the fruit beside it, not the lamps behind that; unless it is out of the basket.
          float free = mix(smoothstep(.12, .72, vColor.g), 1., lone);
          clearcoatSpecularDirect *= free; clearcoatSpecularIndirect *= free; reflectedLight.directSpecular *= free; reflectedLight.indirectSpecular *= free;
        }`);
  });
};

// Leaves: UV is the place in the flat leaf, the stalk in the middle, the tip upwards. Headings of the main veins of a vine
// leaf, how far apart the side veins leave them, and their course: fruit.py has cut a tooth where each of them ends.
const LOBES = [0, .92, -.92, 1.92, -1.92], PITCH = .17, LEAN = .5, BEND = .55;
const leaf = hook('fruit-leaf', s => {
  s.vertexShader = PLACE(`varying vec3 vCast; varying vec2 vLeaf;\n` + s.vertexShader).replace('#include <begin_vertex>', '#include <begin_vertex>\nvLeaf = uv * 2. - 1.;');
  s.fragmentShader = `varying vec2 vLeaf; float vein, top;\n` + s.fragmentShader
    .replace('#include <common>', `#include <common>\n${SURFACE}
      // Height of a rib of the given half width, for the distance to it.
      float rib(float d, float w, float px) { return (1. - smoothstep(w * .3, w + px, d)) * min(1., 2. * w / px); }`)
    .replace('#include <color_fragment>', `
      top = vColor.g;
      bool vine = vColor.r < .9;
      float px = length(fwidth(vLeaf)) * .8, which = vColor.r * 50., rho = length(vLeaf), turn = atan(vLeaf.x, vLeaf.y), best = 9., next = 9., a = 0.;
      if (vine) for (int i = 0; i < 5; i++) { float w = float[5](${LOBES.map(x => x.toFixed(2)).join(',')})[i], d = abs(atan(sin(turn - w), cos(turn - w))); if (d < best) { next = best; best = d; a = w; } else next = min(next, d); }
      float seam = vine ? smoothstep(0., .08, (next - best) * rho) : 1.;      // where the veins of two lobes meet
      vec2 axis = vec2(sin(a), cos(a)), from = vine ? vLeaf : vLeaf + vec2(0., .5);
      float along = dot(from, axis), across = from.x * axis.y - from.y * axis.x, off = abs(across);
      float row = (along - off * (${LEAN} + ${BEND} * off)) / ${PITCH} + .5 * step(0., across), gap = abs(fract(row) - .5) * ${PITCH} * .82;
      vein = max(rib(off, .017 * max(0., 1.08 - along), px), .7 * rib(gap, .008 * max(.3, 1. - 1.6 * off), px) * step(${(PITCH * .4).toFixed(3)}, along - off * ${LEAN}) * seam);
      float net = cloud(vec3(vLeaf * 34., which)), blotch = cloud(vec3(vLeaf * 3.2, which)), fine = cloud(vec3(vLeaf * 90., which));
      // Between the side veins runs a net of finer ones. The blade bulges out of its meshes.
      float mesh = max(rib(abs(cloud(vec3(vLeaf * 11., which + 3.)) - .5) * .09, .0022, px), .7 * rib(abs(cloud(vec3(vLeaf * 25., which + 7.)) - .5) * .04, .0016, px));
      float puff = mix(.5, smoothstep(0., .055, gap) * smoothstep(0., .06, off), seam) * (.8 + .4 * net);
      vec3 c = mix(vec3(.020, .072, .007), vec3(.052, .132, .013), clamp(.1 + blotch + .5 * (net - .5) - .35 * puff, 0., 1.));
      c = mix(c, vec3(.135, .165, .022), .5 * smoothstep(.62, 1.05, rho + .5 * (blotch - .5)));
      c = mix(c, vec3(.16, .085, .028), .8 * smoothstep(.62, 1., vColor.b * smoothstep(.40, .75, cloud(vec3(vLeaf * 4.5, which + 5.)))));
      c = mix(c, vec3(.165, .225, .060), max(vein * .8, mesh * .22));
      c = mix(mix(vec3(.095, .145, .055), c * 1.6, .35) + .06 * max(vein, .4 * mesh), c, top);
      diffuseColor.rgb = c * (.88 + .24 * fine);`)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = mix(.80, .42 + .16 * blotch, top);')
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      normal = raised(normal, mix(-1., 1., top) * (.34 * puff - .12 * vein - .05 * mesh) + (net * .07 + fine * .02) * (1. - smoothstep(.01, .05, px)));`)
    .replace('#include <shadowmap_pars_fragment>', GATE)
    .replace('#include <lights_fragment_end>', `#include <lights_fragment_end>
      { // A blade held against the light glows, all but its veins.
        vec3 light = vec3(0.);
        ${lamps('float back = -dot(normal, directionalLights[#].direction); if (back > 0.) light += directionalLights[#].color * back * gate(directionalShadowMap[#], vDirectionalShadowCoord[#].xyz - vec3(0., 0., .0022));')}
        if (still < .5) light += getIBLIrradiance(-normal);
        reflectedLight.directDiffuse += light * mix(vec3(.105, .205, .018), vec3(.03, .05, .008), vein) * (.7 + .6 * net) * RECIPROCAL_PI;
      }`);
});

// ---------------------------------------------------------------- grapes

// A berry is a drop of cloudy juice in a thin skin. Light is followed into it: bent at the skin,
// drawn together towards the far side as by any glass ball, dimmed and coloured on its way, and
// scattered to the eye. What it passed through before, the other berries, is added up per vertex.
// Where the berries are comes from a small table: one column each, with its middle and radius now, its
// turn, its middle in the model, the way to its stem and its length, and where the bloom is rubbed off.
const BERRIES = `
  uniform highp sampler2D berries;
  vec4 berry(int id, int row) { return texelFetch(berries, ivec2(id, row), 0); }
  vec3 spun(vec4 q, vec3 v) { return v + 2. * cross(q.xyz, cross(q.xyz, v) + q.w * v); }\n`;
const BALL = `
  int id = int(uv.x + .5);
  vec4 ball = berry(id, 0), home = berry(id, 2);
  vec3 transformed = ball.xyz + spun(berry(id, 1), position - home.xyz);`;
// The stalk follows the berries that hang from it.
const STEM = `
  vec3 transformed = position;
  if (uv1.y > 0.) {
    int id = int(uv1.x + .5);
    transformed = mix(position, berry(id, 0).xyz + spun(berry(id, 1), position - berry(id, 2).xyz), uv1.y);
  }`;
const grape = (own, count) => hook('fruit-grape', s => {
  Object.assign(s.uniforms, own);
  s.vertexShader = `varying vec3 vPod, vPath, vGate[3]; varying vec2 vOpen; flat varying vec4 vKind, vWorn;
    struct DirectionalLight { vec3 direction; vec3 color; };
    uniform DirectionalLight directionalLights[ NUM_DIR_LIGHTS ];
    ${BERRIES}` + s.vertexShader
    .replace('#include <beginnormal_vertex>', 'vec3 objectNormal = spun(berry(int(uv.x + .5), 1), normal);')
    .replace('#include <begin_vertex>', `${BALL}
      vec4 worn = berry(id, 4); vec3 pole = berry(id, 3).xyz, across = normalize(cross(pole, vec3(.31, .8, .52)));
      mat3 frame = mat3(across, cross(pole, across), pole);
      vPod = (position - home.xyz) * frame / ball.w; vWorn = vec4(worn.xyz * frame, worn.w);
      vOpen = vec2(uv.y, ball.w * 1000.);
      vKind = fract(vec4(id) * vec4(.61803, .7548777, .5698403, .3247180) + .13);`)
    .replace('#include <shadowmap_vertex>', `#include <shadowmap_vertex>
      {
        vec3 side = (transformed - ball.xyz) / ball.w, ways[3], doors[3], gate = vec3(0.);
        int lights = directionalLights[2].color.g > 0. ? 3 : 2;           // the dome is dark in live frames
        vPath = vec3(0.);
        for (int i = 0; i < lights; i++) {
          ways[i] = normalize((vec4(inverseTransformDirection(directionalLights[i].direction, viewMatrix), 0.) * modelMatrix).xyz);
          doors[i] = ball.xyz + ball.w * normalize(ways[i] + .8 * (side - ways[i] * dot(side, ways[i])));   // where the light comes in
        }
        for (int k = 0; k < ${count}; k++) {
          if (k == id) continue;
          vec4 other = berry(k, 0);
          for (int i = 0; i < lights; i++) {
            vec3 m = other.xyz - doors[i]; float t = dot(m, ways[i]), miss = dot(m, m) - t * t, wide = other.w + .009;
            if (t < 0.) continue;
            vPath[i] += 2000. * sqrt(max(other.w * other.w - miss, 0.));
            gate[i] = max(gate[i], t * (1. - smoothstep(wide * wide, pow2(wide + .012), miss)));
          }
        }
        // Shadows of all other things are looked up beyond the outermost berry on the way.
        for (int i = 0; i < lights; i++) vGate[i] = (directionalShadowMatrix[i] * modelMatrix * vec4(doors[i] + ways[i] * (gate[i] + .0015), 1.)).xyz;
      }`);
  s.fragmentShader = `varying vec3 vPod, vPath, vGate[3]; varying vec2 vOpen; flat varying vec4 vKind, vWorn; float dust, scar;\n` + s.fragmentShader
    .replace('#include <common>', `#include <common>\n${SURFACE.replace('varying vec3 vCast;', '').replace('fwidth(vCast)', 'fwidth(vPod * vOpen.y)')}`)
    .replace('#include <shadowmap_pars_fragment>', `${GATE}
      const float THROUGH = 1.38;
      // Light from L seen at the skin, for a view that runs along d inside; lengths in radii.
      vec3 inside(vec3 n, vec3 d, vec3 L, float chord, float r, vec3 dim, float cloudy) {
        vec3 sum = vec3(0.); float g = .5, phase = (1. - g * g) / pow(1. + g * g - 2. * g * dot(L, d), 1.5);
        for (int k = 0; k < 5; k++) {
          float u = (float(k) + .5) * .2 * chord; vec3 p = n + d * u;
          float z = -dot(p, L), rho = sqrt(max(dot(p, p) - z * z, 0.)), beam = z < 0. ? 1. : 1. - .70 * z;
          float full = 1. - smoothstep(.62, 1.15, rho / beam), way = sqrt(max(1. - rho * rho, 0.)) + z;
          sum += exp(-(dim + cloudy) * r * (u + max(way, 0.) * .9)) * (full / (beam * beam) + .22);
        }
        return sum * .2 * chord * r * cloudy * phase;
      }`)
    .replace('#include <color_fragment>', `
      float size = vOpen.y, px = pixel(); vec3 q = vPod * size + vKind.xyz * 90.;
      float broad = cloud(q * .22), mid = cloud(q * .55), small = cloud(q * 1.7), up = vPod.z;
      // Bloom: a breath of wax. It is thick where nothing has touched the berry and rubbed thin elsewhere.
      float rubbed = smoothstep(.38, .68, broad * .65 + mid * .35 + .25 * (vKind.y - .5));
      dust = mix(.085, .010, rubbed) * (.6 + .8 * small) * mix(1., 1.5, smoothstep(.2, .9, up));
      dust *= 1. - .88 * smoothstep(.14, -.08, acos(clamp(dot(normalize(vPod), vWorn.xyz), -1., 1.)) - vWorn.w + .3 * (mid - .5)) * step(.01, vWorn.w);
      float veil = 1. - exp(-dust / max(.24, dot(normalize(vViewPosition), normalize(vNormal))));
      // Where the flower was: a brown dot, larger on some.
      scar = (1. - smoothstep(.075, .105, length(vPod.xy) * mix(1.7, .95, vKind.w) + .03 * (small - .5))) * step(up, 0.) * mix(.6, 1., vKind.y);
      float speck = smoothstep(.80, .84, cloud(q * 1.25 + 31.)) * step(.55, vKind.w) * .55;
      diffuseColor.rgb = mix(vec3(.42, .55, .25) * veil, mix(vec3(.115, .062, .024), vec3(.19, .125, .045), vKind.z), max(scar, speck));
      dust = veil * (1. - scar);`)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = mix(.15, .50, smoothstep(.01, .16, dust)) + .3 * scar;')
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      normal = raised(normal, (broad * .10 + mid * .05) + .012 * small * (1. - smoothstep(.2, .7, px)) - .12 * scar);`)
    .replace('#include <lights_fragment_end>', `#include <lights_fragment_end>
      {
        vec3 d = refract(-geometryViewDir, normal, 1. / THROUGH); float chord = max(0., -2. * dot(d, normal));
        // No two are equally ripe.
        vec3 dim = mix(vec3(.096, .0335, .235), vec3(.062, .0305, .205), vKind.x * vKind.x) * mix(.8, 1.25, vKind.z);
        float veins = cloud(vec3(normalize(vPod.xy + 1e-4) * 5.5, up * 1.6 + 9. * vKind.x)), cloudy = .085 * (1. + .35 * smoothstep(.55, .8, veins));
        vec3 light = vec3(0.), other = vec3(.053, .031, .125);
        ${lamps('light += directionalLights[#].color * inside(normal, d, directionalLights[#].direction, chord, size, dim, cloudy) * exp(-other * max(vPath[#], 0.)) * gate(directionalShadowMap[#], vGate[#]);')}
        // Screen-space occlusion darkens a moving picture where in truth light comes through the neighbours.
        if (still < .5) light = 1.4 * light + (getIBLIrradiance(normal) * vOpen.x + getIBLIrradiance(d) * (.25 + .5 * vOpen.x)) * exp(-dim * size * (.5 * chord + .5)) * (1. - exp(-cloudy * size * chord * 1.6)) * .5;
        reflectedLight.directDiffuse += light * (1. - dust) * (1. - .9 * scar) * RECIPROCAL_PI;
      }`)
    .replace('#include <aomap_fragment>', AIR('mix(.3, 1., vOpen.x)'));
});

// Goes after `rods`, which looks for the line that this one replaces.
const stalk = own => hook('fruit-stalk', s => {
  Object.assign(s.uniforms, own);
  s.vertexShader = `attribute vec2 uv1; ${BERRIES}` + s.vertexShader.replace('#include <begin_vertex>', STEM);
  // To the shadow maps berries are solid. In truth it is green in there, not black.
  s.fragmentShader = s.fragmentShader.replace('#include <lights_fragment_end>', `#include <lights_fragment_end>
    reflectedLight.indirectDiffuse += still * smoothstep(.5, .85, vColor.r) * (directionalLights[0].color + directionalLights[1].color + directionalLights[2].color) * vec3(.10, .14, .035) * BRDF_Lambert(material.diffuseColor);`);
});
/** What moves in the picture has to move in its shadow. */
const shadow = (place, own) => {
  const m = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking }), head = (place === STEM ? 'attribute vec2 uv1; ' : '') + BERRIES;
  m.customProgramCacheKey = () => `fruit-shadow-${place === STEM ? 'stem' : 'ball'}`;
  m.onBeforeCompile = s => { Object.assign(s.uniforms, own); s.vertexShader = head + s.vertexShader.replace('#include <begin_vertex>', place); };
  return m;
};

// A berry nods this fast on its stem, loses this share of its swing, and gets no farther than its stem allows.
// Under it lies the floor of the basket.
const NOD = 2 * Math.PI * 4.6, LOSS = .3, LEASH = .011, FLOOR = .0096, STEP = 1 / 200, G = 9.81;
const UP = new T.Vector3(0, 1, 0), mid = new T.Vector3(), a_ = new T.Vector3(), b_ = new T.Vector3(), q_ = new T.Quaternion(), inv = new T.Matrix4();

/**
 * The berries are balls on springy stems. In the basket they lie as they were packed. Taken out by the
 * stalk they sink to where they hang, nudge each other and trail behind the hand. A finger that strokes
 * one takes it along a little, lets it spring back, and leaves its mark in the bloom. Everything is
 * worked out in the world, so all of it follows from how the bunch is moved.
 */
class Bunch {
  constructor(mesh, apples) {
    const { berries, poles, hang, roots } = mesh.userData, n = this.n = berries.length / 4;
    Object.assign(this, { mesh, apples, hang, roots, data: new Float32Array(n * 20), at: new Float64Array(3 * n), v: new Float64Array(3 * n) });
    // Middles in the object's frame, and in the world where they belong: one frame ago and now.
    this.home = new Float64Array(3 * n); this.r = new Float64Array(n); this.from = new Float64Array(3 * n); this.to = new Float64Array(3 * n); this.gap = new Float64Array(3 * n); this.aim = new Float64Array(3 * n); this.tug = new Float64Array(3 * n);
    for (let k = 0; k < n; k++) {
      for (let c = 0; c < 3; c++) mid.setComponent(c, this.home[3 * k + c] = berries[4 * k + c]);
      this.r[k] = berries[4 * k + 3];
      this.data.set([mid.x, mid.y, mid.z, this.r[k]], 4 * k);
      this.data.set([0, 0, 0, 1], 4 * (n + k));
      this.data.set([mid.x, mid.y, mid.z, 0], 4 * (2 * n + k));
      this.data.set(poles.slice(4 * k, 4 * k + 4), 4 * (3 * n + k));
    }
    // Neighbours that can ever touch. As they are packed and as they hang, none pushes another.
    this.pairs = [];
    for (let i = 0; i < n; i++) for (let j = 0; j < i; j++) {
      let near = 0, hung = 0;
      for (let c = 0; c < 3; c++) { const d = this.home[3 * i + c] - this.home[3 * j + c]; near += d * d; hung += (d + hang[3 * i + c] - hang[3 * j + c]) ** 2; }
      const touch = this.r[i] + this.r[j];
      if (Math.sqrt(near) < touch + .02) this.pairs.push([3 * i, 3 * j, Math.min(touch * .99, Math.sqrt(near), Math.sqrt(hung))]);
    }
    // The same for each berry and the middle of each apple, whose widest is 37.5 mm.
    this.apart = apples.map(({ middle: m }) => Array.from({ length: n }, (_, k) => Math.min(.0375 + this.r[k], Math.hypot(this.home[3 * k] - m.x, this.home[3 * k + 1] - m.y, this.home[3 * k + 2] - m.z))));
    this.map = new T.DataTexture(this.data, n, 5, T.RGBAFormat, T.FloatType);
    this.map.needsUpdate = true;
    this.uniforms = { berries: { value: this.map } };
    this.was = null;                             // the world matrix one frame ago
    this.middle = new T.Vector3(.005, .075, -.023);
    this.held = 0;
    this.felt = new Map();                       // which berry each finger touched last, and where in the world
    this.calm = false;
  }

  update(dt, play) {
    const world = play.worldOf(this.mesh), { n, at, v, from, to, home, hang, gap, aim, tug, r } = this;
    const held = play.part?.has(this.mesh) ? smoothstep(play.raised(), .001, .025) : 0;
    mid.copy(this.middle).applyMatrix4(world);
    const limbs = play.capsules.filter(c => reach(mid, c.A, c.B) < .1 + c.r);
    const free = !this.felt.size;
    this.#feel(play.mode === 'touch' ? play.contacts : [], world);
    if (this.calm && free && !limbs.length && held === this.held && this.was.equals(world)) return false;
    // Where each would be if it were stiff.
    let far = this.was ? 0 : 1;
    const e = world.elements, o = (this.was ??= world.clone()).elements;
    for (let k = 0; k < 3 * n; k += 3) for (let c = 0; c < 3; c++) {
      const x = home[k] + held * hang[k], y = home[k + 1] + held * hang[k + 1], z = home[k + 2] + held * hang[k + 2];
      const x0 = home[k] + this.held * hang[k], y0 = home[k + 1] + this.held * hang[k + 1], z0 = home[k + 2] + this.held * hang[k + 2];
      to[k + c] = e[c] * x + e[4 + c] * y + e[8 + c] * z + e[12 + c];
      from[k + c] = o[c] * x0 + o[4 + c] * y0 + o[8 + c] * z0 + o[12 + c];
      far = Math.max(far, Math.abs(to[k + c] - from[k + c]));
    }
    if (far > .15) { at.set(to); from.set(to); v.fill(0); }
    this.was.copy(world); this.held = held;

    // Lying on the others they are held more firmly than hanging free. When the bunch tilts, down is elsewhere.
    const f = NOD * (1.9 - .9 * held), time = Math.min(dt, .05), steps = Math.ceil(time / STEP), h = time / steps, own = 1 / (1 + 2 * LOSS * f * h + f * f * h * h);
    const tilt = [G * e[4], G * (e[5] - 1), G * e[6]];
    const others = this.apples.map(a => a_.copy(a.middle).applyMatrix4(play.worldOf(a.mesh)).toArray()), floor = play.part ? play.stood.elements[13] + FLOOR : -1;
    for (let s = 1; s <= steps; s++) {
      const u = s / steps, was = this.before ??= new Float64Array(3 * n);
      was.set(at);
      for (let k = 0; k < 3 * n; k++) {
        const along = (to[k] - from[k]) / dt;
        aim[k] = from[k] + (to[k] - from[k]) * u + tug[k];
        v[k] = (v[k] + h * (f * f * (aim[k] - at[k]) + 2 * LOSS * f * along + tilt[k % 3])) * own;
        at[k] += h * v[k];
      }
      for (const c of limbs) for (let k = 0; k < n; k++) this.#clear(k, c);
      for (const [i, [x, y, z]] of others.entries()) for (let k = 0; k < n; k++) this.#off(k, x, y, z, this.apart[i][k]);
      for (const [i, j, least] of this.pairs) {
        const x = at[i] - at[j], y = at[i + 1] - at[j + 1], z = at[i + 2] - at[j + 2], d = x * x + y * y + z * z;
        if (d >= least * least || d < 1e-12) continue;
        const l = Math.sqrt(d), p = (least - l) * .5 / l;
        at[i] += x * p; at[i + 1] += y * p; at[i + 2] += z * p; at[j] -= x * p; at[j + 1] -= y * p; at[j + 2] -= z * p;
      }
      for (let k = 0; k < 3 * n; k += 3) {
        const x = at[k] - aim[k], y = at[k + 1] - aim[k + 1], z = at[k + 2] - aim[k + 2], p = LEASH / Math.hypot(x, y, z);
        if (p < 1) { at[k] = aim[k] + x * p; at[k + 1] = aim[k + 1] + y * p; at[k + 2] = aim[k + 2] + z * p; }
        at[k + 1] = Math.max(at[k + 1], floor + r[k / 3]);
      }
      for (let k = 0; k < 3 * n; k++) v[k] = Math.max(-1.5, Math.min(1.5, (at[k] - was[k]) / h));
    }
    let stir = 0, off = 0;
    for (let k = 0; k < 3 * n; k++) { const g = at[k] - to[k]; stir = Math.max(stir, Math.abs(g - gap[k])); off = Math.max(off, Math.abs(g)); gap[k] = g; }
    this.calm = stir < 4e-6;
    if (this.calm && off < 3e-5) { at.set(to); v.fill(0); gap.fill(0); }
    this.#show(world);
    return !this.calm;
  }

  /** The berry this point of the model lies on, or -1. */
  owner({ x, y, z }) {
    const { home, r } = this;
    for (let k = 0; k < this.n; k++) if (Math.abs(Math.hypot(home[3 * k] - x, home[3 * k + 1] - y, home[3 * k + 2] - z) - r[k]) < .0012) return k;
    return -1;
  }

  // What the fingers do to the berries they lie on.
  #feel(contacts, world) {
    const { felt, tug, home } = this, before = new Map(felt);
    felt.clear();
    for (const { finger, point } of contacts) {
      const k = this.owner(point);
      if (k < 0) continue;
      this.#rub(4 * (4 * this.n + k), a_.fromArray(home, 3 * k).sub(point).negate().normalize(), .42);
      const at = point.clone().applyMatrix4(world), was = before.get(finger);
      felt.set(finger, { k, at });
      if (was?.k !== k) continue;
      a_.fromArray(tug, 3 * k).add(at).sub(was.at).clampLength(0, .004).toArray(tug, 3 * k);
    }
    const touched = new Set([...felt.values()].map(f => f.k));
    for (const { k } of before.values()) if (!touched.has(k)) tug.fill(0, 3 * k, 3 * k + 3);
  }

  // Keep berry k out of a ball.
  #off(k, x, y, z, least) {
    const { at } = this, dx = at[3 * k] - x, dy = at[3 * k + 1] - y, dz = at[3 * k + 2] - z, d = dx * dx + dy * dy + dz * dz;
    if (d >= least * least || d < 1e-12) return;
    const p = least / Math.sqrt(d);
    at[3 * k] = x + dx * p; at[3 * k + 1] = y + dy * p; at[3 * k + 2] = z + dz * p;
  }

  // Keep it out of a finger.
  #clear(k, { A, B, r }) {
    a_.fromArray(this.at, 3 * k).sub(A);
    b_.copy(B).sub(A);
    b_.multiplyScalar(Math.max(0, Math.min(1, a_.dot(b_) / b_.lengthSq()))).add(A);
    this.#off(k, b_.x, b_.y, b_.z, r + this.r[k]);
  }

  // The mark is one round patch per berry: the smallest that covers the old one and the new touch.
  #rub(i, way, wide) {
    const { data } = this, old = data[i + 3];
    mid.fromArray(data, i);
    if (!old) { data.set([way.x, way.y, way.z, wide], i); return; }
    const apart = mid.angleTo(way);
    if (apart + wide <= old) return;
    const now = Math.min(1.5, (apart + wide + old) / 2);
    mid.lerp(way, Math.min(1, (now - old) / Math.max(apart, 1e-3))).normalize();
    data.set([mid.x, mid.y, mid.z, now], i);
  }

  // Fill the table: where each berry is, and how far it has turned about the root of its stem.
  #show(world) {
    const { n, at, home, roots, data } = this;
    inv.copy(world).invert();
    for (let k = 0; k < n; k++) {
      mid.fromArray(at, 3 * k).applyMatrix4(inv).toArray(data, 4 * k);
      a_.fromArray(home, 3 * k).sub(b_.fromArray(roots, 3 * k)).normalize();
      q_.setFromUnitVectors(a_, mid.sub(b_).normalize()).toArray(data, 4 * (n + k));
    }
    this.map.needsUpdate = true;
  }
}
/** Distance from a point to a line between two others. */
const reach = (p, a, b) => {
  b_.copy(b).sub(a);
  const u = Math.max(0, Math.min(1, a_.copy(p).sub(a).dot(b_) / b_.lengthSq()));
  return a_.addScaledVector(b_, -u).length();
};

// How long a piece stays in the open hand, in seconds, before it goes back to its place.
const PAUSE = .16;

// Edge of the cells for which a Thicket remembers its nearest rods.
const CELL = .008;
/** Rods with round ends, seven numbers each, that fingers meet as one solid. */
class Thicket {
  constructor(rods) { this.rods = Float64Array.from(rods); this.cells = new Map(); }

  distance(x, y, z) {
    const i = Math.floor(x / CELL), j = Math.floor(y / CELL), k = Math.floor(z / CELL), key = (i * 1024 + j) * 1024 + k;
    let near = this.cells.get(key), best = Infinity, rod = 0;
    if (!near) {
      const far = [];
      for (let n = 0; n < this.rods.length; n += 7) far.push([n, this.#off(n, (i + .5) * CELL, (j + .5) * CELL, (k + .5) * CELL)]);
      const least = Math.min(...far.map(f => f[1])) + CELL * Math.sqrt(3);
      this.cells.set(key, near = far.filter(f => f[1] <= least).map(f => f[0]));
    }
    for (const n of near) { const d = this.#off(n, x, y, z); if (d < best) { best = d; rod = n; } }
    return this.#off(rod, x, y, z);
  }

  // Distance to one rod. Leaves the nearest point of its surface and the way out in x, y, z and nx, ny, nz.
  #off(n, x, y, z) {
    const o = this.rods, dx = o[n + 3] - o[n], dy = o[n + 4] - o[n + 1], dz = o[n + 5] - o[n + 2], r = o[n + 6];
    const t = Math.max(0, Math.min(1, ((x - o[n]) * dx + (y - o[n + 1]) * dy + (z - o[n + 2]) * dz) / (dx * dx + dy * dy + dz * dz)));
    const ex = x - o[n] - dx * t, ey = y - o[n + 1] - dy * t, ez = z - o[n + 2] - dz * t, l = Math.sqrt(ex * ex + ey * ey + ez * ez) || 1e-9;
    this.nx = ex / l; this.ny = ey / l; this.nz = ez / l;
    this.x = x - this.nx * (l - r); this.y = y - this.ny * (l - r); this.z = z - this.nz * (l - r);
    return l - r;
  }
}

/**
 * The pointer finds its way down between the fruit, where no hand can follow. So let it end where a ball of radius `r` on
 * its way there gets stuck: on what a finger would meet first. The distance stays as it was.
 */
const bridge = (bvh, r) => {
  const ray = bvh.ray.bind(bvh);
  bvh.ray = (ox, oy, oz, dx, dy, dz, max) => {
    const far = ray(ox, oy, oz, dx, dy, dz, max);
    if (far < .2 || far === Infinity) return far;          // the page also asks for the room behind the hand, from near by
    const out = bvh.nx * dx + bvh.ny * dy + bvh.nz * dz > 0 ? -r : r, x = bvh.x + out * bvh.nx, y = bvh.y + out * bvh.ny, z = bvh.z + out * bvh.nz;
    for (let i = 0, before = .2, gap = 1; i < 30 && gap > .0004; i++) {
      gap = bvh.distance(x - dx * before, y - dy * before, z - dz * before) - r;
      before = Math.max(0, before - gap);
    }
    return far;
  };
};

// The bunch as a cone, leaves and all: widest at this place, tapering by so much per metre up. And the room an apple with
// fingers round it needs beside that.
const TOWER = { at: new T.Vector3(.005, .06, -.023), wide: .068, taper: .47 }, ROOM = .054;

const APPLES = {
  AppleRedBack: { red: true, seed: 3.1, sun: 1.9 }, AppleRedFront: { red: true, seed: 17.4, sun: 1.2 }, AppleRedLeft: { red: true, seed: 41.7, sun: 2.4 },
  AppleGreenBack: { seed: 58.3, sun: 2.9 }, AppleGreenFront: { seed: 77.9, sun: 2.5 },
};

// Between its neighbours there is room for a finger, but not for one that still has to bend. So the fingers
// come down ready curled, each as the gap it goes into wants it, and only close the last bit.
const DOWN = [0, -1, 0];
const claw = (thumb, ...fingers) => {
  const hand = (thumb, bend) => { const [index, middle, ring, little] = fingers.map(bend); return pose({ thumb, index, middle, ring, little }); };
  return {
    mode: 'hold', hover: .05, seat: 0, start: hand(thumb, f => f),
    goal: hand([thumb[0], thumb[1] + 12, thumb[2] + 50, thumb[3], -60], ([m, spread, p, d]) => [m - 50, spread * .7, Math.min(108, p + 28), d - 16]),
  };
};

/**
 * Pinch a stalk. The forearm leaves towards `way`, counted in degrees from the right round the back, and climbs
 * by `rise`. The hand comes from above, or with a `roll` from behind and to the side.
 */
const pluck = (way, rise, roll, grip) => {
  const a = way * DEG2RAD, b = rise * DEG2RAD, axis = new T.Vector3(-Math.cos(a) * Math.cos(b), -Math.sin(b), Math.sin(a) * Math.cos(b));
  const dir = new T.Vector3(0, -1, 0).addScaledVector(axis, axis.y).applyAxisAngle(axis, roll * DEG2RAD).normalize();
  return pinchAt({ axis: axis.toArray(), dir: dir.toArray(), hinge: { axis: axis.toArray(), free: 1, drag: 2.2 }, ...grip });
};

// The camera while one apple is out of the basket.
const OUT = { yaw: .34, pitch: .36, dist: .98, target: [.01, .1, 0] };

export default {
  key: 'fruit', name: '果篮', url: 'assets/objects/fruit.glb',
  tips: {
    hold: '抓住篮沿，整篮水果一起提起来；也可以只拿一个苹果',
    pinch: '捏住葡萄梗，整串提起来轻轻晃；左边的红苹果能捏着果柄拎',
    touch: '摸摸苹果和藤编；葡萄一碰就轻轻晃，摸过的地方白霜会变淡',
  },
  mass: 1.1, scale: .17, snap: .03, hz: 3.2, damp: .62, pull: 8, lift: .09,
  view: { yaw: .34, pitch: .38, dist: .82, target: [0, .055, 0] },
  lifted: { yaw: .34, pitch: .34, dist: 1.02, target: [0, .125, 0] },
  body: { com: [0, .035, 0] },
  soft: { press: 0 }, stroke: { smooth: .05 },
  grips: [
    { // Four fingers inside the rim, the thumb outside.
      mode: 'hold', tip: '抓住篮沿，整篮一起提起来', at: [-.151, .038, -.02], hover: .05,
      palm: { pos: [-.2266, .1341, -.0663], fingers: [.8108, -.309, .4971], palm: [-.2634, -.9511, -.1615] },
      start: pose({ thumb: [-88, -3, -38, -15, -10], index: [-32, 3, 52, -14], middle: [-32, 0, 52, -14], ring: [-30, -3, 50, -14], little: [-12, -7, 46, -14] }),
      goal: pose({ thumb: [-88, 1, 30, -15, 20], index: [-80, 2, 84, -30], middle: [-80, 0, 84, -30], ring: [-80, -2, 84, -30], little: [-80, -5, 84, -30] }),
    },
    {
      part: 'AppleRedFront', mass: .19, approach: DOWN, tip: '五指罩住红苹果，从篮里拿出来', lift: .1, hz: 6, damp: .8, pull: 11, lifted: OUT,
      at: [.076, .047, .045], palm: { pos: [.0392, .1561, .0576], fingers: [.857, -.515, -.015], palm: [-.515, -.8572, .009] },
      ...claw([-88, -36, -20, -8, -45], [-4, 12, 95, -28], [-4, 5, 95, -12], [-12, -8, 49, -28], [-20, -14, 25, -12]),
    },
    {
      part: 'AppleGreenFront', mass: .19, approach: DOWN, tip: '五指罩住青苹果，从篮里拿出来', lift: .1, hz: 6, damp: .8, pull: 11, lifted: OUT,
      at: [-.017, .046, .052], palm: { pos: [-.0486, .156, .0538], fingers: [.7745, -.5736, .2667], palm: [-.5423, -.8192, -.1867] },
      ...claw([-88, -36, -20, -8, -45], [-20, 12, 61, -12], [-20, 5, 49, -44], [-20, -8, 49, -12], [-12, -14, 25, -28]),
    },
    // So high up a hand from above would be out of the picture, and the page would pull it down, grapes and all.
    pluck(185, 3, -38, {
      part: ['Grapes', 'GrapeStem', 'GrapeLeaf'], mass: .45, tip: '捏住葡萄梗，整串提起来', lift: .115, hz: 2.6, damp: .5, pull: 9,
      at: [.0009, .166, -.0192], width: .0045, lifted: { yaw: .34, pitch: .3, dist: 1.13, target: [0, .143, 0] },
      others: { middle: [-34, 2, 78, -40], ring: [-38, 0, 88, -46], little: [-40, -4, 92, -50] },
      body: { com: [.0015, .075, -.0205] },      // the berries, not the leaves beside them, say how it hangs
    }),
    pluck(172, 24, 0, {
      part: 'AppleRedLeft', mass: .19, tip: '捏住果柄，把苹果拎起来', lift: .095, hz: 3, damp: .5, pull: 10, lifted: { yaw: .34, pitch: .36, dist: 1.06, target: [0, .115, 0] },
      at: [-.091, .0935, .0443], width: .0025, others: { middle: [-22, 2, 52, -24], ring: [-24, 0, 62, -32], little: [-26, -4, 66, -34] },
    }),
  ],
  finish(m) {
    const { name } = m;
    if (name.startsWith('Apple')) { m.clearcoat = .62; m.clearcoatRoughness = .24; m.specularIntensity = .25; m.userData.mirror = .16; }
    if (name === 'Grape') { m.ior = 1.38; m.userData.mirror = .12; }
    if (name === 'Willow') m.specularIntensity = .6;
    if (name === 'Leaf') m.specularIntensity = .55;
  },
  build({ root, spec }) {
    const hooks = new Map(), at = name => root.getObjectByName(name), apples = [];
    root.updateMatrixWorld(true);
    for (const name of Object.keys(APPLES)) {
      let mesh = null;
      at(name).traverse(o => { if (o.isMesh && o.material.name.startsWith('Apple')) mesh = o; });
      const middle = new T.Vector3().setFromMatrixPosition(mesh.matrixWorld);
      apples.push({ mesh, middle, far: Math.hypot(middle.x - TOWER.at.x, middle.z - TOWER.at.z), lone: { value: 0 } });
    }
    const bunch = new Bunch(at('Grapes'), apples), thin = [new Thicket(at('Grapes').userData.solid)];
    const led = new T.Vector3(), side = new T.Vector3();
    let flight = null, bridged = null;
    root.traverse(o => {
      if (!o.isMesh) return;
      const { name } = o.material;
      hooks.set(o, name === 'Willow' ? rods('willow') : name === 'Leaf' ? leaf : name === 'Grape' ? grape(bunch.uniforms, bunch.n)
        : name.startsWith('Apple') ? apple(APPLES[o.parent.name], apples.find(a => a.mesh === o).lone)
        : o.name === 'GrapeStem' ? [rods('twig'), stalk(bunch.uniforms)] : rods('twig'));
      if (name === 'Grape' || o.name === 'GrapeStem') o.customDepthMaterial = shadow(name === 'Grape' ? BALL : STEM, bunch.uniforms);
      // Shadows need the real mesh: a simplified one fills the weave and tears the leaves.
      o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };
    });
    return {
      hooks,
      update(dt, play) {
        const { contact } = play.item;
        if (play.mode === 'touch') {
          // A stroking finger would pass through stalks and leaves, between the points it feels with.
          contact.solids = thin;
          if (bridged !== play.item.bvh) bridge(bridged = play.item.bvh, .012);
        } else if (contact.solids === thin) contact.solids = null;
        for (const a of apples) a.lone.value = play.part?.has(a.mesh) ? smoothstep(play.raised(), 0, .05) : 0;
        // A piece in the hand does not quite go where the pointer says, but `led` beside it.
        const { hold } = play.item.body, apple = apples.find(a => play.part?.has(a.mesh));
        if (!hold) { led.set(0, 0, 0); side.set(0, 0, 0); }
        else if (apple) {
          // An apple goes round the grapes. Where it hangs once it is quiet counts: a hand that gave way to its swinging would keep it going.
          b_.copy(apple.middle).sub(hold.grip).applyQuaternion(play.item.body.quiet().q).add(hold.goal).sub(led);
          b_.sub(a_.copy(TOWER.at).applyMatrix4(play.stood));
          const far = Math.hypot(b_.x, b_.z), need = Math.min(apple.far, TOWER.wide - TOWER.taper * Math.max(0, b_.y) + ROOM);
          // Right above them every way is as short as another: it keeps the side it is on, and turns to the other instead of jumping.
          a_.set(b_.x, 0, b_.z).addScaledVector(side, .03);
          if (side.lengthSq()) {
            const slow = Math.max(.02, 1 - smoothstep(far, need, 1.8 * need)), turn = Math.atan2(side.z * a_.x - side.x * a_.z, side.dot(a_));
            side.applyAxisAngle(UP, clamp(turn * (1 - Math.exp(-7 * dt / slow)), -9 * dt / slow, 9 * dt / slow));
          } else side.copy(a_).normalize();
          play.aim.sub(led).add(led.copy(side).multiplyScalar(Math.max(far, need)).sub(b_.setY(0)));
        } else if (play.part) {
          // Until the camera has stepped back the page keeps the hand in the picture. It draws it down the screen, which is
          // also towards the viewer, and the bunch through the apples in front. So aim as much farther back.
          const near = b_.copy(play.aim).sub(hold.goal).dot(play.studio.camera.getWorldDirection(a_).setY(0).normalize());
          play.aim.sub(led).add(led.copy(a_).multiplyScalar(near));
        }
        // A piece that is let go flies home at once, through the fingers. It has to wait until they are open.
        if (play.rising !== flight) { flight = play.rising; if (flight && play.part) flight.t = -PAUSE; }
        // Berries yield to a finger that presses, the rest of the fruit does not.
        const soft = play.stroking > .5 && play.contacts.length && play.contacts.every(c => bunch.owner(c.point) >= 0);
        spec.soft.press = damp(spec.soft.press, soft ? -.003 : 0, soft ? 5 : 30, dt);
        return bunch.update(dt, play);
      },
      dispose: () => bunch.map.dispose(),
    };
  },
};
