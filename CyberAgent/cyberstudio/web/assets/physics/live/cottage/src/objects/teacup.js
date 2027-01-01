// 茶杯碟: a thin porcelain cup with eighteen soft sides, standing in the well of its saucer.
import * as T from '../../vendor/three/three.module.js';
import { bvhOf } from '../bvh.js';
import { pinchAt } from '../grips.js';
import { STAMP, WHITE, glazed, keepUp, overPaper, ownShadows, porcelain, rimAt } from '../kit/porcelain.js';

// Cup and saucer see each other in their glaze, and follow when one is taken away. `other` leads from
// the set into the other one's own frame, in metres.
const HEAD = `
  vec3 o = (other * vec4(vPlace, 1.)).xyz * 1000., d = mat3(other) * away, up = vec3(0., 1., 0.) * mat3(other);
  mat3 back = transpose(mat3(other));`;
/** On the saucer: the cup, a cone with eighteen sides. */
const CUP = HEAD + `
  const float WIDE = 23.95, LEAN = .2185;        // its radius at the height of the table, and how much it opens per mm
  float r = WIDE + LEAN * o.y, a = dot(d.xz, d.xz) - LEAN * LEAN * d.y * d.y, b = dot(o.xz, d.xz) - LEAN * d.y * r, c = dot(o.xz, o.xz) - r * r, k = b * b - a * c;
  if (k > 0. && b < 0. && c > 0.) {
    float t = (-b - sqrt(k)) / a, soft = .3 + t * .03;
    vec3 at = o + d * t;
    float turn = atan(at.z, at.x) / .34906585, side = mix(turn, floor(turn) + .5, .4) * .34906585;
    vec3 n = normalize(vec3(cos(side), -LEAN, sin(side)));
    n = normalize(mix(n, vec3(n.x, -1., n.z), .8 * (1. - smoothstep(6., 13., at.y))));
    seen.x = smoothstep(6. - soft, 6. + soft, at.y) * (1. - smoothstep(52.7 - soft, 52.7 + soft, at.y)) * smoothstep(0., 20. + 200. * soft, k);
    if (seen.x > 0.) seen.yzw = vec3(.215, .21, .195) * lightAt(vPlace + away * t * .001 + back * n * .0015, back * n);
  }
  // Its wall throws light back on the saucer around the foot.
  float far = max(length(o.xz) - 25., 0.), high = max(o.y - 11., 0.);
  vec3 toward = normalize(vec3(o.x, 0., o.z));
  if (far < 40. && high < 40.) glow = .62 * lightOver((vPlace - back * toward * (far - 4.) * .001) + up * .016, back * toward, .006) * .5 * (1. - far / sqrt(far * far + 900.)) * exp(-high * .08) * max(0., dot(out3, up));`;
/** On the cup: the saucer, a disc that rises towards its rim. Inside it mirrors itself: the wall across, up to the lip. */
const SAUCER = HEAD + `
  if (vGlazeUv.y > .01) {
    vec3 e = transpose(normalMatrix) * reflect(-geometryViewDir, normal);
    float a = dot(e.xz, e.xz) - .055 * e.y * e.y, t = -2. * min(dot(vCast.xz, e.xz) - .234 * e.y * (22.1 + .234 * vCast.y), 0.) / a;
    open = a > 0. ? smoothstep(51.8, 53.2, vCast.y + e.y * t) : step(0., e.y);
  } else if (d.y < -.01) {
    float t = (5. - o.y) / d.y, r = length(o.xz + d.xz * t);
    t = (4.7 + .0204 * max(r - 38., 0.) * max(r - 38., 0.) - o.y) / d.y; r = length(o.xz + d.xz * t);
    float soft = .3 + t * .04;
    seen.x = step(0., t) * (1. - smoothstep(61.6 - soft, 61.6 + soft, r));
    if (seen.x > 0.) seen.yzw = vec3(.215, .21, .195) * lightAt(vPlace + away * t * .001 + up * .0015, up) * mix(mix(.5, 1., smoothstep(20., 42., r)), 1., still);
  }
  // The part of the saucer that a place on the wall sees most of lies the further out the higher the place.
  float high = o.y - 4.5, r = min(length(o.xz) + 3. + .7 * high, 52.), rise = .0408 * max(r - 38., 0.);
  vec3 aside = normalize(vec3(o.x, 0., o.z));
  if (high > -1. && high < 60. && dot(back * aside, out3) > -.1) glow = .66 * lightOver(vPlace + back * (aside * r + vec3(0., 7.2 + 12.25 * rise * rise, 0.) - o) * .001, back * normalize(vec3(-rise * aside.x, 1., -rise * aside.z)), .004 + .00012 * high)
    * .5 * (1. - dot(out3, up)) * (1. - high / sqrt(high * high + 1100.)) * (1. - smoothstep(45., 60., high));`;

/** The mark under both of them, in cobalt. */
const MARK = { head: STAMP, glsl: `
  ink = vec3(.055, .095, .22);
  if (vGlazeUv.y < 0. && dot(q.xz, q.xz) < 64.) cover = stamp(q.xz, px) * (.5 + .4 * smoothstep(.25, .5, cloud(q * 1.1)));` };

/** What strokes go over: the cup full to just below its lip. A finger laid on so thin a wall finds its way through. */
function brimful(cup) {
  const g = cup.clone(), { position, normal, uv } = g.attributes;
  for (let i = 0; i < position.count; i++) {
    if (uv.getY(i) < .01) continue;              // the outside, up to the crest of the lip
    position.setY(i, .0455 + .007 * (position.getX(i) ** 2 + position.getZ(i) ** 2) / .035 ** 2);
    normal.setXYZ(i, 0, 1, 0);
  }
  return g;
}

export default {
  key: 'teacup', name: '茶杯碟', url: 'assets/objects/teacup.glb',
  tips: { hold: '四指托在碟子底下，拇指压住碟沿，连杯带碟端起来', pinch: '两指捏住薄薄的杯壁，把杯子从碟子上提起来', touch: '指尖顺着杯身的棱面滑一圈' },
  mass: .25, scale: .063, snap: .025,
  view: { yaw: -.2, pitch: .36, dist: .34, target: [0, .022, 0] },
  lifted: { yaw: -.2, pitch: .3, dist: .6, target: [.01, .125, 0] }, liftTime: .65,
  body: { com: [0, .02, 0], steady: true }, stroke: { lean: [-.6, -.4, -.7] },     // from the far right: from the left the palm covers the cup
  grips: [
    rimAt({
      at: [.056, .0158, -.004], out: [.7813, 0, -.6241], palm: { pos: [.0525, .1316, -.0272], fingers: [.5202, -.8538, .0194], palm: [-.82, -.493, .2907] },
      hand: { wrist: [36.8, 15.2], thumb: [-78.9, 2.9, 11.5, -15.7, 23], index: [-23.8, 4.2, 73.8, -8.3], middle: [-21.3, -2.7, 83.3, -13.7], ring: [-17.9, -6.5, 79.9, -10.4], little: [-15.5, -2.9, 66.2, 0] },
      open: [7, 8, -8], hz: 5, damp: .7, present: [4, 0, -2], lift: .075,
    }),
    // One finger in the cup and the thumb outside, from the side that a left hand comes from.
    pinchAt({
      at: [-.0299, .043, -.0139], axis: [.9869, .0804, .1401], dir: [.0819, -.9966, -.0051], width: .0016, wrist: [36.4, -8.9],
      others: { middle: [-58, -2, 80, -44], ring: [-64, -3, 88, -48], little: [-66, -6, 90, -50] },
      part: 'Cup', mass: .12, hz: 14, loose: 3.4, damp: .5, present: [16, 0, 6], lift: .072, lifted: { yaw: -.2, pitch: .3, dist: .66, target: [0, .08, 0] },
    }),
  ],
  finish: m => { glazed(m); },
  build({ root }) {
    ownShadows(root);
    const cup = root.getObjectByName('Cup'), saucer = root.getObjectByName('Saucer');
    const full = root.clone();
    full.getObjectByName('Cup').geometry = brimful(cup.geometry);
    const solid = bvhOf(full);
    let thin;
    const to = () => ({ value: new T.Matrix4() }), toCup = to(), toSaucer = to();
    const glaze = (glsl, other) => porcelain({ ...WHITE, paint: MARK, beside: { head: 'uniform mat4 other;', glsl, uniforms: { other } } });
    return {
      hooks: new Map([[saucer, glaze(CUP, toCup)], [cup, glaze(SAUCER, toSaucer)]]),
      update(dt, play) {
        const { item } = play;
        keepUp(play);
        overPaper(play);
        thin ??= item.bvh;
        item.bvh = item.contact.bvh = play.mode === 'touch' ? solid : thin;
        toCup.value.copy(play.worldOf(cup)).invert();
        toSaucer.value.copy(play.worldOf(saucer)).invert();
      },
    };
  },
};
