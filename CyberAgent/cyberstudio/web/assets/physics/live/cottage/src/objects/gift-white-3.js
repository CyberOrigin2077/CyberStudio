// 白礼盒 3: 22 cm wide, the tallest one in white fleece; two long red loops lie out over the lid.
import { gift, sweepAt, tailAt } from '../kit/gift.js';

export default gift({
  key: 'gift-white-3', name: '白礼盒 3', paper: 'fleece', ribbon: 'satin',
  tips: {
    hold: '从右边抓住蝴蝶结，两边的长带圈会跟着立起来',
    pinch: '捏住左边的丝带尾巴往上提，盒子就吊在两根手指下面',
    touch: '张开手抚过盒顶，短绒会留下手指走过的痕迹',
  },
  scale: .2,
  view: { yaw: -.3, pitch: .31, dist: .85, target: [0, .093, 0] },
  lifted: { yaw: -.3, pitch: .16, dist: 1.1, target: [0, .21, 0] },
  body: { com: [0, .065, 0] },
  grips: [
    sweepAt({ at: [0, .181, -.006], from: 150, up: 15, lift: .12, hz: 1.2, damp: .4 }),
    tailAt({ strip: 'Tail_L', row: 12, at: [-.030, .169, .026], from: 42, hang: .046, lift: .145, hz: .7, damp: .3 }),
  ],
});
