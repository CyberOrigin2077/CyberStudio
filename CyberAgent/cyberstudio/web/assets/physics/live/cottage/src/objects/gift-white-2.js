// 白礼盒 2: 19 cm wide, white fleece and a red bow tied tight; one long tail falls over the front.
import { gift, hookAt, loopAt } from '../kit/gift.js';

export default gift({
  key: 'gift-white-2', name: '白礼盒 2', paper: 'fleece', ribbon: 'satin',
  tips: {
    hold: '两根手指勾住勒进绒毛里的缎带，把盒子拎起来',
    pinch: '食指从后面伸进右边的带圈，拇指在上面一压，整个盒子就提起来了',
    touch: '丝带在绒布上勒出了一道沟，顺着沟边摸摸看',
  },
  scale: .18,
  view: { yaw: -.28, pitch: .31, dist: .8, target: [0, .086, 0] },
  lifted: { yaw: .3, pitch: .16, dist: 1.04, target: [0, .19, 0] },
  body: { com: [0, .05, 0] },
  grips: [
    hookAt({ lid: .1205, edge: .0847, at: .060, fingers: 2, lift: .134, hz: 1.3, damp: .4 }),
    loopAt({ strip: 'Loop_R', row: 14, at: [.0362, .1604, -.0216], axis: [-.58, -.75, .22], dir: [.36, 0, .93], hang: .053, lift: .113, hz: .7, damp: .3 }),
  ],
});
