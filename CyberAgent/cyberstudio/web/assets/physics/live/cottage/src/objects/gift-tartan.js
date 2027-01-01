// 红格纹礼盒: the smallest, 17.5 cm wide, red tartan and a tight little bow that stands up.
import { gift, pluckAt, sweepAt } from '../kit/gift.js';

export default gift({
  key: 'gift-tartan', name: '红格纹礼盒', ribbon: 'satin',
  tips: {
    hold: '这一盒小，一把抓住蝴蝶结就能提走',
    pinch: '捏起左边的红缎带，格子盒会斜着挂下来',
    touch: '按一按竖着的带圈，它会被压扁，松手又站起来',
  },
  scale: .15,
  view: { yaw: -.3, pitch: .31, dist: .74, target: [0, .08, 0] },
  lifted: { yaw: -.3, pitch: .16, dist: .95, target: [0, .195, 0] },
  body: { com: [0, .051, 0] },
  grips: [
    sweepAt({ at: [0, .1325, -.006], from: 45, lift: .11, hz: 1.5, damp: .4 }),
    pluckAt({ lid: .111, at: -.052, from: 60, lift: .146, hz: .8, damp: .3 }),
  ],
});
