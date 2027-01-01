// 覆雪松树: a slim flocked tree of 1.61 m on a mound of snow, with a red bow low on one side.
import { pinchAt, wrapAt } from '../grips.js';
import { Pine, bark, satin } from '../kit/needles.js';
import { hook } from '../studio.js';
import { Flurry, Snow, dusted, heap } from './snow-tree-mini.js';

// Both edges of the ribbon are woven round a wire, and it is not quite flat. Comes after `satin`,
// which knows where on the ribbon a point lies: vWeave = (along, 1 - across), the rims at .025.
const hem = hook('snow-hem', s => {
  s.fragmentShader = s.fragmentShader.replace('#include <lights_physical_fragment>', `
    {
      float y = 1. - vWeave.y, off = .025 - abs(y), sharp = 1. - smoothstep(.0004, .0014, fwidth(y)), wire = clamp((off - .0012) / .0011, -1., 1.);
      normal = normalize(normal + across * (.10 * sin(y * 330. + 2.2 * sin(vWeave.x * 47.)) + sign(y) * wire * (1. - wire * wire) * 1.8 * sharp));
      diffuseColor.rgb *= 1. - .5 * sharp * exp(-pow((off - .0027) / .0005, 2.));
    }
    #include <lights_physical_fragment>`);
});

// What the hand feels; bow, balls and cones have plainer shapes for it in Blocks.
const SOLID = ['Trunk', 'Heap', 'Board', 'Blocks'];

export default {
  key: 'snow-tree-slim', name: '覆雪松树', url: 'assets/objects/snow-tree-slim.glb',
  tips: {
    hold: '手伸进枝叶握住上段树干，连着雪堆把整棵树提离地面',
    pinch: '捏住树梢，一人高的雪树直直吊在手下面，晃快了簌簌落雪',
    touch: '顺着一层层枝条往下抚，针叶弯下去又弹回来，抖落一点雪粉',
  },
  mass: 3.6, scale: .8, hz: .9, damp: .24, pull: 8, lift: .2, liftTime: .9,
  view: { yaw: .1, pitch: .11, dist: 2.15, target: [0, 1.30, 0] },
  lifted: { yaw: .1, pitch: .08, dist: 5.9, target: [0, .93, 0] },
  thumb: { yaw: .1, pitch: .1, room: 1.15 },
  // Its real balance point is nearer the mound, but play.js keeps this one in the picture, and what
  // the first view leaves out below is hauled up into it the moment the fingers close.
  body: { com: [0, .92, 0], steady: true, upright: 9, friction: .7, bounce: .08 },
  collide: m => m.name === 'Crown' || SOLID.includes(m.name),
  soft: { touch: -.02, press: -.04, grip: 0 },
  stroke: { smooth: .06, tilt: 13, lean: [.60, -.45, -.65] },           // the forearm comes from the side and never points at the viewer
  grips: [
    // The thumb is held wide: on its usual way it would brush through the trunk.
    wrapAt({ at: [0, 1.2745, 0], axis: [0, 1, 0], palm: [0, 0, 1], radius: .0108, hover: .13, wedge: .030, thumb: [-70, -30] }),
    pinchAt({ at: [0, 1.583, 0], axis: [.93, -.17, -.17], dir: [-.10, -1, .04], width: .0085, hz: .5, damp: .12, hover: .07, hinge: { axis: [0, 0, 1], free: 1, drag: .8 } }),
  ],
  finish(m) {
    if (m.name === 'Red') Object.assign(m, { clearcoat: .9, clearcoatRoughness: .03 }).userData.mirror = true;
    if (m.name === 'Ribbon') Object.assign(m, { sheen: .5, sheenRoughness: .35 }).sheenColor.setRGB(.5, .04, .04);
  },
  build(ctx) {
    const pine = new Pine(ctx, { snow: .8, solid: SOLID }), snow = new Snow(ctx, pine, 1.2), flurry = new Flurry(ctx, pine, snow.table), { loose, piles } = pine.extras, { nestle } = pine;
    return {
      loose: [...loose, flurry.mesh], piles: [...piles, snow], pine, flurry,
      hooks: pine.hooks({ Balls: nestle, Bow: [nestle, satin, hem], Cones: dusted, Trunk: bark({ dark: [.030, .019, .013], light: [.118, .092, .072], size: .9, open: .45 }), Heap: heap }),
      update(dt, play) {
        const busy = pine.update(dt, play);
        snow.meet(play);
        return flurry.update(dt, play, busy);
      },
    };
  },
};
