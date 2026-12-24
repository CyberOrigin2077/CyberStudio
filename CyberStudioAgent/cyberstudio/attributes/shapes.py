"""
Hand shapes as one-parameter families of postures: for every opening width, the joint angles that put the thumb
tip opposite the tips of the fingers that take part. They are found from the kinematics of the hand alone, so a
shape is not tuned to any object. Needs numpy and mujoco.
"""

from typing import Any, Dict, List, Optional, Tuple

import mujoco as mj
import numpy as np

from ..play.level import load_level
from .scene import Scene, load_object
from .spec import SHAPES

SPACING = 0.021          # between neighbouring fingertips, metres
WIDTHS = np.round(np.arange(0.004, 0.1601, 0.004), 3)
MAX_WIDTH = float(WIDTHS[-1])


class Hand:
    """The hand alone, wrist joints at zero, in the frame of its base."""

    def __init__(self) -> None:
        s = Scene(load_object("key-blade_a"))   # any object: it is moved out of the way
        self.s, self.m, self.d = s, s.m, s.d
        s.set_hand((0, 0, 0), (1, 0, 0, 0))
        mj.mj_resetData(self.m, self.d)
        self.d.qpos[s.oq:s.oq + 3] = (5, 5, 5)
        # The posture the families start from: the middle of the grasp of the level's recording.
        ref = load_level().reference()
        q, contact = np.asarray(ref["q"]), np.asarray(ref["contact"])
        held = np.flatnonzero(contact[:, :3].all(1))
        self.nominal = q[held[len(held) // 2], 6:].copy()
        self.lo, self.hi = s.lo[6:], s.hi[6:]
        self.idx = {0: list(range(0, 5)), 1: list(range(5, 9)), 2: list(range(9, 13)), 3: list(range(13, 17)), 4: list(range(17, 21))}
        # A finger that takes no part is curled into the palm: each joint near the end of its range it bends toward.
        self.curled = self.nominal.copy()
        for k in range(1, 5):
            j1, j2, j3, j4 = self.idx[k]
            self.curled[j1] = 0.85 * self.lo[j1]
            self.curled[j2] = 0.0
            self.curled[j3] = 0.85 * (self.hi[j3] if abs(self.hi[j3]) > abs(self.lo[j3]) else self.lo[j3])
            self.curled[j4] = 0.6 * self.lo[j4]

    def tips(self, fingers_q) -> np.ndarray:
        self.d.qpos[self.s.qadr[6:]] = fingers_q
        mj.mj_kinematics(self.m, self.d)
        return self.d.site_xpos[self.s.tips].copy()

    def frame(self, fingers_q, opposing: List[int]) -> Tuple[np.ndarray, np.ndarray]:
        """Grasp frame of a posture in the base frame: origin between the thumb tip and the opposing tips, x from
        the thumb to them, z from the palm toward the origin (made square to x), y completing the frame."""
        t = self.tips(fingers_q)
        c = t[opposing].mean(0)
        x = (c - t[0]) / np.linalg.norm(c - t[0])
        o = (c + t[0]) / 2
        palm = self.d.xpos[self.m.body("left_palm_link").id] + np.array([0.05, 0.0, 0.0])
        z = o - palm
        z = z - (z @ x) * x
        z /= np.linalg.norm(z)
        return o, np.stack([x, np.cross(z, x), z], axis=1)


def solve(hand: Hand, opposing: List[int], width: float, seed, keep: Optional[Tuple[np.ndarray, np.ndarray]] = None, iters: int = 80):
    """Joint angles of the fingers for one opening width, and how far the tips are from it. `keep` is an
    (origin, x axis) the grasp frame should stay near, so that opening and closing do not move the grasp."""
    active = sum((hand.idx[k] for k in [0] + opposing), [])
    q = seed.copy()

    def residual(q):
        t = hand.tips(q)
        c = t[opposing].mean(0)
        gap = np.linalg.norm(c - t[0])
        a = (c - t[0]) / gap
        r = [(gap - width) / 0.002]
        r += [((t[k] - c) @ a) / 0.003 for k in opposing]
        r += [(np.linalg.norm(t[i] - t[j]) - SPACING) / 0.004 for i, j in zip(opposing, opposing[1:])]
        o = (c + t[0]) / 2
        r.append(max(0.0, o[2] + 0.05) / 0.004)                  # the grasp stays below the palm, so the palm clears the object
        if keep is not None:
            r += list((o - keep[0]) / 0.006) + list((a - keep[1]) / 0.15)
        r += list(0.06 * (q[active] - hand.nominal[active]))
        return np.array(r)

    # Levenberg-Marquardt on the residuals, inside the joint ranges.
    lam = 1e-2
    r = residual(q)
    for _ in range(iters):
        J = np.zeros((len(r), len(active)))
        for n, j in enumerate(active):
            qq = q.copy()
            qq[j] += 1e-4
            J[:, n] = (residual(qq) - r) / 1e-4
        step = np.linalg.solve(J.T @ J + lam * np.eye(len(active)), -J.T @ r)
        trial = q.copy()
        trial[active] = np.clip(q[active] + step, hand.lo[active], hand.hi[active])
        r2 = residual(trial)
        if r2 @ r2 < r @ r:
            q, r, lam = trial, r2, max(lam * 0.5, 1e-5)
        else:
            lam *= 4
            if lam > 1e4:
                break
    t = hand.tips(q)
    c = t[opposing].mean(0)
    gap = np.linalg.norm(c - t[0])
    a = (c - t[0]) / gap
    off = max([abs(gap - width)] + [abs((t[k] - c) @ a) for k in opposing])
    return q, float(off)


def family(hand: Hand, name: str) -> List[Dict[str, Any]]:
    """The postures of a shape over the opening widths, each solved from its neighbour so that the family is smooth."""
    opposing = SHAPES[name]["fingers"]
    seed = hand.curled.copy()
    for k in [0] + opposing:
        seed[hand.idx[k]] = hand.nominal[hand.idx[k]]
    out = {}
    start = int(np.argmin(np.abs(WIDTHS - 0.024)))
    for order in (range(start, len(WIDTHS)), range(start - 1, -1, -1)):
        q = seed.copy()
        for i in order:
            q, off = solve(hand, opposing, float(WIDTHS[i]), q)
            if i == start:
                seed = q.copy()
            out[float(WIDTHS[i])] = {"q": q.copy(), "off": off}
    return [out[float(w)] for w in WIDTHS]
