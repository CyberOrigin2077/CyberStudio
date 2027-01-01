// 牛皮纸红带礼盒: the biggest, 27.5 cm wide, brown paper stamped with pines, wide red satin in two loops.
import { gift, hookAt, loopAt } from '../kit/gift.js';

export default gift({
  key: 'gift-kraft-red', name: '牛皮纸红带礼盒', paper: 'kraft', ribbon: 'satin',
  tips: {
    hold: '三根手指勾住宽宽的红缎带，最大的一盒也能单手拎走',
    pinch: '食指穿过右边的大带圈，盒子就吊在下面慢慢晃',
    touch: '顺着牛皮纸的折痕摸到盒角，再按一按红色的大带圈',
  },
  scale: .25,
  view: { yaw: .36, pitch: .31, dist: 1.09, target: [0, .115, 0] },
  lifted: { yaw: .3, pitch: .16, dist: 1.47, target: [0, .24, 0] },
  body: { com: [0, .078, 0] },
  grips: [
    hookAt({ lid: .2048, edge: .135, at: .088, lift: .16, hz: 1.1, damp: .4 }),
    loopAt({ strip: 'Loop_R', at: [.0671, .2552, -.0058], axis: [-.45, -.87, .3], dir: [.05, .2, .95], hang: .088, lift: .171, hz: .6, damp: .3 }),
  ],
});
