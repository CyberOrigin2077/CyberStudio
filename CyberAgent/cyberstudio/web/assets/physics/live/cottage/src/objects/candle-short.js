// 矮白烛台: the smaller of the two painted sticks. Paint, wax and flame are those of candle-tall.
import { pinchAt, wrapAt } from '../grips.js';
import { solid } from '../kit/candle.js';
import { burning, painted } from './candle-tall.js';

export default {
  key: 'candle-short', name: '矮白烛台', url: 'assets/objects/candle-short.glb',
  tips: {
    hold: '握住鼓起的柱身提起来，火苗往后倒，光跟着走',
    pinch: '捏住蜡烛从烛台上拔下来，或者捏着托盘边把整件提起来',
    touch: '顺着棱槽一道道滑下来，指尖盖住烛芯火就灭，挪开又燃起来',
  },
  mass: .4, scale: .12, snap: .04,
  view: { yaw: -.28, pitch: .32, dist: .82, target: [0, .105, 0] },
  lifted: { yaw: -.28, pitch: .26, dist: .92, target: [0, .145, 0] },
  body: { com: [0, .07, 0], bounce: .08, steady: true },
  collide: solid,
  grips: [
    wrapAt({ at: [0, .072, 0], axis: [-.2, .98, 0], palm: [-.35, 0, .94], radius: .027, thumb: [-70, -40, -20, -8, 4], lift: .06, hz: 6.5 }),
    pinchAt({ at: [0, .175, 0], axis: [1, 0, 0], dir: [0, 0, 1], width: .042, tripod: true, part: 'Candle', mass: .08, lift: .055,
      lifted: { yaw: -.28, pitch: .3, dist: .98, target: [0, .13, 0] },
      tip: '捏住蜡烛往上一拔，烛台留在原地，露出盘里的签子' }),
    pinchAt({
      at: [.045, .142, .008], axis: [0, -1, 0], dir: [-1, 0, 0], width: .014, tripod: true, lift: .06, hz: 2.4, damp: .35,
      pivot: [.0365, .144, 0], hinge: { axis: [0, 0, 1], free: .7, drag: 1.6 },
      tip: '捏着托盘边把整件提起来，它会斜斜地挂在手指上',
    }),
  ],
  finish: painted,
  build: burning([.0383, .0095]),
};
