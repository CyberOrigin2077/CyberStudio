"""Register a held tool against a separately held workpiece.

The tip is identified by the terminal narrow section of its native shell.
Direction and separation come from the two measured hands. This is a
mechanical pose estimate only and cannot certify a material transfer.
"""

import mujoco as mj
import numpy as np
from scipy.spatial.transform import Rotation

from .carry import hand_frames, smooth
from .interaction import ramp, vertices
from .support import bottom, envelope, material


def sections(m, root):
    """Look for an upright handle, a working end and a moving lever."""
    if not ((m.body_parentid == root) & (m.body_jntnum > 0)).any():
        return
    pieces = [
        vertices(m, g)
        for g in np.flatnonzero(
            (m.geom_contype == 1) & (m.geom_bodyid == root) & (m.geom_dataid >= 0)
        )
    ]
    if len(pieces) < 3:
        return
    shell = np.vstack(pieces)
    ext = np.ptp(shell, axis=0)
    k = int(np.argmax(ext[:2]))
    if ext[k] < 2 * ext[1 - k] or ext[2] < 2 * ext[1 - k]:
        return
    low = shell[:, 2].min()
    # The handle occupies the narrow middle section below the working end.
    part = shell[
        (shell[:, 2] > low + 0.27 * ext[2]) & (shell[:, 2] < low + 0.48 * ext[2])
    ]
    if len(part) < 4:
        return
    # Mesh density is highest at seams and says little about the
    # centre of the grip. Use the midpoint of the two opposing sides.
    anchor = (part.min(0) + part.max(0)) / 2
    anchor[2] = low + 0.4 * ext[2]
    upper = shell[shell[:, 2] > low + 0.7 * ext[2]]
    if not len(upper):
        return
    d = upper[:, k] - anchor[k]
    side = np.sign(d[abs(d).argmax()])
    end = upper[d * side >= max(d * side) - 0.003]
    if np.ptp(end[:, 1 - k]) > ext[1 - k] * 0.6:
        return
    return anchor, np.median(end, axis=0)


def clearance_slope(m, root, tip, direction, radius):
    """Minimum relative pitch for the outlet to lead the surrounding casing."""
    shell = np.vstack(
        [
            vertices(m, g)
            for g in np.flatnonzero(
                (m.geom_contype == 1) & (m.geom_bodyid == root) & (m.geom_dataid >= 0)
            )
        ]
    )
    delta = tip - shell
    length = np.linalg.norm(delta, axis=1)
    along = delta[:, :2] @ (direction[:2] / np.linalg.norm(direction[:2]))
    near = (length < radius) & (length > 0.008) & (along > 0)
    return float(np.arctan2(delta[near, 2], along[near]).max(initial=0.0))


def aim(m, c, target, fits, planes):
    if len(fits) != 2 or "apply" not in c["verbs"]:
        return
    roots, q, owner, _ = material(m)
    choices = [(j, pair) for j, root in enumerate(roots) if (pair := sections(m, root))]
    if len(choices) != 1:
        return
    j, (anchor, tip) = choices[0]
    k = 1 - j
    votes = (c["edges"] > 0).sum(0)
    if not ((votes > 0).sum(1) == 1).all() or not ((votes > 0).sum(0) == 1).all():
        return
    t = np.arange(c["n"])
    row = fits[j]
    a = row["first"] if row["restingAtStart"] else 0
    working = np.isin(c["verbs"], ["apply", "squeeze"])
    if working.sum() < 6:
        return
    h = int(votes[j].argmax())
    wrist, _, hand, _ = hand_frames(c, h)
    original = target.copy()
    center = target[:, k, :3] + c["center"][k]
    vec = smooth(center - hand, 7)
    nominal = np.median(vec[working], axis=0)
    distance = np.linalg.norm(nominal)
    if not 0.03 < distance < 0.30:
        return
    # Use a common working direction for both hands across brief occlusions.
    diff = 0.7 * nominal + 0.3 * vec
    line = tip - anchor
    yaw = np.unwrap(np.arctan2(diff[:, 1], diff[:, 0]))
    offset = np.arctan2(line[1], line[0])
    inclination = np.arctan2(line[2], np.linalg.norm(line[:2])) - np.arctan2(
        diff[:, 2], np.linalg.norm(diff[:, :2], axis=1)
    )
    # Constrain pitch by the longer wrist-to-target baseline too. A small
    # depth error at the fingertips alone would swing the whole handle.
    arm = center - wrist
    palm = np.median(np.linalg.norm(wrist[working] - hand[working], axis=1))
    baseline = np.median(arm[working], axis=0)
    local = np.arctan2(line[2] + 0.15 * palm, np.linalg.norm(line[:2]) + 0.8 * palm)
    slope = np.arctan2(baseline[2], np.linalg.norm(baseline[:2]))
    inclination += 0.85 * (local - slope - np.median(inclination[working]))
    attitude = (
        Rotation.from_euler("z", yaw[:, None])
        * Rotation.from_euler("y", inclination[:, None])
        * Rotation.from_euler("z", -offset)
    )
    d = target[:, j]
    delta = attitude.apply(line)
    reach = np.linalg.norm(line) + min(c["extent"][k, :2]) / 2 + 0.012
    gap = np.maximum(0, reach - np.linalg.norm(vec, axis=1))
    aim_point = center - delta * (reach / np.linalg.norm(line))
    weight = smooth(working.astype(float), 9)
    # The working end must clear the part during alignment and withdrawal
    # as well. Start to separate the measured hands one part-width earlier.
    projected = np.sum(delta * (center - hand), axis=1) / np.linalg.norm(line)
    width = max(c["extent"][k])
    weight = np.maximum(weight, ramp((reach + width - projected) / width))
    start = Rotation.from_euler("z", yaw[a] - offset)
    change = (start.inv() * attitude).as_rotvec()
    blend = ramp((t - a) / max(12, round(1 / c["dt"]))) if a else np.ones(len(t))
    rot = start * Rotation.from_rotvec(change * blend[:, None])
    shift = 0.30 * gap[:, None] * delta / np.linalg.norm(line)
    center += shift * blend[:, None]
    target[:, k, :3] = center - c["center"][k]
    dest = hand + (aim_point - hand + shift) * weight[:, None]
    d[:, :3] = smooth(dest, 4) - rot.apply(anchor)
    if a:
        before = original[a, j, :3] - d[a, :3]
        d[:, :3] += (1 - blend[:, None]) * before
        d[:a] = d[a]
    d[:, 3:] = np.roll(rot.as_quat(), 1, axis=1)
    # Move the terminal feature to the exposed upper face, maintaining
    # a small air gap in the reference. Any loaded contact must be made
    # by the fingers in the actual rollout, not by overlapping the meshes.
    align = smooth(working.astype(float), 5.0) * blend
    # Share the inclination with the held recipient so the wider barrel
    # clears the part, even when the measured tool wrist is nearly level.
    angle = clearance_slope(m, roots[j], tip, line, max(c["extent"][k, :2]) / 2)
    tilt = np.clip(angle + 0.04 - inclination, 0.0, 0.45) * align
    tangent = np.column_stack((np.sin(yaw), -np.cos(yaw), np.zeros(len(yaw))))
    orient = Rotation.from_rotvec(tilt[:, None] * tangent)
    part = orient * Rotation.from_quat(np.roll(target[:, k, 3:], -1, axis=1))
    target[:, k, 3:] = np.roll(part.as_quat(), 1, axis=1)
    face = target[:, k, :3] + part.apply(
        c["center"][k] + [0.0, 0.0, 0.5 * c["extent"][k, 2] + 0.004]
    )
    head = d[:, :3] + rot.apply(tip)
    d[:, :3] += align[:, None] * (face - head)
    d[:, 2] += 0.016 * np.sin(np.pi * align)
    # Once aligned there is a common translation left to fit. Share the
    # handle/hand discrepancy between the two observations; moving just the
    # tool would destroy the measured relation to the workpiece.
    offset = smooth(hand - d[:, :3] - rot.apply(anchor), 7)
    correction = (
        offset
        * np.minimum(0.5, 0.045 / np.maximum(1e-6, np.linalg.norm(offset, axis=1)))[
            :, None
        ]
        * blend[:, None]
    )
    for obj in (k, j):
        target[:, obj, :3] += correction
    # Lift only if the true tilted casing would cross the support.
    data = mj.MjData(m)
    geoms = np.flatnonzero((owner == j) & (m.geom_contype == 1))
    clear = np.zeros(len(t))
    for i in range(a, len(t)):
        data.qpos[q[j]] = d[i]
        mj.mj_fwdPosition(m, data)
        for pos, radius in planes:
            for g in geoms:
                if (
                    np.linalg.norm(data.geom_xpos[g, :2] - pos[:2])
                    < radius + m.geom_rbound[g]
                ):
                    clear[i] = max(clear[i], pos[2] - bottom(m, data, g))
    if a:
        clear[a] = 0
    d[a:, 2] += np.maximum(clear[a:], envelope(clear, 4)[a:] * ramp((t[a:] - a) / 6))
    c["handle"] = np.zeros((len(fits), 3))
    c["handle"][j] = anchor
    row.update(
        feature="aim_tool",
        handleM=anchor.tolist(),
        tipM=tip.tolist(),
        casingSlopeDeg=float(np.rad2deg(angle)),
        partTiltDeg=float(np.rad2deg(tilt.max())),
        medianCorrectionMm=float(
            1.0e3 * np.median(np.linalg.norm(d[:, :3] - original[:, j, :3], axis=1))
        ),
        maxCorrectionMm=float(
            1.0e3 * np.max(np.linalg.norm(d[:, :3] - original[:, j, :3], axis=1))
        ),
    )
