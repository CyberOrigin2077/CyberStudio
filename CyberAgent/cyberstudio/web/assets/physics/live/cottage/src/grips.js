// Building blocks for grips. A grip says where the palm goes and which way each finger
// closes; contact.js finds where the fingers actually stop.
//
// Palm frame: +X to the fingertips, +Y to the thumb, +Z out of the palm. All positions
// are metres in the object's own frame; angles are degrees.
import * as T from '../vendor/three/three.module.js';

const v = a => new T.Vector3(...a);

/** Palm pose from the wrist-side origin, where the fingers point and where the palm faces. */
export function palmBasis({ pos, fingers, palm }) {
  const f = v(fingers).normalize(), n = v(palm);
  n.addScaledVector(f, -n.dot(f)).normalize();
  return new T.Matrix4().makeBasis(f, new T.Vector3().crossVectors(n, f), n).setPosition(...pos);
}

/**
 * Joint angles J0..J22. A finger is a curl amount (0 straight, 1 closed) or
 * [MCP, spread, PIP, DIP] with MCP and DIP negative and PIP positive when flexed.
 * thumb is [J2 opposition (-90 fully opposed), J3 sweep, J4 flex, J5 twist, J6 tip].
 */
export function pose({ wrist = [0, 0], thumb = [-24, -2, 8, -3, -8], index = .15, middle = .15, ring = .15, little = .15 } = {}) {
  const out = [...wrist, ...thumb];
  [index, middle, ring, little].forEach((a, i) => {
    const s = i === 0 || i === 2 ? 1 : -1;     // PIP axes alternate in this rig
    const [m, sp, p, d] = Array.isArray(a) ? a : [-82 * a, 0, 100 * a, -62 * a];
    out.push(m, sp, s * p, d);
  });
  return out;
}

// Pad-to-pad pinch, solved within the joint limits: open about 60 mm, closed past zero.
const PINCH = {
  open: { thumb: [-88, -3, -38, -15, -10], index: [-14, 12, 40, -22] },
  shut: { thumb: [-88, 1, -3, -15, 20], index: [-33, -3, 90, -16] },
  axis: [.87, -.45, -.05],       // from the thumb pad to the index pad
  dir: [.04, -.02, 1],           // the way the fingertips point
  // Midpoint of the pads for a few openings (metres).
  mid: [[.008, [.1034, .0188, .0614]], [.03, [.1111, .0193, .0601]], [.06, [.1082, .0192, .0597]]],
};

/**
 * Pinch something `width` wide at `at`. `axis` runs through it from the thumb side to the
 * index side; `dir` is the way the hand comes in, roughly perpendicular to it.
 * The forearm ends up on the thumb side. `tripod` adds the middle finger.
 */
export function pinchAt({ at, axis, dir, width = .02, tripod = false, others = {}, wrist = [0, 0], ...grip }) {
  const frame = (a, d) => {
    const x = v(a).normalize(), z = v(d);
    z.addScaledVector(x, -z.dot(x)).normalize();
    return new T.Matrix4().makeBasis(x, new T.Vector3().crossVectors(z, x), z);
  };
  const m = frame(axis, dir).multiply(frame(PINCH.axis, PINCH.dir).transpose());
  const k = PINCH.mid, i = width < k[1][0] ? 0 : 1, t = T.MathUtils.clamp((width - k[i][0]) / (k[i + 1][0] - k[i][0]), 0, 1);
  const c = v(k[i][1]).lerp(v(k[i + 1][1]), t).applyMatrix4(m);
  m.setPosition(at[0] - c.x, at[1] - c.y, at[2] - c.z);
  const rest = { ring: [-30, 0, 44, -24], little: [-34, -4, 46, -25], ...others };
  const mid = tripod ? [[-12, 4, 34, -20], [-52, -8, 62, -22]] : [others.middle ?? [-26, 0, 40, -22], others.middle ?? [-26, 0, 40, -22]];
  return {
    mode: 'pinch', at, palmM: m, approach: v(dir).normalize().toArray(), hover: .035,
    start: pose({ ...rest, wrist, ...PINCH.open, middle: mid[0] }),
    goal: pose({ ...rest, wrist, ...PINCH.shut, middle: mid[1] }),
    ...grip,
  };
}

/** Opposed whole-hand wrap: fingers around one side, thumb around the other. */
export const WRAP = {
  start: pose({ thumb: [-70, 0, -30, -8, 4], index: [4, 4, 6, -4], middle: [4, 0, 6, -4], ring: [4, -3, 6, -4], little: [4, -7, 6, -4] }),
  goal: pose({ thumb: [-70, 16, 52, -10, -60], index: [-88, 3, 106, -78], middle: [-88, 0, 106, -78], ring: [-88, -2, 106, -78], little: [-88, -5, 106, -78] }),
};

/**
 * Close the fist round a bar, stem, handle or neck of radius `radius` (up to about 5 cm).
 * `axis` runs along it towards the thumb side, `palm` is the way the palm faces.
 * The fingers then point along axis x palm and the forearm leaves the opposite way.
 */
export function wrapAt({ at, axis, palm, radius = .02, wrist = [0, 0], thumb, ...grip }) {
  const n = v(palm), y = v(axis).normalize();
  n.addScaledVector(y, -n.dot(y)).normalize();
  const m = new T.Matrix4().makeBasis(new T.Vector3().crossVectors(y, n), y, n);
  const c = new T.Vector3(.09 - .14 * Math.max(0, radius - .02), 0, .0205 + radius).applyMatrix4(m);
  m.setPosition(at[0] - c.x, at[1] - c.y, at[2] - c.z);
  const start = WRAP.start.slice(), goal = WRAP.goal.slice();
  start[0] = goal[0] = wrist[0]; start[1] = goal[1] = wrist[1];
  if (thumb) thumb.forEach((x, i) => { start[2 + i] = x; if (i === 0) goal[2] = x; });
  return { mode: 'hold', at, palmM: m, approach: n.toArray(), hover: .05, seat: .006, start, goal, ...grip };
}

/** Five fingers spread over a ball, dome or knob: the palm above it, the thumb opposed. */
export const CLAW = {
  start: pose({ thumb: [-64, -34, -46, -6, 14], index: [2, 9, 14, -8], middle: [2, 2, 14, -8], ring: [2, -5, 14, -8], little: [2, -11, 14, -8] }),
  goal: pose({ thumb: [-64, -22, 50, -6, -60], index: [-80, 7, 86, -52], middle: [-80, 1.5, 86, -52], ring: [-80, -4, 86, -52], little: [-80, -9, 86, -52] }),
};

/**
 * Claw something round of radius `radius` (2.5 to 6.5 cm) centred on `at`. `palm` is the way
 * the palm faces, `fingers` roughly the way the fingers point; the forearm leaves the opposite way.
 */
export function clawAt({ at, palm, fingers, radius = .04, wrist = [0, 0], ...grip }) {
  const n = v(palm).normalize(), f = v(fingers);
  f.addScaledVector(n, -f.dot(n)).normalize();
  const m = new T.Matrix4().makeBasis(f, new T.Vector3().crossVectors(n, f), n);
  const c = new T.Vector3(.088, -.012, .0215 + radius).applyMatrix4(m);
  m.setPosition(at[0] - c.x, at[1] - c.y, at[2] - c.z);
  const start = CLAW.start.slice(), goal = CLAW.goal.slice();
  start[0] = goal[0] = wrist[0]; start[1] = goal[1] = wrist[1];
  return { mode: 'hold', at, palmM: m, approach: n.toArray(), hover: .05, seat: .01, start, goal, ...grip };
}
