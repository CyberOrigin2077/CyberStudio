// 点心盘: a scalloped dessert plate, 218 mm across, cream glaze over a ring of beads set in brown.
import { CREAM, SEPIA, glazed, keepUp, overPaper, ownShadows, porcelain, rimAt } from '../kit/porcelain.js';

export default {
  key: 'plate', name: '点心盘', url: 'assets/objects/plate.glb',
  tips: { hold: '四指托住盘底，拇指压住花边，端平了拿起来', pinch: '两指捏住花边，盘子立着提起来', touch: '指尖沿着盘沿滑，会一颗一颗数过那圈小珠' },
  mass: .4, scale: .11, snap: .03,
  view: { yaw: -.2, pitch: .57, dist: .54, target: [0, .008, .004] },
  lifted: { yaw: -.2, pitch: .4, dist: .82, target: [.01, .105, 0] }, liftTime: .65,
  body: { com: [0, .01, 0] }, stroke: { smooth: .015 },
  grips: [
    rimAt({
      at: [.0791, .0205, -.0713], out: [.7431, 0, -.6691], palm: { pos: [.0807, .1365, -.0728], fingers: [.4548, -.8892, .0498], palm: [-.8305, -.4033, .3843] },
      hand: { wrist: [36, 5.4], thumb: [-87.4, 18.5, 4.9, -19.5, 19.5], index: [-14.6, 1.8, 68.1, -27.3], middle: [-18.9, -2, 77.8, -23.7], ring: [-17.5, -7.8, 74.7, -21.5], little: [-15.7, -14, 58.7, -2.4] },
      open: [6, 6, 4], hz: 5, damp: .6, present: [15, 0, -3], lift: .1,
    }),
    // By the far edge, face to the viewer: it hangs from two fingertips and swings between them.
    rimAt({
      mode: 'pinch', at: [.017, .02, -.0965], out: [-.0447, 0, -.999], palm: { pos: [-.0094, .1087, -.1934], fingers: [.1094, -.9471, .3016], palm: [-.1019, .2911, .9512] },
      hand: { wrist: [32, 7.3], thumb: [-90, 2.1, -3.6, -10.6, -2.1], index: [-46.2, .2, 61.3, -4.4], middle: [-44, -2, 88, -44], ring: [-48, -4, 94, -50], little: [-46, -8, 98, -52] }, idle: ['middle', 'ring', 'little'],
      hz: 3, damp: .5, pull: 6, present: [62, 0, 0], hinge: { axis: [0, 1, 0], free: 1, drag: 1.5 }, lift: .22, lifted: { yaw: -.12, pitch: .2, dist: 1, target: [0, .16, 0] },
    }),
  ],
  finish: m => { glazed(m); },
  build({ root }) {
    ownShadows(root);
    const hooks = new Map();
    root.traverse(o => { if (o.isMesh) hooks.set(o, porcelain({ ...CREAM, paint: SEPIA })); });
    return { hooks, update(dt, play) { keepUp(play); overPaper(play); } };
  },
};
