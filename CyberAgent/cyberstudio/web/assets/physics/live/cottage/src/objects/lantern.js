// 小提灯: a little white lantern. A porcelain shade pierced with snowflakes stands on a dish of its own, with a candle
// burning inside and a brass handle that lies folded on the crown until two fingers come for it.
//
// The studio's practical lamp has no shadow, so the light of the flame is worked out in four pieces:
//   inside the shade   what comes straight from flame and wax (kit/candle.js), and what the white walls pass on to each other
//   through the wall   a little of both comes out on the other side: the shade glows round the flame
//   on the paper       a plane of light; from every point the way to the flame is followed to the hole it leads through
//   on the hand        the practical lamp, turned up because fingers are near; the paper gets no light from it
import * as T from '../../vendor/three/three.module.js';
import { clawAt, pinchAt, wrapAt } from '../grips.js';
import { Candles } from '../kit/candle.js';
import { WHITE, glazed, keepUp, porcelain } from '../kit/porcelain.js';
import { LINKS, mirror } from '../mirror.js';
import { KEY, hook } from '../studio.js';

const { degToRad, smoothstep } = T.MathUtils;
const v3 = (...a) => new T.Vector3(...a);

// The handle, as tools/export/lantern.py makes it: height of its hinge, half its width, how far from the hinge it is that
// wide, and where it ends. ALONG runs through both ends.
const PIN = .1468, WIDE = .024, RISE = .0141, TIP = .0318, WIRE = .00105, ALONG = [Math.cos(Math.PI / 6), 0, -.5];
const UP = 90, FOLDED = 191;                     // degrees it is turned about them, upright and lying on the crown
const arch = a => [ALONG[0] * WIDE * Math.cos(a), PIN + RISE + (TIP - RISE) * Math.sin(a), ALONG[2] * WIDE * Math.cos(a)];
const ARCH = [55, 72, 90, 108].map(a => [arch(degToRad(a)), arch(degToRad(a + 17)), WIRE]);

// The camera's place, and the one that leaves room for a hand above the handle.
const NEAR = { yaw: -.17, pitch: .25, dist: .56, target: [0, .073, 0] }, ROOM = { yaw: -.17, pitch: .22, dist: .76, target: [0, .1, 0] };

// The kit's cooler white, a little darker: with the light of the candle on top of the studio's it would burn out. And little
// comes through from outside, or patches of sun from the holes behind would show in front.
const GLAZE = { ...WHITE, pooled: [.40, .415, .375], worn: [.58, .55, .49], clay: [.45, .42, .36], shine: [.2, 1.5] };
// A breath of soot where the warm air leaves.
const SOOT = { glsl: `
  cover = .3 * smoothstep(151., 156., q.y + 3. * (cloud(q * .22 + 50.) - .5));
  ink = vec3(.30, .22, .13);` };

/** The light inside, and the share of it (`seep`) that comes out through the wall. uv.x of the porcelain: 0 outside, 1 inside, in between on the walls of the holes. */
const candlelit = (light, seep, pierced) => hook('lantern-light', s => {
  Object.assign(s.uniforms, light, { seep: { value: seep } });
  s.fragmentShader = (pierced ? '#define PIERCED\n' : '') + 'uniform mat4 toShade; uniform vec3 pent, flameAt; uniform float beat, seep;\n' + s.fragmentShader
    .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
      {
        // Half of what a hole's wall sees is the room, half the inside of the lantern.
        float within = vGlazeUv.x, lit1 = max(within, .42 * smoothstep(.0, .2, within));
        vec3 facing = inverseTransformDirection(geometryNormal, viewMatrix);
        // From wall to wall the light gets weaker and redder: yellow round the flame, amber in the crown.
        vec3 passed = pent * mix(beat, 1., still) * exp(-distance(vPlace, flameAt) * vec3(4., 8.5, 20.));
        irradiance += passed * lit1;
        #ifdef PIERCED   // a live frame lets too much of the room into a hole, and darkens the light of the candle in there along with it
          irradiance += (1. - still) * .45 * passed * lit1;
          iblIrradiance -= (1. - still) * min(within * 10., 1.) * .5 * mix(1., sky, .5) * getIBLIrradiance(geometryNormal);
        #endif
        // The glaze mirrors the lit wall across, and does so wherever the reflection leads inwards: a rim seen edge on shows what is behind it.
        if (within > .01) {
          vec3 away = inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix);
          float inwards = smoothstep(.0, .25, -dot(normalize((toShade * vec4(vPlace, 1.)).xz), (toShade * vec4(away, 0.)).xz));
          clearcoatRadiance = mix(clearcoatRadiance, passed * .2 + candleIn(vPlace, away, .16), max(lit1, inwards));
        }
        if (within < .99) {                                      // squeezed: right behind the wall the flame would burn a hole in it
          vec3 behind = candleLight(vPlace - facing * .003, -facing) + .3 * passed;
          reflectedLight.directDiffuse += behind * behind.r / (behind.r + 5.) * (1. - within) * (1. - bare) * seep * exp(-wall / 2.6) * RECIPROCAL_PI;
        }
      }`);
});

/** The wick is charred, but this close to its own flame not black. */
const singed = hook('lantern-wick', s => { s.fragmentShader = s.fragmentShader.replace('#include <emissivemap_fragment>', '$&\ntotalEmissiveRadiance += waxBurn * vec3(.15, .062, .016);'); });

/** The candle kit takes a tray for round and would leave the corners of this one dark. Inside it no brim is in the way. */
const cornered = hook('lantern-corners', s => { s.fragmentShader = s.fragmentShader.replaceAll('candleTray.x', '(vGlazeUv.x > .5 ? 9. : candleTray.x)'); });

/**
 * About single pixels, so it comes last.
 *   Fcc       Where a surface turns fast three.js makes its glaze rough. That takes the reflection away, but went on hiding
 *             what is under the glaze: a dark line round every hole. Now the glaze hides as much as it reflects.
 *   PIERCED   The few looks of a live frame into the shadow map miss how deep the wall of a hole lies, so there are some more close by.
 *   calm      White glaze shows the grain of a soft shadow as a weave. So in a live frame every look into the shadow map also
 *             looks the opposite way, and the four pixels that are shaded together share what they find.
 */
const pixels = hook('lantern-pixels', s => {
  s.fragmentShader = s.fragmentShader
    .replace(/#include <(shadowmap_pars_fragment|lights_fragment_begin)>/g, (_, chunk) => T.ShaderChunk[chunk])
    .replace('F_Schlick( material.clearcoatF0, material.clearcoatF90, dotNVcc )', 'EnvironmentBRDF( geometryClearcoatNormal, geometryViewDir, material.clearcoatF0, material.clearcoatF90, material.clearcoatRoughness )')
    .replace(/step\((p\.z - max.+? \* slope), shadowDepth\(shadowMap, p\.xy \+ o\)\)/, '.5 * ($& + step($1, shadowDepth(shadowMap, p.xy - o)))')
    .replace('void main() {', `float calm(float v) {
        vec2 k = still > .5 ? vec2(0.) : .5 - step(1., mod(gl_FragCoord.xy, 2.));
        v += k.x * dFdx(v);
        return v + k.y * dFdy(v);
      }
      void main() {`)
    .replace('directLight.color *= lit[ i ];', `
      #ifdef PIERCED
        if (still < .5 && vGlazeUv.x > .01 && vGlazeUv.x < .99) lit[ i ] = min(lit[ i ], clearTo(directionalShadowMap[ i ], 1. / directionalLightShadow.shadowMapSize.x, directionalLightShadow.shadowBias, vDirectionalShadowCoord[ i ]));
      #endif
      lit[ i ] = calm(lit[ i ]);
      $&`);
});

/**
 * The light on the paper: what falls through the holes, and what the bare flame throws over the brim of the dish. `holes` shows
 * one unrolled face of the shade, sharp to blurred in r, g and b. The practical lamp is there for the hand; on the paper it
 * would shine as if nothing were in its way, so it is taken off again.
 */
function scatter(light, { paper, practical }, holes) {
  const astray = { value: v3() };
  const m = new T.Mesh(new T.PlaneGeometry(1.4, 1.4).rotateX(-Math.PI / 2), new T.ShaderMaterial({
    uniforms: { ...light, holes: { value: holes }, astray, tone: paper.tone, centre: paper.centre, spread: paper.spread, handA: mirror.handA, handB: mirror.handB },
    transparent: true, depthWrite: false, blending: T.AdditiveBlending, toneMapped: false, polygonOffset: true, polygonOffsetFactor: -.1, polygonOffsetUnits: -4,
    vertexShader: `uniform vec3 flameAt; varying vec3 vAt;
      void main() { vAt = vec3(flameAt.x, 0., flameAt.z) + position; gl_Position = projectionMatrix * viewMatrix * vec4(vAt, 1.); }`,
    fragmentShader: `varying vec3 vAt;
      uniform mat4 toShade; uniform sampler2D holes; uniform mat4 toDish; uniform vec3 flameAt, spill, bare, astray, tone, centre; uniform float spread, beat, on;
      uniform vec4 handA[ ${LINKS} ]; uniform vec3 handB[ ${LINKS} ];
      // How much of the flame shows past the fingers.
      float past(vec3 o, vec3 d, float far) {
        float free = 1.;
        for (int i = 0; i < ${LINKS}; i++) {
          vec3 a = handA[ i ].xyz - o, b = handB[ i ] - handA[ i ].xyz;
          float db = dot(d, b), da = dot(d, a), u = clamp((da * db - dot(a, b)) / max(dot(b, b) - db * db, 1e-9), 0., 1.), t = clamp(da + u * db, 0., far), w = .0005 + .009 * t / far;
          free = min(free, smoothstep(handA[ i ].w - w, handA[ i ].w + w, length(d * t - a - b * u)));
        }
        return free;
      }
      void main() {
        // In the frame of the shade, in mm, the ray leaves through the first of six leaning walls.
        vec3 f = (toShade * vec4(flameAt, 1.)).xyz * 1000., d = (toShade * vec4(vAt, 1.)).xyz * 1000. - f, p;
        float t = 1e6; vec2 n;
        for (int i = 0; i < 6; i++) {
          float a = 1.0471976 * float(i) + .5235988; vec2 m = vec2(cos(a), sin(a));
          float out1 = dot(m, d.xz) - .078 * d.y, u = (41. + .078 * (f.y - 18.9) - dot(m, f.xz)) / out1;
          if (out1 > 0. && u < t) { t = u; n = m; }
        }
        p = f + d * t;
        vec2 at = vec2(dot(p.xz, vec2(-n.y, n.x)) / 64. + .5, 1. - (p.y - 18.9) * 1.003 / 144.);
        // The flame is no point: further off its picture of the holes is softer.
        vec3 seen = texture2D(holes, at).rgb;
        float far = length(d) * .001, soft = smoothstep(.10, .34, far), through = mix(mix(seen.r, seen.g, smoothstep(0., .5, soft)), seen.b, smoothstep(.3, 1., soft));
        through *= smoothstep(20., 40., p.y);                   // low down, dish and candle hide most of the flame
        // Six straight sides, 36.7 mm from the middle and 22.4 mm high, hide the flame from the paper close by.
        vec2 q = (toDish * vec4(vAt, 1.)).xz * 1000.;
        float side = max(abs(q.y), max(abs(dot(q, vec2(.8660254, .5))), abs(dot(q, vec2(.8660254, -.5))))), over = mix(1. - smoothstep(36., 68., 22.4 / max(1. - 36.7 / side, .01)), 1., on);
        vec3 to = normalize(flameAt - vAt);
        float fall = length((vAt - centre) * vec3(1., .8, 1.)) / spread, pool = exp(-fall * fall * .5), off = far * far;
        vec3 light = beat * past(vAt, to, far) * pool * (spill * through * pow(to.y / off, .45) + bare * over * to.y / (off + .003)) - astray * to.y / max(off, .01) * mix(.05, 1., pool);
        gl_FragColor = vec4(light * tone * smoothstep(.7, .5, length(vAt.xz - flameAt.xz)), 1.);
      }`,
  }));
  m.frustumCulled = false;
  m.renderOrder = 10;
  m.onBeforeRender = () => astray.value.setFromColor(practical.color).multiplyScalar(practical.intensity / Math.PI);   // as bright as it is in this very picture
  return m;
}

/**
 * Letting go. A lantern in full swing flies on, and the hand goes along until its fingers are open. The shade flies home by itself,
 * but its place may be on the other side of the fingers: it waits while they open and draw back along the arm.
 */
function letGo(dt, { state, t, from, palm, part, rising, item }) {
  if (state !== 'open') return;
  if (!part) { from.pos.addScaledVector(v3(item.body.v.x, 0, item.body.v.z), dt * (1 - smoothstep(t, 0, .2))); return; }
  rising.t = Math.min(rising.t, t - .3);
  from.pos.addScaledVector(v3().setFromMatrixColumn(palm, 0), -.14 * (smoothstep(t + dt, .1, .36) - smoothstep(t, .1, .36)));
}

const spec = {
  key: 'lantern', name: '小提灯', url: 'assets/objects/lantern.glb',
  tips: {
    hold: '五指罩住圆顶，整盏灯提起来，烛光从雪花孔里漏到手上',
    pinch: '细铜环会自己立起来，两指一捏，整盏灯吊在指尖上晃',
    touch: '指腹滑过一颗颗镂孔，暖光从孔里落到指尖',
  },
  mass: .42, scale: .088, snap: .035,
  rest: { euler: [0, -20, 0] },                  // so that a softbox shows in the shoulder of the nearest wall
  view: { ...NEAR },
  lifted: { yaw: -.17, pitch: .2, dist: .7, target: [0, .13, 0] }, liftTime: .7,
  body: { com: [0, .05, 0], bounce: .08 },
  collide: m => m.name !== 'Shade' && !['Wax', 'Pool', 'Wick'].includes(m.material.name),
  grips: [
    clawAt({ at: [0, .1, 0], palm: [-.423, -1, -.154], fingers: [.94, 0, .342], radius: .05, lift: .05 }),
    // The fingers close on the wire a little askew, so that both of them can be seen.
    pinchAt({
      at: [0, PIN + TIP, 0], axis: [.966, 0, .259], dir: [.104, -.917, -.386], width: 2 * WIRE, bars: ARCH, lift: .04, hz: 2, damp: .3,
      hinge: { axis: [.5, 0, Math.cos(Math.PI / 6)], free: 1, drag: 1.5 }, lifted: { yaw: -.17, pitch: .18, dist: .88, target: [0, .15, 0] },
    }),
    wrapAt({
      at: [0, .068, 0], axis: [0, 1, 0], palm: [-.707, 0, .707], radius: .046, thumb: [-35, -15, -30, -4, 4], part: 'Shade', mass: .2, lift: .08,
      tip: '只把灯罩拿起来，蜡烛还在碟子里烧着，放开又罩回去', lifted: { yaw: -.17, pitch: .24, dist: .74, target: [0, .103, 0] },
    }),
  ],
  stroke: { smooth: .008, tilt: 18 },
  finish(m) {
    if (m.name === 'Porcelain') glazed(m);
    else if (m.name === 'Holes') m.visible = false;                              // the hull is only there to be touched
    else if (m.name === 'Brass') m.userData.mirror = true;
  },
  build({ root, studio }) {
    const shade = root.getObjectByName('Shade'), dish = root.getObjectByName('Dish'), handle = root.getObjectByName('Handle'), hull = root.getObjectByName('Hull');
    const wax = new Candles([root.getObjectByName('Candle')], { studio, power: .013, flame: { height: .028, width: .012 }, tray: [.0355, .0174] });
    const light = { pent: { value: v3() }, spill: { value: v3() }, bare: { value: v3() }, on: { value: 1 }, flameAt: { value: v3() }, toShade: { value: new T.Matrix4() }, toDish: { value: new T.Matrix4() }, beat: wax.flick };
    for (const o of [shade, dish, handle]) o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };   // the holes let the softboxes in
    const hooks = new Map([
      [shade, [candlelit(light, .18, true), porcelain({ ...GLAZE, paint: SOOT }), wax.light, pixels]],
      [dish, [candlelit(light, .4), porcelain(GLAZE), wax.light, cornered, pixels]],
      [handle, pixels],
      ...[...wax.hooks].map(([o, h]) => [o, o.material.name === 'Wick' ? [singed, h, pixels] : [h, pixels]]),
    ]);
    const holes = hull.material.map;
    holes.generateMipmaps = false; holes.minFilter = T.LinearFilter;               // where two walls meet, the lookup jumps
    let angle = FOLDED, speed = 0;
    const turn = () => handle.rotation.set(degToRad(angle), Math.PI / 6, 0, 'YXZ');
    turn();
    /** The handle comes up to meet the fingers and drops back when they are gone. True while it moves. */
    const swing = (dt, up) => {
      if (angle === (up ? UP : FOLDED) && !speed) return false;
      if (up) {
        speed += (256 * (UP - angle) - 32 * speed) * dt;
        angle += speed * dt;
        if (Math.abs(angle - UP) < .05 && Math.abs(speed) < 1) { angle = UP; speed = 0; }
      } else {
        speed += (400 + 3600 * Math.sin(degToRad(angle - UP))) * dt;
        angle += speed * dt;
        if (angle >= FOLDED) { angle = FOLDED; speed = speed > 60 ? -.28 * speed : 0; }
      }
      turn();
      return true;
    };
    return {
      hooks, loose: [scatter(light, studio, holes), ...wax.flames],
      update(dt, play) {
        Object.assign(spec.view, play.mode === 'pinch' ? ROOM : NEAR);
        keepUp(play);
        letGo(dt, play);
        // The light has to see the forearm to its end, or the shadow of it would end in a straight line.
        studio.reach = Math.max(studio.reach, .38, v3(-.2, 0, 0).applyMatrix4(play.palm).sub(studio.focus).cross(KEY.dir).length() + .08);
        const burning = wax.update(dt, play), moving = swing(dt, play.mode === 'pinch' && (play.state !== 'free' || !!play.near));
        const { practical } = studio, on = 1 - (play.part ? smoothstep(play.raised(), .002, .03) : 0), lit = wax.burn.value;
        const flame = light.flameAt.value.copy(practical.position), at = flame.clone().applyMatrix4(light.toShade.value.copy(play.worldOf(shade)).invert()), drop = Math.max(0, .019 - at.y);
        // Held above the candle, the shade still catches what comes in from below.
        const caught = .7 * (1 - drop / Math.hypot(drop, .04)) * (1 - smoothstep(Math.hypot(at.x, at.z), .03, .09));
        light.pent.value.set(7, 5.2, 2.8).multiplyScalar(lit * (on + (1 - on) * caught));
        light.spill.value.set(1, .62, .27).multiplyScalar(1.5 * lit * on);
        light.bare.value.set(1, .6, .25).multiplyScalar((.022 - .018 * on) * lit);       // with the shade on, only its glow
        light.on.value = on;
        light.toDish.value.copy(play.worldOf(dish)).invert();
        practical.userData.steady *= 14 - 9.5 * on; practical.intensity *= 14 - 9.5 * on;    // fingers this near are lit strongly
        return moving || burning;
      },
    };
  },
};

export default spec;
