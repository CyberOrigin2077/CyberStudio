// A 26 cm pine that leans and nods, in a length of log. Its bent top is flexible: pinched by the
// ball or the bow, the whole tree hangs and turns from it.
import { hook } from '../studio.js';
import { pinchAt, wrapAt } from '../grips.js';
import { Pine, bark, satin } from '../kit/needles.js';
import { NOISE } from '../kit/noise.js';

const BALL = [.0576, .1922, .0503];

// The cut ends of the log: yearly rings round a pith that is not quite in the middle, and saw marks.
const sawn = hook('mini-pine-sawn', s => {
  s.vertexShader = 'varying vec3 vCut;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvCut = position;');
  s.fragmentShader = 'varying vec3 vCut;\n' + NOISE + '\n' + s.fragmentShader
    .replace('#include <color_fragment>', `
      vec2 q = vCut.xz - vec2(.004, -.003); float a = atan(q.y, q.x);
      float r = length(q) * (1. + .10 * (cloud(vec3(cos(a), sin(a), 3.) * 1.6) - .5)) + .0012 * (cloud(vCut * 300.) - .5);
      float ring = r / .00135 + 1.4 * cloud(vec3(r * 260., 1., 2.)), late = fract(ring), px = fwidth(r / .00135);
      late = mix(smoothstep(.35, .92, late) * (1. - smoothstep(.93, 1., late)), .33, smoothstep(.35, 1., px));
      float crack = smoothstep(.05, .0, abs(fract(a * 1.27 + .15 * cloud(vCut * 400.)) - .5)) * smoothstep(.010, .030, r) * step(.45, cloud(vec3(floor(a * 1.27), 5., 2.) * 3.7));
      diffuseColor.rgb *= mix(vec3(1.08, 1.04, .98), vec3(.60, .49, .40), .75 * late) * (.80 + .4 * cloud(vCut * vec3(160., 160., 160.))) * (1. - .6 * crack);`);
});
// Moss and needle litter in the hollow of the log.
const moss = hook('mini-pine-moss', s => {
  s.vertexShader = 'varying vec3 vMoss;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvMoss = position;');
  s.fragmentShader = 'varying vec3 vMoss;\n' + NOISE + '\n' + s.fragmentShader
    .replace('#include <color_fragment>', `
      float tuft = cloud(vMoss * 700.) * .6 + cloud(vMoss * 2100.) * .4, dry = smoothstep(.5, .75, cloud(vMoss * 230. + 4.));
      diffuseColor.rgb = mix(mix(vec3(.012, .022, .005), vec3(.095, .125, .028), smoothstep(.25, .8, tuft)), vec3(.10, .055, .025) * (.4 + tuft), .7 * dry);`)
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      normal = normalize(normal + .9 * (vec3(cloud(vMoss * 1500.), cloud(vMoss * 1500. + 9.), cloud(vMoss * 1500. + 21.)) - .5));`);
});

export default {
  key: 'mini-pine', name: '迷你松树', url: 'assets/objects/mini-pine.glb',
  tips: {
    hold: '手指陷进针叶握住树身，整棵提起来，歪着的树梢和小球跟着点头',
    pinch: '指尖捏住白球，整棵树吊在树梢下面转着晃',
    touch: '顺着垂下来的枝条往下抚，针叶压弯了又弹回来',
  },
  mass: .4, scale: .15, hz: 1.6, damp: .35, lift: .12,
  view: { yaw: .1, pitch: .16, dist: .93, target: [.008, .106, .008] },
  lifted: { yaw: .1, pitch: .12, dist: 1.12, target: [.008, .170, .008] },
  thumb: { yaw: .1, pitch: .12, room: 1.15 },
  body: { com: [.004, .060, .003], steady: true, friction: .7, bounce: .15 },          // the weight is in the log
  collide: m => ['Trunk', 'Stump', 'Ball', 'Blocks', 'Crown'].includes(m.name),
  soft: { touch: -.01, press: -.015, grip: 0 },
  stroke: { smooth: .03, tilt: 14, lean: [.55, -.35, -.75] },           // in from the left and, further round, from above: the tree stays in sight
  grips: [
    wrapAt({ at: [.0061, .135, .0053], axis: [.10, .99, .09], palm: [0, 0, 1], radius: .0078, hover: .09, lift: .08 }),
    pinchAt({
      // From behind the ball, so that it stays in view between thumb and index finger. The tree
      // swings under it, and the ball rolls in the fingers.
      at: BALL, axis: [-.97, -.1, -.2], dir: [-.1, -.35, .93], width: .044, hz: .5, damp: .35, hover: .05, lift: .125, others: { middle: [-58, 0, 74, -40], ring: [-62, 0, 80, -44], little: [-64, -4, 80, -44] }, hinge: { axis: [-.6, 0, .8], free: 1, drag: 3 },
      lifted: { yaw: .1, pitch: .12, dist: 1.2, target: [.008, .196, .008] },
      pins: { top: .5, tip: 1, ball: 1 }, gather: { base: BALL, axis: [0, 0, 1], height: 0, squeeze: 0, stretch: .020 },
    }),
  ],
  finish(m) {
    if (m.name === 'Pearl') Object.assign(m, { clearcoat: .8, clearcoatRoughness: .16, iridescence: .5, iridescenceIOR: 1.5, iridescenceThicknessRange: [260, 380] }).userData.mirror = true;
    if (m.name === 'Gold') m.userData.mirror = true;
    if (m.name === 'Ribbon') Object.assign(m, { sheen: .5, sheenRoughness: .35 }).sheenColor.setRGB(.5, .03, .04);
  },
  build(ctx) {
    const pine = new Pine(ctx, { dark: [.0062, .0275, .0085], light: [.0200, .0760, .0180], under: [.030, .072, .034], shine: .55, rise: -.10, solid: ['Trunk', 'Stump', 'Ball', 'Blocks'] });
    const { nestle } = pine;
    return {
      ...pine.extras, pine,
      hooks: pine.hooks({ Ball: nestle, Gold: nestle, Bow: [nestle, satin], Trunk: bark({ size: .5, rough: 1.4, open: .5 }), Stump: bark({ dark: [.044, .020, .011], light: [.360, .250, .172], size: 1.1, rough: 1.5, open: .85 }), Sawn: sawn, Moss: moss }),
      update: (dt, play) => pine.update(dt, play),
    };
  },
};
