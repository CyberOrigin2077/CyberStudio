// 矮木烛台: turned oak with reeds, oiled and waxed, and a candle that has burnt out. +Z faces the viewer.
// Vertex colour of the stick: R = how deep between two reeds, G = open to the sky, B = how sharp the edge is, A = how reeded
// it is at this height.
import { pinchAt, wrapAt } from '../grips.js';
import { Candles, solid } from '../kit/candle.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';

/**
 * Oak as a solid, turned with the grain upright: long fibres and open pores down the sides, year rings and dots
 * wherever the surface faces up or down. The heart of the tree lies outside the stick, at `heart` (mm).
 */
export const oak = heart => {
  const own = { heart: { value: heart } };
  return hook('candle-oak', s => {
    Object.assign(s.uniforms, own);
    s.vertexShader = 'varying vec3 vWood, vGrain;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvWood = position * 1000.; vGrain = normal;');
    s.fragmentShader = `varying vec3 vWood, vGrain; uniform mat3 normalMatrix; uniform vec2 heart;${NOISE}
      // Pores: tubes along the grain, cut lengthwise into dark dashes and across into dots. x = pore, yz = lean of its walls.
      vec3 pores(vec3 p, float size, float many) {
        vec2 g = p.xz / size, i = floor(g), f = g - i - .5;
        float along = p.y / 9. + 7. * grain(vec3(i, 3.)), piece = floor(along);
        vec3 id = vec3(i, piece + 50.);
        vec2 at = f - .5 * vec2(grain(id + 11.) - .5, grain(id + 23.) - .5);
        float d = length(at), wide = .3 * smoothstep(0., .12, along - piece) * smoothstep(1., .88, along - piece);
        float hit = step(1. - many, grain(id)) * smoothstep(wide, wide * .45, d);
        return vec3(hit, at / max(d, .01) * hit);
      }
      ` + s.fragmentShader
      .replace('#include <color_fragment>', `
        float groove = vColor.r, sky = vColor.g, edge = vColor.b, px = length(fwidth(vWood)), ends = smoothstep(.45, .95, abs(normalize(vGrain).y));
        float broad = cloud(vWood * .05) - .5, blot = cloud(vWood * .21 + 40.) - .5;
        vec3 q = vWood; q.xz += 2.4 * vec2(cloud(vWood * vec3(.03, .012, .03) + 5.), cloud(vWood * vec3(.03, .012, .03) + 77.));
        float rho = length(q.xz - heart) + 1.1 * cloud(vWood * vec3(.06, .02, .06) + 21.) + .5 * cloud(vWood * vec3(.27, .04, .27) + 33.), year = rho / 3.1 + 2.2 * cloud(vec3(rho * .13, 0., 9.)), ring = year - floor(year);
        // Spring wood is coarse and dark, summer wood dense and pale; the year ends abruptly.
        float spring = (1. - smoothstep(.12, .62, ring) * (1. - smoothstep(.94, 1., ring))) * (.45 + .8 * grain(vec3(floor(year), 1., 5.)));
        float fine = 1. - smoothstep(.12, .55, px);
        float fibre = cloud(q * vec3(3.1, .13, 3.1)) - .5, streak = cloud(q * vec3(.75, .022, .75) + 60.) - .5;
        vec3 hole = fine > 0. ? pores(q, .46, .72 * spring + .05) * fine : vec3(0.);
        float pore = mix(.2 * spring, hole.x, fine);
        // Rays run out from the heart: glossy flecks where the cut follows them, thin lines across the ends. On a slope one fades
        // into the other; a single pattern whose scale slid with the slope would bend round into loops.
        float turn = atan(q.z - heart.y, q.x - heart.x) * 52., ray = 0.;
        if (ends < 1.) ray += (1. - ends) * smoothstep(.72, .86, cloud(vec3(turn * .8, q.y * .085, rho * .16) + 31.));
        if (ends > 0.) ray += ends * smoothstep(.72, .86, cloud(vec3(turn * 2.6, q.y * .085, rho * .04) + 31.));
        ray *= 1. - smoothstep(.3, 1.2, px);
        vec3 tone = mix(vec3(.325, .143, .054), vec3(.185, .071, .025), spring * .66);
        tone *= 1. + .5 * fibre * mix(1., .6, ends) + .42 * streak + .3 * broad;
        tone = mix(tone, vec3(.43, .23, .105), mix(.32, .14, ends) * ray);
        // The old finish has gone from most of the ridges and hangs on in streaks.
        tone *= mix(1., mix(.56, .84, ends), smoothstep(.5, .74, cloud(q * vec3(.17, .024, .17) + 88.) + .3 * streak + .2 * fibre));
        tone *= mix(1., .70, ends);                                      // end grain drinks more stain
        tone = mix(tone, vec3(.045, .017, .007), .8 * pore);
        // Stain and old wax gather between the reeds; hands have polished the ridges.
        float dark = clamp(smoothstep(.12, .95, groove + .22 * blot) + .75 * smoothstep(.8, .25, sky + .2 * blot), 0., 1.);
        tone = mix(tone, tone * vec3(.21, .17, .15) + vec3(.004, .0018, .001), .88 * dark);
        float worn = smoothstep(.02, .6, edge + .45 * blot + .3 * fibre) * (1. - dark);
        tone = mix(tone, tone * 1.28 + vec3(.05, .032, .017), .6 * worn);
        diffuseColor.rgb = tone;`)
      .replace('#include <roughnessmap_fragment>', `
        float roughnessFactor = roughness + .22 * pore + .12 * dark - .1 * worn - .1 * ray * (1. - ends) + .16 * fibre;`)
      .replace('#include <normal_fragment_maps>', `
        {
          vec3 lean = .014 * swell(vWood, .25) + .05 * vec3(fibre, 0., streak) * (1. - smoothstep(.3, 1.4, px));
          lean += .55 * vec3(-hole.y, 0., -hole.z);
          lean.y += .045 * sin(vWood.y * 5.2 + 2. * blot) * ends * fine;           // the chisel's track
          lean = normalMatrix * lean;
          normal = normalize(normal - lean + normal * dot(lean, normal));
        }`)
      .replace('#include <clearcoat_normal_fragment_begin>', `
        #ifdef USE_CLEARCOAT
          vec3 clearcoatNormal = normalize(mix(nonPerturbedNormal, normal, .55));       // the wax fills the pores half up
        #endif`)
      .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
        #ifdef USE_CLEARCOAT
          material.clearcoat *= mix(1., .25, dark) * (1. - .7 * pore);
          material.clearcoatRoughness = clamp(material.clearcoatRoughness + .14 * blot + .1 * broad - .08 * worn, .05, 1.);
        #endif`);
  });
};

/** What the oak sticks share. */
export function oiled(m) {
  if (m.name === 'Oak') { m.clearcoat = .5; m.clearcoatRoughness = .3; m.roughness = .56; }
  if (m.name === 'Steel' || m.name === 'Felt') m.vertexColors = false;         // data for the wood, not a colour
}
export const burnt = heart => ({ root }) => {
  const wax = new Candles([root.getObjectByName('Candle')], { lit: false, bed: [.13, .05, .019] }), { hooks } = wax;
  root.getObjectByName('Holder').traverse(o => {
    if (!o.isMesh) return;
    o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };  // deep grooves: shadows need the real mesh
    if (o.material.name === 'Oak') hooks.set(o, oak(heart));
    if (o.material.name === 'Wax') hooks.set(o, wax.spilt);
  });
  return { hooks };
};

export default {
  key: 'oak-candle-1', name: '矮木烛台', url: 'assets/objects/oak-candle-1.glb',
  tips: {
    hold: '握住托盘下面的细颈，整件提起来，掌根贴着鼓肚',
    pinch: '捏住半截蜡烛从签子上拔下来，或者捏着托盘边整件拎起来',
    touch: '指腹顺着棱槽滑，手指会陷进两道棱中间',
  },
  mass: .42, scale: .12, snap: .04,
  view: { yaw: -.36, pitch: .34, dist: .72, target: [0, .088, 0] },
  lifted: { yaw: -.36, pitch: .26, dist: .94, target: [0, .138, 0] },
  body: { com: [0, .08, 0], bounce: .1, steady: true },
  collide: solid,
  grips: [
    wrapAt({ at: [0, .082, 0], axis: [-.2, .98, 0], palm: [-.35, 0, .94], radius: .022, thumb: [-70, -40, -20, -8, 4], lift: .06, hz: 6.5 }),
    pinchAt({ at: [0, .172, 0], axis: [1, 0, .3], dir: [-.3, -.6, 1], width: .048, tripod: true, part: 'Candle', mass: .08, lift: .055,
      lifted: { yaw: -.36, pitch: .32, dist: .86, target: [0, .11, 0] },
      tip: '捏住蜡烛往上一拔，烛台留在原地，露出盘里的签子' }),
    pinchAt({
      at: [.0485, .151, .008], axis: [0, -1, 0], dir: [-1, 0, 0], width: .009, tripod: true, lift: .068, hz: 2.4, damp: .35,
      pivot: [.048, .15, 0], hinge: { axis: [0, 0, 1], free: .7, drag: 1.6 },
      tip: '捏着托盘边把整件提起来，它会斜斜地挂在手指上',
    }),
  ],
  finish: oiled,
  build: burnt([-71, 52]),
};
