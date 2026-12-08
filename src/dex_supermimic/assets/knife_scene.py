"""Knife fixed in the right hand + carton contact bits for the tape-cut task (phaseK_cut_plan.md)."""
from __future__ import annotations

import mujoco

from dex_supermimic.assets.unbox_scene import get_carton_spec

# Collision bits: hands/table/carton use bit 1 (default). The knife uses bit 2 only, and the carton listens to
# both, so the knife touches only the carton (not the hands, not the table: knife-table is a reward penalty).
KNIFE_BIT = 2
# Knife in the right palm-link frame (palm normal +y, fingers -z). Attached palm-down with fingers along world +x:
# hand +y = world -z (down), hand -z = world +x, hand +x = world +y. Blade plane = world x-z (along the seam).
KNIFE_HANDLE_POS = (0.0, 0.075, -0.060)  # long handle hanging below the fist: the right palm stays ~14 cm above the
# tip, clear of the left hand holding the same end of the carton (2026-12-08: with the tip 7 cm below the palm the
# two hands collided over the +x end)
KNIFE_HANDLE_HALF = (0.008, 0.050, 0.012)
KNIFE_BLADE_POS = (0.0, 0.137, -0.060)
KNIFE_BLADE_HALF = (0.00025, 0.012, 0.015)  # 0.5 mm thick, 2.4 cm out of the handle, 3 cm long
KNIFE_TIP_POS = (0.0, 0.149, -0.060)  # lowest blade point (world -z)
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
    palm.add_geom(name="knife_handle", type=B, size=KNIFE_HANDLE_HALF, pos=KNIFE_HANDLE_POS, rgba=(0.95, 0.8, 0.1, 1), **kc)
    palm.add_geom(name="knife_blade", type=B, size=KNIFE_BLADE_HALF, pos=KNIFE_BLADE_POS, rgba=(0.8, 0.8, 0.85, 1), **kc)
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
