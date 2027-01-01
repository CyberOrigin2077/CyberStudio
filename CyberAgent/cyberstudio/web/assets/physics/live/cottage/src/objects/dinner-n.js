// 北侧餐盘: the same setting as dinner-s, taken from the other side.
import { pinchAt } from '../grips.js';
import { rimAt } from '../kit/porcelain.js';
import { CURLED, setting } from './dinner-s.js';

export default {
  ...setting(-1), key: 'dinner-n', name: '北侧餐盘',
  tips: { hold: '抓盘沿，单独端走瓷盘；抓餐垫的左边，整套一起端起来', pinch: '捏住刀柄拿起餐刀，看刀面上的拉丝', touch: '指尖划过盘沿的一圈小珠' },
  grips: [
    // Two fingers' breadth of rim, the thumb on the beads.
    rimAt({
      at: [.0985, .0235, -.0502], out: [.891, 0, -.454], palm: { pos: [.1287, .1337, -.0428], fingers: [.2936, -.9147, .2776], palm: [-.9535, -.3008, .0174] },
      hand: { wrist: [27.2, 14.3], thumb: [-86.5, -.1, -13.5, -12.8, 18.5], index: [-23.1, 6.7, 71.1, -14.7], middle: [-32, .6, 72.6, -13.9], ring: [-35.3, -7.5, 56.7, -22.6], little: [-35.8, -.4, 42.8, -5.3] },
      open: [-2, -2, 12], part: 'Plate', mass: .4, hz: 14, loose: 5, damp: .6, present: [15, 0, -3], lift: .11, lifted: { yaw: .1, pitch: .5, dist: .98, target: [.02, .05, 0] },
    }),
    rimAt({
      at: [-.183, .016, -.0203], out: [-.9947, 0, -.1024], palm: { pos: [-.1807, .1338, .022], fingers: [-.4234, -.8521, -.3077], palm: [.8485, -.492, .1949] },
      hand: { wrist: [39.2, -7], thumb: [-83.3, 8.2, -24.7, -3.9, -2.2], index: [-3.6, -.1, 74.2, -24.5], middle: [-17, 6.1, 82.1, -15.3], ring: [-15.7, -1.8, 80.9, -10.9], little: [-8, -3, 73.1, 0] },
      open: [9, 8, -6], hover: .03, mat: true, hz: 3, damp: .6, present: [6, 0, 2], lift: .13, tip: '抓住餐垫的一边，像端托盘一样整套端起来',
    }),
    pinchAt({
      at: [.1453, .016, .0523], axis: [-.8829, -.2636, .3886], dir: [.1847, -.9558, -.2288], width: .0112, wrist: [28.3, -17.7], others: CURLED,
      part: 'Knife', mass: .09, hz: 14, loose: 4, damp: .6, present: [10, 58, 20], lift: .13, lifted: { yaw: .1, pitch: .46, dist: .94, target: [.05, .058, 0] },
    }),
  ],
};
