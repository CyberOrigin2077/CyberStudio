// 墨绿绿带礼盒: 25 cm wide and flat, dark green with cream firs, dark green velvet ribbon.
import { gift, hookAt, tailAt } from '../kit/gift.js';

export default gift({
  key: 'gift-forest', name: '墨绿绿带礼盒', paper: 'gloss', ribbon: 'velvet',
  tips: {
    hold: '三根手指从丝绒带底下勾进去，稳稳地拎起盒子',
    pinch: '从背后捏住左边那根丝带尾巴，把盒子提到半空',
    touch: '丝绒带几乎不反光，换个角度看，颜色会一片深一片浅',
  },
  scale: .19,
  view: { yaw: -.32, pitch: .31, dist: .87, target: [0, .085, 0] },
  lifted: { yaw: -.3, pitch: .16, dist: 1.19, target: [0, .21, 0] },
  body: { com: [0, .06, 0] },
  grips: [
    hookAt({ lid: .1286, edge: .1225, at: -.076, lift: .173, hz: 1.2, damp: .4 }),
    tailAt({ strip: 'Tail_L', row: 13, at: [-.037, .147, .044], from: 40, hang: .055, lift: .18, hz: .7, damp: .3 }),
  ],
});
