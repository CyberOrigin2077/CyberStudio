// CyberDex: joint rig, textile and metal finish, and the surface samples used for contact.
// The hand is a left hand. In the palm link's frame +X runs to the fingertips, +Y to the
// thumb and +Z out of the palm; lengths are metres and angles are degrees unless noted.
import * as T from '../vendor/three/three.module.js';
import { adopt, hook } from './studio.js';
import { coarsen, draw } from './coarse.js';
import { CUT, curlStrain, dexFinish, shadeDex, sleeve, textileMotion } from './finish.js';

const D = Math.PI / 180;
const LIVE = .0008, KNIT = .0006;                // metres: finest detail in moving pictures, and in the glove's ribbing
export const CHAINS = { thumb: [2, 3, 4, 5, 6], index: [7, 8, 9, 10], middle: [11, 12, 13, 14], ring: [15, 16, 17, 18], little: [19, 20, 21, 22] };
export const FINGERS = Object.keys(CHAINS);

// Joint angles J0..J22 in degrees, in the website rig's signs.
export const POSES = {
  open: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  // A relaxed hand is never flat.
  rest: [2, 1, -24, -2, 8, -3, -8, -13, 3, 17, -9, -15, 0, -20, -10, -17, 2, 23, -11, -18, -4, -24, -12],
  grip: [4, 2, -27, -3, 20, -7, -17, -26, 0, 42, -24, -31, 0, -49, -27, -35, 0, 53, -29, -39, -1, -55, -31],
  pinch: [2, 1, -31, -3, 27, -8, -23, -17, -12, 62, -41, -8, 0, -12, -6, -11, 0, 17, -9, -15, 0, -19, -11],
};

/** Curl every finger by its own amount: 0 straight, 1 fully closed. Returns J7..J22 style angles. */
export function curl(finger, a, spread = 0) {
  const s = finger === 'index' || finger === 'ring' ? 1 : -1;
  return [-a * 82, spread, s * a * 100, -a * 62];
}

export class Hand {
  constructor(gltf) {
    this.root = gltf.scene;
    this.root.matrixAutoUpdate = false;
    this.angles = new Float32Array(23);
    this.joints = [];
    this.root.traverse(o => {
      const { joint, axis } = o.userData;
      if (joint && axis) this.joints[+joint.slice(1)] = { node: o, axis: new T.Vector3(...axis).normalize(), q0: o.quaternion.clone(), at: o.position.clone() };
    });
    if (this.joints.length !== 23) throw new Error('Incomplete CyberDex rig');
    this.palm = this.joints[1].node;
    this.#finish();
    this.setAngles(POSES.open);
    this.#sample();
    this.#tuck();
    this.setAngles(POSES.rest);
    // The glove stretches with the thumb, so its shadow has to follow it more closely.
    for (const m of this.meshes) coarsen(m, m.isSkinnedMesh ? .0014 : .0022, m.isSkinnedMesh ? KNIT : LIVE);
  }

  /** Height of the lowest contact point for a palm pose in the world and joint angles. */
  lowest(palm, deg) {
    const m = new T.Matrix4();
    let y = Infinity;
    const look = (link, e) => { const p = this.points[link]; for (let i = 0; i < p.length; i += 6) y = Math.min(y, e[1] * p[i] + e[5] * p[i + 1] + e[9] * p[i + 2] + e[13]); };
    look(1, palm.elements);
    for (const f of FINGERS) this.chain(f, deg).forEach((l, k) => look(CHAINS[f][k], m.multiplyMatrices(palm, l).elements));
    return y;
  }

  /** How many metres of the hand one pixel covers, on the page and in a live frame. */
  detail(page, live) {
    this.far = page > (this.far ? .0009 : .001);
    this.close = live < LIVE * (this.close ? .38 : .34);
  }
  /** The lighter mesh while things move, unless one could see it; all of it for the still picture. */
  phase(still) {
    const part = this.far ? 'far' : still || this.close ? 'all' : 'live';
    if (part !== this.part) for (const m of this.meshes) draw(m, part);
    this.part = part;
  }

  #finish() {
    const grip = this.gripUniform = { value: 0 }, strain = this.strainUniform = { value: new T.Vector2() };
    const done = new Map();
    this.root.matrix.identity();
    this.root.updateMatrixWorld(true);
    const toPalm = this.palm.matrixWorld.clone().invert();
    this.meshes = [];
    this.root.traverse(o => {
      if (!o.isMesh) return;
      o.frustumCulled = false;
      o.castShadow = o.receiveShadow = true;
      o.renderOrder = -2;                        // nearest to the camera most of the time
      this.meshes.push(o);
      if (!done.has(o.material)) done.set(o.material, dexFinish(o.material));
      o.material = done.get(o.material);
      const deform = textileMotion(o, grip, strain);
      const arm = o.material.name === 'Graphite' && o.name.startsWith('P0');
      if (arm) { o.material = o.material.clone(); this.#cap(o, toPalm); }
      adopt(o.material, hook('dex', s => shadeDex(s, grip)), ...(deform ? [hook('knit', deform)] : []), ...(arm ? [hook('sleeve', sleeve(o, toPalm))] : []));
    });
  }

  // The forearm ends in a coupling: a recessed plate with a raised ring and a socket.
  #cap(mesh, toPalm) {
    const p = mesh.geometry.attributes.position, ix = mesh.geometry.index, m = toPalm.clone().multiply(mesh.matrixWorld), a = new T.Vector3(), b = new T.Vector3(), pts = [];
    for (let i = 0; i < ix.count; i += 3) for (let k = 0; k < 3; k++) {
      a.fromBufferAttribute(p, ix.getX(i + k)).applyMatrix4(m); b.fromBufferAttribute(p, ix.getX(i + (k + 1) % 3)).applyMatrix4(m);
      if ((a.x - CUT) * (b.x - CUT) < 0) pts.push(a.lerp(b, (CUT - a.x) / (b.x - a.x)).clone());
    }
    const box = new T.Box3().setFromPoints(pts), c = box.getCenter(new T.Vector3()), s = box.getSize(new T.Vector3());
    // Radius and height as shares of the forearm's own radius; the lathe's +Y points away from the hand.
    const line = [[.99, -.09], [.93, -.09], [.92, -.1], [.62, -.1], [.6, -.06], [.5, -.06], [.48, -.1], [.3, -.1], [.28, -.35], [0, -.35]].map(([r, h]) => new T.Vector2(r, h));
    const plate = new T.Mesh(new T.LatheGeometry(line, 72), adopt(new T.MeshPhysicalMaterial({ color: 0x2a2e30, roughness: .4, metalness: .7 })));
    plate.applyMatrix4(new T.Matrix4().makeBasis(new T.Vector3(0, s.y / 2, 0), new T.Vector3(-(s.y + s.z) / 4, 0, 0), new T.Vector3(0, 0, s.z / 2)).setPosition(CUT, c.y, c.z).premultiply(m.clone().invert()));
    plate.castShadow = plate.receiveShadow = true;
    mesh.add(plate);
  }

  setAngles(deg) {
    const q = new T.Quaternion();
    for (let i = 0; i < 23; i++) {
      this.angles[i] = deg[i];
      const j = this.joints[i];
      j.node.quaternion.copy(j.q0).multiply(q.setFromAxisAngle(j.axis, deg[i] * D));
    }
    curlStrain(this.angles, this.gripUniform, this.strainUniform);
  }

  /** Put the palm link at a world matrix; wrist joints decide where the forearm goes. */
  place(palm) {
    const m = new T.Matrix4(), chain = [];
    for (let o = this.palm; o !== this.root; o = o.parent) chain.push(o);
    for (const o of chain.reverse()) { o.updateMatrix(); m.multiply(o.matrix); }
    this.root.matrix.copy(palm).multiply(m.invert());
    this.root.updateMatrixWorld(true);
  }

  /** Fixed offset of joint i's frame from its parent, before rotation. */
  offset(i) {
    const j = this.joints[i];
    return (j.offset ??= new T.Matrix4().compose(j.at, j.q0, new T.Vector3(1, 1, 1)));
  }

  /** Link matrices of one finger in the palm frame for the given angles (degrees). */
  chain(finger, deg, out = []) {
    const r = new T.Matrix4();
    let parent = null;
    CHAINS[finger].forEach((i, k) => {
      const m = out[k] ??= new T.Matrix4();
      if (parent) m.copy(parent).multiply(this.offset(i)); else m.copy(this.offset(i));
      m.multiply(r.makeRotationAxis(this.joints[i].axis, deg[i] * D));
      parent = m;
    });
    return out;
  }

  // Contact works on points spread over the real surface: palm side and flanks of every
  // finger link, and the whole gripping face of the palm (rigid shell plus knit glove).
  #sample() {
    this.root.matrix.identity();
    this.root.updateMatrixWorld(true);
    const toPalm = this.palm.matrixWorld.clone().invert(), v = new T.Vector3(), n = new T.Vector3();
    const links = this.joints.map(j => j.node), bag = links.map(() => []);
    const inv = links.map(l => l.matrixWorld.clone().invert());
    const palmar = links.map((l, i) => new T.Vector3(0, 0, 1).transformDirection(inv[i].clone().multiply(this.palm.matrixWorld)));
    palmar[6].set(0, 1, 0);                      // thumb pad faces its own +Y
    palmar[5].set(0, 1, 0).transformDirection(inv[5].clone().multiply(links[6].matrixWorld));
    this.root.traverse(o => {
      if (!o.isMesh) return;
      const p = o.geometry.attributes.position, nn = o.geometry.attributes.normal;
      const stride = Math.max(1, Math.floor(p.count / 9000));
      const own = o.isSkinnedMesh ? null : links.indexOf(o.parent.userData.joint ? o.parent : o.userData.joint ? o : o.parent.parent);
      const si = o.geometry.attributes.skinIndex, sw = o.geometry.attributes.skinWeight;
      if (!o.isSkinnedMesh && own < 0) return;
      for (let i = 0; i < p.count; i += o.isSkinnedMesh ? Math.max(1, stride >> 2) : stride) {
        let k = own;
        if (o.isSkinnedMesh) {
          let w = -1, bone = 0;
          for (let c = 0; c < 4; c++) if (sw.getComponent(i, c) > w) { w = sw.getComponent(i, c); bone = si.getComponent(i, c); }
          if (w < .55 || bone < 2) continue;     // creases between links move with neither
          k = bone - 1;
        }
        v.fromBufferAttribute(p, i).applyMatrix4(o.matrixWorld);
        n.fromBufferAttribute(nn, i).transformDirection(o.matrixWorld);
        v.applyMatrix4(inv[k]);
        n.transformDirection(inv[k]);
        const side = n.dot(palmar[k]);
        if (side < (k === 1 ? .1 : -.25)) continue;
        bag[k].push([v.x, v.y, v.z, n.x, n.y, n.z]);
      }
    });
    const spread = (pts, want) => {
      if (pts.length <= want) return pts;
      const near = new Float32Array(pts.length).fill(Infinity), out = [];
      let at = 0;
      for (let k = 0; k < want; k++) {
        const a = pts[at];
        out.push(a);
        let far = -1;
        for (let i = 0; i < pts.length; i++) {
          const b = pts[i], d = (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2;
          if (d < near[i]) near[i] = d;
          if (near[i] > far) { far = near[i]; at = i; }
        }
      }
      return out;
    };
    const tips = new Set([6, 10, 14, 18, 22]);
    this.points = bag.map((b, k) => new Float32Array(spread(b, k === 1 ? 260 : tips.has(k) ? 90 : 56).flat()));
    // A capsule per finger link drives fur pressure and the cheap surface follower.
    this.capsules = [];
    for (const f of FINGERS) CHAINS[f].forEach((i, c, chain) => {
      const pts = this.points[i];
      if (!pts.length) return;
      const end = c + 1 < chain.length ? this.joints[chain[c + 1]].at.clone() : new T.Vector3(...this.#tip(bag[i], palmar[i]));
      if (end.length() < .012) return;
      let r = 0, w = 0;
      const axis = end.clone().normalize(), len = end.length();
      for (let q = 0; q < pts.length; q += 6) {
        v.set(pts[q], pts[q + 1], pts[q + 2]);
        const t = v.dot(axis);
        if (t < len * .15 || t > len * .95) continue;
        n.copy(v).addScaledVector(axis, -t);
        r += n.length(); w++;
      }
      if (w) this.capsules.push({ link: i, finger: f, a: new T.Vector3(), b: end, r: r / w, tip: c === chain.length - 1 });
    });
    for (const y of [.014, -.03]) this.capsules.push({ link: 1, finger: 'palm', a: new T.Vector3(.016, y, .004), b: new T.Vector3(.078, y, -.003), r: .0195, tip: false });
    this.palmar = palmar;
    this.toPalm0 = toPalm;
  }

  // The thumb takes the web of the glove along. The cloth on the back of the hand has to stay where it is:
  // half following the thumb, as the skin was painted, it sinks below the edge of the palm's shell.
  #tuck() {
    const glove = this.meshes.find(m => m.isSkinnedMesh), { position, skinIndex, skinWeight } = glove.geometry.attributes, { smoothstep } = T.MathUtils, v = new T.Vector3();
    for (let i = 0; i < position.count; i++) {
      let palm = -1, thumb = 0;
      const mine = [];
      for (let c = 0; c < 4; c++) {
        const bone = skinIndex.getComponent(i, c), w = skinWeight.getComponent(i, c);
        if (!w) continue;
        if (bone === 2) palm = c; else if (bone > 2 && bone < 6) { mine.push(c); thumb += w; }
      }
      if (palm < 0 || !thumb) continue;
      glove.applyBoneTransform(i, v.fromBufferAttribute(position, i)).applyMatrix4(glove.matrixWorld).applyMatrix4(this.toPalm0);
      const k = smoothstep(v.z, -.017 + .007 * smoothstep(v.x, .045, .06), .012 + .014 * smoothstep(v.x, .028, .042));
      for (const c of mine) skinWeight.setComponent(i, c, skinWeight.getComponent(i, c) * k);
      skinWeight.setComponent(i, palm, skinWeight.getComponent(i, palm) + thumb * (1 - k));
    }
  }

  #tip(pts, palmar) {
    let far = 0, best = [.018, 0, 0];
    for (const p of pts) if (p[0] > far) { far = p[0]; best = [p[0] - .0075, 0, 0]; }
    return best;
  }
}
