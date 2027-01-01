// 森林绿礼盒: 23.5 cm wide, dark green with cream firs, tied with red snowflake ribbon.
import { gift, hookAt, tailAt } from '../kit/gift.js';

export default gift({
  key: 'gift-green', name: '森林绿礼盒', paper: 'gloss', ribbon: 'satin',
  tips: {
    hold: '两根手指从丝带底下勾进去，把盒子像小包裹一样拎起来',
    pinch: '捏住搭在盒沿外的那根丝带尾巴往上提，盒子会荡到手指正下方',
    touch: '摸摸印着小杉树的包装纸，再按一下蝴蝶结，带圈会塌下去又弹回来',
  },
  scale: .17,
  view: { yaw: .32, pitch: .31, dist: .76, target: [0, .079, 0] },
  lifted: { yaw: .3, pitch: .16, dist: 1.06, target: [0, .2, 0] },
  body: { com: [0, .054, 0] },
  grips: [
    hookAt({ lid: .1094, edge: .1125, at: -.060, fingers: 2, lift: .158, hz: 1.4, damp: .4 }),
    tailAt({ strip: 'Tail_R', row: 16, at: [.038, .128, .068], from: 152, hang: .074, lift: .165, hz: .7, damp: .3 }),
  ],
});
