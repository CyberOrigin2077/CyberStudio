"""Select a finger contact on a passive, spring-loaded lever by its travel."""

import mujoco as mj
import numpy as np


def spring(layout, k):
    m = layout.m
    candidates = np.flatnonzero(
        (layout.owner[m.jnt_bodyid] == k)
        & (m.jnt_type == mj.mjtJoint.mjJNT_HINGE)
        & (m.jnt_stiffness > 0)
        & m.jnt_limited
    )
    if len(candidates) == 1:
        return int(candidates[0])


def surface(layout, joint, fraction, lateral):
    """Cast through the moving part alone and check the sign of the moment."""
    m, d = layout.m, layout.d
    moving = (m.geom_bodyid == m.jnt_bodyid[joint]) & (m.geom_contype == 1)
    if not moving.any():
        return
    root = layout.objects[layout.owner[m.jnt_bodyid[joint]]]
    axis = d.xaxis[joint]
    center = d.xanchor[joint]
    # Prefer a point well down the lever. The shank direction comes from
    # the height axis of the tool, projected into the plane of rotation.
    down = -d.xmat[root].reshape(3, 3)[:, 2]
    down = down - axis * (axis @ down)
    if np.linalg.norm(down) < 0.5:
        return
    down /= np.linalg.norm(down)
    forward = -np.cross(axis, down)
    ids = np.flatnonzero(moving)
    radius = max(
        (d.geom_xpos[i] - center) @ down
        + np.abs(d.geom_xmat[i].reshape(3, 3).T @ down) @ m.geom_aabb[i, 3:]
        for i in ids
    )
    start = (
        center + down * (fraction * radius) + axis * lateral + forward * (2 * radius)
    )
    pick = np.array([-1], np.int32)
    normal = np.zeros(3)
    mask = np.array([0, 1, 0, 0, 0, 0], np.uint8)
    m.geom_group[:] = 0
    m.geom_group[moving] = 1
    m.geom_rgba[moving, 3] = 1
    dist = mj.mj_ray(m, d, start, -forward, mask, True, -1, pick, normal)
    if dist < 0:
        return
    point = start - forward * dist
    arm = -normal @ np.cross(axis, point - center)
    if arm < 0.25 * radius:
        return
    return int(pick[0]), point, normal


def contact_motion(m, grip):
    """Hinge kinematics at the fitted pad, expressed in the tool frame."""
    from .kinematics import rotation

    joint = grip.info["variant"]["leverJoint"]
    idx = next((i for i, p in enumerate(grip.patches) if p.digit == 1), None)
    if idx is None:
        return
    body = m.jnt_bodyid[joint]
    patch = grip.patches[idx]
    if m.geom_bodyid[patch.geom] != body:
        return
    R = rotation(m.body_quat[body])
    axis = R.apply(m.jnt_axis[joint])
    relative = patch.point - m.body_pos[body] - R.apply(m.jnt_pos[joint])
    tangent = np.cross(axis, relative)
    moment = -patch.normal @ tangent
    if moment < 0.005:
        return
    return idx, joint, tangent, moment


def schedule(c, h, sensors):
    from .kinematics import smooth

    squeeze = np.isin(c["verbs"], ["squeeze", "apply"])
    request = smooth(squeeze.astype(float), 3.0)
    return request * (0.45 + 0.20 * smooth(sensors["target"][:, h], 2.5))


def drive(layout, c, grip, sensors, contact):
    """Match fingertip displacement to hinge motion, without driving the hinge."""
    m = layout.m
    i, joint, tangent, moment = contact
    n = grip.patches[i].normal
    J = grip.jac[i]
    jac = n @ J
    advance = schedule(c, grip.h, sensors)
    offset = (
        0.0015 * (1 - np.clip(3 * advance, 0.0, 1.0))
        - advance * m.jnt_range[joint, 1] * moment
    )
    return np.outer(offset, jac / (jac @ jac + 1e-6))


def application(c, m, layout, k, stroke, result):
    """Measure the remaining gap after both hands can support their loads.

    This is a geometric planning signal at the original hand cadence.
    Only the independent, loaded, integration-rate test can certify contact.
    """
    from .aim import sections
    from .roles import spans

    if len(layout.objects) != 2:
        return {}
    other = 1 - k
    shell = sections(m, layout.objects[k])
    if not shell:
        return {}
    _, tip = shell
    working = (c["verbs"] == "squeeze") & (stroke > 0.3)
    if not working.any():
        return {}
    ids = [
        np.flatnonzero((layout.object == x) & (m.geom_contype == 1)) for x in (k, other)
    ]
    root = layout.objects[k]
    d = mj.MjData(m)
    gap = np.full(len(working), np.inf)
    points = np.empty(6)
    for i in np.flatnonzero(working):
        d.qpos[:] = result["qpos"][i]
        mj.mj_fwdPosition(m, d)
        head = d.xpos[root] + d.xmat[root].reshape(3, 3) @ tip
        for geom in ids[0]:
            if np.linalg.norm(d.geom_xpos[geom] - head) > m.geom_rbound[geom] + 0.008:
                continue
            for part in ids[1]:
                distance = mj.mj_geomDistance(m, d, geom, part, 0.009, points)
                if distance < 0.009 and np.linalg.norm(points[:3] - head) <= 0.008:
                    gap[i] = min(gap[i], distance)
    dwell = max((b - a + 1 for a, b in spans(gap < 0.0)), default=0)
    windows = spans(np.isfinite(gap))
    info = dict(touchFrames=int(dwell))
    if not windows:
        return info
    start, end = max(windows, key=lambda uv: uv[1] - uv[0])
    if end - start < 10:
        return info
    width = min(end - start + 1, round(1.2 / float(c["dt"])))
    # Use an interval of continuous alignment with little relative motion.
    candidate = gap[start : end + 1]
    series = np.lib.stride_tricks.sliding_window_view(candidate, width)
    start += int(np.argmin(np.ptp(series, axis=1)))
    info.update(
        gapM=float(np.median(gap[start : start + width])),
        window=[int(start), int(start + width - 1)],
        recipient=int(other),
    )
    return info


def press_path(c, observation, depth):
    from .interaction import ramp
    from .kinematics import rotation

    k = observation["recipient"]
    target = c["target"][:, k]
    normal = rotation(target[:, 3:]).apply([0.0, 0.0, 1.0])
    u, v = observation["window"]
    t = np.arange(len(target))
    weight = ramp(np.minimum(t - u, v - t) / max(1.0, (v - u) / 3))
    return -normal * (depth * weight[:, None])
