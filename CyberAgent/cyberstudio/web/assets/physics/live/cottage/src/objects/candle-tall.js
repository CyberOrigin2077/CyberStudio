// 高白烛台: turned and fluted wood under cream paint, one candle burning in its cup. +Z faces the viewer.
// Vertex colour of the stick: R = how deep in a flute, G = open to the sky, B = how sharp the edge is, A = how fluted it is
// at this height.
import { pinchAt, wrapAt } from '../grips.js';
import { Candles, solid } from '../kit/candle.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';

/** Satin paint brushed on while the stick turned: thick in the grooves, and gone here and there from the edges. */
export const paint = () => hook('candle-paint', s => {
  s.vertexShader = 'varying vec3 vWood;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvWood = position * 1000.;');
  s.fragmentShader = `varying vec3 vWood; uniform mat3 normalMatrix;${NOISE}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      float groove = vColor.r, sky = vColor.g, edge = vColor.b, px = length(fwidth(vWood)), near = 1. - smoothstep(.15, .7, px);
      float broad = cloud(vWood * .06) - .5, blot = cloud(vWood * .23 + 40.) - .5, fine = cloud(vWood * 1.1 + 11.) - .5;
      // The brush ran along the flutes, and round everything else.
      float fluted = smoothstep(.1, .4, vColor.a), out1 = length(vWood.xz);
      vec3 stroke = mix(vec3(out1, vWood.y, atan(vWood.z, vWood.x) * 2.2), vec3(vWood.x, vWood.y * .05, vWood.z), fluted);
      float brush = .62 * cloud(stroke * vec3(.75, .75, mix(1., .75, fluted)) + 3.) + .38 * mix(.5, cloud(stroke * vec3(2.6, 2.6, mix(1.6, 2.6, fluted)) + 70.), near) - .5;
      // Open pores of the wood show through as hairlines.
      float hair = smoothstep(.62, .84, cloud(vWood * vec3(3.9, .045, 3.9) + 20.)) * (1. - smoothstep(.08, .32, px));
      diffuseColor.rgb *= 1. + .08 * broad + .12 * brush - .09 * hair;
      // Dust and old varnish stay where no cloth gets.
      float dirt = clamp(smoothstep(.45, 1.1, groove + .5 * blot) * .5 + smoothstep(.72, .3, sky + .3 * blot), 0., 1.);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.44, .335, .21), .38 * dirt);
      // Edges are rubbed thin, to the yellowed undercoat and in a few places to the wood; so is the foot, where it gets knocked.
      float rub = 1.1 * edge + .5 * smoothstep(5.5, 1.5, vWood.y) + .75 * broad + .55 * blot + .34 * fine + .3 * (cloud(vWood * vec3(3.4, 1.2, 3.4) + 5.) - .5);
      float thinned = smoothstep(.24, .7, rub), bare = smoothstep(.71, .77, rub);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.62, .51, .365), .42 * thinned);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.35, .215, .11) * (.55 + .9 * cloud(vWood * vec3(2.8, .16, 2.8) + 9.)), .86 * bare);`)
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor += .1 * broad + .1 * blot + .2 * brush + .2 * dirt + .1 * thinned + .14 * bare;')
    .replace('#include <normal_fragment_maps>', `
      {
        // Its body is never quite even, and the bristles left their marks.
        vec3 lean = .012 * swell(vWood, .28) + .010 * swell(vWood + 9., .9) * (1. - smoothstep(.6, 2.4, px));
        lean += .24 * (brush + .3 * hair) * mix(vec3(vWood.x, out1, vWood.z), 1.4 * vec3(-vWood.z, 0., vWood.x), fluted) / max(1.4 * out1, 1.);
        lean = normalMatrix * lean;
        normal = normalize(normal - lean + normal * dot(lean, normal));
        // One steps down from the paint to the wood.
        vec3 a = dFdx(vWood), b = dFdy(vWood); float down = -.05 * (bare + .3 * thinned) * near;
        a = normalMatrix * a; b = normalMatrix * b;
        vec3 u = cross(b, normal), v = cross(normal, a); float det = dot(a, u);
        normal = normalize(abs(det) * normal - sign(det) * (dFdx(down) * u + dFdy(down) * v));
      }`);
});

/** What the painted sticks share: `finish` and, for a tray of this [radius, height] over its floor, `build`. */
export function painted(m) {
  if (m.name === 'Paint') m.roughness = .43;
  if (m.name === 'Steel' || m.name === 'Felt') m.vertexColors = false;         // data for the paint, not a colour
}
export const burning = tray => ({ root, studio }) => {
  const wax = new Candles([root.getObjectByName('Candle')], {
    studio, tray, glow: .5, peak: 2.1, cast: 2, tint: [1, 1.1, .7],
    top: [.55, .42, .17], foot: [.36, .125, .025], cold: [[.62, .49, .27], [.50, .25, .075]], spill: [.64, .44, .20],
  }), { hooks } = wax;
  root.getObjectByName('Holder').traverse(o => {
    if (!o.isMesh) return;
    o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };  // narrow flutes: shadows need the real mesh
    hooks.set(o, { Paint: [paint(), wax.light], Wax: wax.spilt }[o.material.name] ?? wax.light);
  });
  return { hooks, loose: wax.flames, update: (dt, play) => wax.update(dt, play) };
};

export default {
  key: 'candle-tall', name: '高白烛台', url: 'assets/objects/candle-tall.glb',
  tips: {
    hold: '整只手握住柱身提起来，火苗往后倒，光跟着走',
    pinch: '捏住蜡烛从烛台上拔下来，或者捏着托盘边把整件提起来',
    touch: '顺着棱槽一道道滑下来，指尖盖住烛芯火就灭，挪开又燃起来',
  },
  mass: .55, scale: .16, snap: .04,
  view: { yaw: .3, pitch: .3, dist: 1.12, target: [0, .15, 0] },
  lifted: { yaw: .3, pitch: .24, dist: 1.2, target: [0, .19, 0] },
  body: { com: [0, .1, 0], bounce: .08, steady: true },
  collide: solid,
  grips: [
    wrapAt({ at: [0, .122, 0], axis: [-.2, .98, 0], palm: [-.35, 0, .94], radius: .028, thumb: [-70, 0, -30, -8, 4], lift: .06, hz: 6 }),
    pinchAt({ at: [0, .262, 0], axis: [1, 0, 0], dir: [0, 0, 1], width: .044, tripod: true, part: 'Candle', mass: .09, lift: .06,
      lifted: { yaw: .3, pitch: .29, dist: 1.26, target: [0, .175, 0] },
      tip: '捏住蜡烛往上一拔，烛台留在原地，露出盘里的签子' }),
    // By the brim of the cup the weight hangs to one side, so it leans.
    pinchAt({
      at: [.0415, .226, -.0192], axis: [0, -1, 0], dir: [-.82, 0, .57], width: .014, tripod: true, lift: .06, hz: 2.2, damp: .35,
      pivot: [.0307, .228, -.0215], hinge: { axis: [.573576, 0, .819152], free: .7, drag: 1.6 },
      tip: '捏着托盘边把整件提起来，它会斜斜地挂在手指上',
    }),
  ],
  finish: painted,
  build: burning([.0393, .0095]),
};
