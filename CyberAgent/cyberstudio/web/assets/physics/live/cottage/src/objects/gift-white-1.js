// 白礼盒 1: 21 cm wide, white fleece with a broad red ribbon and a full, open bow.
import { gift, pairAt, sweepAt } from '../kit/gift.js';

export default gift({
  key: 'gift-white-1', name: '白礼盒 1', paper: 'fleece', ribbon: 'satin',
  tips: {
    hold: '从右后方握住蝴蝶结，把毛茸茸的大盒子提起来',
    pinch: '两根手指把后面两个带圈捏到一起，盒子就吊在下面',
    touch: '在白绒上划一道，绒毛会顺着手指倒下，过一会儿才立起来',
  },
  scale: .2,
  view: { yaw: .34, pitch: .31, dist: .86, target: [0, .088, 0] },
  lifted: { yaw: .3, pitch: .16, dist: 1.13, target: [0, .212, 0] },
  body: { com: [0, .06, 0] },
  grips: [
    sweepAt({ at: [0, .172, -.008], from: 112, up: 10, lift: .12, hz: 1.2, damp: .4 }),
    pairAt({ strips: ['Loop_BL', 'Loop_BR'], row: 8, at: [.009, .186, -.024], from: 0, lift: .13, hz: .7, damp: .3 }),
  ],
});
