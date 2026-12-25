// Long lighter: the same one as in the scene, from the detailed F501 model.
// Object frame: +X to the flame, -Y to the trigger, Z across. The hold is the grasp the
// F501 simulation used, re-closed on the real surface.
import * as T from '/assets/salon/three.js';
import { pinchAt, pose } from '../grips.js';
import { Flame } from '../flame.js';

export default {
  key: 'lighter', name: 'Long lighter', thumb: { yaw: .1, pitch: .75, room: 1.02 }, url: 'assets/objects/lighter.glb',
  tips: { hold: 'Grips the handle with the index finger in the guard. Keep holding and it pulls the trigger.', pinch: 'Pinches the metal tube. The handle swings down on its own.', touch: 'Slides along the finger grooves of the handle.' },
  mass: .09, scale: .16, snap: .03,
  present: [0, -14, 14],
  view: { yaw: .16, pitch: .2, dist: .72, target: [0, .06, 0] },
  lifted: { yaw: .1, pitch: .12, dist: .7, target: [0, .1, 0] },
  rest: { euler: [0, 0, 6] },
  collide: m => !['Seam', 'Black', 'Fuel'].includes(m.material.name),
  body: { com: [-.045, -.004, 0], upright: 9 },
  grips: [
    {
      mode: 'hold', at: [-.085, .004, 0], pivot: [-.085, -.004, 0], hover: .06, lift: .055, hz: 9,
      squeeze: { finger: 'index', depth: .005, after: .95 },
      palm: { pos: [-.1232, .0757, .0492], fingers: [.249, -.553, -.795], palm: [.333, -.721, .607] },
      approach: [0, -1, .1],
      start: pose({ wrist: [2, -24], thumb: [-60, 0, -30, -8, 10], index: [-32, -20, 6, -8], middle: [-26, 9, 26, -16], ring: [-14, 13, 34, -20], little: [-12, 0, 38, -22] }),
      goal: pose({ wrist: [2, -24], thumb: [-60, 12, 30, -10, -40], index: [-54, -22, 50, -34], middle: [-72, 10, 96, -80], ring: [-60, 14, 104, -80], little: [-54, 0, 108, -82] }),
    },
    // Held by the tube, the heavy handle swings down round the fingertips.
    pinchAt({ at: [.068, .0012, 0], axis: [0, -.62, .78], dir: [-.3, -.78, -.62], width: .009, wrist: [0, 0], hz: 2.2, damp: .35, lift: .2, lifted: { yaw: .1, pitch: .08, dist: 1.04, target: [.02, .185, 0] }, present: [0, -10, 0], hinge: { axis: [0, 0, 1], free: 1, drag: 1.5 } }),
  ],
  stroke: { smooth: .012, tilt: 24 },
  build({ root, studio }) {
    const flame = new Flame({ height: .034, width: .011, power: .045 }), trigger = root.getObjectByName('Trigger'), x0 = trigger.position.x, at = new T.Vector3();
    return {
      loose: [flame.mesh],
      update(dt, play) {
        trigger.position.x = x0 - .005 * play.squeeze;
        return flame.update(dt, at.set(.1365, -.0006, 0).applyMatrix4(play.world), play.squeeze > .85, studio);
      },
    };
  },
  finish(m) {
    if (m.name === 'Yellow') { m.clearcoat = .25; m.clearcoatRoughness = .3; m.color.setRGB(.86, .72, .085); }
    if (m.name === 'Ivory') m.color.setRGB(.8, .78, .72);
    if (m.name === 'Fuel') { m.clearcoat = 1; m.clearcoatRoughness = .06; }
    if (m.name === 'Steel') m.roughness = .2;
  },
};
