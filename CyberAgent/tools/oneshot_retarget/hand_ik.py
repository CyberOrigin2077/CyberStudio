"""Fit bounded finger joints to existing 21-point optical observations."""

from __future__ import annotations

import numpy as np

from .paths import INPUTS

SOURCE = INPUTS / "assets/cyberdex_v1"

BODY_NAMES = tuple(
    f"{side}_{part}"
    for side in ("left", "right")
    for part in (
        "palm",
        *(
            f"finger{finger}_link{link}"
            for finger in range(1, 6)
            for link in range(1, 6 if finger == 1 else 5)
        ),
    )
)


def _rigid(source, target, weights):
    """Weighted proper rotation without changing physical model dimensions."""
    ca = np.average(source, axis=0, weights=weights)
    cb = np.average(target, axis=0, weights=weights)
    u, _, vt = np.linalg.svd((source - ca).T @ ((target - cb) * weights[:, None]))
    rot = vt.T @ np.diag([1.0, 1.0, np.linalg.det(vt.T @ u.T)]) @ u.T
    return rot, cb - rot @ ca


class HandIK:
    """Fit bounded joint angles to raw hand landmarks in a rigid palm frame."""

    def __init__(self, side, model=None):
        import mujoco as mj

        self.side = side
        self.m = (
            model
            if model is not None
            else mj.MjModel.from_xml_path(str(SOURCE / "mjcf" / f"{side}.xml"))
        )
        self.d = mj.MjData(self.m)
        mj.mj_fwdPosition(self.m, self.d)
        self.points = []
        for finger in range(1, 6):
            links = [2, 3, 5] if finger == 1 else [1, 3, 4]
            self.points.extend(
                (self.m.body(f"{side}_finger{finger}_link{k}").id, None) for k in links
            )
            site = self.m.site(f"{side}_finger{finger}_tip")
            self.points.append((site.bodyid[0], site.id))
        base = np.array(
            [np.zeros(3)]
            + [self.d.body(f"{side}_finger{k}_link1").xpos.copy() for k in range(2, 6)]
        )
        self.base = base
        self.q = np.clip(
            self.m.qpos0.copy(),
            self.m.jnt_range[:, 0] + 0.08,
            self.m.jnt_range[:, 1] - 0.08,
        )
        self.lo, self.hi = self.m.jnt_range.T
        self.qjac = np.empty((3, self.m.nv))
        self.ij = np.array([1, 5, 9, 13, 17])
        self.weights = np.ones((20, 3))
        self.weights[[3, 7, 11, 15, 19]] = 1.8
        self.weights[[0, 4, 8, 12, 16]] = 0.5
        self.last = None
        self.nfev = 0

    def fit(self, hand, iterations=8):
        import mujoco as mj
        from scipy.optimize import least_squares
        from scipy.spatial.transform import Rotation

        target_base = hand[[0, 5, 9, 13, 17]]
        r, t = _rigid(self.base, target_base, np.array([1.0, 1.0, 1.0, 1.0, 1.0]))
        target = (hand[1:] - t) @ r
        previous = self.q.copy()
        stamp = None
        points = None

        def update(q):
            nonlocal stamp, points
            if stamp is None or not np.array_equal(stamp, q):
                self.d.qpos[:] = q
                mj.mj_fwdPosition(self.m, self.d)
                points = np.array(
                    [
                        self.d.xpos[b] if site is None else self.d.site_xpos[site]
                        for b, site in self.points
                    ]
                )
                stamp = q.copy()

        def fun(q):
            update(q)
            return np.r_[
                ((points - target) * self.weights).ravel(), 0.0015 * (q - previous)
            ]

        def jac(q):
            update(q)
            out = []
            for i, (body, site) in enumerate(self.points):
                mj.mj_jac(self.m, self.d, self.qjac, None, points[i], body)
                out.append(self.qjac * self.weights[i, :, None])
            return np.r_[np.vstack(out), np.eye(self.m.nv) * 0.0015]

        result = least_squares(
            fun,
            np.clip(previous, self.lo + 1e-7, self.hi - 1e-7),
            jac=jac,
            bounds=(self.lo + 1e-8, self.hi - 1e-8),
            max_nfev=iterations,
            ftol=1e-5,
            xtol=1e-5,
            gtol=1e-6,
        )
        self.q = result.x
        self.nfev += result.nfev
        update(self.q)
        final = points @ r.T + t
        tips = final[[3, 7, 11, 15, 19]]
        err = np.linalg.norm(final - hand[1:], axis=-1)
        # The free palm frame carries Rx(90deg) in its merged static geometry.
        # Its world rotation must cancel that fixed rotation to match the source model.
        base = Rotation.from_euler("x", 90, degrees=True).as_matrix()
        pose = []
        palm = Rotation.from_matrix(r @ base.T).as_quat()[[3, 0, 1, 2]]
        pose.append(np.r_[t, palm])
        for name in (
            n
            for n in BODY_NAMES
            if n.startswith(self.side + "_") and not n.endswith("_palm")
        ):
            b = self.d.body(name)
            rot = r @ b.xmat.reshape(3, 3)
            q = Rotation.from_matrix(rot).as_quat()[[3, 0, 1, 2]]
            pose.append(np.r_[r @ b.xpos + t, q])
        return np.array(pose), err, tips
