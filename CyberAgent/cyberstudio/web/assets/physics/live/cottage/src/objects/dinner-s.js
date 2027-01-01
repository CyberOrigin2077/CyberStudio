// 南侧餐盘: a place setting on a woven mat. The other one of the pair, dinner-n, shares everything but the grips.
import * as T from '../../vendor/three/three.module.js';
import { pinchAt } from '../grips.js';
import { bvhOf } from '../bvh.js';
import { hook } from '../studio.js';
import { HAND_IN, mirror } from '../mirror.js';
import { NOISE } from '../kit/noise.js';
import { CREAM, SEPIA, glazed, keepUp, overPaper, ownShadows, porcelain, rimAt } from '../kit/porcelain.js';

// Split straw. The texture coordinates carry the strand, the place along it from the nearest crossing and across it.
const straw = hook('dinner-straw', s => {
  s.vertexShader = 'varying vec2 vStraw;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvStraw = uv;');
  s.fragmentShader = `varying vec2 vStraw;${NOISE}
    float fibre = 0., cave = 0., ridge = 0.;\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      float id = floor(vStraw.y + .5), off = (vStraw.y - id) * 2.5, at = floor(vStraw.x * .05 + .5), s = vStraw.x - 20. * at, along = at * 8.05 + s;
      vec4 own = vec4(grain(vec3(id, 3., 7.)), grain(vec3(id, 11., 2.)), grain(vec3(id, 5., 19.)), grain(vec3(id, 23., 1.)));
      float px = max(length(vec2(dFdx(s), dFdy(s))), 3.7 * length(vec2(dFdx(off), dFdy(off))));
      vec3 f = vec3(along * .035 + own.z * 90., off * 1.6 + own.x * 50., id * 3.7);
      float broad = cloud(f), streak = cloud(f * vec3(2.6, 3.4, 1.) + 7.), hair = px < .5 ? cloud(f * vec3(5., 12., 1.) + 31.) : .5;
      fibre = mix(streak, hair, .5 * (1. - smoothstep(.2, .5, px)));
      ridge = streak - cloud(f * vec3(2.6, 3.4, 1.) + 7. + vec3(0., .25, 0.)) + (px < .5 ? .5 * (hair - cloud(f * vec3(5., 12., 1.) + 31. + vec3(0., .4, 0.))) * (1. - smoothstep(.2, .5, px)) : 0.);
      // Some strands were cut pale, some ripe, and a few have a node.
      vec3 tone = mix(vec3(.33, .165, .055), vec3(.60, .385, .175), clamp(.12 + .62 * own.x + .5 * (broad - .5) + .25 * (fibre - .5), 0., 1.));
      tone = mix(tone, vec3(.40, .29, .11), .35 * own.y * own.y);
      tone *= .80 + .40 * fibre;
      float node = abs(fract(along / (70. + 90. * own.z) + own.w * 5.) - .5) * (70. + 90. * own.z);
      tone *= 1. - .5 * (1. - smoothstep(.25, .8 + px * .5, node + .5 * fibre)) * step(.45, own.y);
      // Deep in the weave it is dark: towards the ends, where a strand slips under the next one, and along its sides.
      cave = id < 199.5 ? smoothstep(2.2, 5.2, abs(s)) : .55 * smoothstep(4.5, 9., abs(s));
      cave = max(cave, .55 * smoothstep(.70, 1.02, abs(off)));
      if (id < 199.5) {                          // and where the strands go in under the bound edge
        bool deep = id > 99.5;
        vec2 size = deep ? vec2(271.4, 371.4) : vec2(371.4, 271.4), from = vec2(at + .5, id - (deep ? 99.5 : -.5) + .47 * off) * size / (deep ? vec2(34., 46.) : vec2(46., 34.)) + vec2(s, 0.);
        from = min(from, size - from);
        cave = max(cave, .8 * smoothstep(6.6, 4.2, min(from.x, from.y)));
      }
      diffuseColor.rgb = tone * mix(1., .20, cave);`)
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = clamp(.40 + .30 * fibre + .3 * cave, .3, 1.);')
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      {
        vec3 a = dFdx(-vViewPosition), b = dFdy(-vViewPosition), side = a * dFdy(s) - b * dFdx(s);
        side *= sign(dFdx(off) * dFdy(s) - dFdy(off) * dFdx(s)) / max(length(side), 1e-12);
        normal = normalize(normal + side * ridge * .9);
      }`)
    .replace('#include <lights_physical_fragment>', '#include <lights_physical_fragment>\nmaterial.specularF90 = 1. - cave; material.specularColor *= 1. - cave;');
});

// Brass, brushed lengthwise: the fine scratches spread a highlight across the piece but not along it.
const BRUSHED = [[-.34, .08], [-.19, .17], [-.08, .22], [0, .06], [.08, .22], [.19, .17], [.34, .08]];
const brass = hook('dinner-brass', s => {
  Object.assign(s.uniforms, mirror);
  s.vertexShader = 'varying vec3 vRub, vHere, vFace;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvRub = position * 1000.; vHere = (modelMatrix * vec4(position, 1.)).xyz; vFace = normal;');
  s.fragmentShader = `varying vec3 vRub, vHere, vFace; uniform mat3 normalMatrix;${NOISE}${HAND_IN}
    float dull = 0.;\n` + s.fragmentShader
    .replace('#include <color_fragment>', `
      float even = vColor.r * 2. - 1., sky = vColor.g;
      vec3 q = vRub, dx = dFdx(vRub), dy = dFdy(vRub);
      // The scratches run lengthwise and follow the bends: what counts is the place across the piece, measured on its face.
      vec3 rub = vec3(dot(q.xy, normalize(vec2(vFace.y, -vFace.x) + 1e-4)), 0., q.z);
      float px = max(length(dx), length(dy)), line = cloud(rub * vec3(6., 0., .09) + 3.), mist = cloud(q * .11 + 5.), hair = px < .12 ? cloud(rub * vec3(19., 0., .16) + 9.) : .5;
      dull = clamp(smoothstep(.12, .75, even) + .35 * (1. - sky) + .30 * smoothstep(.45, .85, mist) + .12 * (line - .5), 0., 1.);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.34, .185, .045), dull * .55);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.86, .64, .27), .5 * smoothstep(.15, .7, -even));
      diffuseColor.rgb *= .93 + .09 * line + .06 * (hair - .5);`)
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = clamp(.18 + .06 * line + .30 * dull, .1, 1.);')
    .replace('#include <lights_fragment_maps>', `{
        vec3 grainway = normalize(normalMatrix * vec3(0., 0., 1.)), over = normalize(cross(normal, grainway));
        vec3 sum = vec3(0.);
        float open = mix(1., lit[ 2 ], .5 * still), wobble = (line - .5) * .05 + (hair - .5) * .05;
        ${BRUSHED.map(([lean, w]) => `{
          vec3 n = normalize(normal + over * (${lean.toFixed(2)} + wobble));
          sum += ${w.toFixed(2)} * (open * getIBLRadiance(geometryViewDir, n, material.roughness) + softboxes(geometryViewDir, n, material.roughness, lit[ 0 ], lit[ 1 ]));
        }`).join('\n')}
        // What the fine scratches scatter: brass is never black, not even where it mirrors a dark room.
        sum += .30 * getIBLRadiance(geometryViewDir, normal, .95);
        radiance += sum * mix(.35, 1., smoothstep(.1, .8, sky));
        vec3 away = inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix);
        vec3 below = mix(vec3(.16, .092, .036), vec3(.20, .215, .205), smoothstep(.004, .06, vHere.y));
        radiance = mix(radiance, below, smoothstep(.0, .3, -away.y) * .8);
        vec4 h = handIn(vHere, away, .16);       // in brushed metal it is lost some way off, or it would look like a dent
        radiance = mix(radiance, h.yzw, h.x * min(1., .1 / distance(vHere, handBall.xyz)));
      }`);
});

/** What the plate sees of the mat below it. `other` leads from the set into the mat's own frame. */
const MAT = {
  head: 'uniform mat4 other;', glsl: `
  vec3 o = (other * vec4(vPlace, 1.)).xyz * 1000., d = mat3(other) * away, up = vec3(0., 1., 0.) * mat3(other);
  const vec3 STRAW = vec3(.40, .235, .095);
  if (d.y < -.01) {
    float t = (2.6 - o.y) / d.y, soft = .5 + t * .05;
    vec2 at = o.xz + d.xz * t, in2 = 1. - smoothstep(vec2(190., 140.) - soft, vec2(190., 140.) + soft, abs(at));
    vec2 cell = at / vec2(8.06, 7.99);
    float weave = mix(.55 + .75 * abs(sin(cell.x * 3.14159) * sin(cell.y * 3.14159)), .85, smoothstep(1., 5., soft));
    seen.x = step(0., t) * in2.x * in2.y;
    if (seen.x > 0.) seen.yzw = STRAW * .3183 * weave * lightAt(vPlace + away * t * .001 + up * .002, up);
  }
  float high = o.y - 2.9, down = .5 - .5 * dot(out3, up);
  if (high < 60. && down > .15 && abs(o.x) < 190. && abs(o.z) < 140.) glow = STRAW * down * exp(-high * .03) * lightOver(vPlace - up * (high - 1.5) * .001, up, .004);` };

// What the hand feels of the mat is a closed slab: the strands are thousands of loose patches.
const felt = m => !/Weave|Edge/.test(m.name);

// The mat gives. Taken by a short side, that side bends up into the hand, which is also what makes room for the
// fingers below it. `side` is 1 for the right one and -1 for the left one; the profile is in millimetres.
const FROM = 153, SPAN = 37, HIGH = 16.5, CURVE = 1.7;
class Flap {
  constructor(side, meshes) {
    this.side = side; this.k = 0;
    this.meshes = meshes.map(({ geometry: { attributes: { position, normal } } }) => {
      const of = [];
      for (let i = 0; i < position.count; i++) if (side * position.getX(i) > FROM / 1000) of.push(i);
      // Per point: its place, its normal, then height, slope and shortening of the mat below it when fully up.
      const at = new Float32Array(of.length * 9);
      of.forEach((i, n) => {
        const s = (side * position.getX(i) * 1000 - FROM) / SPAN, w = 1 - .5 * T.MathUtils.smoothstep(Math.abs(position.getZ(i)), .045, .14), slope = w * HIGH / SPAN * CURVE * s ** (CURVE - 1);
        at.set([position.getX(i), position.getY(i), position.getZ(i), normal.getX(i), normal.getY(i), normal.getZ(i), w * HIGH / 1000 * s ** CURVE, slope, .0005 * SPAN * s * slope * slope / (2 * CURVE - 1)], n * 9);
      });
      return { position, normal, of, at };
    });
  }
  /** Bend it up, 0 to 1. Says whether that changed anything. */
  to(k) {
    if (k === this.k) return false;
    this.k = k;
    for (const { position, normal, of, at } of this.meshes) {
      for (let n = 0, a = 0; n < of.length; n++, a += 9) {
        const lean = Math.atan(at[a + 7] * k), c = Math.cos(lean), s = this.side * Math.sin(lean), y = at[a + 1];
        position.setXY(of[n], at[a] - this.side * at[a + 8] * k * k - s * y, at[a + 6] * k + c * y);
        normal.setXY(of[n], c * at[a + 3] - s * at[a + 4], s * at[a + 3] + c * at[a + 4]);
      }
      position.needsUpdate = normal.needsUpdate = true;
    }
    return true;
  }
}

/** Everything the two settings share. `side`: which one of the mat's short sides is there to be taken. */
export const setting = side => ({
  url: 'assets/objects/dinner-s.glb', mass: .9, scale: .2,
  view: { yaw: -.22 * side, pitch: .72, dist: .8, target: [0, .005, .018] },
  lifted: { yaw: -.22 * side, pitch: .5, dist: 1, target: [.03 * side, .075, 0] }, liftTime: .65, stroke: { smooth: .015 },
  body: { steady: true }, collide: felt,
  finish(m, mesh) {
    if (mesh.name === 'Slab') m.visible = false;
    if (mesh.name === 'Plate') glazed(m);
  },
  build({ root }) {
    const at = name => root.getObjectByName(name), other = { value: new T.Matrix4() };
    ownShadows(root);
    // Stroked, the mat lies flat; for the fingers that take hold of it, its side is up.
    root.updateMatrixWorld(true);
    const flat = bvhOf(root, felt), flap = new Flap(side, [at('Weave'), at('Edge')]);
    new Flap(side, [at('Slab')]).to(1);
    let raised, up = 0;
    return {
      hooks: new Map([[at('Weave'), straw], [at('Edge'), straw], [at('Fork'), brass], [at('Knife'), brass], [at('Plate'), porcelain({ ...CREAM, paint: SEPIA, beside: { ...MAT, uniforms: { other } } })]]),
      update(dt, play) {
        const { item, state, grip } = play;
        keepUp(play);
        overPaper(play);
        raised ??= item.bvh;
        item.bvh = item.contact.bvh = play.mode === 'touch' ? flat : raised;
        other.value.copy(play.worldOf(at('Weave'))).invert();
        const taken = grip?.g.mat && (state === 'hold' || state === 'reach' && play.t > .14);
        up = T.MathUtils.clamp(up + (taken ? dt / .2 : -dt / .24), 0, 1);
        return flap.to(T.MathUtils.smoothstep(up, 0, 1));
      },
    };
  },
});

/** For the fingers that a pinch leaves over: rolled up, out of the way of what lies on the mat. */
export const CURLED = { middle: [-58, -2, 80, -44], ring: [-64, -3, 88, -48], little: [-66, -6, 90, -50] };

export default {
  ...setting(1), key: 'dinner-s', name: '南侧餐盘',
  tips: { hold: '抓住餐垫的一边，像端托盘一样整套端起来', pinch: '捏起叉子，或者捏住盘沿把盘子拿走', touch: '指尖划过一格一格的编织' },
  grips: [
    rimAt({
      at: [.183, .016, .037], out: [.9992, 0, -.0402], palm: { pos: [.1896, .1355, .0317], fingers: [.475, -.8647, .1632], palm: [-.8485, -.4992, -.1754] },
      hand: { wrist: [42, 24.2], thumb: [-86, -4.4, -24.4, -10.3, 5.1], index: [-20.1, 7.7, 83.1, -4.7], middle: [-31.1, 5, 75.2, -13.3], ring: [-27.1, 3.3, 78, 0], little: [-30.1, 0, 38.7, -8.4] },
      open: [6, 6, 0], hover: .03, mat: true, hz: 3, damp: .6, present: [6, 0, -2], lift: .13,
    }),
    pinchAt({
      at: [-.1425, .0171, .0435], axis: [.9621, -.2658, .0615], dir: [-.2667, -.9638, .0053], width: .0079, wrist: [35.6, 9.1], others: CURLED,
      part: 'Fork', mass: .06, hz: 14, loose: 4, damp: .6, present: [6, -66, -22], lift: .13, lifted: { yaw: -.22, pitch: .46, dist: .94, target: [-.05, .055, 0] }, tip: '捏住叉柄拿起来，叉齿转过来给你看',
    }),
    // The far edge, as the single plate is taken: it comes up standing.
    rimAt({
      at: [.0123, .0235, -.1098], out: [.1112, 0, -.9938], palm: { pos: [-.0234, .1218, -.1865], fingers: [-.026, -.9889, .1463], palm: [-.0251, .1469, .9888] },
      hand: { wrist: [37.9, 7.5], thumb: [-75.3, -16.1, 12.7, 6, 10.7], index: [-32.5, -3.3, 52.8, -1.4], middle: [-44, -2, 88, -44], ring: [-48, -4, 94, -50], little: [-46, -8, 98, -52] },
      idle: ['middle', 'ring', 'little'], open: [0, -.3, 1], mode: 'pinch', part: 'Plate', mass: .4, hz: 14, loose: 3, damp: .5, hinge: { axis: [0, 1, 0], free: 1, drag: 1.5 }, pull: 6, present: [62, 0, 0], lift: .22,
      lifted: { yaw: -.16, pitch: .34, dist: 1.22, target: [0, .117, 0] }, tip: '两指捏住花边，盘子从餐垫上立着提起来',
    }),
  ],
};
