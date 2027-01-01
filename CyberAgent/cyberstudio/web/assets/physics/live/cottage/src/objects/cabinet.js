// 水晶烛台柱: a painted wooden display column, and on it a crystal candelabra with five candles burning.
// The stones are cut from planes, and light is followed through them plane by plane. What hangs from the pans
// and between the arms is strung up here, bead by bead, and swings.
import * as T from '../../vendor/three/three.module.js';
import { bvhOf } from '../bvh.js';
import { WRAP, palmBasis, pinchAt, pose, wrapAt } from '../grips.js';
import { Candles } from '../kit/candle.js';
import { NOISE } from '../kit/noise.js';
import { HAND_IN, mirror } from '../mirror.js';
import { hook } from '../studio.js';

const v3 = (...a) => new T.Vector3(...a);
const TOP = .86, ARM = 10.31 * Math.PI / 180;       // height of the column, heading of the first arm

// ------------------------------------------------------------------ the column

// The light the standing candelabra throws on the column's top, baked by the exporter; `stands` fades it when it is picked up.
const FALLEN = 'uniform sampler2D fallen; uniform float stands;\n#define FALLEN(at, look) (4. * stands * look(fallen, (at) / .36 + .5, 4. * (1. - stands)).rgb)';

/** Milk paint over joinery, brushed along the grain. Vertex colour: G = open to the sky, B = how sharp the edge is. */
const paint = set => hook('cabinet-paint', s => {
  Object.assign(s.uniforms, set);
  s.vertexShader = 'varying vec3 vWood, vFace; uniform float still;\n' + s.vertexShader
    .replace('#include <begin_vertex>', '#include <begin_vertex>\nvWood = position * 1000.; vFace = normal;')
    // The neck is so narrow that a live frame's soft shadow comes out as grain there. It asks for the shadow a little further
    // out instead, level with the cap; what the cap itself takes away is worked out from the section of the mouldings, in shaded().
    .replace('#include <shadowmap_vertex>', `
      vec2 out1 = position.xz - clamp(position.xz, -.166, .166);
      worldPosition.xyz += mat3(modelMatrix) * vec3(out1.x, 0., out1.y) * (.0148 / max(length(out1), 1e-4) - 1.) * (1. - still) * step(.8, position.y) * step(position.y, .832);
      #include <shadowmap_vertex>`);
  s.fragmentShader = `varying vec3 vWood, vFace; uniform mat3 normalMatrix;${NOISE}${FALLEN}
    // Share of a softbox, \`wide\` in half angle, seen from the neck past the edges above it: the cap and, further down, the bead.
    float shaded(vec3 to, float wide) {
      vec2 out1 = vWood.xz - clamp(vWood.xz, -166., 166.); float far = length(out1);
      if (vWood.y > 831. || vWood.y < 791. || far < 1.) return 1.;
      vec3 l = to * normalMatrix;                  // in the column's own frame
      float edge = atan(831. - vWood.y, 13.2 - far);
      if (vWood.y < 809.) edge = min(edge, atan(809.5 - vWood.y, 11.2 - far));
      return smoothstep(-wide, wide, edge - atan(l.y, dot(l.xz, out1 / far)));
    }
    // Where two boards meet: a hairline, in places filled with paint. x: depth, y: slope across it.
    vec2 joint(float off, float px, float gaping) {
      float w = max(.35, .6 * px);
      return vec2(exp(-off * off / (w * w)) * min(1., .5 / w), -off / 1.1 * exp(-off * off / 1.6)) * gaping;
    }
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      vec3 q = vWood, face = normalize(vFace), wide = fwidth(q); float px = max(wide.x, max(wide.y, wide.z));
      float sky = vColor.g, edge = vColor.b, front = step(abs(face.x), abs(face.z)), flat1 = smoothstep(.9, .99, max(abs(face.x), max(abs(face.y), abs(face.z))));
      // The boards of the body stand; skirting and cap lie. The brush followed them, never quite straight, every hair of it
      // left off somewhere else, and in places the paint ran smooth again.
      float body = step(80.4, q.y) * step(q.y, 807.4), top = step(858., q.y) * step(.7, face.y);
      vec3 along = body > .5 ? vec3(0., 1., 0.) : top > .5 ? vec3(1., 0., 0.) : vec3(1., 0., 1.);
      vec3 across = body > .5 ? vec3(face.z, 0., -face.x) : top > .5 ? vec3(0., 0., 1.) : vec3(0., 1., 0.);
      float fine = 1. - smoothstep(.25, 1.1, px), mid = 1. - smoothstep(1., 4., px);
      vec3 b = q + across * (9. * cloud(q * .011 + 60.) + 2. * cloud(q * .045 + 20.)); float off = cloud(b * (1. - along) * .4 + 9.);
      float bristly = .25 + 1.1 * smoothstep(.3, .7, cloud((b + along * 45. * off) * .016 + 80.)); b += along * 130. * off;
      float hair = (cloud(b * mix(vec3(1.7), vec3(.021), along) + 5.) - .5) * fine * bristly, stroke = (cloud(b * mix(vec3(.42), vec3(.0085), along)) - .5) * mid * bristly, sweep = cloud(b * mix(vec3(.07), vec3(.005), along) + 30.) - .5;
      float broad = cloud(q * .0075 + 3.) - .5, patchy = cloud(q * .03 + 17.) - .5, blot = cloud(q * .19 + 40.) - .5;
      diffuseColor.rgb *= 1. + .07 * broad + .04 * patchy + .03 * sweep + .035 * stroke + .03 * hair;
      diffuseColor.rgb *= mix(vec3(1.), vec3(1.012, .995, .955), clamp(.5 + 2.2 * broad + patchy, 0., 1.)) * mix(1., .66, smoothstep(.4, 1., face.y));      // the top greyed: it is wiped more than painted, and gets twice the light
      // Sides are let in behind the front and back, 18 mm in; one board of the front has a neighbour; the mouldings are mitred.
      float gaping = .2 + .8 * smoothstep(-.2, .2, cloud(vec3(q.y * .014, face.x * 3., face.z * 3.)) - .5);
      vec2 seam = body * flat1 * (front > .5 ? joint(q.x - 57.5 - .25 * sin(q.y * .021), px, gaping) : joint(abs(q.z) - 156.4 - .2 * sin(q.y * .017 + 1.), px, gaping) * vec2(1., sign(q.z)));
      seam += (1. - body) * (1. - flat1) * smoothstep(859., 852., q.y) * joint((abs(q.x) - abs(q.z)) * .7071, px, .8 * gaping);
      // Dust settles in the mouldings, shoes and brooms reach the skirting, hands wear the edges.
      float dirt = smoothstep(.78, .35, sky + .25 * blot) * .5 + .34 * smoothstep(55., 0., q.y + 50. * patchy) * clamp(.7 + .7 * blot + 1.1 * hair, 0., 1.);
      float scuff = smoothstep(.66, .86, cloud(q * vec3(.014, .8, .014) + 70.)) * smoothstep(.45, .8, cloud(q * vec3(.009, .05, .009) + 50.)) * smoothstep(62., 25., q.y);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.42, .36, .28), clamp(.32 * dirt + .34 * scuff, 0., 1.));
      float rub = smoothstep(.25, .7, edge * 1.3 + (.8 * blot + .5 * patchy) * smoothstep(0., .15, edge));
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.66, .58, .46), .35 * rub);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.26, .215, .16), .75 * seam.x);`)
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor += .08 * broad + .05 * patchy + .09 * stroke + .10 * hair + .2 * dirt - .1 * rub + .3 * seam.x;')
    .replace('#include <normal_fragment_maps>', `
      {
        // Planed by hand and painted: the boards are not quite flat, and the bristles left ridges.
        vec3 lean = (.010 * swell(q * (body > .5 ? vec3(1., .3, 1.) : vec3(1.)), .045) + .008 * swell(q + 9., .21) * mid) * mix(1., .3, top) + .008 * swell(q + 70., 1.3) * fine;
        lean += across * (.085 * hair + .055 * stroke) + (front > .5 ? vec3(1., 0., 0.) : vec3(0., 0., 1.)) * .55 * seam.y * mid;
        lean = normalMatrix * lean;
        normal = normalize(normal - lean + normal * dot(lean, normal));
      }`)
    .replace('#include <lights_fragment_begin>', T.ShaderChunk.lights_fragment_begin)          // unless the light of the candles, put in first, has done so
    .replace('directLight.color *= lit[ i ];', 'if (still < .5) lit[ i ] *= shaded(directLight.direction, UNROLLED_LOOP_INDEX == 0 ? .244 : .157);\n$&')
    .replace('#include <lights_fragment_maps>', `reflectedLight.directDiffuse += top * smoothstep(.75, .99, face.y) * FALLEN(q.xz * .001, texture2D) * RECIPROCAL_PI * material.diffuseColor;
      #include <lights_fragment_maps>`)
    .replace('#include <aomap_fragment>', '#include <aomap_fragment>\nreflectedLight.indirectDiffuse *= mix(.55, 1., smoothstep(.2, .95, sky)); reflectedLight.directSpecular *= mix(.6, 1., sky);');
});

// ------------------------------------------------------------------ crystal

const CUTS = 66;                                  // most planes one stone has
/** The planes (normal, distance from the middle) a stone was cut from, read back from its faces. */
function planesOf({ attributes: { position, normal } }) {
  const found = new Map();
  for (let i = 0; i < position.count; i++) {
    const n = v3().fromBufferAttribute(normal, i).normalize(), key = n.toArray().map(x => Math.round(x * 500)).join();
    if (!found.has(key)) found.set(key, new T.Vector4(n.x, n.y, n.z, n.dot(v3().fromBufferAttribute(position, i))));
  }
  return [...found.values()];
}

// What crystal and silver see around them.
const SEEN = `
  #include <common>
  #include <packing>
  #include <cube_uv_reflection_fragment>
  #include <envmap_common_pars_fragment>
  #include <envmap_physical_pars_fragment>
  #include <shadowmap_pars_fragment>
  varying vec3 vSpot; flat varying vec3 vEye; flat varying mat4 vTo;
  uniform vec3 tone, centre; uniform float spread; uniform mat4 boxIn;
  ${NOISE}${HAND_IN}${FALLEN}
  // The column's top, in the shade of the stones but for what they let through.
  vec3 board(vec2 at) {
    float open = 1. - stands * smoothstep(.09, .058, length(at));
    return vec3(.136, .129, .117) * (mix(.5, .8, open) + 2.9 * open + FALLEN(at, textureLod));
  }
  // The set as seen from p along d (world space): the studio's lamps and dark corners, the paper, the white column, candles, hand.
  vec3 around(vec3 p, vec3 d, float blur) {
    vec3 c = textureCubeUV(envMap, d, blur).rgb;
    float down = smoothstep(0., -.08, d.y);
    if (down > 0.) {
      float fall = length((p + d * p.y / max(-d.y, 1e-3) - centre) * vec3(1., .8, 1.)) / spread;
      c = mix(c, tone * 1.35 * mix(.05, 1., exp(-.5 * fall * fall)), down);
    }
    // Glass in front of a dark wall is drawn by what stands beside it: two tall white cards, left and right behind the set,
    // that only what is worked out here gets to see.
    vec2 way = normalize(d.xz + 1e-5);
    c += vec3(1.05, 1.08, 1.1) * smoothstep(.94, .985, max(dot(way, vec2(.991, -.134)), dot(way, vec2(-.611, -.792)))) * smoothstep(-.3, -.1, d.y) * smoothstep(.95, .8, d.y);
    vec2 cards = textureCubeUV(cardMap, d, blur).rg;
    c += keyTint * cards.x + rimTint * cards.y;
    vec3 q = (boxIn * vec4(p, 1.)).xyz - vec3(0., .43, 0.), v = mat3(boxIn) * d + 1e-6, a = -(q + sign(v) * vec3(.178, .43, .178)) / v, b = (sign(v) * vec3(.178, .43, .178) - q) / v;
    float near = max(a.x, max(a.y, a.z));
    if (min(b.x, min(b.y, b.z)) > max(near, 0.) && near > -.003) {
      vec3 hit = q + v * near;
      c = near == a.y ? board(hit.xz) : near == a.x ? (v.x > 0. ? vec3(.44, .41, .37) : vec3(.30, .31, .31)) : v.z < 0. ? vec3(.46, .43, .39) : vec3(.33, .34, .34);
    }
    for (int i = 0; i < candleAt.length(); i++) {
      vec3 up = candleUp[ i ].xyz, o = p - candleAt[ i ];
      float a = dot(d, up), b = dot(o, up), t = max((a * b - dot(o, d)) / max(1. - a * a, 1e-4), 0.), y = b + a * t, off = length(o + d * t - up * y), w = .0004 + .6 * blur * t;
      float k = clamp(y / candleSize.y * float(candleWall.length()) - .5, 0., float(candleWall.length()) - 1.01);
      c = mix(c, mix(candleWall[ int(k) ], candleWall[ int(k) + 1 ], fract(k)) * mix(.2, 1., candleUp[ i ].w), smoothstep(candleSize.x + w, candleSize.x - w, off) * smoothstep(-w, w, y) * smoothstep(w, -w, y - candleSize.y));
      c += vec3(9., 6.4, 2.5) * .005 / (.005 + w) * candleUp[ i ].w * smoothstep(1., .35, length(vec2(off / (.0052 + w), (y - candleSize.z - .001) / (.0135 + w))));
      c += vec3(.60, .33, .10) * candleUp[ i ].w * exp(-length(vec2(off, y - candleSize.z)) / .014);       // the glow round it
    }
    vec4 h = handIn(p, d, .004 + blur);
    c = mix(c, h.yzw, h.x);
    float peak = max(c.r, max(c.g, c.b));          // film would not show a lamp any brighter
    return peak > 1. ? c * (1. + (peak - 1.) / (.7 + .3 * peak)) / peak : c;
  }
  vec4 shown(vec3 c) { return vec4(c * mix(1.14, 1., still), 1.); }              // live frames shade whatever has something close by, even glass
`;
/**
 * Vertex shader of a piece: where its surface is and where the eye, both in its own frame, and the way from there to the set.
 * `names` are varyings of its own, and `more` fills them.
 */
const placed = (s, names, more) => {
  s.vertexShader = `varying vec3 vSpot; flat varying vec3 vEye; flat varying mat4 vTo; ${names}\n` + s.vertexShader.replace('#include <project_vertex>', `#include <project_vertex>
    vTo = modelMatrix;
    #ifdef USE_INSTANCING
      vTo = modelMatrix * instanceMatrix;
    #endif
    vSpot = position; vEye = (inverse(vTo) * vec4(cameraPosition, 1.)).xyz; ${more}`);
};

/**
 * main() for solid glass with flat faces. The line of sight is followed through it from face to face, mirrored where it meets
 * one too flat to get out, and at every face the part that does get out shows what is there.
 *   many, plane   how many faces, and GLSL for the normal and distance of face i where the light is at o
 *   enter         sets o, the way e the eye looks and the face n it looks at, and `here` if the frame is not that of the piece
 *   arrive        what else there is to know when the light has got to o, on face m with next beside it
 */
const seeThrough = ({ many, plane, enter, arrive }) => `
  const float BEND = 1.545;                        // lead crystal
  const vec3 STAIN = vec3(2.6, 1.7, 1.4);          // what a metre of it swallows
  mat4 here;
  float skin(float c) { return .046 + .954 * pow(clamp(1. - c, 0., 1.), 5.); }    // share a polished face mirrors
  // What there is outside from p along a direction. Nothing where refract() found no way out.
  vec3 beyond(vec3 p, vec3 to) { return dot(to, to) < .5 ? vec3(0.) : around((here * vec4(p, 1.)).xyz, normalize(mat3(here) * to), 0.); }
  // Edges are polished round, a quarter of a millimetre wide. off: distance to the neighbour's plane.
  vec3 eased(vec3 n, vec3 beside, float off) {
    float c = dot(n, beside), k = clamp(1. - off / (.00028 * sqrt(max(1. - c * c, 1e-4))), 0., 1.);
    return normalize(n + beside * k);
  }
  void main() {
    vec3 o, e, n; here = vTo;
    ${enter}
    vec3 beside = n; float gap = 1e3;
    for (int i = 0; i < ${many}; i++) {
      vec4 cut = ${plane}; float k = dot(cut.xyz, n), off = (cut.w - dot(cut.xyz, o)) / sqrt(max(1. - k * k, 1e-6));
      if (k < .9995 && off < gap) { gap = off; beside = cut.xyz; }
    }
    n = eased(n, beside, gap * sqrt(max(1. - pow2(dot(n, beside)), 0.)));
    n = normalize(n + .010 * swell(o * 1000., .23));                 // ground and polished by hand
    float f = skin(max(-dot(e, n), .02));
    vec3 light = f * beyond(o, reflect(e, n)), left = vec3(1. - f), d = refract(e, n, 1. / BEND);
    for (int b = 0; b < 6; b++) {
      float t = 1e3, u = 1e3; vec3 m = n, next = n;
      for (int i = 0; i < ${many}; i++) {
        vec4 cut = ${plane}; float v = dot(cut.xyz, d);
        if (v < 1e-5) continue;
        float at = (cut.w - dot(cut.xyz, o)) / v;
        if (at < t) { u = t; next = m; t = at; m = cut.xyz; } else if (at < u) { u = at; next = cut.xyz; }
      }
      t = max(t, 0.); o += d * t; left *= exp(-STAIN * t);
      ${arrive}
      m = eased(m, next, (u - t) * dot(next, d));
      float k = dot(d, m), s2 = BEND * BEND * (1. - k * k);
      if (s2 < 1.) {                               // each colour bends its own way
        float stays = skin(sqrt(1. - s2)), smear = still * (fract(noiseSeed * .618) - .5) * .02;
        vec3 share = left * (1. - stays);
        light += max(share.r, share.b) < .12 ? share * beyond(o, refract(d, -m, BEND))
          : share * vec3(beyond(o, refract(d, -m, BEND - .020 + smear)).r, beyond(o, refract(d, -m, BEND + smear)).g, beyond(o, refract(d, -m, BEND + .026 + smear)).b);
        left *= stays;
      }
      if (left.g < .03) break;
      d = reflect(d, m);
    }
    gl_FragColor = shown(light + left * vec3(.15, .16, .165));
  }`;

/** A cut stone. ends: radius of the silver it sits on, below and above; star: a star is cut into its underside. */
const stone = (geometry, set, [below, above] = [0, 0], star = 0) => {
  const cuts = planesOf(geometry), own = { many: { value: cuts.length }, cuts: { value: Array.from({ length: CUTS }, (_, i) => cuts[i] ?? new T.Vector4()) }, ends: { value: v3(below, above, star) } };
  return hook('cabinet-stone', s => {
    Object.assign(s.uniforms, mirror, set, own);
    placed(s, 'flat varying vec3 vFacet;', 'vFacet = normal;');
    s.fragmentShader = `${SEEN} flat varying vec3 vFacet; uniform vec4 cuts[ ${CUTS} ]; uniform int many; uniform vec3 ends;` + seeThrough({
      many: 'many', plane: 'cuts[ i ]', enter: 'o = vSpot; e = normalize(o - vEye); n = normalize(vFacet);', arrive: `
      if (abs(m.y) > .999) {
        float wide = length(o.xz);
        if (wide < (m.y > 0. ? ends.y : ends.x)) { left *= vec3(.62, .6, .56); d = reflect(d, m); continue; }      // the silver under it
        if (m.y < 0. && ends.z > 0.) m = next = normalize(m + vec3(-o.z, 0., o.x) / max(wide, 1e-5) * (fract(atan(o.z, o.x) * 12. / PI2) < .5 ? .5 : -.5));
      }`,
    });
  });
};

/**
 * A glass arm: a rod ground to six flats that wind round it. Colour and uv of a vertex are its place on the rod: which way
 * that heads there, where on the cut across it, and how far along.
 */
const rod = set => hook('cabinet-rod', s => {
  Object.assign(s.uniforms, mirror, set);
  placed(s, 'varying vec4 vRod; varying float vLong;', 'vRod = color * 2. - 1.; vLong = uv.y;');
  s.fragmentShader = `${SEEN} varying vec4 vRod; varying float vLong;
    const float HALF = .0055, TURN = 40.;          // as in the exporter: metres from the middle to a flat, and how far the flats wind on in one, radians
    vec4 side(int i, float z) { float a = (float(i) + .5) * PI2 / 6. + TURN * z; return vec4(cos(a), sin(a), 0., HALF); }
    // A flat that faced along m has wound on by the time the light is at o, \`on\` further along, and leans the more the further from its middle.
    vec3 wound(vec3 m, float on, vec3 o) { float c = cos(TURN * on), s = sin(TURN * on); m.xy = mat2(c, s, -s, c) * m.xy; return normalize(vec3(m.xy, TURN * dot(o.xy, vec2(-m.y, m.x)))); }
    ` + seeThrough({
    many: '6', plane: 'side(i, o.z)', enter: `
    vec3 along = normalize(vec3(vRod.xy, 0.));     // z runs along the rod from here on
    mat3 own = mat3(cross(vec3(0., 0., 1.), along), vec3(0., 0., 1.), along);
    o = vec3(vRod.zw * .007, vLong); e = normalize(vSpot - vEye) * own;
    here = vTo * mat4(vec4(own[ 0 ], 0.), vec4(own[ 1 ], 0.), vec4(own[ 2 ], 0.), vec4(vSpot - own * o, 1.));
    n = wound(side(int(floor((atan(o.y, o.x) - TURN * o.z) / PI2 * 6.)), o.z).xyz, 0., o);`, arrive: `
      m = wound(m, d.z * t, o); next = wound(next, d.z * t, o);`,
  });
});

/** Silver plate, polished, with the tarnish left in the grooves. Vertex colour: G = open to the sky, B = how sharp the edge is. */
const plate = set => hook('cabinet-silver', s => {
  Object.assign(s.uniforms, mirror, set);
  placed(s, 'varying vec3 vOut; varying vec4 vShape;', 'vOut = normal; vShape = color;');
  s.fragmentShader = SEEN + `
    varying vec3 vOut; varying vec4 vShape;
    void main() {
      vec4 shape = clamp(vShape, 0., 1.);
      vec3 q = vSpot * 1000., p = (vTo * vec4(vSpot, 1.)).xyz, e = normalize(p - cameraPosition), n = normalize(mat3(vTo) * (normalize(vOut) + .012 * swell(q, .35) + .006 * swell(q + 20., 1.9)));
      float dull = smoothstep(.75, .25, shape.g + .25 * (cloud(q * .6) - .5)), blur = mix(.13, .4, dull) + .08 * (cloud(q * .22) - .5) - .04 * shape.b;
      vec3 metal = mix(vec3(.93, .90, .85), vec3(.42, .37, .30), .75 * dull);
      metal = mix(metal, vec3(1.), pow(clamp(1. + dot(e, n), 0., 1.), 5.));
      gl_FragColor = shown(metal * (around(p, reflect(e, n), blur) * mix(1., .45, dull) + .035 * shape.g));
    }`;
});

// ------------------------------------------------------------------ wax

// Along outlines a live frame reads what is baked into the candles a little past the end of a triangle. Below zero it
// would come out as a black speck, so it is kept within the range it was baked in.
const within = hook('cabinet-within', s => { s.fragmentShader = s.fragmentShader.replace(/\bvColor\./g, 'clamp(vColor, 0., 1.).'); });

// ------------------------------------------------------------------ strings of beads

const BEAD = .00495, GAP = .013, H = 1 / 180;       // half a bead, from one to the next, and the time step
/** What hangs: garlands between the stem and the pans, and drops round every pan. */
class Strings {
  world = new T.Matrix4(); ends = []; calm = 0; still = 0; left = 0;

  constructor(root, pans) {
    this.pins = []; this.links = []; this.beads = []; this.drops = []; this.wires = [];
    const at = [], point = (p, pin) => { at.push(...p); if (pin) this.pins.push([at.length / 3 - 1, p.clone()]); return at.length / 3 - 1; };
    const tie = (a, b, long) => this.links.push([a, b, long]);
    let k = 0;
    const chance = () => (k = (k * 16807 + 12345) % 2147483647, k / 2147483647);
    // Two garlands along each arm, given by [distance from the axis, height] of both ends and of the lowest point.
    for (let i = 0; i < 4; i++) for (const [a, low, b] of [[[.0128, .2842], [.071, .207], [.1165, .3045]], [[.0183, .1812], [.066, .138], [.1545, .2835]]]) {
      const h = ARM + i * Math.PI / 2, out = v3(Math.cos(h), 0, -Math.sin(h)), to = ([r, y]) => out.clone().multiplyScalar(r).setY(TOP + y);
      const curve = new T.QuadraticBezierCurve3(to(a), to([2 * low[0] - (a[0] + b[0]) / 2, 2 * low[1] - (a[1] + b[1]) / 2]), to(b)), long = curve.getLength() * 1.01, n = Math.round((long - .006) / GAP);
      const side = v3(-out.z, 0, out.x), step = (long - .006) / n;
      let last = point(to(a), true);
      for (let j = 0; j < n; j++) {
        const p = point(curve.getPointAt((j + .5) / n)), wire = j ? step : step / 2 + .003;
        tie(last, p, wire); this.wires.push([last, p, j ? BEAD : 0, BEAD]);
        this.beads.push({ i: p, side, turn: (chance() - .5) * .9, size: 1 });
        last = p;
      }
      const end = point(to(b), true);
      tie(last, end, step / 2 + .003); this.wires.push([last, end, BEAD, 0]);
      this.beads.slice(-n).forEach(c => Object.assign(c, { a: c.i - 1, b: c.i + 1 }));
    }
    // Six drops under the rim of each pan, each below a small bead.
    pans.forEach((pan, i) => {
      const m = pan.matrixWorld;
      for (let j = 0; j < 6; j++) {
        const h = Math.PI * (j + .5) / 3 + Math.PI * (i ? 0 : .37), p = v3(.0318 * Math.cos(h), .0112, .0318 * Math.sin(h)).applyMatrix4(m);
        const a = point(p, true), b = point(p.clone().setY(p.y - .0078)), c = point(p.clone().setY(p.y - .0365)), side = v3(Math.cos(h), 0, Math.sin(h)).transformDirection(m);
        tie(a, b, .0078); tie(b, c, .0287);
        this.beads.push({ i: b, a, b: c, side, turn: (chance() - .5) * 1.4, size: .82 });
        this.wires.push([a, b, 0, BEAD * .82], [b, c, BEAD * .82, .0229]);
        this.drops.push({ a: b, b: c, side, turn: chance() * Math.PI });
      }
    });
    this.at = Float64Array.from(at); this.was = this.at.slice();
    this.pinned = new Uint8Array(at.length / 3); for (const [i] of this.pins) this.pinned[i] = 1;
    const many = (name, n) => {
      const one = root.getObjectByName(name), m = new T.InstancedMesh(one.geometry, one.material, n);
      one.removeFromParent();
      m.name = name + 's'; m.frustumCulled = false;
      m.position.y = TOP / 2;                       // the single piece the copies are made from counts as part of the body: keep it inside
      root.add(m); m.updateMatrixWorld();
      return m;
    };
    this.meshes = [many('Bead', this.beads.length), many('Drop', this.drops.length), many('Wire', this.wires.length)];
    for (let i = 0; i < 500; i++) this.#step(6, null);
    this.#draw();
  }

  /** Follow the candelabra, `world`, past the fingers. Returns whether anything still swings. */
  update(dt, world, fingers) {
    let moved = 0;
    for (let i = 0; i < 16; i++) moved = Math.max(moved, Math.abs(world.elements[i] - this.world.elements[i]));
    if (moved > 2e-5) this.#carry(this.world.invert().premultiply(world));
    this.world.copy(world);
    // Anything that moves wakes them, and it is only a slow creep at the end that they may calm down through.
    const pushed = Math.max(moved, this.#touched(fingers));
    if (pushed > 2e-5) this.still = 0;
    if (pushed > 5e-4) this.calm = 0;
    if (this.still > .1) return false;
    this.calm += dt;
    this.left = Math.min(this.left + dt, .034);
    // Air and the rings the beads hang by take the swing out of them, so that they come to rest within a second or so.
    const drag = 2.2 + 15 * T.MathUtils.smoothstep(this.calm, 0, .4);
    for (; this.left >= H; this.left -= H) this.still = this.#step(drag, fingers) < 2.5e-5 ? this.still + H : 0;
    this.#draw();
    return true;
  }

  // A mouse jerks more than a hand would: half of the movement `by` reaches the beads at once and does not set them swinging.
  #carry(by) {
    const { at, was, out } = this;
    for (let k = 0; k < at.length; k += 3) {
      out.fromArray(at, k).applyMatrix4(by);
      for (let j = 0; j < 3; j++) { const go = .5 * (out.getComponent(j) - at[k + j]); at[k + j] += go; was[k + j] += go; }
    }
  }

  // How far the fastest of the fingers that are in a bead has gone since the last frame.
  #touched(fingers) {
    const { at, ends } = this;
    let most = 0;
    fingers.forEach((f, i) => {
      const end = ends[i] ??= f.B.clone(), gone = end.distanceTo(f.B);
      end.copy(f.B);
      if (gone <= most) return;
      const x = (f.A.x + f.B.x) / 2, y = (f.A.y + f.B.y) / 2, z = (f.A.z + f.B.z) / 2, far = f.A.distanceTo(f.B) / 2 + f.r + BEAD;
      for (let k = 0; k < at.length; k += 3) {
        if (Math.abs(at[k] - x) < far && Math.abs(at[k + 1] - y) < far && Math.abs(at[k + 2] - z) < far && this.#inside(k, f) > 1e-4) { most = gone; break; }
      }
    });
    return most;
  }

  // How deep a point is in a finger, or in the few millimetres of air it pushes ahead of it, so that hardly a drop is
  // passed by without a stir; leaves the way out in `out`.
  out = v3(); ab = v3();
  #inside(k, { A, B, r }) {
    const { at, out, ab } = this;
    ab.subVectors(B, A); out.set(at[k] - A.x, at[k + 1] - A.y, at[k + 2] - A.z);
    out.addScaledVector(ab, -T.MathUtils.clamp(out.dot(ab) / Math.max(ab.lengthSq(), 1e-9), 0, 1));
    const d = out.length();
    out.divideScalar(Math.max(d, 1e-6));
    return r + BEAD * .8 + .008 - d;
  }

  // One step of all strings; returns how far the liveliest point went.
  #step(drag, fingers) {
    const { at, was, pinned, out } = this, keep = Math.exp(-drag * H), fall = 9.81 * H * H;
    for (let i = 0, k = 0; i < pinned.length; i++, k += 3) {
      if (pinned[i]) continue;
      for (let j = k; j < k + 3; j++) { const v = (at[j] - was[j]) * keep; was[j] = at[j]; at[j] += v; }
      at[k + 1] -= fall;
    }
    for (const [i, p] of this.pins) out.copy(p).applyMatrix4(this.world).toArray(at, i * 3);
    for (let n = 0; n < 14; n++) for (const [a, b, long] of this.links) {
      const i = a * 3, j = b * 3, x = at[j] - at[i], y = at[j + 1] - at[i + 1], z = at[j + 2] - at[i + 2], d = Math.sqrt(x * x + y * y + z * z) || 1e-9, e = (d - long) / d, u = pinned[a] ? 0 : pinned[b] ? 1 : .5;
      at[i] += x * e * u; at[i + 1] += y * e * u; at[i + 2] += z * e * u;
      at[j] -= x * e * (1 - u); at[j + 1] -= y * e * (1 - u); at[j + 2] -= z * e * (1 - u);
    }
    let most = 0;
    for (let i = 0, k = 0; i < pinned.length; i++, k += 3) {
      if (pinned[i]) continue;
      for (const f of fingers ?? []) { const deep = this.#inside(k, f); if (deep > 0) { at[k] += out.x * deep; at[k + 1] += out.y * deep; at[k + 2] += out.z * deep; } }
      most = Math.max(most, Math.abs(at[k] - was[k]), Math.abs(at[k + 1] - was[k + 1]), Math.abs(at[k + 2] - was[k + 2]));
    }
    return most;
  }

  #draw() {
    const { at, world } = this, [beads, drops, wires] = this.meshes, m = new T.Matrix4(), x = v3(), y = v3(), z = v3(), p = v3(), q = v3(), s = v3();
    const home = beads.matrixWorld.clone().invert(), get = (i, v) => v.fromArray(at, i * 3);
    this.beads.forEach((b, i) => {
      x.subVectors(get(b.b, q), get(b.a, p)).normalize();
      y.copy(b.side).transformDirection(world); y.addScaledVector(x, -y.dot(x)).normalize().applyAxisAngle(x, b.turn);
      beads.setMatrixAt(i, m.makeBasis(x, y, z.crossVectors(x, y)).scale(s.setScalar(b.size)).setPosition(get(b.i, p)).premultiply(home));
    });
    this.drops.forEach((d, i) => {
      y.subVectors(get(d.a, p), get(d.b, q)).normalize();
      x.copy(d.side).transformDirection(world); x.addScaledVector(y, -x.dot(y)).normalize().applyAxisAngle(y, d.turn);
      drops.setMatrixAt(i, m.makeBasis(x, y, z.crossVectors(x, y)).setPosition(p.addScaledVector(y, -BEAD * .82 - .0014)).premultiply(home));
    });
    this.wires.forEach(([a, b, from, to], i) => {
      y.subVectors(get(b, q), get(a, p)); const long = y.length(); y.divideScalar(long);
      p.addScaledVector(y, (from + long - to) / 2);
      x.set(y.y, -y.x, 0).normalize();
      wires.setMatrixAt(i, m.makeBasis(x, y, z.crossVectors(x, y)).scale(s.set(1, (long - from - to) * 1000 + .4, 1)).setPosition(p).premultiply(home));
    });
    for (const mesh of this.meshes) mesh.instanceMatrix.needsUpdate = true;
  }
}

// ------------------------------------------------------------------ grips, flames and the whole

// The knop above is wider than the waist the fingers close on: the thumb swings out past it first.
const FIST = { start: WRAP.start.slice(), goal: WRAP.goal.slice() };
FIST.start.splice(2, 5, -90, -30, -50, -15, 5); FIST.goal.splice(2, 5, -90, -10, 60, -15, -40);

/**
 * Flames are drawn without smoothing, and when the camera has backed off from the whole column they are only a few dots
 * wide. So this one is worked out at nine points in every dot, and their mean taken as the eye would see it, not the lamp.
 */
const smoothed = ({ material: m }) => {
  m.fragmentShader = m.fragmentShader.replace(/\bq\b/g, 'spot').replace('varying vec2 spot;', 'varying vec2 q; vec2 spot; vec4 part;')
    .replace('void main()', 'void flame()').replace('discard', 'return').replaceAll('gl_FragColor', 'part') + `
    void main() {
      vec2 a = dFdx(q) / 3., b = dFdy(q) / 3.; vec3 sum = vec3(0.);
      for (int i = 0; i < 9; i++) {
        spot = q + a * float(i % 3 - 1) + b * float(i / 3 - 1); spot.y = max(spot.y, 0.);
        part = vec4(0.); flame(); sum += part.rgb / (1. + part.r) / 9.;
      }
      gl_FragColor = vec4(sum / (1. - sum.r), 1.);
    }`;
};
const strung = m => ['Beads', 'Drops', 'Wires'].includes(m.name);
const CLOSE = { yaw: -.39, pitch: .12, dist: 2.05, target: [0, 1.11, 0] };        // where the camera stands while only a part is in the air
const HEAVY = 3;                                   // the whole column comes up no faster than the camera backs off, or the flames would leave the picture

export default {
  key: 'cabinet', name: '水晶烛台柱', url: 'assets/objects/cabinet.glb', thumb: { yaw: -.39, pitch: .12, room: 1.06 },
  tips: {
    hold: '握住水晶柱身把烛台端起来，坠子会跟着晃，火光在里面闪',
    pinch: '捏住一支细蜡烛就能抽出来，火苗跟着走',
    touch: '指尖碰一碰水晶坠子，一串串地晃起来',
  },
  mass: 2.6, scale: .75, snap: .06, hz: .85, damp: .16, pull: 8, speed: 1.8, lift: .17, liftTime: .6,
  view: { yaw: -.39, pitch: .13, dist: 1.78, target: [0, 1.045, 0] },
  lifted: { yaw: -.39, pitch: .1, dist: 4.55, target: [0, .68, 0] },
  body: { com: [0, .42, 0], steady: true, upright: 4, bounce: .1 },
  collide: m => !strung(m) && m.material.name !== 'Wick',
  stroke: { smooth: .012, tilt: 16, lean: [.8, -.5, -.3] },          // the forearm in from the left: from above it would hide the candles
  grips: [
    wrapAt({
      at: [0, TOP + .095, 0], axis: [0, 1, 0], palm: [.6, 0, -.8], radius: .017, ...FIST, part: 'Holder', mass: .8, lift: .12, hz: 2.2, damp: .3, lifted: CLOSE,
      tip: '握住水晶柱身，把整座烛台从柱子上端走', body: { com: [0, TOP + .2, 0] },
    }),
    {
      // By a corner of the cap: four fingers over the front edge and in under its lip, the thumb down the side.
      mode: 'hold', at: [-.17, .845, .17], approach: [.562, -.648, -.515], hover: .05, seat: .05, pull: HEAVY,
      palmM: palmBasis({ pos: [-.239, .887, .167], fingers: [.465, -.268, .844], palm: [.562, -.648, -.515] }),
      start: pose({ thumb: [-86, -29, -50, -10, 0], index: [2, 3, 10, -6], middle: [2, 1, 10, -6], ring: [2, -2, 10, -6], little: [2, -5, 10, -6] }),
      goal: pose({ thumb: [-86, -4, 48, -10, -40], index: [-64, 3, 86, -60], middle: [-64, 1, 86, -60], ring: [-64, -2, 86, -60], little: [-64, -4, 86, -60] }),
      tip: '扣住顶板的一角，单手把整根柱子连烛台提起来',
    },
    pinchAt({
      // Ring and little finger stay open: there is nothing for them to do on a candle this thin.
      at: [-.1456, TOP + .385, .0265], axis: [1, 0, 0], dir: [0, 0, 1], width: .019, tripod: true, others: { ring: [-16, 0, 34, -18], little: [-12, -6, 30, -16] },
      part: 'Candle-3', mass: .05, lift: .08, hz: 4, damp: .8, lifted: CLOSE, tip: '捏住这支蜡烛，从烛座里抽出来',
    }),
    pinchAt({ at: [.176, .8455, .178], axis: [-.22, -1, -.01], dir: [-.27, 0, -.96], width: .028, tripod: true, pull: HEAVY, tip: '两三根手指捏住顶板的一角，整根柱子就离了地' }),
  ],
  finish(m, o) {
    // Glass lets the light through. What the stones of the stem make of it is in the picture on the column's top;
    // arms, pans and what hangs would only leave grey smudges beside it.
    if (m.name === 'Rod' || strung(o) || o.name.startsWith('Pan')) o.castShadow = false;
    if (m.name === 'Felt' || m.name === 'Wood') m.vertexColors = false;
    if (m.name === 'Paint') { m.color.setRGB(.65, .615, .56); m.roughness = .56; m.specularIntensity = .35; m.map = null; }
  },
  build({ root, studio }) {
    const get = n => root.getObjectByName(n), silver = get('Holder'), column = get('Plinth').getObjectByProperty('isMesh', true);
    const wax = new Candles([0, 1, 2, 3, 4].map(i => get('Candle-' + i)), { studio, power: .05, glow: .45, flame: { height: .026, width: .0098 }, top: [.53, .45, .305], foot: [.55, .485, .375], tray: [.0125, .0112] }), { hooks } = wax;
    const strings = new Strings(root, [0, 1, 2, 3, 4].map(i => get('Pan-' + i)));
    const { tone, centre, spread } = studio.paper, set = { tone, centre, spread, boxIn: { value: new T.Matrix4() }, stands: { value: 1 }, fallen: { value: column.material.map } };
    const sits = { Foot: [[0, .021], 1], Column: [[.021, .0125]], Knop: [[.0125, .0125]], Baluster: [[.0145, .011]], Flare: [[.0105, .0126]] };
    const kinds = {
      Paint: () => [wax.light, paint(set)], Silver: () => [plate(set), wax.light], Rod: () => [rod(set), wax.light],
      Crystal: ({ name, geometry }) => [stone(geometry, set, ...(sits[name] ?? (name.startsWith('Pan') ? [[.0125, .0128]] : []))), wax.light],
    };
    for (const [o, kit] of hooks) hooks.set(o, [kit, within]);
    wax.flames.forEach(smoothed);
    root.traverse(o => {
      if (!o.isMesh || hooks.has(o)) return;
      o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };     // shadows as fine as the thing itself
      hooks.set(o, kinds[o.material.name]?.(o) ?? wax.light);
    });
    // A drop is too thin to find with a finger. When stroked, a closed ring just inside those of each pan stands for them, so
    // that the fingertip comes to rest among them and pushes them.
    const outline = new T.Group(), copy = (g, m) => { const o = new T.Mesh(g); o.applyMatrix4(m); outline.add(o); return o; }, from = v3();
    for (let i = 0; i < 5; i++) copy(new T.CylinderGeometry(.024, .024, .052, 24), get('Pan-' + i).matrixWorld).position.y -= .0165;
    root.traverse(o => { if (o.isMesh && !strung(o) && o.material.name !== 'Wick') copy(o.geometry, o.matrixWorld); });
    let shape = null;
    return {
      hooks, loose: wax.flames,
      update(dt, play) {
        const { item } = play;
        shape ??= { grip: item.contact.bvh, touch: bvhOf(outline) };
        item.bvh = item.contact.bvh = play.mode === 'touch' ? shape.touch : shape.grip;
        const back = set.boxIn.value.copy(play.worldOf(column)).invert(), away = from.setFromMatrixPosition(play.worldOf(silver)).applyMatrix4(back).length();
        set.stands.value = Math.exp(-((away / .02) ** 2));
        const swinging = strings.update(dt, play.worldOf(silver), play.capsules), burning = wax.update(dt, play);
        return swinging || burning;
      },
    };
  },
};
