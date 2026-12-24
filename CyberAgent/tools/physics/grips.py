"""Fits the grasp poses of the hand in the Objects view.

    python tools/physics/grips.py            # writes cyberstudio/web/assets/physics/live/grips.json
    python tools/physics/grips.py --look DIR  # also saves a picture of every pose

A pose is the wrist frame and the 21 joint angles that put the thumb pad on one face of an object and the pads of
the index and middle finger on the opposite face, for one object width. The page blends between neighbouring
widths. The grasp frame has the object at its origin, the two faces at y = +width/2 (thumb) and y = -width/2
(fingers), and z pointing up towards the palm. The ring and little finger stay open.

The fit keeps every joint inside its range and keeps the links out of the space the object takes. It is a pose
fit, not a grasp plan: no forces are solved here.

Needs mujoco, numpy and scipy. Output is committed.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from scipy.optimize import least_squares

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rig import Rig, quat_mul  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "cyberstudio" / "web" / "assets" / "physics" / "live" / "grips.json"
WIDTHS = [0.013, 0.025, 0.036, 0.047, 0.058, 0.069, 0.08, 0.095, 0.11, 0.125, 0.14]
START = ([-0.040, 0.046, 0.091], [0.7108, 0.5429, -0.1086, -0.4339])        # the hand comes down over the thumb-side face
OPEN = {1: -0.125664, 2: 0.0, 3: 0.1396264, 4: -0.1117008}                  # ring and little finger: almost straight
SPREAD = 0.011                                                               # index and middle pad, each side of the centre line
ACTIVE = [(1, k) for k in range(1, 6)] + [(f, k) for f in (2, 3) for k in range(1, 5)]


def top(width):
    """Height the links stay above, between the two faces: round objects up to 70 mm, flat ones beyond."""
    return float(np.interp(width, [0.0, 0.068, 0.074, 0.11, 1.0], [0.003, 0.037, 0.037, 0.020, 0.020]))


class Hand:
    def __init__(self):
        self.rig = rig = Rig(hand_pos=(0, 0, 0), hand_quat=(1, 0, 0, 0))
        self.m, self.d = m, d = rig.m, rig.d
        self.w = rig.wrist_adr
        self.order = [m.joint(j).name for j in rig.hinges]
        self.adr = [rig.qadr[n] for n in self.order]
        self.active = [rig.qadr[f"right_finger{f}_joint{k}"] for f, k in ACTIVE]
        self.bounds = np.array([m.jnt_range[m.joint(f"right_finger{f}_joint{k}").id] for f, k in ACTIVE])
        d.qpos[:] = 0
        d.qpos[self.w + 3] = 1
        for n, a in rig.qadr.items():
            f, k = rig.finger(n)
            if f in (4, 5):
                d.qpos[a] = OPEN[k] * (-1 if (f, k) == (5, 3) else 1)      # the middle joint of the little finger turns the other way
        mj.mj_kinematics(m, d)
        self.pad, self.samples = {}, []
        rng = np.random.default_rng(3)
        for b in sorted(rig.hand_bodies):
            v = self.surface(b)
            self.samples.append((b, v[rng.choice(len(v), min(len(v), 140), replace=False)]))
        for f in (1, 2, 3):
            self.pad[f] = self.find_pad(f)

    def surface(self, body):
        m = self.m
        g = next(g for g in range(m.ngeom) if m.geom_bodyid[g] == body and m.geom_contype[g] == 0 and m.geom_type[g] == mj.mjtGeom.mjGEOM_MESH)
        mid = int(m.geom_dataid[g])
        v = m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid] + m.mesh_vertnum[mid]].astype(float)
        R = np.zeros(9)
        mj.mju_quat2Mat(R, m.geom_quat[g])
        return v @ R.reshape(3, 3).T + m.geom_pos[g]

    def find_pad(self, f):
        """Contact point and outward normal of a fingertip pad, in the frame of the last link. The pad is on the side
        the fingertip moves to when the last joint bends."""
        m, d, rig = self.m, self.d, self.rig
        last = 5 if f == 1 else 4
        name = f"right_finger{f}_joint{last}"
        body = m.body(f"right_finger{f}_link{last}").id
        tip = m.site_pos[rig.tip[f]]
        axis = tip / np.linalg.norm(tip)
        hinge = m.jnt_axis[m.joint(name).id]
        side = np.cross(hinge, axis) * np.sign(rig.flexed[name])           # where the tip goes for a small bend
        side /= np.linalg.norm(side)
        v = self.surface(body)
        along, across = v @ axis, v @ np.cross(axis, side)
        length = float(tip @ axis)
        near = (along > 0.5 * length) & (along < 0.8 * length) & (np.abs(across - np.median(across)) < 0.003)
        out = v[near] @ side
        point = v[near][out > np.quantile(out, 0.9)].mean(axis=0)
        return body, point, side

    def set(self, pos, quat, q_active):
        d = self.d
        d.qpos[self.w:self.w + 3] = pos
        d.qpos[self.w + 3:self.w + 7] = quat / np.linalg.norm(quat)
        d.qpos[self.active] = q_active
        mj.mj_kinematics(self.m, d)

    def frame(self):
        return [round(float(x), 8) for x in self.d.qpos[self.w:self.w + 7]] + [round(float(self.d.qpos[a]), 8) for a in self.adr]

    def pads(self):
        d, out = self.d, {}
        for f, (b, p, n) in self.pad.items():
            R = d.xmat[b].reshape(3, 3)
            out[f] = (d.xpos[b] + R @ p, R @ n)
        return out

    def depth(self, width):
        """How far each sampled surface point is inside the object, in metres (0 outside)."""
        d, out = self.d, []
        half, high = width / 2 - 0.0015, top(width)
        for b, v in self.samples:
            p = d.xpos[b] + v @ d.xmat[b].reshape(3, 3).T
            out.append(np.maximum(np.minimum(half - np.abs(p[:, 1]), high - p[:, 2]), 0.0))
        return np.concatenate(out)


def fit(hand, width, pos0, quat0, q0, pull=1.0):
    goals = {1: ([0, width / 2, 0], [0, -1, 0]), 2: ([SPREAD, -width / 2, 0], [0, 1, 0]), 3: ([-SPREAD, -width / 2, 0], [0, 1, 0])}
    lift = 1.0 if width < 0.1 else 0.25                    # a wide span cannot reach all the way down the faces

    def pose(x):
        turn = np.zeros(4)
        angle = np.linalg.norm(x[3:6])
        mj.mju_axisAngle2Quat(turn, x[3:6] / angle if angle > 1e-12 else np.array([1.0, 0, 0]), angle)
        hand.set(pos0 + x[:3] * 0.01, quat_mul(quat0, turn), x[6:])

    def residual(x):
        pose(x)
        r = []
        for f, (target, normal) in goals.items():
            p, n = hand.pads()[f]
            r += list(1000 * (p - target) * [1, 1.5, lift]) + list(7 * (n - normal))
        r += list(3000 * hand.depth(width))
        q = x[6:]
        r += list(pull * 0.25 * x[:3] * 10) + list(pull * 6 * x[3:6]) + list(pull * 0.35 * (q - q0))
        r += [0.6 * q[3], 0.6 * q[6], 0.6 * q[10], 0.5 * (q[8] + 0.6 * q[7]), 0.5 * (q[12] - 0.6 * q[11])]
        return np.array(r)

    x0 = np.concatenate([np.zeros(6), np.clip(q0, hand.bounds[:, 0] + 1e-6, hand.bounds[:, 1] - 1e-6)])
    lo = np.concatenate([-np.full(3, 6.0), -np.full(3, 1.2), hand.bounds[:, 0]])
    hi = np.concatenate([np.full(3, 6.0), np.full(3, 1.2), hand.bounds[:, 1]])
    best = least_squares(residual, x0, bounds=(lo, hi), x_scale=np.concatenate([np.full(3, 1.0), np.full(3, 0.3), np.full(13, 0.5)]), max_nfev=400)
    pose(best.x)
    return hand.d.qpos[hand.w:hand.w + 3].copy(), hand.d.qpos[hand.w + 3:hand.w + 7].copy(), best.x[6:].copy(), best.cost


def report(hand, width):
    pads = hand.pads()
    goal = {1: np.array([0, width / 2, 0]), 2: np.array([SPREAD, -width / 2, 0]), 3: np.array([-SPREAD, -width / 2, 0])}
    off = [1000 * float(np.linalg.norm((pads[f][0] - goal[f])[:2])) for f in (1, 2, 3)]
    tilt = [float(np.degrees(np.arccos(np.clip(pads[f][1] @ ([0, -1, 0] if f == 1 else [0, 1, 0]), -1, 1)))) for f in (1, 2, 3)]
    return off, tilt, 1000 * float(hand.depth(width).max())


def picture(hand, width, path):
    m, d = hand.m, hand.d
    scene_opt = mj.MjvOption()
    scene_opt.geomgroup[0] = 0
    r = mj.Renderer(m, 360, 360)
    views = []
    for az, el in ((90, -15), (180, -20), (35, -35)):
        cam = mj.MjvCamera()
        cam.lookat[:] = [0, 0, 0.04]
        cam.distance, cam.azimuth, cam.elevation = 0.5, az, el
        r.update_scene(d, cam, scene_opt)
        g = r.scene.geoms[r.scene.ngeom]
        mj.mjv_initGeom(g, mj.mjtGeom.mjGEOM_BOX, [0.06, width / 2, top(width) / 2 + 0.02], [0, 0, top(width) / 2 - 0.02], np.eye(3).flatten(), np.array([0.2, 0.75, 0.55, 1], np.float32))
        r.scene.ngeom += 1
        views.append(r.render().copy())
    r.close()
    img = np.concatenate(views, axis=1)
    Path(path).write_bytes(b"P6 %d %d 255\n" % (img.shape[1], img.shape[0]) + img.tobytes())


def main(argv):
    hand = Hand()
    look = Path(argv[argv.index("--look") + 1]) if "--look" in argv else None
    rng = np.random.default_rng(11)
    seeds = [np.array([-0.6, -0.3, 0.6, 0, -0.6, -0.5, 0, 0.6, -0.4, -0.5, 0, -0.6, -0.4])]
    seeds += [rng.uniform(hand.bounds[:, 0], hand.bounds[:, 1]) for _ in range(10)]
    first = min((fit(hand, WIDTHS[0], np.array(START[0]), np.array(START[1]), s, pull=0.3) for s in seeds), key=lambda r: r[3])
    pos, quat, q = first[:3]
    out = []
    for width in WIDTHS:
        pos, quat, q, cost = fit(hand, width, pos, quat, q)
        hand.set(pos, quat, q)
        off, tilt, deep = report(hand, width)
        print(f"  {1000 * width:5.0f} mm: pads off by {off[0]:.1f} {off[1]:.1f} {off[2]:.1f} mm, tilted {tilt[0]:.0f} {tilt[1]:.0f} {tilt[2]:.0f} deg, deepest point {deep:.1f} mm inside")
        out.append({"width": width, "frame": hand.frame()})
        if look:
            picture(hand, width, look / f"grip_{round(1000 * width):03d}.ppm")
    OUT.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print("  wrote", OUT.name, len(out), "poses")


if __name__ == "__main__":
    main(sys.argv[1:])
