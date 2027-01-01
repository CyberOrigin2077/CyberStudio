// 中木烛台: turned oak like oak-candle-1, whose wood and wax it shares.
import { pinchAt, wrapAt } from '../grips.js';
import { solid } from '../kit/candle.js';
import { burnt, oiled } from './oak-candle-1.js';

export default {
  key: 'oak-candle-2', name: '中木烛台', url: 'assets/objects/oak-candle-2.glb',
  tips: {
    hold: '掌心包住鼓起的柱身，手指一根根落进棱槽',
    pinch: '捏住蜡烛从签子上拔下来，或者捏着托盘边整件拎起来',
    touch: '顺着鼓肚往下摸，到细腰手指会收拢',
  },
  mass: 0.6, scale: 0.16, snap: .04,
  view: { yaw: -.36, pitch: .3, dist: 1.1, target: [0, .148, 0] },
  lifted: { yaw: -.36, pitch: .24, dist: 1.2, target: [0, .19, 0] },
  body: { com: [0, .13, 0], bounce: .1, steady: true },
  collide: solid,
  grips: [
    wrapAt({ at: [0, .146, 0], axis: [-.3, .95, 0], palm: [-.35, 0, .94], radius: .037, thumb: [-60, -30, -20, -8, 4], lift: .06, hz: 5.5 }),
    pinchAt({ at: [0, .274, 0], axis: [1, 0, .3], dir: [-.3, -.45, 1], width: .05, tripod: true, part: 'Candle', mass: .1, lift: .06,
      lifted: { yaw: -.36, pitch: .29, dist: 1.24, target: [0, .17, 0] },
      tip: '捏住蜡烛往上一拔，烛台留在原地，露出盘里的签子' }),
    pinchAt({
      at: [.0545, .249, .008], axis: [0, -1, 0], dir: [-1, 0, 0], width: .009, tripod: true, lift: .06, hz: 2.2, damp: .35,
      pivot: [.054, .248, 0], hinge: { axis: [0, 0, 1], free: .7, drag: 1.6 },
      tip: '捏着托盘边把整件提起来，它会斜斜地挂在手指上',
    }),
  ],
  finish: oiled,
  build: burnt([58, 66]),
};
