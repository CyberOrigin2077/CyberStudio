// 胡桃木长桌: 1.52 m long. +Z faces a long side; the hand takes the end on the viewer's right.
//
// The top is drawn as solid wood: every board has a tree of its own (tools/export/walnut-table.py),
// and rings, pores and fibres follow from where a point lies in it, on the face as in the end grain.
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, pose } from '../grips.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';

const SAMPLES = 160;                             // per board: along its length, and one for every 2 mm of ring radius
const WIDE = (700 / 6).toFixed(4);               // a board, in millimetres

// A height in metres shows as a slope of the surface. `at` and `n` are in view space.
export const BUMP = `
  vec3 raised(vec3 at, vec3 n, float h) {
    vec3 x = dFdx(at), y = dFdy(at), a = cross(y, n), b = cross(n, x);
    float d = dot(x, a);
    return normalize(abs(d) * n - sign(d) * (dFdx(h) * a + dFdy(h) * b));
  }`;

// Noise drawn out along y, as fibres and brush marks are. Every strand starts at a height of its own:
// with all of them in step their ends would line up into a weave.
const STRANDS = `
  float strands(vec2 p, float seed) {
    vec2 i = floor(p.x) + vec2(0, 1), v = p.y + 40. * vec2(grain(vec3(i.x, 7., seed)), grain(vec3(i.y, 7., seed))), k = floor(v), u = v - k;
    float f = p.x - i.x; f = f * f * (3. - 2. * f); u = u * u * (3. - 2. * u);
    return mix(mix(grain(vec3(i.x, k.x, seed)), grain(vec3(i.x, k.x + 1., seed)), u.x), mix(grain(vec3(i.y, k.y, seed)), grain(vec3(i.y, k.y + 1., seed)), u.y), f);
  }`;

const walnut = own => hook('walnut', s => {
  Object.assign(s.uniforms, own);
  s.vertexShader = 'varying vec3 vWood, vOut;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvWood = position * 1000.; vOut = normal;');
  s.fragmentShader = `varying vec3 vWood, vOut; uniform sampler2D left, trees;
    ${NOISE}${BUMP}${STRANDS}
    vec3 dice(vec2 p) { vec3 q = fract(vec3(p.xyx) * vec3(.1031, .1030, .0973)); q += dot(q, q.yxz + 33.33); return fract((q.xxy + q.yzz) * q.zyx); }
    float silk(vec2 p) {
      vec2 i = floor(p), f = p - i; f = f * f * (3. - 2. * f);
      return mix(mix(dice(i).x, dice(i + vec2(1, 0)).x, f.x), mix(dice(i + vec2(0, 1)).x, dice(i + 1.).x, f.x), f.y);
    }
    vec4 tree(float x, float board) {
      float i = clamp(x, 0., ${SAMPLES}. - 1.001), k = floor(i);
      return mix(texelFetch(trees, ivec2(int(k), int(board)), 0), texelFetch(trees, ivec2(int(k) + 1, int(board)), 0), i - k);
    }
    // Vessels cut lengthwise: short dark strokes, some cells empty. Thinner than a pixel they fade to an even tone.
    float strokes(vec2 p, vec2 cell, float share, float px) {
      float row = floor(p.y / cell.y), x = p.x / cell.x + 7.3 * dice(vec2(row, 3.)).x;
      vec3 h = dice(vec2(floor(x), row));
      float wide = cell.y * (.07 + .1 * h.z), off = abs(p.y - (row + .25 + .5 * h.y) * cell.y), aa = max(px * .6, .015);
      return step(h.x, share) * (1. - smoothstep(wide - aa, wide + aa, off)) * min(1., 2.4 * wide / px) * (1. - smoothstep(.16 + .2 * h.y, .3 + .2 * h.y, abs(fract(x) - .5)));
    }
    // The same vessels cut across: dots.
    float dots(vec2 p, float cell, float share, float px) {
      vec2 i = floor(p / cell); vec3 h = dice(i + 17.);
      float r = cell * (.13 + .13 * h.z), aa = max(px * .6, .015);
      return step(h.x, share) * (1. - smoothstep(r - aa, r + aa, length(p - (i + .28 + .44 * h.yz) * cell))) * min(1., 3. * r * r / (px * px));
    }
    float pore, worn, dull, dip;
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      {
        vec3 q = vWood, n = normalize(vOut);
        float deep = 750. - q.y, z = clamp((q.z + 350.) / ${WIDE}, 0., 5.9999), board = floor(z), t = (z - board) * ${WIDE};
        float end = smoothstep(.3, .7, abs(n.x)), way = q.z < 0. ? -1. : 1.;
        // Over the rounded edges the lengthwise figure runs on without a seam.
        float across = q.z * way - q.y, px = max(fwidth(across), .001);
        vec2 lie = vec2(q.x + 211. * board, across + 2.2 * silk(vec2(q.x / 90., board * 9. + t / 45.)));
        // Fibres in four sizes, each only as long as a pixel can hold it. They run a little to either side of
        // the rings, so a dark band frays into streaks instead of fading out as if it were sprayed on.
        vec4 thread = vec4(strands(lie.yx * vec2(.17, .0025), board), strands(lie.yx * vec2(.5, .005), board + 9.), strands(lie.yx * vec2(1.6, .011), board + 18.), strands(lie.yx * vec2(5.5, .03), board + 27.)) - .5;
        thread *= 1. - smoothstep(vec4(2.6, .9, .3, .08), vec4(6., 2.2, .8, .24), vec4(px));
        float fray = dot(thread, vec4(12., 8., 4., 0.)) * (1. - end);
        vec4 pith = tree((q.x + 760.) / 1520. * ${SAMPLES - 1}., board);
        vec2 arm = vec2(t - pith.x, pith.y + deep);
        float r = length(arm) + 1.6 * (silk(vec2(q.x / 120. + 5. * board, t / 18.)) - .5) + .35 * (silk(vec2(q.x / 24., (t - deep) / 3.)) - .5);
        vec4 ring = tree(r * .5 - .25, board);
        float tone = tree((r + fray) * .5 - .25, board).z + (texture2D(left, vec2((q.x + 760.) / 1520., 1. - (board + clamp((t + .6 * fray) / ${WIDE}, .007, .993)) / 6.)).r - .5) * .5 * (1. - .85 * end) * (1. - .6 * smoothstep(3., 22., deep));
        tone = .42 + 1.5 * ((tone - .199) / .152 - .5) + .16 * (dice(vec2(board, 5.)).x - .5);

        // One year: pale and full of vessels at first, ending in a thin dark line.
        float year = floor(ring.w), f = ring.w - year, soft = clamp(fwidth(ring.w), .001, 1.);
        float late = mix(.3, 1., dice(vec2(year, board)).y) * mix(.6, 1., silk(vec2(q.x / 70. + year * 3., board)));
        float line = (.38 * f * f + .75 * pow(f, 9.)) * late * smoothstep(0., soft, 1. - f + .5 * soft);
        line = mix(line, .16, smoothstep(.6, 1.6, soft)) * (1. + .5 * end);

        float fibre = mix(dot(thread, vec4(.35, .6, .5, .4)),
          (silk(vec2(t, deep) * 1.7) - .5) * .3 * (1. - smoothstep(.3, .9, px)) + (silk(vec2(atan(arm.x, arm.y) * r * 1.9, r * .22)) - .5) * .5 * (1. - smoothstep(.25, .8, px)), end);
        float share = mix(.72, .2, smoothstep(.05, .75, f));
        float cut = strokes(lie, vec2(9., .62), share, px) + strokes(lie + 40., vec2(15., 1.05), share * .8, px) + .8 * strokes(lie + 90., vec2(5.5, .4), share, px);
        float through = dots(vec2(t, deep), .62, share, px) + dots(vec2(t, deep) + 31.7, .93, share * .8, px);
        pore = clamp(mix(cut, through, end), 0., 1.);
        dip = -pore * .00006 * (1. - smoothstep(.15, .5, px));

        // A slow shimmer where the fibres lean, as in any lively board.
        float shimmer = silk(vec2(q.x / 26. + board * 7., t / 60. + q.x / 90.)) - .5;
        tone += fibre * .55 + shimmer * .16;
        vec3 wood = mix(mix(vec3(.0717, .0155, .0036), vec3(.1528, .0352, .0073), smoothstep(-.35, .5, tone)), vec3(.2572, .0606, .0117), smoothstep(.45, 1.25, tone));
        wood *= 1. - .62 * line;
        wood = mix(wood, wood * vec3(.24, .2, .19), pore * .85);
        wood *= mix(1., .55, end);
        float seam = min(t, ${WIDE} - t);
        if (abs(q.z) < 340.) wood *= 1. - .5 * (1. - smoothstep(.06, .16 + px, seam)) * min(1., .3 / px);
        worn = smoothstep(.1, .28, 1. - max(abs(n.x), max(abs(n.y), abs(n.z))));
        wood *= 1. + .35 * worn * silk(q.xz / 30. + q.y / 9.);
        // Years of use: hands and cloths, hairline scratches, the ring a wet glass left.
        vec2 way1 = mat2(.96, .28, -.28, .96) * q.xz, way2 = mat2(.77, -.64, .64, .77) * q.xz;
        float hair = max(1. - abs(silk(way1 * vec2(.012, .3)) - .5) / .012, 1. - abs(silk(way2 * vec2(.016, .22) + 50.) - .5) / .009) * step(.55, silk(q.xz / 37.));
        vec2 g = q.xz - vec2(372., 96.);
        float glass = (1. - smoothstep(.5, 2.4, abs(length(g) - 36. - silk(g / 14.)))) * smoothstep(.25, .6, silk(vec2(atan(g.x, g.y) * 1.6 + 4., 2.))) * step(.9, n.y);
        wood *= 1. - .13 * glass;
        dull = silk(q.xz / 55.) * .6 + silk(q.xz / 13. + 3.) * .4 - .5 + .7 * max(hair, 0.) * step(.9, n.y) * (1. - smoothstep(.3, 1., px)) + .8 * glass;
        diffuseColor.rgb = wood;
      }`)
    .replace('#include <roughnessmap_fragment>', `
      float roughnessFactor = clamp(roughness + .1 * dull + .3 * pore + .12 * worn, .05, 1.);`)
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      normal = raised(-vViewPosition, normal, dip);`);
});

// Paint laid on with a brush: ridges along the stroke, thicker in the corners, thin on the edges.
const paint = hook('cream-paint', s => {
  s.vertexShader = 'varying vec2 vBrush; varying vec3 vCast;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvBrush = uv * 100.; vCast = position * 1000.;');
  s.fragmentShader = `varying vec2 vBrush; varying vec3 vCast;
    ${NOISE}${BUMP}${STRANDS}
    float ridges, cavity, chip, fade;
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      {
        cavity = vColor.r;
        float px = max(fwidth(vBrush.x), .001), piece = floor(vColor.b * 255. + .5);
        fade = 1. - smoothstep(.12, .5, px);
        ridges = (strands(vBrush * vec2(.32, .007), piece) - .5) * (1. - smoothstep(1., 2.4, px)) + (strands(vBrush * vec2(1.15, .012), piece + 300.) - .5) * .8 * (1. - smoothstep(.5, 1.2, px)) + (strands(vBrush * vec2(3.4, .025), piece + 600.) - .5) * .6 * (1. - smoothstep(.15, .4, px));
        float patchy = cloud(vCast * .045 + piece), fine = cloud(vCast * .5 + 5.);
        diffuseColor.rgb *= 1. + .05 * ridges + .05 * (patchy - .5) + .06 * (grain(vec3(piece, 3., 5.)) - .5);
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * vec3(.66, .58, .45), clamp(cavity * (.55 + .5 * patchy + .25 * ridges), 0., 1.));
        diffuseColor.rgb *= mix(1., .3, smoothstep(.86, 1., cavity));           // between the planks, too narrow for the live shadows
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.74, .69, .57), .5 * vColor.g);
        // Rubbed thin along the edges, down to the wood in places, most of all where shoes and chairs get at it; not up by the apron.
        float low = 1. - smoothstep(10., 420., vCast.y), knock = .55 * cloud(vCast * vec3(.09, .3, .09) + piece) + .45 * cloud(vCast * vec3(.5, .9, .5) + 11.);
        chip = smoothstep(0., .4, vColor.g * (.7 + .3 * low) + .9 * knock - 1.02) * (1. - smoothstep(570., 590., vCast.y));
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.42, .28, .155) * (.75 + .5 * fine), .8 * chip);
      }`)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = clamp(roughness + .09 * ridges + .2 * cavity + .2 * chip, .05, 1.);')
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      normal = raised(-vViewPosition, normal, (ridges * .00007 - chip * .00025) * fade);`);
});

// Underneath nobody painted: sawn boards, streaked along their length.
const raw = hook('raw-wood', s => {
  s.vertexShader = 'varying vec2 vBrush;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvBrush = uv * 100.;');
  s.fragmentShader = `varying vec2 vBrush;${NOISE}
` + s.fragmentShader.replace('#include <color_fragment>', `
      float streak = cloud(vec3(vBrush * vec2(.16, .004), 1.)) * .5 + cloud(vec3(vBrush * vec2(.7, .012), 7.)) * .3 + cloud(vec3(vBrush * vec2(2.3, .05), 3.)) * .2;
      diffuseColor.rgb *= mix(vec3(.5, .42, .34), vec3(1.15), smoothstep(.2, .75, streak)) * (.85 + .3 * vColor.b);`);
});

// One pose for any edge: the fingers go in bent and hook up under the overhang, which is only
// 32 mm deep; the thumb lies on top and the forearm stands up. `out` points away from the table.
const HOOK = {
  start: pose({ thumb: [-64, -9, -22, -9, 0], index: [-1, 3, 60, -20], middle: [-1, 0, 60, -20], ring: [-1, -2, 60, -20], little: [-1, -5, 60, -20] }),
  goal: pose({ thumb: [-64, 6, 33, -6, -32], index: [-25, 3, 102, -44], middle: [-25, 0, 102, -44], ring: [-25, -2, 102, -44], little: [-25, -5, 102, -44] }),
};
function hookAt(edge, out, grip) {
  const up = new T.Vector3(0, 1, 0), o = new T.Vector3(...out), frame = new T.Matrix4().makeBasis(o.clone().cross(up), up, o);
  const way = (...a) => new T.Vector3(...a).applyMatrix4(frame), palm = way(-.028, .0685, .038).add(new T.Vector3(...edge));
  return {
    mode: 'hold', at: way(0, -.015, -.015).add(new T.Vector3(...edge)).toArray(), approach: way(0, 0, -1).toArray(), hover: .06, lift: .5,
    palm: { pos: palm.toArray(), fingers: way(.308, -.945, -.115).toArray(), palm: way(-.036, .109, -.993).toArray() }, ...HOOK, ...grip,
  };
}

/**
 * For something heavy that rests on the fingers. Letting go they first go down with it, slipping out
 * sideways, and stay behind before it lands: opened on the spot, they would be drawn through it.
 */
export function slipOut() {
  const at = new T.Vector3(), ease = (a, b, x) => T.MathUtils.smoothstep(x, a, b);
  let high = 0, next = 0, fall = 0;              // the held spot now and in the next frame, which is when the hand gets there; seconds to the ground
  return (dt, play) => {
    const { state, grip, world, from, t } = play;
    if (!grip) return;
    const now = at.copy(grip.g.at).applyMatrix4(world).y, then = 2 * now - high, part = time => ease(0, time, t + dt) - ease(0, time, t);
    if (state === 'hold') fall = Math.sqrt(Math.max(.07, play.raised()) / 4.9);
    if (state === 'open') {
      from.pos.y += (then - next) * (1 - ease(.4 * fall, fall, t)) - .01 * part(.04);
      from.pos.addScaledVector(at.copy(grip.back).setY(0).transformDirection(world), .075 * part(.6 * fall));
    }
    high = now; next = then;
  };
}

// How far the view may glide along: over the whole table for a stroke, else the grips have to stay in sight.
const SLIDE = [[0, -.25, -.25], [.2, .2, .2]];

export default {
  key: 'walnut-table', name: '胡桃木长桌', url: 'assets/objects/walnut-table.glb',
  tips: {
    hold: '扣住桌沿，单手端起整张长桌',
    pinch: '捏住桌角提起来，长桌会斜着晃',
    touch: '顺着木纹滑，摸得到一道道年轮',
  },
  mass: 5, scale: .85, snap: .06, hz: 1, damp: .16, pull: 7, speed: 1.7, liftTime: 1.7,
  view: { yaw: .4, pitch: .36, dist: 1.7, target: [.46, .6, .24] },
  lifted: { yaw: .1, pitch: .42, dist: 3.5, target: [0, .7, 0] },      // from high enough to look down on the wood
  slide: SLIDE,
  body: { com: [0, .64, 0], steady: true, upright: 7, bounce: .08, friction: .3 },        // the thick top weighs more than all the rest
  grips: [
    hookAt([.76, .75, .222], [1, 0, 0]),
    hookAt([.12, .75, .35], [0, 0, 1], { hz: 1.25, lifted: { yaw: .25, pitch: .5, dist: 3.4, target: [0, .7, 0] }, tip: '扣住长边，另一侧会慢慢沉下去' }),
    pinchAt({
      at: [.744, .732, .329], axis: [-.07, -1, -.095], dir: [-1, 0, -.6], width: .041, tripod: true, lift: .5,
      others: { ring: [-58, 0, 84, -42], little: [-62, -4, 86, -44] },
    }),
  ],
  stroke: { smooth: .02, tilt: 14 },
  finish(m) {
    if (m.name === 'Walnut' || m.name === 'Steel') m.vertexColors = false;
    if (m.name !== 'Walnut') return;
    m.roughness = .46; m.userData.mirror = .3;
    m.specularIntensity = .42;                   // a dull varnish
    m.defines.PHYSICAL = '';                     // lost in the loader's copy; without it `specularIntensity` does nothing
  },
  build({ root }) {
    const hooks = new Map(), top = root.getObjectByName('Top'), base = root.getObjectByName('Base'), letGo = slipOut();
    const trees = new T.DataTexture(Float32Array.from(top.userData.boards), SAMPLES, top.userData.boards.length / 4 / SAMPLES, T.RGBAFormat, T.FloatType);
    trees.needsUpdate = true;
    const left = top.material.map;
    left.colorSpace = T.NoColorSpace; left.anisotropy = 8;
    top.material.map = null;
    hooks.set(top, walnut({ trees: { value: trees }, left: { value: left } }));
    base.traverse(o => { const look = o.isMesh && { Cream: paint, Raw: raw }[o.material.name]; if (look) hooks.set(o, look); });
    // Shadows need the real mesh: a simplified one closes the grooves and the turned rings.
    root.traverse(o => { if (o.isMesh) o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 }; });
    return {
      hooks,
      update(dt, play) {
        const { studio } = play;
        SLIDE[0][0] = play.mode === 'touch' ? -.8 : 0;
        studio.reach = Math.max(studio.reach, 1.65);      // the whole table, wherever the view glides: its shadow would end on the floor in a straight line
        letGo(dt, play);
        return false;
      },
      dispose() { trees.dispose(); left.dispose(); },
    };
  },
};
