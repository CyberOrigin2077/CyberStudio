"""Knife fixed in the right hand + carton contact bits for the tape-cut task (phaseK_cut_plan.md)."""
from __future__ import annotations

import math

import mujoco

from dex_supermimic.assets.unbox_scene import get_carton_spec

# Collision bits: hands/table/carton use bit 1 (default). The knife uses bit 2 only, and the carton listens to
# both, so the knife touches only the carton (not the hands, not the table: knife-table is a reward penalty).
KNIFE_BIT = 2
# Knife in the right palm-link frame (palm normal +y, fingers -z). Attached palm-down with fingers along world +x:
# hand +y = world -z (down), hand -z = world +x, hand +x = world +y. Blade plane = world x-z (along the seam).
# Knife held at 45 deg (user choice 2026-12-08, like the demo): from the tip the knife rises toward world -x (the
# cutting direction, away from the left hand) and up into the fist, so the right hand never passes above the
# left hand holding the +x end. A vertical knife (fist 14 cm straight above the tip) had to pass under the left
# hand's thumb bridge: knife-left distance 1.0 cm in every trial.
# Palm-link frame: world +x = hand -z, world +z = hand -y. Knife axis u (fist -> tip) = world (+x, -z)/sqrt2
# = hand (0, +1, -1)/sqrt2. Box geoms are rotated -45 deg about hand x so their local y runs along u.
_U = (0.0, math.sqrt(0.5), -math.sqrt(0.5))
_A = (0.0, 0.03, -0.05)  # knife axis start inside the fist


def _along(t):
    return tuple(a + t * u for a, u in zip(_A, _U))


KNIFE_QUAT = (math.cos(-math.pi / 8), math.sin(-math.pi / 8), 0.0, 0.0)
KNIFE_HANDLE_HALF = (0.008, 0.050, 0.012)
KNIFE_HANDLE_POS = _along(0.05)
KNIFE_BLADE_HALF = (0.00025, 0.020, 0.010)  # 0.5 mm thick, 4 cm along the axis, 2 cm tall
KNIFE_BLADE_POS = _along(0.12)
# Lowest blade point = the blade's front-lower CORNER, not the axis end: with the blade tilted 45 deg the corner
# (+half_len along u, +half_height along w) sits 7 mm below the axis end. Using the axis end let the hidden corner
# dig 7 mm deeper than the tip said and jam on the minor flap under the seam (cut stalled at x=-3.7 cm, 2026-12-08).
_W = (0.0, math.sqrt(0.5), math.sqrt(0.5))  # blade local z after the -45 deg rotation (hand frame)
KNIFE_TIP_POS = tuple(c + 0.020 * u + 0.010 * w for c, u, w in zip(_along(0.12), _U, _W))
RIGHT_GRIP_POSE = {
    **{f"right_finger{f}_joint1": 1.1 for f in range(2, 6)}, **{f"right_finger{f}_joint2": 0.0 for f in range(2, 6)},
    **{f"right_finger{f}_joint3": 1.3 for f in range(2, 6)}, **{f"right_finger{f}_joint4": 0.9 for f in range(2, 6)},
    "right_finger1_joint1": 1.0, "right_finger1_joint2": -0.4, "right_finger1_joint3": 0.9, "right_finger1_joint4": 0.8,
}


def get_right_knife_hand_spec() -> mujoco.MjSpec:
    from dex_supermimic.assets.lunchbox_scene import get_floating_hand2_spec
    spec = get_floating_hand2_spec("right")
    palm = spec.body("right_palm_link")
    B = mujoco.mjtGeom.mjGEOM_BOX
    kc = dict(contype=KNIFE_BIT, conaffinity=KNIFE_BIT, friction=[0.3, 0.005, 0.0001], density=0)
    palm.add_geom(name="knife_handle", type=B, size=KNIFE_HANDLE_HALF, pos=KNIFE_HANDLE_POS, quat=KNIFE_QUAT, rgba=(0.95, 0.8, 0.1, 1), **kc)
    palm.add_geom(name="knife_blade", type=B, size=KNIFE_BLADE_HALF, pos=KNIFE_BLADE_POS, quat=KNIFE_QUAT, rgba=(0.8, 0.8, 0.85, 1), **kc)
    palm.add_site(name="knife_tip", pos=KNIFE_TIP_POS, size=[0.002] * 3, rgba=(1, 0, 0, 1), group=3)
    palm.add_site(name="knife_mid", pos=KNIFE_BLADE_POS, size=[0.002] * 3, rgba=(1, 0, 0, 1), group=3)
    return spec


def get_taped_carton_spec() -> mujoco.MjSpec:
    """Carton whose geoms also collide with the knife; flaps start closed (taped)."""
    spec = get_carton_spec()
    for g in spec.geoms:
        g.contype = 1 | KNIFE_BIT
        g.conaffinity = 1 | KNIFE_BIT
    return spec
