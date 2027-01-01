// 礼盒: 23.5 cm wide, wrapped in snowflake paper and tied with gold ribbon. +Z faces the viewer.
import { pinchAt, pose } from '../grips.js';
import { gift } from '../kit/gift.js';

const LOOP = [-.0173, .1372, -.0182], ACROSS = [.92, 0, -.36];   // top of the back loop on the viewer's left

export default gift({
  key: 'gift', name: '礼盒', thumb: { yaw: .45, pitch: .45, room: 1 },
  tips: {
    hold: '整只手抓住蝴蝶结提起来，带圈会捏拢，底下的丝带绷紧，从盒面上撑起',
    pinch: '两根手指捏住一个带圈，捏出一道褶，整个礼盒歪着来回晃',
    touch: '顺着包装纸摸，滑过丝带会轻轻抬起；按住蝴蝶结，带圈会被压扁再弹回来',
  },
  scale: .17,
  view: { yaw: .32, pitch: .31, dist: .8, target: [0, .09, 0] },
  lifted: { yaw: .3, pitch: .16, dist: 1.02, target: [0, .2, 0] },
  body: { com: [0, .055, 0] },
  droop: .4,
  grips: [
    // The loops are swept together from both sides and held between the thumb and the other fingers.
    {
      mode: 'hold', at: [0, .131, -.008], hover: .032, lift: .1, hz: 1.4, damp: .4, hinge: { axis: [0, 0, 1], free: 1, drag: 2.6 }, approach: [0, -1, 0],
      palm: { pos: [-.0998, .1961, -.041], fingers: [.955, .036, .295], palm: [.071, -.991, -.109] },
      start: pose({ wrist: [0, -18], thumb: [-90, 3, -58, -14, 18], index: [-27, 8, 6, -3], middle: [-31, 3, 7, -4], ring: [-30, 1, 7, -4], little: [-26, -2, 8, -5] }),
      goal: pose({ wrist: [0, -18], thumb: [-90, 3, 0, -11, 24], index: [-37, 2.4, 56, -20], middle: [-43, -2, 60, -26], ring: [-42, 1, 59, -23], little: [-42, -.5, 60, -27] }),
      gather: { base: [0, .131, -.008], axis: [1, 0, 0], height: 0, stretch: .016 },
      bars: [[[0, .131, -.016], [0, .131, .010], .006]],     // as long as the gathered ribbon really is
    },
    // One loop folded into a pleat between thumb and forefinger; the box hangs from it.
    pinchAt({
      at: LOOP, axis: ACROSS, dir: [.05, -1, .12], width: .0045, wrist: [0, -18], hz: .6, damp: .3, lift: .1, hinge: { axis: [0, 0, 1], free: 1, drag: 1.3 },
      others: { middle: [-20, -2, 40, -20], ring: [-14, -4, 38, -18], little: [-8, -8, 36, -16] },
      gather: { base: LOOP, up: [.69, 0, .725], axis: [1, 0, 0], height: 0, stretch: .026 },
      nip: { strip: 'Loop_BL', row: 8, axis: ACROSS, slack: .029 },
      bars: [[[-.0158, .1369, -.0145], [-.0188, .1375, -.0219], .0024]],
    }),
  ],
});
