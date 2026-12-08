"""Shipping carton 20 x 11 x 15 cm (L x W x H) with 4 hinged top flaps, for the bimanual unbox task.

Box frame: origin at the bottom centre, x along the 20 cm side, z up.
- Body + walls: one rigid body (bottom + 4 walls, 3 mm board), free joint.
- Major flaps (20 x 5.5 cm) hinge on the long top edges (y = +-W/2) and meet at the centre seam.
- Minor flaps (11 x 5.5 cm) hinge on the short top edges (x = +-L/2), lying one board thickness BELOW the
  majors, so a closed major flap holds its minor flaps down.
- Hinge angle q: 0 = closed (flat), + = opening outward (up, then over the side), limit 0 .. 4.6 rad (~265 deg).
  Crease spring-back: joint stiffness with springref 0 (pulls toward closed) + damping. Values are placeholders
  until measured (plan U section 6, item 2).
"""
from __future__ import annotations

import mujoco
import numpy as np

# Measured from the demo video (phaseK2 D1, stereo box fit 2026-12-09, user: use it): 18.7 x 11.0 x 13.0 cm.
# Before 2026-12-09 (all Wuji runs up to cut4): 0.20 x 0.11 x 0.15.
CARTON_L, CARTON_W, CARTON_H = 0.187, 0.110, 0.130
BOARD = 0.003
SEAM = 0.005  # gap between the closed majors (user measurement 2026-12-08: 5 mm)
FLAP_MAJOR_W = (CARTON_W - SEAM) / 2  # 5.25 cm
FLAP_MINOR_W = CARTON_W / 2  # was 0.055 = 11/2 cm
CARTON_MASS = 0.30  # kg, empty-ish placeholder (plan U section 6, item 3)
FLAP_MASS = 0.012
FLAP_STIFFNESS = 0.0  # N m / rad toward closed. Linear spring to 0 closes the flap from any angle even at 0.002 (sweep 2026-12-08); default off until spring-back is measured
FLAP_DAMPING = 0.002
# Crease = dry friction, no spring (user measurement 2026-12-08: almost no spring-back, a flap left at 90 deg stays).
# 0.005 N m (= 0.1 N at the 5 cm edge) > flap gravity torque 0.003 N m; stiff friction impedance, otherwise the
# soft constraint lets the flap creep (30 -> 7 deg in 3 s with default solimp, hold_test.py).
FLAP_FRICTIONLOSS = 0.005
FLAP_REST_MAJOR = 0.5236  # rad, 30 deg: majors spring up this far once the tape is cut (user measurement)
FLAP_RANGE = (0.0, 4.6)
CARTON_FRICTION = 0.6
FLAP_NAMES = ("flap_major_py", "flap_major_ny", "flap_minor_px", "flap_minor_nx")


def get_carton_spec(prefix: str = "") -> mujoco.MjSpec:
    spec = mujoco.MjSpec()
    spec.compiler.degree = False
    L, W, H, t = CARTON_L, CARTON_W, CARTON_H, BOARD
    body = spec.worldbody.add_body(name=f"{prefix}carton")
    body.add_freejoint(name=f"{prefix}carton_joint")
    wall_mass = CARTON_MASS / 5
    col = dict(friction=[CARTON_FRICTION, 0.005, 0.0001], condim=4, rgba=(0.76, 0.6, 0.42, 1), mass=wall_mass)
    B = mujoco.mjtGeom.mjGEOM_BOX
    body.add_geom(name=f"{prefix}carton_bottom", type=B, size=[L / 2, W / 2, t / 2], pos=[0, 0, t / 2], **col)
    for s in (1, -1):
        body.add_geom(name=f"{prefix}carton_wall_{'p' if s > 0 else 'n'}y", type=B,
                      size=[L / 2, t / 2, H / 2], pos=[0, s * (W / 2 - t / 2), H / 2], **col)
        body.add_geom(name=f"{prefix}carton_wall_{'p' if s > 0 else 'n'}x", type=B,
                      size=[t / 2, W / 2 - t, H / 2], pos=[s * (L / 2 - t / 2), 0, H / 2], **col)
    body.add_site(name=f"{prefix}carton_top", pos=[0, 0, H], size=[0.004] * 3, rgba=(1, 0, 0, 0.5), group=4)
    fcol = dict(friction=[CARTON_FRICTION, 0.005, 0.0001], condim=4, rgba=(0.85, 0.7, 0.5, 1), mass=FLAP_MASS)
    jnt = dict(type=mujoco.mjtJoint.mjJNT_HINGE, range=list(FLAP_RANGE), stiffness=FLAP_STIFFNESS,
               springref=0.0, damping=FLAP_DAMPING, armature=1e-5,
               frictionloss=FLAP_FRICTIONLOSS, solref_friction=[0.005, 1.0], solimp_friction=[0.99, 0.999, 0.001, 0.5, 2])
    gap = 0.001  # seam / clearance so closed flaps do not start in contact with each other
    # majors: hinge at top of the long walls, flap extends toward the centre seam, on top of the minors
    for s, name in ((1, "flap_major_py"), (-1, "flap_major_ny")):
        fb = body.add_body(name=prefix + name, pos=[0, s * W / 2, H + t + t / 2])
        fb.add_joint(name=prefix + name + "_hinge", axis=[-s, 0, 0], **jnt)
        fw = FLAP_MAJOR_W
        fb.add_geom(name=prefix + name + "_geom", type=B, size=[L / 2, fw / 2, t / 2], pos=[0, -s * fw / 2, 0], **fcol)
        fb.add_site(name=prefix + name + "_edge", pos=[0, -s * fw, 0], size=[0.003] * 3, group=4)
    # minors: hinge at top of the short walls, one board below the majors
    for s, name in ((1, "flap_minor_px"), (-1, "flap_minor_nx")):
        fb = body.add_body(name=prefix + name, pos=[s * L / 2, 0, H + t / 2])
        fb.add_joint(name=prefix + name + "_hinge", axis=[0, s, 0], **jnt)
        fw = FLAP_MINOR_W
        fb.add_geom(name=prefix + name + "_geom", type=B, size=[fw / 2, W / 2 - t - gap, t / 2],
                    pos=[-s * fw / 2, 0, 0], **fcol)
        fb.add_site(name=prefix + name + "_edge", pos=[-s * fw, 0, 0], size=[0.003] * 3, group=4)
    return spec


def get_right_hand_spec() -> mujoco.MjSpec:
    from dex_supermimic.assets.lunchbox_scene import get_floating_hand2_spec
    return get_floating_hand2_spec("right")


def get_left_hand_spec() -> mujoco.MjSpec:
    from dex_supermimic.assets.lunchbox_scene import get_floating_hand2_spec
    return get_floating_hand2_spec("left")
