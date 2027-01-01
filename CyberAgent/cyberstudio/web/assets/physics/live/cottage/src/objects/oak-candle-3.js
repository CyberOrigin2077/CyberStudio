// 高木烛台: turned oak like oak-candle-1, whose wood and wax it shares.
import { pinchAt, wrapAt } from '../grips.js';
import { solid } from '../kit/candle.js';
import { burnt, oiled } from './oak-candle-1.js';

export default {
  key: 'oak-candle-3', name: '高木烛台', url: 'assets/objects/oak-candle-3.glb',
  tips: {
    hold: '握住细长的束腰，像举着火把一样提起来',
    pinch: '捏住蜡烛从签子上拔下来，或者捏着托盘边整件拎起来',
    touch: '从鼓肚一路摸到细腰，棱槽越收越密',
  },
  mass: 0.75, scale: 0.2, snap: .04,
  view: { yaw: -.36, pitch: .37, dist: 1.34, target: [0, .182, 0] },
  lifted: { yaw: -.36, pitch: .22, dist: 1.46, target: [0, .225, 0] },
  body: { com: [0, .16, 0], bounce: .1, steady: true },
  collide: solid,
  grips: [
    wrapAt({ at: [0, .104, 0], axis: [-.2, .98, 0], palm: [-.35, 0, .94], radius: .014, thumb: [-70, -40, -20, -8, 4], lift: .06, hz: 5 }),
    pinchAt({ at: [0, .345, -.003], axis: [1, 0, .3], dir: [-.3, -.45, 1], width: .058, tripod: true, part: 'Candle', mass: .14, lift: .065,
      lifted: { yaw: -.36, pitch: .34, dist: 1.5, target: [0, .206, 0] },
      tip: '捏住蜡烛往上一拔，烛台留在原地，露出盘里的签子' }),
    pinchAt({
      at: [.0595, .312, .008], axis: [0, -1, 0], dir: [-1, 0, 0], width: .009, tripod: true, lift: .06, hz: 2, damp: .35,
      pivot: [.059, .311, 0], hinge: { axis: [0, 0, 1], free: .7, drag: 1.6 },
      tip: '捏着托盘边把整件提起来，它会斜斜地挂在手指上',
    }),
  ],
  finish: oiled,
  build: burnt([-84, 38]),
};
