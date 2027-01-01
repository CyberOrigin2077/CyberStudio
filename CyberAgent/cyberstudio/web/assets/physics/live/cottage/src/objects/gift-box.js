// 可开合礼盒: the red gift box of the F501 recording, 19.6 x 16.3 cm, with a lid that comes off, lies where it is put down and
// goes on again. One hand does it all, so the box is held at one side: four fingers under it and the thumb on the lid, or,
// open, by its wall.
import * as T from '../../vendor/three/three.module.js';
import { Contact } from '../contact.js';
import { bvhOf } from '../bvh.js';
import { pinchAt, pose } from '../grips.js';
import { Bow, pairAt } from '../kit/gift.js';
import { gauze, lining, suede } from '../kit/rigid-box.js';

const { damp, lerp, smoothstep } = T.MathUtils;

/** Both parts into the frame of the closed box, whatever origins their nodes have. */
function level(root) {
  root.updateMatrixWorld(true);
  const inv = root.matrixWorld.clone().invert(), m = new T.Matrix4();
  root.traverse(o => { if (o.isMesh) o.geometry.applyMatrix4(m.multiplyMatrices(inv, o.matrixWorld)); });
  root.traverse(o => { if (o !== root) { o.position.set(0, 0, 0); o.quaternion.identity(); o.scale.set(1, 1, 1); } });
  root.updateMatrixWorld(true);
}

const TIPS = {
  on: { hold: '四指托住盒底，拇指压着盖子，整盒端起来', pinch: '捏住蝴蝶结或右边的盖沿，把盖子单独提起来', touch: '顺着红纸和缎带摸，按住蝴蝶结会塌下去' },
  off: { hold: '抓住盒壁搬动盒身，或抓住盖沿单独提起盒盖。', pinch: '捏住蝴蝶结，把盖子拿回盒口上方', touch: '手指伸进盒里，盒壁和盒底都摸得到' },
};
const IN_HAND = { away: '移到旁边松手，盖子就放在那里', back: '拿到盒口上方，对准了松手就合上', over: '对准盒口了，松手就合上' };
// The view while everything is together, and with the lid beside the box.
const SHUT = { yaw: -.2, pitch: .54, dist: .84, target: [0, .05, 0] }, OPEN = { yaw: -.1, pitch: .82, dist: 1.06, target: [0, .085, -.01] };
const OPENING = 3.2;                             // how fast it goes over from one to the other, 1/s

/** The play as the cloth of the bow sees it: in the frame of the lid, and as if nobody held anything unless the hand has the bow. */
function beside(play) {
  const { item, hand } = play, { loose } = item, contact = new Contact(hand, loose.surface.bvh), world = new T.Matrix4(), palm = new T.Matrix4(), homes = new Map();
  const mine = () => play.grip?.g.gather ? play.grip.g : null;
  // The grip as it is written down below, before it is carried to where the lid lies.
  const home = g => homes.get(g) ?? homes.set(g, { ...g, gather: { ...g.gather, ...loose.grips.find(o => o.g === g).gather } }).get(g);
  return {
    hand, item: { contact, spec: item.spec, get bvh() { return loose.surface.bvh; }, set bvh(b) { loose.surface.bvh = b; } },
    get world() { return world.copy(play.part ? play.part === loose.part ? play.world : play.stood : play.world).multiply(loose.rel); },
    get mode() { return play.mode; }, get t() { return play.t; }, get held() { return play.held; }, get palm() { return play.palm; }, get tug() { return play.tug; }, get depth() { return play.depth; },
    get state() { return !mine() ? 'free' : play.state === 'lay' ? 'hold' : play.state; },
    get grip() { const g = mine(); const { lifted } = play.grip ?? {}; return g && { g: home(g), lifted: lifted && { palm: palm.copy(loose.back).multiply(lifted.palm) } }; },
  };
}

export default {
  key: 'gift-box', name: '可开合礼盒', url: 'assets/objects/gift-box.glb', thumb: { yaw: -.5, pitch: .62, room: 1.12 },
  tips: { ...TIPS.on },
  enTips: {
    hold:'Support the base with four fingers and steady the lid with your thumb.',
    pinch:'Drag the bow or the right edge of the lid to one side. Release to set it down. Move it back over the box to close it.',
    touch:'Trace the ribbon or move inside the open box to feel its walls and base.'
  },
  entries: { box: { mode: 'hold', grip: 0 }, lid: { mode: 'pinch', grip: 3 } },      // where the hand waits for somebody who comes for the box, or for the lid
  mass: .21, scale: .16, snap: .04, liftTime: .8,
  view: { ...SHUT, target: [...SHUT.target] },
  body: { com: [0, .042, 0], bounce: .1 },
  collide: m => !m.userData.lattice,
  soft: { touch: .0002, press: -.0009, grip: -.0004 },
  loose: {
    part: 'lid', reach: [.05, .062], body: { com: [0, .031, 0] },
    rest: { half: [.0979, .0816], low: 0, top: .0729 }, own: { half: [.1014, .0846], low: .0525, top: .1035 },
  },
  grips: [
    {
      mode: 'hold', when: 'on', at: [.1, .036, -.02], pivot: [.084, .036, -.012], approach: [-1, -.08, 0], hover: .075, lift: .085, hz: 3.2, damp: .6, present: [9, -7, 1],
      palm: { pos: [.1863, .0941, -.026], fingers: [-.434, -.897, .089], palm: [-.9, .426, -.097] },
      start: pose({ thumb: [-88, -16, -60, -15, 8], index: [4, 9, 30, -12], middle: [2, 7, 34, -14], ring: [4, 4, 32, -12], little: [6, -3, 14, -6] }),
      goal: pose({ thumb: [-88, -16, 0, -15, -60], index: [-48, 9, 44, -34], middle: [-50, 7, 48, -38], ring: [-48, 4, 46, -34], little: [-46, -3, 30, -28] }),
      resting: pose({ index: [-55, 16, 99, -42], middle: [-58, 8, 99, -31], ring: [-52, 7, 99, -58], little: [-9, 7, 68, -57] }),
    },
    {
      mode: 'hold', when: 'off', at: [.0965, .062, .004], approach: [-.3, -1, 0], hover: .06, lift: .08, hz: 2.6, damp: .6, present: [9, -8, 0],
      palm: { pos: [.141, .160, -.062], fingers: [-.2, -.85, .48], palm: [-.97, .23, 0] },
      start: pose({ thumb: [-90, 2, -40, -8, 12], index: [8, 3, 8, -2], middle: [8, 0, 8, -2], ring: [8, -3, 8, -2], little: [8, -6, 8, -2] }),
      goal: pose({ thumb: [-90, 2, 50, -8, -50], index: [-50, 3, 40, -16], middle: [-50, 0, 40, -16], ring: [-50, -3, 40, -16], little: [-50, -6, 40, -16] }),
    },
    // The lid by itself, lifted at its back edge like a tray: the fingers slip under the rim as it rises.
    {
      mode: 'hold', when: 'off', part: 'lid', mass: .07, at: [.026, .068, -.083], pivot: [.026, .066, -.072], approach: [0, -.22, 1], hover: .07, lift: .06, hz: 3, damp: .6, present: [10, 0, 0],
      palm: { pos: [.033, .1409, -.1765], fingers: [-.008, -.844, .536], palm: [-.232, .523, .82] },
      start: pose({ thumb: [-88, 6, -50, 6, 22], index: [10, 4, 46, -30], middle: [10, -2, 54, -20], ring: [8, -7, 34, -22], little: [0, -12, 1, -2] }),
      goal: pose({ thumb: [-88, 6, 30, 6, -20], index: [-36, 4, 90, -60], middle: [-42, -2, 96, -50], ring: [-44, -7, 76, -54], little: [-54, -12, 40, -36] }),
      resting: pose({ index: [-60, -10, 80, -57], middle: [-50, 8, 99, -12], ring: [-36, 0, 98, -12], little: [-22, -1, 63, -35] }),
    },
    // Both loops of the bow together, a little above the knot: the lid hangs from them.
    pairAt({ strips: ['Loop_L', 'Loop_R'], row: 9, at: [-.0372, .1035, -.0350], from: 98, up: 30, part: 'lid', mass: .07, hinge: null, hz: 2.2, damp: .55, lift: .06, hover: .045, present: [8, 0, 0] }),
    pinchAt({ at: [.0995, .0641, .022], axis: [0, -1, 0], dir: [-1, 0, -.12], width: .023, tripod: true, when: 'on', part: 'lid', mass: .07, hz: 3, damp: .6, lift: .05, present: [8, 0, 0] }),
    // The back wall, thumb outside: so the arm leaves the open box in view.
    pinchAt({ at: [.012, .058, -.0803], axis: [0, -.42, .9], dir: [0, -.9, -.42], width: .0028, tripod: true, when: 'off', hz: 2.4, damp: .6, lift: .08, present: [6, -6, 0] }),
  ],
  stroke: { smooth: .012, tilt: 18 },
  build({ root, spec }) {
    level(root);
    const hooks = new Map(), lid = root.getObjectByName('lid'), own = new Set(), cloth = [];
    lid.traverse(o => { own.add(o); if (o.material?.name === 'Ribbon') cloth.push(o); });
    root.traverse(o => {
      if (!o.isMesh) return;
      const { name } = o.material;
      hooks.set(o, name === 'Red' ? suede(own.has(o) ? { half: [101.42, 84.58], edges: [75.44, 52.46] } : { half: [97.86, 81.58], edges: [72.88, 0] }) : name === 'Lining' ? lining : gauze(o.name === 'Bands' ? '.16, .004, .014' : null));
      if (name === 'Ribbon') o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };
    });
    // The bow is part of the lid for whoever wants to touch it; a hand that takes it goes through its rest shape, the cloth gives way.
    const bow = new Bow(lid, 1);
    let seen = null, k = 0, aside = new T.Vector3();
    Object.assign(spec.view, SHUT, { target: [...SHUT.target] });
    return {
      hooks,
      update(dt, play) {
        const { loose } = play.item;
        seen ??= beside(play);
        const moving = bow.update(dt, seen);
        // The camera takes in the lid as well once it is off the box.
        const off = !loose.on || play.part && play.state === 'hold', to = off ? 1 : 0, was = k;
        k = Math.abs(to - k) < .002 ? to : damp(k, to, OPENING, dt);
        const mid = new T.Vector3().setFromMatrixPosition(seen.world).sub(new T.Vector3().setFromMatrixPosition(play.part ? play.stood : play.world));
        aside.lerp(mid.setY(0), 1 - Math.exp(-dt * 4));
        const far = Math.max(0, aside.length() - .2), a = spec.view;
        a.yaw = lerp(SHUT.yaw, OPEN.yaw, k); a.pitch = lerp(SHUT.pitch, OPEN.pitch, k); a.dist = lerp(SHUT.dist, OPEN.dist + 1.5 * far, k);
        for (let i = 0; i < 3; i++) a.target[i] = lerp(SHUT.target[i], OPEN.target[i] + .5 * aside.getComponent(i), k);
        Object.assign(spec.tips, loose.on ? TIPS.on : TIPS.off);
        if (play.part && play.state === 'hold') spec.tips[play.mode] = IN_HAND[loose.over && !loose.round ? 'over' : loose.on ? 'away' : 'back'];
        return moving || Math.abs(k - was) > 1e-4;
      },
    };
  },
  finish(m) {
    if (m.name === 'Red') Object.assign(m, { sheen: .22, sheenRoughness: .5, sheenColor: new T.Color(.42, .03, .06), specularIntensity: .32 });
    if (m.name === 'Lining') { m.specularIntensity = .6; m.defines.SHADOW_TAPS = 16; }      // white shows the grain of soft shadows most
    if (m.name === 'Ribbon') { m.map.anisotropy = m.normalMap.anisotropy = 8; Object.assign(m, { sheen: .5, sheenRoughness: .4, sheenColor: new T.Color(.5, .44, .38) }); }
  },
};
