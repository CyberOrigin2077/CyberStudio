// 圣诞靴: a red ceramic boot, 25 cm with the fir in its mouth. The branch of berries is a piece of its own.
import { bvhOf } from '../bvh.js';
import { pinchAt, wrapAt } from '../grips.js';
import { Pile } from '../fur.js';
import { Pine, bark } from '../kit/needles.js';
import { glazed, porcelain } from '../kit/porcelain.js';
import { adopt, hook } from '../studio.js';

const SPRAY = ['Stem', 'Cut', 'Berries', 'Crowns', 'Big', 'BigCap', 'Wire'];

// A red glaze is rich in lead and mirrors more than window glass. The kit dims softboxes for the sake of flat plates;
// on a body as round as this they are small, and tell china from rubber.
const lead = hook('boot-lead', s => {
  s.fragmentShader = s.fragmentShader.replace('1. + .11 * max(clearcoatRadiance', '1. + .02 * max(clearcoatRadiance')
    .replace('#include <lights_physical_fragment>', '#include <lights_physical_fragment>\nmaterial.clearcoatF0 = vec3(.05);');
});

// Needles across a softbox soften its image in a ball. A live frame takes few samples and would break it into dots, so
// four pixels share theirs.
const calm = hook('boot-calm', s => {
  s.fragmentShader = s.fragmentShader.replace('#include <lights_fragment_maps>', `if (still < .5) {
      vec2 side = mod(floor(gl_FragCoord.xy), 2.) - .5, on = vec2(lit[ 0 ], lit[ 1 ]);
      on -= dFdx(on) * side.x; on -= dFdy(on) * side.y;
      on = smoothstep(0., .3, on); lit[ 0 ] = on.x; lit[ 1 ] = on.y;
    }
    #include <lights_fragment_maps>`);
});

// What stands close together hands light on: cotton from ball to ball, the shaft to the stems in it. Knowing only where
// light comes from, a frame would leave the gaps black.
const bounce = (key, light) => hook('boot-' + key, s => {
  s.fragmentShader = s.fragmentShader.replace('#include <opaque_fragment>', `outgoingLight += ${light} * diffuseColor.rgb;\n#include <opaque_fragment>`);
});

export default {
  key: 'boot', name: '圣诞靴', url: 'assets/objects/boot.glb',
  tips: {
    hold: '整只手握住靴筒，连松枝带红果一起提起来',
    pinch: '两根手指捏住红果的枝子，把它从靴筒里抽出来',
    touch: '指尖顺着釉面滑过去，再拨一拨松枝和绒球',
  },
  mass: .7, scale: .2, body: { com: [-.050, .062, 0] }, stroke: { lean: [.5, -.75, .4] },
  view: { yaw: .32, pitch: .16, dist: .86, target: [.004, .108, 0] },
  lifted: { yaw: .42, pitch: .12, dist: .96, target: [.004, .150, 0] },
  grips: [
    // From behind, so that the fingers come round to the front between the lip and the instep.
    wrapAt({ at: [-.0681, .092, 0], axis: [-.6, 1, -.15], palm: [-.47, 0, .883], radius: .043, wrist: [0, -26], thumb: [-80], lift: .06 }),
    // Once it is out the wrist turns, and the foot of the branch comes clear of the fir.
    pinchAt({
      at: [-.033, .172, -.003], axis: [.5, -.5, -.7], dir: [.3, -1, 0], width: .005, part: SPRAY, mass: .05,
      lift: .11, hz: 3.4, damp: .4, present: [0, 0, 26], lifted: { yaw: .32, pitch: .12, dist: 1.25, target: [0, .165, 0] },
    }),
    // It lets go to the right: the branch comes down where a hand above the toe would still be.
    pinchAt({
      at: [.032, .026, 0], axis: [0, 0, 1], dir: [-.45, -.9, 0], approach: [-1, -.25, 0], width: .058, tripod: true, wrist: [20, 0],
      lift: .11, hz: 2, damp: .3, lifted: { yaw: .32, pitch: .12, dist: 1.02, target: [-.01, .175, 0] },
      tip: '三根手指捏住靴尖，整只靴子歪着吊起来',
    }),
  ],
  finish(m) {
    if (m.name === 'Glaze') glazed(m);
    if (m.name === 'Lacquer') Object.assign(m, { clearcoat: 1, clearcoatRoughness: .04 }).userData.mirror = true;
    if (m.name === 'Gold') m.userData.mirror = true;
    if (m.name === 'Berry') Object.assign(m, { clearcoat: .9, clearcoatRoughness: .09 });
  },
  build(ctx) {
    const { root } = ctx, pine = new Pine(ctx, {
      dark: [.0105, .0360, .0090], light: [.0340, .0940, .0190], tip: [.066, .130, .026], wood: [[.075, .048, .030], [.100, .078, .040]],
      comb: [-1.9, 3.8, 1.2, .7], shine: .5,
    });
    // Fingers close on the real things, but stroke fir and berries by their outline and push through what is inside.
    const only = names => bvhOf(root, m => names.includes(m.name));
    pine.shape = { grip: only(['Boot', 'Small', 'Cotton', 'Stem', 'Berries', 'Big']), touch: only(['Boot', 'Small', 'Big', 'Cotton', 'Crown']) };

    const cotton = root.getObjectByName('Cotton'), wool = new Pile(cotton, {
      count: 48000, length: .0068, width: .0011, lean: .2, unruly: 6.3, root: [.68, .66, .625], tip: [.83, .815, .78], shade: .7, chunks: 5, map: 256,
    });
    adopt(wool.material, hook('boot-pile', wool.material.onBeforeCompile), bounce('cotton', '.09 * still'));
    wool.group.removeFromParent();               // play.js takes every mesh for a part of the rigid body, and a strand's own is a metre long

    const glaze = porcelain({
      pooled: [.15, .001, .002], worn: [.64, .055, .022], clay: [.66, .58, .48], warm: [1, .3, .2], shine: [0, 1], wave: .3,
      // Looking down out of a crease one meets the next fold, not the paper.
      beside: { glsl: 'open *= 1. - smoothstep(.98, .78, sky) * smoothstep(.15, -.3, away.y);' },
    });
    const wood = bark({ dark: [.030, .017, .010], light: [.115, .082, .050], size: .25, open: 1 });
    // The deeper in the shaft, the darker their vertices and the redder what little light they get.
    const stubs = [
      bark({ dark: [.068, .044, .028], light: [.118, .090, .054], size: .16, open: .8 }), bounce('stems', 'vec3(1.1, .12, .07) * (.8 - vColor.r)'),
    ];

    // Pine takes everything for one piece. While the branch is out, the fir (all of it left of x = -45 mm) stays with
    // the boot and at rest, and the hand leaves the branch's own arms alone: they are no longer where the boot would
    // have them.
    const { limbs } = pine, { rate, swing } = limbs, rates = rate.slice(), arms = pine.names.fir[0];
    let out = false;
    limbs.swing = (dt, force, hush) => {
      swing.call(limbs, dt, out ? (x, y, z, f) => x < -.045 ? f.set(0, 0, 0) : force(x, y, z, f) : force, hush);
      if (out) rate.fill(0, 0, arms);
    };
    return {
      loose: pine.extras.loose, piles: [...pine.extras.piles, wool], pine,
      hooks: pine.hooks({ Boot: [glaze, lead, calm], Small: calm, Big: calm, Berries: calm, Stem: wood, Crowns: wood, Stubs: stubs }),
      update(dt, play) {
        if (!wool.group.parent) cotton.add(wool.group);
        out = !!play.part;
        const busy = pine.update(dt, out ? Object.create(play, { world: { value: play.stood } }) : play);
        rate.set(rates);
        return busy;
      },
    };
  },
};
