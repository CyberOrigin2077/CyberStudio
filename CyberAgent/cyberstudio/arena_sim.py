"""Shared MuJoCo setting for library programs. The legacy free-grasp judge scores every run."""
from __future__ import annotations

from copy import copy
from functools import lru_cache
import json
import math

import mujoco as mj
import numpy as np

from .attributes import catalog, grasp, library, shapes, spec
from .attributes.scene import Scene
from .free_sim import BASE, DT, N, Simulator


@lru_cache(maxsize=1)
def _roster():
    # The downloadable kit can include only one model. A full install uses
    # the same eligible objects as the matrix, without reading its scores.
    manifest = catalog.ASSETS / "library-grasps.json"
    rows = json.loads(manifest.read_bytes())["objects"] if manifest.is_file() else library.ITEMS.values()
    return tuple(row["slug"] for row in rows
                 if row["slug"] in library.ITEMS and not library.ITEMS[row["slug"]]["issue"])


def objects():
    """Public metadata only. The on-disk model paths never enter the observation."""
    return [library.public(library.ITEMS[slug]) for slug in _roster()]


class ArenaSim:
    """A single object at its nominal rest pose. Trials can perturb the hidden dynamics."""
    validate = Simulator.validate
    penetration = Simulator.penetration

    def __init__(self, slug):
        if slug not in _roster():
            raise ValueError("Object is not in this challenge")
        self.s = s = Scene(library.package(slug)[0])
        s.settle()
        if not s.rest_still or s.oq != 26 or s.m.nq != 33 or not np.array_equal(s.qadr, np.arange(26)):
            raise ValueError("This hand and object cannot be initialized")
        if abs(s.m.opt.timestep * spec.SUBSTEPS - DT) > 1e-9 or N != 200:
            raise ValueError("Unexpected simulation clock")
        geo = grasp.measure(s)
        self.origin = geo["com"].copy()
        self.origin[2] = 0.
        self.x, self.y = geo["narrow"].copy(), -geo["wide"].copy()
        self._com_z = float(geo["com"][2])
        self._points = 1000 * (geo["points"] - self.origin) @ np.column_stack([self.x, self.y, [0, 0, 1]])
        self.start = np.r_[np.zeros(6), shapes.Hand().rest]
        self.base = list(BASE)
        self.reset(spec.PAD_FRICTION[0], (0, 0))
        # Keep the same wrist unless part of the object could overlap the open
        # hand. The enclosing radii ensure the same clearance for all XY shifts.
        ids = s.hand_geoms
        clearance = np.min(s.d.geom_xpos[ids, 2] - s.m.geom_rbound[ids])
        self.base[2] += max(0., float(geo["points"][:, 2].max() + .005 - clearance))
        self.reset(spec.PAD_FRICTION[0], (0, 0))
        if self.penetration() > 0:
            raise ValueError("Initial hand pose intersects the scene")
        yaw = math.atan2(self.x[1], self.x[0]) - 1.3
        self.axis = [math.cos(yaw), math.sin(yaw), 0.]

    def observe(self):
        """Nominal geometry, joint limits and starts, independent of previous trials."""
        points = self._points
        lo, hi = points.min(axis=0), points.max(axis=0)
        surface = []
        for y in sorted(set(np.rint(points[:, 1] / 10).astype(int))):
            group = points[np.abs(points[:, 1] - 10 * y) <= 5]
            if len(group):
                surface.append([10 * int(y), *np.round([group[:, 0].min(), group[:, 0].max(),
                                                         group[:, 2].min(), group[:, 2].max()], 2).tolist()])
        return dict(mass_g=round(self.s.obj["mass"] * 1000, 3),
                    com_mm=[0, 0, round(self._com_z * 1000, 3)],
                    coordinates="Local mm from the COM projection. X across, Y along, Z up. World positions in m.",
                    bounds_mm=np.round([lo, hi], 2).tolist(), size_mm=(hi - lo).round(2).tolist(),
                    geometry_columns=["y", "min_x", "max_x", "min_z", "max_z"], surface=surface,
                    wrist_base_world=self.base.copy(), origin_world=self.origin.tolist(),
                    x_axis=self.x.tolist(), y_axis=self.y.tolist(), q0=self.start.tolist(),
                    joints=list(self.s.joints), minimum=self.s.lo.tolist(), maximum=self.s.hi.tolist())

    def reset(self, mu, offset):
        s = self.s
        s.set_hand(self.base[:3], self.base[3:])
        s.m.geom_friction[s.hand_geoms, 0] = mu
        s.place_object(tuple(v / 1000 for v in offset))
        s.d.qpos[s.qadr] = self.start
        s.d.ctrl[s.ctrl] = self.start
        mj.mj_forward(s.m, s.d)

    def trial(self, targets, mu, offset, mass=1.0):
        """Validate targets once with validate() before a batch. Offsets use world XY millimetres."""
        if not (math.isfinite(mass) and mass > 0 and math.isfinite(mu) and mu >= 0
                and len(offset) == 2 and all(math.isfinite(v) for v in offset)):
            raise ValueError("Invalid trial conditions")
        if mass == 1.:
            return Simulator.trial(self, targets, mu, offset)
        # Never change the nominal model's derived constants. Recompute them for
        # a uniform density change and discard the temporary model afterwards.
        s = self.s
        model, data = s.m, s.d
        try:
            s.m = copy(model)
            s.m.body_mass[s.ob] *= mass
            s.m.body_inertia[s.ob] *= mass
            s.d = mj.MjData(s.m)
            mj.mj_setConst(s.m, s.d)
            return Simulator.trial(self, targets, mu, offset)
        finally:
            s.m, s.d = model, data
