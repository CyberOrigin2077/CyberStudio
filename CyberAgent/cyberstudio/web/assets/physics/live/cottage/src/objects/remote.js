// 遥控器: the projector's remote. It stands on its tail with the keys to the viewer: lying flat, as in
// the scene, no hand could get its palm behind it, and the keys would hardly show.
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, pose } from '../grips.js';
import { hook } from '../studio.js';
import { gloss, guide, matt } from './phone.js';

const PRESS = .001;               // how far the key goes down

// A flat face standing upright mirrors nothing but the dim ground before it, and looks like slate.
// What makes it read as polished are the edges of lights gliding over it. So four tall strips stand
// to the left of the camera, a little askew, each with one soft side: whichever way the remote is put
// down, it catches one of them. They show in the coat alone; the rubber keys stay dark before them.
const strips = hook('remote-strips', s => {
  s.fragmentShader = s.fragmentShader.replace('#include <lights_fragment_maps>', `{
        vec3 r = inverseTransformDirection(reflect(-geometryViewDir, geometryClearcoatNormal), viewMatrix);
        float x = atan(r.x, r.z) / .28 + 1.7 * r.y + 4.59, on = fract(x);
        if (x > 0. && x < 4.) clearcoatRadiance += 2.4 * smoothstep(.3, 1., on) * (1. - smoothstep(.985 - fwidth(x), 1., on)) * (1. - smoothstep(.3, .6, abs(r.y)));
      }
      #include <lights_fragment_maps>`);
});

export default {
  key: 'remote', name: '遥控器', url: 'assets/objects/remote.glb',
  tips: {
    hold: '握在手里，拇指正好停在确认键上；继续按住，按键陷下去，指示灯亮起来',
    pinch: '捏住红外窗这一头拎起来，机身在指尖下轻轻地荡',
    touch: '指腹从光滑的外壳滑上橡胶按键，一颗一颗摸过去',
  },
  mass: .09, scale: .08, snap: .03, liftTime: .8,
  view: { yaw: .44, pitch: .13, dist: .5, target: [0, .055, 0] },
  body: { com: [0, .066, 0], bounce: .1, upright: 16, steady: true },
  grips: [
    // As one holds any remote: four fingers across the back, the thumb round the edge and flat on
    // the OK key. The hand slides in from the side with the remote between thumb and fingers.
    {
      mode: 'hold', at: [0, .07, 0], hover: .06, seat: .004, approach: [1, 0, 0], hz: 8, lift: .05, present: [-22, -6, -11],
      lifted: { yaw: -.1, pitch: .12, dist: .5, target: [0, .105, 0] },
      squeeze: { finger: 'thumb', depth: PRESS, after: .9 },
      palm: { pos: [-.1127, .108, -.0219], fingers: [.992, -.035, -.122], palm: [.06, -.722, .689] },
      start: pose({ thumb: [-88, 15, -49, -8, 12], index: [8, 4, 4, -2], middle: [6, 0, 4, -2], ring: [4, -3, 4, -2], little: [4, -7, 4, -2] }),
      goal: pose({ thumb: [-88, 15, -27, -8, -82], index: [-88, 3, 106, -78], middle: [-88, 0, 106, -78], ring: [-88, -2, 106, -78], little: [-88, -5, 106, -78] }),
    },
    // By the sides of the head, so that it hangs between the fingertips and the keys stay in view.
    pinchAt({
      at: [0, .135, 0], axis: [1, 0, 0], dir: [0, -1, 0], width: .045, tripod: true, hz: 2, damp: .35, lift: .055, hinge: { axis: [1, 0, 0], free: 1, drag: 1.2 },
      lifted: { yaw: .4, pitch: .12, dist: .66, target: [0, .13, 0] },
    }),
  ],
  stroke: { smooth: .008, tilt: 24, lean: [.93, -.3, .1] },          // from the side: it is so narrow that a hand from above would hide it
  build({ root }) {
    const hooks = new Map(), ok = root.getObjectByName('Ok'), lamp = root.getObjectByName('Lamp'), out = ok.position.z;
    root.traverse(o => {
      if (!o.isMesh) return;
      hooks.set(o, ['Key', 'Door'].includes(o.material.name) ? matt : [gloss, strips]);
      o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };        // narrow grooves need the real mesh for their shadows
    });
    let lit = 0, guided = false;
    return {
      hooks,
      update(dt, play) {
        if (!guided) { guided = true; guide(play.item.body, play, .02); }
        ok.position.z = out - PRESS * play.squeeze;
        const was = lit;
        lit += ((play.squeeze > .85 ? 1 : 0) - lit) * (1 - Math.exp(-dt * 30));
        if (lit < .01) lit = 0;
        lamp.material.emissiveIntensity = 26 * lit;
        return Math.abs(lit - was) > 1e-3;
      },
    };
  },
  finish(m) {
    // One polished surface: all it reflects comes from the coat, so that it stays deep black beside the rubber.
    if (['Shell', 'Gloss', 'Back', 'Window', 'Lamp'].includes(m.name)) { m.clearcoat = 1; m.clearcoatRoughness = .03; m.specularIntensity = 0; m.userData.mirror = true; }
    if (m.name === 'Lamp') m.emissive.setRGB(1, .07, .02);
    if (m.map) m.map.anisotropy = 16;
  },
};
