// 藤编椅: an armchair with an oval cane back, 103 cm tall. +Z faces the viewer.
//
// The cane is woven in the pixel shader. The model has only two smooth sheets there; every pixel
// follows its line of sight in between and finds which of the six sets of strands it meets.
// So each strand has its width, its rounding and its place over or under the others at any
// distance, one really sees through the holes, and fingers glide over it without catching.
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, wrapAt } from '../grips.js';
import { CAPS } from '../fur.js';
import { bvhOf } from '../bvh.js';
import { bar } from '../contact.js';
import { NOISE } from '../kit/noise.js';
import { hook, RIM, shared } from '../studio.js';

const { clamp, damp, smoothstep, DEG2RAD: RAD } = T.MathUtils;

// ---------------------------------------------------------------- giving way under the fingers

// Where a skin pushed in by the hand ends up: it lies on each finger's curve and eases out around it.
const GIVE = `
  uniform vec4 capA[${CAPS}], capB[${CAPS}], handBall;
  /** One ball of radius \`r\`, its middle at \`v\` from here: how far it pushes this place in, and how steeply. */
  void press(vec3 v, float r, vec3 n, float wide, float deep, inout float sum, inout vec3 tilt) {
    float h = dot(v, n), sink = r + .0010 - h;
    if (sink <= 0. || sink > deep) return;
    vec3 side = v - n * h; float l = length(side);
    float edge = sqrt(wide * wide + 2. * sink * r) - wide, s = l < edge ? sink - l * l / (2. * r) : (sink - edge * edge / (2. * r)) * exp((edge - l) / wide);
    float slope = l < edge ? l / r : s / wide;
    s *= 100. * (1. - smoothstep(.75, 1., sink / deep));
    float k = s * s * s; k *= k * s;
    sum += k * s; tilt += k * slope * side / max(l, 1e-5);
  }
  /** How far \`p\` is pushed in against its normal. \`wide\` is how far around a finger that reaches; a finger
      more than \`deep\` below the skin is on the other side of the thing and does not push here. */
  float give(vec3 p, vec3 n, float wide, float deep, out vec3 tilt) {
    tilt = vec3(0.);
    if (distance(p, handBall.xyz) > handBall.w + 3. * wide) return 0.;
    float sum = 0.;
    for (int i = 0; i < ${CAPS}; i++) {
      float r = capA[i].w;
      if (r <= 0.) continue;
      vec3 a = capA[i].xyz, d = capB[i].xyz - a;
      press(a + d * clamp(dot(p - a, d) / max(dot(d, d), 1e-8), 0., 1.) - p, r, n, wide, deep, sum, tilt);
      press(capB[i].xyz - p, r, n, wide, deep, sum, tilt);        // a finger standing on its tip is deepest there
    }
    if (sum < 1e-12) { tilt = vec3(0.); return 0.; }
    float s = pow(sum, .125);                    // a smooth maximum over the fingers
    tilt /= pow(s, 7.);
    return s * .01;
  }`;

// ---------------------------------------------------------------- cane

const WEAVE = `
  const float P = 12.7, S = 1.75;                // one mesh of the pattern and half the gap of a pair, millimetres
  float dice(float a, float b) { return fract(sin(a * 12.9898 + b * 78.233) * 43758.5453); }
  /** The sets: two upright, two level, two diagonal. Which way they are counted, how far apart, where they begin, how wide. */
  void family(int i, out vec2 n, out float gap, out float from, out float wide) {
    n = i < 2 ? vec2(1., 0.) : i < 4 ? vec2(0., 1.) : vec2(.70710678, i == 4 ? -.70710678 : .70710678);
    gap = i < 4 ? P : P * .70710678; from = i < 4 ? (i == 0 || i == 2 ? S : -S) : .5 * gap; wide = i < 4 ? 2.15 : 2.45;
  }
  /** Height of a strand's middle at q, and how steeply it climbs: over one of a pair, under the other. */
  vec2 lie(int i, vec2 q) {
    if (i < 4) {
      float c = i < 2 ? q.y : q.x; c -= P * floor(c / P + .5);
      float a = exp(-(c - S) * (c - S) / 2.4), b = exp(-(c + S) * (c + S) / 2.4);
      return (i == 0 || i == 3 ? -.42 : .42) * vec2(a - b, (-(c - S) * a + (c + S) * b) / 1.2);
    }
    float t = 6.2831853 * q.x / P;
    return (i == 4 ? .84 : -.84) * vec2(cos(t), -.35 * sin(t));
  }
  /** Share of a pixel \`px\` wide that a strand covers when its middle is \`off\` away. */
  float cover(float off, float wide, float gap, float px) {
    float c = clamp(min(off + .5 * wide, .5 * px) - max(off - .5 * wide, -.5 * px), 0., px) / px;
    return mix(c, wide / gap, smoothstep(.45, .95, px / gap));
  }
  /** Which strand of its set, how far off its middle, how far along, its own width. */
  vec4 strand(int i, vec2 q, float sheet) {
    vec2 n; float gap, from, wide;
    family(i, n, gap, from, wide);
    float a = dot(n, q) - from, k = floor(a / gap + .5), s = dot(vec2(-n.y, n.x), q), id = dice(k + 37. * float(i), sheet);
    return vec4(id, a - k * gap - .34 * (id - .5) - .13 * sin(s * .06 + 40. * id), s, wide * (.92 + .16 * fract(id * 7.13)));
  }`;

const cane = own => hook('rattan-cane', s => {
  Object.assign(s.uniforms, own);
  s.vertexShader = `attribute vec2 uv1; varying vec2 vSheet, vPiece; varying vec3 vRight, vOver, vFace;\n${GIVE}\n` + s.vertexShader
    .replace('#include <beginnormal_vertex>', `
      vec3 out0 = normal * (2. * uv1.x - 1.), dip, bulge;
      float hold = 1. - smoothstep(.62, .97, length(uv / vec2(.2028, .2386)));   // the frame holds the edge
      float sunk = give(position + out0 * .0028 * (1. - uv1.x), out0, .045, .0075, dip) - give(position - out0 * .0028 * uv1.x, -out0, .045, .0075, bulge);
      out0 = normalize(out0 + (dip - bulge) * hold);
      vec3 objectNormal = out0 * (2. * uv1.x - 1.);`)
    .replace('#include <begin_vertex>', `
      vec3 transformed = position - out0 * sunk * hold;
      vSheet = uv * 1000.; vPiece = uv1;
      vec3 right0 = normalize(vec3(1., 0., 0.) - out0 * out0.x);
      vRight = normalMatrix * right0; vOver = normalMatrix * cross(out0, right0); vFace = normalMatrix * normal;`);
  s.fragmentShader = `varying vec2 vSheet, vPiece; varying vec3 vRight, vOver, vFace;\n${NOISE}\n${WEAVE}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `#include <color_fragment>
      vec3 sheetX = normalize(vRight), sheetY = normalize(vOver), sheetZ = normalize(vFace), sight = normalize(vViewPosition);
      float front = 2. * vPiece.x - 1., up = max(dot(sight, sheetZ), .12);
      // How far the line of sight moves over the sheet for every millimetre it goes in.
      vec2 go = -vec2(dot(sight, sheetX), dot(sight, sheetY)) / up, jx = dFdx(vSheet), jy = dFdy(vSheet);
      float z[6], c[6], e[6]; vec2 slope[6]; vec3 tone[6];
      float fine = max(length(jx), length(jy));
      for (int i = 0; i < 6; i++) {
        vec2 n; float gap, from, wide;
        family(i, n, gap, from, wide);
        vec2 q = vSheet + go * 1.4, h = lie(i, q) * front;
        q = vSheet + go * (1.4 - h.x);
        h = lie(i, q) * front;
        q = vSheet + go * (1.4 - h.x);
        vec4 b = strand(i, q, vPiece.y);
        float crown = front > 0. ? .24 : .08, x = clamp(2. * b.y / b.w, -1., 1.);
        b.y -= dot(n, go) * crown * (1. - x * x);
        x = clamp(2. * b.y / b.w, -1., 1.);
        float px = max((abs(dot(jx, n)) + abs(dot(jy, n))) * mix(1., .7, still), .02);
        z[i] = h.x + crown * (1. - x * x * x * x);
        c[i] = cover(b.y, b.w, gap, px);
        e[i] = abs(b.y) - .5 * b.w;
        slope[i] = n * crown * (x + 3. * x * x * x) / (.5 * b.w) - vec2(-n.y, n.x) * h.y;         // flat strips with rounded edges
        // Every strand is its own piece of bark: golden, honey or straw, with fibres along it and a joint now and then.
        float id2 = fract(b.x * 31.7), run = b.z + 900. * b.x, joint = abs(fract(run / 210.) - .5) * 210.;
        float fibre = mix(.5, cloud(vec3(b.y * 5.5, run * .11, b.x * 50.)), 1. - smoothstep(.12, .5, px)), patch_ = cloud(vec3(run * .021, b.x * 90., 3.));
        vec3 t = mix(vec3(.33, .150, .040), vec3(.63, .37, .150), clamp(.52 + .62 * (b.x - .5) + .5 * (patch_ - .5) + .55 * (fibre - .5), 0., 1.));
        t = mix(t, vec3(.46, .30, .145), .45 * id2 * id2);
        t *= 1. - .5 * exp(-joint * joint / 1.1) + .1 * exp(-(joint - 3.) * (joint - 3.) / 6.);
        t *= 1. - .3 * smoothstep(.55, 1., abs(x)) * (1. - smoothstep(.3, 1.2, px));
        tone[i] = front > 0. ? t : mix(t, vec3(.60, .43, .235), .62) * (.86 + .28 * fibre);
      }
      float through = 1., gloss = 0., near = 0.; vec3 sum = vec3(0.); vec2 bend = vec2(0.);
      for (int i = 0; i < 6; i++) {
        float seen = c[i], shade = 1.;
        for (int j = 0; j < 6; j++) if (j != i && z[j] > z[i]) {
          seen *= 1. - c[j];
          shade *= 1. - .62 * (1. - smoothstep(-.1, 1.5, e[j])) * smoothstep(.1, .5, z[j] - z[i]);     // the strand above keeps the light off
        }
        through *= 1. - c[i];
        float w = seen * shade * mix(.72, 1., smoothstep(-1.1, .5, z[i]));
        sum += seen * tone[i]; near += w; bend += seen * slope[i];
      }
      float full = max(1. - through, 1e-4);
      near /= full; bend /= full;
      diffuseColor.rgb = sum / full;
      diffuseColor.a = 1. - through;
      // Hands and backs have polished the middle; near the frame the old varnish has gone brown.
      float rim = smoothstep(.55, 1.02, length(vSheet / vec2(202., 238.)));
      diffuseColor.rgb *= mix(vec3(1.), vec3(.76, .66, .54), rim * (.55 + .45 * cloud(vec3(vSheet * .035, 7.))));
      if (diffuseColor.a < (still > .5 ? ign(gl_FragCoord.xy + 5.588238 * noiseSeed + 17.) : .06)) discard;`)
    .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
      roughnessFactor = front > 0. ? .28 + .2 * cloud(vec3(vSheet * .06, 2.)) + .12 * rim : .72;
      roughnessFactor = sqrt(roughnessFactor * roughnessFactor + .16 * smoothstep(.5, 3.5, fine));`)
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      normal = normalize(sheetX * bend.x + sheetY * bend.y + sheetZ);`)
    .replace('#include <aomap_fragment>', `#include <aomap_fragment>
      reflectedLight.indirectDiffuse *= near; reflectedLight.directDiffuse *= mix(near, 1., .25);
      reflectedLight.indirectSpecular *= near * near;
      // The strands are thin: light from the other side glows through.
      vec3 glow = getIBLIrradiance(-sheetZ) * (1. - still);
      for (int i = 0; i < NUM_DIR_LIGHTS; i++) glow += directionalLights[i].color * max(0., -dot(sheetZ, directionalLights[i].direction));
      reflectedLight.directDiffuse += .3183 * .24 * glow * diffuseColor.rgb * vec3(1.1, .85, .55) * near;`);
});

/** The holes let light through, so the shadow has them too. */
function caneShadow(own) {
  const m = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking });
  m.customProgramCacheKey = () => 'rattan-cane-depth';
  m.onBeforeCompile = s => {
    Object.assign(s.uniforms, own);
    s.vertexShader = 'attribute vec2 uv1; varying vec2 vSheet, vPiece;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvSheet = uv * 1000.; vPiece = uv1;');
    s.fragmentShader = `varying vec2 vSheet, vPiece;\n${WEAVE}\n` + s.fragmentShader.replace('#include <map_fragment>', `
      float through = 1.;
      for (int i = 0; i < 6; i++) {
        vec2 n; float gap, from, wide;
        family(i, n, gap, from, wide);
        vec4 b = strand(i, vSheet, vPiece.y);
        through *= 1. - cover(b.y, b.w, gap, max(abs(dot(dFdx(vSheet), n)) + abs(dot(dFdy(vSheet), n)), .02));
      }
      if (1. - through < fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715))))) discard;`);
  };
  return m;
}

// ---------------------------------------------------------------- wood

const wood = hook('rattan-wood', s => {
  s.vertexShader = 'attribute vec2 uv1; varying vec3 vGrain; varying vec4 vMark; varying float vOpen;\n' + s.vertexShader
    .replace('#include <begin_vertex>', `#include <begin_vertex>
      vGrain = vec3(uv.x, uv1.x, uv.y) * 1000.; vMark = vec4(color.rgb, uv1.y);
      // The cushion, a box, keeps the lamp behind the chair off the rail. In live frames the shadow map loses it: it knows only what is nearest to the lamp, the posts.
      vec3 lamp = transpose(mat3(modelMatrix)) * vec3(${RIM.dir.toArray().map(x => x.toFixed(4))}), a = (vec3(-.232, .427, -.219) - position) / lamp, b = (vec3(.232, .473, .253) - position) / lamp, from = min(a, b), to = max(a, b);
      vOpen = 1. - smoothstep(0., .02, min(to.x, min(to.y, to.z)) - max(max(from.x, 0.), max(from.y, from.z)));`);
  s.fragmentShader = `varying vec3 vGrain; varying vec4 vMark; varying float vOpen;\n${NOISE}
    // At a glancing angle the big lamp behind the chair would turn the tops of the arms white. Old varnish does not mirror that well.
    vec3 dull(vec3 c) { float most = max(c.r, max(c.g, c.b)); return c / sqrt(1. + most * most / .06); }\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      // Solid wood, bent along each member: x and y across it, z along it, millimetres.
      vec3 g = vGrain + vec3(0., 0., 5000. * vMark.w);
      float px = max(length(dFdx(vGrain)), length(dFdy(vGrain))), id = vMark.w * 40.;
      // The tree's middle lies beside the piece and wanders, which bends the rings into long flames.
      vec2 heart = 46. * vec2(cos(id), sin(id)) + 5. * vec2(cloud(vec3(g.z * .011, id, 1.)) - .5, cloud(vec3(g.z * .009, id, 5.)) - .5) * 3.;
      float r = length(g.xy + heart) * .42 + .9 * cloud(vec3(g.xy * .12, g.z * .02)), f = fract(r), wr = fwidth(r);
      float late = smoothstep(.25, .9, f) * (1. - smoothstep(.93, 1., f));
      late = mix(late, .42, smoothstep(.25, .7, wr));
      float fibre = cloud(vec3(g.xy * 1.9, g.z * .045)), flame = cloud(vec3(g.xy * .22, g.z * .012));
      // Pores: short dark dashes along the grain.
      vec3 cell = vec3(g.xy / .42, g.z / 7.);
      cell.z += grain(vec3(floor(cell.xy), 3.)) * 9.;
      float pore = step(.86, grain(floor(cell))) * (1. - smoothstep(.2, .55, px));
      float hollow = 1. - smoothstep(.12, .47, vMark.x), edge = smoothstep(.60, .92, vMark.x), rubbed = vMark.z;
      float scuff = smoothstep(.35, .75, cloud(vec3(g.xy * .16, g.z * .05) + 9.) * .75 + .35 * fibre);
      vec3 dark = vec3(.032, .0110, .0050), mid = vec3(.098, .0335, .0118), pale = vec3(.270, .122, .046);
      vec3 tone = mix(mid, dark, .75 * late * (.6 + .4 * fibre)) * (.68 + .62 * flame) * (.86 + .28 * fibre);
      tone = mix(tone, dark * .7, .55 * pore);
      tone = mix(tone, pale * (.8 + .4 * fibre), clamp(edge * (.25 + .75 * scuff) * (.62 + .3 * rubbed) + .16 * rubbed * scuff, 0., 1.));
      tone = mix(tone, vec3(.014, .0062, .0036), .8 * hollow);
      // Joints: a dark line where two members meet, and old polish gathered beside it.
      float gap = abs(vMark.y - .5) * 24., line = 1. - smoothstep(.10, .10 + max(.22, px), gap);
      tone *= 1. - .45 * exp(-gap * .55);
      tone = mix(tone, vec3(.006, .003, .002), .9 * line * min(1., .4 / max(px, .4)));
      // Sawn across, the wood has drunk its polish: darker and dull.
      float sawn = smoothstep(.5, .9, abs(normalize(cross(dFdx(vGrain), dFdy(vGrain))).z));
      diffuseColor.rgb = tone * (1. - .3 * sawn);`)
    .replace('#include <lights_fragment_begin>', T.ShaderChunk.lights_fragment_begin.replace('directLight.color *= lit[ i ];', 'if ( UNROLLED_LOOP_INDEX == 1 ) lit[ i ] *= mix( vOpen, 1., still );\n$&'))
    .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
      float haze = cloud(g * vec3(.05, .05, .012) + 20.);
      roughnessFactor = clamp(.46 + .16 * (haze - .5) + .22 * hollow + .08 * edge * scuff - .06 * rubbed + .2 * sawn, .3, .85);`)
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      // Shaped with a spokeshave, never quite even; and the lacquer has sunk into the grain a little.
      vec3 wave = swell(vGrain, .16) * .020 + swell(vGrain, .55) * .012;
      vec3 sag = vec3((fibre - .5) * .05 * (1. - smoothstep(.15, .6, px)));
      normal = normalize(normal + (viewMatrix * vec4(wave + sag, 0.)).xyz * (1. - .5 * rubbed));`)
    .replace('#include <clearcoat_normal_fragment_maps>', '#include <clearcoat_normal_fragment_maps>\nclearcoatNormal = normalize(mix(clearcoatNormal, normal, .7));')
    .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
      // What is left of the varnish: gone from the hollows, thin on the edges, and worn in long streaks elsewhere.
      float worn = smoothstep(.25, .75, .6 * cloud(vec3(g.xy * .45, g.z * .016) + 40.) + .4 * cloud(vec3(g.xy * 1.3, g.z * .03) + 60.));
      material.clearcoat *= (1. - .8 * hollow) * (1. - .45 * edge * scuff) * (1. - line) * (1. - .6 * worn) * (1. - .8 * sawn);
      material.clearcoatRoughness = clamp(material.clearcoatRoughness + .16 * (haze - .4) + .1 * scuff * edge + .14 * worn - .04 * rubbed, .08, .6);`)
    .replace('#include <aomap_fragment>', `#include <aomap_fragment>
      // In a corner, or right beside the cushion, no lamp is mirrored.
      float away = 1. - .9 * exp(-gap * .24);
      reflectedLight.directSpecular *= away; reflectedLight.indirectSpecular *= away; clearcoatSpecularDirect *= away; clearcoatSpecularIndirect *= away;
      clearcoatSpecularIndirect = dull(clearcoatSpecularIndirect); reflectedLight.indirectSpecular = dull(reflectedLight.indirectSpecular);`);
});

// ---------------------------------------------------------------- linen and reed

// Stuffing only ever goes down: a hollow round every finger, and for the seat a wide one under the whole hand.
const SETTLE = `${GIVE}
  uniform vec4 bowl;                             // the wide one: x, z, how far around, how deep
  /** How far the cloth at p goes down. \`tilt\` is how its normal leans over then, \`sunk\` the fingers' share. */
  float settle(vec3 p, out vec3 tilt, out float sunk) {
    bool pad = p.y > .6;
    vec2 o = (p.xz - bowl.xy) / bowl.z;
    float loose = pad ? 1. : smoothstep(.428, .470, p.y), low = pad ? 0. : loose * bowl.w * exp(-dot(o, o));      // the bottom stays where it lies
    sunk = loose * give(p - vec3(0., low, 0.), vec3(0., 1., 0.), pad ? .010 : .015, pad ? .0075 : .028, tilt);
    tilt -= 2. * low / bowl.z * vec3(o.x, 0., o.y);
    return low + sunk;
  }`;

const linen = own => hook('rattan-linen', s => {
  Object.assign(s.uniforms, own);
  s.vertexShader = `attribute vec2 uv1; varying vec2 vCloth, vSeam; varying vec3 vRest, vUp;\n${SETTLE}\n` + s.vertexShader
    .replace('#include <begin_vertex>', `
      vec3 lean; float sunk, down = settle(position, lean, sunk);
      vec3 transformed = position - vec3(0., down, 0.);
      vCloth = uv * 1000.; vSeam = vec2(uv1.x * 1000., uv1.y); vRest = position; vUp = normal;`);
  s.fragmentShader = `varying vec2 vCloth, vSeam; varying vec3 vRest, vUp; uniform mat3 normalMatrix;\n${SETTLE}\n${NOISE}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `#include <color_fragment>
      bool cord = abs(vSeam.y - .5) < .1;
      vec2 q = cord ? mat2(.7071, -.7071, .7071, .7071) * vCloth : vCloth;                // the piping is cut on the bias
      // Uneven hand-spun yarn: threads wander and change their thickness.
      vec2 t = q / .92 + .55 * (vec2(cloud(vec3(q * .07, 1.)), cloud(vec3(q * .07, 8.))) - .5), k = floor(t), tx = dFdx(t), ty = dFdy(t);
      float px = max(length(tx), length(ty)), near = 1. - smoothstep(mix(.26, .6, still), mix(.62, 1.5, still), px);
      bool warp = mod(k.x + k.y, 2.) < .5;
      float yarn = warp ? k.x : k.y + 500., slub = cloud(vec3((warp ? t.y : t.x) * .16, yarn * 3.7, 2.)), own_ = grain(vec3(yarn, 4., 9.)), low = 0.;
      // From close by a thread is three pixels wide. A live frame looks at four places around each, or its rows would draw rings.
      vec2 dent = vec2(0.);
      for (int i = 0; i < 4; i++) {
        vec2 o = (i == 0 ? vec2(.19, .56) : i == 1 ? vec2(-.56, .19) : i == 2 ? vec2(-.19, -.56) : vec2(.56, -.19)) * (1. - still), at = t + tx * o.x + ty * o.y, c = floor(at), f = at - c - .5;
        bool over = mod(c.x + c.y, 2.) < .5;
        if (!over) f = f.yx;                       // f: across the thread on top, and along it
        vec2 rise = vec2(-2.1 * f.x, -1.05 * sin(3.1416 * f.y));
        dent += .25 * (over ? rise : rise.yx);
        low += .25 * (1. - smoothstep(.12, .5, f.x * f.x * 1.7 + f.y * f.y * .55));
      }
      dent *= (.75 + .5 * slub) * near;
      // From further away only the thicker yarns still show, as faint streaks both ways, each as long as it is wider than a pixel.
      vec2 streak = vec2(0.);
      for (int i = 0; i < 2; i++) {
        float k = i == 0 ? .62 : .24;
        streak += (vec2(cloud(vec3(q.x * k, q.y * k * .035, 3. + float(i))), cloud(vec3(q.x * k * .035, q.y * k, 6. + float(i)))) - .5) * (1. - smoothstep(.25, .75, k * px * mix(1.6, 1., still)));
      }
      diffuseColor.rgb = vec3(.610, .550, .455) * (1. + .11 * (streak.x + streak.y)) * (.97 + .06 * cloud(vec3(vCloth * .016, 12.)));
      diffuseColor.rgb *= mix(.92, mix(.60, 1.06, low) * (.93 + .14 * own_) * (.94 + .16 * slub), near);
      float seam = max(vSeam.x, 0.), tuck = cord ? 0. : exp(-seam / 2.6);
      diffuseColor.rgb *= 1. - .42 * tuck;
      vec3 lean; float sunk; settle(vRest, lean, sunk);`)
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      {
        // Around a finger the cloth is drawn into folds that run towards it.
        vec3 to = lean / max(length(lean), 1e-5); float turn = atan(to.z, to.x), taut = clamp(sunk / .008, 0., 1.);
        lean += cross(vec3(0., 1., 0.), to) * sin(5. * turn + 2.2 * sin(2. * turn + 1.)) * .9 * taut * (1. - taut);
        normal = normalize(normal + normalMatrix * lean * max(normalize(vUp).y, 0.));
        // The threads' own slope, laid along the cloth, and the little puckers the seam draws.
        vec3 dx = dFdx(-vViewPosition), dy = dFdy(-vViewPosition); vec2 ux = dFdx(vCloth), uy = dFdy(vCloth);
        float det = ux.x * uy.y - uy.x * ux.y; det = abs(det) < 1e-9 ? 1e-9 : det;
        vec3 a = normalize(dx * uy.y - dy * ux.y) * sign(det), b = normalize(dy * ux.x - dx * uy.x) * sign(det);
        if (cord) dent = mat2(.7071, .7071, -.7071, .7071) * dent;
        float pucker = vSeam.y > .2 && vSeam.y < .3 ? vCloth.x : vSeam.y > .7 ? vCloth.x - vCloth.y : atan(vCloth.y, vCloth.x) * 215.;
        pucker = cord ? 0. : .5 * swell(vec3(pucker, 0., 0.), .5).x * exp(-seam / 9.);
        normal = normalize(normal + .42 * (1. - tuck) * (a * dent.x + b * dent.y) + (a + b) * .5 * pucker);
      }`)
    .replace('#include <aomap_fragment>', `#include <aomap_fragment>
      reflectedLight.indirectDiffuse *= (1. - .35 * tuck) * (1. - .5 * smoothstep(0., .012, sunk)); reflectedLight.directDiffuse *= 1. - .2 * smoothstep(.002, .012, sunk);`);
});

const reed = hook('rattan-reed', s => {
  s.vertexShader = 'attribute vec2 uv1; varying vec3 vReed;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvReed = vec3(uv.x, uv1.x, uv.y) * 1000.;');
  s.fragmentShader = `varying vec3 vReed;\n${NOISE}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      float px = max(length(dFdx(vReed)), length(dFdy(vReed)));
      float fibre = mix(.5, cloud(vec3(vReed.xy * 3.6, vReed.z * .05)), 1. - smoothstep(.3, .9, px)), patch_ = cloud(vec3(vReed.xy * .3, vReed.z * .02));
      diffuseColor.rgb = mix(vec3(.30, .145, .046), vec3(.58, .35, .150), clamp(.5 + .7 * (fibre - .5) + .7 * (patch_ - .5), 0., 1.));
      diffuseColor.rgb *= mix(.45, 1., smoothstep(-.6, 1.3, vReed.y));                    // old glue and polish along both sides`)
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = .36 + .22 * patch_;');
});

// ---------------------------------------------------------------- the chair

const TIPS = [6, 10, 14, 18, 22];                // the last link of every finger
const MIDDLE = new T.Vector3(0, .75, -.2628), FACE = new T.Vector3(0, .1733, .9849);        // the oval back: its middle and the way it looks
const rim = a => [.218 * Math.cos(a * RAD), .75 + .25 * Math.sin(a * RAD), -.2628 - .044 * Math.sin(a * RAD)];              // the middle of its frame
// What stands around the seat, for hands that press into the cushion but not into the wood: supports, posts, arms, the foot of the oval.
const RAILS = [
  [[.2408, .618, .1835], [.2388, .580, .1885], .0125], [[.2388, .580, .1885], [.2300, .503, .155], .0130], [[.2300, .503, .155], [.2264, .426, .169], .0135],
  [[.1750, .411, -.2066], [.1742, .572, -.229], .0148], [[.1998, .6234, -.2348], [.2280, .6355, -.144], .013], [[.2218, .6355, -.144], [.2342, .6357, .129], .0115], [[.2342, .6355, -.144], [.2442, .6357, .129], .0115], [[.2392, .6357, .129], [.2418, .6205, .1865], .013],
  ...[270, 285, 300, 316].map((a, i, all) => [rim(a), rim(all[i + 1] ?? 334), .0165]),
];
const FRAME = { yaw: -.36, pitch: .13, dist: 3.42, target: [0, .36, 0] };

export default {
  key: 'rattan-chair', name: '藤编椅', url: 'assets/objects/rattan-chair.glb',
  tips: { hold: '握住扶手前端的弯木，一只手把整把椅子提起来', pinch: '捏住靠背的木框边，整把椅子吊在指尖上转着晃', touch: '摸摸藤面和木框；按住软坐垫，手会陷下去' },
  mass: 3, scale: .56, snap: .06, hz: 1.15, damp: .3, pull: 8, speed: 2, lift: .16,
  view: FRAME, lifted: { yaw: -.34, pitch: .08, dist: 4.2, target: [0, .52, 0] },
  body: { com: [0, .47, .01], upright: 4, steady: true },
  soft: { touch: 0, press: 0, grip: 0 },
  collide: m => m.name !== 'CaneBehind',
  grips: [
    // By the arm on the viewer's right: the forearm leaves to that side and the cane stays in view.
    wrapAt({ at: [.2396, .6345, .139], axis: [.03, .08, -1], palm: [.5, -.86, 0], radius: .0155, wrist: [0, 8], thumb: [-30, 0, -30, -8, 4], lift: .21 }),
    wrapAt({ at: [-.105, .974, -.303], axis: [-.87, -.48, 0], palm: [.38, -.75, -.6], radius: .019, wrist: [0, 15], approach: [.38, -.9, -.2], lift: .18, tip: '扣住靠背顶端的木框，整把椅子垂在手下面' }),
    pinchAt({ at: [-.171, .908, -.29], axis: [0, .1733, .9849], dir: [.72, -.68, .12], width: .032,
      wrist: [46, 0], others: { middle: [-30, -2, 40, -20], ring: [-24, 0, 36, -20], little: [-20, -4, 36, -20] },       // clear of the wood that turns below them
      hinge: { axis: [0, .1733, .9849], free: .96, drag: 1.2 }, lift: .24, hover: .05 }),
  ],
  stroke: { smooth: .035, tilt: 12 },
  finish(m, o) {
    m.side = T.FrontSide;                        // every part is closed, and the cane has a sheet for either side
    if (o.name === 'Legs') m.shadowSide = T.DoubleSide;       // or a thin line of light runs round every foot
    if (m.name === 'Wood') { m.clearcoat = .6; m.clearcoatRoughness = .23; m.userData.mirror = .1; }
    if (m.name === 'Cane') { m.alphaToCoverage = true; m.envMapIntensity = .9; }
    if (m.name === 'Linen') { m.sheen = .35; m.sheenColor = new T.Color(.46, .43, .37); m.sheenRoughness = .6; }
  },
  build({ root, spec }) {
    const own = {
      capA: { value: Array.from({ length: CAPS }, () => new T.Vector4(9, 9, 9, 0)) }, capB: { value: Array.from({ length: CAPS }, () => new T.Vector4(9, 9, 9, 0)) },
      handBall: { value: new T.Vector4(9, 9, 9, 0) }, bowl: { value: new T.Vector4(0, 0, .075, 0) }, still: shared.still, noiseSeed: shared.noiseSeed,
    };
    const hooks = new Map(), kind = { Wood: wood, Cane: cane(own), Linen: linen(own), Reed: reed };
    for (const m of root.children) {
      if (!m.isMesh) continue;
      hooks.set(m, kind[m.material.name]);
      if (m.material.name === 'Cane') m.customDepthMaterial = caneShadow(own);
      m.geometry.userData.coarse = { start: m.geometry.index.count, count: 0 };   // mouldings and carvings shade themselves: no simpler shape for the shadows
    }

    // Between the seat, the foot of the oval and the posts no hand fits: there it meets a wall that nobody sees.
    const wall = new T.PlaneGeometry(1, 1, 22, 1), at = wall.attributes.position, apron = new T.Mesh(wall);
    for (let i = 0; i < 23; i++) { const [x, y, z] = rim(215 + 5 * i); at.setXYZ(i, x, y, z + .0165); at.setXYZ(i + 23, x, .44, z + .0165); }
    wall.computeVertexNormals();
    apron.visible = false; apron.userData.pile = true;                              // the loader passes over it
    root.add(apron);

    const back = new T.Matrix4(), palm = new T.Matrix4(), v = new T.Vector3(), box = new T.Box3();
    const put = (at, to, w) => { v.copy(at).applyMatrix4(back); to.set(v.x, v.y, v.z, w); box.expandByPoint(v); };
    root.addEventListener('removed', () => { spec.view = FRAME; });
    const rails = [1, -1].flatMap(s => RAILS.map(([a, b, r]) => bar([s * a[0], a[1], a[2]], [s * b[0], b[1], b[2]], r)));
    let shape;
    /** How far in from its edge a place on the seat is; less than nothing if it is somewhere else. */
    const inward = p => p.y > .425 && p.y < .51 ? Math.min(.225 - Math.abs(p.x), p.z + .215, .252 - p.z) : -1;
    /** Softness of the place under the pointer: [resting, pressing], metres the fingers may sink in. */
    const softness = p => {
      const x = Math.abs(p.x), k0 = smoothstep(inward(p), .004, .05);
      if (k0) return [-.0012 * k0, -.022 * k0];
      if (p.y > .646 && p.y < .69 && p.z > -.138 && p.z < .080) { const k = 1 - smoothstep(Math.abs(x - .2345), .006, .022); return [-.0006 * k, -.004 * k]; }
      const y = p.y - MIDDLE.y, z = p.z - MIDDLE.z, u = y * FACE.z - z * FACE.y, out = y * FACE.y + z * FACE.z;
      const k = Math.abs(out) < .02 ? 1 - smoothstep(Math.hypot(p.x / .198, u / .233), .55, .95) : 0;
      return [0, -.0045 * k];
    };
    return {
      hooks,
      update(dt, play) {
        back.copy(play.world).invert();
        box.makeEmpty();
        play.capsules.forEach((c, i) => { put(c.A, own.capA.value[i], c.r); put(c.B, own.capB.value[i], 1); });
        box.getCenter(v);
        own.handBall.value.set(v.x, v.y, v.z, box.min.distanceTo(box.max) / 2 + .02);
        const { item, studio } = play, { camera, focus } = studio, touch = play.mode === 'touch';
        // Zooming in leads to the part one points at, and close enough to see how the cane is woven.
        const zoom = Math.min(1, camera.position.distanceTo(focus) / FRAME.dist / clamp(1.25 / camera.aspect, 1, 2.1)) ** .56, near = clamp((1 - zoom) / .55, 0, 1), { x, y } = play.pointer;
        spec.view = near < .001 ? FRAME : { ...FRAME, dist: FRAME.dist * zoom ** .8, target: [.15 * x * near, FRAME.target[1] + (y > 0 ? .46 : .26) * y * near, -.22 * Math.max(0, y) * near] };
        if (play.state !== 'hold') studio.reach = Math.max(studio.reach, .88 * (1 - smoothstep(focus.y, .4, .6)));       // down there one sees the floor, and the whole shadow on it
        // With the pointer in an opening the hand could get stuck halfway through a post. Then it comes out towards the viewer.
        if (touch && play.state === 'free' && play.depth && !play.over() && item.contact.clearance(palm.multiplyMatrices(back, play.hand.palm.matrixWorld), play.angles, { limit: .02, step: 4 }) < .004)
          play.depth.addScaledVector(v.subVectors(camera.position, play.depth).normalize(), dt);
        const spot = touch && play.state === 'free' && play.depth ? play.depth.clone().applyMatrix4(back) : null, want = spot ? softness(spot) : [0, 0];
        if (touch && play.pressed) item.contact.solids = rails;
        else if (item.contact.solids === rails) item.contact.solids = null;
        // On to the seat the forearm comes through the opening under the arm on the viewer's left, clear of support and post.
        // To the legs it comes level, below the rail.
        const right = v.setFromMatrixColumn(camera.matrixWorld, 0).transformDirection(back).x;
        if (spot && inward(spot) > .002 && Math.abs(right) > .5) {
          v.set(spot.x + Math.sign(right) * .235, 0, spot.z - clamp(spot.z, -.13, .055)).transformDirection(play.world).transformDirection(camera.matrixWorldInverse);
          spec.stroke.lean = [v.x, v.y, -v.z];
        } else if (spot && spot.y < .3) spec.stroke.lean = [1, -.12, 0];
        else delete spec.stroke.lean;
        // The sheet of cane is thin. Only the side one looks at is there for the hand, or it would slip through.
        const off = v.copy(camera.position).applyMatrix4(back).sub(MIDDLE).dot(FACE);
        shape ??= { front: item.bvh };
        item.bvh = item.contact.bvh = touch && off < 0 ? shape.behind ??= bvhOf(root, m => m.name !== 'Cane' && m !== apron) : shape.front;
        // Half of what the fingertips sink into the seat, the stuffing gives way all around them.
        const bowl = own.bowl.value;
        let all = 0, deep = 0;
        v.set(0, 0, 0);
        play.capsules.forEach((c, i) => {
          const at = own.capB.value[i], sunk = TIPS.includes(c.link) && at.y < .5 ? Math.max(0, c.r - item.bvh.distance(at.x, at.y, at.z, .04)) : 0;
          v.addScaledVector(at, sunk); all += sunk; deep = Math.max(deep, sunk);
        });
        if (all > 1e-4) { bowl.x = v.x / all; bowl.y = v.z / all; }
        let busy = false;
        const ease = (was, to, rate) => { const now = Math.abs(was - to) < 5e-5 ? to : damp(was, to, rate, clamp(dt, 0, .05)); busy ||= now !== was; return now; };
        bowl.w = ease(bowl.w, .5 * deep, 20);
        ['touch', 'press'].forEach((k, i) => { spec.soft[k] = ease(spec.soft[k], want[i], 9); });
        return busy;
      },
    };
  },
};
