// 白礼盒 4: 17 cm wide, the smallest one in white fleece, with a small round red bow.
import { gift, pluckAt, sweepAt } from '../kit/gift.js';

export default gift({
  key: 'gift-white-4', name: '白礼盒 4', paper: 'fleece', ribbon: 'satin',
  tips: {
    hold: '指尖扣住蝴蝶结的根部提起来，带圈留在手的两边',
    pinch: '揪起盒面上的红缎带，小盒子会歪着挂在两根手指下面',
    touch: '按一按盒子侧面，绒布会陷下去一点，松手又鼓起来',
  },
  scale: .16,
  view: { yaw: -.34, pitch: .31, dist: .73, target: [0, .078, 0] },
  lifted: { yaw: -.3, pitch: .16, dist: .96, target: [0, .18, 0] },
  body: { com: [0, .05, 0] },
  grips: [
    sweepAt({ at: [0, .1295, 0], from: 60, fold: null, thick: .009, lift: .11, hz: 1.4, damp: .4 }),
    pluckAt({ lid: .1105, at: .057, from: 60, lift: .131, hz: .8, damp: .3 }),
  ],
});
