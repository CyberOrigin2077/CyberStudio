// 大卫像: a plaster cast of David on a two-step plinth, the face turned to the viewer's right.
// What is exported here is shared with the little angel (angel.js).
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, wrapAt } from '../grips.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';

// While things move the studio makes a shadow of twelve samples, and on white their grain shows. Plaster takes
// twice as many, which is more than the studio has points for, so these are worked out on the spot.
const SOFTER = T.ShaderChunk.shadowmap_pars_fragment.replaceAll('SPIRAL[ i ]', 'golden(i)')
  .replace('const vec2 SPIRAL', 'vec2 golden(int i) { float a = 2.39996323 * float(i); return vec2(cos(a), sin(a)); }\n  const vec2 SPIRAL');

/**
 * Cast plaster. The colour picture carries what the cast knows about itself (tools/export/bust.py):
 * R = how much of the sky a point sees past the object, G = relief (.5 flat, less in a groove,
 * more on a ridge), B = never finished: the underside and fresh chips.
 *   tone, hollow, fresh   colour of the skin, of what has settled in the grooves, of a chip
 *   rough, burnish        roughness, and how much smoother the ridges are worn
 *   pores                 share of the 2.6 mm cells that hold an air bubble
 *   grit, sanding, sway   slope of the grain, of the scratches left by sandpaper, of the hand-made unevenness
 */
function plaster({ tone, hollow, fresh, rough, burnish, pores, grit, sanding, sway }) {
  const own = {
    tone: { value: new T.Color(...tone) }, hollow: { value: new T.Color(...hollow) }, fresh: { value: new T.Color(...fresh) },
    skin: { value: new T.Vector3(rough, burnish, pores) }, touch: { value: new T.Vector3(grit, sanding, sway) },
  };
  return hook('plaster', s => {
    Object.assign(s.uniforms, own);
    // The slow waves are worked out per vertex: they are a millimetre or two apart.
    s.vertexShader = `varying vec3 vCast, vSway; varying float vUp;${NOISE}\n` + s.vertexShader.replace('#include <begin_vertex>', `#include <begin_vertex>
      vCast = position * 1000.; vUp = normal.y; vSway = swell(vCast, .19) + .55 * swell(vCast + 40., .47);`);
    s.fragmentShader = `#define SHADOW_TAPS 24
      varying vec3 vCast, vSway; varying float vUp;
      uniform vec3 tone, hollow, fresh, skin, touch; uniform mat3 normalMatrix;
      ${NOISE}\n` + s.fragmentShader
      .replace('#include <shadowmap_pars_fragment>', SOFTER)
      .replace('#include <map_fragment>', `
        vec3 told = texture2D(map, vMapUv).rgb, q = vCast, foot = fwidth(vCast);
        float sky = told.r, relief = told.g * 2. - 1., raw = told.b, px = max(foot.x, max(foot.y, foot.z));   // px: millimetres a pixel covers
        float groove = smoothstep(.04, .8, -relief), crest = smoothstep(.05, .8, relief);
        float broad = cloud(q * .032 + 5.), mid = cloud(q * .13 + 1.), pit = 0.;
        diffuseColor.rgb = tone * (1. + .05 * (broad - .5) + .045 * (mid - .5) + .035 * crest);
        diffuseColor.rgb = mix(diffuseColor.rgb, hollow, clamp(.4 * groove + .75 * (1. - sky) * (.8 + .4 * mid), 0., .85));
        diffuseColor.rgb *= 1. - .07 * smoothstep(.55, 1., vUp) * sky * broad;           // a little dust on what faces up
        diffuseColor.rgb = mix(diffuseColor.rgb, fresh * (.9 + .16 * mid + .08 * cloud(q * 1.7)), raw);
        if (px < .9) {              // pinholes where air stayed in the mould
          vec3 cell = floor(q / 2.6), at = vec3(grain(cell + 3.), grain(cell + 11.), grain(cell + 23.));
          float size = .07 + .26 * pow(grain(cell + 31.), 3.);
          pit = step(1. - skin.z * (1. + raw), grain(cell + 41.)) * (1. - smoothstep(size - .5 * px, size + .6 * px, length(q - (cell + .2 + .6 * at) * 2.6))) * min(1., 1.6 * size / px);
          diffuseColor.rgb *= 1. - .5 * pit;
        }`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
        roughnessFactor = clamp(skin.x + .10 * (mid - .5) - skin.y * crest * (1. - raw) + .12 * raw + .1 * groove, .3, 1.);`)
      .replace('#include <clearcoat_normal_fragment_begin>', `#include <clearcoat_normal_fragment_begin>
        {
          vec3 lean = touch.z * vSway;
          float flat_ = (1. - groove) * (1. - crest) * (1. - raw);
          if (px < 1.) {             // sandpaper: short parallel scratches, their direction changing from patch to patch
            float turn = smoothstep(.42, .58, cloud(q * .06 + 11.));
            vec3 a = mix(vec3(.55, .83, .1), vec3(-.3, .75, .59), turn), b = mix(vec3(-.8, .55, .24), vec3(.88, .02, .47), turn);
            float mark = cloud(vec3(dot(q, a) * 2.6, dot(q, b) * .16, dot(q, cross(a, b)) * .5)) + .6 * cloud(vec3(dot(q, a) * 6.1, dot(q, b) * .3, 7.));
            lean += a * touch.y * (mark - .8) * flat_ * (1. - smoothstep(.25, 1., px));
          }
          if (px < .6) lean += touch.x * (1. + 2.5 * raw) * (vec3(cloud(q * 2.9), cloud(q * 2.9 + 9.), cloud(q * 2.9 + 17.)) + .5 * vec3(cloud(q * 7.), cloud(q * 7. + 9.), cloud(q * 7. + 17.)) - .75) * (1. - smoothstep(.12, .6, px));
          lean = normalMatrix * lean;
          normal = normalize(normal - lean + normal * dot(lean, normal));
        }`)
      // The still picture has no light at all deep in a hole. In plaster the walls pass a little of it on.
      .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
        iblIrradiance = iblIrradiance * mix(.25, 1., sky) + still * .05 * (1. - sky) * (1. - sky) * getIBLIrradiance(geometryNormal);
        radiance *= mix(.2, 1., smoothstep(.1, .85, sky)) * (1. - .8 * pit);`)
      // Light that enters a hollow in something white bounces about in there; a little warmer each time.
      .replace('#include <lights_fragment_end>', `#include <lights_fragment_end>
        { vec3 again = 1. / (1. - .82 * diffuseColor.rgb * (1. - sky)); reflectedLight.directDiffuse *= again; reflectedLight.indirectDiffuse *= again; }`);
  });
}

/** Raw numbers in the colour picture, and shadows from the real mesh: a simplified one pokes out of the grooves. */
export function cast(root, options) {
  const hooks = new Map();
  root.traverse(o => {
    if (!o.isMesh) return;
    hooks.set(o, plaster(options));
    o.material.map.colorSpace = T.NoColorSpace;
    o.material.map.anisotropy = o.material.normalMap.anisotropy = 8;
    o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };
  });
  return hooks;
}

const middle = new T.Vector3();
/** The stroking hand comes from the side of the picture it is on, so that the arm does not lie across the face. */
export function fromItsSide({ lean }, play) {
  const { camera } = play.studio, off = (play.pointer.x - middle.setFromMatrixPosition(play.world).project(camera).x) * camera.aspect;
  if (Math.abs(off) > .03) lean[0] = -Math.sign(off) * Math.abs(lean[0]);
}

/** A finger folded away, 0 straight to 1 closed. */
export const curl = k => [-80 * k, 0, 100 * k, -60 * k];

export default {
  key: 'bust', name: '大卫像', url: 'assets/objects/bust.glb',
  tips: {
    hold: '整只手握住脖子，把大卫提起来',
    pinch: '捏住大卫的鼻子，他也只好跟着起来',
    touch: '顺着额头、脸颊和卷发慢慢摸过去',
  },
  mass: 1.1, scale: .15, snap: .035,
  view: { yaw: .06, pitch: .12, dist: .9, target: [0, .113, 0] },
  lifted: { yaw: .08, pitch: .08, dist: .98, target: [0, .15, 0] },
  thumb: { yaw: .1, pitch: .12, room: 1.04 },
  body: { com: [-.0108, .1317, -.0033], bounce: .06, upright: 7 },
  grips: [
    // Round the neck from behind his right shoulder: four fingers across the throat, the thumb on the nape.
    wrapAt({ at: [-.0197, .1325, .0345], axis: [.592, -.4724, -.6337], palm: [.9975, -.0642, -.029], radius: .0371, wrist: [-21.8, -8.4], thumb: [-72.6, 5.6, -30, -8, 4], pivot: [-.008, .1, -.004], hz: 5, lift: .06, present: [0, 0, 0] }),
    // By the nose. The rest of him is far behind it, so he leans back and nods on a soft spring. The other fingers are
    // folded away from his mouth and chest, and the camera goes round to where his whole face shows beside the hand.
    // Swinging and righting himself turns him by 7 degrees every time: held that much the other way, he keeps facing us.
    pinchAt({
      at: [.0152, .1392, .0557], axis: [-.9814, -.3028, -.1485], dir: [.3885, .2858, -.4254], width: .0286, wrist: [-7.2, 1.5],
      others: { middle: curl(.98), ring: curl(1.04), little: curl(1.06) }, hz: 1.7, damp: .35, lift: .085, present: [0, -7, 0],
      approach: [-.15, .5, -.85], hover: .07,                            // off the nose downwards, and well clear of him while he still rocks
      lifted: { yaw: -.38, pitch: .08, dist: .88, target: [-.004, .152, 0] },
    }),
  ],
  // The palm follows the head as a whole: turning with every curl it dipped the fingers in. More from the side than from above, to keep the face in sight.
  stroke: { smooth: .045, tilt: 22, lean: [.8, -.5, .2] },
  build({ root }) {
    return {
      hooks: cast(root, { tone: [.67, .638, .585], hollow: [.55, .51, .445], fresh: [.77, .75, .715], rough: .84, burnish: .16, pores: .42, grit: .055, sanding: .05, sway: .013 }),
      update: (dt, play) => fromItsSide(this.stroke, play),
    };
  },
};
