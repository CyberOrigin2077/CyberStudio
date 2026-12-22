// Sofa: full size, 2.15 m wide and under a long-pile fleece throw. +Z faces the viewer.
// Nobody's hand spans an arm this wide, so the hand takes a fistful of the throw instead.
import * as T from '/assets/salon/three.js';
import { pinchAt, wrapAt } from '../grips.js';
import { Pile, softDepth, softHook } from '../fur.js';

const ARM = [-.88, .676, .22];                   // top of the arm on the viewer's left
const up = (p, h) => [p[0], p[1] + h, p[2]];

export default {
  key: 'sofa', name: 'Sofa', url: 'assets/objects/sofa.glb',
  tips: { hold: 'Takes a fistful of the throw and lifts the whole sofa. Scroll in to see the hand.', pinch: 'Pinches the throw with three fingertips, and the sofa follows.', touch: 'The fleece lies the way the fingers go.' },
  mass: 5, scale: 1.05, snap: .06, hz: .85, damp: .16, pull: 7, speed: 1.7, liftTime: 1.7,
  view: { yaw: -.42, pitch: .4, dist: 1.2, target: [-.84, .62, .16] },
  lifted: { yaw: -.3, pitch: .1, dist: 4.3, target: [.02, .8, 0] },
  slide: [[-.1, -.25, -.25], [1.75, .3, .25]],
  body: { upright: 4 },
  collide: m => m.material.name !== 'Blush',
  soft: { touch: .006, press: -.012, grip: -.012 },
  grips: [
    wrapAt({
      at: up(ARM, .07), axis: [.97, 0, -.25], palm: [-.05, -.8, .6], radius: .017, wrist: [0, -16], lift: .5,
      gather: { base: ARM, axis: [.25, 0, .97], height: .085, width: .105, squeeze: .66, stretch: .05 },
      bars: [[[-.94, .746, .235], [-.82, .746, .205], .017]],
    }),
    pinchAt({
      at: up(ARM, .05), axis: [-.8, -.25, -.45], dir: [-.35, -1, -.1], width: .012, lift: .5, hover: .04, tripod: true, wrist: [0, -12],
      gather: { base: ARM, axis: [-.87, 0, -.49], height: .05, width: .06, squeeze: .75, stretch: .07 },
      bars: [[[-.892, .722, .242], [-.868, .722, .198], .0055]],
    }),
  ],
  stroke: { smooth: .05, tilt: 9 },
  finish(m) {
    if (m.name === 'Fleece') { m.color.setRGB(.72, .69, .63); m.side = T.DoubleSide; m.envMapIntensity = .6; }
    if (m.name === 'Velvet') { m.sheen = 1; m.sheenColor = new T.Color(.12, .5, .3); m.sheenRoughness = .32; }
    if (m.name === 'PillowGold') { m.sheen = .4; m.sheenColor = new T.Color(.6, .55, .45); }
  },
  build({ root }) {
    const fleece = root.getObjectByName('Fleece');
    const pile = new Pile(fleece, { count: 300000, length: .03, width: .0062, lean: .56, unruly: .85, root: [.66, .62, .56], tip: [.97, .95, .905], shade: .55, recover: 1.2, remember: 18, chunks: 80 });
    fleece.traverse(o => { if (o.isMesh && !o.userData.pile) o.customDepthMaterial = softDepth(pile.press); });
    return { piles: [pile], hooks: new Map([[fleece, softHook(pile.press)]]), dent: { depth: .014, width: .045 } };
  },
};
