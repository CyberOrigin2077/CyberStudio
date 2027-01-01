// Surfaces of a rigid paper box with a lift-off lid, for gift-box.js: red suede paper, the white lining and a printed gauze ribbon.
// Lengths in the shaders are millimetres in the frame of the closed box. The green of the vertex colour says how much of the sky
// a place sees past the walls of its own part, see tools/export/gift-box.py.
import * as T from '../../vendor/three/three.module.js';
import { hook } from '../studio.js';
import { NOISE } from './noise.js';

const paper = (key, uniforms, edit) => hook(key, s => {
  Object.assign(s.uniforms, uniforms);
  s.vertexShader = 'varying vec3 vBox;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvBox = position * 1000.;');
  s.fragmentShader = edit(`varying vec3 vBox; uniform mat3 normalMatrix;${NOISE}
    vec3 lean(vec3 n, vec3 by) { by = normalMatrix * by; return normalize(n - by + n * dot(by, n)); }
    vec3 speck(vec3 p) { return vec3(cloud(p), cloud(p + 9.), cloud(p + 17.)) - .5; }\n` + s.fragmentShader
    .replace('#include <color_fragment>', 'vec3 foot = fwidth(vBox); float px = max(foot.x, max(foot.y, foot.z));'));
});

/**
 * Light inside a box. Live pictures light every place as if nothing stood round it, so it is dimmed there by what the walls hide;
 * the still picture finds that out by itself. Neither knows of the light that goes back and forth between the walls: \`back\` is how
 * much of it every wall returns.
 */
const between = back => `#include <lights_fragment_maps>
  {
    float sky = vColor.g, more = sky * (1. / (1. - ${back} * (1. - sky)) - 1.);
    iblIrradiance *= mix(sky, 1., still);
    radiance *= mix(smoothstep(0., .7, sky), 1., still);
    vec3 up = normalize(normalMatrix * vec3(0., 1., 0.));
    iblIrradiance += more * (getIBLIrradiance(up) + .55 * directionalLights[ 0 ].color * max(0., dot(up, directionalLights[ 0 ].direction)));
  }`;

/**
 * Red suede paper. Its nap lies one way here and another way there, in soft clouds, and it is rubbed a little lighter along the
 * folded edges of the board. \`half\`: half the length and depth of the part, \`edges\`: the heights of its folded edges.
 */
export const suede = ({ half: [x, z], edges: [top, low] }) => paper(`suede ${x}`, {}, f => 'float nap;\n' + f
  .replace('vec3 foot = fwidth(vBox);', `vec3 foot = fwidth(vBox);
    {
      vec3 p = vBox;
      nap = .42 * cloud(p * .062 + 3.) + .34 * cloud(p * vec3(.16, .13, .19) + 11.) + .24 * cloud(p * .45 + 23.);
      nap = smoothstep(.22, .78, nap);
      float seen = 1. - smoothstep(.10, .5, max(fwidth(p.x), max(fwidth(p.y), fwidth(p.z))));
      // Strokes of the brush that raised the nap, short and all much the same way.
      vec3 w = vec3(.83 * p.x + .42 * p.z + .36 * p.y, p.y - .3 * p.x, .83 * p.z - .5 * p.x);
      float stroke = cloud(w * vec3(.11, .9, .9) + 3. * cloud(p * .05)) * .6 + cloud(w * vec3(.3, 2.2, 2.2) + 19.) * .4;
      float tuft = mix(.5, cloud(p * 5.2) * .6 + cloud(p * 2.3 + 5.) * .4, seen);
      vec3 tint = diffuseColor.rgb * mix(.90, 1.09, nap) * mix(.93, 1.07, stroke) * mix(.84, 1.16, tuft);
      // A pit here and there where the nap is gone.
      tint *= 1. - .30 * smoothstep(.87, .93, cloud(p * 1.6 + 31.)) * seen;
      // Folded over the edge of the board the paper is stretched, and rubbed first.
      vec2 e = vec2(${x.toFixed(2)}, ${z.toFixed(2)}) - abs(p.xz);
      float h = min(abs(p.y - ${top.toFixed(2)}), abs(p.y - ${low.toFixed(2)}));
      float edge = min(max(min(e.x, e.y), h), max(e.x, e.y)) , worn = cloud(p * .32 + 41.) * .7 + cloud(p * 1.7 + 7.) * .5;
      tint = mix(tint, tint * 1.25 + vec3(.05, .017, .02), smoothstep(1.1, .1, edge) * smoothstep(.42, .95, worn) * .75);
      diffuseColor.rgb = tint;
    }`)
  .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
    normal = lean(normal, .010 * swell(vBox, .16) + (.075 * speck(vBox * 4.6) + .05 * speck(vBox * 1.9)) * (1. - smoothstep(.10, .45, px)));`)
  .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
    material.sheenColor *= .45 + 1.1 * nap;
    material.roughness = clamp(material.roughness + .10 * (.5 - nap), .05, 1.);`)
  .replace('#include <lights_fragment_maps>', between('.12')));

/** Smooth white paper over board, cut and folded by hand, with the traces of use the real box has. */
export const lining = paper('lining', {}, f => f
  .replace('vec3 foot = fwidth(vBox);', `vec3 foot = fwidth(vBox);
    {
      vec3 p = vBox;
      float seen = 1. - smoothstep(.12, .6, max(fwidth(p.x), max(fwidth(p.y), fwidth(p.z))));
      diffuseColor.rgb *= 1. + .030 * (cloud(p * .06 + 2.) - .5) + .022 * (cloud(p * .4 + 8.) - .5) + .035 * seen * (cloud(p * vec3(6., 1.6, 3.1)) - .5);
      // The sheet that lines the bottom ends just before the walls.
      vec2 rim = vec2(95.08, 78.80) - abs(p.xz); float gap = min(rim.x, rim.y) - 1.5 - .25 * cloud(p * .09);
      diffuseColor.rgb *= 1. - .16 * smoothstep(.22, .05, abs(gap)) * step(p.y, 3.2) * seen;
      // A scratch near the right end of the wall at the back, as in the recording.
      vec2 s = p.xy - vec2(74., 25. ) ; s = mat2(.90, .44, -.44, .90) * s;
      float mark = p.z < -70. ? smoothstep(.75, .25, abs(s.x + .5 * sin(s.y * .35)) + .5 * cloud(p * 1.4)) * smoothstep(8., 5.5, abs(s.y)) : 0.;
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.14, .12, .13), .62 * mark);
    }`)
  .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
    normal = lean(normal, .006 * swell(vBox, .11) + .022 * speck(vBox * 3.1) * (1. - smoothstep(.12, .5, px)));`)
  .replace('#include <lights_fragment_maps>', between('.76')));

/**
 * The ribbon: threads .5 mm apart with holes between them, which are really open as long as a pixel is finer than they are; from
 * farther away what lies \`under\` it shows a little instead. Its back is paler, the print shows only faintly there.
 */
export const gauze = (under = null) => hook(`gauze ${under ?? ''}`, s => {
  s.fragmentShader = `uniform mat3 normalMatrix;${NOISE}\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      vec2 mm = vNormalMapUv * vec2(16., 18.); float px = max(fwidth(mm.x), fwidth(mm.y));
      {
        float edge = 8. - abs(mm.x - 8.), open = step(2.3, edge);
        vec2 q = abs(fract(mm / .5) - .5);
        bool hole = min(q.x, q.y) > .27 && open > .5;
        if (hole && px < .07) discard;
        float side = dFdx(mm.x) * dFdy(mm.y) - dFdx(mm.y) * dFdy(mm.x);
        if (side < 0.) diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.47, .40, .345) * (open > .5 ? 1. : 1.25), .55);
        diffuseColor.rgb *= .95 + .1 * cloud(vec3(mm * vec2(.5, .08), 3.));
        ${under ? `diffuseColor.rgb = mix(diffuseColor.rgb, vec3(${under}), .22 * open * smoothstep(.05, .07, px));` : ''}
      }
      #ifdef USE_COLOR
        diffuseColor.rgb *= vColor.rgb;
      #endif`)
    .replace('#include <opaque_fragment>', under ? '#include <opaque_fragment>' : `
      // Light that comes through the loops and tails from behind.
      for (int i = 0; i < 2; i++) outgoingLight += diffuseColor.rgb * vec3(.13, .115, .10) * directionalLights[ i ].color * max(0., -dot(normal, directionalLights[ i ].direction));
      #include <opaque_fragment>`);
});
