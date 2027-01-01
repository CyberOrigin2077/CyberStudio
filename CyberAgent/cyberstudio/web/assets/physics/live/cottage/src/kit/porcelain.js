// Glazed porcelain, for any mesh that went through `glazed()` in tools/export/kit_porcelain.py.
//
//   build() { return { hooks: new Map([[mesh, porcelain({ ...CREAM })]]) }; }
//   finish(m) { glazed(m); }
//
// `ownShadows(root)` in `build` keeps small hollows clean.
//
// The material's own colour is the glaze where it lies evenly. Over it come a slightly uneven
// surface, glaze pooled in hollows and drawn thin on edges, bare clay at the foot, light through
// thin walls, light thrown from wall to wall inside a hollow, and in the shine the paper with the
// object's shadow, the hand and whatever stands next to it.
//
//   pooled, worn, clay   colours of thick glaze, of an edge, of the unglazed foot (linear)
//   wave                 how uneven the surface is (1 = a good hand-finished plate)
//   shine                how much light gets through: the share at no thickness, and the depth in mm that takes 63% of it
//   warm                 colour of the light that came through
//   paint                { glsl, metal, uniforms, head }: decoration under the glaze. `glsl` sets `vec3 ink` and `float
//                        cover` and may use `q` (mm, object frame), `vGlazeUv`, `pool`, `px` (mm per pixel), `cloud()`;
//                        `head` declares its uniforms; `metal: true` makes it gold lustre on top of the glaze instead
//   beside               { glsl, uniforms, head }: something that stands close by, such as the cup on this saucer. `glsl` sets
//                        `vec4 seen` (x: how much of the reflection it covers, yzw: its light) and `vec3 glow` (the light it
//                        throws on this surface); it may use `vPlace`, `out3` (normal) and `away` (reflection), all in world
//                        space, and `lightAt(point, normal)`, the light that falls on any other place, or `lightOver(point,
//                        normal, metres)` for a patch that wide, as `glow` wants it. Where it knows the shape better than the
//                        vertex colours do it may set `open`, how much of a mirrored ray gets away
//
// `rimAt()` is the grip for tableware: a rim so close to the table that a finger only just fits under it.
// `keepUp()` and `overPaper()` go with it, in `update`.
import * as T from '../../vendor/three/three.module.js';
import { palmBasis, pose } from '../grips.js';
import { CHAINS, FINGERS } from '../hand.js';
import { hook } from '../studio.js';
import { HAND_IN, mirror } from '../mirror.js';
import { NOISE } from './noise.js';

/** The two porcelains of the salon: warm cream for the scalloped plates, a cooler white for the tea things. */
export const CREAM = { pooled: [.50, .44, .335], worn: [.70, .61, .48], clay: [.68, .61, .50], warm: [1, .74, .48] };
export const WHITE = { pooled: [.50, .52, .47], worn: [.72, .69, .61], clay: [.70, .66, .58], warm: [1, .80, .58] };

/**
 * A maker's mark to print under a foot. As the `head` of a paint it gives `stamp(p)`: how much ink there is
 * `p` millimetres from its middle. It is 15 mm across.
 */
export const STAMP = `
  float stamp(vec2 p, float px) {
    float r = length(p), turn = atan(p.y, p.x), tenth = mod(turn, .6283185) - .3141593, w = .035 + .5 * px;
    float line = min(min(abs(r - 7.3) - .15, abs(r - 6.6) - .06), min(abs(r - 3.5 - .3 * cos(turn * 10.)) - .13, length(vec2(r * cos(tenth) - 5.2, r * sin(tenth))) - .36));
    line = min(line, r - 1.1 - .55 * cos(turn * 5.));
    return 1. - smoothstep(-w, w, line);
  }`;

/** For `scalloped_plate`: sepia brushed into the groove round the beads. It settles darkest at their feet and leaves their tops white. */
export const SEPIA = { head: STAMP, glsl: `
  vec2 at = vGlazeUv * 10.;                      // mm from the middle of the nearest bead; 10 away is the well, -10 the underside
  if (at.y < -9.) {
    ink = vec3(.115, .062, .038);
    if (dot(q.xz, q.xz) < 64.) cover = stamp(q.xz, px) * (.55 + .4 * smoothstep(.25, .5, cloud(q * 1.1)));
  } else if (at.y > 9.) {                        // hair-fine grey traces of cutlery, to be found from close by
    vec2 cell = floor(q.xz / 17.), o = q.xz - 17. * (cell + .35 + .3 * vec2(grain(vec3(cell, 3.)), grain(vec3(cell, 9.))));
    float turn = 6.283 * grain(vec3(cell, 5.)), size = grain(vec3(cell, 13.));
    o = vec2(o.x * cos(turn) + o.y * sin(turn), o.y * cos(turn) - o.x * sin(turn));
    ink = vec3(.20, .19, .18);
    cover = .34 * (1. - smoothstep(.03, .05 + .5 * px, abs(o.y + (size - .5) * .05 * o.x * o.x))) * (1. - smoothstep(1.5, 2. + 4. * size, abs(o.x))) * step(.4, size) * min(1., .1 / px);
  } else {
    float shake = cloud(q * .55 + 60.) - .5, hair = cloud(q * 2.6 + 80.) - .5;
    float across = abs(at.y) + .32 * shake + .10 * hair, foot = length(at / vec2(2., 1.45)) + .10 * shake + .05 * hair, soft = .06 + px * .5;
    cover = (1. - smoothstep(2.1 - soft, 2.1 + soft, across)) * smoothstep(1. - soft, 1.06 + soft, foot);
    ink = mix(vec3(.205, .135, .088), vec3(.078, .046, .029), clamp(1.25 - 1.1 * (foot - 1.) + .8 * shake, 0., 1.) * .8);
  }` };

const kinds = new Map();                         // one shader per kind of painting and company
export function porcelain({ pooled, worn, clay, warm, wave = 1, shine = [.5, 1.5], paint = null, beside = null }) {
  const own = {
    pooled: { value: new T.Color(...pooled) }, worn: { value: new T.Color(...worn) }, clay: { value: new T.Color(...clay) },
    warm: { value: new T.Color(...warm) }, wave: { value: wave }, shine: { value: new T.Vector2(...shine) }, ...paint?.uniforms, ...beside?.uniforms,
  };
  const head = (paint?.head ?? '') + (beside?.head ?? ''), id = [head, paint?.glsl, !!paint?.metal, beside?.glsl].join('|');
  if (!kinds.has(id)) kinds.set(id, kinds.size);
  return hook('porcelain' + kinds.get(id), s => {
    Object.assign(s.uniforms, own, mirror);
    // Slow variation is worked out per vertex.
    s.vertexShader = `varying vec3 vCast, vPlace; varying vec4 vSlow; varying vec2 vGlazeUv;${NOISE}\n` + s.vertexShader
      .replace('#include <begin_vertex>', `#include <begin_vertex>
        vCast = position * 1000.; vPlace = (modelMatrix * vec4(position, 1.)).xyz;
        vGlazeUv = uv;
        vSlow = vec4(swell(vCast, .21) * .0085 + swell(vCast + 90., .52) * .0062, cloud(vCast * .07 + 7.));`);
    s.fragmentShader = `varying vec3 vCast, vPlace; varying vec4 vSlow; varying vec2 vGlazeUv;
      uniform vec3 pooled, worn, clay, warm; uniform vec2 shine; uniform float wave;
      uniform mat3 normalMatrix;
      ${head}
      float bare = 0., gilt = 0.; vec3 body = vec3(0.);
      ${NOISE}${HAND_IN}
      ` + s.fragmentShader
      .replace('#include <shadowmap_pars_fragment>', `#include <shadowmap_pars_fragment>
        #if NUM_DIR_LIGHT_SHADOWS > 0
          uniform mat4 directionalShadowMatrix[ NUM_DIR_LIGHT_SHADOWS ];
        #endif
        // Four quick looks into a shadow map: round a place in the map, for whoever hooks in after this kit,
        float clearTo(sampler2D map, float texel, float bias, vec4 c) {
          vec3 p = c.xyz / c.w;
          if (p.x < 0. || p.x > 1. || p.y < 0. || p.y > 1. || p.z > 1.) return 1.;
          float phi = 6.2831853 * ign(gl_FragCoord.xy + 5.588238 * noiseSeed), on = 0.;
          for (int i = 0; i < 4; i++) on += step(p.z + bias, shadowDepth(map, p.xy + vogel(i, 4, vec2(cos(phi), sin(phi))) * texel * 3.5));
          return on * .25;
        }
        // and spread over a patch a by b of what stands there.
        float clearOver(sampler2D map, float bias, mat4 to, vec3 at, vec3 a, vec3 b) {
          float phi = 6.2831853 * ign(gl_FragCoord.xy + 5.588238 * noiseSeed), on = 0.;
          for (int k = 0; k < 4; k++) {
            vec2 o = vogel(k, 4, vec2(cos(phi), sin(phi)));
            vec4 c = to * vec4(at + a * o.x + b * o.y, 1.); vec3 p = c.xyz / c.w;
            on += p.x < 0. || p.x > 1. || p.y < 0. || p.y > 1. || p.z > 1. ? 1. : step(p.z + bias, shadowDepth(map, p.xy));
          }
          return on * .25;
        }
        // Light that falls on another place, facing n, taken together over so many metres round it: seen from here it is
        // blurred, so a few samples will do.
        vec3 lightOver(vec3 at, vec3 n, float wide) {
          vec3 v = normalize((viewMatrix * vec4(n, 0.)).xyz), sum = (1. - still) * getIBLIrradiance(v), a = normalize(cross(n, abs(n.y) < .9 ? vec3(0., 1., 0.) : vec3(1., 0., 0.))) * wide, b = cross(n, a);
          #if NUM_DIR_LIGHT_SHADOWS > 0
            float on;
            #pragma unroll_loop_start
            for ( int i = 0; i < NUM_DIR_LIGHT_SHADOWS; i ++ ) {
              on = dot( v, directionalLights[ i ].direction );
              if ( on > 0. && directionalLights[ i ].color.g > 0. ) sum += directionalLights[ i ].color * on * clearOver( directionalShadowMap[ i ], directionalLightShadows[ i ].shadowBias, directionalShadowMatrix[ i ], at, a, b );
            }
            #pragma unroll_loop_end
          #endif
          return sum;
        }
        vec3 lightAt(vec3 at, vec3 n) { return lightOver(at, n, .0012); }`)
      .replace('#include <color_fragment>', `
        // At a silhouette the vertex colours overshoot a little.
        float even = vColor.r * 2. - 1., pool = max(even, 0.), edge = max(-even, 0.), sky = clamp(vColor.g, 0., 1.), wall = max(vColor.b, 0.) * 10.;
        vec3 q = vCast, dx = dFdx(vCast), dy = dFdy(vCast);
        float px = max(length(dx), length(dy)), broad = vSlow.w, fine = cloud(q * .8 + 3.);
        diffuseColor.rgb = mix(diffuseColor.rgb, pooled, clamp(1.15 * smoothstep(.04, .9, pool) + (broad - .5) * .22 + (fine - .5) * .07, 0., 1.));
        // On the crest of a lip the glaze has run off, here more and there less.
        float rub = smoothstep(.34, .72, edge + .30 * (cloud(q * .16 + 31.) - .5) + .12 * (cloud(q * .9 + 5.) - .5));
        diffuseColor.rgb = mix(diffuseColor.rgb, worn, rub * .55);
        if (vColor.a > 0.) {         // the foot is wiped clean before firing, and the glaze rolls up where it stops
          float line = vColor.a + .10 * (cloud(q * .22 + 11.) - .5) + .035 * (cloud(q * 1.3 + 2.) - .5), soft = min(.1, px * .12) + .012;
          bare = smoothstep(.5 - soft, .5 + soft, line);
          diffuseColor.rgb = mix(diffuseColor.rgb, pooled * .86, smoothstep(.16, .47, line) * (1. - bare) * .8);
          vec3 raw = clay * (.80 + .22 * cloud(q * .45) + .22 * cloud(q * 2.1 + 9.));
          raw *= 1. - .35 * smoothstep(.62, .9, cloud(q * .3 + 40.)) * smoothstep(.75, 1., vColor.a);  // scuffed by many tables
          diffuseColor.rgb = mix(diffuseColor.rgb, raw, bare);
        }
        if (px < .085) {             // a few specks of iron from the clay, for whoever looks closely
          vec3 cell = floor(q / 4.), at = vec3(grain(cell + 3.), grain(cell + 11.), grain(cell + 23.));
          float size = .07 + .11 * at.y * at.y;
          diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.21, .14, .085), step(.98, grain(cell + 41.)) * .55 * (1. - smoothstep(size - px * .5, size + px, length(q - (cell + .2 + .6 * at) * 4.))) * (1. - smoothstep(.05, .085, px)));
        }
        ${paint ? `{
          body = diffuseColor.rgb;
          vec3 ink = vec3(0.); float cover = 0.;
          ${paint.glsl}
          cover *= 1. - bare;
          diffuseColor.rgb = mix(diffuseColor.rgb, ink, cover);
          ${paint.metal ? 'gilt = cover;' : ''}
        }` : 'body = diffuseColor.rgb;'}`)
      .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = mix(mix(roughnessFactor, .95, bare), .2 + .12 * fine, gilt);')
      .replace('#include <metalnessmap_fragment>', '#include <metalnessmap_fragment>\nmetalnessFactor = max(metalnessFactor, gilt);')
      .replace('#include <clearcoat_normal_fragment_begin>', `#include <clearcoat_normal_fragment_begin>
        {
          vec3 lean = vSlow.xyz + .0050 * swell(q + 20., 1.4) * (1. - smoothstep(.6, 2., px));
          if (px < .55) lean += .0026 * swell(q + 50., 4.6) * (1. - smoothstep(.15, .55, px));
          lean *= wave;
          if (bare > 0. && px < .5) lean += bare * .24 * (vec3(cloud(q * 2.4), cloud(q * 2.4 + 9.), cloud(q * 2.4 + 17.)) - .5) * (1. - smoothstep(.1, .5, px));
          lean = normalMatrix * lean;
          normal = normalize(normal - lean + normal * dot(lean, normal));
          #ifdef USE_CLEARCOAT
            clearcoatNormal = normal;
          #endif
        }`)
      .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
        #ifdef USE_CLEARCOAT
          material.clearcoat *= (1. - bare) * (1. - .75 * gilt);
          material.clearcoatRoughness = clamp(material.clearcoatRoughness + .025 * (broad - .5) + .16 * rub, .02, 1.);
        #endif`)
      .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
        #if defined( RE_IndirectDiffuse ) && defined( USE_ENVMAP ) && defined( USE_CLEARCOAT )
        {
          vec3 away = inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix), out3 = inverseTransformDirection(geometryNormal, viewMatrix), glow = vec3(0.);
          vec4 seen = vec4(0.);
          // The less sky a point sees, the steeper a mirrored ray has to be to get out; the others end on more porcelain.
          float open = smoothstep(-.3, 0., dot(away, out3) - .9 * sqrt(1. - sky));
          ${beside ? `{ ${beside.glsl} }` : ''}
          vec3 around = getIBLIrradiance(geometryNormal), walls = diffuseColor.rgb * (sky * around + .5) * RECIPROCAL_PI;
          radiance = mix(walls, radiance, open);
          // A softbox mirrored whole in a flat plate would burn it out, as it would on film without a flag.
          clearcoatRadiance /= 1. + .11 * max(clearcoatRadiance.r, clearcoatRadiance.b);
          if (away.y < -.02 && bare < .99) {               // the paper it stands on, with its own shadow
            vec3 at = vPlace - away * vPlace.y / away.y, to = at - vPlace;
            clearcoatRadiance = mix(clearcoatRadiance, vec3(.054, .059, .056) * lightAt(at + vec3(0., .001, 0.), vec3(0., 1., 0.)), smoothstep(.02, .14, -away.y) * exp(-1.2 * dot(to, to)));
          }
          clearcoatRadiance = mix(walls, mix(clearcoatRadiance, seen.yzw, seen.x), open);
          if (bare < .99) {
            vec4 h = handIn(vPlace, away, .05);
            clearcoatRadiance = mix(clearcoatRadiance, h.yzw, h.x);
            if (gilt > 0.) radiance = mix(radiance, h.yzw, h.x);
          }
          // White walls light each other: what does not come from the sky comes from more porcelain.
          vec3 closed = body * (1. - sky);
          iblIrradiance *= mix(1., sky, .5);
          iblIrradiance += closed / (1. - .9 * closed) * (sky * around + .5) + glow;
          float through = shine.x * exp(-wall / shine.y) * (1. - bare) * (1. - gilt);
          if (through > .004) reflectedLight.directDiffuse += lightOver(vPlace - out3 * (wall + 1.6) * .001, -out3, .004) * warm * through * RECIPROCAL_PI;
        }
        #endif`);
  });
}

/** In `finish`: colour under glass. The glaze does the shining, the clay below it hardly any. */
export function glazed(m, rough = .035) {
  m.clearcoat = 1; m.clearcoatRoughness = rough; m.specularIntensity = .1; m.roughness = .4; m.metalness = 0;
  return m;
}

/** In `build`: shadows from the real mesh. A simplified one bridges the hollows of a thin body and leaves dark spots in them. */
export function ownShadows(root) {
  root.traverse(o => { if (o.isMesh) o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 }; });
}

const LONG = ['index', 'middle', 'ring', 'little'];

/**
 * Take a rim that lies low over the table: the thumb above, fingers below. The hand comes in from
 * beside it, `out` being the way back, with its fingers all but in place already: there is no room to
 * swing them in from below.
 *   at     point on the rim
 *   palm   { pos, fingers, palm } as for palmBasis()
 *   hand   the closed hand as for pose(), every finger as [MCP, spread, PIP, DIP]
 *   idle   fingers that take no part and keep this pose
 *   open   what the other fingers add to theirs on the way in. Leave each 2 mm over the paper and 1 mm under the rim: the
 *          thing may come to rest half a millimetre lower, and a finger without room is sent in stretched out
 */
export function rimAt({ at, out, palm, hand, idle = [], open = [5, -8, 4], ...grip }) {
  const { wrist, thumb: [turn, sweep, flex, twist, tip] } = hand;
  const bent = (m, p, d) => Object.fromEntries(LONG.map(f => [f, idle.includes(f) ? hand[f] : [hand[f][0] + m, hand[f][1], Math.max(0, hand[f][2] + p), Math.min(0, hand[f][3] + d)]]));
  return {
    mode: 'hold', at, palmM: palmBasis(palm), approach: out.map(x => -x), hover: .05,
    start: pose({ wrist, thumb: [turn, sweep, flex - 34, twist, tip - 18], ...bent(...open) }),
    goal: pose({ wrist, thumb: [turn, sweep, flex + 26, twist, tip + 14], ...bent(-14, 16, -10) }),
    ...grip,
  };
}

/**
 * Call it from `update(dt, play)`; it sees to the first second after the fingers have closed.
 *
 * play.js moves what is held until the hand is in the picture, from the first moment on and before the view has
 * stepped back. In a close view of something flat that would drag it along the table, and a cup through the ring it
 * stands in, before there is air below. So it first goes straight up, then sideways as far as is still needed, and
 * never lower than it is lifted.
 *
 * A piece taken from among others would also sag into them. With `loose` its grip is as firm as `hz` says to begin
 * with, and gives way to that many hertz once there is air below it.
 */
export function keepUp(play) {
  const { hold } = play.item.body, { smoothstep, lerp } = T.MathUtils, move = T.Vector3.prototype.addScaledVector, to = new T.Vector3();
  if (!hold) return;
  const { g } = play.grip;
  if (g.loose) hold.hz = lerp(g.hz, g.loose, smoothstep(play.held, .1, .8));
  if (Object.hasOwn(hold.goal, 'addScaledVector')) return;
  hold.goal.addScaledVector = function (way, far) {          // the last step of that correction
    move.call(this, way, far);
    const lift = (g.lift ?? play.item.spec.lift ?? .05) * smoothstep(play.held, 0, .5), short = play.ground + lift - this.y;
    if (short > 0) move.call(this, to.setFromMatrixColumn(play.studio.camera.matrixWorld, 1), short / to.y);
    to.copy(play.aim).setY(Math.max(play.aim.y, play.ground) + lift);
    return this.lerp(to, 1 - smoothstep(play.held, .25, 1.1));
  };
}

/**
 * For `update(dt, play)` too: keeps the free hand out of the table, which play.js lets it sink into. From one side of a
 * flat thing to the other it turns round close above the paper, and goes over it; stroking low down, only the finger
 * that hangs into the paper makes way, so that the others stay where they are.
 */
export function overPaper(play) {
  if (play.state !== 'free') return;
  const { hand, palm, angles, item: { contact } } = play, touch = play.mode === 'touch';
  if (touch && hand.lowest(palm, angles) < 0) {
    const inv = play.world.clone().invert(), at = palm.clone().premultiply(inv), n = new T.Vector3(0, 1, 0).transformDirection(inv);
    contact.floor = { n, d: -n.dot(new T.Vector3().applyMatrix4(inv)) };
    for (const finger of FINGERS) {
      // At the knuckle, just as far as it takes. The thumb goes in front of the palm: opened out it would hang lower.
      const [j] = CHAINS[finger], from = angles[j], to = finger === 'thumb' ? -85 : 28;
      const sinks = t => { angles[j] = from + (to - from) * t; return contact.clearance(at, angles, { fingers: [finger], limit: .004, step: 2 }) <= 0; };
      let less = 0, more = 0;
      while (more < 1 && sinks(more)) { less = more; more += .125; }
      if (more === 1) more = 0;                              // no way out: then the whole hand goes up
      else if (more) for (let i = 0; i < 6; i++) { const t = (less + more) / 2; if (sinks(t)) less = t; else more = t; }
      angles[j] = from + (to - from) * more;
    }
    contact.floor = null;
    hand.setAngles(angles);
  }
  const sunk = (touch ? 0 : .002) - hand.lowest(palm, angles);
  if (sunk > 0) play.pos.y += sunk;
  hand.place(palm.setPosition(play.pos));
}
