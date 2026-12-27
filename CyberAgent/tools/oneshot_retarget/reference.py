"""Compare articulated simulation to exact valid capture hand observations.

Local fingertip and bone errors remove each hand's own root pose. Root errors
and world fingertip errors are reported separately. Velocity uses adjacent
valid frames only and is expressed in degrees per recording frame.
"""

from functools import lru_cache
from xml.etree import ElementTree as ET

import mujoco as mj
import numpy as np
from scipy.spatial.transform import Rotation

from . import cyberhand as f501_cyberhand
from .hand_ik import SOURCE


@lru_cache(maxsize=2)
def _source_joint_names(side):
    tree = ET.parse(SOURCE / "mjcf" / (side + ".xml"))
    return tuple(j.get("name") for j in tree.find("worldbody").iter("joint"))


def _layout(m):
    roots, joints, sites, segments = [], [], [], []
    for h, side in enumerate(("left", "right")):
        roots.append(int(m.joint(side + "_base_free").qposadr[0]))
        ids = np.asarray(m.actuator_trnid[21 * h : 21 * (h + 1), 0], int)
        if len(ids) != 21 or any(
            not m.joint(int(i)).name.startswith(side + "_") for i in ids
        ):
            raise ValueError("Expected side-ordered native finger actuators")
        joints.append(m.jnt_qposadr[ids].copy())
        sites.append([m.site(f"{side}_finger{f}_tip").id for f in range(1, 6)])
        bones = []
        for f in range(1, 6):
            body = [
                m.body(f"{side}_finger{f}_link{k}").id
                for k in range(1, 6 if f == 1 else 5)
            ]
            bones.extend((a, b, -1) for a, b in zip(body[:-1], body[1:]))
            bones.append((body[-1], -1, sites[-1][f - 1]))
        segments.append(bones)
    return np.asarray(roots), np.asarray(joints), np.asarray(sites), segments


def _points(m, d, h, roots, sites, segments):
    root = roots[h]
    origin = d.qpos[root : root + 3]
    inv = Rotation.from_quat(d.qpos[root + 3 : root + 7][[1, 2, 3, 0]]).inv()
    world = d.site_xpos[sites[h]].copy()
    bone = np.array(
        [
            (d.site_xpos[s] if s >= 0 else d.xpos[b]) - d.xpos[a]
            for a, b, s in segments[h]
        ]
    )
    length = np.linalg.norm(bone, axis=1)
    unit = np.divide(
        bone, length[:, None], out=np.zeros_like(bone), where=length[:, None] > 1e-9
    )
    return world, inv.apply(world - origin), inv.apply(unit), length > 1e-9


def make_reference(m, c, active):
    """Freeze native-angle and root targets without filling missing samples."""
    n = int(c["n"])
    active = np.asarray(active, bool)
    if active.shape != (2,):
        raise ValueError("Expected two active hand flags")
    valid = np.asarray(c["ik_valid"], bool).copy() & active[None]
    if valid.shape != (n, 2):
        raise ValueError("Unexpected hand observation mask")
    roots, addresses, sites, segments = _layout(m)
    ref = dict(
        valid=valid,
        q=np.full((n, 2, 21), np.nan),
        wrist=np.full((n, 2, 7), np.nan),
        tips=np.full((n, 2, 5, 3), np.nan),
        local_tips=np.full((n, 2, 5, 3), np.nan),
        bone_directions=np.full((n, 2, 21, 3), np.nan),
        bone_valid=np.zeros((n, 2, 21), bool),
    )
    d = mj.MjData(m)
    correction = Rotation.from_euler("x", 90, degrees=True)
    for h, side in enumerate(("left", "right")):
        names = (
            f501_cyberhand.names(side)[2:] if m.nu == 46 else _source_joint_names(side)
        )
        order = [
            names.index(m.joint(int(i)).name)
            for i in m.actuator_trnid[21 * h : 21 * (h + 1), 0]
        ]
        for frame in np.flatnonzero(valid[:, h]):
            raw = np.asarray(c["ik"][frame, 22 * h], float)
            joints = np.asarray(c["joints"][frame, h], float)[order]
            rotation = Rotation.from_quat(raw[3:][[1, 2, 3, 0]]) * correction
            wrist = np.r_[raw[:3], rotation.as_quat()[[3, 0, 1, 2]]]
            if not np.isfinite(wrist).all() or not np.isfinite(joints).all():
                raise ValueError("Nonfinite valid hand target")
            d.qpos[:] = m.qpos0
            d.qpos[roots[h] : roots[h] + 7] = wrist
            d.qpos[addresses[h]] = joints
            mj.mj_kinematics(m, d)
            world, local, bone, ok = _points(m, d, h, roots, sites, segments)
            np.testing.assert_allclose(world, c["tips"][frame, h], rtol=0, atol=1e-8)
            ref["q"][frame, h] = joints
            ref["wrist"][frame, h] = wrist
            ref["tips"][frame, h] = world
            ref["local_tips"][frame, h] = local
            ref["bone_directions"][frame, h] = bone
            ref["bone_valid"][frame, h] = ok
    return ref
