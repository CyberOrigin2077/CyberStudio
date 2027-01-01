// 酒红菱格礼盒: 21.5 cm wide, burgundy with a cream trellis, a full white satin bow of six loops.
import { gift, pairAt, sweepAt } from '../kit/gift.js';

export default gift({
  key: 'gift-burgundy', name: '酒红菱格礼盒', paper: 'gloss', ribbon: 'cream',
  tips: {
    hold: '手指从左边插进白色带圈中间，拢住蝴蝶结把盒子提起来',
    pinch: '两根手指捏住最上面的两个带圈，下面几圈还是蓬着的',
    touch: '按住层层叠叠的白缎带，几个带圈会一起塌下去再弹起来',
  },
  scale: .2,
  view: { yaw: .24, pitch: .31, dist: .93, target: [0, .103, 0] },
  lifted: { yaw: .3, pitch: .16, dist: 1.24, target: [0, .225, 0] },
  body: { com: [0, .069, 0] },
  grips: [
    sweepAt({ at: [0, .196, -.012], from: 15, up: 18, fold: [40, 62], thick: .015, lift: .13, hz: 1.2, damp: .4 }),
    pairAt({ strips: ['Loop_BL2', 'Loop_BR2'], row: 7, at: [0, .2125, -.018], from: -12, lift: .13, hz: .7, damp: .3 }),
  ],
});
