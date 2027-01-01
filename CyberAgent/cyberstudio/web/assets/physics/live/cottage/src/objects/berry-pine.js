// A dense dark pine of 81 cm with gold bows, red berries and a few cones.
import { pinchAt, wrapAt } from '../grips.js';
import { Pine, bark, satin } from '../kit/needles.js';

const STEM = [0, .515, 0], TIP = [0, .782, 0];

export default {
  key: 'berry-pine', name: '蝴蝶结松树', url: 'assets/objects/berry-pine.glb',
  tips: {
    hold: '手伸进枝叶里握住树干，把整棵树提起来，枝条顺着手背弹开',
    pinch: '两根手指捏住最上面的树梢，整棵树垂在手下面晃',
    touch: '从上往下拂过枝叶，针叶一层层弯下去，蝴蝶结和红果跟着颤',
  },
  mass: 1.4, scale: .42, hz: 1.1, damp: .28, lift: .15, liftTime: .8,
  view: { yaw: 0, pitch: .13, dist: 2.75, target: [0, .33, 0] },
  lifted: { yaw: 0, pitch: .10, dist: 3.3, target: [0, .46, 0] },
  thumb: { yaw: 0, pitch: .1, room: 1 },
  body: { com: [0, .30, 0], steady: true, friction: .7, bounce: .12 },
  collide: m => ['Trunk', 'Blocks', 'Crown'].includes(m.name),
  soft: { touch: -.02, press: -.035, grip: 0 },
  stroke: { smooth: .06, tilt: 14, lean: [.55, -.45, -.70] },           // the forearm stays off to the side and never points at the viewer
  grips: [
    wrapAt({ at: STEM, axis: [0, 1, 0], palm: [0, 0, 1], radius: .0125, approach: [1, 0, .1], hover: .16, wedge: .027 }),
    // From above, thumb in front, the forearm going up and back.
    pinchAt({ at: TIP, axis: [.74, -.34, .58], dir: [-.25, -.93, -.25], width: .007, hz: .5, damp: .2, hover: .06, hinge: { axis: [0, 0, 1], free: 1, drag: 1.4 } }),
  ],
  finish(m) {
    if (m.name === 'Berry') Object.assign(m, { clearcoat: .9, clearcoatRoughness: .06 });
  },
  build(ctx) {
    const pine = new Pine(ctx, { dark: [.0042, .0250, .0088], light: [.0130, .0680, .0205], tip: [.030, .100, .030], under: [.020, .062, .030], shine: .55, rise: -.05, focus: true, solid: ['Trunk', 'Blocks'] });
    const { nestle } = pine;
    return {
      ...pine.extras, pine,
      hooks: pine.hooks({ Bows: [nestle, satin], Berries: nestle, Trunk: bark({ size: .8, open: .4 }) }),
      update: (dt, play) => pine.update(dt, play),
    };
  },
};
