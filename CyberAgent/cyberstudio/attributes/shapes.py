"""Wuji Hand 2.2 tabletop grasps from the mounted hand's own kinematics.

Fit one family per grasp shape, without using demonstrations or object scores.
For each width we solve for a common grip frame and all participating joints.
Opening and closing keep the contact frame close to the one at first touch.
"""
from typing import Any, Dict, List, Optional, Tuple

import mujoco as mj
import numpy as np

from .scene import Scene, load_object
from .spec import SHAPES

SPACING = .019  # lateral spacing between adjacent pad centres, metres
WIDTHS = np.round(np.arange(.004, .1601, .004), 3)
MAX_WIDTH = float(WIDTHS[-1])
SEED_WIDTH = .024

# Approach landmarks near the rounded sensor caps in the official Wuji 2.2
# left distal frames (metres). Local -Z points down the link. Positive hinge
# flexion bends around -X towards -Y. The contact patch faces between them.
PADS = np.array([[0, -.002, -.0275]] + [[0, -.001, -.0235]] * 4)
NORMAL = np.array([0, -.6, -.8])
# Rest orientation of a precision grasp, in the wrist frame: +X points from
# thumb to fingers, +Y along their row towards the index.
CROSS_GRIP = np.array([-.5, .42, -.757])
ALONG_GRIP = np.array([.85, .35, -.4])
POSITION_WEIGHT = 1500.0
NORMAL_WEIGHT = 7.5
APPROACH_WEIGHT = 14.0


def _unit(v):
    return v / max(np.linalg.norm(v), 1e-12)


def _basis(x, y):
    x = _unit(x)
    z = _unit(np.cross(x, y))
    return np.stack([x, np.cross(z, x), z], 1)


def _skew(a):
    """Matrix that maps v to a cross v, including a stack of a vectors."""
    x, y, z = np.moveaxis(a, -1, 0)
    zero = x * 0.
    return np.stack([zero, -z, y, z, zero, -x, -y, x, zero], -1).reshape(a.shape[:-1] + (3, 3))


def _turn(rotation):
    angle = np.linalg.norm(rotation)
    if angle < 1e-10:
        return np.eye(3)
    axis = _skew(rotation / angle)
    return np.eye(3) + np.sin(angle) * axis + (1 - np.cos(angle)) * axis @ axis


class Hand:
    """The six wrist axes stay at zero. All five fingers have four hinges."""

    def __init__(self) -> None:
        s = Scene(load_object("key-blade_a"))  # parked, so no object enters the fit
        self.s, self.m, self.d = s, s.m, s.d
        s.set_hand((0, 0, 0), (1, 0, 0, 0))
        mj.mj_resetData(self.m, self.d)
        self.d.qpos[s.oq:s.oq + 3] = (5, 5, 5)
        self.lo, self.hi = s.lo[6:], s.hi[6:]
        self.idx = {i: list(range(i * 4, i * 4 + 4)) for i in range(5)}
        self.jids = np.array([self.m.joint(f"left_finger{i}_joint{k}").id
                              for i in range(1, 6) for k in range(1, 5)])
        self.distal = self.m.site_bodyid[s.tips]
        if not np.array_equal(self.m.jnt_qposadr[self.jids], s.qadr[6:]):
            raise ValueError("Expected Wuji 2.2 left hand with 5 × 4 finger joints in order")
        # The thumb CMC rotates into opposition. Spare digits are extended away
        # from the grasp so they do not overlap the active fingers or the object.
        thumb = [1.13, -.45, .57, .05]
        self.nominal = np.array(thumb + [.35, .25, .90, .40] * 4)
        self.rest = np.array(thumb + [-.45, .35, .2, .1] * 4)

    def tips(self, fingers_q) -> np.ndarray:
        self.d.qpos[self.s.qadr[6:]] = fingers_q
        mj.mj_kinematics(self.m, self.d)
        frame = self.d.xmat[self.distal].reshape(5, 3, 3)
        self.normals = frame @ NORMAL
        self.forward = -frame[:, :, 2]
        return self.d.xpos[self.distal] + np.einsum("ijk,ik->ij", frame, PADS)

    def frame(self, fingers_q, opposing: List[int]) -> Tuple[np.ndarray, np.ndarray]:
        pads = self.tips(fingers_q)
        centre = pads[opposing].mean(0)
        x = _unit(centre - pads[0])
        if len(opposing) > 1:
            y = pads[opposing[0]] - pads[opposing[-1]]
        else:
            y = np.cross(self.forward[[0] + opposing].sum(0), x)
        return (pads[0] + centre) * .5, _basis(x, y)


def solve(hand: Hand, opposing: List[int], width: float, seed,
          keep: Optional[Tuple[np.ndarray, np.ndarray]] = None, iters: int = 36):
    """Damped least-squares fit to opposing pads, including limits and pad directions."""
    rows = [0] + opposing
    count = len(rows)
    cols = np.array([j for i in rows for j in hand.idx[i]])
    joint_ids = hand.jids[cols]
    q = seed.copy()
    centre, R = hand.frame(q, opposing)
    if keep is None:
        origin = np.array([.02 - .009 * len(opposing), -.075, -.129])
        R0 = _basis(CROSS_GRIP, ALONG_GRIP)
        if abs(width - SEED_WIDTH) < 1e-5:
            R, centre = R0.copy(), origin.copy()
        elif np.dot(R[:, 0], CROSS_GRIP) < .4 or np.dot(R[:, 1], ALONG_GRIP) < .2:
            R = R0.copy()
        kc, kr, kq = 50., 2., 1.5
        anchor = hand.nominal[cols]
    else:
        origin, cross = keep
        R0 = R if np.array_equal(R[:, 0], cross) else _basis(cross, R[:, 1])
        kc, kr, kq = 900., 34., 2.
        anchor = seed[cols]

    local = np.zeros((count, 3))
    local[:, 0] = width * .5
    local[0, 0] *= -1
    local[1:, 1] = ((count - 2) * .5 - np.arange(count - 1)) * SPACING
    signs = np.ones((count, 1))
    signs[1:] = -1
    weights = np.array([kc] * 3 + [kr] * 3 + [kq] * len(cols))
    size = 6 + len(cols)
    # Rows: pad positions, normals, and one-sided approach alignment.
    # Columns: grip translation, incremental rotation, active joint angles.
    J = np.zeros((7 * count, size))
    J[:3 * count, :3] = np.tile(-POSITION_WEIGHT * np.eye(3), (count, 1))
    pad_rows = np.arange(count)[:, None, None] * 3 + np.arange(3)[None, :, None]
    finger_cols = 6 + np.arange(count * 4).reshape(count, 1, 4)

    def evaluate(pose, c, rotation, jacobian):
        p = hand.tips(pose)[rows]
        n, v = hand.normals[rows], hand.forward[rows]
        r = local @ rotation.T
        x, z = rotation[:, 0] * signs, rotation[:, 2]
        alignment = v @ z
        if jacobian:
            # Each pad is affected only by its own four parent hinges. Their
            # instantaneous velocity is axis cross (point - hinge anchor).
            axes = hand.d.xaxis[joint_ids].reshape(count, 4, 3)
            arm = p[:, None, :] - hand.d.xanchor[joint_ids].reshape(count, 4, 3)
            J[:3 * count, 3:6] = POSITION_WEIGHT * _skew(r).reshape(-1, 3)
            J[3 * count:6 * count, 3:6] = NORMAL_WEIGHT * _skew(x).reshape(-1, 3)
            J[pad_rows, finger_cols] = POSITION_WEIGHT * np.cross(axes, arm).transpose(0, 2, 1)
            J[pad_rows + count * 3, finger_cols] = NORMAL_WEIGHT * np.cross(axes, n[:, None, :]).transpose(0, 2, 1)
            active = ((alignment < .5) * APPROACH_WEIGHT)[:, None]
            J[6 * count:, 3:6] = active * np.cross(z, v)
            J[6 * count + np.arange(count)[:, None], finger_cols[:, 0, :]] = active * (np.cross(axes, v[:, None, :]) @ z)
        delta = rotation @ R0.T
        spin = .5 * np.array([delta[2, 1] - delta[1, 2], delta[0, 2] - delta[2, 0], delta[1, 0] - delta[0, 1]])
        goals = np.concatenate([POSITION_WEIGHT * (p - c - r).ravel(), NORMAL_WEIGHT * (n - x).ravel(),
                                APPROACH_WEIGHT * np.minimum(0., alignment - .5)])
        prior = weights * np.concatenate([c - origin, spin, pose[cols] - anchor])
        return goals, prior, goals @ goals + prior @ prior

    damping = .02
    for _ in range(min(iters, 36)):
        goals, prior, cost = evaluate(q, centre, R, True)
        H = J.T @ J + np.diag(weights ** 2)
        rhs = -J.T @ goals - weights * prior
        for _ in range(4):
            step = np.linalg.solve(H + damping * np.eye(size), rhs)
            # Re-solve with hinges already pushing into a bound held still.
            locked = (((q[cols] <= hand.lo[cols] + 1e-6) & (step[6:] < 0)) |
                      ((q[cols] >= hand.hi[cols] - 1e-6) & (step[6:] > 0)))
            if not locked.any():
                break
            at = 6 + np.flatnonzero(locked)
            H[at, :] = 0
            H[:, at] = 0
            H[at, at] = 1
            rhs[at] = 0
        if np.max(abs(step)) > .25:
            step *= .25 / np.max(abs(step))
        trial = q.copy()
        trial[cols] = np.clip(q[cols] + step[6:], hand.lo[cols], hand.hi[cols])
        trial_c, trial_R = centre + step[:3], _turn(step[3:6]) @ R
        _, _, next_cost = evaluate(trial, trial_c, trial_R, False)
        if next_cost < cost:
            q, centre, R = trial, trial_c, trial_R
            damping = max(.001, damping * .5)
            if cost - next_cost < .00005:
                break
        else:
            damping *= 8
            if damping > 1e6:
                break

    t = hand.tips(q)
    mid = t[opposing].mean(0)
    gap = np.linalg.norm(mid - t[0])
    off = max(abs(gap - width), np.max(abs((t[opposing] - mid) @ _unit(mid - t[0]))))
    return q, float(off)


def family(hand: Hand, name: str) -> List[Dict[str, Any]]:
    """Grow each width from its neighbour for a consistent branch of the IK solution."""
    opposing = SHAPES[name]["fingers"]
    seed = hand.rest.copy()
    for i in [0] + opposing:
        seed[hand.idx[i]] = hand.nominal[hand.idx[i]]
    first = int(np.argmin(abs(WIDTHS - SEED_WIDTH)))
    out = [None for _ in WIDTHS]
    for span in (range(first, len(WIDTHS)), range(first - 1, -1, -1)):
        q = seed.copy()
        for i in span:
            q, off = solve(hand, opposing, WIDTHS[i], q)
            if i == first:
                seed = q.copy()
            out[i] = {"q": q.copy(), "off": off}
    return out
