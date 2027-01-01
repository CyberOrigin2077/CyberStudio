// 牛皮纸黑带礼盒: 24 cm wide, brown paper stamped with pines, black grosgrain in a flat tailored bow.
import { gift, pluckAt, sweepAt } from '../kit/gift.js';

export default gift({
  key: 'gift-kraft-black', name: '牛皮纸黑带礼盒', paper: 'kraft', ribbon: 'grosgrain',
  tips: {
    hold: '指尖从左后方扣住绳结往上提，两边的大带圈还张着',
    pinch: '揪住右边的黑色织带，盒子会歪向另一头',
    touch: '牛皮纸粗粗的，拉近能看清纸里的纤维和织带上的横纹',
  },
  scale: .22,
  view: { yaw: -.32, pitch: .31, dist: .96, target: [0, .103, 0] },
  lifted: { yaw: -.3, pitch: .16, dist: 1.35, target: [0, .235, 0] },
  body: { com: [0, .075, 0] },
  grips: [
    sweepAt({ at: [0, .214, .002], from: 58, fold: null, thick: .009, lift: .14, hz: 1.2, damp: .4 }),
    pluckAt({ lid: .1941, at: .094, from: 60, lift: .15, hz: .7, damp: .3 }),
  ],
});
