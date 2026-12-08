"""Scene assets for the Wuji Hand 2 lunchbox pick-and-place task.

- Floating wrist: a ``wrist_base`` body with 3 slide + 3 hinge joints driven by
  position actuators stands in for the robot arm (the arm's end-effector pose
  command). All hand bodies are gravity-compensated, as an arm would hold them.
- The hand is attached palm-down with fingers pointing along +x.
- Friction: MuJoCo combines geom friction by priority (higher wins) and takes
  the max on ties. Hand geoms get a deliberately low friction and the same
  priority as the lunchbox, so the hand-box pair uses the *box* friction (which
  is what domain randomization varies). The table has a higher priority so the
  box-table pair uses the table friction independently.
"""

from __future__ import annotations

import mujoco
import numpy as np

WRIST_SLIDE_JOINTS = ("wrist_tx", "wrist_ty", "wrist_tz")
WRIST_HINGE_JOINTS = ("wrist_rx", "wrist_ry", "wrist_rz")
WRIST_JOINTS = WRIST_SLIDE_JOINTS + WRIST_HINGE_JOINTS

# Hand base frame: palm normal is +y and fingers point -z. Rotate so the palm
# faces down (-z) and fingers point forward (+x): R maps y -> -z, z -> -x, x -> y.
_PALM_DOWN_MAT = np.array([[0.0, 0.0, -1.0], [1.0, 0.0, 0.0], [0.0, -1.0, 0.0]])
PALM_DOWN_QUAT = np.zeros(4)
mujoco.mju_mat2Quat(PALM_DOWN_QUAT, _PALM_DOWN_MAT.flatten())

# Lunchbox nominal: 10 x 7 x 4.5 cm, 150 g (DR covers 60-250 g).
LUNCHBOX_HALF_SIZE = (0.05, 0.035, 0.0225)
LUNCHBOX_MASS = 0.15
LUNCHBOX_FRICTION = 0.8
HAND_FRICTION = 0.3  # below the box DR range so the box value always wins
CONTACT_PRIORITY = 1
TABLE_PRIORITY = 2
TABLE_FRICTION = 0.4
TABLE_HALF_SIZE = (0.4, 0.5, 0.02)

# Wrist position servos (stand-in for an arm's Cartesian controller).
WRIST_SLIDE_RANGE = 0.35  # m, around the reset pose
WRIST_HINGE_RANGE = {"wrist_rx": 0.8, "wrist_ry": 0.8, "wrist_rz": np.pi}
WRIST_SLIDE_GAINS = dict(kp=600.0, kv=60.0, force=60.0)
WRIST_HINGE_GAINS = dict(kp=40.0, kv=4.0, force=10.0)

# Grasp point in the palm-link frame (palm normal +y, fingers -z): where the
# box center sits during the validated scripted top-down power grasp.
GRASP_SITE_POS = (0.0, 0.045, -0.05)


def _set_position_actuator(spec, joint: str, kp: float, kv: float, force: float) -> None:
    act = spec.add_actuator(name=f"{joint}_actuator", target=joint)
    act.trntype = mujoco.mjtTrn.mjTRN_JOINT
    act.set_to_position(kp=kp, kv=kv)
    act.forcelimited = mujoco.mjtLimited.mjLIMITED_TRUE
    act.forcerange = [-force, force]


def mirror_quat(q) -> np.ndarray:
    """Quaternion of M R M for the world mirror M = diag(-1, 1, 1) (left/right mirror across x = 0)."""
    w, x, y, z = q
    return np.array([w, x, -y, -z])


def get_floating_hand2_spec(side: str = "right", prefix: str = "") -> mujoco.MjSpec:
    """Wuji Hand 2 on a 6-DoF floating wrist, palm down. side="left" uses the mirrored hand and the mirrored
    attach rotation, so a left floating hand is the exact x-mirror of a right one; prefix renames the wrist
    joints / base body (two hands in one scene)."""
    from dex_supermimic.assets.wuji_hand2 import get_wuji_hand2_cfg

    hand = get_wuji_hand2_cfg(side).spec_fn()
    hand.body(f"{side}_palm_link").add_site(
        name="grasp_site", pos=GRASP_SITE_POS, size=[0.006] * 3, rgba=(0, 1, 0, 0.6), group=4
    )
    for geom in hand.geoms:
        if geom.contype or geom.conaffinity:
            geom.friction = [HAND_FRICTION, 0.005, 0.0001]
            geom.priority = CONTACT_PRIORITY

    spec = mujoco.MjSpec()
    # ISSUE-027: MjSpec defaults to degree=True, which turned the radian hinge
    # ranges below into +-0.8 deg / +-3.1 deg. All angles in this file are radians.
    spec.compiler.degree = False
    spec.meshdir = hand.meshdir
    spec.assets = dict(hand.assets)
    wrist = spec.worldbody.add_body(name=f"{prefix}wrist_base", mass=0.05, inertia=[1e-4, 1e-4, 1e-4])
    for name, axis in zip(WRIST_SLIDE_JOINTS, np.eye(3)):
        wrist.add_joint(
            name=prefix + name, type=mujoco.mjtJoint.mjJNT_SLIDE, axis=axis,
            range=[-WRIST_SLIDE_RANGE, WRIST_SLIDE_RANGE], damping=5.0, armature=0.1,
        )
    for name, axis in zip(WRIST_HINGE_JOINTS, np.eye(3)):
        r = WRIST_HINGE_RANGE[name]
        wrist.add_joint(
            name=prefix + name, type=mujoco.mjtJoint.mjJNT_HINGE, axis=axis,
            range=[-r, r], damping=0.5, armature=0.01,
        )
    frame = wrist.add_frame(quat=PALM_DOWN_QUAT if side == "right" else mirror_quat(PALM_DOWN_QUAT))
    spec.attach(hand, frame=frame, prefix="")
    for name in WRIST_SLIDE_JOINTS:
        _set_position_actuator(spec, prefix + name, **{k: WRIST_SLIDE_GAINS[k] for k in ("kp", "kv", "force")})
    for name in WRIST_HINGE_JOINTS:
        _set_position_actuator(spec, prefix + name, **{k: WRIST_HINGE_GAINS[k] for k in ("kp", "kv", "force")})
    for body in spec.bodies:
        body.gravcomp = 1.0
    return spec


def get_lunchbox_spec(
    half_size: tuple[float, float, float] = LUNCHBOX_HALF_SIZE,
    mass: float = LUNCHBOX_MASS,
) -> mujoco.MjSpec:
    spec = mujoco.MjSpec()
    body = spec.worldbody.add_body(name="lunchbox")
    body.add_freejoint(name="lunchbox_joint")
    body.add_geom(
        name="lunchbox_geom",
        type=mujoco.mjtGeom.mjGEOM_BOX,
        size=half_size,
        mass=mass,
        friction=[LUNCHBOX_FRICTION, 0.005, 0.0001],
        priority=CONTACT_PRIORITY,
        condim=4,
        rgba=(0.55, 0.78, 0.95, 1.0),
    )
    body.add_site(name="lunchbox_center", size=[0.005] * 3, rgba=(1, 0, 0, 0.5), group=4)
    return spec


def get_table_spec() -> mujoco.MjSpec:
    """Static table whose top surface is at z = 0 in the entity frame.

    A plane, not a box: with box-box collision MuJoCo Warp generates too few
    contacts, and any off-centre box COM (DR) makes a resting box rock and walk
    ~11 cm in 10 s (ISSUE-026). Box-on-plane is stable.
    """
    spec = mujoco.MjSpec()
    body = spec.worldbody.add_body(name="table")
    body.add_geom(
        name="table_top",
        type=mujoco.mjtGeom.mjGEOM_PLANE,
        size=(TABLE_HALF_SIZE[0], TABLE_HALF_SIZE[1], 0.01),
        friction=[TABLE_FRICTION, 0.005, 0.0001],
        priority=TABLE_PRIORITY,
        rgba=(0.62, 0.5, 0.38, 1.0),
    )
    return spec
