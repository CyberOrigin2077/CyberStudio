// 小天使: a small praying angel with a wreath of roses, cast in fine plaster and rubbed almost as smooth as unglazed porcelain.
import { pinchAt, wrapAt } from '../grips.js';
import { cast, curl, fromItsSide } from './bust.js';

const unit = (...a) => a.map(x => x / Math.hypot(...a));       // a hinge axis must be exactly one long
const THROUGH = unit(-.6099, -.0459, .6047);                   // through the tip of the wing, from the thumb to the index finger

export default {
  key: 'angel', name: '小天使', url: 'assets/objects/angel.glb',
  tips: {
    hold: '从身后握住裙子，把小天使拿起来',
    pinch: '捏住一只翅膀的尖，她会挂在指尖上晃',
    touch: '轻轻摸过花环、羽毛和裙褶',
  },
  mass: .42, scale: .12, snap: .035,
  view: { yaw: .06, pitch: .1, dist: .8, target: [0, .1, 0] },
  lifted: { yaw: .08, pitch: .08, dist: .88, target: [0, .135, 0] },
  thumb: { yaw: .1, pitch: .12, room: 1.04 },
  body: { com: [-.0049, .1051, .0088], bounce: .08, upright: 14 },     // she lands askew when let go by a wing: any less and she falls on her face
  grips: [
    // From behind, round the skirt under her sleeves: palm on her back, face and praying hands left free.
    wrapAt({ at: [-.0026, .0699, .0117], axis: [-.4379, .9921, .1676], palm: [-.7248, -.2698, .5274], radius: .0279, wrist: [-17.9, -11.2], thumb: [-68.1, 5.9, -30, -8, 4], hz: 5, lift: .06, present: [0, 0, 0] }),
    // By the tip of a wing. She swings about the two fingertips; the hand leans back so that her face stays in sight.
    // With less damping she never came to rest at the edge of the picture, where the hand gives way to her swing.
    pinchAt({
      at: [-.0575, .1959, -.0419], axis: THROUGH, dir: [1.0656, -.3228, -.5274], width: .0147, wrist: [5.3, 7.6],
      others: { middle: curl(.92), ring: curl(.87), little: curl(.92) }, hz: 2.2, damp: .45, lift: .075, present: [-28, 0, 0],
      hinge: { axis: THROUGH, free: .6, drag: 1.2 }, lifted: { yaw: .08, pitch: .03, dist: .94, target: [0, .19, 0] },
      approach: [.65, -.43, .62],                                        // in line with the wing, so the thumb does not brush it
    }),
  ],
  stroke: { smooth: .06, tilt: 22, lean: [-.9, -.3, .1] },
  build({ root }) {
    return {
      hooks: cast(root, { tone: [.73, .71, .678], hollow: [.6, .565, .52], fresh: [.81, .795, .77], rough: .62, burnish: .2, pores: .1, grit: .02, sanding: .014, sway: .006 }),
      update: (dt, play) => fromItsSide(this.stroke, play),
    };
  },
};
