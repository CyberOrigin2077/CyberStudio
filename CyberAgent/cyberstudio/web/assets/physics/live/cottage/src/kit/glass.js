// Glass and cut crystal, for meshes made with tools/export/kit_glass.py.
//
//   build({ root }) { return { hooks: new Map([[goblets, crystal()], [door, pane({ lamp: lamp({ ... }) })]]) }; }
//   finish(m, mesh) { if (it is one of these) clear(m); }
//
// Nothing is drawn a second time to be seen through the glass. A pane lets the picture behind it
// through by blending and adds what it mirrors. Crystal is turned on a lathe, so the shader can follow
// the line of sight through the wall, the hollow and the wall opposite; it looks up the studio where the
// line comes out, once per colour, and lets the picture behind through only where it stayed straight.
// One layer of front faces is enough for both. Give overlapping glass a `renderOrder`: 1 for what lies
// deepest, 3 for what is nearest to the viewer.
//
//   crystal({ spread, room, lamp })     spread: how far the colours come apart (0 none, 1 lead crystal, 2 showy)
//   pane({ wave, room, lamp })          wave: unevenness of old sheet glass (0 float glass, 1 a hand-made window pane)
//
// What the glass finds when it looks around, besides the studio, its paper and the hand:
//   lamp({ at, across, up, light })     a strip softbox only the glass sees: a flat pane mirrors one
//                                       direction and mostly finds nothing there. World space, half sizes as vectors;
//                                       brightest along the side `across` points away from
//   room({ lo, hi, hole, tone, lit })   the inner walls of a cabinet, and the studio only through its opening.
//                                       Object space, open towards +Z; `hole` = [x, y, half width, half height] of an
//                                       oval, `lit` = GLSL for the share of the light outside that a wall gets at `h`
// Call follow(matrixWorld) of a room in update(). `indoors()` lights whatever else is in it.
//
// The marks in the vertex colours are clamped wherever they are read: smoothing the edges looks them up
// a little outside of thin triangles, where they run past 0 and 1 and would leave black pixels.
import * as T from '../../vendor/three/three.module.js';
import { HAND_IN, mirror } from '../mirror.js';
import { hook } from '../studio.js';
import { NOISE } from './noise.js';

/** In `finish`: the shader mixes the colours itself and only asks for them to be laid over the picture. */
export function clear(m) {
  Object.assign(m, { transparent: true, depthWrite: false, blending: T.CustomBlending, blendSrc: T.OneFactor, blendDst: T.OneMinusSrcAlphaFactor, metalness: 0, roughness: .02 });
  m.color.setScalar(0);
  return m;
}

const v3 = a => ({ value: new T.Vector3(...a) });

/**
 * Moving pictures look at a pixel once, in its middle, even if the triangle only covers a corner of it: normals and marks
 * are then read outside of the triangle, and small things get a rim of stray dots. This keeps them inside, and
 * whatever else is named.
 */
export function within(s, ...names) {
  const all = new RegExp(`(?<!centroid )varying (\\w+ (?:${['vNormal', 'vColor', ...names].join('|')});)`, 'g');
  for (const k of ['vertexShader', 'fragmentShader']) s[k] = s[k].replace(/#include <((?:normal|color)_pars_\w+)>/g, (_, name) => T.ShaderChunk[name]).replace(all, 'centroid varying $1');
}

export const lamp = ({ at, across, up, light }) => ({
  uniforms: { lampAt: v3(at), lampAcross: v3(across), lampUp: v3(up), lampLight: v3(light) },
  glsl: `uniform vec3 lampAt, lampAcross, lampUp, lampLight;
      vec3 lampIn(vec3 p, vec3 d, float blur) {
        vec3 n = cross(lampAcross, lampUp); float t = dot(lampAt - p, n) / dot(d, n);
        if (!(t > 0.)) return vec3(0.);
        vec3 h = p + d * t - lampAt; float wide = length(lampAcross), high = length(lampUp), soft = .006 + t * blur;
        float x = dot(h, lampAcross) / wide, y = abs(dot(h, lampUp)) / high;
        // Feathered: sharp along one side, and from there it fades to the other side and to its ends. Blurred, it is as much light on more room.
        return lampLight / (1. + .5 * soft / wide) * smoothstep(-wide - soft, soft - wide, x) * (1. - smoothstep(-wide, wide + soft, x)) * (1. - smoothstep(.5 * high, high + soft, y));
      }`,
});

export const room = ({ lo, hi, hole, tone, lit }) => {
  const back = { value: new T.Matrix4() };       // from the world into the object's own space
  return {
    uniforms: { roomIn: back, roomLo: v3(lo), roomHi: v3(hi), roomTone: v3(tone), roomHole: { value: new T.Vector4(...hole) } },
    follow(world) { back.value.copy(world).invert(); },
    glsl: `uniform mat4 roomIn; uniform vec3 roomLo, roomHi, roomTone; uniform vec4 roomHole;
      // What a wall in the open gets that faces the way the opening does.
      vec3 outdoors() { return getIBLIrradiance(normalize((viewMatrix * vec4(vec3(0., 0., 1.) * mat3(roomIn), 0.)).xyz)); }`,
    seen: `
        vec3 o = (roomIn * vec4(p, 1.)).xyz, e = mat3(roomIn) * d;
        e += vec3(1e-5); vec3 t = (mix(roomLo, roomHi, step(0., e)) - o) / e;
        float far = min(t.x, min(t.y, t.z)), open = 0.; vec3 h = o + e * far;
        if (t.z <= far && e.z > 0.) {
          float w = length((h.xy - roomHole.xy) / roomHole.zw), soft = .012 + blur;
          open = 1. - smoothstep(1. - soft, 1. + soft, w);
        }
        vec3 c = roomTone * outdoors() * RECIPROCAL_PI * (${lit});
        if (open > 0.) c = mix(c, studioIn(p + d * far, d, blur, key, rim), open);
        return c;`,
  };
};

/** GLSL `lightFrom(place, direction, blur, key, rim)`: what is to be seen there, in world space. */
const surroundings = (inside, strip) => `
      ${strip?.glsl ?? ''}
      vec3 studioIn(vec3 p, vec3 d, float blur, float key, float rim) {
        vec3 c = textureCubeUV(envMap, d, blur).rgb;
        if (d.y < 0. && p.y > 0.) {        // the paper under everything is brighter than the floor in that map
          vec2 far = d.xz * p.y / d.y;
          vec3 light = getIBLIrradiance(normalize((viewMatrix * vec4(0., 1., 0., 0.)).xyz)) + keyTint * 2.22 + rimTint * 1.25;
          c = mix(c, vec3(.054, .059, .056) * light, smoothstep(0., .12, -d.y) * exp(-.05 * dot(far, far)));
        }
        vec2 s = textureCubeUV(cardMap, d, blur).rg;
        c += keyTint * s.r * key + rimTint * s.g * rim;
        ${strip ? 'c += lampIn(p, d, (.03 + blur) * blur);' : ''}
        vec4 h = handIn(p, d, .02 + .4 * blur);
        return mix(c, h.yzw, h.x);
      }
      ${inside?.glsl ?? ''}
      vec3 lightFrom(vec3 p, vec3 d, float blur, float key, float rim) {
        ${inside?.seen ?? 'return studioIn(p, d, blur, key, rim);'}
      }
      float fresnel(float c) { return .04 + .96 * pow(clamp(1. - c, 0., 1.), 5.); }
      // The skin of something small turns within a pixel and mirrors all it turns past, not one bright spot in one pixel and
      // none in the next. A still looks at each pixel in many places and needs less of this.
      float sweep(vec3 n) { float turn = length(fwidth(n)); return min(.4, mix(sqrt(turn), .6 * turn, still)); }`;

const ids = new Map();
const idOf = (...parts) => { const k = parts.join('|'); if (!ids.has(k)) ids.set(k, ids.size); return ids.get(k); };

/** Adds the shared parts to a shader: `vPlace` in world space, lightFrom(), and whatever `more` GLSL needs them. */
function prepare(s, uniforms, { room: inside, lamp: strip }, more = '') {
  Object.assign(s.uniforms, mirror, uniforms, inside?.uniforms, strip?.uniforms);
  s.vertexShader = 'varying vec3 vPlace;\n' + s.vertexShader.replace('#include <project_vertex>', '#include <project_vertex>\nvPlace = (modelMatrix * vec4(transformed, 1.)).xyz;');
  // After the environment lookups it needs, which three.js declares before its shadows.
  const own = [['float cloud(', NOISE], ['vec4 handIn(', HAND_IN]].map(([has, glsl]) => s.fragmentShader.includes(has) ? '' : glsl);
  s.fragmentShader = 'varying vec3 vPlace;\n' + s.fragmentShader.replace('#include <shadowmap_pars_fragment>', ['#include <shadowmap_pars_fragment>', ...own, surroundings(inside, strip), more].join('\n'));
}
const kindOf = around => idOf(around.room?.seen, !!around.lamp);

export function crystal({ spread = 1, ...around } = {}) {
  const own = { spread: { value: spread } };
  return hook('crystal' + kindOf(around), s => {
    prepare(s, own, around, `
      uniform float spread;
      const float LEAD = 1.545;
      // How far along d the circle round the axis is, seen from inside it or from its line.
      float across(vec2 o, vec2 d, float r) {
        float dd = max(dot(d, d), 1e-6), h = dot(o, d);
        return (sqrt(max(h * h - dd * (dot(o, o) - r * r), 0.)) - h) / dd;
      }
      // The way out of the piece at o, where its profile leans up by \`up\` and \`cut\` of it is ground into flats.
      vec3 outward(vec2 o, float up, float flats, float cut) {
        float a = atan(o.y, o.x), one = PI2 / flats;
        a = mix(a, (floor(a / one) + .5) * one, cut);
        return vec3(vec2(cos(a), sin(a)) * sqrt(max(1. - up * up, 0.)), up).xzy;
      }
      // The line e meets the piece at o, measured from its axis, where the skin faces m. Back comes its direction
      // inside the glass where it leaves it again, and in m the way out there.
      vec3 follow(vec3 e, inout vec3 m, vec2 o, float wall, float cut, float flats) {
        vec3 d = refract(e, m, 1. / LEAD);
        float r = length(o), up = m.y, hollow = r * (1. - wall), h = dot(o, d.xz), dd = dot(d.xz, d.xz), hit = h * h - dd * (r * r - hollow * hollow);
        if (h < 0. && hit > 0.) {
          o -= d.xz * (h + sqrt(hit)) / dd;
          vec3 side = outward(o, up, flats, 0.), air = refract(d, side, LEAD);
          if (dot(air, air) > .5) {
            o += air.xz * across(o, air.xz, hollow);
            d = refract(air, -outward(o, up, flats, 0.), 1. / LEAD);
          } else d = reflect(d, side);
        }
        // It gets out at the far side, or below, or is thrown back into the glass and tries again.
        for (int i = 0; i < 3; i++) {
          o += d.xz * across(o, d.xz, r);
          m = outward(o, up, flats, cut);
          float k = dot(d, m);
          if (k < 0.) m = vec3(0., sign(d.y), 0.);
          if (k < 0. || 1. - LEAD * LEAD * (1. - k * k) > 0.) break;
          d = reflect(d, m);
        }
        return d;
      }`);
    s.vertexShader = 'varying vec2 vAxis; flat varying mat3 vTurn;\n' + s.vertexShader.replace('#include <project_vertex>', '#include <project_vertex>\nvAxis = vec2(uv.x, uv.y - 1.); vTurn = mat3(modelMatrix);');
    s.fragmentShader = 'varying vec2 vAxis; flat varying mat3 vTurn;\n' + s.fragmentShader.replace('#include <opaque_fragment>', `
        {
          float wall = clamp(vColor.r, 0., 1.), cut = clamp(vColor.g, 0., 1.), flats = max(floor(vColor.b * 255. + .5), 3.);
          vec3 eye = normalize(vPlace - cameraPosition), n = inverseTransformDirection(normal, viewMatrix);
          float c = clamp(-dot(eye, n), .02, 1.), fuzz = sweep(n);
          // In the frame of the piece from here on. Near by, one line of sight for each colour does. From afar it does not tell
          // what is in a pixel, and in moving pictures cut glass would crumble into dots: there six lines share it, uncoloured.
          vec3 e = eye * vTurn, face = n * vTurn, faceX = dFdx(face), faceY = dFdy(face), light = vec3(0.), bent = vec3(0.);
          vec2 axisX = dFdx(vAxis), axisY = dFdy(vAxis);
          float apart = .028 * spread * (1. - .9 * face.y * face.y);     // a thin foot is no prism
          float near = max(still, 1. - smoothstep(.0004, .0012, length(fwidth(vAxis))));
          int lines = near < 1. ? 6 : 3;
          for (int i = 0; i < lines; i++) {
            int k = i % 3;
            vec2 off = (1. - near) * (fract(float(i) * vec2(.7549, .5698) + vec2(.13, .31)) - .5);
            vec3 m = normalize(face + faceX * off.x + faceY * off.y), d = follow(e, m, vAxis + axisX * off.x + axisY * off.y, wall, cut, flats);
            vec3 q = refract(d, -m, LEAD + (float(k) - .8) * apart);
            if (dot(q, q) < .5) q = normalize(d - m * dot(d, m));        // along the skin, where the last colour to get out goes
            vec3 share = mix(vec3(1.), 3. * vec3(k == 0, k == 1, k == 2), near) / float(lines) * smoothstep(.05, .30, distance(q, e));
            bent += share;
            // A glint in a corner of one pixel must not turn all of it white, and be gone in the next picture.
            light += share * min(lightFrom(vPlace, vTurn * q, .02 + .03 * wall + fuzz, lit[ 0 ], lit[ 1 ]), mix(1.6, 40., still));
          }
          float f = fresnel(c), stays = (1. - f) * (1. - f);
          light *= stays * mix(vec3(1.), vec3(.93, .97, .95), clamp(1.6 * wall * c, 0., 1.));
          // Mirrored by the skin towards the viewer, and once more, upside down, by the far one.
          light += f * lightFrom(vPlace, reflect(eye, n), .02 + fuzz, lit[ 0 ], lit[ 1 ]);
          light += stays * .8 * fresnel(.35 + .65 * c) * lightFrom(vPlace, reflect(eye, normalize(n + 2. * c * eye)), .04 + fuzz, lit[ 0 ], lit[ 1 ]);
          gl_FragColor = vec4(light, 1. - stays * (1. - dot(bent, vec3(1. / 3.))));
        }`);
    within(s, 'vPlace', 'vAxis');
  });
}

export function pane({ wave = .5, ...around } = {}) {
  const own = { wave: { value: wave } };
  return hook('pane' + kindOf(around), s => {
    prepare(s, own, around, 'uniform float wave;');
    s.vertexShader = 'varying vec3 vSpot;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvSpot = position * 1000.;');
    s.fragmentShader = 'varying vec3 vSpot;\n' + s.fragmentShader.replace('#include <opaque_fragment>', `
        {
          float rim = clamp(vColor.r, 0., 1.);
          vec3 eye = normalize(vPlace - cameraPosition), n = inverseTransformDirection(normal, viewMatrix);
          n = normalize(n + wave * (.0022 * swell(vSpot, .014) + .0003 * swell(vSpot + 70., .06)) * (1. - rim));
          float c = clamp(-dot(eye, n), 0., 1.), f = fresnel(c), stays = (1. - f) / (1. + f);    // both faces
          vec3 light = (1. - stays) * lightFrom(vPlace, reflect(eye, n), .015 + sweep(n), lit[ 0 ], lit[ 1 ]);
          // Light that ran along inside the sheet comes out at its edge, green from the long way.
          vec3 day = ${around.room ? 'outdoors() * .5' : 'getIBLIrradiance(normal)'} * RECIPROCAL_PI, glow = vec3(.30, .62, .48) * (.55 * day + .45 * lightFrom(vPlace, normalize(eye + .9 * n), .3, lit[ 0 ], lit[ 1 ]));
          float edge = .62 * rim * rim + .010;
          gl_FragColor = vec4(light + edge * glow, 1. - stays * (1. - edge));
        }`);
  });
}

/**
 * For matt or glazed things that stand in a room() and never move there. The light on them is worked out by the exporter,
 * with every shadow: what falls on a spot, as a share of what a wall in the open gets, divided by `gain`. It comes in
 * the vertex colours or, with `map`, in the picture the mesh carries. The lamps of the studio leave them alone.
 */
export function indoors({ room: inside, lamp: strip, gain = 1, map = false }) {
  return hook('indoors' + map + idOf(inside.seen, !!strip), s => {
    prepare(s, { gain: { value: gain } }, { room: inside, lamp: strip }, 'uniform float gain;');
    s.fragmentShader = s.fragmentShader.replace('#include <map_fragment>', '').replace('#include <color_fragment>', '').replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
        {
          reflectedLight.directDiffuse = vec3(0.);
          iblIrradiance = outdoors() * gain * ${map ? 'texture2D(map, vMapUv).rgb' : 'max(vColor.rgb, 0.)'};
          radiance = iblIrradiance * roomTone * RECIPROCAL_PI;
          #ifdef USE_CLEARCOAT
            clearcoatRadiance = lightFrom(vPlace, inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix), material.clearcoatRoughness, 1., 1.);
          #endif
        }`);
    within(s);
  });
}
