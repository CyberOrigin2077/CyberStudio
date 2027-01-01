// 格纹红带礼盒: 18.5 cm wide, cream check and a neat round red bow.
import { gift, sweepAt, tailAt } from '../kit/gift.js';

export default gift({
  key: 'gift-plaid-red', name: '格纹红带礼盒', paper: 'matt', ribbon: 'satin',
  tips: {
    hold: '从右边握住蝴蝶结往上提，几个带圈会一起收拢',
    pinch: '捏住垂到盒子右侧的丝带尾巴，把盒子吊起来',
    touch: '摸过米色格子纸，在丝带上停一下，再去压圆圆的蝴蝶结',
  },
  scale: .18,
  view: { yaw: .42, pitch: .31, dist: .85, target: [0, .092, 0] },
  lifted: { yaw: .3, pitch: .16, dist: 1.12, target: [0, .21, 0] },
  body: { com: [0, .06, 0] },
  grips: [
    sweepAt({ at: [0, .173, -.008], from: 165, up: 15, lift: .12, hz: 1.4, damp: .4 }),
    tailAt({ strip: 'Tail_R', row: 14, at: [.073, .168, .026], from: 136, hang: .070, lift: .148, hz: .7, damp: .3 }),
  ],
});
