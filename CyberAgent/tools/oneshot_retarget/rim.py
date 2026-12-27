"""Recover an accessible rim from native collision surfaces and observed support.

The initial support stands inside a downward-facing cavity. A lower surface
at the far end of a carry supports the centre of mass, leaving the observed
holding edge accessible. These are explicit surface hypotheses, not measured
table extents or constraints on the motion of the free object.
"""

import mujoco as mj
import numpy as np
from scipy.spatial.transform import Rotation

from .support import material


def profile(m, body):
    """Find a broad upper plate with opposing, downward-facing sidewalls."""
    parts = np.flatnonzero(
        (m.geom_bodyid == body)
        & (m.geom_contype == 1)
        & (m.geom_type == mj.mjtGeom.mjGEOM_BOX)
    )
    if len(parts) < 5 or np.max(abs(m.geom_quat[parts, 1:])) > 1e-6:
        return None
    top = int(parts[np.prod(m.geom_size[parts, :2], axis=1).argmax()])
    span = m.geom_size[top]
    if span[2] > 0.1 * min(span[:2]):
        return None
    sides = {}
    for g in parts:
        if g == top:
            continue
        size = m.geom_size[g]
        ctr = m.geom_pos[g] - m.geom_pos[top]
        axis = int(np.argmin(size[:2]))
        if (
            abs(abs(ctr[axis]) - span[axis]) < 0.005
            and size[axis] < 0.15 * size[1 - axis]
            and size[1 - axis] > 0.8 * span[1 - axis]
            and ctr[2] < -span[2]
            and abs(ctr[2] + size[2]) < 0.004
        ):
            sides[axis, int(np.sign(ctr[axis]))] = int(g)
    if len(sides) != 4:
        return None
    return top, sides


def register(m, c, target, fits, planes):
    if len(fits) != 1 or len(planes) != 2 or not fits[0].get("twoHand"):
        return
    if "lift" not in c["verbs"] or "place" not in c["verbs"]:
        return
    roots, _, _, _ = material(m)
    rim = profile(m, roots[0])
    if not rim:
        return
    top, sides = rim
    base, end = target[0, 0], target[-1, 0]
    half = m.geom_size[top, :2]
    depth = c["extent"][0, 2]
    if base[2] - end[2] < depth or np.linalg.norm(
        end[:2] - base[:2]
    ) < 2 * np.linalg.norm(half):
        return
    # The last single-hand approach identifies the side facing the table edge.
    active = c["edges"][:, 0] > 0
    place = c["verbs"] == "place"
    available = place & (active.sum(1) == 1)
    if available.sum() < 5:
        return
    h = int(active[available].sum(0).argmax())
    use = available & active[:, h] & c["ik_valid"][:, h]
    if use.sum() < 5:
        return
    p = target[use, 0]
    r = Rotation.from_quat(np.roll(p[:, 3:], -1, axis=1))
    hand = r.inv().apply(c["hand21_world_m"][use, h, 0] - p[:, :3])
    middle = np.median(hand[:, :2], axis=0)
    axis = int(np.argmax(abs(middle) / half))
    if abs(middle[axis]) < half[axis]:
        return
    outward = np.eye(3)[axis] * np.sign(middle[axis])
    # Approximate the untracked support by an inscribed circular top, high
    # enough to seat the plate. The skirt projects below that contact.
    clear = min(
        abs(m.geom_pos[g, a]) - m.geom_size[g, a] for (a, _), g in sides.items()
    )
    stand = max(clear * 0.5, clear - depth)
    seat = base[:3].copy()
    seat[2] += m.geom_pos[top, 2] - m.geom_size[top, 2]
    # Keep the end surface under the opposite edge and both transverse
    # walls. Its edge cuts across the near half of the observed footprint.
    width = half[axis] * 0.5
    radius = max(2 * max(half), (half[1 - axis] ** 2 + width**2) / (2 * width) + width)
    facing = Rotation.from_quat(np.roll(end[3:], -1)).apply(outward)
    table = planes[1][0] - facing * (radius - width)
    planes[:] = [(seat, stand), (table, radius)]
    fits[0].update(
        feature="rim_lift",
        supportInferred=True,
        initialSeatM=float(stand),
        edgeOverhangM=float(half[axis] - width),
        lastOwner=h,
        edgeDirection=outward.tolist(),
    )
    c["rim"] = np.array(True)


def patches(layout, c, k, tip, w, variant):
    """Seat the thumb on the plate and the other pads under its rolled edge."""
    from .grip import UP, Patch
    from .kinematics import rotation

    m = layout.m
    top, sides = profile(m, layout.objects[k])
    half = m.geom_size[top, :2]
    axis = int(np.argmax(abs(w[:2] - c["center"][k, :2]) / half))
    sign = int(np.sign(w[axis] - c["center"][k, axis]))
    edge = sides[axis, sign]
    line = np.eye(3)[1 - axis]
    normal = np.eye(3)[axis] * sign
    pose = c["target"][0, k]
    rot = rotation(pose[3:])
    anchor = m.geom_pos[edge].copy()
    anchor[1 - axis] += variant["slide"]
    anchor[2] = m.geom_pos[top, 2] + m.geom_size[top, 2]
    pt = anchor - normal * variant["inset"]
    out = [Patch(0, top, pose[:3] + rot.apply(pt), rot.apply(UP))]
    digits = sorted(variant["fingers"], key=lambda d: tip[d] @ line)
    anchor[2] = m.geom_pos[edge, 2] - m.geom_size[edge, 2]
    for i, finger in enumerate(digits):
        pt = anchor + (i - (len(digits) - 1) / 2) * variant["pitch"] * line
        out.append(Patch(finger, edge, pose[:3] + rot.apply(pt), rot.apply(-UP)))
    return out, normal
